// Mould-box walls for a one-piece silicone mould of a climbing-hold master (gooey-3d cad / Replicad).
//
// Frame: mm, Z up. The walls stand on Z = 0 around the origin; the inside is a rounded rectangle
// `insideW` (X) × `insideL` (Y). No floor: glue the flange to a base board and seal it. Stand the
// master flat back down in the middle, its long side along X, then pour silicone to `fillHeight`.
//
// Defaults fit 18j (outline 143.0 × 98.5 mm, 44.5 mm tall; examples/handles/overhang-finals.json):
// 8 mm of silicone round its outline at every point (checked against the generator's silhouette
// up to cornerR = 50) and 8 mm over its top. Print flange down, no supports; 3.2 mm = 8 perimeters.
export const units = "mm";

export const defaultParams = {
  insideW: 159, // master length 143 + 2 × 8
  insideL: 115, // master width 98.5 + 2 × 8
  cornerR: 45, // the master is oval: up to 50 keeps 8 mm clearance for 18j
  height: 53, // master height 44.5 + 8 mm cover, rounded up
  wall: 3.2,
  flange: 6, // foot flange, outward, for glue and sealing
  flangeHeight: 2.4,
  fillMark: true, // a 0.6 mm groove inside the wall at the fill height
  fillHeight: 52.5,
};

export const paramRanges = {
  insideW: [60, 230],
  insideL: [40, 230],
  cornerR: [2, 60],
  height: [10, 120],
  wall: [1.6, 6],
  flange: [0, 15],
  flangeHeight: [1, 5],
  fillHeight: [5, 120],
};

export const expect = { pieces: 1, genus: 1 };

export function main({ drawRoundedRectangle }, p) {
  const R = Math.min(p.cornerR, p.insideW / 2 - 0.1, p.insideL / 2 - 0.1);
  const ring = (grow, h) =>
    drawRoundedRectangle(p.insideW + 2 * grow, p.insideL + 2 * grow, R + grow)
      .cut(drawRoundedRectangle(p.insideW, p.insideL, R))
      .sketchOnPlane("XY")
      .extrude(h);
  let walls = ring(p.wall, p.height);
  if (p.flange > 0) walls = walls.fuse(ring(p.wall + p.flange, p.flangeHeight));
  if (p.fillMark && p.fillHeight < p.height - 1) {
    // A shallow groove on the inside face, 1 mm tall, at the fill line.
    const groove = drawRoundedRectangle(p.insideW + 1.2, p.insideL + 1.2, R + 0.6)
      .cut(drawRoundedRectangle(p.insideW - 1, p.insideL - 1, Math.max(R - 0.5, 0.5)))
      .sketchOnPlane("XY", [0, 0, p.fillHeight - 0.5])
      .extrude(1);
    walls = walls.cut(groove);
  }
  return walls;
}
