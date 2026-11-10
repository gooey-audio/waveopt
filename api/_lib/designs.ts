// Saved designs in the Blob store, one library per account:
// `waveopt/users/<user id>/designs/<name>.json`. Names follow the rule of
// python/waveopt_studio/designs.py. The local studio keeps the older shared
// library at `waveopt/designs/` (LEGACY_PREFIX); `scripts/db.mjs
// copy-legacy-designs` copies it into an account.

import * as blob from "./blob.js";
import { HttpError } from "./http.js";

export const LEGACY_PREFIX = process.env.WAVEOPT_DESIGNS_PREFIX || "waveopt/designs/";
const MAX_BYTES = 512 * 1024;

export function userPrefix(userId: string): string {
  if (!/^[0-9a-f-]{36}$/i.test(userId)) throw new HttpError(400, "bad user id");
  return `${process.env.WAVEOPT_USERS_PREFIX || "waveopt/users/"}${userId}/designs/`;
}

export function slug(name: string): string {
  const s = name.replace(/[^A-Za-z0-9 _.-]+/g, "").trim();
  if (!s) throw new HttpError(400, "bad name");
  return s;
}

export async function listAll(userId: string): Promise<{ name: string; design: unknown }[]> {
  const prefix = userPrefix(userId);
  const items = (await blob.list(prefix)).filter((b) => b.pathname.endsWith(".json") && !b.pathname.slice(prefix.length).includes("/"));
  const out = await Promise.all(
    items.map(async (b) => {
      try {
        const text = await blob.get(b.pathname, true);
        return text === null ? null : { name: b.pathname.slice(prefix.length, -".json".length), design: JSON.parse(text) };
      } catch (e) {
        if (e instanceof blob.BlobError) throw e;
        return null; // unparsable: skip, as the local server does
      }
    }),
  );
  return out.filter((x): x is { name: string; design: unknown } => x !== null).sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

/** Parse and check a design body; returns the design object. */
export function parseDesign(body: string): Record<string, unknown> {
  if (body.length > MAX_BYTES) throw new HttpError(413, "design too large");
  let design: unknown;
  try {
    design = JSON.parse(body);
  } catch {
    throw new HttpError(400, "body is not JSON");
  }
  if (!design || typeof design !== "object" || Array.isArray(design)) throw new HttpError(400, "design must be a JSON object");
  return design as Record<string, unknown>;
}

export async function save(userId: string, name: string, design: Record<string, unknown>): Promise<string> {
  const s = slug(name);
  await blob.put(`${userPrefix(userId)}${s}.json`, JSON.stringify(design, null, 2));
  return s;
}

export async function remove(userId: string, name: string): Promise<void> {
  await blob.del(`${userPrefix(userId)}${slug(name)}.json`);
}
