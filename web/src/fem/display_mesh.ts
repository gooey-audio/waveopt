// A finer display mesh for one horn-fem panel. The solver resolves openings
// per element (a staircase); for display each element is split into
// `sub × sub` cells, values are interpolated bilinearly from the element's
// nodes, and cells wholly inside an opening's exact outline are dropped so
// the outline itself (drawn separately) is round.

export interface HoleJson {
  cx_mm: number;
  cy_mm: number;
  rx_mm: number;
  ry_mm: number;
  round: boolean;
  tag: number;
}

export interface PanelJson {
  width_mm: number;
  height_mm: number;
  divisions: number;
  tags: number[];
  holes?: HoleJson[];
  node_offset: number;
}

export interface DisplayPanel {
  /** Panel-plane coordinates (mm), 2 per vertex. */
  xy: Float32Array;
  index: Uint32Array;
  /** Per vertex: 4 global field nodes and their weights. */
  nodes: Int32Array;
  weights: Float32Array;
}

const SOLID = 3;

export function insideHole(h: HoleJson, x: number, y: number): boolean {
  const ox = (x - h.cx_mm) / h.rx_mm, oy = (y - h.cy_mm) / h.ry_mm;
  return h.round ? ox * ox + oy * oy < 1 : Math.max(Math.abs(ox), Math.abs(oy)) < 1;
}

/** Closed outline of an opening (panel mm). */
export function holeOutline(h: HoleJson, segments = 72): [number, number][] {
  if (!h.round)
    return [
      [h.cx_mm - h.rx_mm, h.cy_mm - h.ry_mm],
      [h.cx_mm + h.rx_mm, h.cy_mm - h.ry_mm],
      [h.cx_mm + h.rx_mm, h.cy_mm + h.ry_mm],
      [h.cx_mm - h.rx_mm, h.cy_mm + h.ry_mm],
    ];
  return [...Array(segments)].map((_, i) => {
    const t = (2 * Math.PI * i) / segments;
    return [h.cx_mm + h.rx_mm * Math.cos(t), h.cy_mm + h.ry_mm * Math.sin(t)];
  });
}

/** Display cells per element edge: about `target` cells across a panel. */
export function subdivisions(n: number, target = 48): number {
  return Math.max(1, Math.ceil(target / n));
}

export function refinePanel(p: PanelJson, sub = subdivisions(p.divisions)): DisplayPanel {
  const n = p.divisions, a = p.width_mm, b = p.height_mm;
  const holes = p.holes ?? [];
  const node = (i: number, j: number) => j * (n + 1) + i;
  const solid = (i: number, j: number) => i >= 0 && j >= 0 && i < n && j < n && p.tags[j * n + i] === SOLID;
  // A node moves with the structure if any element around it is solid.
  const active = (i: number, j: number) => solid(i - 1, j - 1) || solid(i, j - 1) || solid(i - 1, j) || solid(i, j);
  const inHole = (x: number, y: number) => holes.some((h) => insideHole(h, x, y));

  const xy: number[] = [], index: number[] = [], nodes: number[] = [], weights: number[] = [];
  for (let j = 0; j < n; j++)
    for (let i = 0; i < n; i++) {
      // Element corners (bilinear order) and their stand-ins for nodes inside
      // an opening: the mean of the element's moving corners, else of the
      // nearest ring of moving nodes.
      const corners: [number, number][] = [[i, j], [i + 1, j], [i, j + 1], [i + 1, j + 1]];
      let live = corners.filter(([ci, cj]) => active(ci, cj));
      if (!live.length)
        for (let dj = -1; dj <= 2; dj++) for (let di = -1; di <= 2; di++) if (i + di >= 0 && j + dj >= 0 && i + di <= n && j + dj <= n && active(i + di, j + dj)) live.push([i + di, j + dj]);
      if (!live.length) continue;
      live = live.slice(0, 4);
      const x0 = (i * a) / n, y0 = (j * b) / n, dx = a / n / sub, dy = b / n / sub;
      const base = xy.length / 2;
      for (let sj = 0; sj <= sub; sj++)
        for (let si = 0; si <= sub; si++) {
          const fx = si / sub, fy = sj / sub;
          const w = [(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy];
          const acc = new Map<number, number>();
          corners.forEach(([ci, cj], k) => {
            if (active(ci, cj)) acc.set(node(ci, cj), (acc.get(node(ci, cj)) ?? 0) + w[k]);
            else for (const [li, lj] of live) acc.set(node(li, lj), (acc.get(node(li, lj)) ?? 0) + w[k] / live.length);
          });
          const entries = [...acc].sort((x, y) => y[1] - x[1]).slice(0, 4);
          const total = entries.reduce((s, e) => s + e[1], 0);
          for (let k = 0; k < 4; k++) {
            nodes.push(p.node_offset + (entries[k]?.[0] ?? entries[0][0]));
            weights.push(entries[k] ? entries[k][1] / total : 0);
          }
          xy.push(x0 + si * dx, y0 + sj * dy);
        }
      for (let sj = 0; sj < sub; sj++)
        for (let si = 0; si < sub; si++) {
          const x = x0 + si * dx, y = y0 + sj * dy;
          if (inHole(x, y) && inHole(x + dx, y) && inHole(x, y + dy) && inHole(x + dx, y + dy)) continue;
          const v00 = base + sj * (sub + 1) + si;
          index.push(v00, v00 + 1, v00 + sub + 2, v00, v00 + sub + 2, v00 + sub + 1);
        }
    }
  return { xy: new Float32Array(xy), index: new Uint32Array(index), nodes: new Int32Array(nodes), weights: new Float32Array(weights) };
}
