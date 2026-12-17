// Parameters of the handle generator: one flat record (easy to put in a URL,
// mutate and diff), the slider schema the editor draws from it, per-archetype
// starting points and the bolt table.
//
import { LITHO, LITHOLOGIES, ROCK_DEFAULTS, type Lithology, type RockParams } from "./rock";

// Coordinates everywhere in the handle code, in mm: x runs along the wall,
// y up the wall, z out of the wall. The flat back sits on z = 0.

export const ARCHETYPES = ["jug", "crimp", "sloper", "pinch", "pocket", "rail", "loop", "horn"] as const;
export type Archetype = (typeof ARCHETYPES)[number];

export const PATTERNS = ["single", "double", "triple", "quad"] as const;
export type Pattern = (typeof PATTERNS)[number];

export const HOLES = ["counterbore", "countersink", "insert", "through"] as const;
export type HoleStyle = (typeof HOLES)[number];

export interface Bolt {
  label: string;
  /** Clearance hole diameter. */
  clear: number;
  /** Socket cap head diameter and height. */
  head: number;
  headH: number;
  /** Countersunk (90°) head diameter. */
  csk: number;
  /** Heat-set or threaded insert: hole diameter and depth, for mounting from behind. */
  insert: number;
  insertDepth: number;
  /** Washers: [outer diameter, thickness] for DIN 125 (standard) and DIN 9021 (large, ~3×d). */
  washers: { standard: [number, number]; large: [number, number] };
}

/** Metric and imperial bolts; M10 and 3/8" are the climbing-hold standards. */
export const BOLTS: Record<string, Bolt> = {
  M4: { label: "M4", clear: 4.5, head: 7, headH: 4, csk: 8.6, insert: 5.6, insertDepth: 8, washers: { standard: [9, 0.8], large: [12, 1] } },
  M5: { label: "M5", clear: 5.5, head: 8.5, headH: 5, csk: 10.4, insert: 6.4, insertDepth: 10, washers: { standard: [10, 1], large: [15, 1.2] } },
  M6: { label: "M6", clear: 6.6, head: 10, headH: 6, csk: 12.6, insert: 8, insertDepth: 12.7, washers: { standard: [12, 1.6], large: [18, 1.6] } },
  M8: { label: "M8", clear: 9, head: 13, headH: 8, csk: 16.6, insert: 10, insertDepth: 13, washers: { standard: [16, 1.6], large: [24, 2] } },
  M10: { label: "M10", clear: 11, head: 16, headH: 10, csk: 20, insert: 12, insertDepth: 15, washers: { standard: [20, 2], large: [30, 2.5] } },
  "1/4in": { label: '1/4"', clear: 6.9, head: 9.5, headH: 6.4, csk: 12.7, insert: 8, insertDepth: 12.7, washers: { standard: [18.6, 1.6], large: [25.4, 1.6] } },
  "3/8in": { label: '3/8"', clear: 10.3, head: 14.3, headH: 9.5, csk: 19, insert: 12, insertDepth: 15, washers: { standard: [25.4, 2], large: [38.1, 2] } },
};

/** The small anti-spin screw climbing holds carry beside the main bolt (a #8 / 4 mm wood screw). */
export const ANTI_SPIN = { clear: 4.5, csk: 9, pin: 4, pinDepth: 6 };

export const WASHERS = ["none", "standard", "large"] as const;
export type Washer = (typeof WASHERS)[number];

/** Washer under a socket head: [outer diameter, thickness], or zeros. */
export function washerOf(p: { bolt: string; washer: Washer; hole: HoleStyle }): [number, number] {
  if (p.washer === "none" || p.hole !== "counterbore") return [0, 0];
  return BOLTS[p.bolt].washers[p.washer];
}

export const COLOURS: Record<string, string> = {
  concrete: "#86837d",
  sandstone: "#c4a07a",
  granite: "#8e8b86",
  basalt: "#454340",
  chalk: "#e4e0d6",
  tangerine: "#f26b1d",
  lemon: "#f2c81d",
  grape: "#7a3fd1",
  teal: "#13a59a",
  coral: "#ef5a6f",
  lime: "#8bc63f",
  sky: "#3d8fe0",
  bone: "#e9e2d0",
  graphite: "#2b2b2e",
  "print grey": "#9a9a96",
};

export interface HandleParams extends RockParams {
  v: 1;
  name: string;
  seed: number;
  archetype: Archetype;
  // size
  length: number;
  width: number;
  height: number;
  // grip
  incut: number;
  lip: number;
  edge: number;
  depth: number;
  pockets: number;
  undercut: number;
  undercutGap: number;
  undercutHook: number;
  undercutLip: number;
  /** Overhang: the stone's own lower edge lifted off the panel (replaces the undercling brow when on). */
  overhang: number;
  overhangGap: number;
  overhangRoof: number;
  overhangSpan: number;
  overhangBulk: number;
  overhangTilt: number;
  overhangArch: number;
  // organic
  lumps: number;
  lumpSize: number;
  dimples: number;
  blend: number;
  warp: number;
  warpScale: number;
  twist: number;
  bend: number;
  lean: number;
  asym: number;
  // surface
  texture: number;
  grain: number;
  // mounting
  pattern: Pattern;
  bolt: string;
  hole: HoleStyle;
  spacing: number;
  spacingY: number;
  offsetX: number;
  offsetY: number;
  seat: number;
  antiSpin: boolean;
  antiSpinAngle: number;
  // look
  washer: Washer;
  colour: string;
}

export type NumKey = { [K in keyof HandleParams]: HandleParams[K] extends number ? K : never }[keyof HandleParams];

export interface Field {
  key: NumKey;
  label: string;
  group: "Size" | "Grip" | "Rock" | "Fractal" | "Erosion" | "Layers & waves" | "Organic" | "Surface" | "Mounting";
  min: number;
  max: number;
  step: number;
  unit?: string;
  hint: string;
  /** Archetypes this slider means something for (all when absent). */
  only?: Archetype[];
  /** Per-archetype label (and hint) overrides: the same slider steers a different feature. */
  as?: Partial<Record<Archetype, [string, string]>>;
  /** Mounting fields shown only for some patterns / hole styles. */
  patterns?: Pattern[];
  holes?: HoleStyle[];
  /** Value 0 means "automatic" (shown as auto). */
  auto?: boolean;
  /** Whether a mutation may change it. */
  mutate?: boolean;
}

export const FIELDS: Field[] = [
  { key: "length", label: "Length", group: "Size", min: 30, max: 300, step: 1, unit: "mm", hint: "Along the wall (side to side)", mutate: true },
  {
    key: "width",
    label: "Width",
    group: "Size",
    min: 20,
    max: 160,
    step: 1,
    unit: "mm",
    hint: "Up the wall (top to bottom of the footprint)",
    as: { loop: ["Foot width", "Width of the feet; the bar is about a quarter of it"], pinch: ["Fin thickness", "Thickness of the fin at its base"] },
    mutate: true,
  },
  { key: "height", label: "Projection", group: "Size", min: 10, max: 110, step: 1, unit: "mm", hint: "How far it stands off the wall", mutate: true },

  {
    key: "incut",
    label: "Incut",
    group: "Grip",
    min: -25,
    max: 50,
    step: 1,
    unit: "°",
    hint: "Angle of the gripping surface into the wall: positive is positive, negative is sloping",
    only: ["jug", "crimp", "rail", "pocket", "sloper", "horn"],
    as: { sloper: ["Slope", "How much the friction face turns up toward the hand"], horn: ["Tilt", "How far the horn leans up from straight out"], pocket: ["Pocket angle", "Pockets angle down into the hold"] },
    mutate: true,
  },
  {
    key: "lip",
    label: "Lip",
    group: "Grip",
    min: 0,
    max: 1,
    step: 0.01,
    hint: "Size of the rolled lip along the gripping edge",
    only: ["jug", "crimp", "rail", "loop", "horn", "pinch"],
    as: { loop: ["Finger grooves", "Depth of four finger scallops under the bar"], horn: ["Knob", "Size of the knob on the end"], pinch: ["Crest", "Bulb along the top of the fin"] },
    mutate: true,
  },
  { key: "edge", label: "Edge radius", group: "Grip", min: 0.5, max: 16, step: 0.1, unit: "mm", hint: "Rounding of the gripping edge and the pocket rims", mutate: true },
  {
    key: "depth",
    label: "Depth",
    group: "Grip",
    min: 0,
    max: 1.4,
    step: 0.01,
    hint: "How deep the cavity is",
    only: ["jug", "rail", "sloper", "pinch", "pocket", "loop", "crimp"],
    as: {
      jug: ["Cavity", "Size of the scoop behind the lip (above 1: a bucket for four fingers)"],
      rail: ["Groove", "Depth of the finger groove behind the edge"],
      sloper: ["Dish", "Flattened, slightly dished friction face"],
      pinch: ["Side dish", "Concave thumb and finger faces"],
      pocket: ["Pocket depth", "How far the pockets go in"],
      loop: ["Squareness", "Round arch (0) to a boxy D handle (1)"],
      crimp: ["Shelf", "How much flat shelf there is before the edge"],
    },
    mutate: true,
  },
  { key: "undercut", label: "Undercling", group: "Grip", min: 0, max: 1, step: 0.01, hint: "Finger pocket under the lower edge, between the panel and an overhanging lip: hook the fingers up underneath to lift (0 = none)", mutate: true },
  { key: "undercutGap", label: "Finger gap", group: "Grip", min: 8, max: 30, step: 0.5, unit: "mm", hint: "Height of the finger pocket off the panel (fingertips need 12–18 mm)", mutate: true },
  { key: "undercutLip", label: "Lip thickness", group: "Grip", min: 8, max: 30, step: 0.5, unit: "mm", hint: "Thickness of the brow over the finger pocket (unreinforced concrete wants 12–15 mm or more)", mutate: true },
  { key: "undercutHook", label: "Pocket hook", group: "Grip", min: 0, max: 1, step: 0.01, hint: "Raise the roof deeper inside, so the lip edge hangs down and the fingertips hook behind it", mutate: true },
  { key: "pockets", label: "Pockets", group: "Grip", min: 1, max: 3, step: 1, hint: "Mono, two-finger or three-finger", only: ["pocket"], mutate: true },

  { key: "facets", label: "Joints", group: "Rock", min: 0, max: 14, step: 1, hint: "Fracture planes cutting the body into a blocky fragment (real fragments average a cube: 6 faces, 8 corners)", mutate: true },
  { key: "jointSets", label: "Joint sets", group: "Rock", min: 1, max: 3, step: 1, hint: "Orientation families of the joints: 2–3 near-orthogonal sets make blocky stone", mutate: true },
  { key: "facetDepth", label: "Joint depth", group: "Rock", min: 0, max: 0.8, step: 0.01, hint: "How deep the joints bite into the body", mutate: true },
  { key: "facetCurve", label: "Conchoidal", group: "Rock", min: 0, max: 1, step: 0.01, hint: "Flat joint faces (0) to concave, shell-like flake scars (1), as in flint", mutate: true },
  { key: "weathering", label: "Weathering", group: "Rock", min: 0, max: 1, step: 0.01, hint: "Spheroidal weathering: corners and edges of the joint block round off first", mutate: true },
  { key: "abrasion", label: "Abrasion", group: "Rock", min: 0, max: 1, step: 0.01, hint: "Curvature-driven wear: bumps are worn down, hollows stay (river and wind polish)", mutate: true },
  { key: "roughness", label: "Roughness", group: "Fractal", min: 0, max: 4, step: 0.05, unit: "mm", hint: "Self-affine relief: amplitude at a 16 mm wavelength", mutate: true },
  { key: "roughScale", label: "Largest scale", group: "Fractal", min: 6, max: 70, step: 1, unit: "mm", hint: "Longest wavelength of the relief; octaves halve down to the mesh resolution", mutate: true },
  { key: "hurst", label: "Hurst H", group: "Fractal", min: 0.3, max: 1, step: 0.01, hint: "Roughness exponent: amplitude ∝ λ^H. Fracture surfaces ≈ 0.8, sandstone ≈ 0.5 (lower = grittier)", mutate: true },
  { key: "ridged", label: "Ridged", group: "Fractal", min: 0, max: 1, step: 0.01, hint: "Ridged multifractal: sharp crests and creases instead of rounded bumps", mutate: true },
  { key: "tafoni", label: "Tafoni", group: "Erosion", min: 0, max: 1, step: 0.01, hint: "Salt-weathering cavities clustered on the surface", mutate: true },
  { key: "tafoniSize", label: "Tafoni size", group: "Erosion", min: 3, max: 30, step: 0.5, unit: "mm", hint: "Size of the largest cavities", mutate: true },
  { key: "honeycomb", label: "Honeycomb", group: "Erosion", min: 0, max: 1, step: 0.01, hint: "Small packed cells with thin walls (alveolar weathering), in patches", mutate: true },
  { key: "honeySize", label: "Cell size", group: "Erosion", min: 2, max: 16, step: 0.5, unit: "mm", hint: "Honeycomb cell size", mutate: true },
  { key: "flutes", label: "Flutes", group: "Erosion", min: 0, max: 1, step: 0.01, hint: "Rillenkarren: parallel solution grooves down the wall, deepest at the crest", mutate: true },
  { key: "fluteSpacing", label: "Flute spacing", group: "Erosion", min: 3, max: 24, step: 0.5, unit: "mm", hint: "Groove pitch", mutate: true },
  { key: "scallops", label: "Scallops", group: "Erosion", min: 0, max: 1, step: 0.01, hint: "Flow scallops: shallow dishes with sharp rims, stretched along the flow", mutate: true },
  { key: "scallopSize", label: "Scallop size", group: "Erosion", min: 6, max: 45, step: 0.5, unit: "mm", hint: "Scallop length (in caves it shrinks as the water gets faster)", mutate: true },
  { key: "strata", label: "Bedding", group: "Layers & waves", min: 0, max: 1, step: 0.01, hint: "Sedimentary beds of varying hardness standing proud or receding", mutate: true },
  { key: "strataSpacing", label: "Bed thickness", group: "Layers & waves", min: 1.5, max: 20, step: 0.1, unit: "mm", hint: "Thickness of a bed", mutate: true },
  { key: "strataDip", label: "Dip", group: "Layers & waves", min: -70, max: 70, step: 1, unit: "°", hint: "Tilt of the beds out of the wall", mutate: true },
  { key: "waves", label: "Ripple marks", group: "Layers & waves", min: 0, max: 1, step: 0.01, hint: "Wave ripples frozen in the stone: sharp crests, broad troughs", mutate: true },
  { key: "waveSpacing", label: "Ripple pitch", group: "Layers & waves", min: 3, max: 30, step: 0.5, unit: "mm", hint: "Crest-to-crest distance", mutate: true },
  { key: "waveAngle", label: "Ripple angle", group: "Layers & waves", min: -90, max: 90, step: 1, unit: "°", hint: "Direction the crests run", mutate: true },
  { key: "rings", label: "Wallner rings", group: "Layers & waves", min: 0, max: 1, step: 0.01, hint: "Concentric fracture ripples spreading from a few origins", mutate: true },
  { key: "ringSpacing", label: "Ring pitch", group: "Layers & waves", min: 1, max: 10, step: 0.1, unit: "mm", hint: "Ring spacing near the origin (widens outward)", mutate: true },
  { key: "symmetry", label: "Mirror", group: "Layers & waves", min: 0, max: 1, step: 0.01, hint: "Bilateral symmetry of the detail (and paired joints above 0.5)", mutate: true },
  { key: "radial", label: "Radial order", group: "Layers & waves", min: 0, max: 8, step: 1, hint: "n-fold symmetry about the wall normal (0 = off); with joints it makes columnar faces", mutate: false },
  { key: "lumps", label: "Lumps", group: "Organic", min: 0, max: 14, step: 1, hint: "Number of blobs fused onto the surface", mutate: true },
  { key: "lumpSize", label: "Lump size", group: "Organic", min: 0.05, max: 1, step: 0.01, hint: "Blob size relative to the hold", mutate: true },
  { key: "dimples", label: "Dimples", group: "Organic", min: 0, max: 20, step: 1, hint: "Small hollows pressed into the surface", mutate: true },
  { key: "blend", label: "Blend", group: "Organic", min: 0.5, max: 30, step: 0.1, unit: "mm", hint: "Fillet radius where parts melt together", mutate: true },
  { key: "warp", label: "Warp", group: "Organic", min: 0, max: 16, step: 0.1, unit: "mm", hint: "Amplitude of the noise that bends space around the hold", mutate: true },
  { key: "warpScale", label: "Warp scale", group: "Organic", min: 10, max: 160, step: 1, unit: "mm", hint: "Feature size of the warp noise", mutate: true },
  { key: "twist", label: "Twist", group: "Organic", min: -70, max: 70, step: 1, unit: "°", hint: "Twist from end to end (the base stays flat)", mutate: true },
  { key: "bend", label: "Bend", group: "Organic", min: -1, max: 1, step: 0.01, hint: "Banana curve in the plane of the wall", mutate: true },
  { key: "lean", label: "Lean", group: "Organic", min: -40, max: 40, step: 1, unit: "°", hint: "Shear the body up (positive) or down the wall", mutate: true },
  { key: "asym", label: "Taper", group: "Organic", min: -1, max: 1, step: 0.01, hint: "Fatter at one end than the other", mutate: true },
  { key: "seed", label: "Seed", group: "Organic", min: 0, max: 99999, step: 1, hint: "Places the lumps, dimples and noise" },

  { key: "texture", label: "Texture", group: "Surface", min: 0, max: 1, step: 0.01, unit: "mm", hint: "Amplitude of the climbing-hold grain (needs Fine quality to show)", mutate: true },
  { key: "grain", label: "Grain size", group: "Surface", min: 0.8, max: 8, step: 0.1, unit: "mm", hint: "Size of the surface grain", mutate: true },

  { key: "spacing", label: "Spacing", group: "Mounting", min: 0, max: 260, step: 1, unit: "mm", hint: "Bolt centres (0 = automatic). 64, 96, 128 and 160 mm are cabinet-handle standards", patterns: ["double", "triple", "quad"], auto: true },
  { key: "spacingY", label: "Spacing ↕", group: "Mounting", min: 0, max: 140, step: 1, unit: "mm", hint: "Second spacing of the four-bolt pattern (0 = automatic)", patterns: ["quad"], auto: true },
  { key: "offsetX", label: "Offset ↔", group: "Mounting", min: -80, max: 80, step: 0.5, unit: "mm", hint: "Shift the bolt pattern along the wall" },
  { key: "offsetY", label: "Offset ↕", group: "Mounting", min: -60, max: 60, step: 0.5, unit: "mm", hint: "Shift the bolt pattern up or down (from the archetype's solid spot)" },
  { key: "seat", label: "Head seat", group: "Mounting", min: 0, max: 60, step: 0.5, unit: "mm", hint: "Height above the wall where the bolt head bears (0 = automatic per bolt)", holes: ["counterbore", "countersink"], auto: true },
  { key: "antiSpinAngle", label: "Anti-spin angle", group: "Mounting", min: -180, max: 180, step: 1, unit: "°", hint: "Where the anti-spin screw sits around the first bolt" },
  // Appended last so mutate() draws the same numbers for every older field.
  { key: "overhang", label: "Overhang", group: "Grip", min: 0, max: 1, step: 0.01, hint: "Lift the stone's own lower edge off the panel, so its underside makes a finger pocket (0 = none; replaces the undercling brow)", mutate: true },
  { key: "overhangGap", label: "Edge lift", group: "Grip", min: 8, max: 30, step: 0.5, unit: "mm", hint: "How far the lower edge stands off the panel at its nose", mutate: true },
  { key: "overhangRoof", label: "Roof shape", group: "Grip", min: 0, max: 1, step: 0.01, hint: "Underside from a long wedge (0) to a flat roof that drops near the back (1): more room for the fingertips", mutate: true },
  { key: "overhangSpan", label: "Overhang span", group: "Grip", min: 0.3, max: 1, step: 0.01, hint: "How much of the length lifts; the ends stay down on the panel", mutate: true },
  { key: "overhangBulk", label: "Lip bulk", group: "Grip", min: 0, max: 12, step: 0.5, unit: "mm", hint: "Thicken the lifted part (concrete wants the lip 12 mm or more)", mutate: true },
  { key: "overhangTilt", label: "Top follows", group: "Grip", min: 0, max: 1, step: 0.01, hint: "How much the top of the lifted edge rises with it: 0 keeps the top where it was (the lip thins), 1 tilts the whole edge out (a crest can form)", mutate: true },
  { key: "overhangArch", label: "Arch shape", group: "Grip", min: 0, max: 1, step: 0.01, hint: "How the lift eases off toward the ends: 0 a round arch, highest at the centre; 1 full lift across the middle", mutate: true },
];

const BASE: HandleParams = {
  v: 1,
  name: "Untitled hold",
  seed: 1,
  archetype: "jug",
  length: 110,
  width: 75,
  height: 45,
  incut: 18,
  lip: 0.5,
  edge: 3,
  depth: 0.6,
  pockets: 2,
  undercut: 0,
  undercutGap: 15,
  undercutHook: 0,
  undercutLip: 15,
  overhang: 0,
  overhangGap: 16,
  overhangRoof: 0.5,
  overhangSpan: 0.75,
  overhangBulk: 3,
  overhangTilt: 0.4,
  overhangArch: 1,
  lumps: 3,
  lumpSize: 0.35,
  dimples: 0,
  blend: 8,
  warp: 3,
  warpScale: 55,
  twist: 0,
  bend: 0,
  lean: 0,
  asym: 0,
  texture: 0.25,
  grain: 2.2,
  pattern: "single",
  bolt: "M8",
  hole: "counterbore",
  spacing: 0,
  spacingY: 0,
  offsetX: 0,
  offsetY: 0,
  seat: 0,
  antiSpin: false,
  antiSpinAngle: 0,
  washer: "large",
  colour: "concrete",
  ...ROCK_DEFAULTS,
  ...(LITHO.granite as RockParams),
  rock: "granite",
};

/** A sensible starting point for each archetype; organic settings carry over from `from`. */
export const PRESETS: Record<Archetype, Partial<HandleParams>> = {
  jug: { length: 110, width: 75, height: 45, incut: 18, lip: 0.5, edge: 3, depth: 0.6, pattern: "single", bolt: "M8", hole: "counterbore", washer: "large" },
  crimp: { length: 100, width: 55, height: 26, incut: 12, lip: 0.35, edge: 1.6, depth: 0.5, pattern: "single", bolt: "M8", hole: "counterbore", washer: "large" },
  sloper: { length: 125, width: 105, height: 42, incut: 10, edge: 9, depth: 0.4, pattern: "single", bolt: "M8", hole: "counterbore", washer: "large" },
  pinch: { length: 95, width: 44, height: 58, lip: 0.35, edge: 4, depth: 0.45, pattern: "single", bolt: "M8", hole: "counterbore", washer: "large" },
  pocket: { length: 100, width: 85, height: 48, incut: 15, edge: 3.5, depth: 0.6, pockets: 2, pattern: "single", bolt: "M8", hole: "counterbore", washer: "large" },
  rail: { length: 220, width: 58, height: 32, incut: 14, lip: 0.4, edge: 3, depth: 0.5, pattern: "double", spacing: 128, bolt: "M8", hole: "counterbore", washer: "large" },
  loop: { length: 170, width: 44, height: 54, lip: 0.3, edge: 3, depth: 0.45, pattern: "double", spacing: 128, bolt: "M8", hole: "counterbore", washer: "standard" },
  horn: { length: 80, width: 80, height: 72, incut: 25, lip: 0.4, edge: 4, pattern: "single", bolt: "M8", hole: "counterbore", washer: "large" },
};

// Rock-neutral words, so a name never contradicts the lithology.
const NAMES_A = ["Grey", "Quiet", "Low", "Broken", "North", "Salt", "Rain", "Ember", "Hollow", "Cold", "Dusk", "Long", "Iron", "Moon", "Old", "Tide"];
const NAMES_B = ["knuckle", "brow", "scoop", "fin", "thumb", "ridge", "knot", "shell", "wave", "pebble", "horn", "cup", "hook", "ledge", "flake", "lip"];

export function nameFor(seed: number, arch: Archetype): string {
  const r = rng(seed * 31 + ARCHETYPES.indexOf(arch));
  return `${NAMES_A[Math.floor(r() * NAMES_A.length)]} ${NAMES_B[Math.floor(r() * NAMES_B.length)]}`;
}

export function defaults(arch: Archetype = "jug", seed = 1): HandleParams {
  return { ...BASE, ...PRESETS[arch], archetype: arch, seed, name: nameFor(seed, arch) };
}

/** Switch rock type: the lithology's rock settings (and grain/warp); shape and mounting stay. */
export function withLithology(p: HandleParams, rock: Lithology): HandleParams {
  return { ...p, ...LITHO[rock], rock };
}

/** Switch archetype: size, grip and mounting from the preset; the organic look stays. */
export function withArchetype(p: HandleParams, arch: Archetype): HandleParams {
  return { ...p, ...PRESETS[arch], archetype: arch, offsetX: 0, offsetY: 0, spacingY: 0 };
}

/** Fill in missing fields (older links) and clamp everything into range. */
export function normalize(p: Partial<HandleParams>): HandleParams {
  const arch = ARCHETYPES.includes(p.archetype as Archetype) ? (p.archetype as Archetype) : "jug";
  const out = { ...defaults(arch, p.seed ?? 1), ...p, archetype: arch, v: 1 } as HandleParams;
  for (const f of FIELDS) {
    const v = Number(out[f.key]);
    (out as any)[f.key] = Number.isFinite(v) ? Math.min(f.max, Math.max(f.min, v)) : (BASE as any)[f.key];
  }
  if (!PATTERNS.includes(out.pattern)) out.pattern = "single";
  if (!HOLES.includes(out.hole)) out.hole = "counterbore";
  if (!BOLTS[out.bolt]) out.bolt = "M10";
  if (!COLOURS[out.colour]) out.colour = "concrete";
  if (!WASHERS.includes(out.washer)) out.washer = "large";
  if (!LITHOLOGIES.includes(out.rock)) out.rock = "custom";
  out.antiSpin = !!out.antiSpin;
  return out;
}

export function fieldLabel(f: Field, arch: Archetype): [string, string] {
  return f.as?.[arch] ?? [f.label, f.hint];
}

export function fieldVisible(f: Field, p: HandleParams): boolean {
  if (f.only && !f.only.includes(p.archetype)) return false;
  if (f.patterns && !f.patterns.includes(p.pattern)) return false;
  if (f.holes && !f.holes.includes(p.hole)) return false;
  if (f.key === "antiSpinAngle" && !p.antiSpin) return false;
  // Companion sliders only matter once their feature is on.
  const on: Partial<Record<NumKey, NumKey>> = { jointSets: "facets", facetDepth: "facets", facetCurve: "facets", roughScale: "roughness", hurst: "roughness", ridged: "roughness", tafoniSize: "tafoni", honeySize: "honeycomb", fluteSpacing: "flutes", scallopSize: "scallops", strataSpacing: "strata", strataDip: "strata", waveSpacing: "waves", waveAngle: "waves", ringSpacing: "rings" };
  if ((f.key === "undercutGap" || f.key === "undercutHook" || f.key === "undercutLip") && !(p.undercut > 0 && !(p.overhang > 0))) return false;
  if (f.key === "undercut" && p.overhang > 0) return false;
  if (f.key !== "overhang" && f.key.startsWith("overhang") && !(p.overhang > 0)) return false;
  const parent = on[f.key];
  if (parent && !((p[parent] as number) > 0)) return false;
  return true;
}

// ---------------------------------------------------------------- randomness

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

const roundTo = (v: number, step: number) => Math.round(v / step) * step;

/**
 * A mutated copy: each mutable slider moves by a gaussian step scaled by
 * `amount` (0..1) of its range. Locked groups stay put; the seed always
 * changes so lumps and noise land somewhere new.
 */
export function mutate(p: HandleParams, seed: number, amount: number, locked: ReadonlySet<string> = new Set()): HandleParams {
  const r = rng(seed);
  const gauss = () => {
    const u = Math.max(1e-9, r());
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * r());
  };
  const out: HandleParams = { ...p, seed: Math.floor(r() * 99999) };
  for (const f of FIELDS) {
    if (!f.mutate || locked.has(f.group)) continue;
    if (f.only && !f.only.includes(p.archetype)) continue;
    // The overhang only moves on holds that already have one (and draws nothing otherwise).
    if (f.key.startsWith("overhang") && !(p.overhang > 0)) continue;
    if (r() > 0.35 + amount * 0.5) continue;
    const span = f.max - f.min;
    const v = (p[f.key] as number) + gauss() * span * amount * 0.22;
    (out as any)[f.key] = Math.min(f.max, Math.max(f.min, roundTo(v, f.step)));
  }
  if (!locked.has("Surface") && r() < amount * 0.15) out.colour = pick(r, Object.keys(COLOURS));
  out.name = nameFor(out.seed, out.archetype);
  return out;
}

/** A wild one: random rock type and organic settings (and archetype unless kept); mounting kept. */
export function surprise(seed: number, keep?: HandleParams): HandleParams {
  const r = rng(seed);
  const arch = keep?.archetype ?? pick(r, ARCHETYPES);
  const base = keep ? { ...withArchetype(keep, arch) } : defaults(arch, seed);
  const rock = pick(r, LITHOLOGIES.filter((l) => l !== "custom"));
  const p: HandleParams = {
    ...withLithology(base, rock),
    seed: Math.floor(r() * 99999),
    twist: r() < 0.3 ? (r() - 0.5) * 50 : 0,
    bend: r() < 0.4 ? (r() - 0.5) * 1.0 : 0,
    lean: r() < 0.3 ? (r() - 0.5) * 30 : 0,
    asym: (r() - 0.5) * 0.9,
    symmetry: r() < 0.25 ? 0.6 + r() * 0.4 : 0,
  };
  const out = mutate(normalize(p), Math.floor(r() * 1e9), 0.25, new Set(["Size", "Grip", "Mounting"]));
  out.rock = rock;
  return out;
}

function pick<T>(r: () => number, xs: readonly T[]): T {
  return xs[Math.floor(r() * xs.length)];
}

// ---------------------------------------------------------------- URL

export function encodeParams(p: HandleParams): string {
  return btoa(unescape(encodeURIComponent(JSON.stringify(p)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function decodeParams(s: string): HandleParams {
  const b = s.replace(/-/g, "+").replace(/_/g, "/");
  return normalize(JSON.parse(decodeURIComponent(escape(atob(b + "===".slice((b.length + 3) % 4))))));
}
