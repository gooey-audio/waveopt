// Minimal client for the private Vercel Blob store: a fetch port of
// python/waveopt_studio/blob.py (same token, store and headers), plus delete.

const API = "https://blob.vercel-storage.com";
const API_VERSION = "12";

export class BlobError extends Error {}

export function token(): string | null {
  return process.env.WAVEOPT_BLOB_TOKEN || process.env.BLOB_READ_WRITE_TOKEN || null;
}

function auth(): { t: string; store: string } {
  const t = token();
  if (!t) throw new BlobError("no blob token: connect a Blob store (BLOB_READ_WRITE_TOKEN) or set WAVEOPT_BLOB_TOKEN");
  const parts = t.split("_");
  if (parts.length < 5 || parts[0] !== "vercel" || parts[1] !== "blob" || parts[2] !== "rw") {
    throw new BlobError("the blob token is not a Vercel Blob read-write token");
  }
  return { t, store: parts[3].toLowerCase() };
}

export function url(pathname: string): string {
  const { store } = auth();
  return `https://${store}.private.blob.vercel-storage.com/${pathname.split("/").map(encodeURIComponent).join("/")}`;
}

export async function get(pathname: string, fresh = false): Promise<string | null> {
  const { t } = auth();
  const r = await fetch(url(pathname) + (fresh ? "?cache=0" : ""), { headers: { authorization: `Bearer ${t}` } });
  if (r.status === 404) return null;
  if (!r.ok) throw new BlobError(`blob get ${pathname}: HTTP ${r.status}`);
  return r.text();
}

export async function put(pathname: string, body: string, contentType = "application/json"): Promise<void> {
  const { t } = auth();
  const r = await fetch(`${API}/?pathname=${encodeURIComponent(pathname)}`, {
    method: "PUT",
    body,
    headers: {
      authorization: `Bearer ${t}`,
      "x-api-version": API_VERSION,
      "x-vercel-blob-access": "private",
      "x-add-random-suffix": "0",
      "x-allow-overwrite": "1",
      "x-content-type": contentType,
    },
  });
  if (!r.ok) throw new BlobError(`blob put ${pathname}: HTTP ${r.status} ${(await r.text()).slice(0, 200)}`);
}

export async function del(pathname: string): Promise<void> {
  const { t } = auth();
  const r = await fetch(`${API}/delete`, {
    method: "POST",
    body: JSON.stringify({ urls: [url(pathname)] }),
    headers: { authorization: `Bearer ${t}`, "x-api-version": API_VERSION, "content-type": "application/json" },
  });
  if (!r.ok) throw new BlobError(`blob delete ${pathname}: HTTP ${r.status}`);
}

export interface BlobInfo {
  pathname: string;
  url: string;
  size: number;
  uploadedAt: string;
}

export async function list(prefix: string): Promise<BlobInfo[]> {
  const { t } = auth();
  const out: BlobInfo[] = [];
  let cursor: string | undefined;
  for (;;) {
    const q = new URLSearchParams({ prefix, limit: "1000", ...(cursor ? { cursor } : {}) });
    const r = await fetch(`${API}?${q}`, { headers: { authorization: `Bearer ${t}`, "x-api-version": API_VERSION } });
    if (!r.ok) throw new BlobError(`blob list ${prefix}: HTTP ${r.status}`);
    const d = await r.json();
    out.push(...(d.blobs ?? []));
    cursor = d.cursor;
    if (!d.hasMore) return out;
  }
}
