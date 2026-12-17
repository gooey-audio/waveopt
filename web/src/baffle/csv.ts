import { ANGLES, type Response } from "./acoustics";
import type { Setup } from "./model";

// Coherent tests retain the original phase columns. Stereo exports both
// power-weighted complex fields separately, since total RMS has no phase.
export function responseCsv(s: Setup, rows: Response[], model: "bem" | "estimate") {
  const stereo = s.signal === "stereo";
  const drivers = s.design.drivers;
  const names = drivers.map((_, i) => "D" + (i + 1));
  const phasors = (suffix: string) => ["sum", ...names].flatMap(name =>
    [name + suffix + "_real_pa", name + suffix + "_imag_pa"]);
  const columns = stereo ? [...phasors("_mid"), ...phasors("_side"), "lr_correlation"] : phasors("");
  const header = ["model", "plane", "frequency_hz", "distance_m", "signal", "angle_deg", "level_db_spl", "loss_db",
    ...columns, ...names.flatMap(n => [n + "_mid_pct", n + "_side_pct"])];
  const gains = drivers.flatMap(d => [d.mid, d.side]);
  const lines = rows.map((r, i) => [model, s.plane, s.frequency, s.distance, s.signal, ANGLES[i],
    r.loss === null ? "" : r.spl, r.loss ?? "", ...r.pressure, ...r.parts.flat(),
    ...(r.side ? [...r.side.pressure, ...r.side.parts.flat(), s.correlation] : []), ...gains].join(","));
  return [header.join(","), ...lines, ""].join("\n");
}
