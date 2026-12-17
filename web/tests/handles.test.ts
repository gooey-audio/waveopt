import { describe, expect, it, vi } from "vitest";

// Meshing is CPU-heavy; leave room on a busy machine.
vi.setConfig({ testTimeout: 60_000 });
import { cellFor, dropIslands, meshField, tighten, toStl, type Mesh } from "../src/handles/mesh";
import { ARCHETYPES, BOLTS, decodeParams, defaults, encodeParams, HOLES, mutate, normalize, PATTERNS, rng, surprise, washerOf, withLithology, type HandleParams } from "../src/handles/params";
import { LITHOLOGIES, perlin3, rockLayer, worley3 } from "../src/handles/rock";
import { boltSites, buildHandle } from "../src/handles/sdf";

/** Every directed edge must be matched by its reverse exactly once: closed and consistently wound. */
function openEdges(m: Mesh): number {
  const edges = new Map<string, number>();
  const ix = m.indices;
  for (let t = 0; t < ix.length; t += 3)
    for (let e = 0; e < 3; e++) {
      const a = ix[t + e];
      const b = ix[t + ((e + 1) % 3)];
      const k = `${a},${b}`;
      edges.set(k, (edges.get(k) ?? 0) + 1);
    }
  let open = 0;
  for (const [k, n] of edges) {
    const [a, b] = k.split(",");
    if ((edges.get(`${b},${a}`) ?? 0) !== n) open++;
  }
  return open;
}

function mesh(p: HandleParams, budget = 120_000) {
  const b = buildHandle(p);
  const [min, max] = tighten(b.outer, b.min, b.max, b.outerLipschitz);
  const h = cellFor(min, max, 1.2, budget);
  return { b, m: meshField(b.field, { min, max, h, lipschitz: b.lipschitz, slack: b.slack }) };
}

describe("surface nets", () => {
  it("meshes a sphere closed, outward and with the right volume", () => {
    const r = 10;
    const m = meshField((x, y, z) => Math.hypot(x, y, z) - r, { min: [-12, -12, -12], max: [12, 12, 12], h: 0.8 });
    expect(openEdges(m)).toBe(0);
    expect(m.volume).toBeGreaterThan(0);
    expect(m.volume / ((4 / 3) * Math.PI * r ** 3)).toBeCloseTo(1, 1);
    // Vertices sit on the surface after projection.
    for (let i = 0; i < m.positions.length; i += 3) expect(Math.abs(Math.hypot(m.positions[i], m.positions[i + 1], m.positions[i + 2]) - r)).toBeLessThan(0.05);
  });

  it("skipping far blocks does not change the mesh", () => {
    const f = (x: number, y: number, z: number) => Math.hypot(x - 3, y, z) - 9;
    const a = meshField(f, { min: [-40, -40, -40], max: [40, 40, 40], h: 1, lipschitz: 1.5 });
    const b = meshField(f, { min: [-40, -40, -40], max: [40, 40, 40], h: 1, lipschitz: 1e9 });
    expect(a.indices.length).toBe(b.indices.length);
    expect(a.evals).toBeLessThan(b.evals / 3);
  });

  it("drops floating islands and keeps the main body", () => {
    // A ball with a crumb floating beside it.
    const f = (x: number, y: number, z: number) => Math.min(Math.hypot(x, y, z) - 10, Math.hypot(x - 15, y, z) - 1.5);
    const m = meshField(f, { min: [-12, -12, -12], max: [18, 12, 12], h: 0.6 });
    const before = m.indices.length;
    const dropped = dropIslands(m, 0.05);
    expect(dropped).toBeGreaterThan(0);
    expect(m.indices.length).toBe(before - dropped * 3);
    expect(openEdges(m)).toBe(0);
    for (const i of m.indices) expect(m.positions[3 * i]).toBeLessThan(12);
  });

  it("writes a binary STL", () => {
    const m = meshField((x, y, z) => Math.hypot(x, y, z) - 5, { min: [-6, -6, -6], max: [6, 6, 6], h: 1 });
    const stl = toStl(m);
    expect(stl.byteLength).toBe(84 + (m.indices.length / 3) * 50);
    expect(new DataView(stl).getUint32(80, true)).toBe(m.indices.length / 3);
  });
});

describe("handles", () => {
  for (const arch of ARCHETYPES)
    it(`${arch}: closed mesh, flat back, solid under the default bolts`, () => {
      const p = defaults(arch, 5);
      const { b, m } = mesh(p);
      expect(m.indices.length).toBeGreaterThan(300);
      expect(m.volume).toBeGreaterThan(0);
      expect(openEdges(m)).toBe(0);
      let zmin = Infinity;
      let zmax = -Infinity;
      for (let i = 2; i < m.positions.length; i += 3) {
        zmin = Math.min(zmin, m.positions[i]);
        zmax = Math.max(zmax, m.positions[i]);
      }
      expect(zmin).toBeGreaterThan(-0.05);
      expect(zmin).toBeLessThan(0.05);
      expect(zmax).toBeGreaterThan(p.height * 0.5);
      // Every default bolt lands on material and leaves an open hole along its axis.
      const mains = b.bolts.filter((s) => s.kind === "main");
      expect(mains.length).toBe(boltSites(p).filter((s) => s.kind === "main").length);
      for (const s of mains) {
        expect(s.column).toBeGreaterThan(5);
        expect(b.pre(s.x, s.y, 1)).toBeLessThan(0);
        expect(b.field(s.x, s.y, 1)).toBeGreaterThan(0);
      }
      expect(b.warnings.filter((w) => /misses/.test(w))).toEqual([]);
    });

  it("every pattern and hole style builds", () => {
    for (const pattern of PATTERNS)
      for (const hole of HOLES) {
        const p = normalize({ ...defaults("sloper", 2), pattern, hole, length: 160, width: 120 });
        const b = buildHandle(p);
        expect(b.bolts.filter((s) => s.kind === "main").length).toBe({ single: 1, double: 2, triple: 3, quad: 4 }[pattern]);
        for (const s of b.bolts.filter((s) => s.kind === "main")) {
          // An insert is a blind hole from the back; everything else goes right through.
          if (hole === "insert") {
            expect(b.field(s.x, s.y, BOLTS[p.bolt].insertDepth - 1)).toBeGreaterThan(0);
            expect(b.field(s.x, s.y, BOLTS[p.bolt].insertDepth + 1.5)).toBeLessThan(0);
          } else expect(b.field(s.x, s.y, s.column - 1)).toBeGreaterThan(0);
        }
      }
  });

  it("a loop's posts follow the bolt spacing", () => {
    const p = normalize({ ...defaults("loop", 1), spacing: 96, lumps: 0, warp: 0 });
    const b = buildHandle(p);
    const xs = b.bolts.map((s) => s.x).sort((a, c) => a - c);
    expect(xs).toEqual([-48, 48]);
    for (const s of b.bolts) expect(s.column).toBeGreaterThan(8);
    // Open space under the middle of the bar.
    expect(b.pre(0, 0, 8)).toBeGreaterThan(0);
  });

  it("flags a bolt that misses the hold", () => {
    const b = buildHandle(normalize({ ...defaults("crimp", 1), pattern: "double", spacing: 250 }));
    expect(b.warnings.some((w) => /misses/.test(w))).toBe(true);
  });

  it("round-trips through the URL and mutates within range", () => {
    const p = surprise(42);
    expect(decodeParams(encodeParams(p))).toEqual(p);
    for (let s = 0; s < 20; s++) {
      const q = mutate(p, s, 0.8);
      expect(normalize(q)).toEqual(q);
      expect(q.archetype).toBe(p.archetype);
      expect(q.pattern).toBe(p.pattern);
    }
  });

  it("surprise designs mesh closed", () => {
    for (let s = 1; s <= 6; s++) {
      const { m } = mesh(surprise(s), 60_000);
      expect(m.volume).toBeGreaterThan(0);
      expect(openEdges(m)).toBe(0);
    }
  });
});

describe("rock", () => {
  for (const rock of LITHOLOGIES.filter((l) => l !== "custom"))
    it(`${rock}: closed, flat-backed, and the centre bolt seats on its washer`, () => {
      const p = withLithology(defaults("jug", 11), rock);
      const { b, m } = mesh(p, 90_000);
      expect(m.volume).toBeGreaterThan(0);
      expect(openEdges(m)).toBe(0);
      let zmin = Infinity;
      for (let i = 2; i < m.positions.length; i += 3) zmin = Math.min(zmin, m.positions[i]);
      expect(Math.abs(zmin)).toBeLessThan(0.05);
      const bolt = b.bolts.find((s) => s.kind === "main")!;
      expect(bolt.column).toBeGreaterThan(10);
      // Counterbore wide enough for the DIN 9021 washer, and a flat seat under it.
      const [wd] = washerOf(p);
      expect(wd).toBe(BOLTS[p.bolt].washers.large[0]);
      expect(b.field(bolt.x + wd / 2 - 0.5, bolt.y, bolt.seat + 0.5)).toBeGreaterThan(0);
      expect(b.field(bolt.x + wd / 2 - 0.5, bolt.y, bolt.seat - 0.8)).toBeLessThan(0);
    });

  it("a smooth bucket jug overhangs: stone above open space under the lip", () => {
    const p = normalize({ ...withLithology(defaults("jug", 2), "river"), depth: 1.3, incut: 35, lip: 0.9, length: 130, width: 90, height: 60, facets: 0 });
    const { b, m } = mesh(p, 90_000);
    expect(openEdges(m)).toBe(0);
    expect(b.warnings).toEqual([]);
    // Somewhere along the centre line a finger fits under stone: open at z, solid above it.
    let reach = 0;
    for (let y = 0; y < p.width * 0.6; y += 1)
      for (let z = 6; z < p.height * 0.6; z += 1)
        if (b.field(0, y, z) > 0 && b.field(0, y, z + 15) < 0) reach++;
    expect(reach).toBeGreaterThan(40);
  });

  it("an undercling leaves a finger pocket under a strong lip, clear of the bolt", () => {
    const p = normalize({ ...withLithology(defaults("sloper", 3), "river"), undercut: 0.6, undercutGap: 15, undercutLip: 16 });
    const { b, m } = mesh(p, 90_000);
    expect(openEdges(m)).toBe(0);
    expect(b.warnings).toEqual([]);
    const u = b.undercling!;
    expect(u.gap).toBeGreaterThan(12);
    expect(u.reach).toBeGreaterThan(15);
    expect(u.lip).toBeGreaterThanOrEqual(12);
    expect(u.sf).toBeGreaterThan(2);
    // The bolt stays out of the pocket: solid stone all round its shank up to the seat.
    const bolt = b.bolts.find((s) => s.kind === "main")!;
    for (let a = 0; a < 8; a++) for (const z of [1, u.gap / 2, bolt.seat - 1]) expect(b.pre(bolt.x + 7 * Math.cos(a), bolt.y + 7 * Math.sin(a), z)).toBeLessThan(0);
    // Without it the same hold has no pocket.
    expect(buildHandle(normalize({ ...p, undercut: 0 })).undercling).toBeUndefined();
  });

  it("an overhang lifts the stone's own lower edge into a finger pocket", () => {
    const p = normalize({ ...withLithology(defaults("sloper", 3), "river"), overhang: 0.7, overhangGap: 20, overhangRoof: 0.9, overhangBulk: 4, overhangTilt: 0.4 });
    const { b, m } = mesh(p, 90_000);
    expect(openEdges(m)).toBe(0);
    expect(b.warnings).toEqual([]);
    let zmin = Infinity;
    for (let i = 2; i < m.positions.length; i += 3) zmin = Math.min(zmin, m.positions[i]);
    expect(Math.abs(zmin)).toBeLessThan(0.05);
    const u = b.undercling!;
    expect(u.gap).toBeGreaterThan(11);
    expect(u.reach).toBeGreaterThan(15);
    expect(u.lip).toBeGreaterThanOrEqual(12);
    expect(u.sf).toBeGreaterThan(2);
    // One stone: under the middle of the lower edge there is air at the panel and stone above it...
    let yb = 0;
    while (buildHandle(normalize({ ...p, overhang: 0 })).pre(0, yb, 1) < 0) yb -= 0.5;
    expect(b.pre(0, yb + 4, 2)).toBeGreaterThan(0);
    expect(b.pre(0, yb + 4, p.overhangGap + 6)).toBeLessThan(0);
    // ...while the ends of the edge stay down on the panel.
    const xEnd = (p.length / 2) * p.overhangSpan;
    let seated = false;
    for (let y = -p.width; y < 0 && !seated; y += 1) seated = b.pre(xEnd, y, 0.5) < 0 && b.pre(xEnd, y - 3, 0.5) > 0;
    expect(seated).toBe(true);
    // The bolt's shank stays in solid stone up to its seat.
    const bolt = b.bolts.find((s) => s.kind === "main")!;
    for (let a = 0; a < 8; a++) for (const z of [1, bolt.seat - 1]) expect(b.pre(bolt.x + 7 * Math.cos(a), bolt.y + 7 * Math.sin(a), z)).toBeLessThan(0);
    expect(buildHandle(normalize({ ...p, overhang: 0 })).undercling).toBeUndefined();
  });

  it("an overhang's bounds hold all of it (tightened box meshes the same part)", () => {
    const p = normalize({ ...withLithology(defaults("sloper", 5), "river"), overhang: 1, overhangGap: 24, overhangRoof: 1, overhangBulk: 8, overhangTilt: 0 });
    const b = buildHandle(p);
    const [min, max] = tighten(b.outer, b.min, b.max, b.outerLipschitz);
    const opts = { h: 1.6, lipschitz: b.lipschitz, slack: b.slack };
    const tight = meshField(b.field, { min, max, ...opts }).volume;
    const full = meshField(b.field, { min: b.min, max: b.max, ...opts }).volume;
    expect(Math.abs(tight - full) / full).toBeLessThan(0.003);
  });

  it("mutations never switch an overhang on (older designs and batches keep their draws)", () => {
    const p = normalize({ ...defaults("sloper", 4), undercut: 0.5 });
    for (let s = 1; s <= 40; s++) expect(mutate(p, s, 0.5).overhang).toBe(0);
    const q = normalize({ ...p, undercut: 0, overhang: 0.6 });
    expect(Array.from({ length: 40 }, (_, s) => mutate(q, s + 1, 0.5).overhangGap).some((g) => g !== q.overhangGap)).toBe(true);
  });

  it("joints never cut into the stone round a bolt", () => {
    const p = normalize({ ...defaults("crimp", 3), rock: "custom", facets: 14, jointSets: 3, facetDepth: 0.8, roughness: 0, tafoni: 0, honeycomb: 0, warp: 0, lumps: 0 });
    const b = buildHandle(p);
    expect(b.warnings.filter((w) => /breaks out|misses/.test(w))).toEqual([]);
  });

  it("mirror symmetry makes the relief symmetric in x", () => {
    const p = normalize({ ...defaults("sloper", 4), rock: "custom", roughness: 1.5, honeycomb: 0.5, scallops: 0.5, tafoni: 0, symmetry: 1 });
    const layer = rockLayer(p, (x, y, z) => Math.hypot(x, y, z) - 40, [80, 80, 40], rng(1), 1);
    for (const [x, y, z] of [
      [12, 5, 20],
      [31, -7, 9],
      [3, 22, 30],
    ])
      expect(layer.detail(x, y, z)).toBeCloseTo(layer.detail(-x, y, z), 6);
  });

  it("abrasion wears bumps and keeps hollows", () => {
    const base = { ...defaults("sloper", 4), rock: "custom" as const, roughness: 2, tafoni: 0, honeycomb: 0, scallops: 0, flutes: 0, strata: 0, waves: 0, rings: 0, facets: 0 };
    const raw = rockLayer(normalize({ ...base, abrasion: 0 }), (x, y, z) => Math.hypot(x, y, z) - 40, [80, 80, 40], rng(1), 1);
    const worn = rockLayer(normalize({ ...base, abrasion: 1 }), (x, y, z) => Math.hypot(x, y, z) - 40, [80, 80, 40], rng(1), 1);
    let pos = 0;
    for (let i = 0; i < 200; i++) {
      const x = (i * 7.3) % 60 - 30;
      const y = (i * 3.1) % 50 - 25;
      const z = 10 + (i % 25);
      const a = raw.detail(x, y, z);
      const w = worn.detail(x, y, z);
      if (a > 0) {
        pos++;
        expect(w).toBeLessThan(a * 0.3);
      } else expect(w).toBeCloseTo(a, 6);
    }
    expect(pos).toBeGreaterThan(20);
  });

  it("noise stays in range", () => {
    let lo = Infinity;
    let hi = -Infinity;
    for (let i = 0; i < 4000; i++) {
      const v = perlin3(i * 0.137, i * 0.071, i * 0.029, 5);
      lo = Math.min(lo, v);
      hi = Math.max(hi, v);
      const c = worley3(i * 0.31, i * 0.17, i * 0.07, 9);
      expect(c.f2).toBeGreaterThanOrEqual(c.f1);
      expect(c.f1).toBeLessThan(1.8);
    }
    expect(lo).toBeGreaterThan(-1.2);
    expect(hi).toBeLessThan(1.2);
    expect(hi - lo).toBeGreaterThan(0.8);
  });
});
