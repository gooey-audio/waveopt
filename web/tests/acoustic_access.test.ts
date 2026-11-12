import { afterEach, expect, it, vi } from "vitest";
afterEach(() => vi.unstubAllGlobals());
async function access(user: any, flags: string[], hosted = true, failIdentity = false) {
  vi.resetModules();
  const fetch = vi.fn(async (url: string) => {
    if (url === "/api/health") return Response.json({ ok: true, hosted, features: ["accounts"] });
    if (url === "/api/me") {
      if (failIdentity) throw new Error("offline");
      return Response.json({ user, flags });
    }
    return Response.json({ allowed: true });
  });
  vi.stubGlobal("fetch", fetch);
  const server = await import("../src/server");
  await server.probeServer();
  return { server, fetch };
}
it("requires hosted authenticated eligibility and defaults to hidden on identity failures", async () => {
  for (const [user, flags, hosted, fail] of [
    [null, [], true, false], [{email:"ann@example.com"}, [], true, false],
    [null, [], false, false], [{email:"brian@brianhurlow.com"}, ["acoustic-field"], true, true],
  ] as const) {
    const {server,fetch} = await access(user, [...flags], hosted, fail);
    expect(server.hasFlag(server.FLAGS.acousticField)).toBe(false);
    await expect(server.requireAcousticFieldAccess(new AbortController().signal)).rejects.toThrow(/not available/);
    expect(fetch.mock.calls.some(([url]) => url === "/api/acoustic-field")).toBe(false);
  }
});
it("rechecks server authorization before preparation, including session revocation", async () => {
  const {server,fetch} = await access({email:"brian@brianhurlow.com"}, ["acoustic-field"]);
  expect(server.hasFlag(server.FLAGS.acousticField)).toBe(true);
  await expect(server.requireAcousticFieldAccess(new AbortController().signal)).resolves.toBeUndefined();
  fetch.mockResolvedValueOnce(Response.json({ detail:"Not found" }, {status:404}));
  await expect(server.requireAcousticFieldAccess(new AbortController().signal)).rejects.toThrow(/not available/);
});
