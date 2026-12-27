// A server-prepared fixed body can be inspected and solved with the same
// surface tags, symmetry and observation origin as a generated waveguide.
import { api } from "../api";
import type { BemBody } from "./pipeline";

const bodies = new Map<string, Promise<BemBody>>();

export function referenceBody(id: string, tier: string): Promise<BemBody> {
  const key = JSON.stringify([id, tier]);
  const cached = bodies.get(key);
  if (cached) return cached;
  const request = api<BemBody>("/api/bem-mesh", { json: { design: { reference: id }, tier } });
  bodies.set(key, request);
  request.catch(() => {
    if (bodies.get(key) === request) bodies.delete(key);
  });
  if (bodies.size > 6) bodies.delete(bodies.keys().next().value!);
  return request;
}

export function forgetReference(id: string) {
  for (const key of bodies.keys()) if (JSON.parse(key)[0] === id) bodies.delete(key);
}
