// POST /api/cad/build: build a WaveOpt CAD template on the gooey-3d Modal service.
// Request {template, params?, step?, revision?}; response as the local studio's /api/cad/build
// (python/waveopt_studio/cad.py). A `source` field is refused here: see api/_lib/cad.ts.

import { createHash } from "node:crypto";
import { PINNED_ENGINE, cadStatus, checkParams, modalBuild, templateSource } from "../_lib/cad.js";
import { json } from "../_lib/http.js";
import { authConfigured, currentUser } from "../_lib/session.js";

/** The JSON body streamed: STL + STEP in base64 can pass Vercel's 4.5 MB buffered-response cap. */
function streamedJson(data: unknown): Response {
  const bytes = new TextEncoder().encode(JSON.stringify(data));
  const CHUNK = 1 << 20;
  let at = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (at >= bytes.length) return controller.close();
      controller.enqueue(bytes.subarray(at, at + CHUNK));
      at += CHUNK;
    },
  });
  return new Response(body, { headers: { "content-type": "application/json", "cache-control": "no-store", "x-cad-bytes": String(bytes.length) } });
}

export async function POST(request: Request): Promise<Response> {
  const st = cadStatus();
  if (!st.ok) return json({ detail: st.note }, 503);
  if (authConfigured() && !(await currentUser(request).catch(() => null))) {
    return json({ detail: "sign in to build CAD parts on the hosted studio" }, 401);
  }
  let req: any;
  try {
    req = await request.json();
  } catch {
    return json({ detail: "body is not JSON" }, 400);
  }
  if (req?.source !== undefined) {
    return json({ detail: "the hosted studio builds WaveOpt's own CAD templates only; build an edited script with the local studio (scripts/studio.sh)" }, 403);
  }
  let script: string;
  let params: Record<string, number | boolean>;
  try {
    script = templateSource(String(req?.template ?? ""));
    params = checkParams(req?.params);
  } catch (e: any) {
    return json({ detail: e.message }, 400);
  }
  const step = !!req?.step;
  const t0 = Date.now();
  const res = await modalBuild(script, params, step, `${req.template}.js`).catch((e: any) => ({
    ok: false,
    error: { kind: "worker", message: `CAD build service unreachable: ${e?.message ?? e}` },
  }));
  return streamedJson({
    ...res,
    info: undefined,
    revision: req?.revision ?? null,
    source_sha256: createHash("sha256").update(script).digest("hex"),
    template: req.template,
    params,
    step_requested: step,
    engine: (res as any).report?.engine ?? null,
    pinned_engine: PINNED_ENGINE,
    adapter: "hosted",
    proxy_seconds: (Date.now() - t0) / 1000,
  });
}
