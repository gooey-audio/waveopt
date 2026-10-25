//! Meshes for the baffle-mounted waveguide family:
//! - [`bem_body`]: closed acoustic body (source disk + horn + baffle box,
//!   or the free-standing printed part), reduced by mirror symmetry.
//! - [`print_body`]: watertight printable solid (horn cavity, faceplate,
//!   self-supporting outer body, rear plate) plus mounting-hole specs.
//!
//! Units are millimetres; the throat is at z = 0 and the baffle plane at
//! z = depth.

use std::collections::BTreeMap;
use std::f64::consts::PI;

use horn_geometry::waveguide::design::{Ledge, MountMode, WaveguideDesign};
use horn_geometry::waveguide::shapes::{baffle_outline, plate_outline, Outline};
use horn_geometry::waveguide::surface::{interp, HornSurface};
use horn_geometry::waveguide::symmetry::{detect, Symmetry};
use serde::{Deserialize, Serialize};

use crate::loft::{cross, norm, sub, LoftMesh, Station, ThetaRange};
use crate::quality::{edge_report, size_stats, EdgeReport, SizeStats};

/// Physical tags used in BEM meshes.
pub const TAG_HORN: u32 = 1;
pub const TAG_SOURCE: u32 = 2;
pub const TAG_ENCLOSURE: u32 = 3;
/// Extra tags used by the print/preview body.
pub const TAG_FRONT: u32 = 4;
pub const TAG_OUTER: u32 = 5;
/// Enclosure preview tags (cabinet BEM meshes use 10+i / 20+j instead).
pub const TAG_CONE: u32 = 6;
pub const TAG_PORT: u32 = 7;

/// Target element sizes (mm) along the body.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct MeshSizing {
    pub throat: f64,
    pub mouth: f64,
    pub baffle: f64,
    pub rear: f64,
}

impl MeshSizing {
    /// Fast screening: graded like Ath/Boundary Lab defaults, coarser.
    pub fn quick() -> Self {
        Self { throat: 5.0, mouth: 11.0, baffle: 24.0, rear: 45.0 }
    }

    /// Finer screening mesh; frequency accuracy requires a mesh-convergence study.
    pub fn full() -> Self {
        Self { throat: 3.0, mouth: 6.5, baffle: 15.0, rear: 32.0 }
    }

    /// Smooth shading for the 3D preview.
    pub fn preview() -> Self {
        Self { throat: 2.5, mouth: 3.0, baffle: 6.0, rear: 10.0 }
    }

    /// Print/mould masters: facets stay under ~0.01 mm (p99) from the true
    /// surface, so casts and silicone moulds do not copy visible faceting.
    pub fn print() -> Self {
        Self { throat: 0.6, mouth: 0.6, baffle: 1.2, rear: 2.0 }
    }

    pub fn by_name(name: &str) -> Option<Self> {
        match name {
            "quick" => Some(Self::quick()),
            "full" => Some(Self::full()),
            "preview" => Some(Self::preview()),
            "print" => Some(Self::print()),
            _ => None,
        }
    }

    /// Scale all sizes (for coarse drag previews).
    pub fn scaled(self, k: f64) -> Self {
        Self { throat: self.throat * k, mouth: self.mouth * k, baffle: self.baffle * k, rear: self.rear * k }
    }
}

/// A tagged triangle mesh in millimetres.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaggedMesh {
    pub vertices: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
    pub tags: Vec<u32>,
    pub symmetry: Symmetry,
}

impl From<(LoftMesh, Symmetry)> for TaggedMesh {
    fn from((m, symmetry): (LoftMesh, Symmetry)) -> Self {
        Self { vertices: m.vertices, triangles: m.triangles, tags: m.tags, symmetry }
    }
}

impl TaggedMesh {
    pub fn edge_report(&self) -> EdgeReport {
        edge_report(&self.vertices, &self.triangles, Some(self.symmetry))
    }

    pub fn size_stats(&self) -> SizeStats {
        size_stats(&self.vertices, &self.triangles)
    }

    /// Signed volume (mm³) of the represented (reduced) solid.
    pub fn signed_volume(&self) -> f64 {
        let lm = LoftMesh { vertices: self.vertices.clone(), triangles: self.triangles.clone(), tags: vec![] };
        lm.signed_volume()
    }

    /// Convert into a legacy `HornMesh` (for STL/OBJ export).
    pub fn to_horn_mesh(&self) -> horn_geometry::types::HornMesh {
        use horn_geometry::types::{HornMesh, Triangle};
        use nalgebra::Point3;
        let mut m = HornMesh {
            vertices: self.vertices.iter().map(|v| Point3::new(v[0], v[1], v[2])).collect(),
            faces: self.triangles.iter().map(|t| Triangle { a: t[0] as usize, b: t[1] as usize, c: t[2] as usize }).collect(),
            normals: vec![],
            vertex_normals: None,
        };
        m.compute_face_normals();
        m
    }
}

/// Stations along a family of meridians `f(theta, u) -> (r, z)`, u in [0, 1],
/// spaced so that the longest meridian gets segments graded from `h0` to `h1`.
/// `cluster_end` concentrates the dense sampling near u = 1.
fn meridian_stations<F: Fn(f64, f64) -> (f64, f64)>(
    f: F,
    range: ThetaRange,
    h0: f64,
    h1: f64,
    cluster_end: bool,
) -> Vec<f64> {
    let n_theta = 16;
    let thetas: Vec<f64> = (0..n_theta)
        .map(|i| range.start + range.span() * (i as f64 + 0.5) / n_theta as f64)
        .collect();
    let m = 400;
    let us: Vec<f64> = (0..=m)
        .map(|i| {
            let u = i as f64 / m as f64;
            if cluster_end { 0.5 * u + 0.5 * (1.0 - (1.0 - u).powi(3)) } else { u }
        })
        .collect();
    let mut prev: Vec<(f64, f64)> = thetas.iter().map(|&t| f(t, 0.0)).collect();
    let mut cum = vec![0.0; us.len()];
    for i in 1..us.len() {
        let mut ds_max: f64 = 0.0;
        for (j, &t) in thetas.iter().enumerate() {
            let p = f(t, us[i]);
            ds_max = ds_max.max(((p.0 - prev[j].0).powi(2) + (p.1 - prev[j].1).powi(2)).sqrt());
            prev[j] = p;
        }
        cum[i] = cum[i - 1] + ds_max;
    }
    let total = cum[us.len() - 1];
    if total <= 1e-9 {
        return vec![0.0, 1.0];
    }
    let mut arc = vec![0.0];
    let mut s = 0.0;
    while s < total {
        s += (h0 + (h1 - h0) * (s / total)).max(1e-3);
        arc.push(s);
    }
    if arc.len() > 2 && (s - total) > 0.5 * (s - arc[arc.len() - 2]) {
        arc.pop();
    }
    let scale = total / arc.last().copied().unwrap();
    let mut out: Vec<f64> = arc.iter().map(|&a| interp(&cum, &us, a * scale)).collect();
    out[0] = 0.0;
    *out.last_mut().unwrap() = 1.0;
    out
}

/// Evenly spaced parameter values over [0, 1] with about `len / h` segments.
fn uniform_stations(len: f64, h: f64) -> Vec<f64> {
    let n = ((len / h.max(1e-6)).round() as usize).max(1);
    (0..=n).map(|i| i as f64 / n as f64).collect()
}

fn lerp(a: f64, b: f64, t: f64) -> f64 {
    a + (b - a) * t
}

fn polar(r: f64, theta: f64, z: f64) -> [f64; 3] {
    [r * theta.cos(), r * theta.sin(), z]
}

/// Self-supporting outer body radius r_out(z, theta) for printing
/// mouth-up (rear plate on the bed): grows by at most 45° per layer while
/// keeping `wall` around the cavity. Below `z_mount` a cylindrical boss
/// (at least 1 mm proud of the envelope) carries the driver inserts.
#[derive(Debug, Clone)]
pub struct OuterBody {
    n_theta: usize,
    zs: Vec<f64>,
    table: Vec<f64>,
    pub z_top: f64,
    pub z_bottom: f64,
    /// Driver boss radius and top height (None without driver holes). For a
    /// dome tweeter the boss carries the faceplate pocket and screw holes.
    pub mount: Option<(f64, f64)>,
}

impl OuterBody {
    pub fn new(d: &WaveguideDesign, surface: &HornSurface, n_theta: usize, n_z: usize) -> Self {
        let l = d.depth;
        let tp = d.faceplate.thickness;
        let tb = d.rear_thickness();
        let wall = d.print.wall;
        let plate = plate_outline(d);
        let z_bottom = -tb;
        let z_top = match d.print.ledge {
            Ledge::Flat => l - tp,
            Ledge::Chamfer => l,
        };
        let zs: Vec<f64> = (0..n_z).map(|i| z_bottom + (z_top - z_bottom) * i as f64 / (n_z - 1) as f64).collect();
        let drv = &d.print.driver;
        let mount = if d.is_dome() {
            // The boss holds the tweeter pocket and the screw holes above it.
            let tw = &d.print.tweeter;
            let screws = if tw.screw_count > 0 && tw.screw_diameter > 0.0 { tw.screw_depth } else { 0.0 };
            let z_mount = (z_bottom + tw.pocket_depth + screws + wall).min(z_top - 1.0);
            let r_screws = 0.5 * tw.screw_circle + 0.5 * tw.screw_diameter + wall;
            Some(((d.pocket_radius() + wall).max(r_screws), z_mount))
        } else if drv.bolt_count > 0 && drv.hole_diameter > 0.0 {
            let z_mount = (z_bottom + drv.hole_depth + wall).min(z_top - 1.0);
            Some((0.5 * drv.bolt_circle + 0.5 * drv.hole_diameter + wall, z_mount))
        } else {
            None
        };
        let mut table = vec![0.0; n_theta * n_z];
        for it in 0..n_theta {
            let theta = it as f64 * 2.0 * PI / n_theta as f64;
            let plate_r = plate.radius(theta);
            let mut req: Vec<f64> = zs
                .iter()
                .map(|&z| if z <= 0.0 { surface.r0 + wall } else if z <= l - tp { surface.radius(z, theta) + wall } else { plate_r })
                .collect();
            for i in (0..n_z - 1).rev() {
                let dz = zs[i + 1] - zs[i];
                req[i] = req[i].max(req[i + 1] - dz);
            }
            for (i, r) in req.iter().enumerate() {
                table[it * n_z + i] = r.min(plate_r);
            }
        }
        Self { n_theta, zs, table, z_top, z_bottom, mount }
    }

    /// Envelope radius ignoring the driver boss.
    pub fn upper(&self, z: f64, theta: f64) -> f64 {
        let n_z = self.zs.len();
        let fz = ((z - self.z_bottom) / (self.z_top - self.z_bottom) * (n_z - 1) as f64).clamp(0.0, (n_z - 1) as f64);
        let iz = (fz.floor() as usize).min(n_z - 2);
        let tz = fz - iz as f64;
        let ft = theta.rem_euclid(2.0 * PI) / (2.0 * PI) * self.n_theta as f64;
        let it = ft.floor() as usize % self.n_theta;
        let it1 = (it + 1) % self.n_theta;
        let tt = ft - ft.floor();
        let v = |a: usize, b: usize| self.table[a * n_z + b];
        let r0 = lerp(v(it, iz), v(it, iz + 1), tz);
        let r1 = lerp(v(it1, iz), v(it1, iz + 1), tz);
        lerp(r0, r1, tt)
    }

    /// Boss radius at azimuth theta below z_mount.
    pub fn boss(&self, z: f64, theta: f64) -> f64 {
        match self.mount {
            Some((rm, _)) => (self.upper(z, theta) + 1.0).max(rm),
            None => self.upper(z, theta),
        }
    }

    /// Outer radius including the driver boss.
    pub fn radius(&self, z: f64, theta: f64) -> f64 {
        match self.mount {
            Some((_, zm)) if z <= zm => self.boss(z, theta),
            _ => self.upper(z, theta),
        }
    }
}

/// Throat source plus horn wall. Returns the rim station.
fn source_and_horn(m: &mut LoftMesh, d: &WaveguideDesign, s: &HornSurface, range: ThetaRange, sz: &MeshSizing, min_seg: usize) -> Station {
    if d.is_dome() {
        let throat = dome_source(m, d, s, range, sz, min_seg);
        return horn_from(m, s, range, sz, min_seg, throat);
    }
    let r0 = s.r0;
    let pole = m.pole([0.0, 0.0, 0.0]);
    let n_disk = ((r0 / sz.throat).round() as usize).max(1);
    let mut prev = pole;
    for i in 1..n_disk {
        let rho = r0 * i as f64 / n_disk as f64;
        let ring = m.ring(range, sz.throat, min_seg, |t| polar(rho, t, 0.0));
        m.stitch(&prev, &ring, range, TAG_SOURCE);
        prev = ring;
    }
    let throat = m.ring(range, sz.throat, min_seg, |t| s.point(0.0, t));
    m.stitch(&prev, &throat, range, TAG_SOURCE);
    horn_from(m, s, range, sz, min_seg, throat)
}

/// Dome tweeter seen from the throat: a spherical-cap dome (the source)
/// recessed below the tweeter's front face, the rigid face out to the
/// throat radius, and a short rigid bore up to z = 0. Returns the throat ring.
fn dome_source(m: &mut LoftMesh, d: &WaveguideDesign, s: &HornSurface, range: ThetaRange, sz: &MeshSizing, min_seg: usize) -> Station {
    let tw = &d.print.tweeter;
    let r0 = s.r0;
    let a = d.source_radius();
    let h = tw.dome_height;
    let z_face = -tw.land;
    let z_base = z_face - tw.dome_recess;
    // Cap of base radius a and height h on a sphere of radius rs.
    let rs = (a * a + h * h) / (2.0 * h);
    let zc = z_base + h - rs;
    let phi_max = (a / rs).clamp(-1.0, 1.0).asin();
    let phi_max = if h > rs { PI - phi_max } else { phi_max };
    let n_cap = ((rs * phi_max / sz.throat).round() as usize).max(2);
    let mut prev = m.pole([0.0, 0.0, zc + rs]);
    for i in 1..=n_cap {
        let phi = phi_max * i as f64 / n_cap as f64;
        let (rho, z) = if i == n_cap { (a, z_base) } else { (rs * phi.sin(), zc + rs * phi.cos()) };
        let ring = m.ring(range, sz.throat, min_seg, |t| polar(rho, t, z));
        m.stitch(&prev, &ring, range, TAG_SOURCE);
        prev = ring;
    }
    // Rigid wall from the dome base up to the face, the face out to the
    // throat radius, then the bore.
    let mut segs: Vec<(f64, f64)> = vec![(a, z_base)];
    let mut push = |r: f64, z: f64| {
        let (lr, lz) = *segs.last().unwrap();
        if (r - lr).hypot(z - lz) > 1e-6 {
            segs.push((r, z));
        }
    };
    push(a, z_face);
    push(r0, z_face);
    push(r0, 0.0);
    for w in segs.windows(2) {
        let ((r1, z1), (r2, z2)) = (w[0], w[1]);
        let len = (r2 - r1).hypot(z2 - z1);
        let st = uniform_stations(len, sz.throat);
        for (k, &u) in st.iter().enumerate().skip(1) {
            let (r, z) = (lerp(r1, r2, u), lerp(z1, z2, u));
            let last = k == st.len() - 1 && z2 == 0.0 && r2 == r0;
            let ring = if last {
                m.ring(range, sz.throat, min_seg, |t| s.point(0.0, t))
            } else if len < 0.75 * sz.throat {
                m.ring_like(&prev, range, sz.throat, min_seg, |t| polar(r, t, z))
            } else {
                m.ring(range, sz.throat, min_seg, |t| polar(r, t, z))
            };
            m.stitch(&prev, &ring, range, TAG_HORN);
            prev = ring;
        }
    }
    prev
}

fn horn_from(m: &mut LoftMesh, s: &HornSurface, range: ThetaRange, sz: &MeshSizing, min_seg: usize, throat: Station) -> Station {
    let l = s.length;
    let stations = meridian_stations(|t, u| (s.radius(u * l, t), u * l), range, sz.throat, sz.mouth, true);
    let mut prev = throat;
    for (k, &u) in stations.iter().enumerate().skip(1) {
        let h = lerp(sz.throat, sz.mouth, k as f64 / (stations.len() - 1) as f64);
        let z = u * l;
        let ring = m.ring(range, h, min_seg, |t| s.point(z, t));
        m.stitch(&prev, &ring, range, TAG_HORN);
        prev = ring;
    }
    prev
}

/// Flat annulus at height z between two outlines given as radius functions.
fn annulus<A: Fn(f64) -> f64, B: Fn(f64) -> f64>(
    m: &mut LoftMesh,
    from: Station,
    ra: A,
    rb: B,
    z: f64,
    range: ThetaRange,
    h0: f64,
    h1: f64,
    min_seg: usize,
    tag: u32,
) -> Station {
    let n_probe = 64;
    let width = (0..n_probe)
        .map(|i| {
            let t = range.start + range.span() * (i as f64 + 0.5) / n_probe as f64;
            (rb(t) - ra(t)).abs()
        })
        .fold(0.0, f64::max);
    if width < 0.75 * h0.min(h1) {
        // Narrow band: one quad strip with matching azimuths.
        let ring = m.ring_like(&from, range, h1, min_seg, |t| polar(rb(t), t, z));
        m.stitch(&from, &ring, range, tag);
        return ring;
    }
    let stations = meridian_stations(|t, u| (lerp(ra(t), rb(t), u), z), range, h0, h1, false);
    let mut prev = from;
    for (k, &u) in stations.iter().enumerate().skip(1) {
        let h = lerp(h0, h1, k as f64 / (stations.len() - 1) as f64);
        let ring = m.ring(range, h, min_seg, |t| polar(lerp(ra(t), rb(t), u), t, z));
        m.stitch(&prev, &ring, range, tag);
        prev = ring;
    }
    prev
}

/// Closed BEM body for a design. Model is reduced by the detected symmetry.
pub fn bem_body(d: &WaveguideDesign, sizing: &MeshSizing) -> TaggedMesh {
    let symmetry = detect(d);
    let (a, b) = symmetry.theta_range();
    let range = if symmetry.is_closed_loop() { ThetaRange::full() } else { ThetaRange::open(a, b) };
    let min_seg = if symmetry.is_closed_loop() { 8 } else { 8 / symmetry.factor().max(1) * 2 };
    let s = HornSurface::new(d);
    let mut m = LoftMesh::new();
    let rim = source_and_horn(&mut m, d, &s, range, sizing, min_seg);
    let l = d.depth;
    match d.mount.mode {
        MountMode::Baffle => {
            let mt = &d.mount;
            let re = mt.edge_radius.max(0.0);
            let outline = baffle_outline(d);
            let inner = outline.offset(-re);
            let mut prev = annulus(
                &mut m,
                rim,
                |t| s.rim.radius(t),
                |t| inner.radius(t),
                l,
                range,
                sizing.mouth,
                sizing.baffle,
                min_seg,
                TAG_ENCLOSURE,
            );
            let hb = sizing.baffle;
            if re > 0.5 {
                let nf = ((0.5 * PI * re / hb).ceil() as usize).max(2);
                for i in 1..=nf {
                    let phi = 0.5 * PI * i as f64 / nf as f64;
                    let o = outline.offset(-re + re * phi.sin());
                    let z = l - re * (1.0 - phi.cos());
                    let ring = m.ring(range, hb, min_seg, |t| o_point(&o, t, z));
                    m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
                    prev = ring;
                }
            }
            let z_side0 = l - re;
            let z_side1 = l - mt.box_depth + re;
            let side = uniform_stations(z_side0 - z_side1, 0.5 * (hb + sizing.rear));
            for (k, &u) in side.iter().enumerate().skip(1) {
                let z = lerp(z_side0, z_side1, u);
                let h = lerp(hb, sizing.rear, k as f64 / (side.len() - 1) as f64);
                let ring = m.ring(range, h, min_seg, |t| o_point(&outline, t, z));
                m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
                prev = ring;
            }
            let z_back = l - mt.box_depth;
            if re > 0.5 {
                let nf = ((0.5 * PI * re / sizing.rear).ceil() as usize).max(2);
                for i in 1..=nf {
                    let phi = 0.5 * PI * i as f64 / nf as f64;
                    let o = outline.offset(-re * (1.0 - phi.cos()));
                    let z = z_back + re - re * phi.sin();
                    let ring = m.ring(range, sizing.rear, min_seg, |t| o_point(&o, t, z));
                    m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
                    prev = ring;
                }
            }
            let rear_len = inner.half_extents().0.max(inner.half_extents().1);
            let rear = uniform_stations(rear_len, sizing.rear);
            for (k, &u) in rear.iter().enumerate().skip(1) {
                let f = 1.0 - u;
                if k == rear.len() - 1 {
                    let pole = m.pole([0.0, 0.0, z_back]);
                    m.stitch(&prev, &pole, range, TAG_ENCLOSURE);
                    break;
                }
                let ring = m.ring(range, sizing.rear, min_seg, |t| polar(f * inner.radius(t), t, z_back));
                m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
                prev = ring;
            }
        }
        MountMode::Free => {
            let outer = OuterBody::new(d, &s, 192, 110);
            let prev = plate_and_outer(&mut m, d, &s, &outer, rim, range, sizing, min_seg, TAG_ENCLOSURE, TAG_ENCLOSURE);
            // Rear face closes to a pole: the driver body fills the bore
            // (and the tweeter fills its pocket).
            let zb = outer.z_bottom;
            let rmax = (0..32).map(|i| outer.radius(zb, i as f64 * PI / 16.0)).fold(0.0, f64::max);
            let rear = uniform_stations(rmax, sizing.rear.min(sizing.baffle));
            let mut prev = prev;
            for (k, &u) in rear.iter().enumerate().skip(1) {
                if k == rear.len() - 1 {
                    let pole = m.pole([0.0, 0.0, zb]);
                    m.stitch(&prev, &pole, range, TAG_ENCLOSURE);
                    break;
                }
                let f = 1.0 - u;
                let ring = m.ring(range, sizing.baffle, min_seg, |t| polar(f * outer.radius(zb, t), t, zb));
                m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
                prev = ring;
            }
        }
    }
    m.orient_outward();
    (m, symmetry).into()
}

fn o_point(o: &Outline, t: f64, z: f64) -> [f64; 3] {
    polar(o.radius(t), t, z)
}

/// Faceplate front, plate edge, optional ledge and the outer body down to
/// the rear plane. Returns the last ring (at z = z_bottom).
#[allow(clippy::too_many_arguments)]
fn plate_and_outer(
    m: &mut LoftMesh,
    d: &WaveguideDesign,
    s: &HornSurface,
    outer: &OuterBody,
    rim: Station,
    range: ThetaRange,
    sz: &MeshSizing,
    min_seg: usize,
    tag_front: u32,
    tag_outer: u32,
) -> Station {
    let l = d.depth;
    let tp = d.faceplate.thickness;
    let plate = plate_outline(d);
    let hb = sz.baffle;
    let mut prev = annulus(m, rim, |t| s.rim.radius(t), |t| plate.radius(t), l, range, sz.mouth, hb, min_seg, tag_front);
    // Plate edge.
    for (k, &u) in uniform_stations(tp, hb).iter().enumerate().skip(1) {
        let _ = k;
        let z = l - u * tp;
        let ring = m.ring(range, hb, min_seg, |t| polar(plate.radius(t), t, z));
        m.stitch(&prev, &ring, range, tag_outer);
        prev = ring;
    }
    let zl = l - tp;
    if d.print.ledge == Ledge::Flat {
        prev = annulus(m, prev, |t| plate.radius(t), |t| outer.radius(zl, t), zl, range, hb, hb, min_seg, tag_outer);
    }
    // Outer body descending from the ledge to the driver boss (if any),
    // a flat shelf out to the boss, then the boss down to z_bottom.
    let z_split = outer.mount.map(|(_, zm)| zm).unwrap_or(outer.z_bottom);
    let descend = |m: &mut LoftMesh, mut prev: Station, z0: f64, z1: f64, f: &dyn Fn(f64, f64) -> f64| {
        let st = meridian_stations(|t, u| { let z = lerp(z0, z1, u); (f(z, t), z) }, range, hb, sz.rear, false);
        for (k, &u) in st.iter().enumerate().skip(1) {
            let z = lerp(z0, z1, u);
            let h = lerp(hb, sz.rear, k as f64 / (st.len() - 1) as f64);
            let ring = m.ring(range, h, min_seg, |t| polar(f(z, t), t, z));
            m.stitch(&prev, &ring, range, tag_outer);
            prev = ring;
        }
        prev
    };
    let upper = |z: f64, t: f64| outer.upper(z, t);
    prev = descend(m, prev, zl, z_split, &upper);
    if outer.mount.is_some() {
        prev = annulus(m, prev, |t| outer.upper(z_split, t), |t| outer.boss(z_split, t), z_split, range, hb, hb, min_seg, tag_outer);
        let boss = |z: f64, t: f64| outer.boss(z, t);
        prev = descend(m, prev, z_split, outer.z_bottom, &boss);
    }
    prev
}

/// A cylindrical hole to subtract from the print body.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HoleSpec {
    pub kind: String,
    pub center: [f64; 2],
    pub z0: f64,
    pub z1: f64,
    pub diameter: f64,
    /// Countersink (top diameter, depth) at z1.
    pub countersink: Option<[f64; 2]>,
}

/// Printable solid plus hole specifications and a printability report.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PrintBody {
    pub mesh: TaggedMesh,
    pub holes: Vec<HoleSpec>,
    pub report: PrintReport,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PrintReport {
    pub size_mm: [f64; 3],
    pub volume_cm3: f64,
    pub surface_cm2: f64,
    /// Estimated filament (PLA, 3 perimeters ~1.2 mm, 20% infill).
    pub est_grams: f64,
    pub fits_bed: bool,
    /// Downward-facing area steeper than 45° (printed mouth-up), excluding the bed face.
    pub overhang_area_cm2: f64,
    /// Overhang area on the acoustic (horn) surface.
    pub horn_overhang_area_cm2: f64,
    pub watertight: bool,
    pub notes: Vec<String>,
}

/// Watertight printable solid (full model, no symmetry reduction).
pub fn print_body(d: &WaveguideDesign, sizing: &MeshSizing) -> PrintBody {
    let s = HornSurface::new(d);
    let range = ThetaRange::full();
    let min_seg = 16;
    let outer = OuterBody::new(d, &s, 192, 110);
    let mut m = LoftMesh::new();
    let tb = d.rear_thickness();
    let r0 = s.r0;
    // A dome tweeter's faceplate nests in a pocket; the bore starts at its
    // front face (the pocket ceiling).
    let pocket = if d.is_dome() { Some((d.pocket_radius(), -d.print.tweeter.land)) } else { None };
    let z_bore = pocket.map(|(_, zc)| zc).unwrap_or(-tb);
    let flush = z_bore > -1e-6;
    let bore_bottom = if flush {
        m.ring(range, sizing.throat, min_seg, |t| s.point(0.0, t))
    } else {
        m.ring(range, sizing.throat, min_seg, |t| polar(r0, t, z_bore))
    };
    let mut prev = bore_bottom.clone();
    let bore = if flush { vec![0.0] } else { uniform_stations(-z_bore, sizing.throat) };
    for (k, &u) in bore.iter().enumerate().skip(1) {
        let z = z_bore - u * z_bore;
        let ring = if k == bore.len() - 1 {
            m.ring(range, sizing.throat, min_seg, |t| s.point(0.0, t))
        } else {
            m.ring(range, sizing.throat, min_seg, |t| polar(r0, t, z))
        };
        m.stitch(&prev, &ring, range, TAG_HORN);
        prev = ring;
    }
    let rim = horn_from(&mut m, &s, range, sizing, min_seg, prev);
    let last = plate_and_outer(&mut m, d, &s, &outer, rim, range, sizing, min_seg, TAG_FRONT, TAG_OUTER);
    // Rear face back to the bore (via the tweeter pocket, if any).
    let zb = outer.z_bottom;
    let rmax = (0..32).map(|i| outer.radius(zb, i as f64 * PI / 16.0)).fold(0.0, f64::max);
    let mut prev = last;
    let r_in = pocket.map(|(rp, _)| rp).unwrap_or(r0);
    let rear = uniform_stations(rmax - r_in, sizing.baffle);
    let n_rear = if pocket.is_some() { rear.len() } else { rear.len().saturating_sub(1) };
    for &u in rear.iter().take(n_rear).skip(1) {
        // The pocket edge is sampled finely: it locates the tweeter.
        let h = if u == 1.0 { sizing.throat } else { sizing.baffle };
        let ring = m.ring(range, h, min_seg, |t| polar(lerp(outer.radius(zb, t), r_in, u), t, zb));
        m.stitch(&prev, &ring, range, TAG_OUTER);
        prev = ring;
    }
    if let Some((rp, zc)) = pocket {
        for &u in uniform_stations(zc - zb, sizing.throat).iter().skip(1) {
            let ring = m.ring_like(&prev, range, sizing.throat, min_seg, |t| polar(rp, t, lerp(zb, zc, u)));
            m.stitch(&prev, &ring, range, TAG_OUTER);
            prev = ring;
        }
        let ceiling = uniform_stations(rp - r0, sizing.throat);
        for &u in ceiling.iter().take(ceiling.len() - 1).skip(1) {
            let ring = m.ring(range, sizing.throat, min_seg, |t| polar(lerp(rp, r0, u), t, zc));
            m.stitch(&prev, &ring, range, TAG_OUTER);
            prev = ring;
        }
    }
    m.stitch(&prev, &bore_bottom, range, TAG_OUTER);
    m.orient_outward();

    let mesh: TaggedMesh = (m, Symmetry::Off).into();
    let holes = mounting_holes(d);
    let report = print_report(d, &mesh, &holes);
    PrintBody { mesh, holes, report }
}

/// Faceplate screw holes plus driver insert holes or tweeter screw holes.
pub fn mounting_holes(d: &WaveguideDesign) -> Vec<HoleSpec> {
    let mut holes = Vec::new();
    let l = d.depth;
    let fp = &d.faceplate;
    if fp.hole_count > 0 && fp.hole_diameter > 0.0 {
        let plate = plate_outline(d);
        let inset = plate.offset(-fp.hole_inset);
        for c in hole_positions(&inset, fp.hole_count as usize) {
            holes.push(HoleSpec {
                kind: "faceplate".into(),
                center: c,
                z0: -d.rear_thickness() - 1.0,
                z1: l + 1.0,
                diameter: fp.hole_diameter,
                countersink: if fp.countersink { Some([2.0 * fp.hole_diameter, fp.hole_diameter]) } else { None },
            });
        }
    }
    let drv = &d.print.driver;
    if d.is_dome() {
        let tw = &d.print.tweeter;
        let zc = -tw.land;
        if tw.screw_count > 0 && tw.screw_diameter > 0.0 {
            for i in 0..tw.screw_count {
                let a = tw.screw_angle_deg.to_radians() + 2.0 * PI * i as f64 / tw.screw_count as f64;
                let r = 0.5 * tw.screw_circle;
                holes.push(HoleSpec {
                    kind: "tweeter".into(),
                    center: [r * a.cos(), r * a.sin()],
                    z0: zc - 1.0,
                    z1: zc + tw.screw_depth,
                    diameter: tw.screw_diameter,
                    countersink: None,
                });
            }
        }
    } else if drv.bolt_count > 0 && drv.hole_diameter > 0.0 {
        for i in 0..drv.bolt_count {
            let a = drv.angle_deg.to_radians() + 2.0 * PI * i as f64 / drv.bolt_count as f64;
            let r = 0.5 * drv.bolt_circle;
            holes.push(HoleSpec {
                kind: "driver".into(),
                center: [r * a.cos(), r * a.sin()],
                z0: -d.rear_thickness() - 1.0,
                z1: -d.rear_thickness() + drv.hole_depth,
                diameter: drv.hole_diameter,
                countersink: None,
            });
        }
    }
    holes
}

/// Hole centres on an outline: corners first for rectangles, then evenly
/// along the edges; equal arc length otherwise. Mirror-symmetric layouts.
fn hole_positions(o: &Outline, n: usize) -> Vec<[f64; 2]> {
    if let Outline::RoundedRect { cx, cy, hw, hh, r } = *o {
        if n >= 4 && n % 2 == 0 {
            let (kx, ky) = (hw - r * (1.0 - std::f64::consts::FRAC_1_SQRT_2), hh - r * (1.0 - std::f64::consts::FRAC_1_SQRT_2));
            let mut pts = vec![[cx + kx, cy + ky], [cx - kx, cy + ky], [cx - kx, cy - ky], [cx + kx, cy - ky]];
            let extra = n - 4;
            // Split the remaining pairs between horizontal and vertical edges.
            let pairs = extra / 2;
            let w_share = hw / (hw + hh);
            let nw = ((pairs as f64) * w_share).round() as usize;
            let nh = pairs - nw;
            for i in 0..nw {
                let x = -kx + 2.0 * kx * (i + 1) as f64 / (nw + 1) as f64;
                pts.push([cx + x, cy + hh]);
                pts.push([cx + x, cy - hh]);
            }
            for i in 0..nh {
                let y = -ky + 2.0 * ky * (i + 1) as f64 / (nh + 1) as f64;
                pts.push([cx + hw, cy + y]);
                pts.push([cx - hw, cy + y]);
            }
            return pts;
        }
    }
    let total = o.perimeter(0.0, 2.0 * PI);
    let m = 2048;
    let mut cum = vec![0.0];
    let mut ts = vec![0.0];
    let mut prev = o.point(0.0);
    for i in 1..=m {
        let t = 2.0 * PI * i as f64 / m as f64;
        let p = o.point(t);
        cum.push(cum.last().unwrap() + ((p[0] - prev[0]).powi(2) + (p[1] - prev[1]).powi(2)).sqrt());
        ts.push(t);
        prev = p;
    }
    (0..n)
        .map(|k| {
            let target = total * (k as f64 + 0.5) / n as f64;
            o.point(interp(&cum, &ts, target))
        })
        .collect()
}

fn print_report(d: &WaveguideDesign, mesh: &TaggedMesh, holes: &[HoleSpec]) -> PrintReport {
    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for v in &mesh.vertices {
        for k in 0..3 {
            lo[k] = lo[k].min(v[k]);
            hi[k] = hi[k].max(v[k]);
        }
    }
    let size = [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]];
    let zb = lo[2];
    let mut area = 0.0;
    let mut over = 0.0;
    let mut horn_over = 0.0;
    let lim = -(45f64.to_radians().sin());
    for (t, &tag) in mesh.triangles.iter().zip(&mesh.tags) {
        let a = mesh.vertices[t[0] as usize];
        let b = mesh.vertices[t[1] as usize];
        let c = mesh.vertices[t[2] as usize];
        let n = cross(sub(b, a), sub(c, a));
        let ar = 0.5 * norm(n);
        area += ar;
        if ar <= 0.0 {
            continue;
        }
        let nz = n[2] / (2.0 * ar);
        let on_bed = (a[2] - zb).abs() < 1e-6 && (b[2] - zb).abs() < 1e-6 && (c[2] - zb).abs() < 1e-6;
        if nz < lim && !on_bed {
            over += ar;
            if tag == TAG_HORN {
                horn_over += ar;
            }
        }
    }
    let volume = mesh.signed_volume();
    let shell = (area * 1.2).min(volume);
    let grams = 1.24e-3 * (shell + 0.2 * (volume - shell));
    let bed = d.print.bed;
    let fits_bed = ((size[0] <= bed[0] && size[1] <= bed[1]) || (size[0] <= bed[1] && size[1] <= bed[0])) && size[2] <= bed[2];
    let mut notes = Vec::new();
    let watertight = mesh.edge_report().is_closed();
    if !watertight {
        notes.push("Mesh is not watertight; please report this design.".into());
    }
    if horn_over > 1.0 {
        notes.push(format!(
            "{:.1} cm² of the horn surface overhangs more than 45° when printed mouth-up. Check where the wall pinches.",
            horn_over / 100.0
        ));
    }
    if d.print.ledge == Ledge::Flat && over - horn_over > 1.0 {
        notes.push("The flat ledge under the faceplate needs supports, but only on non-acoustic surfaces. Alternatively choose the 45° chamfer ledge and chamfer the baffle cutout to match.".into());
    }
    let r0 = d.throat_radius();
    let drv = &d.print.driver;
    if d.is_dome() {
        let tw = &d.print.tweeter;
        let rp = d.pocket_radius();
        if tw.screw_count > 0 {
            let (r_in, r_out) = (0.5 * tw.screw_circle - 0.5 * tw.screw_diameter, 0.5 * tw.screw_circle + 0.5 * tw.screw_diameter);
            if r_in < r0 + 1.0 {
                notes.push("Tweeter screw holes cut into the throat bore. Check the screw circle.".into());
            }
            if r_out > rp {
                notes.push("Tweeter screw holes lie outside the faceplate pocket. Check the screw circle and faceplate diameter.".into());
            }
        }
        if 2.0 * rp > size[0].min(size[1]) - 2.0 {
            notes.push("The tweeter pocket is wider than the part. Increase the flange or check the faceplate diameter.".into());
        }
        notes.push(format!(
            "The tweeter pocket ceiling is a {:.0} mm bridge when printed rear-down. It is not acoustic; most printers bridge it cleanly, or add supports.",
            rp - r0
        ));
    } else if drv.bolt_count > 0 && 0.5 * drv.bolt_circle - 0.5 * drv.hole_diameter < r0 + 1.0 {
        notes.push("Driver bolt holes cut into the throat bore. Increase the bolt circle.".into());
    }
    if holes.iter().any(|h| h.kind == "faceplate") && d.faceplate.margin < d.faceplate.hole_inset + 0.5 * d.faceplate.hole_diameter + 1.0 {
        notes.push("Faceplate holes are too close to the rim. Increase the margin or reduce the hole inset.".into());
    }
    if !fits_bed {
        notes.push(format!("At {:.0}×{:.0}×{:.0} mm the part does not fit the build volume.", size[0], size[1], size[2]));
    }
    PrintReport {
        size_mm: size,
        volume_cm3: volume / 1000.0,
        surface_cm2: area / 100.0,
        est_grams: grams,
        fits_bed,
        overhang_area_cm2: over / 100.0,
        horn_overhang_area_cm2: horn_over / 100.0,
        watertight,
        notes,
    }
}

/// The BEM body plus what a solve needs around it (mm): the JSON the studio
/// gets from `horn-cli wg bem` and, in the browser, from horn-wasm.
pub fn bem_payload(d: &WaveguideDesign, sizing: &MeshSizing, mesh: &TaggedMesh) -> serde_json::Value {
    serde_json::json!({
        "units": "mm",
        "depth": d.depth,
        "throat_radius": d.throat_radius(),
        // Radius of the driven surface (the dome base for a tweeter).
        "source_radius": d.source_radius(),
        "sizing": sizing,
        "summary": bem_summary(mesh),
        "mesh": mesh,
    })
}

/// Mesh statistics for a BEM body at a sizing, cheap to show in the UI.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BemSummary {
    pub symmetry: Symmetry,
    pub triangles: usize,
    pub vertices: usize,
    pub source_triangles: usize,
    pub closed: bool,
    pub min_shape_ratio: f64,
    pub max_edge_mm: f64,
    /// Actual longest triangle edge for each physical tag, not target sizing.
    pub max_edge_mm_by_tag: BTreeMap<u32, f64>,
}

pub fn bem_summary(mesh: &TaggedMesh) -> BemSummary {
    let st = mesh.size_stats();
    let mut max_edge_mm_by_tag = BTreeMap::<u32, f64>::new();
    for (t, &tag) in mesh.triangles.iter().zip(&mesh.tags) {
        let a = mesh.vertices[t[0] as usize];
        let b = mesh.vertices[t[1] as usize];
        let c = mesh.vertices[t[2] as usize];
        let longest = norm(sub(b, a)).max(norm(sub(c, b))).max(norm(sub(a, c)));
        let max_edge = max_edge_mm_by_tag.entry(tag).or_default();
        *max_edge = max_edge.max(longest);
    }
    BemSummary {
        symmetry: mesh.symmetry,
        triangles: mesh.triangles.len(),
        vertices: mesh.vertices.len(),
        source_triangles: mesh.tags.iter().filter(|&&t| t == TAG_SOURCE).count(),
        closed: mesh.edge_report().is_closed(),
        min_shape_ratio: st.min_shape_ratio,
        max_edge_mm: st.max_edge,
        max_edge_mm_by_tag,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::waveguide::presets;

    #[test]
    fn summary_measures_longest_edges_by_tag() {
        let mesh = TaggedMesh {
            vertices: vec![[0.0, 0.0, 0.0], [3.0, 0.0, 0.0], [0.0, 4.0, 0.0], [0.0, 0.0, 12.0]],
            triangles: vec![[0, 1, 2], [0, 2, 3], [0, 1, 2]],
            tags: vec![TAG_HORN, TAG_HORN, TAG_SOURCE],
            symmetry: Symmetry::Off,
        };
        let summary = bem_summary(&mesh);
        assert_eq!(summary.max_edge_mm_by_tag.len(), 2);
        assert_eq!(summary.max_edge_mm_by_tag[&TAG_HORN], 160f64.sqrt());
        assert_eq!(summary.max_edge_mm_by_tag[&TAG_SOURCE], 5.0);
        assert_eq!(summary.max_edge_mm, summary.max_edge_mm_by_tag[&TAG_HORN]);
    }

    #[test]
    fn bem_bodies_are_closed_and_outward() {
        for d in presets::all() {
            for mode in [MountMode::Baffle, MountMode::Free] {
                let mut d = d.clone();
                d.mount.mode = mode;
                let m = bem_body(&d, &MeshSizing::quick());
                let rep = m.edge_report();
                assert!(rep.is_closed(), "{} {:?}: {:?}", d.name, mode, rep);
                assert!(m.signed_volume() > 0.0, "{}", d.name);
                assert!(m.tags.iter().any(|&t| t == TAG_SOURCE));
                let st = m.size_stats();
                assert_eq!(st.slivers, 0, "{} {:?} slivers, min ratio {}", d.name, mode, st.min_shape_ratio);
                // Source disk normals point +z (into the horn air).
                for (t, &tag) in m.triangles.iter().zip(&m.tags) {
                    if tag == TAG_SOURCE {
                        let a = m.vertices[t[0] as usize];
                        let n = cross(sub(m.vertices[t[1] as usize], a), sub(m.vertices[t[2] as usize], a));
                        assert!(n[2] > 0.0, "{}: source normal {:?}", d.name, n);
                    }
                }
            }
        }
    }

    #[test]
    fn symmetry_planes_hold_exact_vertices() {
        let d = presets::tritonia_like();
        let m = bem_body(&d, &MeshSizing::quick());
        assert_eq!(m.symmetry, Symmetry::Xy);
        for v in &m.vertices {
            assert!(v[0] >= -1e-9 && v[1] >= -1e-9, "vertex outside quadrant {v:?}");
        }
    }

    #[test]
    fn print_bodies_are_watertight() {
        for d in presets::all() {
            for ledge in [Ledge::Flat, Ledge::Chamfer] {
                let mut d = d.clone();
                d.print.ledge = ledge;
                let p = print_body(&d, &MeshSizing::quick());
                assert!(p.report.watertight, "{} {:?}: {:?}", d.name, ledge, p.mesh.edge_report());
                assert!(p.report.volume_cm3 > 10.0, "{}", d.name);
                assert_eq!(p.mesh.size_stats().slivers, 0, "{} slivers", d.name);
            }
        }
    }

    #[test]
    fn tritonia_print_has_expected_holes_and_size() {
        let d = presets::tritonia_like();
        let p = print_body(&d, &MeshSizing::quick());
        assert_eq!(p.holes.iter().filter(|h| h.kind == "faceplate").count(), 8);
        assert_eq!(p.holes.iter().filter(|h| h.kind == "driver").count(), 2);
        assert!((p.report.size_mm[0] - 208.0).abs() < 0.5, "{:?}", p.report.size_mm);
        assert!((p.report.size_mm[2] - (d.depth + d.print.rear_thickness)).abs() < 1e-6);
        assert!(p.report.horn_overhang_area_cm2 < 0.5, "{:?}", p.report);
    }

    fn as_dome(d: &WaveguideDesign) -> WaveguideDesign {
        let mut d = d.clone();
        d.print.driver.kind = horn_geometry::waveguide::design::DriverKind::DomeTweeter;
        d
    }

    #[test]
    fn dome_mount_on_every_preset_is_closed_and_watertight() {
        for d in presets::all() {
            for land in [0.0, 2.0] {
                let mut d = as_dome(&d);
                d.print.tweeter.land = land;
                d.validate().unwrap_or_else(|e| panic!("{}: {:?}", d.name, e));
                for mode in [MountMode::Baffle, MountMode::Free] {
                    d.mount.mode = mode;
                    let m = bem_body(&d, &MeshSizing::quick());
                    assert!(m.edge_report().is_closed(), "{} {:?} land {land}: {:?}", d.name, mode, m.edge_report());
                    assert!(m.signed_volume() > 0.0, "{}", d.name);
                    assert_eq!(m.size_stats().slivers, 0, "{} {:?} land {land} slivers", d.name, mode);
                }
                let p = print_body(&d, &MeshSizing::quick());
                assert!(p.report.watertight, "{} land {land}: {:?}", d.name, p.mesh.edge_report());
                assert_eq!(p.mesh.size_stats().slivers, 0, "{} land {land} print slivers", d.name);
            }
        }
    }

    #[test]
    fn dome_source_is_a_recessed_cap() {
        let d = presets::dome_tweeter_round();
        let tw = &d.print.tweeter;
        let m = bem_body(&d, &MeshSizing::quick());
        let mut z_src = (f64::INFINITY, f64::NEG_INFINITY);
        let mut area = 0.0;
        for (t, &tag) in m.triangles.iter().zip(&m.tags) {
            if tag != TAG_SOURCE {
                continue;
            }
            let [a, b, c] = t.map(|i| m.vertices[i as usize]);
            let n = cross(sub(b, a), sub(c, a));
            assert!(n[2] > 0.0, "dome normal {n:?}");
            area += 0.5 * norm(n);
            for v in [a, b, c] {
                z_src = (z_src.0.min(v[2]), z_src.1.max(v[2]));
            }
        }
        let z_base = -tw.land - tw.dome_recess;
        assert!((z_src.0 - z_base).abs() < 1e-9, "{z_src:?}");
        assert!((z_src.1 - (z_base + tw.dome_height)).abs() < 1e-9, "{z_src:?}");
        // Quarter model of a cap: π(a² + h²) / 4, within faceting.
        let a = 0.5 * tw.dome_diameter;
        let cap = PI * (a * a + tw.dome_height * tw.dome_height) / 4.0;
        assert!((area / cap - 1.0).abs() < 0.03, "area {area} vs {cap}");
    }

    #[test]
    fn dome_print_has_pocket_and_tweeter_holes() {
        let d = presets::dome_tweeter_round();
        let tw = &d.print.tweeter;
        let p = print_body(&d, &MeshSizing::quick());
        assert_eq!(p.holes.iter().filter(|h| h.kind == "tweeter").count(), tw.screw_count as usize);
        assert_eq!(p.holes.iter().filter(|h| h.kind == "driver").count(), 0);
        assert!((p.report.size_mm[2] - (d.depth + tw.pocket_depth + tw.land)).abs() < 1e-6, "{:?}", p.report.size_mm);
        // The pocket ceiling (tweeter face) is at z = -land, out to the pocket radius.
        let rp = d.pocket_radius();
        let ceiling = p.mesh.vertices.iter().filter(|v| (v[2] + tw.land).abs() < 1e-9 && (v[0].hypot(v[1]) - rp).abs() < 1e-6).count();
        assert!(ceiling > 16, "pocket edge vertices: {ceiling}");
        assert!(p.report.notes.iter().any(|n| n.contains("bridge")), "{:?}", p.report.notes);
    }
}
