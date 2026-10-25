// Vercel Routing Middleware: the hosted studio sits behind one admin password
// (WAVEOPT_ADMIN_PASSWORD). A signed cookie keeps the browser logged in for
// 30 days; changing the password logs everyone out. Local dev (vite, the
// Python server) does not run this.

export const config = {
  // Everything, including /api and static assets.
  matcher: "/:path*",
};

const COOKIE = "waveopt_auth";
const MAX_AGE = 30 * 24 * 3600;

async function sessionToken(password: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(password), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode("waveopt-admin-v1")));
  return Array.from(sig, (b) => b.toString(16).padStart(2, "0")).join("");
}

function equal(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

async function passwordMatches(given: string, password: string): Promise<boolean> {
  // Compare digests so the comparison time does not depend on the input.
  return equal(await sessionToken(given), await sessionToken(password));
}

function cookieValue(request: Request, name: string): string | null {
  for (const part of (request.headers.get("cookie") ?? "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return v.join("=");
  }
  return null;
}

function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function loginPage(next: string, error = "", status = 401): Response {
  const html = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>WaveOpt Studio · sign in</title>
<style>
  :root { color-scheme: light dark; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; background: Canvas; color: CanvasText; }
  form { display: flex; flex-direction: column; gap: 10px; width: min(320px, 90vw); }
  h1 { font-size: 18px; margin: 0 0 6px; }
  input, button { font: inherit; padding: 8px 10px; border-radius: 6px; border: 1px solid color-mix(in srgb, CanvasText 25%, transparent); }
  button { cursor: pointer; background: #2a78d6; color: #fff; border-color: #2a78d6; }
  .err { color: #d03b3b; }
</style></head>
<body><form method="post" action="/api/login">
  <h1>WaveOpt Studio</h1>
  <label for="pw">Admin password</label>
  <input id="pw" name="password" type="password" autocomplete="current-password" autofocus required>
  <input type="hidden" name="next" value="${esc(next)}">
  ${error ? `<div class="err" role="alert">${esc(error)}</div>` : ""}
  <button type="submit">Sign in</button>
</form></body></html>`;
  return new Response(html, { status, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

function cookie(value: string, maxAge: number): string {
  return `${COOKIE}=${value}; Path=/; Max-Age=${maxAge}; HttpOnly; Secure; SameSite=Lax`;
}

export default async function middleware(request: Request): Promise<Response | undefined> {
  const url = new URL(request.url);
  const password = process.env.WAVEOPT_ADMIN_PASSWORD;
  if (!password) {
    return new Response("WaveOpt Studio is locked: set WAVEOPT_ADMIN_PASSWORD on the Vercel project and redeploy.", {
      status: 503,
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  }

  if (url.pathname === "/api/login" && request.method === "POST") {
    const form = await request.formData();
    const next = safeNext(String(form.get("next") ?? "/"));
    if (!(await passwordMatches(String(form.get("password") ?? ""), password))) return loginPage(next, "Wrong password.");
    return new Response(null, { status: 303, headers: { location: next, "set-cookie": cookie(await sessionToken(password), MAX_AGE) } });
  }
  if (url.pathname === "/api/logout") {
    return new Response(null, { status: 303, headers: { location: "/", "set-cookie": cookie("", 0) } });
  }

  const got = cookieValue(request, COOKIE);
  if (got && equal(got, await sessionToken(password))) return undefined; // signed in: continue

  if (url.pathname.startsWith("/api/")) {
    return new Response(JSON.stringify({ detail: "sign in required" }), { status: 401, headers: { "content-type": "application/json" } });
  }
  if (request.method === "GET" && (request.headers.get("accept") ?? "").includes("text/html")) {
    return loginPage(url.pathname + url.search);
  }
  return new Response("sign in required", { status: 401 });
}
