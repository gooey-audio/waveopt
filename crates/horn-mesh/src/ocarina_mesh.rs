//! Ocarina meshes built directly from the design, with no booleans: the
//! four flat faces are constrained Delaunay triangulations with the hole
//! and window outlines as constraints, the side walls and hole bores are
//! extruded strips that share those boundary vertices. A closed finger
//! hole is simply not cut, so each fingering is its own clean, graded,
//! watertight mesh for the BEM.
//!
//! The printable solid needs the windway, labium bevel and mouthpiece,
//! which are booleans; [`print_recipe`] lists them for manifold to apply.

use std::collections::HashMap;
use std::f64::consts::PI;

use horn_geometry::ocarina::design::Orientation;
use horn_geometry::ocarina::outline::{self, P2};
use horn_geometry::ocarina::{OcarinaDesign, OcarinaGeometry};
use horn_geometry::waveguide::symmetry::Symmetry;
use serde::{Deserialize, Serialize};
use serde_json::json;
use spade::{AngleLimit, ConstrainedDelaunayTriangulation, Point2, RefinementParameters, Triangulation};

use crate::waveguide_mesh::{bem_summary, TaggedMesh};

/// Physical tags.
pub const TAG_BODY: u32 = 1;
pub const TAG_DRIVE: u32 = 2;
pub const TAG_MOUTHPIECE: u32 = 3;
pub const TAG_WINDOW: u32 = 4;
/// Hole i's bore is tagged `TAG_HOLE + i`.
pub const TAG_HOLE: u32 = 10;

/// Element sizes (mm): flat faces and walls, and along hole edges.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct OcarinaSizing {
    pub face: f64,
    pub hole: f64,
}

impl OcarinaSizing {
    pub fn preview() -> Self {
        Self { face: 6.0, hole: 1.2 }
    }
    /// About 2.5–3.5k elements: fast enough for the browser, pitch about
    /// 10–20 cents low in absolute terms but intervals within a few cents.
    pub fn quick() -> Self {
        Self { face: 6.0, hole: 1.2 }
    }
    pub fn full() -> Self {
        Self { face: 4.0, hole: 0.8 }
    }
    pub fn by_name(name: &str) -> Option<Self> {
        match name {
            "preview" => Some(Self::preview()),
            "quick" => Some(Self::quick()),
            "full" => Some(Self::full()),
            _ => None,
        }
    }
    pub fn scaled(self, k: f64) -> Self {
        Self { face: self.face * k, hole: self.hole * k }
    }
}

/// Triangle soup welded on exact positions.
#[derive(Default)]
struct Builder {
    vertices: Vec<[f64; 3]>,
    index: HashMap<[i64; 3], u32>,
    triangles: Vec<[u32; 3]>,
    tags: Vec<u32>,
}

impl Builder {
    fn vertex(&mut self, p: [f64; 3]) -> u32 {
        let key = [(p[0] * 1e6).round() as i64, (p[1] * 1e6).round() as i64, (p[2] * 1e6).round() as i64];
        if let Some(&i) = self.index.get(&key) {
            return i;
        }
        let i = self.vertices.len() as u32;
        self.vertices.push(p);
        self.index.insert(key, i);
        i
    }

    fn tri(&mut self, a: [f64; 3], b: [f64; 3], c: [f64; 3], tag: u32) {
        let t = [self.vertex(a), self.vertex(b), self.vertex(c)];
        if t[0] != t[1] && t[1] != t[2] && t[0] != t[2] {
            self.triangles.push(t);
            self.tags.push(tag);
        }
    }

    /// Flat polygon at height `z` with `holes` cut out, normal ±z. Triangles
    /// whose centroid lies in `patch` (a hole loop) are kept with `patch_tag`.
    fn face(&mut self, boundary: &[P2], holes: &[Vec<P2>], z: f64, up: bool, h: f64, tag: u32) {
        for (p, t) in cdt(boundary, holes, h) {
            self.flat(p, t, z, up, tag);
        }
    }

    fn flat(&mut self, p: [P2; 3], _t: (), z: f64, up: bool, tag: u32) {
        let area = (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[2][0] - p[0][0]) * (p[1][1] - p[0][1]);
        let (a, b, c) = if (area > 0.0) == up { (p[0], p[1], p[2]) } else { (p[0], p[2], p[1]) };
        self.tri([a[0], a[1], z], [b[0], b[1], z], [c[0], c[1], z], tag);
    }

    /// Wall swept from `z0` to `z1` along a closed counter-clockwise loop,
    /// normal to the right of the loop (outward) or to the left.
    fn wall(&mut self, lp: &[P2], z0: f64, z1: f64, h: f64, outward: bool, tag: u32) {
        let nz = ((z1 - z0).abs() / h).ceil().max(1.0) as usize;
        let z = |k: usize| if k == nz { z1 } else { z0 + (z1 - z0) * k as f64 / nz as f64 };
        let m = lp.len();
        for j in 0..m {
            let (p, q) = (lp[j], lp[(j + 1) % m]);
            for k in 0..nz {
                let (za, zb) = (z(k), z(k + 1));
                let a = [p[0], p[1], za];
                let b = [q[0], q[1], za];
                let c = [q[0], q[1], zb];
                let d = [p[0], p[1], zb];
                if outward == (z1 > z0) {
                    self.tri(a, b, c, tag);
                    self.tri(a, c, d, tag);
                } else {
                    self.tri(a, c, b, tag);
                    self.tri(a, d, c, tag);
                }
            }
        }
    }

    fn finish(self) -> TaggedMesh {
        TaggedMesh { vertices: self.vertices, triangles: self.triangles, tags: self.tags, symmetry: Symmetry::Off }
    }
}

/// Constrained Delaunay triangulation of `boundary` minus `holes`, refined
/// to edge length about `h` without splitting the given loops.
fn cdt(boundary: &[P2], holes: &[Vec<P2>], h: f64) -> Vec<([P2; 3], ())> {
    let mut t: ConstrainedDelaunayTriangulation<Point2<f64>> = ConstrainedDelaunayTriangulation::new();
    let mut add_loop = |lp: &[P2]| {
        let handles: Vec<_> = lp.iter().filter_map(|p| t.insert(Point2::new(p[0], p[1])).ok()).collect();
        for i in 0..handles.len() {
            let (a, b) = (handles[i], handles[(i + 1) % handles.len()]);
            if a != b {
                t.add_constraint(a, b);
            }
        }
    };
    add_loop(boundary);
    for hl in holes {
        add_loop(hl);
    }
    let max_area = 0.5 * h * h;
    let result = t.refine(
        RefinementParameters::<f64>::new()
            .exclude_outer_faces(true)
            .keep_constraint_edges()
            .with_angle_limit(AngleLimit::from_deg(25.0))
            .with_max_allowed_area(max_area)
            .with_max_additional_vertices(200_000),
    );
    let excluded: std::collections::HashSet<_> = result.excluded_faces.into_iter().collect();
    t.inner_faces()
        .filter(|f| !excluded.contains(&f.fix()))
        .map(|f| {
            let v = f.vertices();
            let p = |i: usize| {
                let q = v[i].position();
                [q.x, q.y]
            };
            ([p(0), p(1), p(2)], ())
        })
        .collect()
}

/// Closed loop with every edge split to at most `h`.
fn resample(lp: &[P2], h: f64) -> Vec<P2> {
    let m = lp.len();
    let mut out = Vec::new();
    for j in 0..m {
        let (p, q) = (lp[j], lp[(j + 1) % m]);
        let n = ((p[0] - q[0]).hypot(p[1] - q[1]) / h).ceil().max(1.0) as usize;
        for k in 0..n {
            let s = k as f64 / n as f64;
            out.push([p[0] + (q[0] - p[0]) * s, p[1] + (q[1] - p[1]) * s]);
        }
    }
    out
}

fn circle(c: P2, r: f64, h: f64) -> Vec<P2> {
    let n = ((2.0 * PI * r / h).ceil() as usize).max(12);
    (0..n).map(|k| {
        let a = 2.0 * PI * k as f64 / n as f64;
        [c[0] + r * a.cos(), c[1] + r * a.sin()]
    }).collect()
}

fn rect(x0: f64, x1: f64, y0: f64, y1: f64, h: f64) -> Vec<P2> {
    resample(&[[x0, y0], [x1, y0], [x1, y1], [x0, y1]], h)
}

/// An opening through one face wall: its loop and bore tag.
struct Opening {
    side: f64,
    lp: Vec<P2>,
    tag: u32,
}

/// Small clearance between the BEM window and the inner top wall, so the
/// opening is a clean rectangle inside the inner face (mm).
const WINDOW_GAP: f64 = 0.8;

fn openings(d: &OcarinaDesign, g: &OcarinaGeometry, open: &[usize], s: OcarinaSizing) -> Vec<Opening> {
    let mut out: Vec<Opening> = g
        .holes
        .iter()
        .enumerate()
        .filter(|(i, _)| open.contains(i))
        .map(|(i, h)| Opening { side: h.side, lp: circle(h.centre, 0.5 * h.diameter, s.hole), tag: TAG_HOLE + i as u32 })
        .collect();
    let v = &g.voicing;
    let _ = d;
    out.push(Opening { side: v.side, lp: rect(v.x0, v.x1, v.y_lab - WINDOW_GAP, v.y_exit - WINDOW_GAP, s.hole), tag: TAG_WINDOW });
    out
}

/// Drive patch for the BEM: a disc on the inner face opposite the window,
/// as far as possible from the walls and openings.
fn drive_patch(g: &OcarinaGeometry, ops: &[Opening], s: OcarinaSizing) -> (f64, Vec<P2>) {
    let side = -g.voicing.side;
    let (lo, hi) = outline::bbox(&g.inner);
    let mut best = ([0.0, 0.0], f64::NEG_INFINITY);
    let n = 40;
    for i in 0..=n {
        for j in 0..=n {
            let p = [lo[0] + (hi[0] - lo[0]) * i as f64 / n as f64, lo[1] + (hi[1] - lo[1]) * j as f64 / n as f64];
            if !outline::contains(&g.inner, p) {
                continue;
            }
            let mut clear = outline::boundary_distance(&g.inner, p);
            for o in ops.iter().filter(|o| o.side == side) {
                clear = clear.min(outline::boundary_distance(&o.lp, p));
                if outline::contains(&o.lp, p) {
                    clear = -1.0;
                }
            }
            if clear > best.1 {
                best = (p, clear);
            }
        }
    }
    let r = (best.1 - 1.5).clamp(1.0, 4.0);
    (side, circle(best.0, r, s.hole.max(r * 0.5)))
}

/// Watertight body for one fingering (open hole indices), optionally with
/// a drive patch (tag 2) for the BEM. Normals point into the air.
fn body(d: &OcarinaDesign, g: &OcarinaGeometry, open: &[usize], s: OcarinaSizing, drive: bool) -> TaggedMesh {
    let mut b = Builder::default();
    let th = g.thickness;
    let t = g.wall;
    let (zo, zi) = (0.5 * th, 0.5 * th - t);
    let outer = resample(&g.outer, s.face);
    let inner = resample(&g.inner, s.face);
    let ops = openings(d, g, open, s);
    let patch = if drive { Some(drive_patch(g, &ops, s)) } else { None };
    for side in [1.0, -1.0] {
        let loops: Vec<Vec<P2>> = ops.iter().filter(|o| o.side == side).map(|o| o.lp.clone()).collect();
        let mut inner_loops = loops.clone();
        if let Some((ps, lp)) = &patch {
            if *ps == side {
                inner_loops.push(lp.clone());
                for (p, u) in cdt(lp, &[], s.hole.max(1.0)) {
                    b.flat(p, u, side * zi, side < 0.0, TAG_DRIVE);
                }
            }
        }
        // Outer face looks out (+side), inner face looks into the cavity.
        b.face(&outer, &loops, side * zo, side > 0.0, s.face, TAG_BODY);
        b.face(&inner, &inner_loops, side * zi, side < 0.0, s.face, TAG_BODY);
        for o in ops.iter().filter(|o| o.side == side) {
            // Bore: air inside the loop, so the wall faces inwards.
            b.wall(&o.lp, side * zi, side * zo, s.hole.min(0.5 * t).max(0.3), false, o.tag);
        }
    }
    b.wall(&outer, -zo, zo, s.face, true, TAG_BODY);
    b.wall(&inner, -zi, zi, s.face, false, TAG_BODY);
    b.finish()
}

/// Closed box (preview only).
fn add_box(b: &mut Builder, x: [f64; 2], y: [f64; 2], z: [f64; 2], tag: u32) {
    let lp = [[x[0], y[0]], [x[1], y[0]], [x[1], y[1]], [x[0], y[1]]];
    b.wall(&lp, z[0], z[1], f64::INFINITY, true, tag);
    b.flat([lp[0], lp[1], lp[2]], (), z[1], true, tag);
    b.flat([lp[0], lp[2], lp[3]], (), z[1], true, tag);
    b.flat([lp[0], lp[1], lp[2]], (), z[0], false, tag);
    b.flat([lp[0], lp[2], lp[3]], (), z[0], false, tag);
}

/// Preview for the 3D view: every hole open, plus the mouthpiece block.
pub fn preview(d: &OcarinaDesign, detail: f64) -> TaggedMesh {
    let g = d.geometry();
    let open: Vec<usize> = (0..d.holes.len()).collect();
    let m = body(d, &g, &open, OcarinaSizing::preview().scaled(detail.clamp(0.5, 4.0)), false);
    let mut b = Builder { vertices: m.vertices, triangles: m.triangles, tags: m.tags, index: HashMap::new() };
    let v = &g.voicing;
    add_box(&mut b, v.mp_x, [v.mp_y[0], v.mp_y[1]], v.mp_z, TAG_MOUTHPIECE);
    b.finish()
}

/// BEM body for one fingering.
pub fn bem_body(d: &OcarinaDesign, open: &[usize], sizing: OcarinaSizing) -> TaggedMesh {
    body(d, &d.geometry(), open, sizing, true)
}

/// Observation points inside the cavity (mm): centroid and two others.
fn cavity_points(g: &OcarinaGeometry) -> Vec<[f64; 3]> {
    let c = outline::centroid(&g.inner);
    let (lo, hi) = outline::bbox(&g.inner);
    let mut pts = vec![[c[0], c[1], 0.0]];
    for p in [[0.5 * (lo[0] + c[0]), c[1]], [0.5 * (hi[0] + c[0]), c[1]]] {
        if outline::contains(&g.inner, p) {
            pts.push([p[0], p[1], 0.0]);
        }
    }
    pts
}

/// horn-bem problem JSON (SI units) for one fingering, with a summary.
pub fn bem_problem(d: &OcarinaDesign, open: &[usize], sizing: OcarinaSizing) -> serde_json::Value {
    let g = d.geometry();
    let m = body(d, &g, open, sizing, true);
    let drive_area: f64 = m
        .triangles
        .iter()
        .zip(&m.tags)
        .filter(|(_, &t)| t == TAG_DRIVE)
        .map(|(t, _)| {
            let [a, b, c] = t.map(|i| m.vertices[i as usize]);
            let u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
            let v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
            0.5 * ((u[1] * v[2] - u[2] * v[1]).powi(2) + (u[2] * v[0] - u[0] * v[2]).powi(2) + (u[0] * v[1] - u[1] * v[0]).powi(2)).sqrt()
        })
        .sum();
    let c = horn_geometry::ocarina::speed_of_sound(d.tuning.temperature_c);
    json!({
        "problem": {
            "mesh": {
                "vertices": m.vertices.iter().map(|v| [v[0] * 1e-3, v[1] * 1e-3, v[2] * 1e-3]).collect::<Vec<_>>(),
                "triangles": m.triangles,
                "tags": m.tags,
            },
            "velocities": { "2": [1.0, 0.0] },
            "observation_points": cavity_points(&g).iter().map(|p| [p[0] * 1e-3, p[1] * 1e-3, p[2] * 1e-3]).collect::<Vec<_>>(),
            "options": { "symmetry": "Off", "precision": "F64", "sound_speed": c, "density": 1.17 },
        },
        "open": open,
        "drive_area_mm2": drive_area,
        "sizing": sizing,
        "summary": bem_summary(&m),
    })
}

/// Boolean recipe for the printable solid (mm, body frame): `steps` are
/// applied in order, each adding (`"add"`) or cutting (`"cut"`) a shape,
/// then `transform` (row-major 3×4) places the part on the bed.
pub fn print_recipe(d: &OcarinaDesign) -> serde_json::Value {
    let g = d.geometry();
    let th = g.thickness;
    let t = g.wall;
    let v = &g.voicing;
    let side = v.side;
    let e = 0.6; // overshoot so cuts never leave skins
    let zr = |a: f64, b: f64| [a.min(b), a.max(b)];
    let bx = |min: [f64; 3], max: [f64; 3]| json!({ "op": "box", "min": min, "max": max });
    let mut steps = vec![
        json!({ "mode": "add", "part": "body", "shape": { "op": "prism", "polygon": g.outer, "z": [-0.5 * th, 0.5 * th] } }),
        json!({ "mode": "add", "part": "mouthpiece", "shape": bx([v.mp_x[0], v.mp_y[0], v.mp_z[0]], [v.mp_x[1], v.mp_y[1], v.mp_z[1]]) }),
        json!({ "mode": "cut", "part": "cavity", "shape": { "op": "prism", "polygon": g.inner, "z": [-0.5 * th + t, 0.5 * th - t] } }),
        // Solid under the top wall that floors the windway.
        json!({ "mode": "add", "part": "voicing block", "shape": bx([v.block_x[0], v.block_y[0], v.block_z[0]], [v.block_x[1], v.block_y[1], v.block_z[1]]) }),
    ];
    for (i, h) in g.holes.iter().enumerate() {
        let r = 0.5 * h.printed_diameter;
        let z_face = h.side * 0.5 * th;
        let z_in = h.side * (0.5 * th - t);
        let part = format!("hole {}", i + 1);
        steps.push(json!({ "mode": "cut", "part": part, "shape": { "op": "cylinder", "center": h.centre, "z": zr(z_in - h.side * e, z_face + h.side * e), "r": r } }));
        let c = d.print.chamfer.min(0.8 * t);
        if c > 0.0 {
            // Cone from the bore radius at depth c to r + c at the face.
            steps.push(json!({ "mode": "cut", "part": part, "shape": { "op": "cone", "center": h.centre, "z0": z_face - h.side * c, "r0": r, "z1": z_face + h.side * e, "r1": r + c + e } }));
        }
    }
    let wz = zr(v.z_inner - side * e, v.z_face + side * e);
    steps.push(json!({ "mode": "cut", "part": "window", "shape": bx([v.x0, v.y_lab, wz[0]], [v.x1, v.y_exit + 0.01, wz[1]]) }));
    steps.push(json!({ "mode": "cut", "part": "windway", "shape": bx([v.x0, v.y_exit - 0.01, v.ww_z0], [v.x1, v.ww_entry + e, v.ww_z1]) }));
    // Labium bevel: a wedge over the window's lower edge, from the tip flat
    // up to the face `ramp` mm further down.
    let (y0, y1) = (v.y_lab - v.ramp, v.y_lab + 0.01);
    let zf = v.z_face + side * e;
    let mut pts = Vec::new();
    for x in [v.x0, v.x1] {
        pts.extend([[x, y1, v.z_tip], [x, y1, zf], [x, y0, v.z_face], [x, y0, zf]]);
    }
    steps.push(json!({ "mode": "cut", "part": "labium", "shape": { "op": "hull", "points": pts } }));

    let (lo, _) = outline::bbox(&g.outer);
    let transform = match d.print.orientation {
        // Stand the outline up: +y → +Z, bottom edge on the bed.
        Orientation::Edge => [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -lo[1]]],
        // Lie on the face without the window, labium up.
        Orientation::Flat => {
            let s = -side;
            [[1.0, 0.0, 0.0, 0.0], [0.0, s, 0.0, 0.0], [0.0, 0.0, s, 0.5 * th]]
        }
    };
    json!({
        "steps": steps,
        "transform": transform,
        "expected": { "genus": g.holes.len() + 1, "cavity_mm3": g.volume, "size": g.size },
        "bed": d.print.bed,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::ocarina::presets;

    fn edges(m: &TaggedMesh) -> HashMap<(u32, u32), i32> {
        let mut e = HashMap::new();
        for t in &m.triangles {
            for k in 0..3 {
                let (a, b) = (t[k], t[(k + 1) % 3]);
                *e.entry((a, b)).or_insert(0) += 1;
            }
        }
        e
    }

    fn signed_volume(m: &TaggedMesh) -> f64 {
        m.triangles.iter().map(|t| {
            let [a, b, c] = t.map(|i| m.vertices[i as usize]);
            (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
        }).sum()
    }

    fn genus(m: &TaggedMesh) -> i64 {
        let e = edges(m).len() as i64 / 2;
        let chi = m.vertices.len() as i64 - e + m.triangles.len() as i64;
        (2 - chi) / 2
    }

    #[test]
    fn every_fingering_is_closed_and_oriented() {
        for d in presets::all() {
            let n = d.holes.len();
            for k in [0, n / 2, n] {
                let open: Vec<usize> = (0..k).collect();
                let m = bem_body(&d, &open, OcarinaSizing::quick());
                let e = edges(&m);
                for (&(a, b), &c) in &e {
                    assert_eq!(c, 1, "{}: edge {a}-{b} used {c} times", d.name);
                    assert_eq!(e.get(&(b, a)), Some(&1), "{}: open edge {a}-{b} ({k} open)", d.name);
                }
                // Solid volume (positive: normals point out of the plastic).
                let g = d.geometry();
                let gross = outline::area(&g.outer) * g.thickness;
                let vol = signed_volume(&m);
                assert!(vol > 0.0 && vol < gross, "{}: {vol}", d.name);
                // Window plus k open holes: k + 1 tunnels into the cavity,
                // and the cavity is one more handle.
                assert_eq!(genus(&m), k as i64, "{}: genus with {k} open", d.name);
                assert!(m.tags.iter().any(|&t| t == TAG_DRIVE));
            }
        }
    }

    #[test]
    fn cavity_volume_matches_geometry() {
        let mut d = presets::pendant6();
        d.body.corner_radius = 0.0;
        let g = d.geometry();
        let m = bem_body(&d, &[], OcarinaSizing::full());
        let gross = outline::area(&g.outer) * g.thickness;
        // Openings remove a little wall; compare air inside to geometry.
        let window = g.voicing.area * g.wall;
        let cavity = gross - signed_volume(&m) - window;
        // The voicing block is not in the BEM body.
        let block = outline::area(&g.inner) * (g.thickness - 2.0 * g.wall) - g.volume;
        assert!((cavity - g.volume - block).abs() < 0.005 * g.volume, "{cavity} vs {}", g.volume);
    }

    #[test]
    fn mesh_quality_and_size() {
        let d = presets::pendant4();
        let m = bem_body(&d, &[0, 1], OcarinaSizing::quick());
        let s = bem_summary(&m);
        assert!(s.triangles > 500 && s.triangles < 8000, "{}", s.triangles);
        assert!(s.max_edge_mm < 1.6 * OcarinaSizing::quick().face, "{}", s.max_edge_mm);
    }

    #[test]
    fn horn_bem_accepts_the_mesh() {
        let d = presets::pendant4();
        let p = bem_problem(&d, &[0], OcarinaSizing::quick());
        let problem: horn_bem_types::Problem = serde_json::from_value(p["problem"].clone()).unwrap();
        let _ = problem;
    }

    mod horn_bem_types {
        #[derive(serde::Deserialize)]
        #[allow(dead_code)]
        pub struct Mesh {
            pub vertices: Vec<[f64; 3]>,
            pub triangles: Vec<[u32; 3]>,
            pub tags: Vec<u32>,
        }
        #[derive(serde::Deserialize)]
        #[allow(dead_code)]
        pub struct Problem {
            pub mesh: Mesh,
            pub observation_points: Vec<[f64; 3]>,
        }
    }

    #[test]
    fn recipe_lists_every_hole() {
        let d = presets::inline7();
        let r = print_recipe(&d);
        let steps = r["steps"].as_array().unwrap();
        assert_eq!(steps.iter().filter(|c| c["shape"]["op"] == "cylinder").count(), 7);
        assert_eq!(r["expected"]["genus"], 8);
    }
}
