// What the backend behind /api can do. The local studio server (Python) does
// everything; the hosted (Vercel) build has a few functions (saved designs)
// and runs the BEM solver in the browser; a plain static preview has nothing.
// Probe once at boot and let each panel ask for the feature it needs. On the
// hosted build the probe also asks who is signed in (/api/me).

interface Health {
  ok: boolean;
  hosted?: boolean;
  features?: string[];
  notes?: Record<string, string>;
}

export interface User {
  email: string;
  name: string | null;
  picture: string | null;
}

let health: Health | null = null;
let me: { user: User | null; flags: string[] } = { user: null, flags: [] };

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

/** A feature the backend lists explicitly (experimental ones are never implied by an older server). */
export function hasExplicitFeature(f: string): boolean {
  return !!health?.ok && !!health.features?.includes(f);
}

/** Why a feature is missing, for the UI. */
export function featureNote(f: string): string {
  if (f === "cad" ? hasExplicitFeature(f) : hasFeature(f)) return "";
  if (health?.notes?.[f]) return health.notes[f];
  if (health?.hosted) return "not available on the hosted site; run the local studio (scripts/studio.sh)";
  return "needs the local studio server (scripts/studio.sh)";
}

/** The signed-in user on the hosted build; null when signed out or not hosted. */
export function currentUser(): User | null {
  return me.user;
}

/** Features still in progress, switched on per account (user_flags). */
export const FLAGS = { enclosure: "enclosure", design: "design", acousticField: "acoustic-field" } as const;

/**
 * A feature flag. On the hosted build it comes from the signed-in account
 * (/api/me); the local studio and a plain preview have every flag on except
 * the account-only acoustic field preview, which always requires hosted identity.
 */
export function hasFlag(f: string): boolean {
  if (f === FLAGS.acousticField) return isHosted() && !!me.user && me.flags.includes(f);
  return !isHosted() || me.flags.includes(f);
}

/** Hosted saved designs need a signed-in user; the local studio has no accounts. */
export function needsSignIn(): boolean {
  return isHosted() && hasFeature("accounts") && !me.user;
}

async function getJson<T>(path: string): Promise<T | null> {
  const r = await fetch(path, { headers: { Accept: "application/json" } });
  return r.ok && (r.headers.get("content-type") ?? "").includes("json") ? r.json() : null;
}

export async function probeServer(): Promise<boolean> {
  try {
    health = await getJson<Health>("/api/health");
  } catch {
    health = null;
  }
  me = { user: null, flags: [] };
  if (health?.hosted && hasFeature("accounts")) {
    try {
      const m = await getJson<{ user: User | null; flags: string[] }>("/api/me");
      if (m) me = { user: m.user ?? null, flags: m.flags ?? [] };
    } catch {
      /* signed out */
    }
  }
  return !!health?.ok;
}

/** The preparation entry point fails closed even if the UI was previously authorized. */
export async function requireAcousticFieldAccess(signal: AbortSignal): Promise<void> {
  if (!hasFlag(FLAGS.acousticField)) throw new Error("Acoustic field preview is not available for this account");
  const response = await fetch("/api/acoustic-field", { signal, cache: "no-store", credentials: "same-origin" });
  if (!response.ok || (await response.json()).allowed !== true) throw new Error("Acoustic field preview is not available for this account");
}
