// Batch-generate handles for a contact sheet, check every bolt (designs whose bolt does
// not seat cleanly are re-seeded or thickened), then mesh each one into a binary STL.
//
//   cd web && npx vite-node --root .. ../scripts/handles/batch.ts --style smooth --n 50 --seed 11 --out ../runs/handles/smooth
//
// Styles:
//   rock      the eight lithologies, each with the archetypes it suits (default)
//   smooth    water-worn river forms and bucket jugs
//   mutate    --per mutations of each design picked from --base (a designs JSON), --amount 0..1,
//             --lock "Size,Grip" keeps groups: "more options like these"
//   variants  graded undercling adjustments of picked designs (the old brow + pocket)
//   overhang  graded overhangs of picked designs: the stone's own lower edge lifted off the panel
// Fast drafts: --cell 1.1 --budget 300000 (about 0.4 s a design). --check plans and checks
// without meshing. --only 0,3 (0-based) re-makes a few and keeps the rest of designs.json.
//
// Writes <out>/<NN>-<slug>.stl and <out>/designs.json (params, bolts, notes, size, volume).
// Coordinates are the generator's: x along the wall, y up it, z out of it (back on z = 0).
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { cellFor, dropIslands, meshField, tighten, toStl } from "../../web/src/handles/mesh";
import { type Archetype, defaults, encodeParams, type HandleParams, mutate, normalize, rng, withLithology } from "../../web/src/handles/params";
import type { Lithology } from "../../web/src/handles/rock";
import { buildHandle } from "../../web/src/handles/sdf";

const argv = process.argv.slice(2);
const opt = (k: string, d: string) => {
  const i = argv.indexOf(`--${k}`);
  return i >= 0 ? argv[i + 1] : d;
};
const N = +opt("n", "50");
const SEED = +opt("seed", "1");
const OUT = path.resolve(opt("out", "../runs/handles/sheet"));
const CELL = +opt("cell", "0.5");
const BUDGET = +opt("budget", "4000000");
const ONLY = opt("only", "");
/** Only plan and check (no meshing): print which designs this code would change. */
const CHECK = argv.includes("--check");
/** Also write <slug>-section.stl (the half at x ≤ 0) for a cross-section view. */
const SECTION = argv.includes("--section");
/** Smallest surface detail in mm (default two cells); see export.ts. */
const DETAIL = opt("detail", "");

/** Which holds each rock makes in the wild (or on a setter's bench). */
const AFFINITY: Record<Exclude<Lithology, "custom">, Archetype[]> = {
  granite: ["crimp", "jug", "sloper", "rail", "pinch", "pocket"],
  sandstone: ["sloper", "rail", "jug", "loop", "pocket", "crimp"],
  limestone: ["pocket", "jug", "crimp", "pinch", "loop", "rail"],
  gritstone: ["sloper", "jug", "pinch", "horn", "crimp", "sloper"],
  basalt: ["pinch", "crimp", "horn", "rail", "jug", "pinch"],
  flint: ["crimp", "pinch", "horn", "jug", "crimp", "rail"],
  tufa: ["pinch", "jug", "horn", "pocket", "pinch", "jug"],
  river: ["sloper", "pinch", "jug", "crimp", "horn", "sloper"],
};
const ROCKS = Object.keys(AFFINITY) as (keyof typeof AFFINITY)[];

const STYLE = opt("style", "rock");

/**
 * The smooth plan: water-worn stone like river cobbles (the favourites of the rock
 * sheet: soft joints, heavy weathering and abrasion, faint relief), plus bucket jugs
 * with a real overhang to wrap the fingers round.
 */
const SMOOTH: Archetype[] = ["sloper", "jug", "pinch", "crimp", "jug", "sloper", "pinch", "jug", "crimp", "sloper", "rail", "jug", "pinch", "horn", "sloper", "jug", "crimp"];
function smooth(i: number, attempt: number): HandleParams {
  const arch = SMOOTH[i % SMOOTH.length];
  const seed = (SEED * 1000 + i * 37 + attempt * 7919) >>> 0;
  const r = rng(seed);
  const u = (a: number, b: number) => a + (b - a) * r();
  let p = withLithology(defaults(arch, seed), "river");
  const s = u(0.88, 1.15);
  p.length = Math.round(p.length * s * u(0.9, 1.1));
  p.width = Math.round(p.width * s * u(0.9, 1.1));
  p.height = Math.round(p.height * s);
  // Water-worn: a few soft joints, rounded right off; relief only as a gentle swell.
  p.facets = Math.round(u(2, 7));
  p.facetDepth = u(0.18, 0.36);
  p.facetCurve = r() < 0.3 ? u(0.05, 0.3) : 0;
  p.weathering = u(0.8, 1);
  p.abrasion = u(0.75, 1);
  p.roughness = r() < 0.3 ? u(0, 0.1) : u(0.1, 0.5);
  p.roughScale = Math.round(u(26, 45));
  p.hurst = u(0.85, 0.95);
  p.warp = u(1, 3.5);
  p.texture = u(0.05, 0.1);
  p.blend = u(8, 13);
  // Now and then a trace of the river: faint ripples or bedding, a little symmetry.
  p.waves = r() < 0.2 ? u(0.05, 0.18) : 0;
  p.strata = r() < 0.15 ? u(0.05, 0.15) : 0;
  p.symmetry = r() < 0.3 ? u(0.6, 1) : 0;
  p.asym = u(-0.4, 0.4);
  p.bend = r() < 0.3 ? u(-0.4, 0.4) : 0;
  p.lean = r() < 0.25 ? u(-10, 10) : 0;
  if (arch === "jug") {
    // Bucket jugs: four fingers wide, a deep scoop under a rolled, overhanging lip.
    p.length = Math.round(u(110, 145));
    p.width = Math.round(u(78, 98));
    p.height = Math.round(u(52, 66));
    p.depth = u(1.0, 1.4);
    p.incut = u(25, 40);
    p.lip = u(0.6, 1);
    p.edge = u(3, 6);
    p.facets = Math.round(u(0, 3));
    p.facetDepth = u(0.15, 0.25);
    p.bend = p.lean = 0;
  }
  p.rock = "river";
  p.pattern = arch === "rail" ? "double" : "single";
  p.bolt = p.length >= 140 && p.width >= 70 ? "M10" : "M8";
  p.hole = "counterbore";
  p.washer = "large";
  p.antiSpin = false;
  p.colour = "concrete";
  return normalize(p);
}

/**
 * Variants: graded undercling adjustments of picked designs (--base sheet, --pick 44,32,18,
 * --per 10), from a subtle finger pocket to a deep one under a thick brow, some leaning down
 * the wall. Each is thickened until its lip casts well and carries a 20 kg lift at ×2.
 */
const UNDERCLING: { u: number; g: number; l: number; h: number; lean: number; dh: number }[] = [
  { u: 0.35, g: 13, l: 14, h: 0, lean: 0, dh: 1 },
  { u: 0.45, g: 14, l: 15, h: 0, lean: -6, dh: 1 },
  { u: 0.5, g: 15, l: 15, h: 0.3, lean: 0, dh: 1.04 },
  { u: 0.55, g: 15, l: 16, h: 0, lean: -12, dh: 1.08 },
  { u: 0.6, g: 16, l: 16, h: 0.5, lean: -6, dh: 1.08 },
  { u: 0.65, g: 15, l: 17, h: 0.2, lean: -15, dh: 1.1 },
  { u: 0.7, g: 17, l: 17, h: 0.6, lean: 0, dh: 1.12 },
  { u: 0.75, g: 16, l: 18, h: 0.3, lean: -10, dh: 1.15 },
  { u: 0.8, g: 18, l: 18, h: 0.8, lean: -5, dh: 1.15 },
  { u: 0.9, g: 18, l: 20, h: 0.5, lean: -15, dh: 1.2 },
];
const BASE = opt("base", "smooth");
const PICK = opt("pick", "44,32,18").split(",").map(Number);
const PER = +opt("per", "10");
const AMOUNT = +opt("amount", "0.25");
/** Styles that work from designs picked out of --base. */
const PICKED = STYLE === "variants" || STYLE === "mutate" || STYLE === "overhang";
const LOCK = new Set(opt("lock", "").split(",").filter(Boolean));
/** --base: a designs JSON file, or the name of a batch under runs/handles/. */
const basePath = BASE.endsWith(".json") ? path.resolve(BASE) : path.resolve(OUT, "..", BASE, "designs.json");
const baseDesigns: { index: number; params: HandleParams }[] =
  STYLE === "variants" || STYLE === "mutate" || STYLE === "overhang" ? JSON.parse(readFileSync(basePath, "utf8")).designs : [];

/** Mutations around picked designs: same rock and mounting, new seed and moved sliders. */
function mutant(i: number, attempt: number): HandleParams {
  const base = baseDesigns.find((d) => d.index === PICK[Math.floor(i / PER)]);
  if (!base) throw new Error(`no design ${PICK[Math.floor(i / PER)]} in ${basePath}`);
  const p = normalize(base.params);
  const q = mutate(p, (SEED * 7919 + i * 104729 + attempt * 15485863) >>> 0, AMOUNT, LOCK);
  return normalize({ ...q, rock: p.rock, name: `${q.name} (${base.index})` });
}

function variant(i: number, attempt: number): HandleParams {
  const base = baseDesigns.find((d) => d.index === PICK[Math.floor(i / PER)])!;
  const v = UNDERCLING[(i % PER) % UNDERCLING.length];
  const p = normalize(base.params);
  // Thicker on each retry: the lip first, then a little more projection to hold it.
  const more = attempt * 2;
  // ...and if the bolt still cannot seat, ease the lean (it carries the stone down, away
  // from the bolt) and trim the reach a little.
  return normalize({
    ...p,
    undercut: v.u * Math.pow(0.95, attempt),
    undercutGap: v.g,
    undercutLip: v.l + more,
    undercutHook: v.h,
    lean: v.lean * Math.pow(0.5, attempt),
    height: Math.round(p.height * v.dh + more),
    name: `${p.name} ${String.fromCharCode(97 + (i % PER))}`,
  });
}

/**
 * Overhang: graded lifts of the picked designs' own lower edge (--base, --pick, --per 10), from a
 * short wedge to a long flat roof. Each retry opens the gap and adds bulk to the lip.
 */
const OVERHANG: { o: number; g: number; r: number; s: number; b: number; t: number }[] = [
  { o: 0.5, g: 13, r: 0.4, s: 0.7, b: 2, t: 0.5 },
  { o: 0.6, g: 15, r: 0.6, s: 0.75, b: 3, t: 0.3 },
  { o: 0.7, g: 16, r: 0.5, s: 0.85, b: 3, t: 0.6 },
  { o: 0.7, g: 18, r: 0.9, s: 0.7, b: 4, t: 0.2 },
  { o: 0.8, g: 17, r: 0.2, s: 0.9, b: 3, t: 0.4 },
  { o: 0.8, g: 20, r: 0.7, s: 0.85, b: 5, t: 0.3 },
  { o: 0.9, g: 18, r: 1, s: 0.75, b: 4, t: 0.5 },
  { o: 0.6, g: 19, r: 1, s: 0.7, b: 6, t: 0.35 },
  { o: 1, g: 22, r: 0.6, s: 0.95, b: 5, t: 0.4 },
  { o: 1, g: 22, r: 0.9, s: 0.8, b: 7, t: 0.45 },
];
function overhang(i: number, attempt: number): HandleParams {
  const base = baseDesigns.find((d) => d.index === PICK[Math.floor(i / PER)]);
  if (!base) throw new Error(`no design ${PICK[Math.floor(i / PER)]} in ${basePath}`);
  const v = OVERHANG[(i % PER) % OVERHANG.length];
  const p = normalize(base.params);
  return normalize({
    ...p,
    undercut: 0,
    overhang: v.o,
    overhangGap: v.g + attempt * 2,
    overhangRoof: Math.min(1, v.r + attempt * 0.1),
    overhangSpan: v.s,
    overhangBulk: v.b + attempt * 1.5,
    overhangTilt: Math.min(1, v.t + attempt * 0.1),
    name: `${p.name} ${String.fromCharCode(97 + (i % PER))}`,
  });
}

function plan(i: number, attempt: number): HandleParams {
  if (STYLE === "overhang") return overhang(i, attempt);
  if (STYLE === "variants") return variant(i, attempt);
  if (STYLE === "mutate") return mutant(i, attempt);
  if (STYLE === "smooth") return smooth(i, attempt);
  const rock = ROCKS[i % ROCKS.length];
  const arch = AFFINITY[rock][Math.floor(i / ROCKS.length) % AFFINITY[rock].length];
  const seed = (SEED * 1000 + i * 37 + attempt * 7919) >>> 0;
  const r = rng(seed);
  let p = withLithology(defaults(arch, seed), rock);
  // Size: the preset ±15 %; a little form so the outline is not a textbook ellipse.
  const s = 0.88 + 0.3 * r();
  p.length = Math.round(p.length * s * (0.9 + 0.2 * r()));
  p.width = Math.round(p.width * s * (0.9 + 0.2 * r()));
  p.height = Math.round(p.height * s);
  p.asym = (r() - 0.5) * 0.8;
  p.bend = r() < 0.4 ? (r() - 0.5) * 0.8 : 0;
  p.twist = r() < 0.25 ? (r() - 0.5) * 40 : 0;
  p.lean = r() < 0.3 ? (r() - 0.5) * 24 : 0;
  // Variety within the lithology, then symmetry on every seventh.
  p = mutate(normalize(p), seed ^ 0x5bd1e995, 0.22, new Set(["Size", "Grip", "Mounting", "Surface"]));
  p.rock = rock;
  if (i % 7 === 3) p.symmetry = 0.75 + 0.25 * r();
  // Mounting: one centre through-bolt with a large washer; rails and loops take two.
  p.pattern = arch === "rail" || arch === "loop" ? "double" : "single";
  // A loop's two posts must stay over its bolts: no bending the bar away from them.
  if (arch === "loop") p.bend = p.twist = p.lean = 0;
  // M8 on a DIN 9021 washer (24 mm) spreads the load on cast or printed stone; M10 on the big ones.
  p.bolt = p.length >= 140 && p.width >= 70 ? "M10" : "M8";
  p.hole = "counterbore";
  p.washer = "large";
  p.antiSpin = false;
  p.colour = "concrete";
  return normalize(p);
}

/** Highest point of the part (coarse): rejects candidates whose joints took the projection away. */
function heightOf(f: (x: number, y: number, z: number) => number, p: HandleParams): number {
  let top = 0;
  for (let x = -p.length / 2; x <= p.length / 2; x += 5)
    for (let y = -p.width * 0.75; y <= p.width * 0.75; y += 5)
      for (let z = p.height * 1.3; z > top; z -= 1.5)
        if (f(x, y, z) < 0) {
          top = z;
          break;
        }
  return top;
}

/** Mounting problems that make a hold unusable (proud heads, misses, breakouts). */
const fatal = (w: string[]) => w.filter((x) => /misses|proud|breaks out|overhangs|only|slot|undercling/.test(x));

mkdirSync(OUT, { recursive: true });
const prior0: { index: number }[] = existsSync(path.join(OUT, "designs.json")) ? JSON.parse(readFileSync(path.join(OUT, "designs.json"), "utf8")).designs : [];
// With --only, replace those designs in an existing designs.json and keep the rest.
const prior: { index: number }[] = ONLY && existsSync(path.join(OUT, "designs.json")) ? JSON.parse(readFileSync(path.join(OUT, "designs.json"), "utf8")).designs : [];
const designs: { index: number }[] = [];
const only = ONLY ? new Set(ONLY.split(",").map(Number)) : null;
for (let i = 0; i < N; i++) {
  if (only && !only.has(i)) continue;
  let best: { p: HandleParams; w: string[]; bad: number } | null = null;
  for (let attempt = 0; attempt < 8; attempt++) {
    const p = plan(i, attempt);
    const b = buildHandle(p, { minFeature: 2.5 });
    const bad = fatal(b.warnings);
    if (!PICKED && heightOf(b.pre, p) < p.height * 0.7) bad.push("lost its projection");
    if (!best || bad.length < best.bad) best = { p, w: b.warnings, bad: bad.length };
    if (!bad.length) break;
  }
  const p = best!.p;
  if (CHECK) {
    const prev = prior0.find((d) => d.index === i + 1) as { params?: HandleParams } | undefined;
    const same = prev?.params && JSON.stringify({ ...normalize(prev.params), name: "" }) === JSON.stringify({ ...p, name: "" });
    console.log(`${String(i + 1).padStart(2, "0")} ${p.rock}-${p.archetype}: ${same ? "unchanged" : "CHANGED"}${best!.w.length ? "  ⚠ " + best!.w.join(" | ") : ""}`);
    continue;
  }
  const t0 = performance.now();
  const b = buildHandle(p, DETAIL ? { minFeature: +DETAIL, smoothGrain: true } : { minFeature: Math.max(1, CELL * 2) });
  const [min, max] = tighten(b.outer, b.min, b.max, b.outerLipschitz);
  const m = meshField(b.field, { min, max, h: cellFor(min, max, CELL, BUDGET), lipschitz: b.lipschitz, slack: b.slack });
  const islands = dropIslands(m);
  if (islands) b.notes.push(`Dropped ${islands} triangles of loose fragments.`);
  const lo = [Infinity, Infinity, Infinity];
  const hi = [-Infinity, -Infinity, -Infinity];
  for (let k = 0; k < m.positions.length; k += 3)
    for (let a = 0; a < 3; a++) {
      lo[a] = Math.min(lo[a], m.positions[k + a]);
      hi[a] = Math.max(hi[a], m.positions[k + a]);
    }
  const slug = PICKED ? `${String(PICK[Math.floor(i / PER)]).padStart(2, "0")}${String.fromCharCode(97 + (i % PER))}-${p.archetype}` : `${String(i + 1).padStart(2, "0")}-${p.rock}-${p.archetype}`;
  writeFileSync(path.join(OUT, `${slug}.stl`), new Uint8Array(toStl(m, `${p.name} ${p.rock} ${p.archetype}`)));
  if (SECTION) {
    // The half at x ≤ 0, so a camera on +x sees the cut through the middle of the hold.
    const half = (x: number, y: number, z: number) => Math.max(b.field(x, y, z), x);
    const hm = meshField(half, { min, max: [Math.min(max[0], 2), max[1], max[2]], h: m.cell, lipschitz: b.lipschitz, slack: b.slack });
    dropIslands(hm);
    writeFileSync(path.join(OUT, `${slug}-section.stl`), new Uint8Array(toStl(hm, `${p.name} section`)));
  }
  designs.push({ index: i + 1, base: PICKED ? PICK[Math.floor(i / PER)] : undefined, undercling: b.undercling, slug, link: `/handles#h=${encodeParams(p)}`, params: p, size: hi.map((v, a) => +(v - lo[a]).toFixed(1)), volume_cm3: +(m.volume / 1000).toFixed(1), tris: m.indices.length / 3, cell: +m.cell.toFixed(2), bolts: b.bolts, warnings: b.warnings, notes: b.notes });
  console.log(`${slug.padEnd(28)} ${(hi[0] - lo[0]).toFixed(0)}×${(hi[1] - lo[1]).toFixed(0)}×${(hi[2] - lo[2]).toFixed(0)} mm  ${(m.indices.length / 3 / 1000).toFixed(0)}k tris  ${((performance.now() - t0) / 1000).toFixed(1)} s${b.warnings.length ? "  ⚠ " + b.warnings.join(" | ") : ""}`);
}
const merged = [...prior.filter((d) => !designs.some((e) => e.index === d.index)), ...designs].sort((a, b) => a.index - b.index);
if (!CHECK) writeFileSync(path.join(OUT, "designs.json"), JSON.stringify({ seed: SEED, n: N, designs: merged }, null, 1));
