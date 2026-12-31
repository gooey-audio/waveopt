import { root } from "./exterior_dom";
import { coverageMap } from "./exterior_map";
import { db, mix, stereoPower, velocity, windowStats, type Row, type Program, type Source } from "./exterior_mix";

const $ = (id: string) => root.getElementById(id)!;
const selector = (id: string) => ($(id) as HTMLSelectElement).selectedIndex;
const lineColors = ["#64baff", "#efaa56", "#8bdfb6"];

export function chart(
  host: HTMLElement,
  x: number[],
  series: number[][],
  names: string[],
  unit: string,
  shade = 0,
  readout = "readout",
) {
  const w = 740,
    h = 210,
    left = 56,
    right = w - 19;
  const low = Math.floor(Math.min(...series.flat()) / 5) * 5;
  const high = Math.max(low + 5, Math.ceil(Math.max(...series.flat()) / 5) * 5);
  const xx = (v: number) => left + ((v - x[0]) / (x.at(-1)! - x[0] || 1)) * (right - left);
  const yy = (v: number) => h - 30 - ((v - low) / (high - low)) * (h - 64);
  let svg = "";
  if (shade) svg += `<rect x="${xx(-shade)}" width="${xx(shade) - xx(-shade)}" y="34" height="${h - 64}" fill="#3987e515"/>`;
  for (let j = 0; j <= 4; j++) {
    const y = low + ((high - low) * j) / 4;
    svg += `<path d="M${left},${yy(y)}H${right}" stroke="#474747"/><text x="48" y="${yy(y) + 4}" text-anchor="end">${+y.toFixed(2)}</text>`;
  }
  const ticks = shade
    ? [-180, -135, -90, -45, 0, 45, 90, 135, 180]
    : Array.from(
        new Set(
          Array.from(
            { length: Math.min(6, x.length) },
            (_, i) => x[Math.round((i * (x.length - 1)) / Math.max(1, Math.min(5, x.length - 1)))],
          ),
        ),
      );
  let previous = -Infinity;
  for (const v of ticks) {
    if (xx(v) - previous < 53) continue;
    previous = xx(v);
    svg += `<text x="${xx(v)}" y="${h - 9}" text-anchor="middle">${v}${shade ? "°" : ""}</text>`;
  }
  series.forEach((data, i) => {
    const points = data.map((y, j) => xx(x[j]) + "," + yy(y)).join(" ");
    svg += `<text fill="${lineColors[i]}" x="${left + i * 175}" y="16">${names[i]}</text><polyline fill="none" stroke-width="2" stroke="${lineColors[i]}" points="${points}"/>`;
    if (data.length === 1) svg += `<circle cx="${left}" cy="${yy(data[0])}" r="4" fill="${lineColors[i]}"/>`;
  });
  host.innerHTML = `<svg viewBox="0 0 ${w} ${h}" fill="#b8bcc4">${svg}<path id="cursor-${host.id}" stroke="#aaa" stroke-dasharray="3 3"/></svg>`;
  host.onpointermove = (e) => {
    const pixel = ((e.clientX - host.getBoundingClientRect().left) / host.clientWidth) * w;
    const j = x.reduce((best, v, i) => (Math.abs(xx(v) - pixel) < Math.abs(xx(x[best]) - pixel) ? i : best), 0);
    $("cursor-" + host.id).setAttribute("d", `M${xx(x[j])},34V${h - 30}`);
    $(readout).textContent = x[j] + (shade ? "°" : " Hz") + " · " + series.map((a) => a[j].toFixed(2)).join(" / ") + " " + unit;
  };
}

export function plot(rows: Row[], sources: Source[], drives: Program) {
  $("empty").hidden = !!rows.length;
  $("results").hidden = !rows.length;
  if (!rows.length) return;
  const distance = selector("distance"),
    plane = selector("plane"),
    metric = selector("metric");
  $("pair").hidden = metric < 3;
  $("cross").hidden = metric !== 5;
  const coherence = Math.min(1, Math.max(0, Number(($("coherence") as HTMLInputElement).value)));
  const phase = (Number(($("crossphase") as HTMLInputElement).value) * Math.PI) / 180;
  const selected = rows[selector("freq")];
  const left = selector("left"),
    right = selector("right");
  const width = plane ? 30 : 45;
  const angles = Array.from({ length: 361 }, (_, i) => i - 180);
  $("readout").textContent = "";
  const summary = rows.map((row) => {
    const columns = row.pressure_pa_per_m_s.map((c) => c[distance][plane]);
    const field = mix(
      columns,
      sources.map((s) => velocity(drives[s.id], row.hz)),
    );
    const level = field.map((p) => db(Math.hypot(...p)));
    const stats = windowStats(level, width);
    const l = columns[left],
      r = columns[right];
    const values = [
      () => level,
      () => level.map((y) => y - stats.centre),
      () => field.map(([a, b]) => (Math.atan2(b, a) * 180) / Math.PI),
      () => l.map((p, i) => db(Math.hypot(...p)) - db(Math.hypot(...r[i]))),
      () => l.map((p, i) => db(Math.sqrt(stereoPower(p, r[i], [0, 0])))),
      () => l.map((p, i) => db(Math.sqrt(stereoPower(p, r[i], [coherence * Math.cos(phase), coherence * Math.sin(phase)])))),
    ][metric]();
    if (row === selected) {
      chart($("polar"), angles, [values], [metric >= 3 ? "Unit source pair" : "Current mix"], metric === 2 ? "°" : "dB", width);
      $("stats").textContent =
        `Current mix · ±${width}°   |   Centre ${stats.centre.toFixed(2)} dB re 1 Pa   ·   Peak +${stats.peak.toFixed(2)} dB   ·   Dip ${stats.dip.toFixed(2)} dB at ${stats.angle}°   ·   Span ${stats.span.toFixed(2)} dB`;
      $("limits").textContent =
        `Unresolved · ${row.elements_per_wavelength.toFixed(2)} elements per wavelength at longest edge (start at 6). Worst mutual reciprocity error ${(100 * Math.max(...row.reciprocity_relative.flat())).toFixed(1)}%. ${row.direct_error != null ? "Direct check " + row.direct_error.toExponential(2) + "." : ""} No convergence claim.`;
    }
    return { ...stats, values, edge: level[180 + width] };
  });
  coverageMap(
    summary.map((s) => s.values),
    rows.map((r) => r.hz),
    selector("freq"),
    metric,
    width,
  );
  chart(
    $("absolute"),
    rows.map((r) => r.hz),
    [summary.map((s) => s.centre), summary.map((s) => s.edge), summary.map((s) => s.centre + s.dip)],
    ["Centre", "+" + width + "°", "Window minimum"],
    "dB",
  );
  chart(
    $("window"),
    rows.map((r) => r.hz),
    [summary.map((s) => s.peak), summary.map((s) => s.dip), summary.map((s) => s.span)],
    ["Peak vs axis · dB", "Dip vs axis · dB", "Span · dB"],
    "dB",
  );
}
