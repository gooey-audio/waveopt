// What the waveguide BEM solve is set up with, as label/value rows for the
// Sim mesh view: boundary, mesh, source, observation points and solver.
// Pure (no wasm, no DOM): fed by horn-wasm `bem_mesh` info and the design.

import { fmtHz } from "../charts";
import { ARC_DISTANCE_M, C_SOUND, PLUG_TAG, PRECISION, SOURCE_TAG, SOURCE_VELOCITY, TIERS, arcAngles, meshResolution, tagName } from "./pipeline";
import { RHO_C } from "./metrics";
import { fmtArea, fmtDist, fmtLen, fmtSize } from "../units";

/** horn-wasm `bem_mesh` info (mm). */
export interface BemMeshInfo {
  summary: { symmetry: "off" | "x" | "xy"; triangles: number; vertices: number; source_triangles: number; max_edge_mm_by_tag: Record<string, number>; triangles_by_tag?: Record<string, number> };
  depth: number;
  throat_radius: number;
  source_radius: number;
  /** Driven area (mm²), less a phase plug's footprint. */
  source_area?: number;
  sizing: { throat: number; mouth: number; baffle: number; rear: number; lens?: number };
}

export type SetupRow = [label: string, value: string, hint?: string];
export interface SetupSection {
  title: string;
  rows: SetupRow[];
}

const mm = (x: number) => fmtLen(x, 1);

const MODEL: Record<string, [string, string]> = {
  off: ["Full model", "no mirror planes"],
  x: ["Half model", "mirror plane x = 0 (YZ)"],
  xy: ["Quarter model", "mirror planes x = 0 and y = 0"],
};

/** Defined-coverage (Keele) settings that break the top/bottom mirror. */
function definedCoverage(design: any): SetupRow[] {
  const p = design.profile ?? {};
  const manual = p.coverage_mode === "manual";
  const parts = [
    manual && p.v_skew_deg ? `V aim ${p.v_skew_deg > 0 ? "down" : "up"} ${Math.abs(p.v_skew_deg)}°` : "",
    manual && p.h_taper_deg ? `H taper ${p.h_taper_deg}° (bottom − top)` : "",
    design.rim?.offset_y ? `mouth ${mm(Math.abs(design.rim.offset_y))} ${design.rim.offset_y > 0 ? "above" : "below"} the axis` : "",
  ].filter(Boolean);
  return parts.length ? [["Defined coverage", parts.join(" · "), "Top and bottom of the horn differ, so only the x = 0 mirror applies."]] : [];
}

export function bemSetup(design: any, info: BemMeshInfo, tier: string, scale = 1): SetupSection[] {
  const t = TIERS[tier] ?? TIERS.quick;
  const s = info.summary;
  const free = design.mount?.mode === "free";
  const m = design.mount ?? {};
  const boundary: SetupRow[] = free
    ? [
        ["Mounting", "Part alone (free)", "The closed body is the printed part with the driver filling the rear bore; it radiates into full space (4π). Baffle settings do not apply."],
        ["Body", "Faceplate, outer wall and rear face of the printed part"],
      ]
    : [
        ["Mounting", "Flush in a closed box", "The waveguide sits in the front baffle of a rigid closed box; the box radiates into full space (4π)."],
        ["Baffle", fmtSize([m.baffle_width, m.baffle_height])],
        ["Box depth", mm(m.box_depth)],
        ["Edge radius", mm(m.edge_radius)],
        ["Axis above centre", mm(m.axis_offset_y)],
      ];
  if (design.lens?.enabled) {
    const l = design.lens;
    boundary.push([
      "Lens",
      `${l.plate_count} ${l.kind === "serpentine" ? "serpentine" : "slant"} plates, ${mm(l.thickness)} thick, ${mm(l.standoff)} in front of the mouth`,
      "Each plate is a separate closed thin slab (rigid). Plates touch nothing: no side cheeks, and a standoff to the mouth.",
    ]);
  }
  boundary.push(["Walls", "Rigid (∂p/∂n = 0) except the source"]);

  const [model, planes] = MODEL[s.symmetry] ?? MODEL.off;
  const res = meshResolution(s, Math.max(...t.freqs));
  const mesh: SetupRow[] = [
    ["Tier", scale === 1 ? t.label : `${t.label} · mesh × ${scale}`, scale === 1 ? undefined : "Target element sizes scaled from the tier's mesh."],
    ["Target edge", `throat ${mm(info.sizing.throat)} · mouth ${mm(info.sizing.mouth)} · baffle ${mm(info.sizing.baffle)} · rear ${mm(info.sizing.rear)}${design.lens?.enabled && info.sizing.lens ? ` · lens ${mm(info.sizing.lens)}` : ""}`, "Requested element sizes along the body; actual longest edges are below."],
    ["Symmetry", `${model} (${planes})`, "Mirror images stand in for the missing parts, so the solve is cheaper."],
    ...definedCoverage(design),
    ["Triangles", `${s.triangles.toLocaleString()} (= unknowns) · ${s.source_triangles} on the source${s.triangles_by_tag?.[PLUG_TAG] ? ` · ${s.triangles_by_tag[PLUG_TAG]} on the phase plug` : ""}`],
    ...res.tags.map((r: any): SetupRow => [
      `Longest edge · ${r.name}`,
      `${mm(r.max_edge_mm)} → 6/λ up to ${fmtHz(r.guideline_frequency_hz)} Hz${r.underresolved ? " ⚠" : ""}`,
      "Conservative 6 elements per wavelength guideline, not a validated accuracy limit.",
    ]),
  ];

  const dome = design.print?.driver?.kind === "dome_tweeter";
  const plug = design.phase_plug?.enabled ? design.phase_plug : null;
  const area = info.source_area != null ? info.source_area * 1e-6 : Math.PI * (info.source_radius / 1000) ** 2;
  const ring = plug ? ` around a Ø ${mm(plug.diameter)} phase plug` : "";
  const plugTris = s.triangles_by_tag?.[PLUG_TAG] ?? 0;
  const source: SetupRow[] = [
    [`Driven surface · ${tagName(SOURCE_TAG)}`, dome ? `Dome Ø ${mm(2 * info.source_radius)}, recessed in the throat${ring}` : `Flat piston Ø ${mm(2 * info.throat_radius)} at the throat (z = 0)${ring}`],
    ["Velocity", `${SOURCE_VELOCITY} m/s normal, in phase`],
    ["Driven area", fmtArea(area * 1e4, 2), "Normalises the throat impedance (ρc·S)."],
  ];
  if (plug) {
    source.push([
      `Phase plug · ${tagName(PLUG_TAG)}`,
      plugTris ? `Ø ${mm(plug.diameter)}, tip ${mm(plug.length)} in front of the throat · ${plugTris} rigid triangles in the solve` : "⚠ no plug triangles in this mesh",
      "Part of the closed body the solver sees, with ∂p/∂n = 0; it takes the centre of the source, which is the ring around it.",
    ]);
  }

  const ang = arcAngles(t.step);
  const obs: SetupRow[] = [
    ["Reference", `Mouth-plane centre (z = ${mm(info.depth)} from the throat)`, "Angles are measured about this point; 0° is on the horn axis."],
    ["Distance", fmtDist(ARC_DISTANCE_M), "Every point sits on a sphere of this radius; SPL is computed at this distance."],
    ["Horizontal arc", `XZ plane, ${ang[0]}° … ${ang[ang.length - 1]}° every ${t.step}°`],
    ["Vertical arc", `YZ plane, ${ang[0]}° … ${ang[ang.length - 1]}° every ${t.step}°`],
    ["Points", `${2 * ang.length} (${ang.length} per arc)`],
  ];

  const solver: SetupRow[] = [
    ["Method", "Burton–Miller BEM (horn-bem), constant pressure per triangle"],
    ["Frequencies", `${t.freqs.length} log-spaced, ${fmtHz(t.freqs[0])}–${fmtHz(t.freqs[t.freqs.length - 1])} Hz`],
    ["Medium", `c = ${C_SOUND} m/s · ρc = ${RHO_C.toFixed(1)} Pa·s/m`],
    ["Precision", PRECISION === "F32" ? "float32 matrix solve" : PRECISION],
  ];

  return [
    { title: "Boundary", rows: boundary },
    { title: "Mesh", rows: mesh },
    { title: "Source", rows: source },
    { title: "Observation (\"mics\")", rows: obs },
    { title: "Solver", rows: solver },
  ];
}
