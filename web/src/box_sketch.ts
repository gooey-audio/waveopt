// Cabinet sketch for enclosure mode: front view with draggable driver and
// port, side view with the port tube drawn to length.

import { slots } from "./box_params";
import type { LemResponse } from "./lem";
import type { Design } from "./params";
import { fmtLen, fmtSize, fmtVol } from "./units";

const NS = "http://www.w3.org/2000/svg";
const INK2 = "#c3c2b7";
const MUTED = "#898781";
const LINE = "#5a5a55";
const CONE = "#3987e5";
const PORT = "#d95926";

function el<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number> = {}, parent?: Element): SVGElementTagNameMap[K] {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  parent?.appendChild(e);
  return e;
}

/** Apply a value; returns the design after the driver and ports are kept on their panels. */
type OnChange = (path: string, v: number, final: boolean) => Design;

interface Spot {
  x: number;
  y: number;
  w: number;
  h: number;
  round: boolean;
}

interface Cone {
  x: number;
  y: number;
  r: number;
}

/** Cone of every driver slot, slot 0 first. */
function cones(d: Design): Cone[] {
  return slots(d).map((s) => ({ x: s.x ?? 0, y: s.y ?? 0, r: Math.sqrt((s.driver.sd * 100) / Math.PI) }));
}

function ports(d: Design): Spot[] {
  const b = d.box, c = d.cabinet;
  if (b.type === "vented") {
    const sh = b.port.shape;
    const round = (sh.kind ?? "round") === "round";
    const w = round ? sh.diameter : sh.width, h = round ? sh.diameter : sh.height;
    const n = b.port.count ?? 1;
    return Array.from({ length: n }, (_, k) => ({ x: (c.port_x ?? 0) + (k - 0.5 * (n - 1)) * w * 1.25, y: c.port_y, w, h, round }));
  }
  if (b.type === "passive_radiator") {
    const dia = 2 * Math.sqrt((b.pr.sp * 100) / Math.PI);
    const n = b.pr.count ?? 1;
    return Array.from({ length: n }, (_, k) => ({ x: (c.port_x ?? 0) + (k - 0.5 * (n - 1)) * dia * 1.25, y: c.port_y, w: dia, h: dia, round: true }));
  }
  return [];
}

export class BoxSketch {
  private drag: { path: [string, string]; x0: number; y0: number; v0: [number, number]; scale: number } | null = null;

  constructor(private onChange: OnChange) {}

  isDragging() {
    return this.drag !== null;
  }

  render(host: HTMLElement, d: Design, lem: LemResponse | null) {
    if (this.drag) return;
    host.replaceChildren();
    host.classList.add("box-sketch");
    const front = document.createElement("div");
    const side = document.createElement("div");
    const info = document.createElement("div");
    host.append(front, side, info);
    BoxSketch.front(front, d, this);
    this.side(side, d, lem);
    this.info(info, d, lem);
  }

  private static frame(host: HTMLElement, title: string, wmm: number, hmm: number) {
    const W = host.clientWidth || 300, H = host.clientHeight || 230;
    const pad = 22;
    const scale = Math.min((W - 2 * pad) / wmm, (H - 2 * pad - 10) / hmm);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }, undefined);
    host.appendChild(svg);
    const t = document.createElement("div");
    t.className = "ptitle";
    t.textContent = W < 210 ? title.split(" · ")[0] : title;
    t.title = title;
    host.appendChild(t);
    const cx = W / 2, cy = H / 2 + 6;
    return { svg, scale, X: (x: number) => cx + x * scale, Y: (y: number) => cy - y * scale };
  }

  static thumbnail(d: Design) {
    return BoxSketch.front(document.createElement("div"), d);
  }

  private static front(host: HTMLElement, d: Design, editor?: BoxSketch) {
    const c = d.cabinet;
    const { svg, scale, X, Y } = BoxSketch.frame(host, "Front · drag driver and port", c.width, c.height);
    const r = Math.min(c.edge_radius ?? 0, 0.5 * Math.min(c.width, c.height)) * scale;
    el("rect", { x: X(-c.width / 2), y: Y(c.height / 2), width: c.width * scale, height: c.height * scale, rx: r, fill: "#1f1f1d", stroke: LINE, "stroke-width": 1.5 }, svg);
    // Inside of the walls: the driver and ports must stay within it.
    const wall = c.wall ?? 18;
    el("rect", { x: X(-c.width / 2 + wall), y: Y(c.height / 2 - wall), width: Math.max(0, c.width - 2 * wall) * scale, height: Math.max(0, c.height - 2 * wall) * scale, fill: "none", stroke: "#33332f", "stroke-dasharray": "3 3" }, svg);
    // Slot 0 is draggable; further slots are drawn read-only until the
    // multi-driver editor exists.
    cones(d).forEach((k, i) => {
      const cone = el("circle", { cx: X(k.x), cy: Y(k.y), r: k.r * scale, fill: i ? "rgba(57,135,229,0.12)" : "rgba(57,135,229,0.25)", stroke: CONE, "stroke-width": 2, class: i ? "" : "handle" }, svg);
      el("circle", { cx: X(k.x), cy: Y(k.y), r: k.r * 0.35 * scale, fill: "none", stroke: CONE, "stroke-width": 1, "pointer-events": "none" }, svg);
      if (!editor) return;
      if (i === 0) editor.grab(cone, ["drivers.0.x", "drivers.0.y"], [k.x, k.y], scale);
      else cone.appendChild(el("title")).textContent = `Driver ${i + 1} (read-only here)`;
    });
    const rear = d.box.port?.position === "rear";
    for (const p of ports(d)) {
      const attrs = { fill: rear ? "none" : "rgba(217,89,38,0.25)", stroke: PORT, "stroke-width": 2, "stroke-dasharray": rear ? "4 3" : "", class: "handle" };
      const e = p.round
        ? el("circle", { cx: X(p.x), cy: Y(p.y), r: (p.w / 2) * scale, ...attrs }, svg)
        : el("rect", { x: X(p.x - p.w / 2), y: Y(p.y + p.h / 2), width: p.w * scale, height: p.h * scale, rx: 3, ...attrs }, svg);
      if (rear) e.appendChild(el("title")).textContent = "On the rear panel (seen through)";
      editor?.grab(e, ["cabinet.port_x", "cabinet.port_y"], [c.port_x ?? 0, c.port_y], scale);
    }
    if (editor) el("text", { x: X(0), y: Y(-c.height / 2) + 14, fill: MUTED, "font-size": 11, "text-anchor": "middle" }, svg).textContent = fmtSize([c.width, c.height]);
    return svg;
  }

  private side(host: HTMLElement, d: Design, lem: LemResponse | null) {
    const c = d.cabinet;
    const { svg, scale, X, Y } = BoxSketch.frame(host, "Side · port to scale", c.depth, c.height);
    const wall = c.wall ?? 18;
    // Front of the cabinet on the right (z = 0), rear on the left.
    const Z = (z: number) => X(c.depth / 2 + z);
    el("rect", { x: Z(-c.depth), y: Y(c.height / 2), width: c.depth * scale, height: c.height * scale, rx: Math.min(c.edge_radius ?? 0, c.depth / 2) * scale, fill: "#1f1f1d", stroke: LINE, "stroke-width": 1.5 }, svg);
    el("rect", { x: Z(-c.depth + wall), y: Y(c.height / 2 - wall), width: Math.max(0, c.depth - 2 * wall) * scale, height: Math.max(0, c.height - 2 * wall) * scale, fill: "none", stroke: "#33332f", "stroke-dasharray": "3 3" }, svg);
    // Drivers: basket outlines.
    for (const { y: yd, r: rad } of cones(d)) {
      const depthDrv = Math.min(0.45 * c.depth, rad * 0.9);
      el("path", { d: `M${Z(0)},${Y(yd + rad)} L${Z(-depthDrv * 0.35)},${Y(yd + rad)} L${Z(-depthDrv)},${Y(yd + rad * 0.35)} L${Z(-depthDrv)},${Y(yd - rad * 0.35)} L${Z(-depthDrv * 0.35)},${Y(yd - rad)} L${Z(0)},${Y(yd - rad)}`, fill: "rgba(57,135,229,0.15)", stroke: CONE, "stroke-width": 1.5 }, svg);
    }
    const ps = ports(d);
    const rear = d.box.port?.position === "rear";
    if (d.box.type === "vented" && ps.length) {
      const len = lem?.derived.port_length ?? d.box.port.length ?? 0;
      const h = ps[0].h;
      const z0 = rear ? -c.depth : 0;
      const z1 = rear ? -c.depth + len : -len;
      const over = len > c.depth - 2 * wall;
      el("rect", { x: Math.min(Z(z0), Z(z1)), y: Y(c.port_y + h / 2), width: Math.abs(len) * scale, height: h * scale, fill: "rgba(217,89,38,0.18)", stroke: over ? "#d03b3b" : PORT, "stroke-width": 1.5 }, svg);
      el("text", { x: (Z(z0) + Z(z1)) / 2, y: Y(c.port_y - h / 2) + 13, fill: over ? "#ec835a" : INK2, "font-size": 11, "text-anchor": "middle" }, svg).textContent = `port ${fmtLen(len)}${over ? " · too long" : ""}`;
    } else if (d.box.type === "passive_radiator" && ps.length) {
      const z = rear ? -c.depth : 0;
      const h = ps[0].h;
      el("rect", { x: Z(z) - 4, y: Y(c.port_y + h / 2), width: 8, height: h * scale, fill: "rgba(217,89,38,0.3)", stroke: PORT }, svg);
    }
    el("text", { x: Z(-c.depth / 2), y: Y(-c.height / 2) + 14, fill: MUTED, "font-size": 11, "text-anchor": "middle" }, svg).textContent = `depth ${fmtLen(c.depth)}`;
  }

  private info(host: HTMLElement, d: Design, lem: LemResponse | null) {
    host.className = "sketch-info";
    const t = document.createElement("div");
    t.className = "ptitle";
    t.textContent = "Box";
    host.appendChild(t);
    const kv = document.createElement("div");
    kv.className = "kv";
    const add = (k: string, v: string, title = "") => {
      const s = document.createElement("span");
      s.textContent = k;
      s.title = title;
      const b = document.createElement("b");
      b.textContent = v;
      kv.append(s, b);
    };
    const c = d.cabinet, t2 = 2 * (c.wall ?? 18);
    const inner = Math.max(0, ((c.width - t2) * (c.height - t2) * (c.depth - t2)) / 1e6);
    add("Cabinet inside", fmtVol(inner), "Internal volume from the outside size and wall thickness");
    if (d.box.type !== "infinite_baffle") {
      const disp = +(d.box.displacement ?? 0);
      const port = Math.max(0, inner - disp - +d.box.vb);
      add("Net volume Vb", fmtVol(+d.box.vb), `${fmtVol(inner, 2)} inside − ${fmtVol(port, 2)} port − ${fmtVol(disp, 2)} displacement`);
    }
    if (lem) {
      const r = lem.derived;
      if (r.fb != null) add(d.box.type === "passive_radiator" ? "Tuning Fb" : "Port tuning Fb", `${r.fb.toFixed(1)} Hz`);
      if (r.port_length != null) add("Port length", fmtLen(r.port_length));
      if (r.fc != null) add("Fc / Qtc", `${r.fc.toFixed(1)} Hz / ${r.qtc!.toFixed(2)}`);
      add("Baffle step (≈)", `${(115 / (Math.min(c.width, c.height) / 1000)).toFixed(0)} Hz`, "Rule of thumb f ≈ 115 / baffle width (m); Simulate for the real shape");
    }
    host.appendChild(kv);
  }

  private grab(e: SVGElement, path: [string, string], v0: [number, number], scale: number) {
    e.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      (e as any).setPointerCapture?.(ev.pointerId);
      this.drag = { path, x0: ev.clientX, y0: ev.clientY, v0, scale };
      const svg = e.ownerSVGElement!;
      const k = svg.viewBox.baseVal.width / svg.getBoundingClientRect().width;
      const move = (m: PointerEvent, final: boolean) => {
        const dg = this.drag;
        if (!dg) return;
        const dx = ((m.clientX - dg.x0) * k) / dg.scale;
        const dy = (-(m.clientY - dg.y0) * k) / dg.scale;
        const snap = (v: number) => Math.round(v);
        // Hold Shift to move vertically only.
        if (!m.shiftKey) this.onChange(dg.path[0], snap(dg.v0[0] + dx), final);
        const d = this.onChange(dg.path[1], snap(dg.v0[1] + dy), final);
        if (!final) {
          // Follow the position as kept inside the walls, not the raw pointer.
          const [px, py] = dg.path.map((p) => +(p.split(".").reduce((o: any, k) => o?.[k], d) ?? 0));
          e.setAttribute("transform", `translate(${(px - dg.v0[0]) * dg.scale},${-(py - dg.v0[1]) * dg.scale})`);
        }
      };
      const onMove = (m: PointerEvent) => move(m, false);
      const onUp = (m: PointerEvent) => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        move(m, true);
        this.drag = null;
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });
  }
}
