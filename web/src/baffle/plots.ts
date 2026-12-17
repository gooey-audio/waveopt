import { fmtHz } from "../charts";
import { ANGLES, estimate, mapFraction, mapFrequency, paths, type Response } from "./acoustics";
import type { Setup } from "./model";

const stops = ["#132434", "#204e72", "#367fa3", "#65bec5", "#ffd281", "#ff855c"];
const palette = stops.map(color => [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16)));
const ticks = [-90, -60, -30, 0, 30, 60, 90];
export const degrees = (x: number) => (x > 0 ? "+" : "") + x.toFixed(0).replace("-", "−") + "°";

export function mapGrid(grid: HTMLElement, legend: HTMLElement) {
  legend.style.background = `linear-gradient(90deg, ${stops.join(",")})`;
  grid.innerHTML = [100, 250, 500, 1000, 2000, 4000].map(f =>
    `<div class="h" style="bottom:${100 * mapFraction(f)}%"><span>${fmtHz(f)}</span></div>`
  ).join("") + ticks.map(a =>
    `<div class="v" style="left:${100 * (a + 90) / 180}%"><span>${degrees(a)}</span></div>`
  ).join("");
}

// Each row is a separate coherent calculation. The colour represents loss
// against the same drivers, at the same observation point, aligned in phase.
export function paintMap(canvas: HTMLCanvasElement, s: Setup) {
  const ctx = canvas.getContext("2d")!;
  const image = ctx.createImageData(canvas.width, canvas.height);
  const rays = paths(s);
  for (let y = 0; y < canvas.height; y++) {
    const f = mapFrequency(1 - y / (canvas.height - 1));
    estimate(s, rays, f).forEach(({ loss }, x) => {
      const index = (y * canvas.width + x) * 4;
      const pos = Math.min(1, (loss ?? 0) / 30) * (palette.length - 1);
      const i = Math.min(palette.length - 2, Math.floor(pos));
      for (let j = 0; j < 3; j++) {
        image.data[index + j] = loss === null ? 33 : palette[i][j] + (pos - i) * (palette[i + 1][j] - palette[i][j]);
      }
      image.data[index + 3] = 255;
    });
  }
  ctx.putImageData(image, 0, 0);
}

const left = 34, right = 15;
export function chartAngle(svg: SVGSVGElement, clientX: number) {
  const box = svg.getBoundingClientRect();
  return Math.round(180 * (clientX - box.left - left) / (box.width - left - right)) - 90;
}

export function drawCurve(svg: SVGSVGElement, rows: Response[], ref: Response[] | undefined,
  metric: "loss" | "spl", angle: number, solved: boolean) {
  const w = svg.clientWidth, h = svg.clientHeight, top = 20, bottom = h - 22;
  if (!w || !h) return;
  const loss = metric === "loss";
  const peak = Math.max(-80, ...[...rows, ...(ref ?? [])].map(r => r.spl));
  const max = loss ? 0 : Math.ceil(peak / 10) * 10;
  const x = (a: number) => left + (w - left - right) * (a + 90) / 180;
  const y = (v: number) => top + Math.min(1, Math.max(0, (max - v) / 40)) * (bottom - top);
  const level = (r: Response) => loss ? -(r.loss ?? 0) : r.spl;
  const colour = solved ? "#52d7ac" : "#6ab3ff";
  let html = `<g font-size="11" fill="#a1a5aa"><text x="1" y="10">${loss ? "Cancellation loss · dB" : "dB SPL"}</text>`;
  for (let v = max; v >= max - 40; v -= 10) {
    html += `<path d="M${left} ${y(v)}H${w-right}" stroke="#373839"/>
      <text text-anchor="end" x="${left-7}" y="${y(v)+4}">${loss ? Math.abs(v) : v}</text>`;
  }
  for (const a of ticks) html += `<path d="M${x(a)} ${top}V${bottom}" stroke="${a ? "#313233" : "#54565a"}"/>
    <text text-anchor="middle" x="${x(a)}" y="${h-5}">${degrees(a)}</text>`;
  html += "</g>";
  const line = (series: Response[], color: string, dashed: boolean) => {
    if (!series.some(r => r.loss !== null)) return "";
    const path = series.map((r, i) => `${i ? "L" : "M"}${x(ANGLES[i]).toFixed(1)} ${y(level(r)).toFixed(2)}`).join("");
    return `<path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" ${dashed ? 'stroke-dasharray="5 4"' : ""}/>`;
  };
  if (ref) html += line(ref, "#f3ba79", true);
  html += line(rows, colour, false);
  const mic = rows[angle + 90];
  if (mic?.loss != null) {
    html += `<path d="M${x(angle)} ${top}V${bottom}" stroke="#fff9" stroke-dasharray="3 3"/>
      <circle cx="${x(angle)}" cy="${y(level(mic))}" r="4" fill="${colour}" stroke="#fff" stroke-width="1.5"/>`;
  } else html += `<text x="${w/2+9}" y="${h/2}" fill="#c5c6c7" text-anchor="middle">${rows.length ? "No active signal" : "Check layout"}</text>`;
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  svg.innerHTML = html;
}
