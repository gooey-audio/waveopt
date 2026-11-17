// Count triangles whose face normal opposes their neighbours' (what renders as black specks).
import { buildHandle } from "../../web/src/handles/sdf";
import { cellFor, meshField, tighten } from "../../web/src/handles/mesh";
import { defaults, withLithology } from "../../web/src/handles/params";
for (const rock of ["granite", "limestone", "flint", "sandstone"] as const) {
  const p = withLithology(defaults("jug", 3), rock);
  const b = buildHandle(p, { minFeature: 1 });
  const [min, max] = tighten(b.outer, b.min, b.max, b.outerLipschitz);
  const t0 = performance.now();
  const m = meshField(b.field, { min, max, h: cellFor(min, max, 0.5, 4e6), lipschitz: b.lipschitz, slack: b.slack });
  const P = m.positions, I = m.indices;
  // Face normals, then per-vertex sums; a face against its vertices' average is folded.
  const vs = new Float64Array(P.length);
  const fn: number[] = [];
  for (let t = 0; t < I.length; t += 3) {
    const [a, b2, c] = [I[t] * 3, I[t + 1] * 3, I[t + 2] * 3];
    const ux = P[b2] - P[a], uy = P[b2 + 1] - P[a + 1], uz = P[b2 + 2] - P[a + 2];
    const vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
    const n = [uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx];
    fn.push(...n);
    for (const v of [a, b2, c]) for (let k = 0; k < 3; k++) vs[v + k] += n[k];
  }
  let flipped = 0;
  for (let t = 0; t < I.length; t += 3) {
    let dot = 0;
    for (const v of [I[t] * 3, I[t + 1] * 3, I[t + 2] * 3]) for (let k = 0; k < 3; k++) dot += fn[t + k] * vs[v + k];
    if (dot < 0) flipped++;
  }
  console.log(rock, { tris: I.length / 3, flipped, h: m.cell.toFixed(2), ms: Math.round(performance.now() - t0), evals: (m.evals / 1e6).toFixed(2) + "M", lip: b.lipschitz.toFixed(2), warnings: b.warnings });
}
