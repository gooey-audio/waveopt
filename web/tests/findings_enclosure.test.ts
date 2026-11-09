import { describe, expect, it } from "vitest";
import {
  boxSummary,
  budgetText,
  curve,
  cutListRows,
  kindOf,
  niceStep,
  objectiveLabel,
  scatterDomain,
  studioUrl,
  subscoreRows,
  targetText,
  tierLabel,
  xmaxUse,
  type Sweep,
} from "../src/findings_enclosure";

const decode = (url: string) => JSON.parse(decodeURIComponent(escape(atob(url.split("#d=")[1]))));

describe("findings: run kind and studio links", () => {
  it("treats anything but kind 'enclosure' as a waveguide", () => {
    expect(kindOf({ kind: "enclosure" })).toBe("enclosure");
    expect(kindOf({ kind: "waveguide" })).toBe("waveguide");
    expect(kindOf({})).toBe("waveguide");
    expect(kindOf(null)).toBe("waveguide");
  });

  it("opens each design in its own modeller and round-trips the design", () => {
    const wg = { rim: { shape: "oval", width: 300 }, depth: 120, name: "Ø test ü" };
    const box = { kind: "enclosure", box: { type: "vented", vb: 42.5 }, drivers: [{ x: 0, y: 175 }] };
    expect(studioUrl(wg)).toMatch(/^\/studio\?mode=waveguide#d=/);
    expect(studioUrl(box)).toMatch(/^\/studio\?mode=enclosure#d=/);
    expect(decode(studioUrl(wg))).toEqual(wg);
    expect(decode(studioUrl(box))).toEqual(box);
  });
});

describe("findings: enclosure formatting", () => {
  it("labels tiers, objectives and targets", () => {
    expect(tierLabel("lumped")).toBe("lumped screen");
    expect(tierLabel("lf-screen")).toBe("BEM lf-screen");
    expect(tierLabel("dry-run(lf-full)")).toBe("dry run (lumped for lf-full)");
    expect(tierLabel(undefined)).toBe("–");
    expect(objectiveLabel("target_error_db")).toBe("target error (dB RMS)");
    expect(objectiveLabel("max_spl_db")).toBe("max spl db");
    expect(targetText({ kind: "flat", band_hz: [30, 1500], f3_hz: 38, max_spl_db: 102 })).toBe("flat target over 30–1500 Hz · F3 38 Hz · 102 dB max SPL");
    expect(targetText({ kind: "tilt", tilt_db_oct: -0.5 })).toBe("tilted target (-0.5 dB/oct)");
    expect(targetText(null)).toBe("–");
  });

  it("writes the budget line from the published budget", () => {
    const b = { samples_per_family: 120, bem_per_family: 20, local_solves_per_run: 30, candidates: 6, max_per_family: 2, screen_tier: "lumped", bem_tier: "lf-screen", rescore_tier: "lf-full" };
    expect(budgetText(b)).toBe("120 samples per family (lumped screen) · top 20 per family at lf-screen · 30 local-search solves per run · finalists at lf-full · 6 candidates, ≤ 2 per family");
    expect(budgetText({})).toBe("");
  });

  it("summarises the box", () => {
    const vented = { box: { type: "vented", port: { count: 2, shape: { diameter: 70.4 }, position: "rear" } }, structure: { braces: [{}, {}] } };
    expect(boxSummary(vented)).toBe("vented · 2 × Ø70 mm rear ports · 2 braces");
    expect(boxSummary({ box: { type: "vented", port: { count: 1, shape: { diameter: 50 }, position: "front" } }, structure: { braces: [{}] } })).toBe("vented · 1 × Ø50 mm front port · 1 brace");
    expect(boxSummary({ box: { type: "closed" } })).toBe("closed · no braces");
  });

  it("turns score sets into weighted bars, heaviest first", () => {
    const rows = subscoreRows({ score: 70, subscores: { target_error: 0.5, ripple: 1, distortion: null }, weights: { target_error: 30, ripple: 15, distortion: 10 } });
    expect(rows.map((r) => r.key)).toEqual(["target_error", "ripple", "distortion"]);
    expect(rows[0]).toEqual({ key: "target_error", label: "Target error", weight: 30, frac: 0.5, points: 15 });
    expect(rows[1].points).toBe(15);
    expect(rows[2]).toMatchObject({ label: "Distortion", frac: null, points: null });
    expect(subscoreRows(undefined)).toEqual([]);
  });

  it("finds the worst excursion against Xmax, inside the band when one is given", () => {
    const sw: Sweep = {
      freqs: [20, 40, 80, 160],
      spl: [80, 90, 92, 92],
      excursion_mm: [[9, 4, 2, 1], [3, 7, 2, null]],
      xmax_mm: [6, 6],
      drive_v: 12,
    };
    expect(xmaxUse(sw)).toEqual({ driver: 0, peak_mm: 9, xmax_mm: 6, ratio: 1.5, hz: 20 });
    expect(xmaxUse(sw, [30, 1500])).toMatchObject({ driver: 1, peak_mm: 7, hz: 40 });
    expect(xmaxUse({ ...sw, xmax_mm: [0, 0] })).toBeNull();
    expect(xmaxUse(null)).toBeNull();
  });

  it("scales the scatter and its ticks", () => {
    expect(scatterDomain([0.5, 2.5], [54.2, 81])).toEqual({ x: [0, 2.6], y: [50, 100] });
    expect(scatterDomain([], [])).toEqual({ x: [0, 1], y: [0, 100] });
    expect(scatterDomain([1], [100])).toEqual({ x: [0, 1.04], y: [90, 100] });
    expect(niceStep(2.6, 6)).toBe(0.5);
    expect(niceStep(1.04, 6)).toBe(0.2);
    expect(niceStep(0, 6)).toBeCloseTo(0.2);
  });

  it("formats the cut list and curve points", () => {
    expect(cutListRows({ cut_list: [["side", 2, 825, 299.4, 18]], lowpass: [] })).toEqual([["side", "2", "825 × 299 × 18"]]);
    expect(cutListRows(undefined)).toEqual([]);
    const pts = curve([20, 40], [1, null]);
    expect(pts[0]).toEqual([20, 1]);
    expect(Number.isNaN(pts[1][1])).toBe(true);
    expect(curve([20], null)).toEqual([]);
  });
});
