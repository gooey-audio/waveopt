// Parameter schema for the side panel: grouped sliders with acoustic hints.

export type Design = Record<string, any>;

/** Optional accessors for fields that are not a plain JSON path. */
interface Access {
  get?: (d: Design) => any;
  set?: (d: Design, v: any) => void;
}

export type Field =
  | ({
      kind: "range";
      path: string;
      label: string;
      min: number;
      max: number;
      step: number;
      unit?: string;
      hint: string;
      when?: (d: Design) => boolean;
      int?: boolean;
      /** Logarithmic slider (min must be > 0). */
      log?: boolean;
      /** Decimals shown in the number box (derived values). */
      digits?: number;
      /** Keep the metric unit in imperial display (datasheet values). */
      fixedUnit?: boolean;
    } & Access)
  | ({ kind: "select"; path: string; label: string; options: [string, string][]; hint: string; when?: (d: Design) => boolean; numeric?: boolean } & Access)
  | ({ kind: "toggle"; path: string; label: string; hint: string; when?: (d: Design) => boolean } & Access)
  /** Read-only value derived from other parameters. */
  | ({ kind: "readout"; path: string; label: string; hint: string; unit?: string; digits?: number; fixedUnit?: boolean; when?: (d: Design) => boolean } & Access);

export interface Group {
  id: string;
  title: string;
  hint?: string;
  open?: boolean;
  fields: Field[];
  custom?: "creases" | "cabinet";
  when?: (d: Design) => boolean;
}

export function getField(d: Design, f: Field, path = f.path): any {
  return f.get ? f.get(d) : getPath(d, path);
}

export function setField(d: Design, f: Field, v: any, path = f.path): void {
  if (f.set) f.set(d, v);
  else setPath(d, path, v);
}

export function getPath(obj: Design, path: string): any {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj as any);
}

export function setPath(obj: Design, path: string, value: any): void {
  const keys = path.split(".");
  let o: any = obj;
  for (let i = 0; i < keys.length - 1; i++) {
    if (o[keys[i]] == null) o[keys[i]] = /^\d+$/.test(keys[i + 1]) ? [] : {};
    o = o[keys[i]];
  }
  o[keys[keys.length - 1]] = value;
}

const isRect = (d: Design) => d.rim?.shape === "rectangle";
const isSuper = (d: Design) => d.rim?.shape === "superellipse";
const isAuto = (d: Design) => d.profile?.coverage_mode === "auto";
const isManual = (d: Design) => d.profile?.coverage_mode === "manual";
const hasFlutes = (d: Design) => (d.flutes?.count ?? 0) > 0;
const isBaffle = (d: Design) => d.mount?.mode === "baffle";
const isRoundover = (d: Design) => d.faceplate?.style === "roundover";
const isFlange = (d: Design) => !isRoundover(d);
const isDome = (d: Design) => d.print?.driver?.kind === "dome_tweeter";
const isPegged = (d: Design) => isDome(d) && d.print?.tweeter?.seat === "pegs";
const isPocket = (d: Design) => isDome(d) && !isPegged(d);
const isCompression = (d: Design) => !isDome(d);
const isThread = (d: Design) => isCompression(d) && d.print?.driver?.hole_style === "thread";
const isThrough = (d: Design) => isCompression(d) && d.print?.driver?.hole_style === "through";
const isInsert = (d: Design) => isCompression(d) && !isThread(d) && !isThrough(d);
const hasOrganic = (d: Design) => !!d.organic?.enabled;
/** `pinch` is left out of saved designs until it is used: defaults of horn-geometry `Pinch`. */
export const PINCH_DEFAULTS = { enabled: false, side: 0.35, top: 0.35, diagonal: 0, position: 0.2, release: 0.7, sharpness: 3, relief: 1 };
const hasPinch = (d: Design) => !!d.pinch?.enabled;
const pinchField = (key: keyof typeof PINCH_DEFAULTS) => ({
  path: `pinch.${key}`,
  get: (d: Design) => d.pinch?.[key] ?? PINCH_DEFAULTS[key],
  set: (d: Design, v: any) => {
    const p = { ...PINCH_DEFAULTS, ...d.pinch, [key]: v };
    // The folds must die out behind (after) their deepest point.
    if (key === "position") p.release = Math.min(1, Math.max(p.release, v + 0.05));
    if (key === "release") p.position = Math.max(0.02, Math.min(p.position, v - 0.05));
    d.pinch = p;
  },
});
const seamKey = (d: Design) => d.print?.seam?.key ?? "pegs";
const isPinKey = (d: Design) => seamKey(d) !== "rail";
const isRail = (d: Design) => seamKey(d) === "rail";
const baseKind = (d: Design) => d.print?.base?.kind ?? "none";
const hasBase = (d: Design) => baseKind(d) !== "none";
const isPlinthOrLegs = (d: Design) => ["plinth", "legs"].includes(baseKind(d));
const isLegs = (d: Design) => baseKind(d) === "legs";
const isStand = (d: Design) => baseKind(d) === "stand";
const isBox = (d: Design) => baseKind(d) === "box";
const hasStep = (d: Design) => isBox(d) && (d.print?.base?.step_width ?? 0) > 0;
const isBrackets = (d: Design) => baseKind(d) === "brackets";
const holdsDriver = (d: Design) => isStand(d) || isBrackets(d);
const isStandArm = (d: Design) => isStand(d) && d.print?.base?.stand?.arm !== false;
const hasLens = (d: Design) => !!d.lens?.enabled;
const isSlant = (d: Design) => hasLens(d) && (d.lens?.kind ?? "slant_plate") === "slant_plate";
const isSerpentine = (d: Design) => hasLens(d) && d.lens?.kind === "serpentine";

/** Lens geometry from Rust (horn-wasm `lens_json`, registered by main.ts so
 * this module stays wasm-free): a sized default lens for a design, and the
 * derived index, focus, depths and gaps. */
export const lensWasm: { defaults: (d: Design) => any; info: (d: Design) => any } = { defaults: () => null, info: () => null };
let lensMemo: { key: string; info: any } = { key: "", info: null };
function lensInfo(d: Design): any {
  const key = JSON.stringify(d);
  if (key !== lensMemo.key) lensMemo = { key, info: hasLens(d) ? lensWasm.info(d) : null };
  return lensMemo.info;
}

/** Common compression-driver bolt patterns (UI only: writes print.driver).
 * Each sets the insert hole and the printed thread for its bolts. */
const DRIVER_PATTERNS: Record<string, { bolt_count: number; bolt_circle: number; hole_diameter: number; thread_diameter: number; angle_deg: number }> = {
  "4x76": { bolt_count: 4, bolt_circle: 76.2, hole_diameter: 8, thread_diameter: 6, angle_deg: 45 },
  "2x76": { bolt_count: 2, bolt_circle: 76.2, hole_diameter: 8, thread_diameter: 6, angle_deg: 45 },
  "3x57": { bolt_count: 3, bolt_circle: 57, hole_diameter: 5.6, thread_diameter: 4, angle_deg: 90 },
  "4x101": { bolt_count: 4, bolt_circle: 101.6, hole_diameter: 8, thread_diameter: 6, angle_deg: 45 },
};

function driverPattern(d: Design): string {
  const drv = d.print?.driver ?? {};
  const hit = Object.entries(DRIVER_PATTERNS).find(
    ([, p]) => drv.bolt_count === p.bolt_count && Math.abs(drv.bolt_circle - p.bolt_circle) < 0.05 && Math.abs(drv.angle_deg - p.angle_deg) < 0.5,
  );
  return hit ? hit[0] : "";
}

export const GROUPS: Group[] = [
  {
    id: "rim",
    title: "Mounting rim",
    hint: "fixed mouth outline",
    open: true,
    fields: [
      { kind: "select", path: "rim.shape", label: "Shape", options: [["rectangle", "Rounded rectangle"], ["oval", "Oval / circle"], ["superellipse", "Superellipse"]], hint: "Outline of the mouth in the baffle plane. The horn wall always lands exactly on this rim." },
      { kind: "range", path: "rim.width", label: "Width", min: 60, max: 420, step: 1, unit: "mm", hint: "Mouth width. A wider mouth holds the horizontal pattern down to a lower frequency (Keele: f ≈ 25300 / (coverage° × width m))." },
      { kind: "range", path: "rim.height", label: "Height", min: 60, max: 420, step: 1, unit: "mm", hint: "Mouth height. Sets how low the vertical pattern is controlled." },
      { kind: "range", path: "rim.corner_radius", label: "Corner radius", min: 0, max: 100, step: 0.5, unit: "mm", hint: "Rounding of the rectangle corners.", when: isRect },
      { kind: "range", path: "rim.exponent", label: "Squareness", min: 2, max: 12, step: 0.1, hint: "Superellipse exponent: 2 = ellipse, higher = squarer.", when: isSuper },
      { kind: "range", path: "rim.offset_y", label: "Mouth offset Y", min: -100, max: 100, step: 1, unit: "mm", hint: "Moves the mouth centre above (+) or below (−) the throat axis, which steers the beam towards the longer wall, as in Keele's defined-coverage horn (JBL 4660). Any offset breaks the top/bottom mirror: the BEM runs a half model, about 8× slower than a quarter model.", get: (d) => d.rim?.offset_y ?? 0 },
      { kind: "range", path: "depth", label: "Depth", min: 20, max: 220, step: 0.5, unit: "mm", hint: "Throat-to-baffle depth. Deeper horns load the driver lower and allow gentler curvature; shallow ones are easier to fit and print." },
    ],
  },
  {
    id: "throat",
    title: "Driver & throat",
    hint: "compression or dome tweeter",
    open: true,
    fields: [
      { kind: "select", path: "print.driver.kind", label: "Driver", options: [["compression", "Compression driver (bolt flange)"], ["dome_tweeter", "Dome tweeter (faceplate pocket)"]], hint: "Compression driver: flat rear plate with blind holes for the driver bolts. Dome tweeter: the round tweeter faceplate nests in a pocket in the back (self-centring) and is screwed on through its own faceplate holes, like the SB Acoustics and Soma Sonus guides. The simulation then drives a recessed dome instead of a flat throat piston." },
      { kind: "range", path: "throat.diameter", label: "Diameter", min: 12, max: 60, step: 0.1, unit: "mm", hint: "Driver exit diameter: 25.4 (1\"), 35.5 (1.4\"), 50.8 (2\"). For a dome tweeter, match the faceplate opening (about 30–36 mm for a 1\" dome)." },
      { kind: "range", path: "throat.angle_deg", label: "Exit angle", min: 0, max: 20, step: 0.5, unit: "°", hint: "Initial wall angle. Match your compression driver's exit angle to avoid a step in the wavefront." },
      {
        kind: "select",
        path: "print.driver.pattern",
        label: "Driver pattern",
        options: [
          ["", "Custom"],
          ["4x76", "1\" 4-bolt 76.2 mm (ES-800 / standard)"],
          ["2x76", "1\" 2-bolt 76.2 mm (DE250 two-bolt)"],
          ["3x57", "1\" 3-bolt 57 mm (B&C small pattern)"],
          ["4x101", "1.4\"/2\" 4-bolt 101.6 mm (M6/M8)"],
        ],
        hint: "Fill in the bolt count, circle, hole size and rotation for a common driver flange. Bolts at 45° stay off the quarter seams; a two-bolt driver also fits two of the four holes of the 4-bolt pattern. Check your driver's datasheet.",
        get: driverPattern,
        set: (d, v) => {
          const p = DRIVER_PATTERNS[v];
          if (p) Object.assign(d.print.driver, p);
        },
        when: isCompression,
      },
      { kind: "range", path: "print.driver.bolt_count", label: "Driver bolts", min: 0, max: 6, step: 1, int: true, hint: "Driver mounting holes, blind from the rear face. The standard 1\" pattern is 4 × M6 on a 76.2 mm circle; some drivers use 2 or 3 bolts.", when: isCompression },
      { kind: "range", path: "print.driver.bolt_circle", label: "Bolt circle", min: 30, max: 160, step: 0.1, unit: "mm", hint: "Bolt circle diameter of the driver flange.", when: isCompression },
      {
        kind: "select",
        path: "print.driver.hole_style",
        label: "Bolt holes",
        options: [["insert", "Heat-set inserts"], ["thread", "Printed thread"], ["through", "Through-bolt + nut"]],
        hint: "Heat-set inserts: plain holes you melt brass inserts into (strongest). Printed thread: an ISO metric thread modelled into each hole, so the driver bolts screw straight into the part. Through-bolt: clearance holes through a flat flange around the throat, for studs or bolts fixed in the driver, with a washer and nut on the horn side (the body above must be slim enough to reach them; see Max overhang and Lip taper). Either way the hole is part of the model, so the slicer wraps it in solid perimeters instead of sparse infill.",
        get: (d) => d.print?.driver?.hole_style ?? "insert",
        when: isCompression,
      },
      { kind: "range", path: "print.driver.hole_diameter", label: "Insert hole Ø", min: 2.5, max: 12, step: 0.1, unit: "mm", hint: "Hole diameter: 8 mm suits M6 heat-set inserts, 5.6 mm suits M4.", when: isInsert },
      { kind: "select", path: "print.driver.thread_diameter", label: "Thread", numeric: true, options: [["3", "M3"], ["4", "M4"], ["5", "M5"], ["6", "M6"], ["8", "M8"]], hint: "Metric thread for the driver bolts (ISO coarse pitch). 1\" drivers usually take M6; use M4 or larger, as finer printed threads strip easily.", get: (d) => d.print?.driver?.thread_diameter ?? 6, when: isThread },
      { kind: "select", path: "print.driver.thread_diameter", label: "Bolt size", numeric: true, options: [["3", "M3"], ["4", "M4"], ["5", "M5"], ["6", "M6"], ["8", "M8"]], hint: "Metric size of the driver's studs or bolts (1\" drivers usually take M6). Sets the clearance hole (1.1 × size) and the flat nut seat (2 × size + 5 mm).", get: (d) => d.print?.driver?.thread_diameter ?? 6, when: isThrough },
      { kind: "range", path: "print.driver.thread_clearance", label: "Thread clearance", min: 0, max: 0.8, step: 0.05, unit: "mm", hint: "Extra diameter on the printed thread. 0.2–0.4 mm suits most FDM printers; print a test hole to tune it. Print with at least 4 perimeters so the threads are solid.", get: (d) => d.print?.driver?.thread_clearance ?? 0.3, when: isThread },
      { kind: "range", path: "print.driver.thread_clearance", label: "Hole clearance", min: 0, max: 0.8, step: 0.05, unit: "mm", hint: "Extra diameter on the through holes, on top of the standard 1.1 × size clearance, for FDM shrinkage.", get: (d) => d.print?.driver?.thread_clearance ?? 0.3, when: isThrough },
      { kind: "range", path: "print.driver.hole_depth", label: "Hole depth", min: 3, max: 25, step: 0.5, unit: "mm", hint: "Blind hole depth into the rear plate and driver boss. For printed threads, at least 1.5 × the bolt diameter.", when: (d) => isCompression(d) && !isThrough(d) },
      { kind: "range", path: "print.driver.hole_depth", label: "Flange thickness", min: 3, max: 25, step: 0.5, unit: "mm", hint: "Thickness of the flat flange the bolts pass through, from the rear face. The studs must stand this much plus about 1.1 × size + 1.5 mm (washer and nut) proud of the driver. Keep it under the rear thickness so the throat column stays slim above it.", when: isThrough },
      { kind: "range", path: "print.driver.angle_deg", label: "Bolt rotation", min: 0, max: 180, step: 1, unit: "°", hint: "Rotate the driver bolt pattern.", when: isCompression },
    ],
  },
  {
    id: "profile",
    title: "Profile (OS-SE)",
    hint: "flare",
    fields: [
      { kind: "select", path: "profile.coverage_mode", label: "Coverage", options: [["auto", "Auto-fit to rim"], ["manual", "Manual angles"]], hint: "Auto solves the coverage angle per direction so the OS-SE wall reaches the rim naturally. Manual sets horizontal/vertical angles directly (the morph then pulls the wall onto the rim)." },
      { kind: "range", path: "profile.guide_fraction", label: "Rim reach", min: 0.4, max: 1.0, step: 0.01, hint: "Auto mode: fraction of the rim radius the pure OS-SE profile reaches at the mouth. The morph closes the rest; lower values give more morph shaping.", when: isAuto },
      { kind: "range", path: "profile.coverage_h_deg", label: "Coverage H", min: 30, max: 160, step: 0.5, unit: "°", hint: "Full horizontal coverage angle (twice the OS asymptote angle).", when: isManual },
      { kind: "range", path: "profile.coverage_v_deg", label: "Coverage V", min: 30, max: 160, step: 0.5, unit: "°", hint: "Full vertical coverage angle.", when: isManual },
      { kind: "range", path: "profile.v_skew_deg", label: "V aim (skew)", min: -60, max: 60, step: 0.5, unit: "°", hint: "Tilts the vertical pattern: the down half-angle becomes V/2 + skew/2 and the up half-angle V/2 − skew/2, so positive aims the beam down (Keele's defined-coverage horn, for a speaker mounted high and aimed at a floor area). Breaks the top/bottom mirror: half-model BEM, about 8× slower.", get: (d) => d.profile?.v_skew_deg ?? 0, when: isManual },
      { kind: "range", path: "profile.h_taper_deg", label: "H taper (bottom − top)", min: -80, max: 80, step: 0.5, unit: "°", hint: "Keele taper: horizontal coverage is wider by taper/2 at the bottom of the pattern (near rows) and narrower by taper/2 at the top (far rows), so the far rows get the same level as the near ones. JBL 4660: 110° bottom → 38° top. Breaks the top/bottom mirror: half-model BEM, about 8× slower.", get: (d) => d.profile?.h_taper_deg ?? 0, when: isManual },
      { kind: "range", path: "profile.os_k", label: "Throat rounding k", min: 0.3, max: 5, step: 0.05, hint: "OS expansion factor: larger values round off the throat region and delay the flare." },
      { kind: "range", path: "profile.term_s", label: "Termination s", min: 0, max: 1.6, step: 0.01, hint: "Mouth flare strength. More flare turns the wall towards the baffle, so it meets the baffle tangentially with less diffraction." },
      { kind: "range", path: "profile.term_s_hv", label: "s: H − V", min: -0.6, max: 0.6, step: 0.01, hint: "Extra termination on the horizontal sides: s(θ) = s + Δs·cos²θ (Tritonia uses 0.2)." },
      { kind: "range", path: "profile.term_n", label: "Termination n", min: 1.5, max: 10, step: 0.1, hint: "Termination curvature exponent: higher keeps the flare for the very end of the horn." },
      { kind: "range", path: "profile.term_q", label: "Termination q", min: 0.95, max: 1.0, step: 0.0005, hint: "Truncation: q → 1 makes the wall exactly tangent to the baffle." },
    ],
  },
  {
    id: "creases",
    title: "Creases & ridges",
    hint: "coverage modulation",
    open: true,
    fields: [
      { kind: "range", path: "crease_twist_deg", label: "Spiral twist", min: -90, max: 90, step: 1, unit: "°", hint: "Rotates the creases from throat to mouth. Sculptural, but it breaks mirror symmetry: simulation needs about 4× more elements and is much slower." },
    ],
    custom: "creases",
  },
  {
    id: "pinch",
    title: "Throat pinch",
    hint: "X-shaped folds · included in BEM",
    open: true,
    fields: [
      { kind: "toggle", ...pinchField("enabled"), label: "Fold the throat", hint: "Presses folds into the wall just past the throat, so the round exit opens through an X-shaped section before relaxing onto the ordinary wall. The throat and the rim stay exactly as they are." },
      { kind: "range", ...pinchField("side"), label: "Side folds", min: -0.4, max: 0.7, step: 0.01, hint: "How far the left and right walls fold in, as a fraction of the local radius. Negative bulges them out.", when: hasPinch },
      { kind: "range", ...pinchField("top"), label: "Top/bottom folds", min: -0.4, max: 0.7, step: 0.01, hint: "How far the top and bottom walls fold in, as a fraction of the local radius.", when: hasPinch },
      { kind: "range", ...pinchField("diagonal"), label: "Diagonal folds", min: -0.4, max: 0.7, step: 0.01, hint: "Folds on the four diagonals. With side and top folds this makes an eight-fold star; negative deepens the arms of the X.", when: hasPinch },
      { kind: "range", ...pinchField("position"), label: "Deepest at", min: 0.02, max: 0.8, step: 0.01, hint: "Depth fraction where the folds are deepest. X-shaped horns fold close to the throat.", when: hasPinch },
      { kind: "range", ...pinchField("release"), label: "Fades out at", min: 0.1, max: 1, step: 0.01, hint: "Depth fraction where the folds have disappeared.", when: hasPinch },
      { kind: "range", ...pinchField("sharpness"), label: "Fold narrowness", min: 1, max: 12, step: 0.1, hint: "1 is a broad, soft fold; higher presses in a narrower ridge.", when: hasPinch },
      { kind: "range", ...pinchField("relief"), label: "Area relief", min: 0, max: 1, step: 0.01, hint: "Widens the rest of the section to give back the area the folds take. 1 keeps the area expansion of the unfolded horn; lower chokes the throat and can reflect sound back at the driver.", when: hasPinch },
    ],
  },
  {
    id: "organic",
    title: "Organic flow",
    hint: "acoustic wall · included in BEM",
    open: true,
    fields: [
      { kind: "toggle", path: "organic.enabled", label: "Enable shaping", hint: "Flow and swell the existing creases and flutes, or add botanical lobes. Changes the printed wall and BEM geometry. Try the Petal, Current and Shell presets; switch off to compare with the base shape." },
      { kind: "select", path: "organic.symmetry", label: "Flow symmetry", options: [["mirrored", "Mirrored curves"], ["spiral", "Spiral rotation"]], hint: "Mirrored flow preserves existing horizontal/vertical mirrors; it cannot restore symmetry broken by other features. Spiral flow needs a full BEM model when shaping is active.", when: hasOrganic },
      { kind: "range", path: "organic.flow", label: "Flow amount", min: -1, max: 1, step: 0.01, hint: "Signed sweep strength. Mirrored mode bends paths by up to about 23° without crossing; spiral mode rotates them by up to 120°. Applies to creases, flutes and petals.", when: hasOrganic },
      { kind: "select", path: "organic.curve", label: "Flow curve", options: [["sweep", "Progressive sweep"], ["bow", "Bow and return"], ["s_curve", "S-shaped current"], ["return", "Reverse at swell"]], hint: "Choose how the paths move from throat to mouth. Reverse at swell turns back at the swell position when progression is 1.", when: hasOrganic },
      { kind: "range", path: "organic.progression", label: "Flow progression", min: 0.5, max: 3, step: 0.05, hint: "1 follows depth uniformly. Higher delays the sweep; lower moves it earlier. Also shifts the reversal point.", when: hasOrganic },
      { kind: "range", path: "organic.swell_position", label: "Swell position", min: 0.2, max: 0.8, step: 0.01, hint: "Depth fraction where shaping is strongest. Shaping fades smoothly to zero at the throat and rim.", when: hasOrganic },
      { kind: "range", path: "organic.swell_width", label: "Swell width", min: 0.2, max: 1, step: 0.01, hint: "1 spans the whole horn; lower concentrates the shaping around the swell. Narrow swells can pinch the wall.", when: hasOrganic },
      { kind: "range", path: "organic.width_taper", label: "Ridge-width taper", min: -1, max: 1, step: 0.01, hint: "Positive narrows ridges towards the mouth; negative broadens them. Existing depth and sharpness still control the underlying creases and flutes.", when: hasOrganic },
      { kind: "range", path: "organic.petal_depth", label: "Petal depth", min: -12, max: 12, step: 0.25, unit: "mm", hint: "Adds smooth botanical lobes to the middle cross-sections while keeping the mounting rim fixed. Zero turns petals off. Negative swaps lobes and valleys.", when: hasOrganic },
      { kind: "select", path: "organic.petal_count", label: "Petal count", numeric: true, options: [["4", "4"], ["6", "6"], ["8", "8"], ["10", "10"], ["12", "12"]], hint: "Even petal counts preserve both mirrors before spiral flow is applied.", when: d => hasOrganic(d) && d.organic.petal_depth !== 0 },
      { kind: "range", path: "organic.petal_roundness", label: "Petal fullness", min: 0.5, max: 3, step: 0.05, hint: "Lower makes broad, full lobes; higher makes narrower tips. The transitions remain smooth.", when: d => hasOrganic(d) && d.organic.petal_depth !== 0 },
    ],
  },
  {
    id: "morph",
    title: "Morph to rim",
    fields: [
      { kind: "range", path: "morph.fixed_part", label: "Un-morphed part", min: 0, max: 0.9, step: 0.01, hint: "Fraction of the depth (from the throat) that keeps the pure OS-SE section before morphing towards the rim starts." },
      { kind: "range", path: "morph.rate", label: "Morph rate", min: 0.5, max: 10, step: 0.1, hint: "Morph progression exponent: 1 = gradual, higher = later and more abrupt (sharper features near the mouth)." },
    ],
  },
  {
    id: "flutes",
    title: "Flutes",
    hint: "fine wave ridges",
    fields: [
      { kind: "range", path: "flutes.count", label: "Count", min: 0, max: 48, step: 1, int: true, hint: "Number of radial flutes around the wall (0 = off). Even counts keep quarter symmetry (faster simulation)." },
      { kind: "range", path: "flutes.depth", label: "Depth", min: -6, max: 6, step: 0.1, unit: "mm", hint: "Flute depth: negative carves grooves, positive raises ridges. Keep it well under 1/4 wavelength at your top frequency (4 mm at 20 kHz).", when: hasFlutes },
      { kind: "range", path: "flutes.sharpness", label: "Sharpness", min: 0.5, max: 10, step: 0.1, hint: "Flute profile: 1 = sinusoidal, higher = narrow ridges.", when: hasFlutes },
      { kind: "range", path: "flutes.start", label: "Fade in at", min: 0, max: 0.9, step: 0.01, hint: "Depth fraction where flutes begin.", when: hasFlutes },
      { kind: "range", path: "flutes.end", label: "Fade out at", min: 0.1, max: 1, step: 0.01, hint: "Depth fraction where flutes vanish. They always vanish at the rim.", when: hasFlutes },
      { kind: "range", path: "flutes.phase_deg", label: "Rotation", min: 0, max: 180, step: 1, unit: "°", hint: "Rotate the flute pattern.", when: hasFlutes },
    ],
  },
  {
    id: "faceplate",
    title: "Faceplate",
    hint: "baffle flange or rolled lip",
    fields: [
      {
        kind: "select",
        path: "faceplate.style",
        label: "Front",
        options: [["flange", "Flat flange (baffle mount)"], ["roundover", "Rolled lip (free-standing)"]],
        hint: "Flange: a flat plate around the rim that sits flush in a baffle, with screw holes. Rolled lip: no faceplate; the wall rolls over the rim into a rounded edge, for a part that stands free. Choosing the lip also sets Simulation boundary to Part alone.",
        get: (d) => d.faceplate?.style ?? "flange",
        set: (d, v) => {
          setPath(d, "faceplate.style", v);
          // A lip only makes sense on a part that stands free.
          if (v === "roundover") setPath(d, "mount.mode", "free");
        },
      },
      { kind: "range", path: "faceplate.lip_radius", label: "Lip radius", min: 3, max: 40, step: 0.5, unit: "mm", hint: "Radius of the rolled lip. It starts tangent to the wall at the rim and rolls round to a 45° underside, then a taper into the body (45° by default, so it prints mouth-up without supports). It stands R(1 − sin β) in front of the rim where the wall meets the rim at β from the axis. At least the min wall, at most half the depth.", when: isRoundover },
      { kind: "range", path: "faceplate.lip_taper_deg", label: "Lip taper", min: 45, max: 90, step: 1, unit: "°", hint: "Slope of the taper under the lip, from vertical. 45° prints support-free but fills the body out to a cone down to the rear face. Steeper lets the body follow Max overhang instead (needs supports under the lip and shell), leaving room around the throat, for example for through-bolt nuts.", get: (d) => d.faceplate?.lip_taper_deg ?? 45, when: isRoundover },
      { kind: "range", path: "faceplate.margin", label: "Flange width", min: 0, max: 60, step: 0.5, unit: "mm", hint: "Flat flange around the rim. The front face sits flush with the baffle.", when: isFlange },
      { kind: "range", path: "faceplate.thickness", label: "Thickness", min: 3, max: 25, step: 0.5, unit: "mm", hint: "Faceplate thickness, which is also the depth of the baffle rebate for flush mounting.", when: isFlange },
      { kind: "range", path: "faceplate.corner_radius", label: "Plate corner", min: 0, max: 80, step: 0.5, unit: "mm", hint: "Outer corner radius of a rectangular plate.", when: (d) => isRect(d) && isFlange(d) },
      { kind: "range", path: "faceplate.hole_count", label: "Screw holes", min: 0, max: 16, step: 1, int: true, hint: "Mounting screw holes through the flange (corners first on rectangles).", when: isFlange },
      { kind: "range", path: "faceplate.hole_diameter", label: "Hole Ø", min: 2, max: 8, step: 0.1, unit: "mm", hint: "Screw clearance diameter (4.5 mm suits M4 or #8 wood screws).", when: isFlange },
      { kind: "range", path: "faceplate.hole_inset", label: "Hole inset", min: 3, max: 30, step: 0.5, unit: "mm", hint: "Distance from the plate edge to the hole centre.", when: isFlange },
      { kind: "toggle", path: "faceplate.countersink", label: "Countersink", hint: "Countersink for flat-head screws.", when: isFlange },
    ],
  },
  {
    id: "mount",
    title: "Simulation boundary",
    hint: "what the BEM sees",
    fields: [
      { kind: "select", path: "mount.mode", label: "Mounting", options: [["baffle", "In a box baffle"], ["free", "Part alone (free)"]], hint: "Baffle: the waveguide sits flush in the front of a closed box (realistic speaker). Free: just the printed part radiating on its own." },
      { kind: "range", path: "mount.baffle_width", label: "Baffle width", min: 100, max: 700, step: 1, unit: "mm", hint: "Box front width. Narrow baffles widen the low-frequency pattern and add edge diffraction.", when: isBaffle },
      { kind: "range", path: "mount.baffle_height", label: "Baffle height", min: 100, max: 1000, step: 1, unit: "mm", hint: "Box front height.", when: isBaffle },
      { kind: "range", path: "mount.box_depth", label: "Box depth", min: 100, max: 600, step: 1, unit: "mm", hint: "Enclosure depth (affects rear diffraction only).", when: isBaffle },
      { kind: "range", path: "mount.edge_radius", label: "Edge radius", min: 0, max: 60, step: 0.5, unit: "mm", hint: "Roundover of the box edges: larger radii soften edge diffraction.", when: isBaffle },
      { kind: "range", path: "mount.axis_offset_y", label: "Axis above centre", min: -300, max: 300, step: 1, unit: "mm", hint: "Horn axis height above the baffle centre. Non-zero breaks the vertical mirror symmetry, so a half model is simulated (≈8× slower).", when: isBaffle },
    ],
  },
  {
    id: "lens",
    title: "Acoustic lens",
    hint: "path-length plates · BEM",
    fields: [
      {
        kind: "toggle",
        path: "lens.enabled",
        label: "Enable lens",
        hint: "Stack of thin plates in front of the mouth (JBL HL89 / HL91 / 537-500 style). The sound travels between the plates on a longer path, and a lens deeper at its ends than in the middle delays the edges and spreads the beam horizontally. Plates are simulated as thin closed slabs; the lens forces a half model and uses the lens tiers (to 5 or 8 kHz).",
        set: (d, v) => {
          if (v && !d.lens) d.lens = lensWasm.defaults(d) ?? { enabled: true };
          else setPath(d, "lens.enabled", !!v);
        },
      },
      { kind: "select", path: "lens.kind", label: "Plates", options: [["slant_plate", "Slant plates (Kock)"], ["serpentine", "Serpentine (HL89)"]], hint: "Slant: flat plates tilted from the axis. Serpentine: plates bent into a zigzag, the same path index in a shorter stack.", when: hasLens },
      { kind: "range", path: "lens.width", label: "Width", min: 60, max: 1200, step: 1, unit: "mm", hint: "Plate length across the mouth. Wider than the mouth, or sound passes round the ends.", when: hasLens },
      { kind: "range", path: "lens.height", label: "Stack height", min: 20, max: 800, step: 1, unit: "mm", hint: "Height of the plate stack at its rear edge (outer faces). At least the mouth height.", when: hasLens },
      { kind: "range", path: "lens.plate_count", label: "Plates", min: 2, max: 40, step: 1, int: true, hint: "Number of plates. More plates means narrower channels (a higher cutoff) and more BEM unknowns.", when: hasLens },
      { kind: "range", path: "lens.thickness", label: "Plate thickness", min: 0.8, max: 6, step: 0.1, unit: "mm", hint: "Plate thickness. Thin plates are accurate but need fine quadrature; 1.5–3 mm is a good range.", when: hasLens },
      { kind: "range", path: "lens.center_depth", label: "Depth on axis", min: 0, max: 120, step: 0.5, unit: "mm", hint: "Lens depth in the middle (T0). The ends grow deeper along a hyperbola.", when: hasLens },
      { kind: "range", path: "lens.spread_deg", label: "Target spread", min: 10, max: 160, step: 1, unit: "°", hint: "Full horizontal angle the lens aims for; sets the virtual focus F = (W/2)/tan(spread/2).", when: hasLens },
      { kind: "range", path: "lens.wavefront_radius", label: "Wavefront radius", min: 0, max: 2000, step: 5, unit: "mm", hint: "Radius of the wavefront arriving from the horn (0 = plane). A horn's wavefront already diverges, so the lens adds less delay; roughly the distance back to the horn's apex.", when: hasLens },
      { kind: "range", path: "lens.slant_deg", label: "Slant angle", min: 15, max: 60, step: 0.5, unit: "°", hint: "Plate tilt from the axis. Path index n = 1/cos(angle): steeper plates make a shallower lens but a taller stack rise.", when: isSlant },
      { kind: "range", path: "lens.zigzag_deg", label: "Zigzag angle", min: 20, max: 60, step: 0.5, unit: "°", hint: "Angle of the zigzag segments from the axis (HL89: 45°). Path index ≈ 1/cos(angle).", when: isSerpentine },
      { kind: "range", path: "lens.zigzag_period", label: "Zigzag period", min: 4, max: 200, step: 0.5, unit: "mm", hint: "Axial length of one zigzag wave.", when: isSerpentine },
      { kind: "range", path: "lens.corner_radius", label: "Corner radius", min: 0, max: 50, step: 0.5, unit: "mm", hint: "Fillet radius of the zigzag corners (at least the plate thickness).", when: isSerpentine },
      { kind: "range", path: "lens.standoff", label: "Standoff", min: 1, max: 60, step: 0.5, unit: "mm", hint: "Air gap between the mouth's front face and the plates (the plates never touch the horn in the simulation).", when: hasLens },
      { kind: "readout", path: "lens.index", label: "Path index", digits: 3, hint: "Path length between the plates per unit of lens depth.", when: hasLens, get: (d) => lensInfo(d)?.index },
      { kind: "readout", path: "lens.focus", label: "Focus behind lens", unit: "mm", digits: 0, hint: "Virtual source distance behind the lens for the target spread.", when: hasLens, get: (d) => lensInfo(d)?.focus },
      { kind: "readout", path: "lens.edge_depth", label: "Depth at ends", unit: "mm", digits: 1, hint: "Lens depth at the plate ends.", when: hasLens, get: (d) => lensInfo(d)?.edge_depth },
      { kind: "readout", path: "lens.gap", label: "Plate gap", unit: "mm", digits: 1, hint: "Perpendicular air gap between neighbouring plates.", when: hasLens, get: (d) => lensInfo(d)?.gap },
      { kind: "readout", path: "lens.gap_cutoff_khz", label: "Channel cutoff", unit: "kHz", digits: 1, fixedUnit: true, hint: "Above c / 2·gap the channels carry cross modes and stop acting as a lens.", when: hasLens, get: (d) => (lensInfo(d)?.gap_cutoff_hz ?? NaN) / 1000 },
    ],
  },
  {
    id: "print",
    title: "Printing",
    hint: "mouth-up, or quarters on a cut face",
    fields: [
      { kind: "range", path: "print.wall", label: "Min wall", min: 1.2, max: 12, step: 0.1, unit: "mm", hint: "Minimum material around the horn cavity, measured along the wall (so it holds where the flare turns flat)." },
      { kind: "range", path: "print.max_overhang_deg", label: "Max overhang", min: 45, max: 90, step: 1, unit: "°", hint: "How steeply the outer body may step out when printed mouth-up. 90° is a slim shell that follows the horn: the back is just the driver boss, but a whole-body print needs supports on the outer (non-acoustic) surface, or print halves/quarters on a cut face. 45° grows the body outward to the faceplate so it prints without supports, at the cost of a much wider back." },
      { kind: "range", path: "print.rear_thickness", label: "Rear plate", min: 5, max: 30, step: 0.5, unit: "mm", hint: "Rear plate carrying the driver. The boss under the bolt circle always extends past the hole depth by the min wall.", when: isCompression },
      { kind: "select", path: "print.ledge", label: "Flange underside", options: [["flat", "Flat ledge"], ["chamfer", "45° chamfer"]], hint: "Flat: classic flush mount; the ledge needs supports, but only on a non-acoustic surface. Chamfer: a 45° chamfer under the flange that prints without supports, but needs a chamfered baffle cutout.", when: isFlange },
      { kind: "select", path: "print.tweeter.seat", label: "Tweeter seat", options: [["pocket", "Faceplate in a pocket"], ["pegs", "Bare, pegged and glued"]], hint: "Faceplate in a pocket: the tweeter's round faceplate nests in a pocket in the back and screws on through its own holes. Bare, pegged and glued (the Soma Sonus method): remove the faceplate, glue pegs into the sockets and epoxy the tweeter to the flat back. It bears on a ring round the throat, a shallow relief outside the ring clears its front plate, and the pegs sit in the old faceplate screw holes to centre the dome.", get: (d) => d.print?.tweeter?.seat ?? "pocket", when: isDome },
      { kind: "range", path: "print.tweeter.faceplate_diameter", label: "Tweeter faceplate Ø", min: 40, max: 160, step: 0.1, unit: "mm", hint: "Outside diameter of the tweeter's round faceplate. Measure your tweeter: 1\" domes are often around 100–104 mm.", when: isPocket },
      { kind: "range", path: "print.tweeter.pocket_depth", label: "Pocket depth", min: 1, max: 12, step: 0.1, unit: "mm", hint: "Tweeter faceplate thickness: the pocket in the back of the guide that the faceplate nests in.", when: isPocket },
      { kind: "range", path: "print.tweeter.clearance", label: "Fit clearance", min: 0, max: 1.5, step: 0.05, unit: "mm", hint: "Radial clearance added to the pocket. 0.2–0.4 mm suits most FDM printers.", when: isPocket },
      { kind: "range", path: "print.tweeter.lip_diameter", label: "Seat ring Ø", min: 20, max: 80, step: 0.1, unit: "mm", hint: "Outside diameter of the ring round the throat that the bare tweeter bears on (38.1 mm on the Soma Sonus SB26 guide).", when: isPegged },
      { kind: "range", path: "print.tweeter.lip_height", label: "Relief depth", min: 0.1, max: 3, step: 0.05, unit: "mm", hint: "How far the relief outside the ring is cut into the back (0.5 mm on the Soma Sonus guide). At most the throat land.", when: isPegged },
      { kind: "range", path: "print.tweeter.relief_diameter", label: "Relief Ø", min: 30, max: 140, step: 0.5, unit: "mm", hint: "Outside diameter of the relief: wider than the tweeter's front plate, so only the ring touches.", when: isPegged },
      { kind: "range", path: "print.tweeter.peg_length", label: "Peg length", min: 0, max: 10, step: 0.1, unit: "mm", hint: "How far each glued-in peg stands proud of the relief floor (2 mm on the Soma Sonus guide). For the README; the sockets are Screw depth deep.", when: isPegged },
      { kind: "range", path: "print.tweeter.land", label: "Throat land", min: 0, max: 10, step: 0.1, unit: "mm", hint: "Straight bore between the tweeter face and the start of the horn. Keep it short so the flare starts right at the dome.", when: isDome },
      { kind: "range", path: "print.tweeter.screw_count", label: "Tweeter screws", min: 0, max: 6, step: 1, int: true, hint: "Holes matching the tweeter's own faceplate screw holes (often 3 or 4). With a pegged seat these are the peg sockets.", when: isDome },
      { kind: "range", path: "print.tweeter.screw_circle", label: "Screw circle", min: 30, max: 160, step: 0.1, unit: "mm", hint: "Pitch circle diameter of the tweeter's faceplate holes.", when: isDome },
      { kind: "range", path: "print.tweeter.screw_diameter", label: "Screw hole Ø", min: 1.5, max: 8, step: 0.1, unit: "mm", hint: "2.5 mm is a pilot for the tweeter's own self-tapping screws; use about 4 mm for M3 heat-set inserts or studs.", when: isDome },
      { kind: "range", path: "print.tweeter.screw_depth", label: "Screw depth", min: 3, max: 20, step: 0.5, unit: "mm", hint: "Blind hole depth above the pocket.", when: isDome },
      { kind: "range", path: "print.tweeter.screw_angle_deg", label: "Screw rotation", min: 0, max: 180, step: 1, unit: "°", hint: "Rotate the screw pattern (and so the tweeter's terminals).", when: isDome },
      { kind: "range", path: "print.tweeter.dome_diameter", label: "Dome Ø", min: 10, max: 60, step: 0.1, unit: "mm", hint: "Simulation only: radiating diameter, dome plus surround (about 30 mm for a 1\" dome).", when: isDome },
      { kind: "range", path: "print.tweeter.dome_height", label: "Dome height", min: 0.5, max: 20, step: 0.1, unit: "mm", hint: "Simulation only: dome height above its base. The dome is driven with uniform normal velocity.", when: isDome },
      { kind: "range", path: "print.tweeter.dome_recess", label: "Dome recess", min: 0, max: 10, step: 0.1, unit: "mm", hint: "Simulation only: how far the dome's base sits below the tweeter's front face.", when: isDome },
      { kind: "select", path: "print.seam.key", label: "Seam keys", options: [["pegs", "Printed pegs"], ["rail", "Tongue & groove rail"], ["dowels", "Dowel sockets"]], hint: "How halves and quarters register when glued. Pegs: printed on one face, sockets on the other, so the parts cannot slide under clamps. Rail: a curved tongue along the seam that locks every in-plane direction. Dowels: blind sockets on both faces for loose pins.", get: seamKey },
      { kind: "range", path: "print.seam.pin_diameter", label: "Peg Ø", min: 2, max: 8, step: 0.1, unit: "mm", hint: "Peg or dowel diameter.", when: isPinKey },
      { kind: "range", path: "print.seam.pin_depth", label: "Peg length", min: 4, max: 20, step: 0.5, unit: "mm", hint: "Peg length (socket depth) on each side of the seam.", when: isPinKey },
      { kind: "range", path: "print.seam.per_side", label: "Keys per side", min: 1, max: 8, step: 1, int: true, hint: "Pegs or dowels on each side of the axis, per seam (fewer when the seam is thin)." },
      { kind: "range", path: "print.seam.rail_width", label: "Rail width", min: 3, max: 12, step: 0.5, unit: "mm", hint: "Tongue width. The rail follows the thickest part of each seam; it falls back to pegs when the seam is too short.", when: isRail },
      { kind: "range", path: "print.seam.rail_depth", label: "Rail height", min: 2, max: 8, step: 0.5, unit: "mm", hint: "Tongue height (groove depth) on each side of the seam.", when: isRail },
      { kind: "range", path: "print.seam.fit", label: "Key fit", min: 0, max: 1, step: 0.05, unit: "mm", hint: "Clearance added to sockets and grooves. 0.2–0.3 mm suits most FDM printers; use 0 for a press fit." },
      { kind: "select", path: "print.base.kind", label: "Base", options: [["none", "None"], ["flat", "Flat bottom"], ["plinth", "Plinth"], ["legs", "Legs"], ["stand", "Cradle stand"], ["box", "Box"], ["brackets", "Steel brackets"]], hint: "For a waveguide that sits on top of a cabinet. Flat bottom: the body is filled down to a flat underside in line with the faceplate's bottom edge. Plinth: the same, limited to a central band. Legs: the plinth with a channel cut out between two legs at export (the preview shows the channel in black). Cradle stand: a separate printed part with a saddle under the driver, screw feet and a pad under the horn, exported next to the body. Box: the horn carved into a solid block with a flat bottom, mouth flush with the front. Steel brackets: two bent L-brackets between the driver and the horn, exported as flat-pattern drawings (SVG and DXF).", get: baseKind },
      { kind: "range", path: "print.base.offset", label: "Base below plate", min: 0, max: 80, step: 0.5, unit: "mm", hint: "Drop the floor (the cabinet top) below the faceplate's (or rolled lip's) bottom edge (0 = flush with it). A stand or brackets raise it further on their own if the driver body would reach the cabinet.", when: hasBase },
      { kind: "range", path: "print.base.width", label: "Base width", min: 0, max: 400, step: 1, unit: "mm", hint: "Plinth width, or the width of each leg (0 = auto: 60% of the faceplate, 20 mm per leg).", when: isPlinthOrLegs },
      { kind: "range", path: "print.base.length", label: "Base length", min: 0, max: 300, step: 1, unit: "mm", hint: "Length from the bed face towards the mouth (0 = up to the flange).", when: isPlinthOrLegs },
      { kind: "range", path: "print.base.leg_spacing", label: "Leg spacing", min: 0, max: 400, step: 1, unit: "mm", hint: "Centre distance between the legs (0 = auto: under the edges of the rear face, at most half the faceplate width).", when: isLegs },
      { kind: "range", path: "print.base.width", label: "Box width", min: 0, max: 600, step: 1, unit: "mm", hint: "Block width (0 = the faceplate width).", when: isBox },
      { kind: "range", path: "print.base.height", label: "Box height", min: 0, max: 600, step: 1, unit: "mm", hint: "Block height from the cabinet top (0 = up to the faceplate's top edge). The horn axis sits at Base below plate plus the faceplate's half height.", when: isBox },
      { kind: "range", path: "print.base.corner_radius", label: "Box corners", min: 0, max: 60, step: 0.5, unit: "mm", hint: "Corner radius of the block, seen from the front.", when: isBox },
      { kind: "range", path: "print.base.step_width", label: "Front step width", min: 0, max: 600, step: 0.1, unit: "mm", hint: "A flange at the front of the block that drops into a baffle pocket while the block behind it passes through the cutout (0 = no step). Size it to the pocket less your fit clearance.", when: isBox },
      { kind: "range", path: "print.base.step_height", label: "Front step height", min: 0, max: 600, step: 0.1, unit: "mm", hint: "Step height (0 = the same overhang above and below as at the sides).", when: hasStep },
      { kind: "range", path: "print.base.step_depth", label: "Front step depth", min: 0, max: 60, step: 0.05, unit: "mm", hint: "Step thickness: the pocket depth for a flush front.", when: hasStep },
      { kind: "range", path: "print.base.step_corner_radius", label: "Front step corners", min: 0, max: 60, step: 0.05, unit: "mm", hint: "Corner radius of the step: at least the pocket's (router bit) radius.", when: hasStep },
      { kind: "range", path: "print.driver.body_diameter", label: "Driver body Ø", min: 20, max: 300, step: 1, unit: "mm", hint: "Outside diameter of the driver's body (magnet). Sizes the stand's saddle and the clearance over the bracket feet: measure your driver.", when: holdsDriver },
      { kind: "range", path: "print.driver.body_length", label: "Driver body length", min: 5, max: 200, step: 1, unit: "mm", hint: "Driver depth behind its mounting face. The saddle sits under its middle.", when: holdsDriver },
      { kind: "range", path: "print.base.stand.wrap_deg", label: "Saddle wrap", min: 15, max: 85, step: 1, unit: "°", hint: "How far up the driver body the saddle reaches, from the bottom.", when: isStand },
      { kind: "range", path: "print.base.stand.cradle_length", label: "Saddle length", min: 0, max: 200, step: 1, unit: "mm", hint: "Saddle length along the axis (0 = auto: 60% of the driver body).", when: isStand },
      { kind: "range", path: "print.base.stand.fit", label: "Stand fit", min: 0, max: 3, step: 0.1, unit: "mm", hint: "Clearance between the saddle and the driver, and between the pad and the horn. Add felt or rubber to taste.", when: isStand },
      { kind: "range", path: "print.base.stand.foot_width", label: "Foot width", min: 0, max: 80, step: 1, unit: "mm", hint: "Width of each screw foot beside the saddle (0 = no feet).", when: isStand },
      { kind: "range", path: "print.base.stand.foot_thickness", label: "Foot thickness", min: 3, max: 40, step: 0.5, unit: "mm", hint: "Foot height above the cabinet top.", when: isStand },
      { kind: "select", path: "print.base.stand.screw_count", label: "Foot screws", options: [["0", "None"], ["2", "2"], ["4", "4"]], numeric: true, hint: "Countersunk wood-screw holes through the feet, to fix the stand to the cabinet.", when: isStand },
      { kind: "range", path: "print.base.stand.screw_diameter", label: "Screw Ø", min: 2, max: 10, step: 0.1, unit: "mm", hint: "Screw clearance hole; the countersink is twice this.", when: isStand },
      { kind: "toggle", path: "print.base.stand.arm", label: "Arm and pad", hint: "An arm from the saddle forward to a pad that follows the horn's underside, so the horn rests on the stand as well as hanging off the driver.", when: isStand, get: (d) => d.print?.base?.stand?.arm !== false },
      { kind: "range", path: "print.base.stand.pad_reach", label: "Pad reach", min: 0, max: 400, step: 1, unit: "mm", hint: "Rear face to the front end of the pad (0 = auto: just behind the faceplate).", when: isStandArm },
      { kind: "range", path: "print.base.stand.pad_length", label: "Pad length", min: 5, max: 120, step: 1, unit: "mm", hint: "Pad length along the axis.", when: isStandArm },
      { kind: "range", path: "print.base.stand.arm_width", label: "Arm width", min: 8, max: 120, step: 1, unit: "mm", hint: "Arm and pad width.", when: isStandArm },
      { kind: "range", path: "print.base.stand.arm_thickness", label: "Arm height", min: 4, max: 60, step: 0.5, unit: "mm", hint: "Arm beam height above the cabinet top (it stays under the driver and the horn).", when: isStandArm },
      { kind: "range", path: "print.base.bracket.thickness", label: "Steel thickness", min: 0.5, max: 10, step: 0.1, unit: "mm", hint: "Sheet thickness. The driver moves back by this much: use bolts that much longer.", when: isBrackets },
      { kind: "range", path: "print.base.bracket.bend_radius", label: "Bend radius", min: 0, max: 20, step: 0.1, unit: "mm", hint: "Inside bend radius (0 = the sheet thickness). Ask your fabricator; the flat length uses K = 0.44.", when: isBrackets },
      { kind: "range", path: "print.base.bracket.foot_length", label: "Bracket foot", min: 15, max: 200, step: 1, unit: "mm", hint: "Foot length, from the horn's rear face back under the driver.", when: isBrackets },
      { kind: "range", path: "print.base.bracket.bolt_clearance", label: "Bolt hole Ø", min: 2, max: 16, step: 0.1, unit: "mm", hint: "Clearance hole for the driver bolts (6.5 mm for M6, 7 mm for 1/4\").", when: isBrackets },
      { kind: "range", path: "print.base.bracket.foot_holes", label: "Foot holes", min: 0, max: 4, step: 1, int: true, hint: "Screw holes in each foot.", when: isBrackets },
      { kind: "range", path: "print.base.bracket.foot_hole_diameter", label: "Foot hole Ø", min: 2, max: 12, step: 0.1, unit: "mm", hint: "Screw clearance hole in the feet.", when: isBrackets },
      { kind: "range", path: "print.bed.0", label: "Bed X", min: 100, max: 600, step: 1, unit: "mm", hint: "Printer build volume, X." },
      { kind: "range", path: "print.bed.1", label: "Bed Y", min: 100, max: 600, step: 1, unit: "mm", hint: "Printer build volume, Y." },
      { kind: "range", path: "print.bed.2", label: "Bed Z", min: 100, max: 600, step: 1, unit: "mm", hint: "Printer build volume, Z." },
    ],
  },
];

export const CREASE_FIELDS: Field[] = [
  { kind: "select", path: "kind", label: "Type", options: [["signed", "Ridges & valleys"], ["peaks", "Sharp creases"]], hint: "Ridges & valleys: sign(c)|c|^p with c = cos(m(θ−φ)), giving m wide and m narrow directions. Sharp creases: |cos(m(θ−φ))|^p, giving 2m crease lines." },
  { kind: "range", path: "harmonic", label: "Harmonic m", min: 1, max: 12, step: 1, int: true, hint: "Number of lobes. Ridges & valleys: m maxima; sharp creases: 2m creases. Even m (ridges) or any m (creases) keeps quarter symmetry when the rotation is 0° or 90°." },
  { kind: "range", path: "amplitude_deg", label: "Depth", min: -30, max: 30, step: 0.25, unit: "°", hint: "Modulation depth in degrees of coverage angle. Negative pulls the wall inward (ridges), positive pushes it outward (valleys)." },
  { kind: "range", path: "sharpness", label: "Sharpness", min: 0.5, max: 24, step: 0.1, hint: "Exponent p: 1 = smooth sinusoid, higher = narrower, sharper creases. Very sharp creases can scatter high frequencies." },
  { kind: "range", path: "phase_deg", label: "Rotation", min: 0, max: 180, step: 0.5, unit: "°", hint: "Rotate this layer's pattern (0° = horizontal axis)." },
];
