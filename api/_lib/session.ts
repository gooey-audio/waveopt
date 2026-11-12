// Who is signed in. A session is a random token in an HttpOnly cookie; the
// database keeps only its SHA-256, so sessions can be revoked (sign out, or
// `DELETE FROM sessions`). Pages and STL export work signed out; saved
// designs need a session.

import * as db from "./db.js";
import { HttpError } from "./http.js";

export const SESSION_COOKIE = "waveopt_session";
export const SESSION_DAYS = 30;

export function cookieValue(request: Request, name: string): string | null {
  for (const part of (request.headers.get("cookie") ?? "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return v.join("=");
  }
  return null;
}

export function setCookie(name: string, value: string, maxAge: number, path = "/"): string {
  return `${name}=${value}; Path=${path}; Max-Age=${maxAge}; HttpOnly; Secure; SameSite=Lax`;
}

const hex = (b: ArrayBuffer | Uint8Array) => Array.from(new Uint8Array(b), (x) => x.toString(16).padStart(2, "0")).join("");

export function base64url(bytes: Uint8Array): string {
  return Buffer.from(bytes).toString("base64url");
}

export function randomToken(bytes = 32): string {
  return base64url(crypto.getRandomValues(new Uint8Array(bytes)));
}

export async function sha256(text: string): Promise<string> {
  return hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}

/** The signed-in user for this request, or null (no cookie, unknown or expired session). */
export async function currentUser(request: Request): Promise<db.SessionUser | null> {
  const token = cookieValue(request, SESSION_COOKIE);
  if (!token) return null;
  return db.sessionUser(await sha256(token));
}

export async function requireUser(request: Request): Promise<db.SessionUser> {
  const user = await currentUser(request);
  if (!user) throw new HttpError(401, "sign in to save designs");
  return user;
}

/** Start a session for `userId`; returns the Set-Cookie header. */
export async function startSession(userId: string): Promise<string> {
  const token = randomToken();
  await db.createSession(await sha256(token), userId, new Date(Date.now() + SESSION_DAYS * 86400_000));
  return setCookie(SESSION_COOKIE, token, SESSION_DAYS * 86400);
}

/** End this request's session (if any); returns the clearing Set-Cookie header. */
export async function endSession(request: Request): Promise<string> {
  const token = cookieValue(request, SESSION_COOKIE);
  if (token) await db.deleteSession(await sha256(token));
  return setCookie(SESSION_COOKIE, "", 0);
}

/** Google sign-in is set up on this deployment (api/auth/[action].ts). */
export function authConfigured(): boolean {
  return !!(process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET && process.env.WAVEOPT_SESSION_SECRET && db.configured());
}

/** The origin that hosts sign-in (the Google redirect URI's origin). */
export function authOrigin(request: Request): string {
  return (process.env.WAVEOPT_AUTH_ORIGIN || new URL(request.url).origin).replace(/\/+$/, "");
}

/**
 * Cookie-authenticated writes must come from our own pages. SameSite=Lax
 * already withholds the cookie from cross-site PUT/DELETE/POST; this checks
 * the Origin header as well. Requests without one (not from a browser) pass.
 */
export function requireSameOrigin(request: Request): void {
  const origin = request.headers.get("origin");
  if (origin && origin !== new URL(request.url).origin && origin !== authOrigin(request)) {
    throw new HttpError(403, "cross-origin request refused");
  }
}

export function safeNext(next: string | null | undefined): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/";
}
