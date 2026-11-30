// The CAD build adapter, request side. The same request/response shape goes to the local
// studio server (python/waveopt_studio/cad.py: any script) and the hosted build
// (api/cad/build.ts: WaveOpt's own templates with parameter overrides only).

import type { Params } from "./mapping";

export interface CadError {
  kind: string;
  message: string;
  line?: number | null;
  column?: number | null;
}

export interface BuildRequest {
  /** The exact script (local studio). */
  source?: string;
  /** A server-owned template id plus parameter overrides (hosted). */
  template?: string;
  params?: Params;
  step?: boolean;
  revision: number;
}

export interface BuildResponse {
  ok: boolean;
  revision: number | null;
  source_sha256?: string;
  report?: Record<string, any>;
  stl_b64?: string;
  step_b64?: string | null;
  error?: CadError;
  seconds?: number;
  engine?: string | null;
  pinned_engine?: string;
  adapter?: "local" | "hosted";
}

/** POST one build. Transport and HTTP failures come back as `{ok: false, error}` too. */
export async function requestBuild(req: BuildRequest, signal?: AbortSignal): Promise<BuildResponse> {
  let r: Response;
  try {
    r = await fetch("/api/cad/build", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(req), signal });
  } catch (e: any) {
    if (e?.name === "AbortError") throw e;
    return { ok: false, revision: req.revision, error: { kind: "network", message: `CAD build request failed: ${e?.message ?? e}` } };
  }
  let body: any = null;
  try {
    body = await r.json();
  } catch {
    /* not JSON */
  }
  if (!r.ok) return { ok: false, revision: req.revision, error: { kind: `http ${r.status}`, message: body?.detail ?? `HTTP ${r.status}` } };
  if (!body || typeof body.ok !== "boolean") return { ok: false, revision: req.revision, error: { kind: "worker", message: "malformed CAD build response" } };
  // A 200 can still be a failed build.
  if (!body.ok && !body.error) body.error = { kind: "worker", message: "build failed" };
  return body as BuildResponse;
}

export async function sha256(text: string): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(d), (b) => b.toString(16).padStart(2, "0")).join("");
}
