import { describe, expect, it } from "vitest";
import { holeOutline, refinePanel, type PanelJson } from "../src/fem/display_mesh";

// 4×4 elements on a 100 mm square, a round opening of radius 30 at the centre.
function panel(): PanelJson {
  const n = 4;
  const tags = [...Array(n * n)].map((_, q) => {
    const cx = ((q % n) + 0.5) * 25 - 50, cy = (Math.floor(q / n) + 0.5) * 25 - 50;
    return cx * cx + cy * cy < 900 ? 10 : 3;
  });
  return { width_mm: 100, height_mm: 100, divisions: n, tags, node_offset: 7, holes: [{ cx_mm: 50, cy_mm: 50, rx_mm: 30, ry_mm: 30, round: true, tag: 10 }] };
}

describe("display mesh", () => {
  it("drops cells inside the exact outline and keeps the rest", () => {
    const d = refinePanel(panel(), 8);
    const cell = (100 / 32) ** 2;
    const area = (d.index.length / 6) * cell;
    // Panel minus the circle, within the area of the cells cut by its edge.
    expect(Math.abs(area - (10000 - Math.PI * 900))).toBeLessThan(2 * Math.PI * 30 * (100 / 32) * 1.5);
    expect(area).toBeGreaterThan(10000 - Math.PI * 900);
  });

  it("weights are a partition of unity over moving nodes", () => {
    const p = panel();
    const d = refinePanel(p, 4);
    const n = p.divisions;
    for (let v = 0; v < d.weights.length / 4; v++) {
      const w = d.weights.slice(4 * v, 4 * v + 4);
      expect(w.reduce((s, x) => s + x, 0)).toBeCloseTo(1, 6);
      for (let k = 0; k < 4; k++) {
        if (!w[k]) continue;
        const local = d.nodes[4 * v + k] - 7;
        // The centre node (2,2) lies inside the opening and never carries weight.
        expect(local).not.toBe(2 * (n + 1) + 2);
      }
    }
  });

  it("reproduces a linear field exactly on solid elements", () => {
    const p = { ...panel(), holes: [], tags: Array(16).fill(3) };
    const d = refinePanel(p, 3);
    const field = (k: number) => ((k - 7) % 5) * 2 + Math.floor((k - 7) / 5);
    for (let v = 0; v < d.xy.length / 2; v++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += d.weights[4 * v + k] * field(d.nodes[4 * v + k]);
      expect(s).toBeCloseTo((d.xy[2 * v] / 25) * 2 + d.xy[2 * v + 1] / 25, 5);
    }
  });

  it("outlines are closed shapes on the hole", () => {
    const h = panel().holes![0];
    for (const [x, y] of holeOutline(h)) expect(Math.hypot(x - 50, y - 50)).toBeCloseTo(30);
    expect(holeOutline({ ...h, round: false })).toHaveLength(4);
  });
});
