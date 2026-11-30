// Hosted CAD builds (experimental, docs/cad.md): a server-side adapter for the gooey-3d Modal
// build API (gooey-audio/3d studio/hosted/CONTRACT.md, `POST /build`).
//
// The Modal worker evaluates part scripts as JavaScript modules with no sandbox of their own,
// and a bearer token on this proxy is not isolation. So the hosted build only runs WaveOpt's
// own templates (cad/templates/*.js, bundled with the function), with numeric or boolean
// parameter overrides that the engine checks against the template's paramRanges. Custom
// scripts are built by the local studio server only.

import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** The engine this experiment is pinned to; the Modal deployment reports what ran. */
export const PINNED_ENGINE = "gooey-cad 0.3.0 (worker protocol 1)";
export const TEMPLATES = ["waveopt-round"] as const;
export type TemplateId = (typeof TEMPLATES)[number];

/** Server-side switch: on only where WAVEOPT_CAD=1 (local dev and the PR preview), off in production by default. */
export function cadStatus(): { ok: boolean; note: string } {
  if (!["1", "true", "on", "yes"].includes((process.env.WAVEOPT_CAD ?? "").toLowerCase())) {
    return { ok: false, note: "the CAD experiment is switched off on this deployment (WAVEOPT_CAD is not 1)" };
  }
  if (!process.env.MODAL_API_URL || !process.env.STUDIO_MODAL_TOKEN) {
    return { ok: false, note: "the CAD build service is not configured on this deployment (MODAL_API_URL, STUDIO_MODAL_TOKEN)" };
  }
  return { ok: true, note: "" };
}

export function templateSource(id: string): string {
  if (!(TEMPLATES as readonly string[]).includes(id)) throw new Error(`unknown CAD template ${JSON.stringify(id)}`);
  // Vercel bundles cad/templates (vercel.json includeFiles) under the project root, the cwd;
  // elsewhere (tests, other cwds) the repo checkout next to this module.
  const dirs = [path.join(process.cwd(), "cad", "templates"), fileURLToPath(new URL("../../cad/templates/", import.meta.url))];
  const file = dirs.map((d) => path.join(d, `${id}.js`)).find((f) => existsSync(f));
  if (!file) throw new Error(`CAD template ${id} is missing from this deployment`);
  return readFileSync(file, "utf8");
}

/** Plain parameter overrides: names are identifiers, values finite numbers or booleans. */
export function checkParams(raw: unknown): Record<string, number | boolean> {
  if (raw === undefined || raw === null) return {};
  if (typeof raw !== "object" || Array.isArray(raw)) throw new Error("`params` must be an object");
  const out: Record<string, number | boolean> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(k)) throw new Error(`bad parameter name ${JSON.stringify(k)}`);
    if (typeof v === "boolean" || (typeof v === "number" && Number.isFinite(v))) out[k] = v;
    else throw new Error(`parameter ${k} must be a finite number or a boolean`);
  }
  return out;
}

export interface ModalBuild {
  ok: boolean;
  report?: Record<string, unknown>;
  stl_b64?: string;
  step_b64?: string | null;
  error?: { kind: string; message: string; line?: number | null; column?: number | null };
  info?: unknown;
  seconds?: number;
}

/** One build on Modal. HTTP 200 can still carry `{ok: false, error}`: callers check `ok`. */
export async function modalBuild(script: string, params: Record<string, unknown>, step: boolean, filename: string): Promise<ModalBuild> {
  const url = `${process.env.MODAL_API_URL!.replace(/\/$/, "")}/build`;
  const res = await fetch(url, {
    method: "POST",
    headers: { authorization: `Bearer ${process.env.STUDIO_MODAL_TOKEN}`, "content-type": "application/json" },
    body: JSON.stringify({ script, params, filename, step }),
    signal: AbortSignal.timeout(80_000),
  });
  const text = await res.text();
  if (!res.ok) return { ok: false, error: { kind: "worker", message: `CAD build service: HTTP ${res.status} ${text.slice(0, 300)}` } };
  let body: ModalBuild;
  try {
    body = JSON.parse(text);
  } catch {
    return { ok: false, error: { kind: "worker", message: "CAD build service: response is not JSON" } };
  }
  if (typeof body !== "object" || body === null || typeof body.ok !== "boolean") {
    return { ok: false, error: { kind: "worker", message: "CAD build service: malformed response" } };
  }
  if (!body.ok && !body.error) body.error = { kind: "worker", message: "build failed without an error" };
  if (body.ok && typeof body.stl_b64 !== "string") return { ok: false, error: { kind: "worker", message: "CAD build service: no mesh in the response" } };
  return body;
}
