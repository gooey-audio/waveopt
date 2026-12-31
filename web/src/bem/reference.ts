// A fixed body can be inspected and solved with the same surface tags,
// symmetry and observation origin as a generated waveguide. Imported meshes
// are prepared in this browser; the shared reference horns, and meshes imported
// before that, by the local studio server.
import { api } from "../api";
import { run } from "../import/client";
import { loadImport } from "../import/store";
import type { ImportedPart } from "../import/tasks";
import { isServerAvailable } from "../server";
import type { BemBody } from "./pipeline";

const bodies = new Map<string, Promise<BemBody>>();

/** The import with this id, or null when the server has to have it. */
async function imported(id: string): Promise<ImportedPart | null> {
  if (!id.startsWith("import-")) return null;
  const part = await loadImport(id);
  if (!part && !isServerAvailable()) throw new Error("this mesh was imported in another browser: import the file here to use it");
  return part;
}

export function referenceBody(id: string, tier: string): Promise<BemBody> {
  const key = JSON.stringify([id, tier]);
  const cached = bodies.get(key);
  if (cached) return cached;
  const request = imported(id).then((part) => (part ? run("bem", part, tier) : api<BemBody>("/api/bem-mesh", { json: { design: { reference: id }, tier } })));
  bodies.set(key, request);
  request.catch(() => {
    if (bodies.get(key) === request) bodies.delete(key);
  });
  if (bodies.size > 6) bodies.delete(bodies.keys().next().value!);
  return request;
}

/** The whole body, for the 3D view. */
export async function referencePreview(id: string): Promise<{ positions: ArrayLike<number>; indices: ArrayLike<number>; tags: ArrayLike<number> }> {
  const part = await imported(id);
  return part ? run("preview", part) : api(`/api/references/${encodeURIComponent(id)}/mesh`);
}

export function forgetReference(id: string) {
  for (const key of bodies.keys()) if (JSON.parse(key)[0] === id) bodies.delete(key);
}
