// Waveguide search 4 (wgs4): a guide for the owner's SB Acoustics SB26ADC-C000-4, a 1 in dome mounted bare
// (faceplate removed, pegged and glued as in the Soma Sonus guide), in the 004 cabinet baffle at the real
// tweeter height. Plan: docs/waveguide-parallel-search-plan.md (P4).
//
// The modeller's Dome Ø is the radiating diameter (dome plus moving surround). The datasheet's Sd = 6.2 cm²
// is a 28.1 mm piston; the 25.4 mm voice coil is the other plausible value until the bare driver is measured.
// Designs tuned to one dome size fall apart a few mm either side, so the objective is the worse of the two.

import { preset } from "../presets.ts";
import type { Design } from "../types.ts";
import { checkDesign, setPath, type Knob, type Spec } from "../spec.ts";

const BASE_PRESET = "SB26ADC · Rounded square 160";
export const DOMES = { low: 25.4, high: 28.1, reference: 33.0 } as const;
const AXIS_OFFSET_Y = 80.0; // 004 cabinet: tweeter axis 80 mm above the baffle centre
const MIN_THROAT = 28.5; // the bore must clear the moving surround

const COMMON: Knob[] = [
  ["throat.diameter", MIN_THROAT, 36.0],
  ["throat.angle_deg", 0.0, 45.0],
  ["rim.width", 110.0, 178.0],
  ["depth", 15.0, 65.0],
  ["profile.guide_fraction", 0.8, 0.98],
  ["profile.os_k", 0.2, 1.5],
  ["profile.term_s", 0.2, 0.85],
  ["profile.term_n", 2.5, 7.0],
  ["morph.rate", 1.0, 4.0],
];
const ASPECT: Knob = ["aspect", 0.6, 1.0];
const TERM_S_HV: Knob = ["profile.term_s_hv", -0.1, 0.3];

export const FAMILIES: Spec["families"] = {
  RR: {
    name: "Rounded rectangle",
    blurb: "Rounded-rectangle mouth (exponent-4 corners), height ≤ width.",
    knobs: [ASPECT, ["rim.corner_radius", 6.0, 30.0], TERM_S_HV],
    rim: { shape: "rectangle", exponent: 4.0 },
  },
  SE: {
    name: "Superellipse",
    blurb: "Superellipse mouth |x/a|^n + |y/b|^n = 1, n 2.2–6.",
    knobs: [ASPECT, ["rim.exponent", 2.2, 6.0], TERM_S_HV],
    rim: { shape: "superellipse" },
  },
  RND: {
    name: "Round",
    blurb: "Circular mouth (an oval with height = width).",
    knobs: [],
    rim: { shape: "oval" },
  },
  ELL: {
    name: "Ellipse",
    blurb: "Elliptical mouth, height 0.6–0.95 of the width.",
    knobs: [["aspect", 0.6, 0.95], TERM_S_HV],
    rim: { shape: "oval" },
  },
};

function base(): Design {
  const d = preset(BASE_PRESET);
  d.mount = { ...d.mount, mode: "baffle", baffle_width: 203.2, baffle_height: 330.2, box_depth: 254.0, edge_radius: 3.0, axis_offset_y: AXIS_OFFSET_Y };
  d.faceplate = { ...d.faceplate, style: "flange", margin: 10.0, thickness: 6.35 };
  d.print.tweeter = {
    ...d.print.tweeter,
    seat: "pegs",
    lip_diameter: 38.1,
    relief_diameter: 76.0,
    land: 0.5,
    screw_count: 4,
    screw_diameter: 4.3,
    screw_circle: 52.7,
    dome_height: 6.0,
    dome_recess: 1.5,
    dome_diameter: DOMES.low,
  };
  d.profile = { ...d.profile, coverage_mode: "auto", term_q: 0.995 };
  // No organic, petal, flute or crease shaping (owner: keep base parts simple).
  d.organic = { ...d.organic, enabled: false };
  d.flutes = { ...d.flutes, count: 0, depth: 0.0 };
  d.creases = [];
  d.crease_twist_deg = 0.0;
  return d;
}

export function buildDesign(fam: string, values: Record<string, number>): Design {
  const f = FAMILIES[fam]!;
  const d = base();
  d.rim = { ...d.rim, ...f.rim, offset_y: 0.0 };
  for (const [k, v] of Object.entries(values)) {
    if (k !== "aspect") setPath(d, k, v);
  }
  const aspect = fam === "RND" ? 1.0 : values.aspect!;
  d.rim.height = Math.round(aspect * d.rim.width * 1e4) / 1e4;
  if (fam === "RND") d.profile.term_s_hv = 0.0;
  return d;
}

/** The same design with another radiating dome diameter. */
export function withDome(d: Design, dome: number): Design {
  const x = structuredClone(d);
  x.print.tweeter.dome_diameter = dome;
  return x;
}

export function reasons(d: Design): string[] {
  const out = checkDesign(d)
    .filter((f) => f.level === "error")
    .map((f) => `${f.code}: ${f.message}`);
  if (d.throat.diameter < MIN_THROAT) out.push(`throat: ${d.throat.diameter} mm < ${MIN_THROAT} mm (bore must clear the surround)`);
  return out;
}

export const SPEC: Spec = {
  id: "wgs4",
  title: "Waveguide search 4 · SB26ADC 1 in dome, 004 baffle",
  // Coverage is reported, not optimised. The target is a placeholder until the owner sets one.
  target: { h_deg: 90, v_deg: 90, band_hz: [1500, 16500] },
  families: FAMILIES,
  commonKnobs: COMMON,
  buildDesign,
  reasons,
  domes: DOMES,
};

/** What the search was asked and allowed to do (published as run.json `search` for /findings). */
export const SEARCH: {
  question: string;
  dates?: string[];
  assumptions: string[];
  constraints: [string, string][];
  tags: Record<string, string[]>;
  limitations: string[];
} = {
  question:
    "A waveguide for the bare SB Acoustics SB26ADC (1 in dome, faceplate removed, pegged as in the Soma Sonus guide) " +
    "in the 004 cabinet baffle at the real tweeter height, robust to the uncertain radiating dome diameter.",
  assumptions: [
    "SB Acoustics SB26ADC-C000-4 mounted bare: faceplate removed, pegged and glued to the guide (print.tweeter.seat pegs, lip 38.1 mm, relief 76 mm, land 0.5 mm, 4 × Ø4.3 holes on 52.7 mm), dome height 6 mm, recess 1.5 mm.",
    "Radiating dome Ø (dome plus moving surround) is uncertain: 25.4 mm (voice coil) to 28.1 mm (datasheet Sd 6.2 cm² as a piston). Every design is scored at both; the objective is the worse. 33 mm (the shipped presets' value) is reported for reference.",
    "004 cabinet baffle 203.2 × 330.2 mm, box 254 mm deep, 3 mm edge radius; tweeter axis 80 mm above the baffle centre (the real height), so the BEM model is a half model (one mirror plane).",
    "6.35 mm flange with a 10 mm margin; the flange must fit the baffle at the 80 mm offset (rim at most about 144 mm tall).",
    "Throat ≥ 28.5 mm so the bore clears the moving surround.",
    "Coverage target is a placeholder (90° × 90°, 1.5–16.5 kHz): reported, not optimised.",
  ],
  constraints: [
    ["Mouth shapes", "rounded rectangle, superellipse (n 2.2–6), round, ellipse; height ≤ width (0.6–1.0)"],
    ["Mouth width", "110–178 mm; flange must fit the 004 baffle at the 80 mm tweeter offset"],
    ["Depth", "15–65 mm"],
    ["Throat", "Ø 28.5–36 mm, 0–45° entry angle"],
    ["Shaping", "OS-SE profile with auto coverage; no organic, petal, flute or crease shaping"],
    ["Objective", "min(Full score at dome Ø 25.4, at 28.1)"],
    ["Driver", "SB26ADC bare, pegged (Soma Sonus method)"],
  ],
  tags: { mounts: ["baffle"], shapes: ["rectangle", "superellipse", "oval"], fronts: ["flange"], drivers: ["SB26ADC"] },
  limitations: [
    "The dome is modelled as a rigid radiating cap of the given diameter; the real dome and surround shape are not measured yet.",
    "Robustness covers the dome size only, not the dome height or recess.",
    "Solved with horn-bem (collocation Burton–Miller, f32); finalists are checked on a ×0.75 finer mesh, not with a second solver.",
  ],
};
