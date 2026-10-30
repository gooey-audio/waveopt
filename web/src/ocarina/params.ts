// Parameter schema for ocarina mode (same Field/Group machinery as the
// waveguide panel). Hole rows are generated for the current hole count, so
// the panel is rebuilt when the count changes.

import { ocarina_layout_json } from "../pkg/horn_wasm.js";
import type { Design, Field, Group } from "../params";

const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const noteName = (m: number) => `${NOTE_NAMES[m % 12]}${Math.floor(m / 12) - 1}`;
/** Tonic choices: G3 (55) to C6 (84). */
const TONICS: [string, string][] = Array.from({ length: 30 }, (_, i) => {
  const n = noteName(55 + i);
  return [n, n];
});

/** Starting outlines (mm at scale 1, counter-clockwise, flat bottom edge on the bed). */
export const OUTLINES: Record<string, { label: string; outline: [number, number][]; x: number }> = {
  shield: { label: "Shield pendant", x: 0, outline: [[-26, -30], [26, -30], [33, -8], [30, 10], [7, 34], [-7, 34], [-30, 10], [-33, -8]] },
  wide: { label: "Wide pendant", x: 0, outline: [[-30, -34], [30, -34], [38, -8], [34, 12], [8, 38], [-8, 38], [-34, 12], [-38, -8]] },
  inline: { label: "Inline (long)", x: -43, outline: [[-58, -20], [52, -20], [64, -8], [64, 4], [-22, 18], [-36, 34], [-50, 34], [-64, 16], [-64, -12]] },
  hex: { label: "Hexagon", x: 0, outline: [[-18, -30], [18, -30], [36, 0], [18, 30], [6, 34], [-6, 34], [-18, 30], [-36, 0]] },
  drop: { label: "Teardrop", x: 0, outline: [[-14, -34], [14, -34], [30, -20], [34, 0], [22, 20], [6, 36], [-6, 36], [-22, 20], [-34, 0], [-30, -20]] },
};

function outlineKey(d: Design): string {
  const s = JSON.stringify(d.body?.outline);
  return Object.keys(OUTLINES).find((k) => JSON.stringify(OUTLINES[k].outline) === s) ?? "custom";
}

/** Re-place the holes for a new count or thumb split (keeps diameters). */
export function relayout(d: Design, n: number, thumbs: number) {
  const out = JSON.parse(ocarina_layout_json(JSON.stringify(d), Math.max(1, Math.min(12, n)), Math.max(0, Math.min(2, thumbs))));
  d.holes = out.holes;
}

const thumbsOf = (d: Design) => (d.holes ?? []).filter((h: any) => h.face === "back").length;

const range = (path: string, label: string, min: number, max: number, step: number, unit: string, hint: string, extra: Partial<Field> = {}): Field =>
  ({ kind: "range", path, label, min, max, step, unit, hint, ...extra }) as Field;

export function ocarinaGroups(d: Design): Group[] {
  const holeFields: Field[] = (d.holes ?? []).flatMap((h: any, i: number): Field[] => [
    range(`holes.${i}.diameter`, `${i + 1} ${h.finger || ""} ⌀`, 2, 14, 0.1, "mm", "Acoustic diameter of this hole (the tuner sets it; printed size adds the compensation)", { digits: 1 }),
    { kind: "select", path: `holes.${i}.face`, label: `${i + 1} face`, options: [["front", "Front"], ["back", "Back (thumb)"]], hint: "Face the hole is on" },
  ]);
  return [
    {
      id: "tuning",
      title: "Tuning",
      hint: "target scale and chart",
      open: true,
      fields: [
        { kind: "select", path: "tuning.tonic", label: "Lowest note", options: TONICS, hint: "All holes closed" },
        {
          kind: "select",
          path: "tuning.scale",
          label: "Scale",
          options: [
            ["major", "Major (Ionian)"],
            ["lydian", "Lydian"],
            ["mixolydian", "Mixolydian"],
            ["dorian", "Dorian"],
            ["natural_minor", "Natural minor (Aeolian)"],
            ["phrygian", "Phrygian"],
            ["locrian", "Locrian"],
            ["major_pentatonic", "Major pentatonic"],
            ["minor_pentatonic", "Minor pentatonic"],
            ["chromatic", "Chromatic"],
          ],
          hint: "Notes the fingerings should play, from the lowest note up. Modes start on the lowest note: C Lydian has F#, C Mixolydian has Bb. The English 4-hole chart changes with the mode.",
        },
        {
          kind: "select",
          path: "tuning.chart",
          label: "Fingering",
          options: [
            ["linear", "One hole per note"],
            ["english4", "English 4-hole"],
          ],
          hint: "One hole per note opens holes in order (N holes → N+1 notes). English 4-hole: combinations of 4 sized holes give an octave.",
        },
        range("tuning.note_count", "Notes", 0, 13, 1, "", "How many notes of the chart to tune (0 = all)", { int: true }),
        range("tuning.a4", "A4", 415, 466, 1, "Hz", "Reference pitch"),
        range("tuning.temperature_c", "Air temp", 15, 37, 0.5, "°C", "Air inside while playing: breath warms it, which raises the pitch about 3 cents per °C"),
        range("tuning.d_min", "Hole min", 2, 6, 0.1, "mm", "Smallest hole the tuner may use"),
        range("tuning.d_max", "Hole max", 5, 16, 0.1, "mm", "Largest hole (a fingertip covers about 11 mm)"),
        {
          kind: "select",
          path: "tuning.vary",
          label: "Tune by",
          options: [
            ["scale", "Body size"],
            ["thickness", "Thickness"],
          ],
          hint: "What Auto-tune changes to set the lowest note (the cavity volume)",
        },
      ],
    },
    {
      id: "body",
      title: "Body",
      hint: "drag corners in the sketch",
      open: true,
      fields: [
        {
          kind: "select",
          path: "body.outline",
          label: "Outline",
          options: [...Object.entries(OUTLINES).map(([k, v]) => [k, v.label] as [string, string]), ["custom", "Custom (edited)"]],
          hint: "Starting shape; drag the corners in the sketch below to edit it",
          get: outlineKey,
          set: (dd: Design, v: string) => {
            const o = OUTLINES[v];
            if (!o) return;
            dd.body.outline = structuredClone(o.outline);
            dd.voicing.x = o.x;
            relayout(dd, dd.holes.length, thumbsOf(dd));
          },
        } as Field,
        range("body.scale", "Size", 0.4, 2.5, 0.005, "×", "Scales the outline and hole positions; the cavity volume sets the lowest note", { digits: 3 }),
        range("body.thickness", "Thickness", 10, 60, 0.5, "mm", "Outside thickness"),
        range("body.wall", "Wall", 1.2, 5, 0.1, "mm", "Shell wall. Thicker walls make longer hole necks (smaller holes for the same note) and print airtight more easily"),
        range("body.corner_radius", "Corner radius", 0, 20, 0.5, "mm", "Fillet on the outline corners"),
      ],
    },
    {
      id: "holes",
      title: "Holes",
      hint: "count, thumbs, sizes",
      open: true,
      fields: [
        range("holes.length", "Count", 1, 12, 1, "", "Finger holes; changing the count re-places them", {
          int: true,
          get: (dd: Design) => dd.holes?.length ?? 0,
          set: (dd: Design, v: number) => relayout(dd, v, Math.min(thumbsOf(dd), v)),
        } as Partial<Field>),
        range("holes.thumbs", "Thumb holes", 0, 2, 1, "", "How many of the holes go on the back", {
          int: true,
          get: thumbsOf,
          set: (dd: Design, v: number) => relayout(dd, dd.holes.length, v),
        } as Partial<Field>),
        ...holeFields,
      ],
    },
    {
      id: "voicing",
      title: "Voicing",
      hint: "windway, window, labium",
      fields: [
        range("voicing.x", "Mouthpiece x", -80, 80, 0.5, "mm", "Mouthpiece position along the top (outline units)"),
        range("voicing.windway_width", "Windway width", 5, 16, 0.1, "mm", "Width of the air duct and the window"),
        range("voicing.windway_height", "Windway height", 0.8, 2.2, 0.05, "mm", "Duct height: smaller is quieter and needs less air, but may print shut"),
        range("voicing.window_length", "Window length", 3, 10, 0.1, "mm", "Jet length from windway exit to labium edge; longer suits lower, louder instruments"),
        {
          kind: "select",
          path: "voicing.window_face",
          label: "Window face",
          options: [
            ["front", "Front"],
            ["back", "Back"],
          ],
          hint: "Face with the window and labium",
        },
        range("voicing.labium_angle_deg", "Labium angle", 10, 40, 1, "°", "Bevel of the ramp up to the edge"),
        range("voicing.edge_thickness", "Edge flat", 0.2, 1.2, 0.05, "mm", "Flat at the labium tip; keep at least one 0.4 mm line"),
        range("voicing.edge_offset", "Jet offset", -0.6, 0.6, 0.05, "mm", "Jet centre above (+) or below the labium tip"),
        range("voicing.mouthpiece_length", "Mouthpiece length", 10, 40, 0.5, "mm", "How far the mouthpiece sticks out"),
        range("voicing.mouthpiece_width", "Mouthpiece width", 10, 30, 0.5, "mm", "Mouthpiece width"),
        range("voicing.mouthpiece_height", "Mouthpiece height", 5, 16, 0.5, "mm", "Mouthpiece thickness, measured in from the window face"),
      ],
    },
    {
      id: "print",
      title: "Print",
      hint: "Bambu A1, PLA",
      fields: [
        {
          kind: "select",
          path: "print.orientation",
          label: "Orientation",
          options: [
            ["edge", "On edge (mouthpiece up)"],
            ["flat", "Flat"],
          ],
          hint: "On edge: vertical windway, crisp labium edge, no supports. Flat needs supports inside.",
        },
        range("print.hole_compensation", "Hole compensation", 0, 0.8, 0.05, "mm", "Added to every printed hole; FDM holes come out small"),
        range("print.chamfer", "Hole chamfer", 0, 1.5, 0.1, "mm", "Outer chamfer so fingertips seal"),
      ],
    },
    {
      id: "model",
      title: "Model",
      hint: "calibrated coefficients",
      fields: [
        range("model.alpha_in", "End corr. in", 0.3, 1.5, 0.01, "× r", "Inner end correction of a finger hole"),
        range("model.alpha_out", "End corr. out", 0.3, 1.5, 0.01, "× r", "Outer end correction of a finger hole"),
        range("model.beta_window", "Window corr.", 0.3, 3, 0.01, "× √A", "Window end correction (fitted by BEM verify)"),
        range("model.kappa", "Corr. scale", 0.3, 3, 0.01, "×", "Scales all end corrections (fitted by calibration)"),
        range("model.volume_scale", "Volume scale", 0.8, 1.2, 0.001, "×", "Effective cavity volume factor"),
        range("model.d_bias", "Print hole bias", -1.5, 1.5, 0.01, "mm", "How much bigger printed holes play than their nominal size (fitted from a test print)"),
        range("model.cents_offset", "Jet offset", -200, 200, 1, "c", "Played pitch above the passive resonance (fitted from a test print)"),
        { kind: "toggle", path: "calibration.use_bem_offsets", label: "BEM note offsets", hint: "Apply per-note corrections from the last BEM verify" },
      ],
    },
  ];
}
