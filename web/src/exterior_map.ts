import { root } from "./exterior_dom";
// Each column is a real solve. The dense notch sweep and sparse LF screen
// share one axis without interpolating into the gaps.
const $ = (id: string) => root.getElementById(id)!;
const palette = ["#10152b", "#293775", "#106e93", "#17a697", "#a8ce62", "#ffce56", "#fff6d0"];
const signed = ["#417de4", "#44bed8", "#202633", "#ef995a", "#ffe399"];
const cyclic = ["#d37496", "#a480db", "#5392e5", "#4dbb98", "#e3cf6b", "#e29555", "#d37496"];

export function mapScale(metric: number, peak: number) {
  if (metric === 2) return { min: -180, max: 180, colors: cyclic, unit: "°" };
  if (metric === 1 || metric === 3) return { min: -24, max: 24, colors: signed, unit: " dB" };
  const max = Math.ceil(peak / 5) * 5;
  return { min: max - 50, max, colors: palette, unit: " dB re 1 Pa" };
}

function ticks(host: HTMLElement, labels: string[], vertical = false) {
  host.replaceChildren();
  labels.forEach((label, i) => {
    if (!label) return;
    const tick = document.createElement("span");
    tick.textContent = label;
    tick.style[vertical ? "top" : "left"] = ((i + 0.5) * 100) / labels.length + "%";
    host.append(tick);
  });
}

export function coverageMap(columns: number[][], hz: number[], selected: number, metric: number, windowAngle: number) {
  const range = ($("map-range") as HTMLSelectElement).value;
  const half = range === "window" ? windowAngle : Number(range);
  const height = 2 * half + 1;
  const canvas = $("coverage-map") as HTMLCanvasElement;
  canvas.width = hz.length;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  const { min, max, colors, unit } = mapScale(metric, Math.max(...columns.map((c) => Math.max(...c))));
  const scale = $("map-scale") as HTMLCanvasElement;
  const legend = scale.getContext("2d")!;
  const gradient = legend.createLinearGradient(0, 0, scale.width, 0);
  colors.forEach((color, i) => gradient.addColorStop(i / (colors.length - 1), color));
  legend.fillStyle = gradient;
  legend.fillRect(0, 0, scale.width, 1);
  const lut = legend.getImageData(0, 0, scale.width, 1).data;
  const pixels = ctx.createImageData(canvas.width, height);
  columns.forEach((column, x) => {
    for (let y = 0; y < height; y++) {
      const u = (column[180 + half - y] - min) / (max - min);
      const offset = Math.round(Math.min(1, Math.max(0, u)) * (scale.width - 1)) * 4;
      pixels.data.set(lut.subarray(offset, offset + 4), (y * hz.length + x) * 4);
    }
  });
  ctx.putImageData(pixels, 0, 0);
  $("map-low").textContent = "≤ " + min;
  $("map-high").textContent = (metric === 1 || metric === 3 ? "≥ " : "") + max + unit;
  $("map-count").textContent = hz.length + (hz.length === 1 ? " frequency" : " frequencies") + " · Hz";
  ticks(
    $("map-y"),
    Array.from({ length: height }, (_, i) => (i % (half / 3) === 0 ? half - i + "°" : "")),
    true,
  );
  const stride = Math.max(1, Math.ceil(hz.length / Math.max(2, Math.floor(canvas.clientWidth / 58))));
  ticks(
    $("map-x"),
    hz.map((f, i) => (i % stride === 0 ? String(f) : "")),
  );
  $("map-selection").style.left = ((selected + 0.5) * 100) / hz.length + "%";
  const cursor = $("map-cursor");
  function inspect(x: number, angle: number) {
    $("map-readout").textContent = hz[x] + " Hz  ·  " + angle + "°  ·  " + columns[x][180 + angle].toFixed(2) + unit;
  }
  inspect(selected, 0);
  function position(e: MouseEvent) {
    const rect = canvas.getBoundingClientRect();
    const x = Math.min(hz.length - 1, Math.max(0, Math.floor(((e.clientX - rect.left) * hz.length) / rect.width)));
    const y = Math.min(height - 1, Math.max(0, Math.floor(((e.clientY - rect.top) * height) / rect.height)));
    cursor.hidden = false;
    cursor.style.left = ((x + 0.5) * 100) / hz.length + "%";
    cursor.style.top = ((y + 0.5) * 100) / height + "%";
    inspect(x, half - y);
    return x;
  }
  canvas.onpointermove = position;
  canvas.onpointerleave = () => {
    cursor.hidden = true;
    inspect(selected, 0);
  };
  canvas.onclick = (event) => {
    const freq = $("freq") as HTMLSelectElement;
    freq.selectedIndex = position(event);
    freq.dispatchEvent(new Event("change"));
    position(event);
  };
}
