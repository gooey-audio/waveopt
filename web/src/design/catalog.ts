// The gene catalogue: one table that drives sampling, mutation, the
// distance between designs, the editor panel and the tile captions.
// See docs/design.md for where each gene comes from.

import { isFlatFront, type StyleGenome } from "./genome";

export type Group = "form" | "baffle" | "layout" | "waveguide" | "port" | "grille" | "support" | "materials" | "details";

export const GROUPS: { id: Group; label: string }[] = [
  { id: "form", label: "Form" },
  { id: "baffle", label: "Baffle" },
  { id: "layout", label: "Drivers" },
  { id: "waveguide", label: "Waveguide" },
  { id: "port", label: "Port" },
  { id: "grille", label: "Grille" },
  { id: "support", label: "Feet & stand" },
  { id: "materials", label: "Materials" },
  { id: "details", label: "Details" },
];

export interface Opt {
  v: any;
  label: string;
  /** Weight under the classic prior (wildness 0). */
  w: number;
  /** Weight at wildness 1 (default 1: everything equally likely). */
  wild?: number;
}

interface Base {
  path: string;
  label: string;
  group: Group;
  /** Gene only matters (is sampled, shown and compared) when this holds. */
  when?: (g: StyleGenome) => boolean;
  /** Weight in the design distance (default 1). */
  weight?: number;
}

export interface EnumGene extends Base {
  kind: "enum";
  options: Opt[];
  /** Classic weights that depend on genes sampled earlier. */
  weights?: (g: StyleGenome) => Record<string, number>;
}

export interface RangeGene extends Base {
  kind: "range";
  min: number;
  max: number;
  step: number;
  unit?: string;
  int?: boolean;
  /** Classic prior interval; wildness widens it to [min, max]. */
  classic: [number, number] | ((g: StyleGenome) => [number, number]);
}

export interface ColorGene extends Base {
  kind: "color";
  palette: string[];
}

export type Gene = EnumGene | RangeGene | ColorGene;

// ---------------------------------------------------------------- materials

export type MatFamily = "wood" | "paint" | "stone" | "metal" | "soft" | "other";

export const MATERIALS: { id: string; label: string; family: MatFamily }[] = [
  { id: "walnut", label: "Walnut", family: "wood" },
  { id: "oak", label: "Oak", family: "wood" },
  { id: "ash", label: "Ash", family: "wood" },
  { id: "black_ash", label: "Black ash", family: "wood" },
  { id: "birch_ply", label: "Birch ply", family: "wood" },
  { id: "bamboo", label: "Bamboo", family: "wood" },
  { id: "lacquer", label: "Satin lacquer", family: "paint" },
  { id: "lacquer_gloss", label: "Gloss lacquer", family: "paint" },
  { id: "concrete", label: "Concrete", family: "stone" },
  { id: "terrazzo", label: "Terrazzo", family: "stone" },
  { id: "marble", label: "Marble", family: "stone" },
  { id: "aluminium", label: "Brushed aluminium", family: "metal" },
  { id: "anodised", label: "Anodised (accent)", family: "metal" },
  { id: "black_metal", label: "Black metal", family: "metal" },
  { id: "brass", label: "Brass", family: "metal" },
  { id: "copper", label: "Copper", family: "metal" },
  { id: "cork", label: "Cork", family: "soft" },
  { id: "felt", label: "Felt (fabric colour)", family: "soft" },
  { id: "leather", label: "Leather", family: "soft" },
  { id: "rubber", label: "Rubber", family: "soft" },
  { id: "ceramic", label: "Glazed ceramic", family: "other" },
  { id: "epoxy", label: "Cast epoxy", family: "other" },
  { id: "match", label: "Same as body", family: "other" },
];

export const matLabel = (id: string) => MATERIALS.find((m) => m.id === id)?.label ?? id;

const mats = (w: Record<string, number>, wild: Record<string, number> = {}): Opt[] =>
  MATERIALS.filter((m) => m.id in w || m.id in wild).map((m) => ({ v: m.id, label: m.label, w: w[m.id] ?? 0, wild: wild[m.id] ?? Math.max(0.45, Math.sqrt(w[m.id] ?? 0)) }));

export const PAINT = ["#ece8df", "#d9d2c3", "#1d1d1f", "#3a3a3c", "#7d8b74", "#2f4a3a", "#b5653f", "#c9952b", "#283a5c", "#1e3fb4", "#6e2a2a", "#e3b5b0", "#e45d2a", "#9aa7a8"];
export const ACCENT = ["#c9a14a", "#b87333", "#d03b3b", "#e45d2a", "#1e3fb4", "#5fb39a", "#e8e4d9", "#111111"];
export const FABRIC = ["#2b2b2d", "#bdb3a3", "#5a6470", "#55603f", "#8a4b32", "#26324a", "#d8d2c6"];

/** Waveguide presets from the studio that can be dropped into a design (meshed by horn-wasm). */
export const STUDIO_WAVEGUIDES = ["Six-petal flower", "Fluted superellipse", "Vortex (twisted creases)", "C4 · Square Twister", "C4 · Cross Ribs", "Round OS", "Tritonia formula (Ath) 180×156"];

// ---------------------------------------------------------------- helpers

const tall = (g: StyleGenome) => g.form.height > 700;
const short = (g: StyleGenome) => g.form.height < 520;
const A = (g: StyleGenome) => g.form.archetype;
const isOneOf = (g: StyleGenome, ...a: string[]) => a.includes(A(g));
const notSphere = (g: StyleGenome) => !isOneOf(g, "sphere", "egg");

// ---------------------------------------------------------------- genes

export const CATALOG: Gene[] = [
  // Form ---------------------------------------------------------
  {
    path: "form.archetype",
    label: "Form",
    group: "form",
    kind: "enum",
    weight: 3,
    options: [
      { v: "box", label: "Box", w: 3 },
      { v: "rounded", label: "Rounded box", w: 3 },
      { v: "chamfered", label: "Chamfered box", w: 1 },
      { v: "tapered", label: "Tapered", w: 1 },
      { v: "raked", label: "Raked baffle", w: 0.8 },
      { v: "wedge", label: "Wedge", w: 0.5 },
      { v: "lute", label: "Lute", w: 0.6, wild: 1.2 },
      { v: "obelisk", label: "Obelisk", w: 0.4, wild: 1.1 },
      { v: "pyramid", label: "Pyramid", w: 0.05 },
      { v: "cylinder", label: "Cylinder", w: 0.3, wild: 1.1 },
      { v: "egg", label: "Egg", w: 0.2, wild: 1.2 },
      { v: "sphere", label: "Sphere", w: 0.15 },
    ],
  },
  {
    path: "form.height",
    label: "Height",
    group: "form",
    kind: "range",
    min: 160,
    max: 1500,
    step: 5,
    unit: "mm",
    weight: 1.5,
    classic: (g) => ({ sphere: [180, 340], egg: [300, 1000], obelisk: [950, 1350], pyramid: [450, 1100] } as Record<string, [number, number]>)[A(g)] ?? [260, 1100],
  },
  {
    path: "form.width",
    label: "Width",
    group: "form",
    kind: "range",
    min: 110,
    max: 520,
    step: 5,
    unit: "mm",
    when: (g) => A(g) !== "sphere",
    classic: (g) => (A(g) === "obelisk" ? [140, 220] : A(g) === "pyramid" ? [300, 440] : g.form.height < 400 ? [160, 240] : [180, 300]),
  },
  {
    path: "form.depth",
    label: "Depth",
    group: "form",
    kind: "range",
    min: 110,
    max: 560,
    step: 5,
    unit: "mm",
    when: (g) => !isOneOf(g, "sphere", "cylinder"),
    classic: (g) => [Math.max(140, g.form.width * 0.95), Math.min(480, g.form.width * 1.45)],
  },
  {
    path: "form.edge",
    label: "Edges",
    group: "form",
    kind: "enum",
    when: notSphere,
    options: [
      { v: "sharp", label: "Sharp", w: 1 },
      { v: "radius", label: "Radius", w: 1 },
      { v: "chamfer", label: "Chamfer", w: 0.3 },
    ],
    weights: (g) => ({ box: { sharp: 3, radius: 1, chamfer: 0.2 }, rounded: { sharp: 0, radius: 1, chamfer: 0 }, chamfered: { sharp: 0, radius: 0, chamfer: 1 }, cylinder: { sharp: 1, radius: 2, chamfer: 0.3 } } as any)[A(g)] ?? { sharp: 1.5, radius: 1.5, chamfer: 0.3 },
  },
  {
    path: "form.edge_size",
    label: "Edge size",
    group: "form",
    kind: "range",
    min: 0,
    max: 80,
    step: 1,
    unit: "mm",
    when: (g) => notSphere(g) && g.form.edge !== "sharp",
    classic: (g) => (A(g) === "rounded" ? [18, 48] : g.form.edge === "chamfer" ? [8, 24] : [6, 20]),
  },
  {
    path: "form.plan_front",
    label: "Front curvature",
    group: "form",
    kind: "range",
    min: 1.6,
    max: 8,
    step: 0.1,
    when: (g) => isOneOf(g, "cylinder", "egg", "sphere"),
    classic: (g) => (A(g) === "cylinder" ? [2, 2.6] : [2, 2.2]),
  },
  {
    path: "form.plan_back",
    label: "Back curvature",
    group: "form",
    kind: "range",
    min: 1.4,
    max: 8,
    step: 0.1,
    when: (g) => isOneOf(g, "cylinder", "egg", "sphere", "lute"),
    classic: (g) => (A(g) === "lute" ? [2, 2.8] : [2, 2.4]),
  },
  {
    path: "form.tail",
    label: "Tail (keel back)",
    group: "form",
    kind: "range",
    min: 0,
    max: 0.9,
    step: 0.01,
    when: (g) => A(g) !== "pyramid",
    classic: (g) => (A(g) === "lute" ? [0.35, 0.7] : A(g) === "egg" ? [0, 0.35] : [0, 0]),
  },
  {
    path: "form.taper_w",
    label: "Top width",
    group: "form",
    kind: "range",
    min: 0.25,
    max: 1.4,
    step: 0.01,
    when: (g) => !isOneOf(g, "sphere", "egg"),
    classic: (g) => (({ tapered: [0.62, 0.85], pyramid: [0.22, 0.4], obelisk: [0.82, 1] } as Record<string, [number, number]>)[A(g)] ?? [1, 1]),
  },
  {
    path: "form.taper_d",
    label: "Top depth",
    group: "form",
    kind: "range",
    min: 0.3,
    max: 1.3,
    step: 0.01,
    when: (g) => !isOneOf(g, "sphere", "egg", "cylinder"),
    classic: (g) => (({ wedge: [0.35, 0.6], tapered: [0.75, 0.95], pyramid: [0.25, 0.45] } as Record<string, [number, number]>)[A(g)] ?? [1, 1]),
  },
  {
    path: "form.bow",
    label: "Side bow",
    group: "form",
    kind: "range",
    min: -0.12,
    max: 0.35,
    step: 0.01,
    when: (g) => !isOneOf(g, "sphere", "egg"),
    classic: (g) => (A(g) === "lute" ? [0.04, 0.14] : [0, 0]),
  },
  {
    path: "form.rake_deg",
    label: "Lean",
    group: "form",
    kind: "range",
    min: -4,
    max: 14,
    step: 0.5,
    unit: "°",
    classic: (g) => (A(g) === "raked" ? [5, 10] : [0, 0]),
  },
  {
    path: "form.belly",
    label: "Widest at",
    group: "form",
    kind: "range",
    min: 0.28,
    max: 0.72,
    step: 0.01,
    when: (g) => A(g) === "egg",
    classic: [0.38, 0.47],
  },
  {
    path: "form.split",
    label: "Modules",
    group: "form",
    kind: "enum",
    when: (g) => notSphere(g) && g.form.height > 600,
    options: [
      { v: "none", label: "One piece", w: 1 },
      { v: "split", label: "Stacked with shadow gap", w: 0.1, wild: 0.6 },
    ],
  },
  {
    path: "form.split_at",
    label: "Split height",
    group: "form",
    kind: "range",
    min: 0.2,
    max: 0.85,
    step: 0.01,
    when: (g) => g.form.split === "split",
    classic: [0.55, 0.7],
  },

  // Baffle -------------------------------------------------------
  {
    path: "baffle.kind",
    label: "Baffle",
    group: "baffle",
    kind: "enum",
    when: isFlatFront,
    options: [
      { v: "flush", label: "Flush", w: 3 },
      { v: "inset", label: "Inset panel", w: 1 },
      { v: "proud", label: "Proud panel", w: 0.5 },
      { v: "panel", label: "Contrast panel, shadow gap", w: 1 },
    ],
  },
  {
    path: "baffle.depth",
    label: "Baffle step",
    group: "baffle",
    kind: "range",
    min: 2,
    max: 30,
    step: 1,
    unit: "mm",
    when: (g) => isFlatFront(g) && g.baffle.kind !== "flush",
    classic: [4, 12],
  },

  // Layout -------------------------------------------------------
  {
    path: "layout.arrangement",
    label: "Arrangement",
    group: "layout",
    kind: "enum",
    weight: 2,
    options: [
      { v: "tm", label: "Tweeter over woofer", w: 4 },
      { v: "mtm", label: "MTM", w: 1 },
      { v: "offset", label: "Offset tweeter", w: 0.8 },
      { v: "coax", label: "Coaxial", w: 0.6 },
      { v: "horizontal", label: "Horizontal", w: 0.1, wild: 0.6 },
      { v: "array", label: "Line array", w: 0.15 },
      { v: "side_woofer", label: "Side woofer", w: 0.3 },
      { v: "opposed", label: "Opposed woofers", w: 0.15 },
      { v: "down", label: "Down-firing woofer", w: 0.1 },
    ],
    weights: (g) => (short(g) ? { tm: 4, mtm: 0.2, offset: 0.8, coax: 1, horizontal: 0.1, array: 0, side_woofer: 0.1, opposed: 0, down: 0 } : { tm: 3, mtm: 1.5, offset: 0.6, coax: 0.5, horizontal: 0, array: 0.3, side_woofer: 0.5, opposed: 0.3, down: 0.2 }),
  },
  {
    path: "layout.woofer_d",
    label: "Woofer size",
    group: "layout",
    kind: "range",
    min: 75,
    max: 380,
    step: 5,
    unit: "mm",
    classic: (g) => (g.form.height < 400 ? [110, 175] : g.form.height < 800 ? [140, 220] : [160, 265]),
  },
  {
    path: "layout.woofer_count",
    label: "Woofers",
    group: "layout",
    kind: "range",
    min: 1,
    max: 8,
    step: 1,
    int: true,
    classic: (g) => (({ array: [4, 6], mtm: [2, 2], opposed: [2, 2], horizontal: [2, 2], tm: tall(g) ? [1, 2] : [1, 1] } as Record<string, [number, number]>)[g.layout.arrangement] ?? [1, 1]),
  },
  {
    path: "layout.mid",
    label: "Midrange",
    group: "layout",
    kind: "enum",
    when: (g) => !["coax", "horizontal"].includes(g.layout.arrangement),
    options: [
      { v: false, label: "Two-way", w: 1 },
      { v: true, label: "Three-way", w: 0.2, wild: 0.8 },
    ],
    weights: (g) => (tall(g) ? { false: 1, true: 0.5 } : { false: 1, true: 0.05 }),
  },
  { path: "layout.tweeter_d", label: "Tweeter dome", group: "layout", kind: "range", min: 19, max: 38, step: 1, unit: "mm", weight: 0.3, classic: [25, 28] },
  { path: "layout.position", label: "Stack top", group: "layout", kind: "range", min: 0.55, max: 0.98, step: 0.01, classic: [0.86, 0.95] },
  { path: "layout.spacing", label: "Driver gap", group: "layout", kind: "range", min: 0.02, max: 0.6, step: 0.01, classic: [0.05, 0.16] },
  { path: "layout.offset", label: "Tweeter offset", group: "layout", kind: "range", min: -0.7, max: 0.7, step: 0.01, when: (g) => g.layout.arrangement === "offset", classic: [0.3, 0.5] },
  {
    path: "layout.trim",
    label: "Trim rings",
    group: "layout",
    kind: "enum",
    options: [
      { v: "none", label: "None", w: 3 },
      { v: "black", label: "Black", w: 1 },
      { v: "metal", label: "Metal", w: 1 },
      { v: "contrast", label: "Accent", w: 0.4 },
    ],
  },

  // Waveguide ----------------------------------------------------
  {
    path: "waveguide.mount",
    label: "Waveguide",
    group: "waveguide",
    kind: "enum",
    weight: 2,
    when: (g) => g.layout.arrangement !== "coax",
    options: [
      { v: "none", label: "None (dome)", w: 3 },
      { v: "embedded", label: "Embedded", w: 1.5 },
      { v: "integrated", label: "Integrated into baffle", w: 0.35 },
      { v: "top_pod", label: "Pod on top", w: 0.35, wild: 1.1 },
      { v: "top_horn", label: "Horn on top", w: 0.08, wild: 0.8 },
    ],
  },
  {
    path: "waveguide.shape",
    label: "Mouth",
    group: "waveguide",
    kind: "enum",
    when: (g) => g.waveguide.mount !== "none" && g.layout.arrangement !== "coax",
    options: [
      { v: "round", label: "Round", w: 2 },
      { v: "oval", label: "Oval", w: 1 },
      { v: "rect", label: "Rectangular", w: 1 },
      { v: "conical", label: "Conical", w: 0.4 },
      ...STUDIO_WAVEGUIDES.map((n) => ({ v: `studio:${n}`, label: `Studio · ${n}`, w: 0.05, wild: 0.25 })),
    ],
  },
  {
    path: "waveguide.mouth",
    label: "Mouth width",
    group: "waveguide",
    kind: "range",
    min: 70,
    max: 520,
    step: 5,
    unit: "mm",
    when: (g) => g.waveguide.mount !== "none" && g.layout.arrangement !== "coax",
    classic: (g) => (({ integrated: [g.form.width * 0.7, g.form.width * 0.88], top_pod: [100, 160], top_horn: [260, 440] } as Record<string, [number, number]>)[g.waveguide.mount] ?? [110, 170]),
  },
  {
    path: "waveguide.depth",
    label: "Horn depth",
    group: "waveguide",
    kind: "range",
    min: 0.15,
    max: 1.2,
    step: 0.01,
    when: (g) => g.waveguide.mount !== "none" && g.layout.arrangement !== "coax",
    classic: [0.32, 0.55],
  },
  {
    path: "waveguide.pod",
    label: "Pod",
    group: "waveguide",
    kind: "enum",
    when: (g) => g.waveguide.mount === "top_pod",
    options: [
      { v: "sphere", label: "Sphere", w: 1 },
      { v: "bullet", label: "Bullet", w: 1 },
      { v: "box", label: "Box", w: 1 },
      { v: "disc", label: "Disc", w: 0.5 },
      { v: "egg", label: "Egg head", w: 0.6 },
    ],
  },

  // Port ---------------------------------------------------------
  {
    path: "port.kind",
    label: "Port",
    group: "port",
    kind: "enum",
    weight: 1.5,
    options: [
      { v: "none", label: "Sealed", w: 1.3 },
      { v: "round_front", label: "Round, front", w: 2 },
      { v: "slot_front", label: "Slot, front", w: 1 },
      { v: "rear", label: "Rear", w: 1.4 },
      { v: "plinth", label: "Down into the plinth", w: 0.3 },
      { v: "side_slots", label: "Side slots", w: 0.2 },
      { v: "trumpet", label: "Flared trumpet", w: 0.3 },
      { v: "side_pr", label: "Side passive radiator", w: 0.3 },
    ],
  },
  { path: "port.size", label: "Port size", group: "port", kind: "range", min: 25, max: 120, step: 1, unit: "mm", when: (g) => g.port.kind !== "none", classic: [40, 72] },
  { path: "port.count", label: "Ports", group: "port", kind: "range", min: 1, max: 3, step: 1, int: true, when: (g) => ["round_front", "rear", "trumpet"].includes(g.port.kind), classic: [1, 2] },

  // Grille -------------------------------------------------------
  {
    path: "grille.kind",
    label: "Grille",
    group: "grille",
    kind: "enum",
    options: [
      { v: "none", label: "None", w: 5 },
      { v: "fabric", label: "Fabric", w: 0.7 },
      { v: "perforated", label: "Perforated metal", w: 0.3 },
      { v: "slats", label: "Wood slats", w: 0.3 },
      { v: "ribs", label: "Horizontal ribs", w: 0.2 },
    ],
  },
  {
    path: "grille.coverage",
    label: "Grille covers",
    group: "grille",
    kind: "enum",
    when: (g) => g.grille.kind !== "none",
    options: [
      { v: "full", label: "Whole baffle", w: 1 },
      { v: "woofers", label: "Woofers only", w: 0.7 },
    ],
  },

  // Support ------------------------------------------------------
  {
    path: "support.kind",
    label: "Support",
    group: "support",
    kind: "enum",
    weight: 1.5,
    options: [
      { v: "none", label: "None", w: 1 },
      { v: "spikes", label: "Spikes", w: 1 },
      { v: "balls", label: "Ball feet", w: 0.5 },
      { v: "pucks", label: "Pucks", w: 1 },
      { v: "plinth", label: "Plinth", w: 1 },
      { v: "outrigger", label: "Outriggers", w: 0.7 },
      { v: "column", label: "Column stand", w: 0.7 },
      { v: "tripod", label: "Tripod", w: 0.4 },
      { v: "sled", label: "Sled", w: 0.3 },
    ],
    weights: (g) => (short(g) ? { none: 2, spikes: 0.1, balls: 0.6, pucks: 1.2, plinth: 0.3, outrigger: 0, column: 2.5, tripod: 1, sled: 0.3 } : { none: 0.5, spikes: 2, balls: 0.4, pucks: 0.5, plinth: 1.5, outrigger: 1.2, column: 0, tripod: 0.1, sled: 0.4 }),
  },
  {
    path: "support.height",
    label: "Support height",
    group: "support",
    kind: "range",
    min: 6,
    max: 750,
    step: 1,
    unit: "mm",
    when: (g) => g.support.kind !== "none",
    classic: (g) => (({ spikes: [25, 45], balls: [25, 45], pucks: [10, 18], plinth: [25, 45], outrigger: [30, 50], column: [480, 640], tripod: [300, 520], sled: [40, 90] } as Record<string, [number, number]>)[g.support.kind] ?? [20, 40]),
  },
  { path: "support.tilt_deg", label: "Tilt back", group: "support", kind: "range", min: 0, max: 12, step: 0.5, unit: "°", when: (g) => ["column", "tripod", "sled", "outrigger"].includes(g.support.kind), classic: [0, 0] },

  // Materials ----------------------------------------------------
  {
    path: "materials.body",
    label: "Body",
    group: "materials",
    kind: "enum",
    weight: 2,
    options: mats({ walnut: 3, oak: 2, ash: 1, black_ash: 1, birch_ply: 0.8, bamboo: 0.3, lacquer: 2.5, lacquer_gloss: 1.2, concrete: 0.3, terrazzo: 0.15, marble: 0.1, aluminium: 0.4, anodised: 0.2, cork: 0.1, felt: 0.25, leather: 0.1, ceramic: 0.2, epoxy: 0.1 }, { copper: 0.4, brass: 0.4 }),
  },
  {
    path: "materials.baffle",
    label: "Baffle",
    group: "materials",
    kind: "enum",
    weight: 1.5,
    options: mats({ match: 4, black_ash: 1, lacquer: 1.5, lacquer_gloss: 0.5, walnut: 0.6, oak: 0.4, aluminium: 0.4, black_metal: 0.6, felt: 0.4, leather: 0.2, concrete: 0.1, terrazzo: 0.1, marble: 0.15, cork: 0.15 }, { brass: 0.5, copper: 0.4, anodised: 0.8 }),
  },
  { path: "materials.trim", label: "Trim & accents", group: "materials", kind: "enum", options: mats({ aluminium: 2, black_metal: 2, brass: 0.8, copper: 0.3, anodised: 0.4, match: 0.5 }) },
  { path: "materials.feet", label: "Feet & stand", group: "materials", kind: "enum", when: (g) => g.support.kind !== "none", options: mats({ black_metal: 2, aluminium: 1.5, brass: 0.6, match: 1, walnut: 0.4, oak: 0.4, marble: 0.2, concrete: 0.2, rubber: 0.3 }) },
  { path: "materials.grille", label: "Grille", group: "materials", kind: "enum", when: (g) => g.grille.kind !== "none", options: mats({ felt: 2, black_metal: 0.8, aluminium: 0.5, walnut: 0.6, oak: 0.6, brass: 0.2 }) },
  { path: "materials.paint", label: "Paint colour", group: "materials", kind: "color", weight: 0.6, palette: PAINT },
  { path: "materials.accent", label: "Accent colour", group: "materials", kind: "color", weight: 0.4, palette: ACCENT },
  { path: "materials.fabric", label: "Fabric colour", group: "materials", kind: "color", weight: 0.4, palette: FABRIC },

  // Details ------------------------------------------------------
  {
    path: "details.fluting",
    label: "Side fluting",
    group: "details",
    kind: "enum",
    when: notSphere,
    options: [
      { v: "none", label: "None", w: 6 },
      { v: "vertical", label: "Vertical", w: 0.3 },
      { v: "horizontal", label: "Horizontal", w: 0.2 },
    ],
  },
  {
    path: "details.band",
    label: "Accent band",
    group: "details",
    kind: "enum",
    options: [
      { v: false, label: "None", w: 6 },
      { v: true, label: "Band", w: 0.4 },
    ],
  },
  { path: "details.band_at", label: "Band height", group: "details", kind: "range", min: 0.05, max: 0.95, step: 0.01, when: (g) => g.details.band, classic: [0.06, 0.14] },
];

export const geneByPath = new Map(CATALOG.map((g) => [g.path, g]));

export function optLabel(path: string, v: any): string {
  const gene = geneByPath.get(path);
  if (gene?.kind !== "enum") return String(v);
  return gene.options.find((o) => o.v === v)?.label ?? String(v);
}

export function active(gene: Gene, g: StyleGenome): boolean {
  return !gene.when || gene.when(g);
}

/** Starting values for every gene (a plain walnut two-way). */
export function defaults(seed = 0): StyleGenome {
  return {
    v: 1,
    seed,
    name: "",
    form: { archetype: "box", width: 220, height: 380, depth: 280, edge: "radius", edge_size: 12, plan_front: 2, plan_back: 2, tail: 0, taper_w: 1, taper_d: 1, bow: 0, rake_deg: 0, belly: 0.42, split: "none", split_at: 0.62 },
    baffle: { kind: "flush", depth: 6 },
    layout: { arrangement: "tm", woofer_d: 165, woofer_count: 1, mid: false, tweeter_d: 26, position: 0.9, spacing: 0.1, offset: 0.4, trim: "none" },
    waveguide: { mount: "none", shape: "round", mouth: 140, depth: 0.42, pod: "sphere" },
    port: { kind: "rear", size: 50, count: 1 },
    grille: { kind: "none", coverage: "full" },
    support: { kind: "none", height: 30, tilt_deg: 0 },
    materials: { body: "walnut", baffle: "match", trim: "black_metal", feet: "black_metal", grille: "felt", paint: PAINT[0], accent: ACCENT[0], fabric: FABRIC[0] },
    details: { fluting: "none", band: false, band_at: 0.1 },
  };
}
