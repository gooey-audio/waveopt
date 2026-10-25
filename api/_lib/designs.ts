// Saved designs in the Blob store: `waveopt/designs/<name>.json`, the same
// layout and naming rule as python/waveopt_studio/designs.py, so the hosted
// site and the local studio share one library.

import * as blob from "./blob.js";

export const PREFIX = process.env.WAVEOPT_DESIGNS_PREFIX || "waveopt/designs/";
const MAX_BYTES = 512 * 1024;

export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export function slug(name: string): string {
  const s = name.replace(/[^A-Za-z0-9 _.-]+/g, "").trim();
  if (!s) throw new HttpError(400, "bad name");
  return s;
}

export async function listAll(): Promise<{ name: string; design: unknown }[]> {
  const items = (await blob.list(PREFIX)).filter((b) => b.pathname.endsWith(".json") && !b.pathname.slice(PREFIX.length).includes("/"));
  const out = await Promise.all(
    items.map(async (b) => {
      try {
        const text = await blob.get(b.pathname, true);
        return text === null ? null : { name: b.pathname.slice(PREFIX.length, -".json".length), design: JSON.parse(text) };
      } catch (e) {
        if (e instanceof blob.BlobError) throw e;
        return null; // unparsable: skip, as the local server does
      }
    }),
  );
  return out.filter((x): x is { name: string; design: unknown } => x !== null).sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

export async function save(name: string, body: string): Promise<string> {
  const s = slug(name);
  if (body.length > MAX_BYTES) throw new HttpError(413, "design too large");
  let design: unknown;
  try {
    design = JSON.parse(body);
  } catch {
    throw new HttpError(400, "body is not JSON");
  }
  if (!design || typeof design !== "object" || Array.isArray(design)) throw new HttpError(400, "design must be a JSON object");
  await blob.put(`${PREFIX}${s}.json`, JSON.stringify(design, null, 2));
  return s;
}

export async function remove(name: string): Promise<void> {
  await blob.del(`${PREFIX}${slug(name)}.json`);
}

/** JSON response; errors as `{detail}` like FastAPI so the client shows the message. */
export function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });
}

export async function handle(fn: () => Promise<Response>): Promise<Response> {
  try {
    return await fn();
  } catch (e: any) {
    if (e instanceof HttpError) return json({ detail: e.message }, e.status);
    if (e instanceof blob.BlobError) return json({ detail: e.message }, 503);
    console.error(e);
    return json({ detail: "internal error" }, 500);
  }
}
