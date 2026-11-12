// Sampling, repair, mutation, crossover and diversity selection over the
// gene catalogue. Everything is seeded: the same seed gives the same sheet
// in the browser, in vitest and in the headless contact-sheet script.

import { active, CATALOG, defaults, geneByPath, matLabel, optLabel, type Gene, type RangeGene } from "./catalog";
import { gauss, getPath, hashSeed, isFlatFront, isLocked, nameFor, rng, seedId, setPath, type StyleGenome } from "./genome";
import { isCurvy, layout } from "./shape";

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

function classicOf(gene: RangeGene, g: StyleGenome): [number, number] {
  const c = typeof gene.classic === "function" ? gene.classic(g) : gene.classic;
  const lo = clamp(Math.min(c[0], c[1]), gene.min, gene.max);
  const hi = clamp(Math.max(c[0], c[1]), gene.min, gene.max);
  return [lo, hi];
}

function quantise(gene: RangeGene, v: number): number {
  const q = gene.int ? Math.round(v) : Math.round(v / gene.step) * gene.step;
  return clamp(+q.toFixed(4), gene.min, gene.max);
}

/** Draw one gene's value given the genes already set. */
export function drawGene(gene: Gene, g: StyleGenome, r: () => number, wildness: number): any {
  if (gene.kind === "color") return gene.palette[Math.floor(r() * gene.palette.length)];
  if (gene.kind === "range") {
    const [lo, hi] = classicOf(gene, g);
    const a = lo + (gene.min - lo) * wildness;
    const b = hi + (gene.max - hi) * wildness;
    return quantise(gene, a + (b - a) * r());
  }
  const over = gene.weights?.(g);
  const ws = gene.options.map((o) => {
    const classic = over?.[String(o.v)] ?? o.w;
    return Math.max(0, classic * (1 - wildness) + (o.wild ?? 1) * wildness);
  });
  const total = ws.reduce((s, w) => s + w, 0) || 1;
  let x = r() * total;
  for (let i = 0; i < ws.length; i++) {
    x -= ws[i];
    if (x <= 0) return gene.options[i].v;
  }
  return gene.options[gene.options.length - 1].v;
}

/** A fresh design from the catalogue. `base` supplies the values of locked genes. */
export function sample(seed: number, wildness = 0.35, base?: StyleGenome): StyleGenome {
  const r = rng(seed);
  const g = base ? structuredClone(base) : defaults(seed);
  g.seed = seed;
  g.name = nameFor(seed);
  for (const gene of CATALOG) {
    if (base && isLocked(base, gene.path)) continue;
    // Draw every gene (inactive ones too) so a seed always consumes the same randomness.
    const v = drawGene(gene, g, r, wildness);
    if (active(gene, g)) setPath(g, gene.path, v);
  }
  return repair(g);
}

// ---------------------------------------------------------------- repair

/** Set a gene unless it is locked; returns whether it changed. */
function put(g: StyleGenome, path: string, v: any): boolean {
  if (isLocked(g, path) || getPath(g, path) === v) return false;
  setPath(g, path, v);
  return true;
}

/** Make a genome buildable and plausible: the rules in docs/design.md (constraints). */
export function repair(g: StyleGenome): StyleGenome {
  const f = g.form;
  const A = f.archetype;
  // Forms that fix proportions.
  if (A === "sphere") {
    put(g, "form.width", f.height);
    put(g, "form.depth", f.height);
  }
  if (A === "cylinder") put(g, "form.depth", f.width);
  if (A === "obelisk" && f.height < 3 * f.width) put(g, "form.height", Math.min(1500, Math.round(3 * f.width)));
  if (A === "egg" || A === "sphere") {
    put(g, "form.split", "none");
    put(g, "details.fluting", "none");
  }
  if (f.height <= 600) put(g, "form.split", "none");
  const maxEdge = 0.45 * Math.min(f.width * Math.min(1, f.taper_w), f.depth * Math.min(1, f.taper_d), f.height);
  if (f.edge_size > maxEdge) put(g, "form.edge_size", Math.round(maxEdge));

  // Curved fronts have no flat baffle: parts sit on the surface.
  if (!isFlatFront(g)) {
    put(g, "baffle.kind", "none");
    if (g.port.kind === "slot_front") put(g, "port.kind", "round_front");
    if (g.grille.kind === "slats" || g.grille.kind === "ribs") put(g, "grille.kind", "none");
    if (g.waveguide.mount === "integrated") put(g, "waveguide.mount", "embedded");
  } else if (g.baffle.kind === "none") put(g, "baffle.kind", "flush");

  // Coaxials carry their own tweeter.
  if (g.layout.arrangement === "coax") put(g, "waveguide.mount", "none");
  if (g.layout.arrangement === "horizontal" && (g.waveguide.mount === "top_pod" || g.waveguide.mount === "top_horn")) put(g, "waveguide.mount", "none");
  if (g.waveguide.mount === "top_horn" && f.height < 500) put(g, "waveguide.mount", "top_pod");
  const S = g.support;
  if (g.port.kind === "plinth" || g.layout.arrangement === "down") {
    if (!["plinth", "spikes", "pucks", "balls", "outrigger"].includes(S.kind) && !put(g, "support.kind", "plinth")) put(g, "port.kind", "rear");
  }
  if ((S.kind === "column" || S.kind === "tripod") && f.height > 700) put(g, "support.kind", "spikes");
  // Each support kind has a plausible height band (wildness can't make 600 mm spikes).
  const band = ({ spikes: [15, 80], balls: [15, 70], pucks: [6, 40], plinth: [18, 120], outrigger: [22, 90], column: [250, 750], tripod: [150, 700], sled: [25, 160] } as Record<string, [number, number]>)[S.kind];
  if (band && (S.height < band[0] || S.height > band[1])) put(g, "support.height", Math.round(Math.min(band[1], Math.max(band[0], S.height))));
  if (A === "sphere" || A === "egg") {
    if (S.kind === "outrigger" || S.kind === "sled" || S.kind === "plinth") put(g, "support.kind", f.height < 520 ? "tripod" : "pucks");
    if (S.kind === "none" || S.kind === "spikes" || S.kind === "balls") put(g, "support.kind", "pucks");
  }
  if (["side_woofer", "opposed"].includes(g.layout.arrangement) && isCurvy(g) && A !== "cylinder") put(g, "layout.arrangement", "tm");

  // Waveguide mouth must fit the front.
  const fw = isFlatFront(g) ? f.width * Math.min(1, f.taper_w) - 2 * (f.edge === "sharp" ? 2.5 : f.edge_size) - 20 : f.width * 0.7;
  if (g.waveguide.mount === "embedded" || g.waveguide.mount === "integrated") {
    if (g.waveguide.mouth > fw) put(g, "waveguide.mouth", Math.max(70, Math.round(fw / 5) * 5));
  }

  // Drivers must fit: shrink gaps, then woofers, then the count, then fall back to a plain stack.
  for (let i = 0; i < 160; i++) {
    const L = layout(g);
    if (L.fits) break;
    const p = L.problems.join(" ");
    if (p.includes("side woofer") && put(g, "layout.arrangement", "tm")) continue;
    if (p.includes("port") && put(g, "port.kind", "rear")) continue;
    if (p.includes("wider")) {
      // Narrow front: ease big roundovers, move the stack down a narrowing form, then widen.
      if (f.edge_size > 8 && f.edge !== "sharp" && put(g, "form.edge_size", Math.round(f.edge_size * 0.7))) continue;
      if ((f.taper_w < 0.9 || isCurvy(g)) && !p.includes("bottom") && g.layout.position > 0.62 && put(g, "layout.position", +(g.layout.position - 0.04).toFixed(3))) continue;
      if (A === "sphere" ? f.height < 700 && put(g, "form.height", f.height + 15) && put(g, "form.width", f.height) && put(g, "form.depth", f.height) : f.width < 500 && put(g, "form.width", f.width + 15)) continue;
    }
    if (g.layout.spacing > 0.04 && put(g, "layout.spacing", +(g.layout.spacing * 0.6).toFixed(3))) continue;
    if (p.includes("bottom") && g.layout.position < 0.94 && put(g, "layout.position", +(g.layout.position + 0.03).toFixed(3))) continue;
    if (g.waveguide.mouth > 90 && (g.waveguide.mount === "embedded" || g.waveguide.mount === "integrated") && put(g, "waveguide.mouth", g.waveguide.mouth - 10)) continue;
    if (g.layout.woofer_d > 85 && put(g, "layout.woofer_d", g.layout.woofer_d - 10)) continue;
    if (g.layout.mid && put(g, "layout.mid", false)) continue;
    if (g.layout.woofer_count > 1 && put(g, "layout.woofer_count", g.layout.woofer_count - 1)) continue;
    if (g.layout.arrangement !== "tm" && put(g, "layout.arrangement", "tm")) continue;
    if (g.waveguide.mount !== "none" && put(g, "waveguide.mount", "none")) continue;
    if (A !== "sphere" && put(g, "form.height", Math.min(1500, f.height + 40))) continue;
    break;
  }
  return g;
}

// ---------------------------------------------------------------- variation

/** Change each unlocked gene with probability `rate`. Ranges move by a Gaussian step. */
export function mutate(parent: StyleGenome, seed: number, rate = 0.3, wildness = 0.5): StyleGenome {
  const r = rng(seed);
  const g = structuredClone(parent);
  g.seed = seed;
  g.name = nameFor(seed);
  for (const gene of CATALOG) {
    const hit = r() < rate;
    const fresh = drawGene(gene, g, r, wildness);
    const step = gauss(r);
    if (!hit || isLocked(g, gene.path) || !active(gene, g)) continue;
    if (gene.kind === "range") {
      const span = gene.max - gene.min;
      setPath(g, gene.path, quantise(gene, getPath(g, gene.path) + step * span * (0.06 + 0.18 * wildness)));
    } else setPath(g, gene.path, fresh);
  }
  return repair(g);
}

/** Uniform crossover by gene group, so a form, a layout or a material scheme travels whole. */
export function crossover(a: StyleGenome, b: StyleGenome, seed: number): StyleGenome {
  const r = rng(seed);
  const g = structuredClone(a);
  g.seed = seed;
  g.name = nameFor(seed);
  const groups = [...new Set(CATALOG.map((x) => x.group))];
  const pick = new Map(groups.map((grp) => [grp, r() < 0.5]));
  for (const gene of CATALOG) {
    if (isLocked(a, gene.path) || !pick.get(gene.group)) continue;
    setPath(g, gene.path, structuredClone(getPath(b, gene.path)));
  }
  return repair(g);
}

// ---------------------------------------------------------------- distance

/** Gower-style distance in [0, 1]: enum mismatches and normalised range differences, weighted per gene. */
export function distance(a: StyleGenome, b: StyleGenome): number {
  let s = 0;
  let w = 0;
  for (const gene of CATALOG) {
    const on = active(gene, a) || active(gene, b);
    if (!on) continue;
    const k = gene.weight ?? 1;
    const va = getPath(a, gene.path);
    const vb = getPath(b, gene.path);
    let d: number;
    if (gene.kind === "range") d = Math.min(1, Math.abs(va - vb) / (gene.max - gene.min || 1)) * 2;
    else d = va === vb ? 0 : 1;
    s += k * Math.min(1, d);
    w += k;
  }
  return w ? s / w : 0;
}

/**
 * How ordinary a design is under the classic prior, in (0, 1]: the geometric
 * mean, over the heavily weighted choices (form, layout, waveguide, port,
 * support, body material), of each choice's weight relative to the likeliest.
 */
export function typicality(g: StyleGenome): number {
  let s = 0;
  let k = 0;
  for (const gene of CATALOG) {
    if (gene.kind !== "enum" || (gene.weight ?? 1) < 1.5 || !active(gene, g)) continue;
    const over = gene.weights?.(g);
    const w = (o: { v: any; w: number }) => over?.[String(o.v)] ?? o.w;
    const max = Math.max(...gene.options.map(w));
    const sel = gene.options.find((o) => o.v === getPath(g, gene.path));
    if (!sel || max <= 0) continue;
    s += Math.log(Math.max(0.01, w(sel) / max));
    k++;
  }
  return k ? Math.exp(s / k) : 1;
}

/**
 * Greedy farthest-point pick of `n` designs from `pool`, starting from `keep`
 * (kept as is). Below wildness 1 the distance is scaled by typicality, so a
 * classic sheet stays mostly classic while still spreading out.
 */
export function pickDiverse(pool: StyleGenome[], n: number, keep: StyleGenome[] = [], wildness = 1): StyleGenome[] {
  const chosen = [...keep];
  const rest = [...pool];
  const bias = 2.5 * (1 - wildness);
  const typ = rest.map((c) => (bias > 0 ? typicality(c) ** bias : 1));
  const minD = rest.map((c) => (chosen.length ? Math.min(...chosen.map((k) => distance(c, k))) : Infinity));
  if (!chosen.length && rest.length) {
    chosen.push(rest.shift()!);
    minD.shift();
    typ.shift();
    for (let i = 0; i < rest.length; i++) minD[i] = distance(rest[i], chosen[0]);
  }
  while (chosen.length < n && rest.length) {
    let best = 0;
    for (let i = 1; i < rest.length; i++) if (minD[i] * typ[i] > minD[best] * typ[best]) best = i;
    const c = rest.splice(best, 1)[0];
    minD.splice(best, 1);
    typ.splice(best, 1);
    chosen.push(c);
    for (let i = 0; i < rest.length; i++) minD[i] = Math.min(minD[i], distance(rest[i], c));
  }
  return chosen;
}

export interface SheetSpec {
  n: number;
  seed: number;
  wildness: number;
  /** Variations of this design (its locks hold). */
  base?: StyleGenome;
  /** Parents to breed from (kept as the first tiles). */
  parents?: StyleGenome[];
}

/** A contact sheet of distinct designs: oversample, then pick by farthest point. */
export function diverseSheet(spec: SheetSpec): StyleGenome[] {
  const { n, seed, wildness } = spec;
  const over = Math.max(4, Math.round(8 - 4 * (n / 96)));
  const pool: StyleGenome[] = [];
  const parents = spec.parents ?? [];
  for (let i = 0; i < n * over; i++) {
    const s = hashSeed(seed, i);
    if (parents.length >= 2) {
      const r = rng(s);
      const a = parents[Math.floor(r() * parents.length)];
      let b = parents[Math.floor(r() * parents.length)];
      if (b === a) b = parents[(parents.indexOf(a) + 1) % parents.length];
      pool.push(mutate(crossover(a, b, hashSeed(s, 1)), hashSeed(s, 2), 0.12 + 0.25 * wildness, wildness));
    } else if (parents.length === 1 || spec.base) {
      pool.push(mutate(parents[0] ?? spec.base!, s, 0.15 + 0.45 * wildness, wildness));
    } else pool.push(sample(s, wildness));
  }
  const keep = parents.length ? parents : spec.base ? [spec.base] : [];
  return pickDiverse(pool, n, keep, wildness);
}

// ---------------------------------------------------------------- captions

export function caption(g: StyleGenome): string {
  const parts = [optLabel("form.archetype", g.form.archetype).toLowerCase()];
  parts.push(optLabel("layout.arrangement", g.layout.arrangement).toLowerCase());
  if (g.waveguide.mount !== "none") parts.push(optLabel("waveguide.mount", g.waveguide.mount).toLowerCase() + " wg");
  if (g.grille.kind !== "none") parts.push(optLabel("grille.kind", g.grille.kind).toLowerCase() + " grille");
  if (g.support.kind !== "none") parts.push(optLabel("support.kind", g.support.kind).toLowerCase());
  const body = matLabel(g.materials.body).toLowerCase();
  const baffle = g.materials.baffle === "match" ? "" : "/" + matLabel(g.materials.baffle).toLowerCase();
  parts.push(body + baffle);
  return parts.join(" · ");
}

export function sizeLabel(g: StyleGenome): string {
  return `${Math.round(g.form.width)}×${Math.round(g.form.height)}×${Math.round(g.form.depth)} mm`;
}

export const tileId = (g: StyleGenome) => seedId(g.seed);

/** Every catalogue gene path (for tests and the editor). */
export const GENE_PATHS = CATALOG.map((g) => g.path);
export { geneByPath };
