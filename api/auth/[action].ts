// Google sign-in (OpenID Connect authorization-code flow with PKCE), one
// function for all three routes:
//   GET  /api/auth/google?next=/studio  → Google's consent screen
//   GET  /api/auth/callback             → upsert the user, start a session, back to `next`
//   POST /api/auth/logout               → end the session
// Needs GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, WAVEOPT_SESSION_SECRET and the
// database. The Google client's redirect URI is <origin>/api/auth/callback,
// where <origin> is WAVEOPT_AUTH_ORIGIN or the request's own origin.

import * as db from "../_lib/db.js";
import { HttpError, handle, json } from "../_lib/http.js";
import { authOrigin, base64url, cookieValue, endSession, randomToken, requireSameOrigin, safeNext, setCookie, startSession } from "../_lib/session.js";

const AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth";
const TOKEN = "https://oauth2.googleapis.com/token";
const ISSUERS = ["https://accounts.google.com", "accounts.google.com"];
const FLOW_COOKIE = "waveopt_oauth";
const FLOW_PATH = "/api/auth";
const FLOW_MAX_AGE = 600;

interface Flow {
  state: string;
  verifier: string;
  next: string;
  exp: number;
}

function env(name: string): string {
  const v = process.env[name];
  if (!v) throw new HttpError(503, `sign-in is not configured: set ${name} on the Vercel project`);
  return v;
}

async function hmac(data: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(env("WAVEOPT_SESSION_SECRET")), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return base64url(new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(data))));
}

function equal(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

/** The in-flight sign-in (state, PKCE verifier, return path) as a signed cookie value. */
async function sealFlow(flow: Flow): Promise<string> {
  const body = Buffer.from(JSON.stringify(flow)).toString("base64url");
  return `${body}.${await hmac(body)}`;
}

async function openFlow(value: string | null): Promise<Flow | null> {
  if (!value) return null;
  const [body, sig] = value.split(".");
  if (!body || !sig || !equal(sig, await hmac(body))) return null;
  try {
    const flow = JSON.parse(Buffer.from(body, "base64url").toString()) as Flow;
    return flow.exp > Date.now() / 1000 ? flow : null;
  } catch {
    return null;
  }
}

const redirectUri = (request: Request) => `${authOrigin(request)}/api/auth/callback`;

function redirect(location: string, cookies: string[] = []): Response {
  const headers = new Headers({ location, "cache-control": "no-store" });
  for (const c of cookies) headers.append("set-cookie", c);
  return new Response(null, { status: 303, headers });
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function failure(message: string, next = "/"): Response {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>WaveOpt Studio · sign-in failed</title>
<style>:root{color-scheme:light dark}body{font:14px/1.5 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0}</style></head>
<body><div><h1 style="font-size:18px">Sign-in failed</h1><p>${esc(message)}</p><p><a href="${esc(next)}">Back to WaveOpt Studio</a></p></div></body></html>`;
  const headers = new Headers({ "content-type": "text/html; charset=utf-8", "cache-control": "no-store" });
  headers.append("set-cookie", setCookie(FLOW_COOKIE, "", 0, FLOW_PATH));
  return new Response(html, { status: 400, headers });
}

async function start(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const next = safeNext(url.searchParams.get("next"));
  const origin = authOrigin(request);
  // Sign-in lives on one origin (the registered redirect URI): hop there first
  // so the flow cookie and the session cookie land on the same host.
  if (origin !== url.origin) return redirect(`${origin}/api/auth/google?next=${encodeURIComponent(next)}`);
  const flow: Flow = { state: randomToken(16), verifier: randomToken(32), next, exp: Math.floor(Date.now() / 1000) + FLOW_MAX_AGE };
  const challenge = base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(flow.verifier))));
  const q = new URLSearchParams({
    client_id: env("GOOGLE_CLIENT_ID"),
    redirect_uri: redirectUri(request),
    response_type: "code",
    scope: "openid email profile",
    state: flow.state,
    code_challenge: challenge,
    code_challenge_method: "S256",
    prompt: "select_account",
  });
  return redirect(`${AUTHORIZE}?${q}`, [setCookie(FLOW_COOKIE, await sealFlow(flow), FLOW_MAX_AGE, FLOW_PATH)]);
}

interface IdClaims {
  iss: string;
  aud: string;
  sub: string;
  exp: number;
  email?: string;
  email_verified?: boolean | string;
  name?: string;
  picture?: string;
}

/**
 * The ID token's claims. It came straight from Google's token endpoint over
 * TLS in exchange for our client secret, so its signature needs no JWKS check
 * (Google's OIDC guide); the issuer, audience and expiry are still checked.
 */
function claims(idToken: string): IdClaims {
  const part = idToken.split(".")[1];
  if (!part) throw new Error("malformed ID token");
  const c = JSON.parse(Buffer.from(part, "base64url").toString()) as IdClaims;
  if (!ISSUERS.includes(c.iss)) throw new Error("unexpected token issuer");
  if (c.aud !== process.env.GOOGLE_CLIENT_ID) throw new Error("token is for another client");
  if (!(c.exp > Date.now() / 1000)) throw new Error("token expired");
  if (!c.sub) throw new Error("token has no subject");
  if (!c.email || !(c.email_verified === true || c.email_verified === "true")) throw new Error("this Google account has no verified email address");
  return c;
}

async function callback(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const flow = await openFlow(cookieValue(request, FLOW_COOKIE));
  if (!flow) return failure("The sign-in attempt expired or was started in another browser. Please try again.");
  if (!equal(url.searchParams.get("state") ?? "", flow.state)) return failure("The sign-in response did not match this browser's request.", flow.next);
  const err = url.searchParams.get("error");
  if (err === "access_denied") return redirect(flow.next, [setCookie(FLOW_COOKIE, "", 0, FLOW_PATH)]);
  if (err) return failure(`Google said: ${err}`, flow.next);
  const code = url.searchParams.get("code");
  if (!code) return failure("Google did not return an authorization code.", flow.next);

  const r = await fetch(TOKEN, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code,
      client_id: env("GOOGLE_CLIENT_ID"),
      client_secret: env("GOOGLE_CLIENT_SECRET"),
      redirect_uri: redirectUri(request),
      grant_type: "authorization_code",
      code_verifier: flow.verifier,
    }),
  });
  if (!r.ok) {
    console.error("google token exchange", r.status, (await r.text()).slice(0, 300));
    return failure("Google rejected the sign-in. Please try again.", flow.next);
  }
  let c: IdClaims;
  try {
    c = claims(((await r.json()) as { id_token?: string }).id_token ?? "");
  } catch (e: any) {
    return failure(e.message, flow.next);
  }
  const userId = await db.upsertGoogleUser(c.sub, c.email!, c.name ?? null, c.picture ?? null);
  return redirect(flow.next, [await startSession(userId), setCookie(FLOW_COOKIE, "", 0, FLOW_PATH)]);
}

async function logout(request: Request): Promise<Response> {
  requireSameOrigin(request);
  let next = "/";
  if ((request.headers.get("content-type") ?? "").includes("form")) next = safeNext(String((await request.formData()).get("next") ?? "/"));
  return redirect(next, [await endSession(request)]);
}

const action = (request: Request) => new URL(request.url).pathname.split("/").pop();

export function GET(request: Request): Promise<Response> {
  return handle(async () => {
    switch (action(request)) {
      case "google":
        return start(request);
      case "callback":
        return callback(request);
      default:
        return json({ detail: "not found" }, 404);
    }
  });
}

export function POST(request: Request): Promise<Response> {
  return handle(async () => (action(request) === "logout" ? logout(request) : json({ detail: "not found" }, 404)));
}
