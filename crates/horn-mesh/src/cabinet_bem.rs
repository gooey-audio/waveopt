//! BEM mesh of a parametric loudspeaker cabinet (headless enclosure plan, H2).
//!
//! The cabinet is a closed rounded box. Each of the six panels is meshed in
//! 2D with a constrained Delaunay triangulation (spade): the panel outline,
//! the tangent lines where the rounded edges start, and every radiator's
//! outline (polygonal circle, or rectangle for slot ports) are constraint
//! edges. The radiators are therefore conforming, flush patches; the mesh
//! grades from the radiator outline segment length out to the tier's edge
//! length. The sharp box is then mapped onto the rounded box (each vertex is
//! pushed onto the sphere-swept inner box), which keeps the mesh closed.
//!
//! A radiator that does not fit inside the flat part of its panel (or
//! overlaps another) is not a constraint: its triangles are picked by
//! centroid, and the solve scales its velocity by `A_design / A_mesh` so the
//! volume velocity is still the design's (the plan's fallback). Every
//! radiator reports both areas.
//!
//! Tags follow the studio (`cabinet.py`): cone of driver slot k is `10 + k`,
//! all ports or passive radiators `20`, the rigid box `3`. The X half-model
//! (`x >= 0`) is used when every radiator is on the plane `x = 0` or has a
//! mirror image in the same drive group (`cabinet._symmetric`).
//!
//! Frame (mm): baffle in the `z = 0` plane, box to `z = -depth`, X
//! horizontal, Y vertical, centred on the baffle.
//!
//! [`stereo_bem_mesh`] uses the same panel mesher for a sharp cabinet with
//! optional recessed waveguides. It requires conforming apertures and keeps
//! the full cabinet so the left and right pistons can be driven independently.

use std::collections::HashMap;
use std::f64::consts::PI;

use horn_geometry::enclosure::design::{BoxType, EnclosureDesign, PortPosition};
use serde::Serialize;
use spade::{AngleLimit, ConstrainedDelaunayTriangulation, Point2, RefinementParameters, Triangulation};

mod stereo;
pub use stereo::{
    stereo_bem_mesh, stereo_bem_mesh_with_centre, validate_stereo, validate_stereo_with_centre,
    baffle_bem_mesh, BaffleDriver, Guide, Piston,
};

const CLEARANCE_MM: f64 = 0.5;
const MAX_ADDITIONAL_VERTICES: usize = 400_000;

/// Rigid cabinet surface.
pub const TAG_RIGID: u32 = 3;
/// Cone of driver slot k: `TAG_CONE_BASE + k`.
pub const TAG_CONE_BASE: u32 = 10;
/// All ports / passive radiators (driven together).
pub const TAG_PORT: u32 = 20;

/// Far-field element size (mm) of a BEM tier (`cabinet.TIER_EDGE`).
pub fn tier_edge_mm(tier: &str) -> Option<f64> {
    match tier {
        "lf-screen" | "lf-quick" => Some(28.0),
        "lf-full" => Some(18.0),
        _ => None,
    }
}

/// A radiating patch of the BEM mesh (all tags of one drive group share
/// the group name: `cone<k>` or `port`).
#[derive(Debug, Clone, Serialize)]
pub struct BemRadiator {
    pub tag: u32,
    pub name: String,
    /// `cone` or `port` (ports and passive radiators).
    pub role: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub slot: Option<usize>,
    /// Drive group: `cone<slot>` or `port`.
    pub group: String,
    /// Area of the design (Sd, port or PR area), full body (m²).
    pub area_design_m2: f64,
    /// Tagged mesh area, symmetry-expanded to the full body (m²).
    pub area_mesh_m2: f64,
    /// Mean centre of the patches (m) and their outward normal.
    pub centre_m: [f64; 3],
    pub normal: [f64; 3],
    /// Number of patches (e.g. two ports).
    pub count: usize,
    /// Whether every outline was a mesh constraint (else centroid tagging).
    pub conforming: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct BemMeshStats {
    pub triangles: usize,
    pub vertices: usize,
    pub radiator_triangles: usize,
    pub edge_mm: f64,
    pub fine_mm: f64,
    pub max_edge_mm: f64,
    pub warnings: Vec<String>,
}

/// Cabinet BEM mesh. `vertices` in mm; `symmetry` is `"x"` (half model,
/// `x >= 0`) or `"off"`.
#[derive(Debug, Clone, Serialize)]
pub struct BemCabinet {
    pub vertices: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
    pub tags: Vec<u32>,
    pub symmetry: &'static str,
    pub radiators: Vec<BemRadiator>,
    pub stats: BemMeshStats,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Shape {
    Circle(f64),
    /// Width along X, height along Y.
    Rect(f64, f64),
}

#[derive(Debug, Clone)]
struct Rad {
    role: &'static str,
    slot: Option<usize>,
    tag: u32,
    /// Centre (mm) on the front (z = 0) or back (z = -depth) panel.
    centre: [f64; 3],
    front: bool,
    shape: Shape,
    area_mm2: f64,
    /// If present, `centre` and `shape` describe the mouth, but `area_mm2`
    /// always refers to the driven surface.
    recess: Option<stereo::Recess>,
}

impl Rad {
    fn group(&self) -> String {
        match self.slot {
            Some(k) => format!("cone{k}"),
            None => "port".into(),
        }
    }
    fn reach(&self) -> f64 {
        match self.shape {
            Shape::Circle(r) => r,
            Shape::Rect(w, h) => 0.5 * w.hypot(h),
        }
    }
    fn size(&self) -> f64 {
        match self.shape {
            Shape::Circle(r) => r,
            Shape::Rect(w, h) => 0.5 * w.min(h),
        }
    }
}

fn radiators(d: &EnclosureDesign) -> Vec<Rad> {
    let mut out: Vec<Rad> = d
        .drivers
        .iter()
        .enumerate()
        .map(|(k, s)| {
            let r = s.driver.radius_mm();
            Rad { role: "cone", slot: Some(k), tag: TAG_CONE_BASE + k as u32, centre: [s.x, s.y, 0.0], front: true, shape: Shape::Circle(r), area_mm2: s.driver.sd * 100.0, recess: None }
        })
        .collect();
    let rear = d.box_.port.position == PortPosition::Rear;
    let z = if rear { -d.cabinet.depth } else { 0.0 };
    for s in d.port_spots() {
        let shape = if s.round { Shape::Circle(0.5 * s.w) } else { Shape::Rect(s.w, s.h) };
        let area = match (d.box_.box_type, shape) {
            (BoxType::PassiveRadiator, _) => d.box_.pr.sp * 100.0,
            (_, Shape::Circle(r)) => PI * r * r,
            (_, Shape::Rect(w, h)) => w * h,
        };
        out.push(Rad { role: "port", slot: None, tag: TAG_PORT, centre: [s.x, s.y, z], front: !rear, shape, area_mm2: area, recess: None });
    }
    out
}

/// `cabinet._symmetric`: every radiator on x = 0 or mirrored within its group.
fn symmetric(rads: &[Rad]) -> bool {
    const TOL: f64 = 0.5;
    rads.iter().all(|r| {
        r.centre[0].abs() <= TOL
            || rads.iter().any(|q| {
                q.group() == r.group()
                    && q.front == r.front
                    && (q.centre[0] + r.centre[0]).abs() < TOL
                    && (q.centre[1] - r.centre[1]).abs() < TOL
                    && q.shape == r.shape
            })
    })
}

/// One panel of the sharp box: 3D point = `axis_u = u, axis_v = v,
/// axis_n = level`, with `U × V` along the outward normal.
struct Face {
    axis_u: usize,
    axis_v: usize,
    axis_n: usize,
    level: f64,
    /// Ranges of the u and v coordinates.
    u: [f64; 2],
    v: [f64; 2],
    /// Front (Some(true)) or back (Some(false)) panel: hosts radiators.
    radiator_panel: Option<bool>,
}

impl Face {
    fn to3(&self, u: f64, v: f64) -> [f64; 3] {
        let mut p = [0.0; 3];
        p[self.axis_u] = u;
        p[self.axis_v] = v;
        p[self.axis_n] = self.level;
        p
    }
    fn to2(&self, p: [f64; 3]) -> [f64; 2] {
        [p[self.axis_u], p[self.axis_v]]
    }
}

/// Points `lo + (hi - lo) i / n`, ascending, computed the same way by every
/// panel that shares the edge (so shared vertices are bit-identical).
fn ladder(lo: f64, hi: f64, h: f64, even: bool) -> Vec<f64> {
    let mut n = ((hi - lo) / h).ceil().max(1.0) as usize;
    if even && n % 2 == 1 {
        n += 1;
    }
    (0..=n).map(|i| if i == n { hi } else { lo + (hi - lo) * i as f64 / n as f64 }).collect()
}

/// Closed outline of a radiator in 3D (mm), on its panel. Circles have a
/// multiple of 4 points (so a centred one has points exactly on x = 0).
fn outline(r: &Rad, fine: f64) -> Vec<[f64; 3]> {
    let [cx, cy, cz] = r.centre;
    match r.shape {
        Shape::Circle(rad) => {
            let mut n = ((2.0 * PI * rad / fine).ceil() as usize).max(16);
            n = n.div_ceil(4) * 4;
            (0..n)
                .map(|k| {
                    let (s, c) = match (4 * k) / n {
                        _ if (4 * k) % n != 0 => (2.0 * PI * k as f64 / n as f64).sin_cos(),
                        0 => (0.0, 1.0),
                        1 => (1.0, 0.0),
                        2 => (0.0, -1.0),
                        _ => (-1.0, 0.0),
                    };
                    [cx + rad * c, cy + rad * s, cz]
                })
                .collect()
        }
        Shape::Rect(w, h) => {
            let xs = ladder(cx - 0.5 * w, cx + 0.5 * w, fine, true);
            let ys = ladder(cy - 0.5 * h, cy + 0.5 * h, fine, true);
            let (x0, x1, y0, y1) = (xs[0], *xs.last().unwrap_or(&xs[0]), ys[0], *ys.last().unwrap_or(&ys[0]));
            let mut p = Vec::new();
            p.extend(xs[..xs.len() - 1].iter().map(|&x| [x, y0, cz]));
            p.extend(ys[..ys.len() - 1].iter().map(|&y| [x1, y, cz]));
            p.extend(xs[1..].iter().rev().map(|&x| [x, y1, cz]));
            p.extend(ys[1..].iter().rev().map(|&y| [x0, y, cz]));
            p
        }
    }
}

/// Clip a closed polygon (3D, points on a panel) to x >= 0 when it straddles
/// the symmetry plane. Returns the open polyline from one point on x = 0
/// round through x > 0 to the other, or the closed polygon unchanged when it
/// is entirely in x > 0, or None when it is entirely in x < 0 (mirror copy)
/// or crosses the plane without points on it (non-centred: not clippable).
enum Clipped {
    Closed(Vec<[f64; 3]>),
    Open(Vec<[f64; 3]>),
    Mirror,
    Unclippable,
}

fn clip_x(poly: &[[f64; 3]]) -> Clipped {
    const EPS: f64 = 1e-9;
    let pos = poly.iter().filter(|p| p[0] > EPS).count();
    let on = poly.iter().filter(|p| p[0].abs() <= EPS).count();
    if pos == poly.len() {
        return Clipped::Closed(poly.to_vec());
    }
    if pos == 0 {
        return Clipped::Mirror;
    }
    if on != 2 {
        return Clipped::Unclippable;
    }
    let n = poly.len();
    // Start at the on-plane point followed by a point in x > 0.
    let Some(start) = (0..n).find(|&i| poly[i][0].abs() <= EPS && poly[(i + 1) % n][0] > EPS) else {
        return Clipped::Unclippable;
    };
    let mut out = Vec::new();
    for k in 0..n {
        let mut p = poly[(start + k) % n];
        if p[0].abs() <= EPS {
            p[0] = 0.0;
            out.push(p);
            if k > 0 {
                break;
            }
        } else if p[0] > 0.0 {
            out.push(p);
        } else {
            return Clipped::Unclippable;
        }
    }
    Clipped::Open(out)
}

fn point_in_polygon(p: [f64; 2], poly: &[[f64; 2]]) -> bool {
    let mut inside = false;
    let n = poly.len();
    let mut j = n - 1;
    for i in 0..n {
        let (a, b) = (poly[i], poly[j]);
        if (a[1] > p[1]) != (b[1] > p[1]) && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0] {
            inside = !inside;
        }
        j = i;
    }
    inside
}

/// Welds sharp-box vertices by their exact coordinates.
#[derive(Default)]
struct Welder {
    index: HashMap<[u64; 3], u32>,
    points: Vec<[f64; 3]>,
}

impl Welder {
    fn id(&mut self, p: [f64; 3]) -> u32 {
        let key = p.map(|c| if c == 0.0 { 0u64 } else { c.to_bits() });
        *self.index.entry(key).or_insert_with(|| {
            self.points.push(p);
            (self.points.len() - 1) as u32
        })
    }
}

/// Build the cabinet BEM mesh for a parametric design at far-field element
/// size `edge_mm`.
pub fn cabinet_bem_mesh(d: &EnclosureDesign, edge_mm: f64) -> Result<BemCabinet, String> {
    if d.cabinet.source == "upload" {
        return Err("uploaded cabinets are not meshed in Rust yet (use the studio)".into());
    }
    if !(edge_mm.is_finite() && edge_mm > 0.5) {
        return Err("edge_mm must be > 0.5".into());
    }
    let c = &d.cabinet;
    let (w, h, depth) = (c.width, c.height, c.depth);
    if !(w > 0.0 && h > 0.0 && depth > 0.0) {
        return Err("cabinet width, height and depth must be positive".into());
    }
    let re = c.edge_radius.clamp(0.0, 0.45 * w.min(h).min(depth));
    let rads = radiators(d);
    if !rads.iter().any(|r| r.role == "cone") {
        return Err("the design has no driver".into());
    }
    let model = if symmetric(&rads) { Model::Half } else { Model::Full };
    mesh_box([w, h, depth], re, edge_mm, rads, model)
}

#[derive(PartialEq)]
enum Model {
    Full,
    Half,
    /// Mesh x ≥ 0 and duplicate with distinct tags before solving.
    MirroredPair,
}

fn mesh_box([w, h, depth]: [f64; 3], re: f64, edge_mm: f64, rads: Vec<Rad>, model: Model) -> Result<BemCabinet, String> {
    let half = model != Model::Full;
    let rounded = re >= 1.0;
    let fine = rads.iter().map(|r| (2.0 * PI * r.size() / 28.0).max(3.0)).fold(edge_mm, f64::min);
    let xr = [if half { 0.0 } else { -0.5 * w }, 0.5 * w];
    let yr = [-0.5 * h, 0.5 * h];
    let zr = [-depth, 0.0];
    let range = |a: usize| [xr, yr, zr][a];
    let face = |axis_u: usize, axis_v: usize, axis_n: usize, level: f64, radiator_panel: Option<bool>| Face { axis_u, axis_v, axis_n, level, u: range(axis_u), v: range(axis_v), radiator_panel };
    let mut faces = vec![
        face(0, 1, 2, 0.0, Some(true)),    // front, +z
        face(1, 0, 2, -depth, Some(false)), // back, -z
        face(2, 0, 1, 0.5 * h, None),       // top, +y
        face(0, 2, 1, -0.5 * h, None),      // bottom, -y
        face(1, 2, 0, 0.5 * w, None),       // right, +x
    ];
    if !half {
        faces.push(face(2, 1, 0, -0.5 * w, None)); // left, -x
    }
    // Flat part of each panel (inside the rounded edges), per axis.
    let flat = |a: usize| {
        let r = [[-0.5 * w, 0.5 * w], yr, zr][a];
        if rounded {
            [r[0] + re, r[1] - re]
        } else {
            r
        }
    };

    let mut warnings = Vec::new();
    let mut welder = Welder::default();
    let mut triangles: Vec<[u32; 3]> = Vec::new();
    let mut tags: Vec<u32> = Vec::new();
    let mut conforming: HashMap<u32, bool> = HashMap::new();
    let max_area = 0.5 * 3f64.sqrt() / 2.0 * edge_mm * edge_mm;
    let min_area = 0.25 * 3f64.sqrt() / 4.0 * fine * fine;

    for f in &faces {
        // Polylines (2D, panel coordinates) to constrain, and extra points
        // on the symmetry side (x = 0) where they end.
        let mut polylines: Vec<(Vec<[f64; 2]>, bool)> = Vec::new();
        let mut sym_extra: Vec<f64> = Vec::new();
        let x_axis_in_plane = f.axis_u == 0 || f.axis_v == 0;
        let add_poly = |poly3: Vec<[f64; 3]>, polylines: &mut Vec<(Vec<[f64; 2]>, bool)>, sym_extra: &mut Vec<f64>| -> bool {
            if half && x_axis_in_plane {
                match clip_x(&poly3) {
                    Clipped::Closed(p) => polylines.push((p.into_iter().map(|q| f.to2(q)).collect(), true)),
                    Clipped::Open(p) => {
                        let other = if f.axis_u == 0 { f.axis_v } else { f.axis_u };
                        sym_extra.push(p[0][other]);
                        sym_extra.push(p[p.len() - 1][other]);
                        polylines.push((p.into_iter().map(|q| f.to2(q)).collect(), false));
                    }
                    Clipped::Mirror => {}
                    Clipped::Unclippable => return false,
                }
            } else {
                polylines.push((poly3.into_iter().map(|q| f.to2(q)).collect(), true));
            }
            true
        };
        // Tangent lines of the rounded edges.
        if rounded {
            let (fu, fv) = (flat(f.axis_u), flat(f.axis_v));
            let us = ladder(fu[0], fu[1], edge_mm, true);
            let vs = ladder(fv[0], fv[1], edge_mm, true);
            let mut ring: Vec<[f64; 3]> = Vec::new();
            ring.extend(us[..us.len() - 1].iter().map(|&u| f.to3(u, fv[0])));
            ring.extend(vs[..vs.len() - 1].iter().map(|&v| f.to3(fu[1], v)));
            ring.extend(us[1..].iter().rev().map(|&u| f.to3(u, fv[1])));
            ring.extend(vs[1..].iter().rev().map(|&v| f.to3(fu[0], v)));
            add_poly(ring, &mut polylines, &mut sym_extra);
        }
        // Radiator outlines on this panel.
        let mine: Vec<&Rad> = rads.iter().filter(|r| f.radiator_panel == Some(r.front)).collect();
        let mut outlines2: Vec<(&Rad, Vec<[f64; 2]>)> = Vec::new();
        let mut accepted: Vec<&Rad> = Vec::new();
        for r in &mine {
            let poly = outline(r, fine);
            outlines2.push((r, poly.iter().map(|&p| f.to2(p)).collect()));
            let (fx, fy) = (flat(0), flat(1));
            let margin = CLEARANCE_MM;
            let fits = poly.iter().all(|p| p[0] > fx[0] + margin && p[0] < fx[1] - margin && p[1] > fy[0] + margin && p[1] < fy[1] - margin);
            let clear = accepted.iter().all(|q| {
                let dd = ((q.centre[0] - r.centre[0]).powi(2) + (q.centre[1] - r.centre[1]).powi(2)).sqrt();
                dd > q.reach() + r.reach() + margin
            });
            let mirrored = half && r.centre[0] + r.reach() < -1e-9;
            if mirrored {
                continue;
            }
            if fits && clear && add_poly(poly, &mut polylines, &mut sym_extra) {
                accepted.push(r);
                conforming.entry(r.tag).or_insert(true);
            } else {
                conforming.insert(r.tag, false);
                warnings.push(format!(
                    "{} {} does not fit inside the flat part of its panel (or overlaps another radiator): tagged by centroid, velocity scaled to the design area",
                    r.role,
                    r.slot.map(|k| format!("of driver {}", k + 1)).unwrap_or_default()
                ));
            }
        }

        // Panel outline, CCW in (u, v); the symmetry side gets the extra points.
        let sym_side = |fixed_axis: usize, value: f64| half && fixed_axis == 0 && value == 0.0;
        let side = |vary_axis: usize, lo: f64, hi: f64, fixed_axis: usize, fixed: f64| -> Vec<f64> {
            let mut pts = ladder(lo, hi, edge_mm, false);
            if sym_side(fixed_axis, fixed) {
                pts.extend(sym_extra.iter().copied().filter(|&x| x > lo + 1e-9 && x < hi - 1e-9));
                pts.sort_by(|a, b| a.total_cmp(b));
                pts.dedup_by(|a, b| (*a - *b).abs() < 1e-6);
            }
            let _ = vary_axis;
            pts
        };
        let (u0, u1, v0, v1) = (f.u[0], f.u[1], f.v[0], f.v[1]);
        let mut boundary: Vec<[f64; 2]> = Vec::new();
        let bottom = side(f.axis_u, u0, u1, f.axis_v, v0);
        boundary.extend(bottom[..bottom.len() - 1].iter().map(|&u| [u, v0]));
        let right = side(f.axis_v, v0, v1, f.axis_u, u1);
        boundary.extend(right[..right.len() - 1].iter().map(|&v| [u1, v]));
        let top = side(f.axis_u, u0, u1, f.axis_v, v1);
        boundary.extend(top[1..].iter().rev().map(|&u| [u, v1]));
        let left = side(f.axis_v, v0, v1, f.axis_u, u0);
        boundary.extend(left[1..].iter().rev().map(|&v| [u0, v]));
        polylines.insert(0, (boundary, true));

        let mut cdt: ConstrainedDelaunayTriangulation<Point2<f64>> = ConstrainedDelaunayTriangulation::new();
        for (pl, closed) in &polylines {
            let handles: Vec<_> = pl
                .iter()
                .map(|p| cdt.insert(Point2::new(p[0], p[1])))
                .collect::<Result<_, _>>()
                .map_err(|e| format!("panel triangulation failed: {e:?}"))?;
            let n = handles.len();
            let segs = if *closed { n } else { n - 1 };
            for i in 0..segs {
                let (a, b) = (handles[i], handles[(i + 1) % n]);
                if a != b && cdt.try_add_constraint(a, b).is_empty() && !cdt.exists_constraint(a, b) {
                    return Err("panel triangulation failed: intersecting outlines".into());
                }
            }
        }
        let result = cdt.refine(
            RefinementParameters::<f64>::new()
                .with_angle_limit(AngleLimit::from_deg(25.0))
                .with_max_allowed_area(max_area)
                .with_min_required_area(min_area)
                .keep_constraint_edges()
                .with_max_additional_vertices(MAX_ADDITIONAL_VERTICES),
        );
        if !result.refinement_complete {
            warnings.push("panel refinement stopped early".into());
        }
        for tri in cdt.inner_faces() {
            let [a, b, cc] = tri.vertices().map(|v| {
                let p = v.position();
                [p.x, p.y]
            });
            let centroid = [(a[0] + b[0] + cc[0]) / 3.0, (a[1] + b[1] + cc[1]) / 3.0];
            let patch = outlines2.iter().find(|(_, poly)| point_in_polygon(centroid, poly)).map(|(r, _)| *r);
            let ids = [a, b, cc].map(|p| {
                let xyz = f.to3(p[0], p[1]);
                welder.id(patch.map_or(xyz, |r| r.project_to_piston(xyz)))
            });
            if ids[0] == ids[1] || ids[1] == ids[2] || ids[0] == ids[2] {
                continue;
            }
            triangles.push(ids);
            tags.push(patch.map_or(TAG_RIGID, |r| r.tag));
        }
    }

    for r in &rads {
        if r.recess.is_some() && (!half || r.centre[0] >= 0.0) {
            r.mesh_wall(fine, half && r.centre[0] == 0.0, &mut welder, &mut triangles, &mut tags)?;
        }
    }
    if model == Model::MirroredPair {
        stereo::mirror_pair(&mut welder.points, &mut triangles, &mut tags);
        let right_conforms = conforming.get(&(TAG_CONE_BASE + 1)).copied().unwrap_or(false);
        conforming.insert(TAG_CONE_BASE, right_conforms);
    }

    // Map the sharp box onto the rounded box.
    let mut vertices = welder.points;
    if rounded {
        let lo = [-0.5 * w + re, -0.5 * h + re, -depth + re];
        let hi = [0.5 * w - re, 0.5 * h - re, -re];
        for p in &mut vertices {
            let q = [0, 1, 2].map(|a| p[a].clamp(lo[a], hi[a]));
            let dv = [p[0] - q[0], p[1] - q[1], p[2] - q[2]];
            let len = (dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2]).sqrt();
            if len > 1e-12 {
                let x0 = p[0] == 0.0;
                *p = [0, 1, 2].map(|a| q[a] + re * dv[a] / len);
                if x0 {
                    p[0] = 0.0;
                }
            }
        }
    }

    // Areas and radiator records.
    let factor = if model == Model::Half { 2.0 } else { 1.0 };
    let tri_area = |t: &[u32; 3]| {
        let [a, b, cc] = t.map(|i| vertices[i as usize]);
        let u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        let v = [cc[0] - a[0], cc[1] - a[1], cc[2] - a[2]];
        let n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
        0.5 * (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt()
    };
    let mut area_by_tag: HashMap<u32, f64> = HashMap::new();
    let mut max_edge: f64 = 0.0;
    for (t, &tag) in triangles.iter().zip(&tags) {
        *area_by_tag.entry(tag).or_default() += tri_area(t);
        for k in 0..3 {
            let (a, b) = (vertices[t[k] as usize], vertices[t[(k + 1) % 3] as usize]);
            max_edge = max_edge.max(((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt());
        }
    }
    let mut out_rads: Vec<BemRadiator> = Vec::new();
    let mut seen: Vec<u32> = Vec::new();
    for r in &rads {
        if seen.contains(&r.tag) {
            continue;
        }
        seen.push(r.tag);
        let group: Vec<&Rad> = rads.iter().filter(|q| q.tag == r.tag).collect();
        let area_mesh = area_by_tag.get(&r.tag).copied().unwrap_or(0.0) * factor * 1e-6;
        if area_mesh <= 0.0 {
            return Err(format!("{} (tag {}) has no triangles in the mesh", r.group(), r.tag));
        }
        let n = group.len() as f64;
        let centre = [0, 1, 2].map(|a| group.iter().map(|q| q.project_to_piston(q.centre)[a]).sum::<f64>() / n * 1e-3);
        out_rads.push(BemRadiator {
            tag: r.tag,
            name: r.group(),
            role: r.role,
            slot: r.slot,
            group: r.group(),
            area_design_m2: group.iter().map(|q| q.area_mm2).sum::<f64>() * 1e-6,
            area_mesh_m2: area_mesh,
            centre_m: centre,
            normal: r.recess.map_or([0.0, 0.0, if r.front { 1.0 } else { -1.0 }], |q| q.normal),
            count: group.len(),
            conforming: conforming.get(&r.tag).copied().unwrap_or(false),
        });
    }
    let radiator_triangles = tags.iter().filter(|&&t| t != TAG_RIGID).count();
    Ok(BemCabinet {
        stats: BemMeshStats { triangles: triangles.len(), vertices: vertices.len(), radiator_triangles, edge_mm, fine_mm: fine, max_edge_mm: max_edge, warnings },
        vertices,
        triangles,
        tags,
        symmetry: if model == Model::Half { "x" } else { "off" },
        radiators: out_rads,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::enclosure::presets;

    pub(super) fn bem_check(m: &BemCabinet) {
        let mesh = horn_bem::BemMesh {
            vertices: m.vertices.iter().map(|p| p.map(|c| c * 1e-3)).collect(),
            triangles: m.triangles.clone(),
            tags: m.tags.clone(),
        };
        let sym = if m.symmetry == "x" { horn_bem::Symmetry::X } else { horn_bem::Symmetry::Off };
        horn_bem::check_mesh(&mesh, sym).unwrap_or_else(|e| panic!("{e}"));
    }

    #[test]
    fn every_preset_is_closed_with_design_areas() {
        for p in presets::all() {
            let m = cabinet_bem_mesh(&p, 28.0).unwrap_or_else(|e| panic!("{}: {e}", p.name));
            bem_check(&m);
            for r in &m.radiators {
                let rel = r.area_mesh_m2 / r.area_design_m2 - 1.0;
                if r.conforming {
                    assert!(rel.abs() < 0.01, "{} {}: mesh {} design {}", p.name, r.name, r.area_mesh_m2, r.area_design_m2);
                }
            }
            assert_eq!(m.radiators.iter().filter(|r| r.role == "cone").count(), p.drivers.len(), "{}", p.name);
            assert!(m.stats.triangles > 500 && m.stats.triangles < 20_000, "{}: {}", p.name, m.stats.triangles);
        }
    }

    #[test]
    fn symmetry_choice_follows_the_drive_groups() {
        // Vertical stack on x = 0: half model.
        assert_eq!(cabinet_bem_mesh(&presets::two_woofer_vented(), 28.0).unwrap().symmetry, "x");
        // Two woofers side by side are different slots: full model.
        let mut d = presets::two_woofer_vented();
        d.cabinet.width = 480.0;
        d.drivers[0].x = -110.0;
        d.drivers[0].y = 100.0;
        d.drivers[1].x = 110.0;
        d.drivers[1].y = 100.0;
        d.sync();
        let m = cabinet_bem_mesh(&d, 28.0).unwrap();
        assert_eq!(m.symmetry, "off");
        bem_check(&m);
    }

    #[test]
    fn sharp_box_volume_and_rounded_box_area() {
        let mut d = presets::closed_10l();
        d.cabinet.edge_radius = 0.0;
        let m = cabinet_bem_mesh(&d, 28.0).unwrap();
        let c = &d.cabinet;
        let total: f64 = m.triangles.iter().map(|t| {
            let [a, b, cc] = t.map(|i| m.vertices[i as usize]);
            let u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
            let v = [cc[0] - a[0], cc[1] - a[1], cc[2] - a[2]];
            0.5 * ((u[1] * v[2] - u[2] * v[1]).powi(2) + (u[2] * v[0] - u[0] * v[2]).powi(2) + (u[0] * v[1] - u[1] * v[0]).powi(2)).sqrt()
        }).sum::<f64>() * if m.symmetry == "x" { 2.0 } else { 1.0 };
        let want = 2.0 * (c.width * c.height + c.width * c.depth + c.height * c.depth);
        assert!((total / want - 1.0).abs() < 1e-9, "{total} vs {want}");
    }

    #[test]
    fn rear_passive_radiator_is_on_the_back() {
        let m = cabinet_bem_mesh(&presets::pr_sub(), 28.0).unwrap();
        let port = m.radiators.iter().find(|r| r.role == "port").unwrap();
        assert_eq!(port.normal, [0.0, 0.0, -1.0]);
        bem_check(&m);
    }
}
