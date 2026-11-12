// Display units: imperial (inches, ft³, in², ft) or metric. View-only; kept in
// localStorage. Designs, exports and every API stay in mm / L / cm² / m: values
// convert here, at the edge of the UI.

export type Units = "in" | "mm";

const KEY = "waveopt.units";
const listeners: (() => void)[] = [];
let current: Units = load();

function load(): Units {
  try {
    return localStorage.getItem(KEY) === "mm" ? "mm" : "in";
  } catch {
    return "in";
  }
}

export function getUnits(): Units {
  return current;
}

export function setUnits(u: Units) {
  if (u === current) return;
  current = u;
  try {
    localStorage.setItem(KEY, u);
  } catch {
    /* storage disabled */
  }
  for (const cb of listeners) cb();
}

/** Called after the units change. */
export function onUnitsChange(cb: () => void) {
  listeners.push(cb);
}

/** Metric unit → imperial unit, the metric size of one imperial unit, and the extra decimals it needs. */
const IMPERIAL: Record<string, { unit: string; k: number; extra: number }> = {
  mm: { unit: "in", k: 25.4, extra: 2 },
  L: { unit: "ft³", k: 28.316847, extra: 1 },
  "cm²": { unit: "in²", k: 6.4516, extra: 1 },
  m: { unit: "ft", k: 0.3048, extra: 0 },
  "cm³/mm": { unit: "in³/in", k: 1 / 1.55, extra: 0 },
};

const conv = (u: string) => (current === "in" ? IMPERIAL[u] : undefined);

/** The unit shown for a metric unit (unchanged when it has no imperial counterpart). */
export function unitLabel(u: string): string {
  return conv(u)?.unit ?? u;
}

export function toDisp(v: number, u: string): number {
  const c = conv(u);
  return c ? v / c.k : v;
}

export function fromDisp(v: number, u: string): number {
  const c = conv(u);
  return c ? +(v * c.k).toFixed(6) : v;
}

/** Decimals for a value shown with `digits` decimals in metric. */
export function dispDigits(u: string, digits: number): number {
  const c = conv(u);
  return c ? Math.min(3, digits + c.extra) : digits;
}

/** "12.3 unit" in the display units; `digits` is the metric precision. */
export function fmtQty(v: number | null | undefined, u: string, digits = 0, sep = " "): string {
  if (v == null || !Number.isFinite(v)) return "–";
  return `${toDisp(v, u).toFixed(dispDigits(u, digits))}${sep}${unitLabel(u)}`;
}

export const fmtLen = (mm: number | null | undefined, digits = 0) => fmtQty(mm, "mm", digits);
export const fmtVol = (litres: number | null | undefined, digits = 1) => fmtQty(litres, "L", digits);
export const fmtArea = (cm2: number | null | undefined, digits = 0) => fmtQty(cm2, "cm²", digits);
export const fmtDist = (m: number | null | undefined, digits = 2) => fmtQty(m, "m", digits);

/** "w × h × d mm" (or in). */
export function fmtSize(mm: number[] | undefined, digits = 0, sep = " × "): string {
  if (!mm) return "–";
  return `${mm.map((v) => toDisp(v, "mm").toFixed(dispDigits("mm", digits))).join(sep)} ${unitLabel("mm")}`;
}

const NICE = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1];

/** Slider bounds and step in the display units. */
export function dispRange(f: { min: number; max: number; step: number; unit?: string }): { min: number; max: number; step: number; unit: string } {
  const u = f.unit ?? "";
  const c = conv(u);
  if (!c) return { min: f.min, max: f.max, step: f.step, unit: u };
  const raw = f.step / c.k;
  const step = [...NICE].reverse().find((s) => s <= raw * 1.0001) ?? NICE[0];
  const round = (v: number) => +v.toFixed(6);
  let min = round(Math.floor(f.min / c.k / step) * step);
  if (min <= 0 && f.min > 0) min = step;
  const max = round(Math.ceil(f.max / c.k / step) * step);
  return { min, max, step, unit: c.unit };
}
