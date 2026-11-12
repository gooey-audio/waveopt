// Ocarina sketch under the 3D view: the outline with draggable corners and
// holes (front view), a section through the voicing, and key numbers.

import type { Design } from "../params";
import { pathOf, svg, type SketchData } from "./diagram";

const INK = "#c3c2b7";
const MUTED = "#898781";
const LINE = "#5a5a55";
const HOLE = "#3987e5";
const WIN = "#d95926";

/** Apply an edit to the design (`final` on pointer up). */
type OnEdit = (mutate: (d: Design) => void, final: boolean) => void;

interface Drag {
  kind: "corner" | "hole";
  i: number;
  scale: number;
  x0: number;
  y0: number;
  v0: [number, number];
}

export class OcarinaSketch {
  private drag: Drag | null = null;

  constructor(private onEdit: OnEdit) {}

  isDragging() {
    return this.drag !== null;
  }

  render(host: HTMLElement, d: Design, sk: SketchData, info: { volume_cm3: number; f_mode1: number; notes: string }) {
    if (this.drag) return;
    host.replaceChildren();
    host.classList.add("box-sketch");
    const front = document.createElement("div");
    const section = document.createElement("div");
    const text = document.createElement("div");
    text.className = "sketch-info";
    host.append(front, section, text);
    this.front(front, d, sk);
    this.section(section, d, sk);
    const [w, h, t] = sk.size;
    text.innerHTML = `<div class="notes">
      <div><b>${w.toFixed(0)} × ${h.toFixed(0)} × ${t.toFixed(0)}</b> mm</div>
      <div>cavity <b>${info.volume_cm3.toFixed(1)}</b> cm³</div>
      <div>first cavity mode <b>${info.f_mode1.toFixed(0)}</b> Hz</div>
      <div>${info.notes}</div>
    </div>
    <p class="muted">Drag corners and holes. Pitch depends on the cavity volume and the total open-hole area, not on where the holes are.</p>`;
  }

  private frame(host: HTMLElement, title: string, lo: [number, number], hi: [number, number]) {
    const W = host.clientWidth || 360, H = host.clientHeight || 240;
    const pad = 20;
    const s = Math.min((W - 2 * pad) / (hi[0] - lo[0]), (H - 2 * pad - 12) / (hi[1] - lo[1]));
    const ox = (W - s * (hi[0] - lo[0])) / 2, oy = 14 + (H - 14 - s * (hi[1] - lo[1])) / 2;
    const tx = (p: [number, number]): [number, number] => [ox + (p[0] - lo[0]) * s, oy + (hi[1] - p[1]) * s];
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}` });
    host.appendChild(root);
    const t = document.createElement("div");
    t.className = "ptitle";
    t.textContent = title;
    host.appendChild(t);
    return { root, tx, s };
  }

  private front(host: HTMLElement, d: Design, sk: SketchData) {
    const v = sk.voicing;
    const xs = [...sk.outer.map((p) => p[0]), v.mp_x[0], v.mp_x[1]];
    const ys = [...sk.outer.map((p) => p[1]), v.mp_y[1]];
    const lo: [number, number] = [Math.min(...xs) - 4, Math.min(...ys) - 4];
    const hi: [number, number] = [Math.max(...xs) + 4, Math.max(...ys) + 4];
    const { root, tx, s } = this.frame(host, "Front", lo, hi);
    const mp = [tx([v.mp_x[0], v.mp_y[1]]), tx([v.mp_x[1], Math.max(v.mp_y[0], v.y_exit)])];
    svg("rect", { x: mp[0][0], y: mp[0][1], width: mp[1][0] - mp[0][0], height: mp[1][1] - mp[0][1], fill: "#2c2c2a", stroke: LINE }, root);
    svg("path", { d: pathOf(sk.outer, tx), fill: "#2c2c2a", stroke: INK, "stroke-width": 1.4 }, root);
    svg("path", { d: pathOf(sk.inner, tx), fill: "none", stroke: MUTED, "stroke-dasharray": "4 3" }, root);
    // Windway (dashed) and window.
    const ww = [tx([v.x0, v.mp_y[1]]), tx([v.x1, v.y_exit])];
    svg("rect", { x: ww[0][0], y: ww[0][1], width: ww[1][0] - ww[0][0], height: ww[1][1] - ww[0][1], fill: "none", stroke: WIN, "stroke-dasharray": "3 2" }, root);
    const wn = [tx([v.x0, v.y_exit]), tx([v.x1, v.y_lab])];
    svg("rect", { x: wn[0][0], y: wn[0][1], width: wn[1][0] - wn[0][0], height: wn[1][1] - wn[0][1], fill: v.side > 0 ? WIN : "none", stroke: WIN }, root);
    // Holes.
    sk.holes.forEach((h, i) => {
      const [cx, cy] = tx(h.centre);
      const bad = h.web < 3 || h.margin < 3;
      const c = svg(
        "circle",
        {
          cx,
          cy,
          r: Math.max(3, 0.5 * h.diameter * s),
          fill: h.side > 0 ? HOLE : "none",
          "fill-opacity": 0.85,
          stroke: bad ? "#e34948" : HOLE,
          "stroke-width": bad ? 2 : 1.4,
          "stroke-dasharray": h.side > 0 ? "" : "4 2",
          class: "handle",
        },
        root,
      );
      const lab = svg("text", { x: cx, y: cy - 0.5 * h.diameter * s - 4, fill: MUTED, "font-size": 10, "text-anchor": "middle" }, root);
      lab.textContent = `${i + 1}${sk.fingers[i] ? " " + sk.fingers[i] : ""}`;
      const tt = svg("title", {}, c);
      tt.textContent = `Hole ${i + 1} (${sk.fingers[i] || "-"}) ⌀${h.diameter.toFixed(1)} mm, prints ⌀${h.printed_diameter.toFixed(2)} · ${h.side > 0 ? "front" : "back"} · drag to move`;
      this.dragger(c, { kind: "hole", i, scale: s * sk.scale, v0: [d.holes[i].x, d.holes[i].y] });
    });
    // Corner handles.
    sk.corners.forEach((p, i) => {
      const [cx, cy] = tx(p);
      const c = svg("rect", { x: cx - 4, y: cy - 4, width: 8, height: 8, fill: INK, class: "handle" }, root);
      const tt = svg("title", {}, c);
      tt.textContent = `Corner ${i + 1}: drag to reshape`;
      this.dragger(c, { kind: "corner", i, scale: s * sk.scale, v0: [...d.body.outline[i]] as [number, number] });
    });
  }

  private dragger(el: SVGElement, base: Omit<Drag, "x0" | "y0">) {
    el.addEventListener("pointerdown", (e: PointerEvent) => {
      e.preventDefault();
      (el as any).setPointerCapture?.(e.pointerId);
      this.drag = { ...base, x0: e.clientX, y0: e.clientY };
    });
    el.addEventListener("pointermove", (e: PointerEvent) => {
      const g = this.drag;
      if (!g) return;
      const dx = (e.clientX - g.x0) / g.scale, dy = -(e.clientY - g.y0) / g.scale;
      const x = Math.round((g.v0[0] + dx) * 2) / 2, y = Math.round((g.v0[1] + dy) * 2) / 2;
      this.onEdit((d) => {
        if (g.kind === "corner") d.body.outline[g.i] = [x, y];
        else Object.assign(d.holes[g.i], { x, y });
      }, false);
    });
    const end = () => {
      if (!this.drag) return;
      this.drag = null;
      this.onEdit(() => {}, true);
    };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
  }

  /** Section along the mouthpiece axis (z across, y up): windway, window and labium. */
  private section(host: HTMLElement, d: Design, sk: SketchData) {
    const v = sk.voicing;
    const th = d.body.thickness;
    const yTop = v.mp_y[1] + 1;
    const yBot = v.y_lab - v.ramp - 8;
    const sd = v.side;
    // Window face on the right: horizontal = side·z.
    const { root, tx } = this.frame(host, "Voicing section", [-th / 2 - 2, yBot], [th / 2 + 2, yTop]);
    const P = (y: number, z: number) => tx([sd * z, y]);
    const poly = (pts: [number, number][], attrs: Record<string, string | number>) =>
      svg("path", { d: pts.map((p, i) => `${i ? "L" : "M"}${P(p[0], p[1]).join(",")}`).join("") + "Z", ...attrs }, root);
    const zf = v.z_face, zi = v.z_inner;
    const solid = { fill: "#3a3a37", stroke: INK, "stroke-width": 1 };
    // Window-side wall with the labium ramp.
    poly([[yBot, zi], [v.y_lab, zi], [v.y_lab, v.z_tip], [v.y_lab - v.ramp, zf], [yBot, zf]], solid);
    // Opposite wall up to the top wall.
    poly([[yBot, -zf], [v.block_y[1], -zf], [v.block_y[1], -zi], [yBot, -zi]], { ...solid, stroke: LINE });
    // Top wall between the walls (behind the windway block).
    poly([[v.block_y[1] - d.body.wall, -zi], [v.block_y[1], -zi], [v.block_y[1], v.block_z[sd > 0 ? 0 : 1]], [v.block_y[1] - d.body.wall, v.block_z[sd > 0 ? 0 : 1]]], { ...solid, stroke: LINE });
    // Voicing block and mouthpiece with the windway cut through.
    poly([[v.y_exit, v.block_z[0]], [v.block_y[1], v.block_z[0]], [v.block_y[1], v.block_z[1]], [v.y_exit, v.block_z[1]]], solid);
    poly([[v.mp_y[0], v.mp_z[0]], [v.mp_y[1], v.mp_z[0]], [v.mp_y[1], v.mp_z[1]], [v.mp_y[0], v.mp_z[1]]], solid);
    poly([[v.y_exit, v.ww_z0], [v.ww_entry, v.ww_z0], [v.ww_entry, v.ww_z1], [v.y_exit, v.ww_z1]], { fill: "#121211", stroke: WIN });
    // Jet: windway exit to the labium edge.
    const a = P(v.y_exit, v.z_jet), b = P(v.y_lab - 1.5, v.z_jet);
    svg("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: WIN, "stroke-width": 1.5, "stroke-dasharray": "4 2" }, root);
    const lab = (y: number, z: number, text: string, anchor = "start") => {
      const [x, yy] = P(y, z);
      const t = svg("text", { x: x + (anchor === "start" ? 6 : -6), y: yy + 3, fill: MUTED, "font-size": 10, "text-anchor": anchor }, root);
      t.textContent = text;
    };
    lab(0.5 * (v.y_exit + v.y_lab), zf, `window ${d.voicing.window_length.toFixed(1)} mm`);
    lab(v.y_lab, v.z_tip, "labium", "end");
    lab(0.5 * (v.y_exit + v.ww_entry), v.mp_z[sd > 0 ? 1 : 0], `windway ${d.voicing.windway_height.toFixed(2)} × ${d.voicing.windway_width.toFixed(1)} mm`);
    lab(yBot + 4, 0, "cavity", "middle");
  }
}
