// Shared response helpers for the Vercel functions.

import { BlobError } from "./blob.js";
import { DbError } from "./db.js";

export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** JSON response; errors as `{detail}` like FastAPI so the client shows the message. */
export function json(data: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json", "cache-control": "no-store", ...headers } });
}

export async function handle(fn: () => Promise<Response>): Promise<Response> {
  try {
    return await fn();
  } catch (e: any) {
    if (e instanceof HttpError) return json({ detail: e.message }, e.status);
    if (e instanceof BlobError || e instanceof DbError) return json({ detail: e.message }, 503);
    console.error(e);
    return json({ detail: "internal error" }, 500);
  }
}
