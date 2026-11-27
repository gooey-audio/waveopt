// WaveOpt design <-> parameters of the CAD template `waveopt-round` (cad/templates).
//
// Support is decided by the normalized geometry, never by a design's name: a design is
// supported when every feature its print body uses has a CAD counterpart below. Anything
// else is reported by field, and the existing views keep working for it.

export type Params = Record<string, number | boolean>;
type Design = Record<string, any>;

export const TEMPLATE_ID = "waveopt-round";
export const TEMPLATE_VERSION = 1;

/** One mapped value: a design path and its template parameter. */
interface Link {
  param: string;
  path: string;
  /** Other design paths that must carry the same value (coupled fields). */
  coupled?: string[];
  get?: (d: Design) => number | boolean;
  set?: (d: Design, v: any) => void;
}

const get = (d: Design, path: string): any => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), d);
function set(d: Design, path: string, v: unknown) {
  const ks = path.split(".");
  let o = d;
  for (const k of ks.slice(0, -1)) o = o[k] ??= {};
  o[ks[ks.length - 1]] = v;
}

/** The supported mapping, used by sliders, number fields, profile edits, script import and undo alike. */
export const LINKS: Link[] = [
  { param: "depth", path: "depth" },
  { param: "throatDiameter", path: "throat.diameter" },
  { param: "throatAngle", path: "throat.angle_deg" },
  { param: "mouthDiameter", path: "rim.width", coupled: ["rim.height"] },
  { param: "coverageDeg", path: "profile.coverage_h_deg", coupled: ["profile.coverage_v_deg"] },
  {
    param: "coverageAuto",
    path: "profile.coverage_mode",
    get: (d) => get(d, "profile.coverage_mode") === "auto",
    set: (d, v) => set(d, "profile.coverage_mode", v ? "auto" : "manual"),
  },
  { param: "guideFraction", path: "profile.guide_fraction" },
  { param: "osK", path: "profile.os_k" },
  { param: "termN", path: "profile.term_n" },
  { param: "termQ", path: "profile.term_q" },
  { param: "termS", path: "profile.term_s" },
  { param: "morphFixed", path: "morph.fixed_part" },
  { param: "morphRate", path: "morph.rate" },
  { param: "wall", path: "print.wall" },
  { param: "maxOverhangDeg", path: "print.max_overhang_deg" },
  {
    param: "ledgeChamfer",
    path: "print.ledge",
    get: (d) => get(d, "print.ledge") !== "flat",
    set: (d, v) => set(d, "print.ledge", v ? "chamfer" : "flat"),
  },
  { param: "faceMargin", path: "faceplate.margin" },
  { param: "faceThickness", path: "faceplate.thickness" },
  { param: "frontHoleCount", path: "faceplate.hole_count" },
  { param: "frontHoleDiameter", path: "faceplate.hole_diameter" },
  { param: "frontHoleInset", path: "faceplate.hole_inset" },
  { param: "frontCountersink", path: "faceplate.countersink" },
  { param: "rearThickness", path: "print.rear_thickness" },
  { param: "boltCount", path: "print.driver.bolt_count" },
  { param: "boltCircle", path: "print.driver.bolt_circle" },
  { param: "boltAngle", path: "print.driver.angle_deg" },
  { param: "boltHoleDiameter", path: "print.driver.hole_diameter" },
  { param: "boltHoleDepth", path: "print.driver.hole_depth" },
];

export const PARAM_NAMES = LINKS.map((l) => l.param);

export interface Unsupported {
  field: string;
  value: unknown;
  reason: string;
}

const eq = (a: number, b: number) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));

/** Fields of a normalized design the round CAD part cannot represent (empty: supported). */
export function unsupported(d: Design | null | undefined): Unsupported[] {
  const out: Unsupported[] = [];
  const add = (field: string, reason: string) => out.push({ field, value: get(d ?? {}, field), reason });
  if (!d) return [{ field: "design", value: null, reason: "no design" }];
  if (typeof d.reference === "string") return [{ field: "reference", value: d.reference, reason: "reference horns and imported meshes are fixed meshes, not parametric" }];
  if (d.kind === "enclosure") return [{ field: "kind", value: d.kind, reason: "the CAD view covers waveguides only" }];
  if (d.rim?.shape !== "oval") add("rim.shape", "rectangular and superellipse mouths need a lofted CAD wall (pending)");
  else if (!eq(d.rim.width, d.rim.height)) add("rim.height", "an oval (unequal width and height) mouth needs a lofted CAD wall (pending); link width and height for a round mouth");
  if (d.rim?.offset_y) add("rim.offset_y", "an off-axis mouth is not axisymmetric (pending)");
  const p = d.profile ?? {};
  if (p.coverage_mode !== "auto" && !eq(p.coverage_h_deg, p.coverage_v_deg)) add("profile.coverage_v_deg", "unequal horizontal and vertical coverage needs a lofted CAD wall (pending)");
  if (p.v_skew_deg) add("profile.v_skew_deg", "vertical skew is not axisymmetric (pending)");
  if (p.h_taper_deg) add("profile.h_taper_deg", "horizontal taper is not axisymmetric (pending)");
  if (p.term_s_hv) add("profile.term_s_hv", "an azimuth-dependent termination is not axisymmetric (pending)");
  if ((d.creases ?? []).some((c: any) => c.amplitude_deg)) add("creases", "creases and ridges need a lofted CAD wall (pending)");
  if (d.flutes?.count > 0 && d.flutes?.depth) add("flutes", "flutes need a lofted CAD wall (pending)");
  if (d.organic?.enabled) add("organic.enabled", "organic shaping needs a lofted CAD wall (pending)");
  if (d.faceplate?.style === "roundover") add("faceplate.style", "the rolled lip is not modelled in CAD yet (pending)");
  const base = d.print?.base?.kind ?? "none";
  if (base !== "none") add("print.base.kind", `the ${base} base is not modelled in CAD yet (pending)`);
  const drv = d.print?.driver ?? {};
  if (drv.kind && drv.kind !== "compression") add("print.driver.kind", "dome tweeter pockets are not modelled in CAD yet (pending)");
  else if (drv.hole_style && drv.hole_style !== "insert" && drv.bolt_count > 0) add("print.driver.hole_style", `${drv.hole_style} driver holes (printed threads, through bolts and nut pockets) are not modelled in CAD yet (pending)`);
  return out;
}

/** Template parameters for a supported design. */
export function designToParams(d: Design): Params {
  const out: Params = {};
  for (const l of LINKS) {
    const v = l.get ? l.get(d) : get(d, l.path);
    if (typeof v === "number" || typeof v === "boolean") out[l.param] = v;
  }
  return out;
}

/** `base` with the mapped fields taken from `params` (coupled fields follow). Unmapped fields stay. */
export function paramsToDesign(params: Partial<Params>, base: Design): Design {
  const d: Design = structuredClone(base);
  for (const l of LINKS) {
    if (!(l.param in params)) continue;
    const v = params[l.param];
    if (l.set) l.set(d, v);
    else {
      set(d, l.path, v);
      for (const c of l.coupled ?? []) set(d, c, v);
    }
  }
  return d;
}

/** Design paths a parameter drives (for "source-controlled" hints). */
export function pathsOf(param: string): string[] {
  const l = LINKS.find((x) => x.param === param);
  return l ? [l.path, ...(l.coupled ?? [])] : [];
}
