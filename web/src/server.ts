// The studio server is optional: the hosted (static) build has no solver, exporter or
// saved-design storage. Probe it once at boot and let the panels stay quiet if it is absent.

let available = false;

export function isServerAvailable(): boolean {
  return available;
}

export async function probeServer(): Promise<boolean> {
  try {
    const r = await fetch("/api/health", { headers: { Accept: "application/json" } });
    available = r.ok && (r.headers.get("content-type") ?? "").includes("json");
  } catch {
    available = false;
  }
  return available;
}
