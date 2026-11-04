// The Vercel side of the hosted studio: /api/designs on a (fake) private Blob
// store, /api/health and the admin-password middleware.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { existsSync } from "node:fs";
import { GET as list } from "../../api/designs/index";
import { DELETE as del, PUT as put } from "../../api/designs/[name]";
import { GET as health } from "../../api/health";
import middleware from "../../middleware";

const TOKEN = "vercel_blob_rw_StoreID123_secret";
const STORE = "https://storeid123.private.blob.vercel-storage.com/";

/** In-memory Blob REST API: put / list / get / delete. */
function fakeBlob() {
  const data = new Map<string, string>();
  return {
    data,
    fetch: vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input));
      const auth = new Headers(init.headers).get("authorization");
      if (auth !== `Bearer ${TOKEN}`) return new Response("forbidden", { status: 403 });
      if (url.origin === "https://blob.vercel-storage.com") {
        if (init.method === "PUT") {
          expect(new Headers(init.headers).get("x-vercel-blob-access")).toBe("private");
          data.set(url.searchParams.get("pathname")!, String(init.body));
          return Response.json({});
        }
        if (url.pathname === "/delete") {
          for (const u of JSON.parse(String(init.body)).urls) data.delete(decodeURIComponent(u.slice(STORE.length)));
          return Response.json({});
        }
        const prefix = url.searchParams.get("prefix") ?? "";
        return Response.json({ blobs: [...data.keys()].filter((k) => k.startsWith(prefix)).map((pathname) => ({ pathname })), hasMore: false });
      }
      const path = decodeURIComponent(url.pathname.slice(1));
      return data.has(path) ? new Response(data.get(path)) : new Response("not found", { status: 404 });
    }),
  };
}

const req = (path: string, init: RequestInit = {}) => new Request(`https://studio.example${path}`, init);

describe("/api/designs on Blob", () => {
  let blob: ReturnType<typeof fakeBlob>;
  beforeEach(() => {
    blob = fakeBlob();
    vi.stubGlobal("fetch", blob.fetch);
    vi.stubEnv("BLOB_READ_WRITE_TOKEN", TOKEN);
    vi.stubEnv("WAVEOPT_BLOB_TOKEN", "");
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("saves, lists, loads and deletes", async () => {
    blob.data.set("waveopt/designs/broken.json", "{");
    blob.data.set("waveopt/references/manifest.json", "{}");
    const r = await put(req("/api/designs/My%20horn%20(v2)!", { method: "PUT", body: JSON.stringify({ name: "My horn", depth: 80 }) }));
    expect(await r.json()).toEqual({ ok: true, name: "My horn v2" });
    expect(JSON.parse(blob.data.get("waveopt/designs/My horn v2.json")!)).toEqual({ name: "My horn", depth: 80 });
    expect(await (await list()).json()).toEqual([{ name: "My horn v2", design: { name: "My horn", depth: 80 } }]);
    expect((await del(req("/api/designs/My%20horn%20v2", { method: "DELETE" }))).status).toBe(200);
    expect(await (await list()).json()).toEqual([]);
  });

  it("rejects bad names and bodies", async () => {
    expect((await put(req("/api/designs/!!", { method: "PUT", body: "{}" }))).status).toBe(400);
    expect((await put(req("/api/designs/a", { method: "PUT", body: "[1]" }))).status).toBe(400);
    expect((await put(req("/api/designs/a", { method: "PUT", body: "nope" }))).status).toBe(400);
  });

  it("says why when no store is connected", async () => {
    vi.stubEnv("BLOB_READ_WRITE_TOKEN", "");
    const r = await list();
    expect(r.status).toBe(503);
    expect((await r.json()).detail).toMatch(/BLOB_READ_WRITE_TOKEN/);
    const h = await health().json();
    expect(h).toMatchObject({ ok: true, hosted: true, features: ["export"] });
    expect(h.notes.designs).toMatch(/Blob store/);
  });

  it("health lists designs with a token", async () => {
    expect(await health().json()).toMatchObject({ hosted: true, features: ["export", "designs"] });
  });
});

// Needs the Node wasm glue that scripts/vercel-build.sh generates; skipped
// until it has been built.
const exportWasm = new URL("../../api/_lib/wasm/horn_wasm.cjs", import.meta.url);
const duringExport = existsSync(exportWasm) ? describe : describe.skip;

duringExport("/api/export/stl", () => {
  it("writes a binary STL with the mounting holes cut", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const design = JSON.parse(wasm.presets_json())[0];

    const r = await POST(req("/api/export/stl?split=1", { method: "POST", body: JSON.stringify(design) }));
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("model/stl");
    expect(r.headers.get("content-disposition")).toMatch(/^attachment; filename=".+\.stl"$/);

    const report = JSON.parse(r.headers.get("x-print-report")!);
    expect(report.holes).toBeGreaterThan(0);
    expect(report.watertight).toBe(true);

    const stl = new Uint8Array(await r.arrayBuffer());
    const triangles = new DataView(stl.buffer).getUint32(80, true);
    expect(stl.length).toBe(84 + 50 * triangles);
    expect(triangles).toBe(report.triangles);
    expect(new TextDecoder().decode(stl.slice(0, 80)).trimEnd()).toBe("WaveOpt Studio waveguide (mm)");
  }, 60_000);

  it("writes the fine print tier on request and rejects unknown tiers", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const design = JSON.parse(wasm.presets_json())[0];
    const post = (q: string) => POST(req(`/api/export/stl?${q}`, { method: "POST", body: JSON.stringify(design) }));

    const preview = JSON.parse((await post("split=1")).headers.get("x-print-report")!);
    expect(preview.tier).toBe("preview");
    const r = await post("split=1&tier=print");
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("model/stl");
    const report = JSON.parse(r.headers.get("x-print-report")!);
    expect(report.tier).toBe("print");
    expect(report.watertight).toBe(true);
    expect(report.genus).toBe(preview.genus);
    expect(report.triangles).toBeGreaterThan(5 * preview.triangles);
    const stl = new Uint8Array(await r.arrayBuffer());
    expect(stl.length).toBe(84 + 50 * report.triangles);

    const halves = await post("split=2&tier=print");
    expect(halves.status).toBe(200);
    expect(JSON.parse(halves.headers.get("x-print-report")!).tier).toBe("print");

    const bad = await post("split=1&tier=bogus");
    expect(bad.status).toBe(422);
    expect((await bad.json()).detail).toMatch(/tier/);
  }, 120_000);

  it("prints right-hand driver threads between the minor and major bore", async () => {
    const { buildSolid, holeSolid, manifold, threadSolid } = await import("../../api/_lib/print");
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const M = await manifold();
    const design = JSON.parse(wasm.presets_json())[0];
    design.print.driver.hole_style = "thread";
    design.print.driver.thread_diameter = 6;
    const { solid, info } = buildSolid(M, design);
    expect(String(solid.status())).toContain("NoError");
    const holes = info.holes.filter((h: any) => h.kind === "driver");
    expect(holes.length).toBe(design.print.driver.bolt_count);
    // Each blind thread is a dent, not a tunnel: the body keeps its bore.
    expect(solid.genus()).toBeGreaterThanOrEqual(1);
    solid.delete();

    const h = holes[0];
    const [major, pitch] = h.thread!;
    const height = h.z1 - h.z0;
    const cut = holeSolid(M, h);
    const vol = cut.volume();
    cut.delete();
    const cyl = (d: number) => (Math.PI * d * d * height) / 4;
    expect(vol).toBeGreaterThan(cyl(h.diameter));
    expect(vol).toBeLessThan(cyl(major) + 20);

    // Right-hand: the deepest groove turns +θ (anticlockwise seen from the
    // mouth) going up by a quarter pitch.
    const thread = threadSolid(M, h.diameter, major, pitch, 4 * pitch);
    const peak = (z: number) => {
      const pts = thread.slice(z).toPolygons().flat();
      const p = pts.reduce((a, b) => (Math.hypot(...b) > Math.hypot(...a) ? b : a));
      return Math.atan2(p[1], p[0]);
    };
    const turn = ((peak(1.25 * pitch) - peak(pitch) + 3 * Math.PI) % (2 * Math.PI)) - Math.PI;
    expect(turn).toBeCloseTo(Math.PI / 2, 1);
    thread.delete();
  }, 60_000);

  it("joins legs and fills a flat base or plinth without voids", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const design = JSON.parse(wasm.presets_json())[0];
    const report = async (base: string) => {
      const d = structuredClone(design);
      d.print.base = { kind: base };
      const r = await POST(req("/api/export/stl?split=1", { method: "POST", body: JSON.stringify(d) }));
      expect(r.status).toBe(200);
      return JSON.parse(r.headers.get("x-print-report")!);
    };
    const none = await report("none");
    for (const base of ["flat", "plinth", "legs"]) {
      const rep = await report(base);
      expect(rep.base).toBe(base);
      expect(rep.final_volume_cm3).toBeGreaterThan(none.final_volume_cm3 + 20);
      // Faceplate holes stop at the plate over a base, so the genus can only drop.
      expect(rep.genus).toBeLessThanOrEqual(none.genus);
      expect(rep.genus).toBeGreaterThanOrEqual(1);
    }
  }, 60_000);

  it("ships a stand or bracket drawings with the body, and carves a box", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const { unzipSync } = await import("fflate");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const design = JSON.parse(wasm.presets_json())[0];
    const post = (base: Record<string, unknown>, split = 1) => {
      const d = structuredClone(design);
      d.name = "kit";
      d.print.base = base;
      return POST(req(`/api/export/stl?split=${split}`, { method: "POST", body: JSON.stringify(d) }));
    };

    const stand = await post({ kind: "stand" });
    expect(stand.status).toBe(200);
    expect(stand.headers.get("content-type")).toBe("application/zip");
    expect(stand.headers.get("content-disposition")).toBe('attachment; filename="kit-kit.zip"');
    const rep = JSON.parse(stand.headers.get("x-print-report")!);
    expect(rep.extras.stand).toMatchObject({ pieces: 1, genus: 2 });
    expect(rep.axis_height_mm).toBeGreaterThan(0);
    expect(Object.keys(unzipSync(new Uint8Array(await stand.arrayBuffer()))).sort()).toEqual(["kit-stand.stl", "kit.stl"]);

    const brackets = await post({ kind: "brackets" }, 2);
    expect(brackets.status).toBe(200);
    const files = unzipSync(new Uint8Array(await brackets.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual(["kit-brackets.dxf", "kit-brackets.svg", "kit-half-L.stl", "kit-half-R.stl"]);
    expect(new TextDecoder().decode(files["kit-brackets.svg"]).startsWith("<svg")).toBe(true);

    const box = await post({ kind: "box" });
    expect(box.headers.get("content-type")).toBe("model/stl");
    const boxRep = JSON.parse(box.headers.get("x-print-report")!);
    expect(boxRep.base).toBe("box");
    expect(boxRep.genus).toBe(1);
  }, 120_000);

  it("refuses enclosures and invalid splits", async () => {
    const { POST } = await import("../../api/export/stl");
    const body = (design: unknown, split = 1) => POST(req(`/api/export/stl?split=${split}`, { method: "POST", body: JSON.stringify(design) }));
    expect((await body({ kind: "enclosure" })).status).toBe(400);
    expect((await body({ name: "x" }, 3)).status).toBe(422);
    expect((await body({ name: "x" }, "moulds" as any)).status).toBe(422);
    expect((await body({ name: "x" }, "mould8" as any)).status).toBe(422);
  });

  it("zips halves and quarters with seam keys", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const { unzipSync } = await import("fflate");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const design = JSON.parse(wasm.presets_json())[0];

    for (const [split, names] of [
      [2, ["half-L", "half-R"]],
      [4, ["quarter-1", "quarter-2", "quarter-3", "quarter-4"]],
    ] as const) {
      const r = await POST(req(`/api/export/stl?split=${split}`, { method: "POST", body: JSON.stringify(design) }));
      expect(r.status).toBe(200);
      expect(r.headers.get("content-type")).toBe("application/zip");
      expect(r.headers.get("content-disposition")).toBe(`attachment; filename="Tritonia-like-tuned-${split === 2 ? "halves" : "quarters"}.zip"`);

      const report = JSON.parse(r.headers.get("x-print-report")!);
      expect(Object.keys(report.parts).sort()).toEqual([...names].sort());
      expect(report.pins).toMatchObject({ key: "pegs", diameter: 4, depth_each_side: 8, fit: 0.25 });
      expect(report.pins.count).toBeGreaterThan(0);
      expect(report.split).toBe(split);

      const files = unzipSync(new Uint8Array(await r.arrayBuffer()));
      expect(Object.keys(files).length).toBe(names.length);
      for (const name of names) {
        const stl = files[`Tritonia-like-tuned-${name}.stl`];
        expect(stl).toBeTruthy();
        expect(new TextDecoder().decode(stl.slice(0, 80)).trimEnd()).toBe("WaveOpt Studio waveguide (mm)");
        expect(report.parts[name].fits_bed).toBe(true);
      }
    }
  }, 120_000);

  it("exports a rolled lip whole and in halves", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const design = JSON.parse(wasm.presets_json()).find((d: any) => d.name.startsWith("Free-standing round"));
    expect(design.faceplate.style).toBe("roundover");
    const post = (split: number | string) => POST(req(`/api/export/stl?split=${split}`, { method: "POST", body: JSON.stringify(design) }));

    const whole = await post(1);
    expect(whole.status).toBe(200);
    const report = JSON.parse(whole.headers.get("x-print-report")!);
    expect(report.watertight).toBe(true);
    // No faceplate holes: the driver inserts are blind, so just the bore.
    expect(report.genus).toBe(1);

    const halves = await post(2);
    expect(halves.status).toBe(200);
    const parts = JSON.parse(halves.headers.get("x-print-report")!).parts;
    expect(Object.values(parts).every((p: any) => p.valid)).toBe(true);
  }, 120_000);

  it("quarters with each seam key, older designs without print.seam included", async () => {
    const { POST } = await import("../../api/export/stl");
    const { createRequire } = await import("node:module");
    const { unzipSync } = await import("fflate");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const preset = JSON.parse(wasm.presets_json())[0];

    const volumes: Record<string, number> = {};
    for (const key of ["dowels", "pegs", "rail", undefined]) {
      const design = structuredClone(preset);
      if (key) design.print.seam = { key };
      else delete design.print.seam; // a design saved before seam keys existed
      const r = await POST(req("/api/export/stl?split=4", { method: "POST", body: JSON.stringify(design) }));
      expect(r.status).toBe(200);
      const report = JSON.parse(r.headers.get("x-print-report")!);
      expect(report.pins.key).toBe(key ?? "pegs");
      expect(report.pins.fit).toBe(0.25);
      if (key === "rail") {
        expect(report.rails).toBeGreaterThan(0);
      } else {
        expect(report.rails).toBe(0);
        expect(report.pins.count).toBeGreaterThan(0);
      }
      const files = unzipSync(new Uint8Array(await r.arrayBuffer()));
      expect(Object.keys(files).filter((f) => f.endsWith(".stl")).length).toBe(4);
      for (const [name, part] of Object.entries<any>(report.parts)) {
        expect(part.valid, name).toBe(true);
        expect(part.volume_cm3, name).toBeGreaterThan(0);
      }
      volumes[key ?? "default"] = Object.values<any>(report.parts).reduce((n, p) => n + p.volume_cm3, 0);
    }
    // Pegs fill most of their sockets again; dowel sockets stay empty.
    expect(volumes.pegs).toBeGreaterThan(volumes.dowels);
    expect(volumes.default).toBeCloseTo(volumes.pegs, 6);
  }, 180_000);
});

duringExport("seam keys (api/_lib/split)", () => {
  it("places C4 keys by quarter turns with the male side turned along", async () => {
    const { manifold, buildSolid } = await import("../../api/_lib/print");
    const { placeKeys, seamSettings } = await import("../../api/_lib/split");
    const M = await manifold();
    const design = {
      rim: { shape: "superellipse", width: 200, height: 200, exponent: 8 },
      depth: 70,
      profile: { coverage_mode: "auto", guide_fraction: 0.9, os_k: 0.3, term_s: 0.4, term_s_hv: 0.0, term_n: 4.7 },
      creases: [{ kind: "signed", harmonic: 4, amplitude_deg: -3, sharpness: 5, phase_deg: 20 }],
      crease_twist_deg: 45,
      flutes: { count: 16, depth: 2, sharpness: 2, start: 0, end: 0.9 },
      faceplate: { hole_count: 8 },
      print: { wall: 10, driver: { bolt_count: 4, bolt_circle: 76, angle_deg: 45 }, seam: { key: "rail" } },
    };
    const { solid } = buildSolid(M, design);
    const keys = placeKeys(M, solid, ["x", "y"], seamSettings(design), true);
    solid.delete();
    expect(keys.rails.x.length).toBe(2);
    expect(keys.rails.y.length).toBe(2);
    // y seam: w = -y, x seam: w = +x. The base rail (y seam, x > 0) is male +1,
    // so the copies on the +y, -x, -y half-seams are +1, -1, -1.
    const male = (seam: "x" | "y", sign: number) =>
      keys.rails[seam].find((r) => Math.sign(seam === "y" ? r.points[0][0] : r.points[0][1]) === sign)!.male;
    expect([male("y", 1), male("x", 1), male("y", -1), male("x", -1)]).toEqual([1, 1, -1, -1]);
  }, 120_000);
});

// The TPU casting mould: a core and two bolted halves (or four core quarters
// and four quadrants) that together with the cast fill the mould envelope,
// slide off along their pull directions, and download as print-ready STLs.
duringExport("TPU casting mould", () => {
  const preset = async (name: RegExp) => {
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    return JSON.parse(wasm.presets_json()).find((d: any) => name.test(d.name));
  };

  it("fills the envelope exactly and releases", async () => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    // ES-800-like: deep and plain, every piece slides straight off on the y seam.
    const { parts, cast, envelope, seam, report } = buildMould(M, await preset(/^ES-800/));
    expect(parts.map(([n]) => n)).toEqual(["core", "half-R", "half-L"]);
    expect(seam).toBe("y");
    for (const [name, m] of parts) {
      expect(String(m.status())).toContain("NoError");
      expect(report.pieces[name]).toBe(1);
      expect(report.release[name].locked).toBe(false);
    }

    // No two solids overlap, and together they fill the envelope less only
    // the bolt holes, nut pockets and vents.
    const solids = [...parts.map(([, m]) => m), cast];
    for (let a = 0; a < solids.length; a++)
      for (let b = a + 1; b < solids.length; b++) expect(solids[a].intersect(solids[b]).volume()).toBeLessThan(1);
    const filled = M.Manifold.union(solids);
    const voids = envelope.volume() - filled.volume();
    expect(voids).toBeGreaterThan(0);
    expect(voids).toBeLessThan(0.01 * envelope.volume());

    expect(report.concrete.volume_cm3).toBeCloseTo(cast.volume() / 1000, 6);
    expect(report.bolts.seam.count).toBeGreaterThanOrEqual(4);
    expect(report.holes_drill.length).toBe(4); // the driver inserts open on the rear face
  }, 120_000);

  it("casts the faceplate holes in, vents the faceplate and reports undercuts", async () => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const flat = buildMould(M, await preset(/^Tritonia-like/));
    expect(flat.report.holes_cast).toBe(8);
    expect(flat.report.pour.vents).toBeGreaterThan(4);
    expect(flat.report.pieces.core).toBe(1); // pins fused to the slab

    // A dome tweeter's pocket is wider than the bore: the core cannot come out.
    const dome = buildMould(M, await preset(/^Dome tweeter/));
    expect(dome.report.release.core.locked).toBe(true);
    expect(dome.report.release.core.undercut_cm3_per_mm).toBeGreaterThan(1);
  }, 120_000);

  it("downloads a zip of print-ready parts", async () => {
    const { POST } = await import("../../api/export/stl");
    const { unzipSync } = await import("fflate");
    const design = await preset(/^Compact XS/);
    const r = await POST(req("/api/export/stl?split=mould", { method: "POST", body: JSON.stringify(design) }));
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("application/zip");
    const stem = r.headers.get("content-disposition")!.match(/filename="(.+)-tpu-mould\.zip"/)![1];

    const report = JSON.parse(r.headers.get("x-print-report")!);
    expect(Object.keys(report.parts).sort()).toEqual(["core", "half-L", "half-R"]);
    const files = unzipSync(new Uint8Array(await r.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual(
      ["core", "half-L", "half-R"].map((n) => `${stem}-mould-${n}.stl`).concat(`${stem}-mould-README.txt`).sort(),
    );
    for (const n of ["core", "half-L", "half-R"]) {
      const stl = files[`${stem}-mould-${n}.stl`];
      expect(stl.length).toBe(84 + 50 * new DataView(stl.buffer, stl.byteOffset).getUint32(80, true));
      expect(report.parts[n].valid).toBe(true);
      expect(report.parts[n].fits_bed).toBe(true);
    }
    expect(new TextDecoder().decode(files[`${stem}-mould-README.txt`])).toMatch(/M5/);
    expect(report.split).toBe(2);
  }, 120_000);

  const QUADS = [1, 2, 3, 4].map((i) => `core-${i}`).concat([1, 2, 3, 4].map((i) => `quad-${i}`));
  const SIGNS = [
    [1, 1],
    [-1, 1],
    [-1, -1],
    [1, -1],
  ];

  it("cuts quadrants that fill the envelope, are held down and release", async () => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const { parts, cast, envelope, seam, report } = buildMould(M, await preset(/^ES-800/), undefined, 4);
    expect(parts.map(([n]) => n)).toEqual(QUADS);
    expect(seam).toBe("xy");
    expect(report.split).toBe(4);
    for (const [name, m] of parts) {
      expect(String(m.status())).toContain("NoError");
      expect(report.pieces[name]).toBe(1);
      expect(report.release[name].locked).toBe(false);
    }

    const solids = [...parts.map(([, m]) => m), cast];
    for (let a = 0; a < solids.length; a++)
      for (let b = a + 1; b < solids.length; b++) {
        const both = solids[a].intersect(solids[b]);
        expect(both.volume()).toBeLessThan(1);
        both.delete();
      }
    const filled = M.Manifold.union(solids);
    const voids = envelope.volume() - filled.volume();
    filled.delete();
    expect(voids).toBeGreaterThan(0);
    expect(voids).toBeLessThan(0.01 * envelope.volume());

    expect(report.bolts.seam.count).toBeGreaterThanOrEqual(8);
    expect(report.bolts.base.count).toBe(8);
    SIGNS.forEach(([sx, sy], i) => {
      expect(report.bolts.base.sites.filter(([x, y]: number[]) => x * sx > 0 && y * sy > 0).length).toBe(2);
      const r = report.release[`quad-${i + 1}`];
      expect(r.pull[0] * sx + r.pull[1] * sy).toBeGreaterThan(0);
      expect(r.overlap_5mm_cm3).toBeLessThanOrEqual(Math.min(...(Object.values(r.pulls_tried) as number[])) + 1e-3);
      expect(report.release[`core-${i + 1}`].pull).toEqual([0, 0, 1]);
    });
    expect(report.holes_drill.length).toBe(4);
    for (const m of [...parts.map(([, m]) => m), cast, envelope]) m.delete();
  }, 120_000);

  it("quadrants fit a bed the halves do not", async () => {
    const { manifold } = await import("../../api/_lib/print");
    const { exportMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const seos = await preset(/^Elliptical shallow/);
    const design = { ...seos, print: { ...seos.print, bed: [256, 256, 256] } };
    const halves = exportMould(M, design, "s").report;
    const quads = exportMould(M, design, "s", 4).report;
    const parts = (rep: any) => Object.values(rep.parts) as { size_mm: number[]; fits_bed: boolean; valid: boolean }[];
    const side = (rep: any) => Math.max(...parts(rep).map((p) => Math.max(p.size_mm[0], p.size_mm[1])));
    expect(parts(halves).every((p) => p.fits_bed)).toBe(false);
    expect(parts(quads).every((p) => p.fits_bed && p.valid)).toBe(true);
    expect(side(quads)).toBeLessThan(0.75 * side(halves));
  }, 120_000);

  it("downloads a zip of print-ready quadrants", async () => {
    const { POST } = await import("../../api/export/stl");
    const { unzipSync } = await import("fflate");
    const design = await preset(/^Compact XS/);
    const r = await POST(req("/api/export/stl?split=mould4", { method: "POST", body: JSON.stringify(design) }));
    expect(r.status).toBe(200);
    const stem = r.headers.get("content-disposition")!.match(/filename="(.+)-tpu-mould-quadrants\.zip"/)![1];
    const report = JSON.parse(r.headers.get("x-print-report")!);
    expect(report.split).toBe(4);
    expect(Object.keys(report.parts).sort()).toEqual([...QUADS].sort());
    const files = unzipSync(new Uint8Array(await r.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual(QUADS.map((n) => `${stem}-mould-${n}.stl`).concat(`${stem}-mould-README.txt`).sort());
    for (const n of QUADS) {
      expect(report.parts[n].valid).toBe(true);
      expect(report.parts[n].fits_bed).toBe(true);
    }
    const text = new TextDecoder().decode(files[`${stem}-mould-README.txt`]);
    expect(text).toMatch(/\(quadrants\)/);
    expect(text).toMatch(/quad-1 diagonal \(\+x \+y\)/);
  }, 120_000);

  // A cradle stand casts upside down in one TPU cup next to the body mould.
  it("adds a one-piece cup for a cradle stand", async () => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould, CUP } = await import("../../api/_lib/mould");
    const M = await manifold();
    const design = await preset(/cradle stand/);
    const { parts, cast, envelope, extras, report } = buildMould(M, design);
    expect(extras.map((e) => e.name)).toEqual(["stand"]);
    const { cup, cast: stand } = extras[0];
    const r = report.extras.stand;
    expect(String(cup.status())).toContain("NoError");
    expect(r.pieces).toBe(1);
    expect(r.release.locked).toBe(false);
    expect(r.release.overlap_5mm_cm3).toBeLessThan(1e-3);
    const both = cup.intersect(stand);
    expect(both.volume()).toBeLessThan(1);
    expect(cup.boundingBox().min[2]).toBeCloseTo(0, 6);
    expect(stand.boundingBox().max[2]).toBeCloseTo(cup.boundingBox().max[2], 6);
    expect(stand.boundingBox().min[2]).toBeCloseTo(CUP.floor, 6);
    expect(r.holes_cast).toBe(design.print.base.stand?.screw_count ?? 2);
    expect(r.concrete.volume_cm3).toBeCloseTo(stand.volume() / 1000, 6);
    for (const m of [...parts.map(([, m]) => m), cast, envelope, cup, stand, both]) m.delete();

    const { POST } = await import("../../api/export/stl");
    const { unzipSync } = await import("fflate");
    const res = await POST(req("/api/export/stl?split=mould4", { method: "POST", body: JSON.stringify(design) }));
    expect(res.status).toBe(200);
    const stem = res.headers.get("content-disposition")!.match(/filename="(.+)-tpu-mould-quadrants\.zip"/)![1];
    const rep = JSON.parse(res.headers.get("x-print-report")!);
    expect(rep.parts.stand).toMatchObject({ valid: true, fits_bed: true, genus: 0 });
    const files = unzipSync(new Uint8Array(await res.arrayBuffer()));
    expect(Object.keys(files)).toContain(`${stem}-mould-stand.stl`);
    expect(Object.keys(files).length).toBe(QUADS.length + 2);
    expect(new TextDecoder().decode(files[`${stem}-mould-README.txt`])).toMatch(/Cradle stand mould/);
  }, 120_000);

  // A rolled lip has no flat front: the shell meets the core at the lip's
  // widest point, and the core's slab moulds the lip's front.
  it.each([2, 4] as const)("parts a rolled lip at its widest point (split=%i)", async (split) => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const { parts, cast, envelope, report } = buildMould(M, await preset(/^Free-standing round/), undefined, split);
    expect(parts.length).toBe(split === 2 ? 3 : 8);
    for (const [name] of parts) {
      expect(report.pieces[name]).toBe(1);
      expect(report.release[name].locked).toBe(false);
    }
    const lip = report.parting;
    expect(lip.rolled_lip).toBe(true);
    expect(lip.below_front_mm).toBeGreaterThan(1);
    expect(lip.below_front_mm).toBeLessThan(45);
    expect(lip.z_mm + lip.below_front_mm).toBeCloseTo(cast.boundingBox().max[2], 6);
    for (const [name, m] of parts) if (!name.startsWith("core")) expect(m.boundingBox().max[2]).toBeLessThanOrEqual(lip.z_mm + 1e-3);

    const solids = [...parts.map(([, m]) => m), cast];
    for (let a = 0; a < solids.length; a++)
      for (let b = a + 1; b < solids.length; b++) expect(solids[a].intersect(solids[b]).volume()).toBeLessThan(1);
    // Bolt holes, nut pockets and the counterbores, deeper through the thick
    // slab, on a small mould.
    const voids = envelope.volume() - M.Manifold.union(solids).volume();
    expect(voids).toBeGreaterThan(0);
    expect(voids).toBeLessThan(0.02 * envelope.volume());
  }, 120_000);

  it("casts the body and the stand cup for a rolled lip with a stand", async () => {
    const { POST } = await import("../../api/export/stl");
    const { unzipSync } = await import("fflate");
    const design = structuredClone(await preset(/cradle stand/));
    design.faceplate.style = "roundover";
    const res = await POST(req("/api/export/stl?split=mould4", { method: "POST", body: JSON.stringify(design) }));
    expect(res.status).toBe(200);
    const stem = res.headers.get("content-disposition")!.match(/filename="(.+)-tpu-mould-quadrants\.zip"/)![1];
    const rep = JSON.parse(res.headers.get("x-print-report")!);
    expect(Object.keys(rep.parts).sort()).toEqual([...QUADS, "stand"].sort());
    expect(Object.values(rep.release).some((r: any) => r.locked)).toBe(false);
    const files = unzipSync(new Uint8Array(await res.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual([...QUADS, "stand"].map((n) => `${stem}-mould-${n}.stl`).concat(`${stem}-mould-README.txt`).sort());
    const text = new TextDecoder().decode(files[`${stem}-mould-README.txt`]);
    expect(text).toMatch(/widest point/);
    expect(text).toMatch(/Cradle stand mould/);
  }, 120_000);
});

describe("admin password middleware", () => {
  afterEach(() => vi.unstubAllEnvs());
  const html = { headers: { accept: "text/html" } };

  it("fails closed without a configured password", async () => {
    vi.stubEnv("WAVEOPT_ADMIN_PASSWORD", "");
    const r = await middleware(req("/studio", html));
    expect(r?.status).toBe(503);
  });

  it("gates pages and the API until signed in", async () => {
    vi.stubEnv("WAVEOPT_ADMIN_PASSWORD", "hunter2");
    const page = await middleware(req("/studio?x=1", html));
    expect(page?.status).toBe(401);
    expect(await page!.text()).toContain('value="/studio?x=1"');
    expect((await middleware(req("/api/designs")))?.status).toBe(401);
    expect((await middleware(req("/assets/app.js")))?.status).toBe(401);

    const login = (password: string, next = "/studio") =>
      middleware(req("/api/login", { method: "POST", body: new URLSearchParams({ password, next }) }));
    const bad = await login("wrong");
    expect(bad?.status).toBe(401);
    expect(await bad!.text()).toContain("Wrong password");

    const ok = await login("hunter2", "//evil.example");
    expect(ok?.status).toBe(303);
    expect(ok!.headers.get("location")).toBe("/");
    const cookie = ok!.headers.get("set-cookie")!;
    expect(cookie).toMatch(/HttpOnly; Secure; SameSite=Lax/);
    const signedIn = { headers: { cookie: `other=1; ${cookie.split(";")[0]}` } };
    expect(await middleware(req("/api/designs", signedIn))).toBeUndefined();
    expect(await middleware(req("/studio", signedIn))).toBeUndefined();

    vi.stubEnv("WAVEOPT_ADMIN_PASSWORD", "changed");
    expect((await middleware(req("/api/designs", signedIn)))?.status).toBe(401);
  });

  it("logs out", async () => {
    vi.stubEnv("WAVEOPT_ADMIN_PASSWORD", "hunter2");
    const r = await middleware(req("/api/logout", { method: "POST" }));
    expect(r?.headers.get("set-cookie")).toMatch(/Max-Age=0/);
  });
});

// A box base takes the open-top mould whatever the split: four wall quadrants
// and a core on a board, a bridge pinned across the wall tops (carrying a dome
// tweeter's pocket puck), poured to a line on the walls.
duringExport("TPU box mould", () => {
  const BOX_PARTS = ["core", "bridge", ...[1, 2, 3, 4].map((i) => `quad-${i}`)];
  const boxDesign = async (name: RegExp, step = 0) => {
    const { createRequire } = await import("node:module");
    const wasm = createRequire(import.meta.url)(exportWasm.pathname);
    const d = structuredClone(JSON.parse(wasm.presets_json()).find((p: any) => name.test(p.name)));
    d.print.base.kind = "box";
    d.faceplate.style = "flange";
    if (step) {
      const [w, h] = JSON.parse(wasm.check_json(JSON.stringify(d))).plate_size_mm;
      Object.assign(d.print.base, { step_width: w + 2 * step, step_height: h + 2 * step, step_depth: 6, step_corner_radius: 8 });
    }
    return d;
  };

  it.each([2, 4] as const)("builds walls, core and bridge that fill the block (split %i)", async (split) => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould, BOX } = await import("../../api/_lib/mould");
    const M = await manifold();
    const { parts, cast, envelope, report } = buildMould(M, await boxDesign(/^Biradial · box/), undefined, split);
    const cores = split === 2 ? ["core"] : [1, 2, 3, 4].map((i) => `core-${i}`);
    expect(parts.map(([n]) => n)).toEqual([...cores, ...BOX_PARTS.slice(1)]);
    expect(report.split).toBe("box");
    expect(report.box.puck).toBe(false);
    for (const [name, m] of parts) {
      expect(String(m.status())).toContain("NoError");
      expect(report.pieces[name]).toBe(1);
      expect(report.release[name].locked).toBe(false);
    }
    const solids = [...parts.map(([, m]) => m), cast];
    for (let a = 0; a < solids.length; a++)
      for (let b = a + 1; b < solids.length; b++) expect(solids[a].intersect(solids[b]).volume()).toBeLessThan(1);
    const c = cast.boundingBox();
    const e = envelope.boundingBox();
    const block = M.Manifold.cube([e.max[0] - e.min[0], e.max[1] - e.min[1], c.max[2] - c.min[2]]).translate(e.min[0], e.min[1], c.min[2]);
    const filled = M.Manifold.union(solids).intersect(block);
    const voids = block.volume() - filled.volume();
    expect(voids).toBeGreaterThan(0);
    expect(voids).toBeLessThan(0.01 * block.volume());
    expect(e.min[2]).toBeCloseTo(c.min[2] - BOX.lift, 6);
  }, 120_000);

  it("hangs a dome tweeter's pocket puck from the bridge and vents the step", async () => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const d = await boxDesign(/^Dome tweeter/, 20);
    const { parts, report } = buildMould(M, d);
    expect(report.box.puck).toBe(true);
    for (const r of Object.values(report.release) as any[]) expect(r.locked).toBe(false);
    expect(report.pour.vents).toBeGreaterThan(4);
    const bridge = parts.find(([n]) => n === "bridge")![1].boundingBox();
    const tw = d.print.tweeter;
    expect(bridge.max[0] - bridge.min[0]).toBeGreaterThanOrEqual(tw.faceplate_diameter + 2 * tw.clearance - 0.5);
    const flat = buildMould(M, await boxDesign(/^Dome tweeter/)).report;
    expect(flat.pour.vents).toBeGreaterThan(0);
    expect(flat.pour.vents).toBeLessThan(report.pour.vents);
  }, 120_000);

  it.each([
    [/^Biradial · box/, 0],
    [/^Dome tweeter/, 20],
  ] as const)("keys the core quarters back into the whole core (%s)", async (name, step) => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const d = await boxDesign(name, step);
    const whole = buildMould(M, d, undefined, 2);
    const quart = buildMould(M, d, undefined, 4);
    expect(quart.report.box.core_split).toBe(4);
    expect(quart.report.keys.core % 4).toBe(0);
    expect(quart.report.keys.core).toBeGreaterThanOrEqual(4);
    const core = whole.parts.find(([n]) => n === "core")![1];
    const cores = quart.parts.filter(([n]) => n.startsWith("core-")).map(([, m]) => m);
    expect(cores.length).toBe(4);
    cores.forEach((m, i) => {
      expect(quart.report.pieces[`core-${i + 1}`]).toBe(1);
      expect(quart.report.release[`core-${i + 1}`].locked).toBe(false);
      expect(m.intersect(quart.cast).volume()).toBeLessThan(1);
      for (const other of cores.slice(i + 1)) expect(m.intersect(other).volume()).toBeLessThan(1);
    });
    const joined = M.Manifold.union(cores);
    const sockets = (quart.report.keys.core * 4 * Math.PI * (3.3 ** 3 - 3 ** 3)) / 3;
    expect(Math.abs(core.volume() - joined.volume())).toBeLessThan(sockets + 1);
    expect(core.subtract(joined).volume()).toBeLessThan(sockets + 1);
  }, 120_000);

  it.each([2, 4] as const)("casts a pegged tweeter seat from the bridge (split %i)", async (split) => {
    const { manifold } = await import("../../api/_lib/print");
    const { buildMould } = await import("../../api/_lib/mould");
    const M = await manifold();
    const d = await boxDesign(/^Dome tweeter/, 20);
    d.throat.diameter = 33;
    Object.assign(d.print.tweeter, {
      seat: "pegs", land: 0.5, lip_height: 0.5, lip_diameter: 38.1, relief_diameter: 76, dome_diameter: 33,
      screw_count: 4, screw_circle: 52.7, screw_diameter: 4.3, screw_depth: 5, screw_angle_deg: 0,
    });
    const { parts, cast, report } = buildMould(M, d, undefined, split);
    expect(report.holes_cast).toBe(4);
    expect(report.holes_drill).toEqual([]);
    for (const r of Object.values(report.release) as any[]) expect(r.locked).toBe(false);
    const solids = [...parts.map(([, m]) => m), cast];
    for (let a = 0; a < solids.length; a++)
      for (let b = a + 1; b < solids.length; b++) expect(solids[a].intersect(solids[b]).volume()).toBeLessThan(1);
  }, 120_000);

  it("downloads the open-top kit", async () => {
    const { POST } = await import("../../api/export/stl");
    const { unzipSync } = await import("fflate");
    const design = await boxDesign(/^Dome tweeter/, 20);
    const r = await POST(req("/api/export/stl?split=mould", { method: "POST", body: JSON.stringify(design) }));
    expect(r.status).toBe(200);
    const stem = r.headers.get("content-disposition")!.match(/filename="(.+)-tpu-mould\.zip"/)![1];
    const report = JSON.parse(r.headers.get("x-print-report")!);
    const files = unzipSync(new Uint8Array(await r.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual(BOX_PARTS.map((n) => `${stem}-mould-${n}.stl`).concat(`${stem}-mould-README.txt`).sort());
    for (const n of BOX_PARTS) {
      expect(report.parts[n].valid).toBe(true);
      expect(report.parts[n].fits_bed).toBe(true);
    }
    const text = new TextDecoder().decode(files[`${stem}-mould-README.txt`]);
    expect(text).toMatch(/Open-top/);
    expect(text).toMatch(/puck/);
  }, 120_000);
});
