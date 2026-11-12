// Fingering diagrams: the outline with each hole filled (covered) or open.

const NS = "http://www.w3.org/2000/svg";

export interface SketchData {
  outer: [number, number][];
  inner: [number, number][];
  corners: [number, number][];
  scale: number;
  holes: { centre: [number, number]; side: number; diameter: number; printed_diameter: number; margin: number; web: number }[];
  fingers: string[];
  voicing: any;
  size: [number, number, number];
}

export function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number> = {}, parent?: Element): SVGElementTagNameMap[K] {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  parent?.appendChild(e);
  return e;
}

export const pathOf = (pts: [number, number][], tx: (p: [number, number]) => [number, number]) =>
  pts.map((p, i) => `${i ? "L" : "M"}${tx(p)[0].toFixed(1)},${tx(p)[1].toFixed(1)}`).join("") + "Z";

/** Small diagram: covered holes filled, open holes hollow, thumb holes dashed. */
export function fingeringDiagram(sk: SketchData, open: number[], size = 46): SVGSVGElement {
  const xs = sk.outer.map((p) => p[0]);
  const ys = sk.outer.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const s = (size - 4) / Math.max(x1 - x0, y1 - y0);
  const w = (x1 - x0) * s + 4, h = (y1 - y0) * s + 4;
  const tx = (p: [number, number]): [number, number] => [2 + (p[0] - x0) * s, 2 + (y1 - p[1]) * s];
  const root = svg("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, class: "fdiag" });
  svg("path", { d: pathOf(sk.outer, tx), fill: "none", stroke: "#898781", "stroke-width": 1 }, root);
  sk.holes.forEach((hl, i) => {
    const [cx, cy] = tx(hl.centre);
    const r = Math.max(1.6, 0.5 * hl.diameter * s);
    const isOpen = open.includes(i);
    svg(
      "circle",
      {
        cx,
        cy,
        r,
        fill: isOpen ? "none" : hl.side > 0 ? "#c3c2b7" : "#6c6b66",
        stroke: hl.side > 0 ? "#c3c2b7" : "#898781",
        "stroke-width": 1,
        "stroke-dasharray": hl.side > 0 ? "" : "2 1.5",
      },
      root,
    );
  });
  return root;
}
