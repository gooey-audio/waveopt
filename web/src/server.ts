// What the backend behind /api can do. The local studio server (Python) does
// everything; the hosted (Vercel) build has a few functions (saved designs)
// and runs the BEM solver in the browser; a plain static preview has nothing.
// Probe once at boot and let each panel ask for the feature it needs.

interface Health {
  ok: boolean;
  hosted?: boolean;
  features?: string[];
  notes?: Record<string, string>;
}

let health: Health | null = null;

/** The full local studio server (solver backends, export, uploads, references). */
export function isServerAvailable(): boolean {
  return !!health?.ok && !health.hosted;
}

export function isHosted(): boolean {
  return !!health?.hosted;
}

export function hasFeature(f: string): boolean {
  if (!health?.ok) return false;
  // Older studio servers do not list features: they have them all.
  return health.features ? health.features.includes(f) : !health.hosted;
}

/** Why a feature is missing, for the UI. */
export function featureNote(f: string): string {
  if (hasFeature(f)) return "";
  if (health?.notes?.[f]) return health.notes[f];
  if (health?.hosted) return "not available on the hosted site; run the local studio (scripts/studio.sh)";
  return "needs the local studio server (scripts/studio.sh)";
}

export async function probeServer(): Promise<boolean> {
  try {
    const r = await fetch("/api/health", { headers: { Accept: "application/json" } });
    health = r.ok && (r.headers.get("content-type") ?? "").includes("json") ? await r.json() : null;
  } catch {
    health = null;
  }
  return !!health?.ok;
}
