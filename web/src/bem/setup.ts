// What the waveguide BEM solve is set up with, as label/value rows for the
// Sim mesh view: boundary, mesh, source, observation points and solver.
// Pure (no wasm, no DOM): fed by horn-wasm `bem_mesh` info and the design.

import { fmtHz } from "../charts";
import { ARC_DISTANCE_M, C_SOUND, PRECISION, SOURCE_TAG, SOURCE_VELOCITY, TIERS, arcAngles, meshResolution, type PolarOrigin } from "./pipeline";
import { RHO_C } from "./metrics";
import { fmtArea, fmtDist, fmtLen, fmtSize } from "../units";

/** Mesh metadata shared by horn-wasm and server-prepared reference bodies (mm). */
export interface BemMeshInfo {
  summary: { symmetry: "off" | "x" | "xy"; triangles: number; mount?: string; vertices: number; source_triangles: number; max_edge_mm_by_tag: Record<string, number> };
  depth: number;
  throat_radius: number;
  source_radius?: number;
  /** Source marked by hand on an imported mesh. */
  source?: { patches: { kind: "hole" | "surface" }[]; area_mm2: number };
  sizing: { uniform_edge: number; far_edge: number } | { throat: number; mouth: number; baffle: number; rear: number; lens?: number };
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

/** Current waveguide excitation. Mesh dimensions and the solver's drive
 * constants are the source of truth until per-model excitation is supported. */
export function driverSettings(design: { print?: { driver?: { kind?: string } } }, info: BemMeshInfo): SetupRow[] {
  const dome = design.print?.driver?.kind === "dome_tweeter";
  const radius = info.source_radius ?? info.throat_radius;
  const marked = (["hole", "surface"] as const).flatMap((k) => {
    const n = info.source?.patches.filter((p) => p.kind === k).length ?? 0;
    return n ? [`${n} ${k}${n > 1 ? "s" : ""}`] : [];
  });
  return [
    ["Source", marked.length ? `Marked on the mesh · ${marked.join(" + ")}` : dome ? "Recessed dome" : "Flat piston"],
    ["Driven surface", `Tag ${SOURCE_TAG} · ${info.summary.source_triangles} triangles`, "Source triangles on the solver mesh, before reflection."],
    [marked.length ? "Equivalent diameter" : "Diameter", mm(2 * radius)],
    ["Effective area", fmtArea(Math.PI * (radius / 10) ** 2, 2), "Piston or dome base area used for impedance normalization."],
    ["Normal velocity", `${SOURCE_VELOCITY} m/s`, "Uniform across the source at every frequency."],
    ["Phase", "0° · in phase"],
  ];
}

export function bemSetup(design: any, info: BemMeshInfo, tier: string, scale = 1, origin: PolarOrigin = "mouth"): SetupSection[] {
  const t = TIERS[tier] ?? TIERS.quick;
  const s = info.summary;
  const free = design.mount?.mode === "free";
  const m = design.mount ?? {};
  const boundary: SetupRow[] = design.reference
    ? [["Body", design.name ?? design.reference], ["Mounting", s.mount === "baffle" ? "In a box baffle" : "Part alone (free)"]]
    : free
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
    "uniform_edge" in info.sizing
      ? ["Target edge", `body ${mm(info.sizing.uniform_edge)} · exterior ${mm(info.sizing.far_edge)}`]
      : ["Target edge", `throat ${mm(info.sizing.throat)} · mouth ${mm(info.sizing.mouth)} · baffle ${mm(info.sizing.baffle)} · rear ${mm(info.sizing.rear)}${design.lens?.enabled && info.sizing.lens ? ` · lens ${mm(info.sizing.lens)}` : ""}`, "Requested element sizes along the body; actual longest edges are below."],
    ["Symmetry", `${model} (${planes})`, "Mirror images stand in for the missing parts, so the solve is cheaper."],
    ...definedCoverage(design),
    ["Triangles", `${s.triangles.toLocaleString()} (= unknowns) · ${s.source_triangles} on the source`],
    ...res.tags.map((r: any): SetupRow => [
      `Longest edge · ${r.name}`,
      `${mm(r.max_edge_mm)} → 6/λ up to ${fmtHz(r.guideline_frequency_hz)} Hz${r.underresolved ? " ⚠" : ""}`,
      "Conservative 6 elements per wavelength guideline, not a validated accuracy limit.",
    ]),
  ];

  const ang = arcAngles(t.step);
  const obs: SetupRow[] = [
    ["Reference", origin === "throat" ? "Throat-plane centre (z = 0)" : `Mouth-plane centre (z = ${mm(info.depth)} from the throat)`, "Angles are measured about this point; 0° is on the horn axis."],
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
    { title: "Observation (\"mics\")", rows: obs },
    { title: "Solver", rows: solver },
  ];
}
