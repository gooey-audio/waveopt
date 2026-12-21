// 2D views with draggable handles: side profile (H up, V down), front view
// (rim, plate, sections) and the coverage-angle curve with crease handles.

import type { Design } from "./params";
import { getUnits, toDisp, unitLabel } from "./units";

const NS = "http://www.w3.org/2000/svg";
const C1 = "#3987e5", C2 = "#d95926", C3 = "#199e70";
const GRID = "#2c2c2a", MUTED = "#898781", INK2 = "#c3c2b7";
const LENS = "#b08d57";

export interface ProfileData {
  h: [number, number][];
  v: [number, number][];
  d: [number, number][];
  rim: [number, number][];
  plate: [number, number][];
  /** Rolled-lip side sections (z, r) at θ = 0 and 90°; empty for a flange. */
  lip_h?: [number, number][];
  lip_v?: [number, number][];
  /** Lower meridians (θ = −90°, −45°) and lip section: differ from `v`/`d`
   *  on a defined-coverage (skewed, tapered or offset-mouth) horn. */
  v_down?: [number, number][];
  d_down?: [number, number][];
  lip_v_down?: [number, number][];
  /** Mouth centre above the throat axis (mm). */
  rim_offset_y?: number;
  sections: [number, number][][];
  coverage: [number, number][];
  depth: number;
  throat_radius: number;
  /** Lens plan: rear plane and front edge (x, z) for x >= 0 (horn-wasm `lens::profile`). */
  lens?: { z_back: number; plan: [number, number][]; thickness: number } | null;
}

type Change = (path: string, value: number, final: boolean) => void;

function el<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>, parent?: Element) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  parent?.appendChild(e);
  return e;
}

function label(parent: Element, x: number, y: number, s: string, anchor = "start", fill = MUTED) {
  const t = el("text", { x, y, fill, "font-size": 11, "text-anchor": anchor }, parent);
  t.textContent = s;
  return t;
}

function poly(pts: [number, number][], map: (p: [number, number]) => [number, number]) {
  return pts.map((p, i) => `${i ? "L" : "M"}${map(p).map((v) => v.toFixed(1)).join(",")}`).join("");
}

interface HandleSpec {
  x: number;
  y: number;
  color: string;
  title: string;
  onDrag: (dx: number, dy: number, final: boolean) => void;
}

function handle(svg: SVGSVGElement, spec: HandleSpec) {
  const g = el("g", { class: "handle", tabindex: 0 }, svg);
  el("circle", { cx: spec.x, cy: spec.y, r: 12, fill: "transparent" }, g);
  el("circle", { cx: spec.x, cy: spec.y, r: 5.5, fill: spec.color, stroke: "#1a1a19", "stroke-width": 2 }, g);
  const t = el("title", {}, g);
  t.textContent = spec.title;
  let start: { x: number; y: number } | null = null;
  const scale = () => {
    const r = svg.getBoundingClientRect();
    const vb = svg.viewBox.baseVal;
    return { sx: vb.width / r.width, sy: vb.height / r.height };
  };
  g.addEventListener("pointerdown", (ev) => {
    start = { x: ev.clientX, y: ev.clientY };
    g.setPointerCapture(ev.pointerId);
    ev.preventDefault();
  });
  g.addEventListener("pointermove", (ev) => {
    if (!start) return;
    const s = scale();
    spec.onDrag((ev.clientX - start.x) * s.sx, (ev.clientY - start.y) * s.sy, false);
  });
  const end = (ev: PointerEvent) => {
    if (!start) return;
    const s = scale();
    spec.onDrag((ev.clientX - start.x) * s.sx, (ev.clientY - start.y) * s.sy, true);
    start = null;
  };
  g.addEventListener("pointerup", end);
  g.addEventListener("pointercancel", end);
  g.addEventListener("keydown", (ev) => {
    const step = ev.shiftKey ? 10 : 2;
    const k: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (k[ev.key]) {
      spec.onDrag(k[ev.key][0], k[ev.key][1], true);
      ev.preventDefault();
    }
  });
}

export class ProfileEditor {
  private side = document.createElement("div");
  private front = document.createElement("div");
  private cov = document.createElement("div");
  private dragging = false;

  constructor(host: HTMLElement, private onChange: Change) {
    host.replaceChildren(this.side, this.front, this.cov);
  }

  /** Re-attach the three panels (after the host was used for a message). */
  remount(host: HTMLElement) {
    host.replaceChildren(this.side, this.front, this.cov);
  }

  isDragging() {
    return this.dragging;
  }

  render(d: Design, p: ProfileData) {
    this.renderSide(d, p);
    this.renderFront(d, p);
    this.renderCoverage(d, p);
  }

  private svgFor(host: HTMLElement, title: string): [SVGSVGElement, number, number] {
    host.replaceChildren();
    const W = host.clientWidth || 400, H = host.clientHeight || 240;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }) as SVGSVGElement;
    host.appendChild(svg);
    const t = document.createElement("div");
    t.className = "ptitle";
    const short = title.split(" · ")[0];
    t.textContent = W < 210 ? short : title.replace(/ · drag .+$/, "");
    t.title = title;
    host.appendChild(t);
    return [svg, W, H];
  }

  private drag(path: string, base: number, toValue: (dx: number, dy: number) => number) {
    return (dx: number, dy: number, final: boolean) => {
      this.dragging = !final;
      const v = toValue(dx, dy);
      if (Number.isFinite(v)) this.onChange(path, v, final);
      void base;
    };
  }

  private renderSide(d: Design, p: ProfileData) {
    // The lower half shows the downward meridians. On a defined-coverage
    // horn they differ from the upward ones, which are then dashed on top.
    const vDown = p.v_down ?? p.v, dDown = p.d_down ?? p.d;
    const lipH = p.lip_h ?? [], lipV = p.lip_v_down ?? p.lip_v ?? [];
    const asym = vDown.some((q, i) => Math.abs(q[1] - (p.v[i]?.[1] ?? q[1])) > 0.05);
    const [svg, W, H] = this.svgFor(this.side, asym ? "Side profile · H & V up (dashed) above, V down below · drag the dots" : "Side profile · H up, V down · drag the dots");
    // Lens plan in the H half: rear plane, then the front edge back to the axis.
    const lens: [number, number][] = p.lens
      ? [[p.lens.z_back, 0], ...p.lens.plan.map(([x]) => [p.lens!.z_back, x] as [number, number]).slice(-1), ...p.lens.plan.map(([x, z]) => [z, x] as [number, number]).reverse()]
      : [];
    const maxR = Math.max(...p.rim.map((q) => Math.hypot(q[0], q[1])), ...p.h.map((q) => q[1]), ...vDown.map((q) => q[1]), ...lipH.map((q) => q[1]), ...lipV.map((q) => q[1]), ...lens.map((q) => q[1])) * 1.08;
    const span = Math.max(p.depth * 1.12, ...lipH.map((q) => q[0] * 1.04), ...lipV.map((q) => q[0] * 1.04), ...lens.map((q) => q[0] * 1.04), 10);
    const m = { l: 34, r: 18, t: 24, b: 18 };
    const s = Math.min((W - m.l - m.r) / span, (H - m.t - m.b) / (2 * maxR));
    const ox = m.l, oy = m.t + (H - m.t - m.b) / 2;
    const mapH = (q: [number, number]): [number, number] => [ox + q[0] * s, oy - q[1] * s];
    const mapV = (q: [number, number]): [number, number] => [ox + q[0] * s, oy + q[1] * s];
    el("line", { x1: ox, x2: W - m.r, y1: oy, y2: oy, stroke: GRID }, svg);
    // About 40 px between labels at least (a lens can triple the span).
    const steps = getUnits() === "in" ? [25.4, 50.8, 101.6, 203.2] : [20, 50, 100, 200];
    const tick = steps.find((t) => t * s >= 40) ?? steps[steps.length - 1];
    for (let z = 0; z <= span; z += tick) {
      el("line", { x1: ox + z * s, x2: ox + z * s, y1: m.t, y2: H - m.b, stroke: GRID }, svg);
      label(svg, ox + z * s, H - 4, `${Math.round(toDisp(z, "mm"))}`, "middle");
    }
    label(svg, W - m.r, H - 4, unitLabel("mm"), "end");
    // Baffle plane (just the rim plane, dimmed, with a rolled lip)
    el("line", { x1: ox + p.depth * s, x2: ox + p.depth * s, y1: m.t - 6, y2: H - m.b + 2, stroke: INK2, "stroke-width": 1, opacity: lipH.length ? 0.35 : 1 }, svg);
    if (lipH.length) el("path", { d: poly(lipH, mapH), fill: "none", stroke: C1, "stroke-width": 1.5, opacity: 0.7 }, svg);
    if (lipV.length) el("path", { d: poly(lipV, mapV), fill: "none", stroke: C2, "stroke-width": 1.5, opacity: 0.7 }, svg);
    if (lens.length) {
      el("path", { d: poly(lens, mapH) + "Z", fill: LENS, "fill-opacity": 0.18, stroke: LENS, "stroke-width": 1.5 }, svg);
      const [lx, ly] = mapH([lens[0][0], 0]);
      label(svg, lx + 4, ly - 4, "lens plan", "start", LENS);
    }
    el("path", { d: poly(p.h, mapH), fill: "none", stroke: C1, "stroke-width": 2 }, svg);
    el("path", { d: poly(vDown, mapV), fill: "none", stroke: C2, "stroke-width": 2 }, svg);
    if (asym) el("path", { d: poly(p.v, mapH), fill: "none", stroke: C2, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, svg);
    el("path", { d: poly(p.d, mapH), fill: "none", stroke: C3, "stroke-width": 1.5, opacity: 0.8 }, svg);
    el("path", { d: poly(dDown, mapV), fill: "none", stroke: C3, "stroke-width": 1.5, opacity: 0.8 }, svg);
    const lg = el("g", {}, svg);
    [["H", C1], ["V", C2], ["diagonal", C3]].forEach(([n, c], i) => {
      const y = H - m.b - 34 + i * 14;
      el("line", { x1: W - 78, x2: W - 66, y1: y, y2: y, stroke: c, "stroke-width": 2 }, lg);
      label(lg, W - 62, y + 4, n);
    });
    const halfW = d.rim.width / 2, halfH = d.rim.height / 2;
    const [hx, hy] = mapH([p.depth, halfW]);
    handle(svg, { x: hx, y: hy, color: C1, title: "Drag: rim width (vertical) and depth (horizontal)", onDrag: (dx, dy, fin) => {
      this.dragging = !fin;
      if (Math.abs(dy) >= Math.abs(dx)) this.onChange("rim.width", Math.max(40, Math.round(2 * (halfW - dy / s))), fin);
      else this.onChange("depth", Math.max(15, Math.round((d.depth + dx / s) * 2) / 2), fin);
    } });
    const [vx, vy] = mapV([p.depth, halfH - (p.rim_offset_y ?? 0)]);
    handle(svg, { x: vx, y: vy, color: C2, title: "Drag: rim height", onDrag: this.drag("rim.height", halfH, (_dx, dy) => Math.max(40, Math.round(2 * (halfH + dy / s)))) });
    // Throat handle: throat diameter
    const [tx, ty] = mapH([0, p.throat_radius]);
    handle(svg, { x: tx, y: ty, color: INK2, title: "Drag: throat diameter", onDrag: this.drag("throat.diameter", p.throat_radius, (_dx, dy) => Math.max(10, +(2 * (p.throat_radius - dy / s)).toFixed(1))) });
  }

  private renderFront(d: Design, p: ProfileData) {
    const [svg, W, H] = this.svgFor(this.front, d.faceplate?.style === "roundover" ? "Front · rim, lip & sections" : "Front · rim, plate & sections");
    const ext = Math.max(...p.plate.map((q) => Math.max(Math.abs(q[0]), Math.abs(q[1])))) * 1.06;
    const s = Math.min((W - 20) / (2 * ext), (H - 34) / (2 * ext));
    const cx = W / 2, cy = 18 + (H - 24) / 2;
    const map = (q: [number, number]): [number, number] => [cx + q[0] * s, cy - q[1] * s];
    el("path", { d: poly(p.plate, map) + "Z", fill: "#222220", stroke: GRID }, svg);
    el("path", { d: poly(p.rim, map) + "Z", fill: "#121211", stroke: INK2, "stroke-width": 1.5 }, svg);
    p.sections.forEach((sec, i) => el("path", { d: poly(sec, map) + "Z", fill: "none", stroke: C1, "stroke-width": 1, opacity: 0.35 + 0.15 * i }, svg));
    const halfW = d.rim.width / 2, halfH = d.rim.height / 2, offY = d.rim.offset_y ?? 0;
    const [hx, hy] = map([halfW, halfH + offY]);
    handle(svg, { x: hx, y: hy, color: C1, title: "Drag: rim width and height together", onDrag: (dx, dy, fin) => {
      this.dragging = !fin;
      this.onChange("rim.width", Math.max(40, Math.round(2 * (halfW + dx / s))), false);
      this.onChange("rim.height", Math.max(40, Math.round(2 * (halfH - dy / s))), fin);
    } });
    if (d.rim.shape === "rectangle") {
      const r = d.rim.corner_radius;
      const [rx, ry] = map([halfW - r, halfH + offY]);
      handle(svg, { x: rx, y: ry, color: INK2, title: "Drag: corner radius", onDrag: this.drag("rim.corner_radius", r, (dx) => Math.max(0, Math.min(Math.min(halfW, halfH), Math.round((r - dx / s) * 2) / 2))) });
    }
  }

  private renderCoverage(d: Design, p: ProfileData) {
    const [svg, W, H] = this.svgFor(this.cov, "Coverage · angle vs direction · drag creases");
    const m = { l: 34, r: 10, t: 24, b: 18 };
    const ys = p.coverage.map((q) => q[1]);
    const lo = Math.floor(Math.min(...ys) / 10) * 10 - 10, hi = Math.ceil(Math.max(...ys) / 10) * 10 + 10;
    const lx = (a: number) => m.l + (a / 360) * (W - m.l - m.r);
    const ly = (v: number) => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);
    for (let a = 0; a <= 360; a += 90) {
      el("line", { x1: lx(a), x2: lx(a), y1: m.t, y2: H - m.b, stroke: GRID }, svg);
      label(svg, lx(a), H - 4, a === 0 ? "H 0°" : a === 90 ? "V 90°" : `${a}°`, "middle");
    }
    for (let v = lo; v <= hi; v += (hi - lo) > 80 ? 40 : 20) {
      el("line", { x1: m.l, x2: W - m.r, y1: ly(v), y2: ly(v), stroke: GRID }, svg);
      label(svg, m.l - 5, ly(v) + 3.5, `${v}°`, "end");
    }
    el("path", { d: poly(p.coverage, (q) => [lx(q[0]), ly(q[1])]), fill: "none", stroke: C1, "stroke-width": 2 }, svg);
    const layers: any[] = d.creases ?? [];
    const pxPerDeg = (H - m.t - m.b) / (hi - lo);
    layers.forEach((L, i) => {
      // Handle at the layer's first peak: x = phase, y = coverage there.
      const a = ((L.phase_deg % 360) + 360) % 360;
      const near = p.coverage.reduce((b, q) => (Math.abs(q[0] - a) < Math.abs(b[0] - a) ? q : b), p.coverage[0]);
      const colors = [C2, C3, "#c98500"];
      handle(svg, {
        x: lx(a),
        y: ly(near[1]),
        color: colors[i % 3],
        title: `Crease layer ${i + 1}: drag up/down for depth, left/right to rotate`,
        onDrag: (dx, dy, fin) => {
          this.dragging = !fin;
          if (Math.abs(dy) >= Math.abs(dx)) {
            // Full coverage = 2α, so 1° of plot = 0.5° of amplitude.
            this.onChange(`creases.${i}.amplitude_deg`, Math.max(-30, Math.min(30, Math.round((L.amplitude_deg - (0.5 * dy) / pxPerDeg) * 4) / 4)), fin);
          } else {
            let ph = L.phase_deg + (dx / (W - m.l - m.r)) * 360;
            ph = ((ph % 180) + 180) % 180;
            this.onChange(`creases.${i}.phase_deg`, Math.round(ph * 2) / 2, fin);
          }
        },
      });
    });
  }
}
