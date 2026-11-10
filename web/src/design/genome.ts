// The style genome: everything that decides how a speaker looks, in mm.
// Pure data (JSON-safe) so it can ride in a URL hash, a saved favourite,
// a contact-sheet manifest or an enclosure design's opaque `style` field.

export type Archetype =
  | "box"
  | "rounded"
  | "chamfered"
  | "tapered"
  | "raked"
  | "wedge"
  | "lute"
  | "obelisk"
  | "pyramid"
  | "cylinder"
  | "egg"
  | "sphere";

export type BaffleKind = "flush" | "inset" | "proud" | "panel" | "none";
export type Arrangement = "tm" | "mtm" | "offset" | "coax" | "horizontal" | "array" | "side_woofer" | "opposed" | "down";
export type WaveguideMount = "none" | "embedded" | "integrated" | "top_pod" | "top_horn";
export type PortKind = "none" | "round_front" | "slot_front" | "rear" | "plinth" | "side_slots" | "trumpet" | "side_pr";
export type GrilleKind = "none" | "fabric" | "perforated" | "slats" | "ribs";
export type SupportKind = "none" | "spikes" | "balls" | "pucks" | "plinth" | "outrigger" | "column" | "tripod" | "sled";

/** A woofer position pinned by an enclosure design (mm, x from the baffle centre, y from the cabinet bottom). */
export interface PinnedSlot {
  x: number;
  y: number;
  d: number;
}

export interface StyleGenome {
  v: 1;
  seed: number;
  name: string;
  form: {
    archetype: Archetype;
    width: number;
    height: number;
    depth: number;
    /** Corner treatment of the plan section and the top/bottom edges. */
    edge: "sharp" | "radius" | "chamfer";
    edge_size: number;
    /** Superellipse exponents of the front and back halves of the plan (curvy forms). */
    plan_front: number;
    plan_back: number;
    /** 0 = full back, 1 = the back narrows to a keel (lute, teardrop). */
    tail: number;
    /** Top size over bottom size. */
    taper_w: number;
    taper_d: number;
    /** Side bulge at mid-height, as a fraction of the width. */
    bow: number;
    /** Lean of the whole body (deg, top back). */
    rake_deg: number;
    /** Where an egg is widest (fraction of the height). */
    belly: number;
    /** Horizontal shadow-gap split into two stacked modules. */
    split: "none" | "split";
    split_at: number;
  };
  baffle: {
    kind: BaffleKind;
    /** Recess (inset), projection (proud/panel) or gap (panel), mm. */
    depth: number;
  };
  layout: {
    arrangement: Arrangement;
    woofer_d: number;
    woofer_count: number;
    mid: boolean;
    tweeter_d: number;
    /** Top of the driver stack, as a fraction of the baffle height. */
    position: number;
    /** Gap between drivers as a fraction of the woofer diameter. */
    spacing: number;
    /** Offset tweeter shift as a fraction of the half-width. */
    offset: number;
    trim: "none" | "metal" | "contrast" | "black";
    /** Woofers placed by an enclosure design (overrides the computed positions). */
    pinned?: PinnedSlot[];
  };
  waveguide: {
    mount: WaveguideMount;
    shape: "round" | "oval" | "rect" | "conical" | string;
    mouth: number;
    depth: number;
    pod: "sphere" | "bullet" | "box" | "disc" | "egg";
  };
  port: {
    kind: PortKind;
    size: number;
    count: number;
  };
  grille: {
    kind: GrilleKind;
    coverage: "full" | "woofers";
  };
  support: {
    kind: SupportKind;
    height: number;
    tilt_deg: number;
  };
  materials: {
    body: string;
    baffle: string;
    trim: string;
    feet: string;
    grille: string;
    paint: string;
    accent: string;
    fabric: string;
  };
  details: {
    fluting: "none" | "vertical" | "horizontal";
    band: boolean;
    band_at: number;
  };
  /** Gene paths (or `group.*`) that sampling, mutation and crossover leave alone. */
  locks?: string[];
  /** Where this design came from, when it was seeded from an enclosure. */
  origin?: { kind: "enclosure"; design: any };
}

/** Archetypes whose front is a plane: they get a baffle panel with real cut-outs. */
export const FLAT_FRONT: ReadonlySet<Archetype> = new Set(["box", "rounded", "chamfered", "tapered", "raked", "wedge", "lute", "obelisk", "pyramid"]);

export function isFlatFront(g: StyleGenome): boolean {
  return FLAT_FRONT.has(g.form.archetype);
}

// ---------------------------------------------------------------- paths

export function getPath(o: any, path: string): any {
  return path.split(".").reduce((v, k) => (v == null ? v : v[k]), o);
}

export function setPath(o: any, path: string, value: any): void {
  const ks = path.split(".");
  let v = o;
  for (const k of ks.slice(0, -1)) v = v[k] ??= {};
  v[ks[ks.length - 1]] = value;
}

export function isLocked(g: StyleGenome, path: string): boolean {
  const locks = g.locks;
  if (!locks?.length) return false;
  const group = path.split(".")[0];
  return locks.includes(path) || locks.includes(`${group}.*`);
}

/** The genes an enclosure decides: the outside size, the woofers and the port. */
export const ACOUSTIC_LOCK = ["form.width", "form.height", "form.depth", "layout.woofer_d", "layout.woofer_count", "port.kind", "port.size", "port.count"];

// ---------------------------------------------------------------- random

/** mulberry32: small, fast, good enough for design sampling, and the same everywhere. */
export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Mix two integers into a new seed (for child i of sheet s, and so on). */
export function hashSeed(a: number, b: number): number {
  let h = Math.imul(a ^ 0x9e3779b9, 0x85ebca6b) ^ Math.imul(b + 0x632be5ab, 0xc2b2ae35);
  h ^= h >>> 16;
  h = Math.imul(h, 0x7feb352d);
  h ^= h >>> 15;
  return h >>> 0;
}

export function gauss(r: () => number): number {
  const u = Math.max(1e-9, r());
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * r());
}

export function seedId(seed: number): string {
  return (seed >>> 0).toString(16).padStart(8, "0").slice(-5);
}

// ---------------------------------------------------------------- names

const NAME_A = ["Alder", "Basalt", "Cirrus", "Dune", "Ember", "Fjord", "Gale", "Heron", "Iris", "Juniper", "Kestrel", "Lumen", "Mesa", "Nimbus", "Onyx", "Pike", "Quill", "Rook", "Sable", "Tarn", "Umber", "Vale", "Wren", "Yarrow", "Zephyr"];
const NAME_B = ["One", "II", "Mono", "Tall", "Minor", "Major", "Studio", "Atelier", "Field", "Room", "Hall", "Loft", "Grand", "Petite", "Column", "Tower", "Cube", "Shell", "Pod", "Arc"];

export function nameFor(seed: number): string {
  const r = rng(hashSeed(seed, 77));
  return `${NAME_A[Math.floor(r() * NAME_A.length)]} ${NAME_B[Math.floor(r() * NAME_B.length)]}`;
}

// ---------------------------------------------------------------- encoding

export function encode(v: unknown): string {
  return btoa(unescape(encodeURIComponent(JSON.stringify(v))));
}

export function decode<T = any>(s: string): T {
  return JSON.parse(decodeURIComponent(escape(atob(s))));
}
