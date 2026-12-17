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

use horn_geometry::waveguide::design::{BaseKind, HoleStyle, Ledge, MountMode, WaveguideDesign};
use horn_geometry::waveguide::lip::Lip;
use horn_geometry::waveguide::phase_plug::PhasePlug;
use horn_geometry::waveguide::shapes::{baffle_outline, base_floor, box_outline, box_step, front_bottom, front_top_z, plate_outline, plate_size, Outline};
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
/// Acoustic lens plates (rigid). 10–29 are cabinet radiators, 30 brackets.
pub const TAG_LENS: u32 = 31;
/// Phase plug surface (rigid), in BEM bodies and the print preview.
pub const TAG_PLUG: u32 = 32;

/// Target element sizes (mm) along the body.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct MeshSizing {
    pub throat: f64,
    pub mouth: f64,
    pub baffle: f64,
    pub rear: f64,
    /// Lens plates (only meshed with `lens.enabled`).
    #[serde(default = "default_lens_size")]
    pub lens: f64,
}

fn default_lens_size() -> f64 {
    8.0
}

impl MeshSizing {
    /// Fast screening: graded like Ath/Boundary Lab defaults, coarser.
    pub fn quick() -> Self {
        Self { throat: 5.0, mouth: 11.0, baffle: 24.0, rear: 45.0, lens: 8.0 }
    }

    /// Finer screening mesh; frequency accuracy requires a mesh-convergence study.
    pub fn full() -> Self {
        Self { throat: 3.0, mouth: 6.5, baffle: 15.0, rear: 32.0, lens: 5.5 }
    }

    /// Lens designs up to 5 kHz: thin plates cost unknowns over their whole
    /// area, so lens tiers stop well below the waveguide tiers.
    pub fn lens_quick() -> Self {
        Self { throat: 5.0, mouth: 9.0, baffle: 22.0, rear: 45.0, lens: 11.0 }
    }

    /// Lens designs up to 8 kHz.
    pub fn lens_full() -> Self {
        Self { throat: 3.0, mouth: 6.5, baffle: 15.0, rear: 32.0, lens: 7.0 }
    }

    /// Smooth shading for the 3D preview.
    pub fn preview() -> Self {
        Self { throat: 2.5, mouth: 3.0, baffle: 6.0, rear: 10.0, lens: 3.0 }
    }

    /// Print/mould masters: facets stay under ~0.01 mm (p99) from the true
    /// surface, so casts and silicone moulds do not copy visible faceting.
    pub fn print() -> Self {
        Self { throat: 0.6, mouth: 0.6, baffle: 1.2, rear: 2.0, lens: 1.0 }
    }

    pub fn by_name(name: &str) -> Option<Self> {
        match name {
            "quick" => Some(Self::quick()),
            "full" => Some(Self::full()),
            "lens-quick" => Some(Self::lens_quick()),
            "lens-full" => Some(Self::lens_full()),
            "preview" => Some(Self::preview()),
            "print" => Some(Self::print()),
            _ => None,
        }
    }

    /// Scale all sizes (for coarse drag previews).
    pub fn scaled(self, k: f64) -> Self {
        Self { throat: self.throat * k, mouth: self.mouth * k, baffle: self.baffle * k, rear: self.rear * k, lens: self.lens * k }
    }

    /// Finer BEM mesh: all sizes times `scale` in [`MIN_BEM_SCALE`, 1].
    /// Unknowns grow ~1/scale², dense-solver memory ~1/scale⁴, time ~1/scale⁶.
    pub fn refined(self, scale: f64) -> Result<Self, String> {
        if !(MIN_BEM_SCALE..=1.0).contains(&scale) {
            return Err(format!("mesh scale {scale} outside {MIN_BEM_SCALE}..=1"));
        }
        Ok(self.scaled(scale))
    }
}

/// Smallest accepted BEM mesh scale (≈100× the unknowns). Memory, not this
/// floor, is the practical limit: callers check the dense-matrix size.
pub const MIN_BEM_SCALE: f64 = 0.1;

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

/// Outer body radius r_out(z, theta) for printing mouth-up (rear plate on
/// the bed). The body is a shell at least `wall` thick around the cavity
/// (a ball offset along each meridian, so the wall holds where the flare
/// turns horizontal), grown outward by at most `print.max_overhang_deg`
/// per layer: 45° is support-free, 90° follows the horn. Below `z_mount` a
/// cylindrical boss carries the driver inserts and tapers into the body at
/// 45° above it. A flat base, plinth or legs fill the lower half down to
/// the floor plane.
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
    /// The boss ends in a flat flange instead of the 45° cone: through
    /// bolts' nuts sit on it and a spanner reaches them from the side.
    pub flat_mount: bool,
    /// Legs: half-widths of the filled band and of the channel between the
    /// legs (cut at export, see [`leg_channel`]).
    pub legs: Option<(f64, f64)>,
    /// Box mount: the body is this outline's prism from the rear face to
    /// the mouth plane (exact, not interpolated from the table).
    pub prism: Option<Outline>,
    /// Box front step: its outline and the height of its back face.
    pub step: Option<(Outline, f64)>,
}

/// Smallest gap kept between the flat base and the faceplate edge in the
/// ledge, so the ledge never has zero width (the base pokes this far below
/// the faceplate and carries the part).
const BASE_GAP: f64 = 0.2;

/// Radius of the rounded corner where a base's floor meets its sides (mm).
/// Cosmetic only, and broad enough that the loft facets follow it smoothly
/// as the corner moves across the azimuths with the body's width.
const BASE_FILLET: f64 = 25.0;

impl OuterBody {
    /// Default lookup size: fine enough for the BEM and preview meshes.
    pub const N_THETA: usize = 192;
    pub const N_Z: usize = 110;

    /// Lookup size for a mesh at `sizing`: no coarser than its outer edges,
    /// so bilinear table creases stay below the facets (the `print` tier).
    pub fn table_size(d: &WaveguideDesign, sizing: &MeshSizing) -> (usize, usize) {
        let h = sizing.baffle.max(1e-3);
        let (w, ht) = plate_size(d);
        let r_max = 0.5 * w.hypot(ht);
        let span = d.depth + d.rear_thickness();
        // A multiple of 4 keeps the half-turn and quarter-turn azimuths on samples.
        let n_theta = ((2.0 * PI * r_max / h).ceil() as usize).div_ceil(4) * 4;
        let n_z = (span / h).ceil() as usize + 1;
        (n_theta.max(Self::N_THETA), n_z.max(Self::N_Z))
    }

    pub fn new(d: &WaveguideDesign, surface: &HornSurface, n_theta: usize, n_z: usize) -> Self {
        let l = d.depth;
        let tp = d.faceplate.thickness;
        let tb = d.rear_thickness();
        let wall = d.print.wall;
        let plate = plate_outline(d);
        // A rolled lip replaces the plate: the body ends at the join under
        // it and is bounded by the lip's outer edge.
        let lip = Lip::new(d);
        let front_r = |theta: f64| lip.as_ref().map_or_else(|| plate.radius(theta), |lip| lip.outer_radius(theta));
        let z_bottom = -tb;
        let zl = lip.as_ref().map_or(l - tp, Lip::join_z);
        let z_top = match (&lip, d.print.ledge) {
            (Some(_), _) | (None, Ledge::Flat) => zl,
            (None, Ledge::Chamfer) => l,
        };
        let zs: Vec<f64> = (0..n_z).map(|i| z_bottom + (z_top - z_bottom) * i as f64 / (n_z - 1) as f64).collect();
        let dz = (z_top - z_bottom) / (n_z - 1) as f64;
        let drv = &d.print.driver;
        let mount = if d.is_dome() {
            // The boss holds the tweeter pocket (or a pegged tweeter's relief)
            // and the screw or peg holes above it.
            let tw = &d.print.tweeter;
            let screws = if tw.screw_count > 0 && tw.screw_diameter > 0.0 { tw.screw_depth } else { 0.0 };
            let seat = if d.is_pegged() { tw.lip_height } else { tw.pocket_depth };
            let z_mount = (z_bottom + seat + screws + wall).min(z_top - 1.0);
            let r_screws = 0.5 * tw.screw_circle + 0.5 * tw.screw_diameter + wall;
            Some(((d.pocket_radius() + wall).max(r_screws), z_mount))
        } else if drv.has_holes() {
            // Through holes leave no wall over them: the boss top is the
            // flange the nuts sit on.
            let cap = if drv.is_through() { 0.0 } else { wall };
            let z_mount = (z_bottom + drv.hole_depth + cap).min(z_top - 1.0);
            Some((0.5 * drv.bolt_circle + 0.5 * drv.hole_outer_diameter() + wall, z_mount))
        } else {
            None
        };
        // A base fill wraps the boss's cone, so a through-bolt boss under
        // one keeps the cone and gets nut pockets cut into it instead (as
        // does one the body already covers, checked below).
        let flat_mount = mount.is_some() && !d.is_dome() && drv.is_through() && !d.print.base.kind.fills_body() && d.print.base.kind != BaseKind::Box;
        let max_overhang = d.print.max_overhang_deg.clamp(45.0, 90.0);
        let grow = if max_overhang < 89.99 { Some(dz * max_overhang.to_radians().tan()) } else { None };
        // Cavity samples at half the table step, up to the mouth.
        let hc = 0.5 * dz;
        let n_c = ((l - z_bottom) / hc).ceil() as usize + 1;
        let zc: Vec<f64> = (0..n_c).map(|k| (z_bottom + k as f64 * hc).min(l)).collect();
        let reach = (wall / hc).ceil() as usize;
        let mut table = vec![0.0; n_theta * n_z];
        let mut cavity = vec![0.0; n_c];
        for it in 0..n_theta {
            let theta = it as f64 * 2.0 * PI / n_theta as f64;
            let plate_r = front_r(theta);
            for (k, &z) in zc.iter().enumerate() {
                cavity[k] = if z <= 0.0 { surface.r0 } else { surface.radius(z, theta) };
            }
            let mut req: Vec<f64> = zs
                .iter()
                .map(|&z| {
                    if z > zl + 1e-9 {
                        return plate_r;
                    }
                    // Ball of radius `wall` rolled along the meridian.
                    let k0 = ((z - z_bottom) / hc).round() as usize;
                    let mut r: f64 = 0.0;
                    for k in k0.saturating_sub(reach)..(k0 + reach + 1).min(n_c) {
                        let h = zc[k] - z;
                        if h.abs() <= wall {
                            r = r.max(cavity[k] + (wall * wall - h * h).sqrt());
                        }
                    }
                    r
                })
                .collect();
            if let Some(lip) = &lip {
                // Taper on from the end of the lip's arc (45° by default).
                for (r, &z) in req.iter_mut().zip(&zs) {
                    *r = r.max(lip.taper(theta, z));
                }
            } else if d.print.ledge == Ledge::Chamfer {
                // 45° chamfer from the plate edge down into the body.
                for (r, &z) in req.iter_mut().zip(&zs) {
                    *r = r.max(plate_r - (zl - z).max(0.0));
                }
            }
            if let Some(step) = grow {
                for i in (0..n_z - 1).rev() {
                    req[i] = req[i].max(req[i + 1] - step);
                }
            }
            // Under a flat ledge the body stays BASE_GAP inside the plate
            // edge, so the ledge never has zero width where the wall
            // reaches the edge (a zero-area band in the BEM mesh).
            let cap = if d.print.ledge == Ledge::Flat { (plate_r - BASE_GAP).max(0.0) } else { plate_r };
            for (i, r) in req.iter().enumerate() {
                table[it * n_z + i] = r.min(cap);
            }
        }
        let base = &d.print.base;
        if base.kind == BaseKind::Box {
            let o = box_outline(d);
            for it in 0..n_theta {
                let r = o.radius(it as f64 * 2.0 * PI / n_theta as f64);
                table[it * n_z..(it + 1) * n_z].fill(r);
            }
            return Self { n_theta, zs, table, z_top, z_bottom, mount, flat_mount, legs: None, prism: Some(o), step: box_step(d) };
        }
        let legs = (base.kind == BaseKind::Legs).then(|| {
            // By default the legs sit under the rear face, so they carry the
            // driver end as well as the front.
            let (w_plate, _) = plate_size(d);
            let rear = table[0].min(table[n_theta / 2 * n_z]).max(mount.map_or(0.0, |m| m.0));
            let w = if base.width > 0.0 { base.width } else { 20.0 };
            let sp = if base.leg_spacing > 0.0 { base.leg_spacing } else { (2.0 * rear - w).max(2.0 * w).min(0.5 * w_plate) };
            (0.5 * (sp + w), 0.5 * (sp - w))
        });
        if base.kind.fills_body() {
            // Fill the lower half down to the floor, between the body's
            // horizontal extents (Flat) or within the plinth / legs width: a
            // flat underside in line with the faceplate's bottom edge.
            let floor = base_floor(d).max(front_bottom(d) + BASE_GAP);
            let (w_plate, _) = plate_size(d);
            let half_width = match base.kind {
                BaseKind::Plinth => 0.5 * if base.width > 0.0 { base.width } else { 0.6 * w_plate },
                BaseKind::Legs => legs.map_or(f64::INFINITY, |l| l.0),
                _ => f64::INFINITY,
            };
            let z_end = if base.kind != BaseKind::Flat && base.length > 0.0 { z_bottom + base.length } else { zl };
            let half = n_theta / 2;
            for i in 0..n_z {
                if zs[i] > zl.min(z_end) + 1e-9 {
                    continue;
                }
                // The sides wrap the driver boss too, so the boss's cone does
                // not cut a jagged crease across the fill.
                let boss = mount.map_or(0.0, |(rm, zm)| rm - (zs[i] - zm).max(0.0));
                let x_pos = table[i].max(boss).min(half_width);
                let x_neg = lerp(table[half * n_z + i], table[(half + n_theta % 2) % n_theta * n_z + i], 0.5).max(boss).min(half_width);
                for it in 0..n_theta {
                    let theta = it as f64 * 2.0 * PI / n_theta as f64;
                    let (s, c) = theta.sin_cos();
                    if s >= -1e-12 {
                        continue;
                    }
                    let x = if c >= 0.0 { x_pos } else { x_neg };
                    // The floor meets the sides in a moderate rounded corner
                    // (no acoustic role), so the loft facets follow it as the
                    // body widens instead of stepping across a sharp crease.
                    let fillet = BASE_FILLET.min(0.5 * x).min(0.5 * floor);
                    let mut fill = Outline::RoundedRect { cx: 0.0, cy: 0.0, hw: x, hh: floor, r: fillet }.radius(theta);
                    let plate_r = plate.radius(theta);
                    if lip.is_none() && (fill - plate_r).abs() < BASE_GAP {
                        fill = plate_r + BASE_GAP;
                    }
                    let v = &mut table[it * n_z + i];
                    *v = v.max(fill);
                }
            }
        }
        let mut out = Self { n_theta, zs, table, z_top, z_bottom, mount, flat_mount, legs, prism: None, step: None };
        if let (true, Some((rm, zm))) = (flat_mount, mount) {
            // The flat top needs the body inside the boss all round.
            out.flat_mount = (0..n_theta).all(|it| out.upper(zm, it as f64 * 2.0 * PI / n_theta as f64) < rm - 1.0);
        }
        out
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

    /// Driver boss: a cylinder up to z_mount, then a 45° cone inward (an
    /// inward slope going up is no overhang when printed rear-down), or a
    /// flat top for through bolts.
    pub fn boss_profile(&self, z: f64) -> f64 {
        match self.mount {
            Some((rm, zm)) if self.flat_mount => if z <= zm + 1e-9 { rm } else { 0.0 },
            Some((rm, zm)) => rm - (z - zm).max(0.0),
            None => 0.0,
        }
    }

    /// Envelope merged with the driver boss.
    pub fn boss(&self, z: f64, theta: f64) -> f64 {
        self.upper(z, theta).max(self.boss_profile(z))
    }

    /// Outer radius including the driver boss.
    pub fn radius(&self, z: f64, theta: f64) -> f64 {
        match (self.prism, self.step) {
            (Some(_), Some((st, zs))) if z > zs => st.radius(theta),
            (Some(o), _) => o.radius(theta),
            (None, _) => self.boss(z, theta),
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
    // The piston, or the ring around a phase plug's base.
    let (mut prev, rho0) = match d.plug() {
        Some(p) => (phase_plug(m, p, 0.0, range, sz, min_seg), p.radius()),
        None => (m.pole([0.0, 0.0, 0.0]), 0.0),
    };
    let n_disk = (((r0 - rho0) / sz.throat).round() as usize).max(1);
    for i in 1..n_disk {
        // Written so that rho0 = 0 rounds exactly as the plain disk did.
        let rho = rho0 + (r0 - rho0) * i as f64 / n_disk as f64;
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
    // A phase plug stands on the cap and takes its centre (a ring radiator).
    let (mut prev, phi0) = match d.plug() {
        Some(p) => {
            let phi0 = (p.radius() / rs).clamp(-1.0, 1.0).asin();
            (phase_plug(m, p, d.plug_base_z(), range, sz, min_seg), phi0)
        }
        None => (m.pole([0.0, 0.0, zc + rs]), 0.0),
    };
    let n_cap = ((rs * (phi_max - phi0) / sz.throat).round() as usize).max(2);
    for i in 1..=n_cap {
        let phi = phi0 + (phi_max - phi0) * i as f64 / n_cap as f64;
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

/// The phase plug as a closed solid in the body frame, flat at its base:
/// the print preview shows it, and export writes it as its own STL.
pub fn plug_solid(d: &WaveguideDesign, sizing: &MeshSizing) -> Option<SolidMesh> {
    let p = d.plug()?;
    let range = ThetaRange::full();
    let z_base = d.plug_base_z();
    let mut m = LoftMesh::new();
    let mut prev = phase_plug(&mut m, p, z_base, range, sizing, 8);
    let rp = p.radius();
    let h = sizing.throat.min(0.5 * rp).max(0.25);
    let n = ((rp / h).round() as usize).max(1);
    for i in 1..n {
        let r = rp * (1.0 - i as f64 / n as f64);
        let ring = m.ring(range, h, 8, |t| polar(r, t, z_base));
        m.stitch(&prev, &ring, range, TAG_HORN);
        prev = ring;
    }
    let pole = m.pole([0.0, 0.0, z_base]);
    m.stitch(&prev, &pole, range, TAG_HORN);
    m.orient_outward();
    Some(SolidMesh { vertices: m.vertices, triangles: m.triangles })
}

/// Phase plug surface from its tip down to its base ring at `z_base`
/// (rigid, `TAG_PLUG`). Returns the base ring, radius = plug radius.
fn phase_plug(m: &mut LoftMesh, p: &PhasePlug, z_base: f64, range: ThetaRange, sz: &MeshSizing, min_seg: usize) -> Station {
    let rp = p.radius();
    // Finer than the throat so the nose keeps its shape on small plugs.
    let h = sz.throat.min(0.5 * rp).max(0.25);
    let meridian = |u: f64| {
        let z = lerp(p.length, z_base, u);
        (p.radius_at(z, z_base), z)
    };
    let n = 2000;
    let mut cum = vec![0.0; n + 1];
    let mut us = vec![0.0; n + 1];
    let mut last = meridian(0.0);
    for i in 1..=n {
        us[i] = i as f64 / n as f64;
        let q = meridian(us[i]);
        cum[i] = cum[i - 1] + (q.0 - last.0).hypot(q.1 - last.1);
        last = q;
    }
    let total = cum[n];
    let k = ((total / h).round() as usize).max(2);
    let mut prev = m.pole([0.0, 0.0, p.length]);
    for i in 1..=k {
        let u = interp(&cum, &us, total * i as f64 / k as f64);
        let (r, z) = if i == k { (rp, z_base) } else { meridian(u) };
        let ring = m.ring(range, h, min_seg, |t| polar(r, t, z));
        m.stitch(&prev, &ring, range, TAG_PLUG);
        prev = ring;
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
    if width < 1e-6 {
        // No band at all (a zero-width flange): the outlines coincide.
        return from;
    }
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
    // Lens plates are separate shells, each oriented on its own.
    crate::lens_mesh::append_lens(&mut m, d, sizing.lens, !symmetry.is_closed_loop(), TAG_LENS);
    (m, symmetry).into()
}

fn o_point(o: &Outline, t: f64, z: f64) -> [f64; 3] {
    polar(o.radius(t), t, z)
}

/// Front (faceplate or rolled lip) and the outer body down to the rear
/// plane. Returns the last ring (at z = z_bottom).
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
    if let Some(bx) = outer.prism {
        return box_front_and_sides(m, s, &bx, outer.step, outer.z_bottom, d.depth, rim, range, sz, min_seg, tag_front, tag_outer);
    }
    let (prev, z0) = match Lip::new(d) {
        Some(lip) => front_lip(m, &lip, &s.rim, outer, rim, range, sz, min_seg, tag_front, tag_outer),
        None => front_flange(m, d, s, outer, rim, range, sz, min_seg, tag_front, tag_outer),
    };
    outer_down(m, outer, prev, z0, range, sz, min_seg, tag_outer)
}

/// Faceplate front, plate edge and optional flat ledge. Returns the last
/// ring and the height where the outer body starts.
#[allow(clippy::too_many_arguments)]
fn front_flange(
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
) -> (Station, f64) {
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
    if d.print.ledge == Ledge::Flat && d.print.base.kind.fills_body() {
        // The flat base runs within BASE_GAP of the plate edge: keep the
        // plate's azimuths so the narrow part of the ledge never folds.
        let rb = |t: f64| {
            let (r, p) = (outer.radius(zl, t), plate.radius(t));
            if (r - p).abs() < BASE_GAP { p + BASE_GAP } else { r }
        };
        let st = meridian_stations(|t, u| (lerp(plate.radius(t), rb(t), u), zl), range, hb, hb, false);
        for &u in st.iter().skip(1) {
            let ring = m.ring_like(&prev, range, hb, min_seg, |t| polar(lerp(plate.radius(t), rb(t), u), t, zl));
            m.stitch(&prev, &ring, range, tag_outer);
            prev = ring;
        }
    } else if d.print.ledge == Ledge::Flat {
        prev = annulus(m, prev, |t| plate.radius(t), |t| outer.radius(zl, t), zl, range, hb, hb, min_seg, tag_outer);
    }
    (prev, zl)
}

/// Rolled lip: the arc over the top to the outermost edge (front tag), on
/// round to its 45° end, then a band down to the outer body's top row.
/// Ring heights vary with azimuth. Returns the last ring and its height.
#[allow(clippy::too_many_arguments)]
fn front_lip(
    m: &mut LoftMesh,
    lip: &Lip,
    rim_outline: &Outline,
    outer: &OuterBody,
    rim: Station,
    range: ThetaRange,
    sz: &MeshSizing,
    min_seg: usize,
    tag_front: u32,
    tag_outer: u32,
) -> (Station, f64) {
    let hb = sz.baffle;
    // At least ~8 segments per half turn of the lip.
    let hf = sz.mouth.min(lip.radius() * PI / 8.0);
    let point = |t: f64, phi: f64| {
        let (r, z) = lip.rz(t, phi);
        polar(r, t, z)
    };
    let mut prev = rim;
    // Over the top to the outermost edge.
    let st = meridian_stations(|t, u| { let (r, z) = lip.rz(t, u * lip.phi_out(t)); (r, z) }, range, hf, hf, false);
    for &u in st.iter().skip(1) {
        let ring = m.ring(range, hf, min_seg, |t| point(t, u * lip.phi_out(t)));
        m.stitch(&prev, &ring, range, tag_front);
        prev = ring;
    }
    // Underside of the arc, a constant eighth turn past the edge.
    let arc = |t: f64, u: f64| lip.phi_out(t) + 0.25 * PI * u;
    let st = meridian_stations(|t, u| lip.rz(t, arc(t, u)), range, hf, hb, false);
    for (k, &u) in st.iter().enumerate().skip(1) {
        let h = lerp(hf, hb, k as f64 / (st.len() - 1) as f64);
        // The arc end carries the rim's corner azimuths into the join band
        // below; the coarse ring alone can skip a tight (or off-centre) corner.
        let ring = if k + 1 == st.len() {
            m.ring_at(outline_thetas(rim_outline, range, h, min_seg), |t| point(t, arc(t, u)))
        } else {
            m.ring(range, h, min_seg, |t| point(t, arc(t, u)))
        };
        m.stitch(&prev, &ring, range, tag_outer);
        prev = ring;
    }
    // Join band from the arc end to the body's top row.
    let z0 = outer.z_top;
    let band = |t: f64, u: f64| {
        let (re, ze) = lip.end(t);
        let z = lerp(ze, z0, u);
        (lerp(re, outer.radius(z0, t), u), z)
    };
    // Same azimuths as the arc end, so the short band's facets do not run
    // diagonally across tight rim corners (which would tilt them past 45°).
    let st = meridian_stations(band, range, hb, hb, false);
    for &u in st.iter().skip(1) {
        let ring = m.ring_like(&prev, range, hb, min_seg, |t| { let (r, z) = band(t, u); polar(r, t, z) });
        m.stitch(&prev, &ring, range, tag_outer);
        prev = ring;
    }
    (prev, z0)
}

/// Outer body (merged with the driver boss) from `z0` down to z_bottom,
/// with a station on the boss shoulder so it stays sharp.
#[allow(clippy::too_many_arguments)]
fn outer_down(
    m: &mut LoftMesh,
    outer: &OuterBody,
    mut prev: Station,
    z0: f64,
    range: ThetaRange,
    sz: &MeshSizing,
    min_seg: usize,
    tag_outer: u32,
) -> Station {
    let hb = sz.baffle;
    let zb = outer.z_bottom;
    // A base's floor meets its sides in a broad round, so the rings can
    // resample their azimuths like the plain body.
    let mut down = |m: &mut LoftMesh, mut prev: Station, za: f64, zz: f64, h0: f64, h1: f64, r: &dyn Fn(f64, f64) -> f64, shoulder: Option<f64>| {
        let mut st = meridian_stations(|t, u| { let z = lerp(za, zz, u); (r(z, t), z) }, range, h0, h1, false);
        if let Some(zm) = shoulder.filter(|&zm| zm > zz && zm < za) {
            insert_station(&mut st, (za - zm) / (za - zz));
        }
        for (k, &u) in st.iter().enumerate().skip(1) {
            let z = lerp(za, zz, u);
            let h = lerp(h0, h1, k as f64 / (st.len() - 1) as f64);
            let ring = m.ring(range, h, min_seg, |t| polar(r(z, t), t, z));
            m.stitch(&prev, &ring, range, tag_outer);
            prev = ring;
        }
        prev
    };
    match outer.mount {
        Some((_, zm)) if outer.flat_mount && zm > zb && zm < z0 => {
            // Body down to the flange, across its flat top, then the boss's
            // side down to the rear face.
            let hm = lerp(hb, sz.rear, (z0 - zm) / (z0 - zb));
            prev = down(m, prev, z0, zm, hb, hm, &|z, t| outer.upper(z, t), None);
            prev = annulus(m, prev, |t| outer.upper(zm, t), |t| outer.radius(zm, t), zm, range, hm, hm, min_seg, tag_outer);
            down(m, prev, zm, zb, hm, sz.rear, &|z, t| outer.radius(z, t), None)
        }
        mount => down(m, prev, z0, zb, hb, sz.rear, &|z, t| outer.radius(z, t), mount.map(|(_, zm)| zm)),
    }
}

/// Box mount: the front face from the rim out to the box outline in the
/// mouth plane, then the box's flat sides straight down to the rear plane.
/// The box rings carry extra azimuths on the corner arcs so its edges stay
/// crisp. Returns the last ring (at z = z_bottom).
#[allow(clippy::too_many_arguments)]
fn box_front_and_sides(
    m: &mut LoftMesh,
    s: &HornSurface,
    bx: &Outline,
    step: Option<(Outline, f64)>,
    zb: f64,
    l: f64,
    rim: Station,
    range: ThetaRange,
    sz: &MeshSizing,
    min_seg: usize,
    tag_front: u32,
    tag_outer: u32,
) -> Station {
    let hb = sz.baffle;
    // A flat annulus at height z from `prev` (on `inner`) out to `outer`.
    let annulus = |m: &mut LoftMesh, prev: Station, inner: &dyn Fn(f64) -> f64, outer: &Outline, z: f64, h0: f64, tag: u32| {
        let thetas = outline_thetas(outer, range, hb, min_seg);
        let st = meridian_stations(|t, u| (lerp(inner(t), outer.radius(t), u), z), range, h0, hb, false);
        let mut prev = prev;
        for (k, &u) in st.iter().enumerate().skip(1) {
            let ring = if k == st.len() - 1 {
                m.ring_at(thetas.clone(), |t| polar(outer.radius(t), t, z))
            } else {
                let h = lerp(h0, hb, k as f64 / (st.len() - 1) as f64);
                m.ring(range, h, min_seg, |t| polar(lerp(inner(t), outer.radius(t), u), t, z))
            };
            m.stitch(&prev, &ring, range, tag);
            prev = ring;
        }
        prev
    };
    let sides = |m: &mut LoftMesh, prev: Station, o: &Outline, z0: f64, z1: f64| {
        let mut prev = prev;
        for &u in uniform_stations(z0 - z1, hb).iter().skip(1) {
            let z = lerp(z0, z1, u);
            let ring = m.ring_like(&prev, range, hb, min_seg, |t| polar(o.radius(t), t, z));
            m.stitch(&prev, &ring, range, tag_outer);
            prev = ring;
        }
        prev
    };
    let front = step.map_or(*bx, |(o, _)| o);
    let prev = annulus(m, rim, &|t| s.rim.radius(t), &front, l, sz.mouth, tag_front);
    let prev = match step {
        // Step sides, then the ledge in to the block behind it.
        Some((st, zs)) => {
            let prev = sides(m, prev, &st, l, zs);
            annulus(m, prev, &|t| st.radius(t), bx, zs, hb, tag_outer)
        }
        None => prev,
    };
    sides(m, prev, bx, step.map_or(l, |(_, zs)| zs), zb)
}

/// Azimuths for an outline ring: equal arc length plus points along any
/// rounded-rectangle corner arcs (or on its sharp corners), so the facets
/// do not cut the corners off.
fn outline_thetas(o: &Outline, range: ThetaRange, h: f64, min_seg: usize) -> Vec<f64> {
    let f = |t: f64| polar(o.radius(t), t, 0.0);
    let mut ts = crate::loft::sample_thetas(range, h, min_seg, &f);
    let Outline::RoundedRect { cx, cy, hw, hh, r } = *o else { return ts };
    let inside = |t: f64| if range.closed { true } else { t > range.start + 1e-9 && t < range.end - 1e-9 };
    let n_arc = ((0.5 * PI * r / (0.25 * h)).ceil() as usize).max(if r > 0.05 { 2 } else { 0 });
    let mut corner = Vec::new();
    for (sx, sy, a0) in [(1.0, 1.0, 0.0), (-1.0, 1.0, 0.5 * PI), (-1.0, -1.0, PI), (1.0, -1.0, 1.5 * PI)] {
        let (kx, ky) = (cx + sx * (hw - r), cy + sy * (hh - r));
        for i in 0..=n_arc {
            let a = a0 + 0.5 * PI * i as f64 / n_arc.max(1) as f64;
            let t = (ky + r * a.sin()).atan2(kx + r * a.cos());
            let t = if range.closed { t.rem_euclid(2.0 * PI) } else { range.start + (t - range.start).rem_euclid(2.0 * PI) };
            if inside(t) {
                corner.push(t);
            }
        }
    }
    // Drop the even samples that crowd a corner point (the range ends stay).
    let near = |a: f64, b: f64| norm(sub(f(a), f(b))) < 0.3 * h;
    let ends = |t: f64| t == range.start || (!range.closed && t == range.end);
    corner.retain(|&c| !ts.iter().any(|&t| ends(t) && near(c, t)));
    ts.retain(|&t| ends(t) || !corner.iter().any(|&c| near(c, t)));
    ts.extend(corner);
    ts.sort_by(|a, b| a.partial_cmp(b).unwrap());
    ts.dedup_by(|a, b| (*a - *b).abs() < 1e-9);
    ts
}

/// Add parameter `u` to sorted stations, moving the nearest interior
/// station onto it when it is closer than a third of the local spacing.
fn insert_station(st: &mut Vec<f64>, u: f64) {
    let k = st.partition_point(|&s| s < u);
    if k == 0 || k >= st.len() {
        return;
    }
    let (a, b) = (st[k - 1], st[k]);
    let gap = b - a;
    if u - a < gap / 3.0 && k - 1 > 0 {
        st[k - 1] = u;
    } else if b - u < gap / 3.0 && k < st.len() - 1 {
        st[k] = u;
    } else if u - a > 1e-9 && b - u > 1e-9 {
        st.insert(k, u);
    }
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
    /// Printed internal thread (major diameter, pitch): `diameter` is then
    /// the thread's minor diameter and the bolt enters at z0.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub thread: Option<[f64; 2]>,
}

/// A closed triangle mesh in mm (the channel between the legs).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SolidMesh {
    pub vertices: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
}

/// Printable solid plus hole specifications and a printability report.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PrintBody {
    pub mesh: TaggedMesh,
    pub holes: Vec<HoleSpec>,
    /// Closed solids to subtract along with the holes (the channel between
    /// the legs).
    pub cuts: Vec<SolidMesh>,
    /// Separately printed parts (the cradle stand), in the body frame.
    #[serde(default)]
    pub parts: Vec<crate::stand::Part>,
    /// Steel bracket flat patterns and preview solids.
    #[serde(default)]
    pub brackets: Option<crate::bracket::Brackets>,
    /// Acoustic lens plates (preview only; not part of the print).
    #[serde(default)]
    pub lens: Vec<SolidMesh>,
    /// The phase plug, printed on its own (body frame, base flat at its
    /// lowest z).
    #[serde(default)]
    pub plug: Option<SolidMesh>,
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
    /// Footprint (x, y) of the rear face on the bed (before any cuts).
    pub rear_footprint_mm: [f64; 2],
    /// `print.base.kind`: none | flat | plinth | legs | stand | box | brackets.
    pub base: BaseKind,
    /// Horn axis above the cabinet top with a base (mm).
    pub axis_height_mm: Option<f64>,
    pub watertight: bool,
    pub notes: Vec<String>,
}

/// Watertight printable solid (full model, no symmetry reduction).
/// Dummy of the compression driver for the 3D view only: a closed cylinder
/// (`print.driver.body_diameter` x `body_length`) behind the rear plate on
/// the horn axis. Never printed or simulated.
pub fn driver_dummy(d: &WaveguideDesign) -> TaggedMesh {
    const N: u32 = 64;
    let drv = &d.print.driver;
    let r = 0.5 * drv.body_diameter.max(1.0);
    let z0 = -d.rear_thickness();
    let z1 = z0 - drv.body_length.max(1.0);
    let mut vertices = vec![[0.0, 0.0, z0], [0.0, 0.0, z1]];
    for i in 0..N {
        let t = 2.0 * PI * i as f64 / N as f64;
        vertices.push([r * t.cos(), r * t.sin(), z0]);
        vertices.push([r * t.cos(), r * t.sin(), z1]);
    }
    let mut triangles = Vec::new();
    for i in 0..N {
        let j = (i + 1) % N;
        let (a0, a1, b0, b1) = (2 + 2 * i, 3 + 2 * i, 2 + 2 * j, 3 + 2 * j);
        triangles.push([0, b0, a0]);
        triangles.push([1, a1, b1]);
        triangles.push([a0, b0, b1]);
        triangles.push([a0, b1, a1]);
    }
    let tags = vec![TAG_ENCLOSURE; triangles.len()];
    TaggedMesh { vertices, triangles, tags, symmetry: Symmetry::Off }
}

pub fn print_body(d: &WaveguideDesign, sizing: &MeshSizing) -> PrintBody {
    let s = HornSurface::new(d);
    let range = ThetaRange::full();
    let min_seg = 16;
    let (n_theta, n_z) = OuterBody::table_size(d, sizing);
    let outer = OuterBody::new(d, &s, n_theta, n_z);
    let mut m = LoftMesh::new();
    let tb = d.rear_thickness();
    let r0 = s.r0;
    // A dome tweeter's faceplate nests in a pocket; the bore starts at its
    // front face (the pocket ceiling).
    let pocket = if d.is_dome() && !d.is_pegged() { Some((d.pocket_radius(), -d.print.tweeter.land)) } else { None };
    // A pegged tweeter bears on a ring round the throat; a shallow relief
    // outside it (outer radius, ring radius, floor height) holds the pegs.
    let relief = d.is_pegged().then(|| {
        let tw = &d.print.tweeter;
        (0.5 * tw.relief_diameter, 0.5 * tw.lip_diameter, -tw.land + tw.lip_height)
    });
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
    let r_in = pocket.map(|(rp, _)| rp).or(relief.map(|(ro, _, _)| ro)).unwrap_or(r0);
    let rear = uniform_stations(rmax - r_in, sizing.baffle);
    let n_rear = if pocket.is_some() || relief.is_some() { rear.len() } else { rear.len().saturating_sub(1) };
    let keep = d.print.base.kind.fills_body() || outer.prism.is_some();
    for &u in rear.iter().take(n_rear).skip(1) {
        // The pocket edge is sampled finely: it locates the tweeter. A
        // base's straight edges keep the body's azimuths.
        let h = if u == 1.0 { sizing.throat } else { sizing.baffle };
        let f = |t: f64| polar(lerp(outer.radius(zb, t), r_in, u), t, zb);
        let ring = if keep && u < 1.0 { m.ring_like(&prev, range, h, min_seg, f) } else { m.ring(range, h, min_seg, f) };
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
    if let Some((ro, rl, zf)) = relief {
        // Relief wall, floor, the ring's outer wall, then the ring face in
        // to the bore (which starts on it).
        let walls = |m: &mut LoftMesh, prev: Station, r: f64, za: f64, zz: f64| {
            let mut prev = prev;
            for &u in uniform_stations((zz - za).abs(), sizing.throat).iter().skip(1) {
                let ring = m.ring_like(&prev, range, sizing.throat, min_seg, |t| polar(r, t, lerp(za, zz, u)));
                m.stitch(&prev, &ring, range, TAG_OUTER);
                prev = ring;
            }
            prev
        };
        let flat = |m: &mut LoftMesh, prev: Station, ra: f64, rz: f64, z: f64, last: bool| {
            let mut prev = prev;
            let st = uniform_stations(ra - rz, sizing.throat);
            let n = if last { st.len() } else { st.len() - 1 };
            for &u in st.iter().take(n).skip(1) {
                let ring = m.ring(range, sizing.throat, min_seg, |t| polar(lerp(ra, rz, u), t, z));
                m.stitch(&prev, &ring, range, TAG_OUTER);
                prev = ring;
            }
            prev
        };
        prev = walls(&mut m, prev, ro, zb, zf);
        prev = flat(&mut m, prev, ro, rl, zf, true);
        prev = walls(&mut m, prev, rl, zf, zb);
        prev = flat(&mut m, prev, rl, r0, zb, false);
    }
    m.stitch(&prev, &bore_bottom, range, TAG_OUTER);
    m.orient_outward();

    let mesh: TaggedMesh = (m, Symmetry::Off).into();
    let holes = mounting_holes(d, &outer);
    let cuts: Vec<SolidMesh> = leg_channel(d, &outer).into_iter().collect();
    let parts: Vec<crate::stand::Part> = crate::stand::stand_part(d).into_iter().collect();
    let brackets = crate::bracket::brackets(d);
    let plug = plug_solid(d, sizing);
    let mut report = print_report(d, &mesh, &holes, &outer);
    if plug.is_some() {
        report.notes.push(
            "The phase plug prints on its own (base down) and is not part of the body: fix it on the driver's centre (the pole piece of a cone or ring radiator) or hold it with thin vanes. The BEM models it without supports.".into(),
        );
    }
    report.notes.extend(parts.iter().flat_map(|p| p.notes.iter().cloned()));
    if let Some(b) = &brackets {
        report.notes.extend(b.report.notes.iter().cloned());
    }
    let lens = crate::lens_mesh::lens_solids(d, sizing.lens.max(3.0));
    PrintBody { mesh, holes, cuts, parts, brackets, lens, plug, report }
}

/// Lowest y of a lower-half section curve at abscissa `x` (None outside it).
fn lowest_at(pts: &[(f64, f64)], x: f64) -> Option<f64> {
    let mut out: Option<f64> = None;
    for w in pts.windows(2) {
        let ((x0, y0), (x1, y1)) = (w[0], w[1]);
        if (x0 - x) * (x1 - x) <= 0.0 {
            let y = if (x1 - x0).abs() < 1e-12 { y0.min(y1) } else { lerp(y0, y1, (x - x0) / (x1 - x0)) };
            out = Some(out.map_or(y, |o: f64| o.min(y)));
        }
    }
    out
}

/// Underside of the body as it would be without a base, over the grid
/// `xs` × `zs` (ascending). Each node takes the lowest underside over its
/// neighbouring cells, so flat facets in between stay below the body. None
/// where the body has no underside at that abscissa.
pub(crate) fn underside_grid(d: &WaveguideDesign, xs: &[f64], zs: &[f64]) -> Vec<Vec<Option<f64>>> {
    let mut plain = d.clone();
    plain.print.base.kind = BaseKind::None;
    let s = HornSurface::new(&plain);
    let body = OuterBody::new(&plain, &s, 192, 110);
    let n_theta = 256;
    let thetas: Vec<f64> = (0..=n_theta).map(|k| PI * (1.0 + k as f64 / n_theta as f64)).collect();
    let curves: Vec<Vec<(f64, f64)>> = zs
        .iter()
        .map(|&z| thetas.iter().map(|&t| { let r = body.radius(z, t); (r * t.cos(), r * t.sin()) }).collect())
        .collect();
    let (x_lo, x_hi) = (xs[0], xs[xs.len() - 1]);
    let (n_x, n_z) = (xs.len() - 1, zs.len() - 1);
    let mut h = vec![vec![None::<f64>; n_z + 1]; n_x + 1];
    for (i, &x) in xs.iter().enumerate() {
        let left = if i > 0 { xs[i - 1] } else { x };
        let right = if i < n_x { xs[i + 1] } else { x };
        for j in 0..=n_z {
            let mut t: Option<f64> = None;
            for jj in j.saturating_sub(1)..=(j + 1).min(n_z) {
                for k in -4i32..=4 {
                    let xk = if k < 0 { lerp(x, left, -k as f64 / 4.0) } else { lerp(x, right, k as f64 / 4.0) };
                    if let Some(y) = lowest_at(&curves[jj], xk.clamp(x_lo, x_hi)) {
                        t = Some(t.map_or(y, |t: f64| t.min(y)));
                    }
                }
            }
            h[i][j] = t;
        }
    }
    h
}

/// The channel between the legs, to subtract at export: the legs are the
/// lofted base fill (see [`OuterBody`]) minus this block, which runs from
/// below the floor up to just under the body as it would be without a
/// base, so it never touches the shell and leaves no trapped air.
pub fn leg_channel(d: &WaveguideDesign, outer: &OuterBody) -> Option<SolidMesh> {
    let (_, c) = outer.legs?;
    if c < 0.5 {
        return None;
    }
    let floor = -base_floor(d);
    let skin = 0.8;
    let zb = outer.z_bottom;
    let zl = front_top_z(d);
    let b = &d.print.base;
    // Up to the ledge, the channel ends on a short slope that passes under
    // the faceplate, so none of its faces lies in the ledge plane.
    let to_ledge = b.length <= 0.0 || zb + b.length + 2.0 >= zl - 0.3;
    let z_end = if to_ledge { zl - 0.3 } else { zb + b.length + 2.0 };
    let n_z = (((z_end - zb) / 1.0).ceil() as usize).max(2);
    let zs: Vec<f64> = (0..=n_z).map(|j| lerp(zb, z_end, j as f64 / n_z as f64)).collect();
    let n_x = ((2.0 * c / 2.0).ceil() as usize).max(2);
    let dx = 2.0 * c / n_x as f64;
    let xs: Vec<f64> = (0..=n_x).map(|i| -c + dx * i as f64).collect();
    let h: Vec<Vec<Option<f64>>> = underside_grid(d, &xs, &zs).into_iter().map(|col| col.into_iter().map(|y| y.map(|y| y - skin)).collect()).collect();
    let lowest = h.iter().flatten().flatten().fold(f64::INFINITY, |m, &y| m.min(y));
    if !lowest.is_finite() {
        return None;
    }
    let bottom = floor - 1.0;
    let mut h: Vec<Vec<f64>> = h.iter().map(|col| col.iter().map(|y| y.unwrap_or(lowest).max(bottom + 0.5)).collect()).collect();
    // Start just behind the bed face.
    let mut zs = zs;
    zs[0] -= 1.0;
    for col in &mut h {
        col[0] = col[0].min(col[1]);
    }
    if to_ledge {
        let under_plate = (-front_bottom(d) - 0.1).max(bottom + 0.5);
        zs.push(zl + 0.5);
        for col in &mut h {
            let last = *col.last().unwrap();
            col.push(last.min(under_plate));
        }
    }
    Some(heightfield(&xs, &zs, &h, bottom))
}

/// Closed, outward-oriented heightfield solid: y from `floor` up to
/// `h[i][j]` over the grid `xs` × `zs`.
pub(crate) fn heightfield(xs: &[f64], zs: &[f64], h: &[Vec<f64>], floor: f64) -> SolidMesh {
    let (nx, nz) = (xs.len(), zs.len());
    let mut vertices = Vec::with_capacity(2 * nx * nz);
    for (i, &x) in xs.iter().enumerate() {
        for (j, &z) in zs.iter().enumerate() {
            vertices.push([x, h[i][j], z]);
        }
    }
    for &x in xs {
        for &z in zs {
            vertices.push([x, floor, z]);
        }
    }
    let top = |i: usize, j: usize| (i * nz + j) as u32;
    let bot = |i: usize, j: usize| (nx * nz + i * nz + j) as u32;
    let mut triangles = Vec::new();
    // Quad (a, b, c, d) counter-clockwise seen from outside.
    let mut quad = |a: u32, b: u32, c: u32, d: u32| {
        triangles.push([a, b, c]);
        triangles.push([a, c, d]);
    };
    for i in 0..nx - 1 {
        for j in 0..nz - 1 {
            // Top faces +y: x × z points -y, so walk z first.
            quad(top(i, j), top(i, j + 1), top(i + 1, j + 1), top(i + 1, j));
            quad(bot(i, j), bot(i + 1, j), bot(i + 1, j + 1), bot(i, j + 1));
        }
    }
    for j in 0..nz - 1 {
        quad(top(0, j), bot(0, j), bot(0, j + 1), top(0, j + 1));
        quad(top(nx - 1, j), top(nx - 1, j + 1), bot(nx - 1, j + 1), bot(nx - 1, j));
    }
    for i in 0..nx - 1 {
        quad(top(i, 0), top(i + 1, 0), bot(i + 1, 0), bot(i, 0));
        quad(top(i, nz - 1), bot(i, nz - 1), bot(i + 1, nz - 1), top(i + 1, nz - 1));
    }
    let mut m = SolidMesh { vertices, triangles };
    let lm = LoftMesh { vertices: m.vertices.clone(), triangles: m.triangles.clone(), tags: vec![] };
    if lm.signed_volume() < 0.0 {
        for t in &mut m.triangles {
            t.swap(1, 2);
        }
    }
    m
}

/// Faceplate screw holes plus driver insert, threaded or through holes (with
/// their nut pockets), or tweeter screw holes.
pub fn mounting_holes(d: &WaveguideDesign, outer: &OuterBody) -> Vec<HoleSpec> {
    let mut holes = Vec::new();
    let l = d.depth;
    let fp = &d.faceplate;
    if !d.is_roundover() && fp.hole_count > 0 && fp.hole_diameter > 0.0 && d.print.base.kind != BaseKind::Box {
        let plate = plate_outline(d);
        let inset = plate.offset(-fp.hole_inset);
        // With a base under the flange the holes stop just behind the plate
        // instead of tunnelling through the base.
        let z0 = if d.print.base.kind.fills_body() { l - fp.thickness - 2.0 } else { -d.rear_thickness() - 1.0 };
        for c in hole_positions(&inset, fp.hole_count as usize) {
            holes.push(HoleSpec {
                kind: "faceplate".into(),
                center: c,
                z0,
                z1: l + 1.0,
                diameter: fp.hole_diameter,
                countersink: if fp.countersink { Some([2.0 * fp.hole_diameter, fp.hole_diameter]) } else { None },
                thread: None,
            });
        }
    }
    let drv = &d.print.driver;
    if d.is_dome() {
        let tw = &d.print.tweeter;
        // Screws start at the pocket ceiling, pegs in the relief floor.
        let zc = if d.is_pegged() { -tw.land + tw.lip_height } else { -tw.land };
        if tw.screw_count > 0 && tw.screw_diameter > 0.0 {
            for i in 0..tw.screw_count {
                let a = tw.screw_angle_deg.to_radians() + 2.0 * PI * i as f64 / tw.screw_count as f64;
                let r = 0.5 * tw.screw_circle;
                holes.push(HoleSpec {
                    kind: if d.is_pegged() { "tweeter_peg".into() } else { "tweeter".into() },
                    center: [r * a.cos(), r * a.sin()],
                    z0: zc - 1.0,
                    z1: zc + tw.screw_depth,
                    diameter: tw.screw_diameter,
                    countersink: None,
                    thread: None,
                });
            }
        }
    } else if drv.has_holes() {
        let (diameter, thread) = match drv.hole_style {
            HoleStyle::Thread => (drv.thread_minor(), Some([drv.thread_major(), drv.pitch()])),
            HoleStyle::Through => (drv.clearance_diameter(), None),
            HoleStyle::Insert => (drv.hole_diameter, None),
        };
        for i in 0..drv.bolt_count {
            let a = drv.angle_deg.to_radians() + 2.0 * PI * i as f64 / drv.bolt_count as f64;
            let r = 0.5 * drv.bolt_circle;
            if let (true, Some((rm, zm))) = (drv.is_through(), outer.mount) {
                // Clearance hole through the flange, then a flat-bottomed
                // pocket for the washer and nut up through the boss's cone,
                // stopping short of the horn wall.
                let center = [r * a.cos(), r * a.sin()];
                if outer.flat_mount {
                    holes.push(HoleSpec { kind: "driver".into(), center, z0: -d.rear_thickness() - 1.0, z1: zm + 1.0, diameter, countersink: None, thread: None });
                    continue;
                }
                let seat = drv.seat_diameter();
                let z1 = zm + (rm - (r - 0.5 * seat)).max(0.0) + 1.0;
                let z1 = nut_blocked(outer, center, seat, zm, z1).map_or(z1, |z| (z - 0.5).max(zm + 0.5));
                holes.push(HoleSpec { kind: "driver".into(), center, z0: -d.rear_thickness() - 1.0, z1: zm + 0.5, diameter, countersink: None, thread: None });
                holes.push(HoleSpec { kind: "driver_nut".into(), center, z0: zm, z1, diameter: seat, countersink: None, thread: None });
                continue;
            }
            holes.push(HoleSpec {
                kind: "driver".into(),
                center: [r * a.cos(), r * a.sin()],
                z0: -d.rear_thickness() - 1.0,
                z1: -d.rear_thickness() + drv.hole_depth,
                diameter,
                countersink: None,
                thread,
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

/// Height of the first point in [z0, z1] where the horn wall (the body
/// without the driver boss) reaches into a vertical cylinder of diameter
/// `dia` at `center`: where a through hole's nut pocket would break into
/// the wall, or the wall closes in over the nut.
fn nut_blocked(outer: &OuterBody, center: [f64; 2], dia: f64, z0: f64, z1: f64) -> Option<f64> {
    let n = ((z1 - z0) / 0.25).ceil().max(1.0) as usize;
    (0..=n).map(|k| z0 + (z1 - z0) * k as f64 / n as f64).find(|&z| {
        (0..24).any(|j| {
            let b = 2.0 * PI * j as f64 / 24.0;
            let (x, y) = (center[0] + 0.5 * dia * b.cos(), center[1] + 0.5 * dia * b.sin());
            outer.upper(z, y.atan2(x)) > x.hypot(y)
        })
    })
}

/// Clear height wanted over a through-bolt's nut seat: washer, nut and a
/// spanner or fingers from the side (mm). The flare overhangs the nuts, so
/// they are never reached straight down from the front.
const NUT_ACCESS: f64 = 15.0;

fn print_report(d: &WaveguideDesign, mesh: &TaggedMesh, holes: &[HoleSpec], outer: &OuterBody) -> PrintReport {
    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for v in &mesh.vertices {
        for k in 0..3 {
            lo[k] = lo[k].min(v[k]);
            hi[k] = hi[k].max(v[k]);
        }
    }
    let zb = lo[2];
    let mut rear = ([f64::INFINITY; 2], [f64::NEG_INFINITY; 2]);
    for v in mesh.vertices.iter().filter(|v| (v[2] - zb).abs() < 1e-6) {
        for k in 0..2 {
            rear.0[k] = rear.0[k].min(v[k]);
            rear.1[k] = rear.1[k].max(v[k]);
        }
    }
    let rear_footprint_mm = [rear.1[0] - rear.0[0], rear.1[1] - rear.0[1]];
    let size = [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]];
    let mut area = 0.0;
    let mut over = 0.0;
    let mut horn_over = 0.0;
    // Facets at exactly 45° (chamfers, the lip's taper) are not overhangs.
    let lim = -(45f64.to_radians().sin()) - 1e-6;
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
    let boxed = d.print.base.kind == BaseKind::Box;
    if boxed && over - horn_over > 1.0 {
        notes.push("The box's front step overhangs when printed mouth-up: support it, or cast the block in the open box mould.".into());
    }
    if !boxed && !d.is_roundover() && d.print.ledge == Ledge::Flat && over - horn_over > 1.0 {
        notes.push("The flat ledge under the faceplate needs supports, but only on non-acoustic surfaces. Alternatively choose the 45° chamfer ledge and chamfer the baffle cutout to match.".into());
    }
    if !boxed && d.print.max_overhang_deg > 45.5 && over - horn_over > 1.0 {
        notes.push(format!(
            "The slim outer body (max overhang {:.0}°) needs supports on the outer, non-acoustic surface when printed whole and mouth-up. Print halves or quarters on a cut face, or set Printing > Max overhang to 45° for a support-free body.",
            d.print.max_overhang_deg
        ));
    }
    match d.print.base.kind {
        BaseKind::Flat | BaseKind::Plinth | BaseKind::Legs => {
            let s = HornSurface::new(d);
            let poke = s.depth_below(0.0, front_top_z(d)) + d.print.wall - base_floor(d);
            if poke > 0.05 {
                notes.push(format!("The horn wall dips {poke:.1} mm below the flat base. Raise the base offset or the faceplate margin."));
            }
        }
        _ => {}
    }
    if d.print.base.kind == BaseKind::Box {
        notes.push(format!(
            "The box is a {:.1} L solid block (about {:.1} kg cast in concrete). For printing, set the infill in the slicer; Halves or Quarters split it to fit the bed.",
            volume / 1e6,
            2.3 * volume / 1e6
        ));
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
        if d.is_pegged() {
            notes.push(format!(
                "Pegged tweeter (the 004 Soma Sonus method): remove its faceplate, epoxy {} Ø{:.1} mm pegs (dowels) into the sockets, {:.1} mm proud of the relief floor, and epoxy the tweeter on: it bears on the {:.1} mm ring round the throat.",
                tw.screw_count, tw.screw_diameter, tw.peg_length, tw.lip_diameter
            ));
            // A socket must not break into the horn as the flare widens.
            let s = HornSurface::new(d);
            let zf = -tw.land + tw.lip_height;
            let thin = (0..tw.screw_count).any(|i| {
                let a = tw.screw_angle_deg.to_radians() + 2.0 * PI * i as f64 / tw.screw_count as f64;
                let r_hole = 0.5 * (tw.screw_circle - tw.screw_diameter);
                (0..=8).any(|k| {
                    let z = zf + tw.screw_depth * k as f64 / 8.0;
                    z > 0.0 && s.radius(z, a) > r_hole - 1.0
                })
            });
            if thin {
                notes.push("The peg sockets come within 1 mm of the horn wall. Shorten Screw depth.".into());
            }
        } else {
            notes.push(format!(
                "The tweeter pocket ceiling is a {:.0} mm bridge when printed rear-down. It is not acoustic; most printers bridge it cleanly, or add supports.",
                rp - r0
            ));
        }
    } else if drv.has_holes() {
        let bore_d = if drv.is_through() { drv.clearance_diameter() } else { drv.hole_outer_diameter() };
        if 0.5 * drv.bolt_circle - 0.5 * bore_d < r0 + 1.0 {
            notes.push("Driver bolt holes cut into the throat bore. Increase the bolt circle.".into());
        }
        if let (true, Some((rm, zm))) = (drv.is_through(), outer.mount) {
            let m = drv.thread_diameter;
            let seat = drv.seat_diameter();
            let t = zm - outer.z_bottom;
            notes.push(format!(
                "Driver bolts pass through a {t:.1} mm flange to M{m} nuts on Ø{seat:.0} mm flat seats. The studs or bolts must stand at least {:.0} mm proud of the driver face (flange, washer and nut).",
                t + 1.1 * m + 1.5
            ));
            let r = 0.5 * drv.bolt_circle;
            let full = zm + (rm - (r - 0.5 * seat)).max(0.0) + 1.0;
            if holes.iter().any(|h| h.kind == "driver_nut" && h.z1 < full - 1e-6) {
                notes.push("The nut pockets run into the horn wall, so the nut seats are buried in the body. Steepen the lip taper or raise Max overhang for a slim body, or widen the bolt circle.".into());
            } else if let Some(z) = holes.iter().filter(|h| h.kind == "driver").find_map(|h| nut_blocked(outer, h.center, seat, zm, zm + NUT_ACCESS)) {
                notes.push(format!(
                    "Only {:.0} mm is clear over the driver nuts before the horn wall closes in; a nut and spanner need about {NUT_ACCESS:.0} mm. Reduce the flange or rear thickness, or slim the body.",
                    z - zm
                ));
            }
        }
        if drv.is_thread() {
            let m = drv.thread_diameter;
            notes.push(format!(
                "Driver holes have printed M{m} threads. Print with at least 4 perimeters so the threads are solid plastic, and run a bolt in before fitting the driver."
            ));
            if m < 4.0 {
                notes.push(format!("Printed M{m} threads are weak. Use M4 or larger, or heat-set inserts."));
            }
            if drv.hole_depth < 4.0 * drv.pitch() {
                notes.push("The threaded driver holes are under 4 turns deep. Increase the hole depth.".into());
            }
        }
    }
    if holes.iter().any(|h| h.kind == "faceplate") && d.faceplate.margin < d.faceplate.hole_inset + 0.5 * d.faceplate.hole_diameter + 1.0 {
        notes.push("Faceplate holes are too close to the rim. Increase the margin or reduce the hole inset.".into());
    }
    if let Some(lip) = Lip::new(d) {
        if lip.protrusion() > 0.5 {
            notes.push(format!(
                "The rolled lip stands {:.1} mm in front of the rim plane, because the wall meets the rim short of tangent to it.",
                lip.protrusion()
            ));
        }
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
        rear_footprint_mm,
        base: d.print.base.kind,
        axis_height_mm: match d.print.base.kind {
            BaseKind::None => None,
            BaseKind::Stand | BaseKind::Brackets => Some(horn_geometry::waveguide::shapes::mount_axis_height(d)),
            _ => Some(base_floor(d)),
        },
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
        // Driven area (mm²): less a phase plug's footprint.
        "source_area": d.source_area(),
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
    /// Triangle count for each physical tag (a phase plug is tag 32).
    #[serde(default)]
    pub triangles_by_tag: BTreeMap<u32, usize>,
}

pub fn bem_summary(mesh: &TaggedMesh) -> BemSummary {
    let st = mesh.size_stats();
    let mut max_edge_mm_by_tag = BTreeMap::<u32, f64>::new();
    let mut triangles_by_tag = BTreeMap::<u32, usize>::new();
    for (t, &tag) in mesh.triangles.iter().zip(&mesh.tags) {
        *triangles_by_tag.entry(tag).or_default() += 1;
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
        triangles_by_tag,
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
    fn refined_bem_meshes_are_finer_and_closed() {
        assert!(MeshSizing::full().refined(0.05).is_err());
        assert!(MeshSizing::full().refined(1.1).is_err());
        assert!(MeshSizing::full().refined(f64::NAN).is_err());
        for d in presets::all() {
            let base = bem_body(&d, &MeshSizing::full());
            let fine = bem_body(&d, &MeshSizing::full().refined(0.7).unwrap());
            assert!(fine.edge_report().is_closed(), "{}: {:?}", d.name, fine.edge_report());
            assert!(fine.signed_volume() > 0.0, "{}", d.name);
            assert!(fine.triangles.len() as f64 > 1.5 * base.triangles.len() as f64, "{}", d.name);
            // Only the horn: some baffle/box edges are set by features, not the target size.
            let horn = |m: &TaggedMesh| bem_summary(m).max_edge_mm_by_tag[&TAG_HORN];
            assert!(horn(&fine) < horn(&base), "{}", d.name);
        }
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

    /// The solver's mesh checks on the BEM body as it is sent (m, mouth at z = 0).
    fn bem_check(d: &WaveguideDesign, sizing: &MeshSizing) -> Result<(), horn_bem::BemError> {
        let m = bem_body(d, sizing);
        let mesh = horn_bem::BemMesh {
            vertices: m.vertices.iter().map(|v| [v[0] * 1e-3, v[1] * 1e-3, (v[2] - d.depth) * 1e-3]).collect(),
            triangles: m.triangles,
            tags: m.tags,
        };
        let symmetry = match m.symmetry {
            Symmetry::Off => horn_bem::Symmetry::Off,
            Symmetry::X => horn_bem::Symmetry::X,
            Symmetry::Xy => horn_bem::Symmetry::XY,
        };
        horn_bem::check_mesh(&mesh, symmetry)
    }

    fn example_designs() -> Vec<WaveguideDesign> {
        let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../../examples/designs");
        let mut out = Vec::new();
        for e in std::fs::read_dir(dir).unwrap() {
            let s = std::fs::read_to_string(e.unwrap().path()).unwrap();
            out.push(serde_json::from_str(&s).unwrap());
        }
        out
    }

    /// Free-standing bodies pass the solver's own mesh checks at both solve
    /// tiers, down to a zero-width flange and a wall that reaches the plate
    /// edge (once "triangle N is degenerate").
    #[test]
    fn free_bodies_pass_bem_validation() {
        let designs: Vec<_> = presets::all().into_iter().chain(example_designs()).collect();
        let check = |d0: &WaveguideDesign| {
            for margin in [None, Some(0.0), Some(1.0)] {
                for ledge in [Ledge::Flat, Ledge::Chamfer] {
                    for base in [BaseKind::None, BaseKind::Legs] {
                        let mut d = d0.clone();
                        d.mount.mode = MountMode::Free;
                        d.print.ledge = ledge;
                        d.print.base.kind = base;
                        if let Some(m) = margin {
                            d.faceplate.margin = m;
                            d.faceplate.hole_count = 0;
                        }
                        if d.validate().is_err() {
                            continue;
                        }
                        for (tier, sizing) in [("quick", MeshSizing::quick()), ("full", MeshSizing::full())] {
                            if let Err(e) = bem_check(&d, &sizing) {
                                panic!("{} {tier} margin {} {ledge:?} {base:?}: {e}", d.name, d.faceplate.margin);
                            }
                        }
                    }
                }
            }
        };
        let n = std::thread::available_parallelism().map_or(4, |n| n.get());
        std::thread::scope(|sc| {
            for chunk in designs.chunks(designs.len().div_ceil(n)) {
                sc.spawn(move || chunk.iter().for_each(check));
            }
        });
    }

    /// Lens designs pass the solver's mesh checks at every tier in both
    /// mounts: separate plate shells, open only on the x = 0 cut.
    #[test]
    fn lens_bodies_pass_bem_validation() {
        let lens = [presets::jbl_hl91_slant(), presets::jbl_hl89_serpentine(), presets::lens_demo()];
        for d0 in &lens {
            for mode in [MountMode::Baffle, MountMode::Free] {
                let mut d = d0.clone();
                d.mount.mode = mode;
                for tier in ["quick", "full", "lens-quick", "lens-full"] {
                    let sizing = MeshSizing::by_name(tier).unwrap();
                    bem_check(&d, &sizing).unwrap_or_else(|e| panic!("{} {mode:?} {tier}: {e}", d.name));
                    let m = bem_body(&d, &sizing);
                    assert_eq!(m.symmetry, Symmetry::X);
                    let summary = bem_summary(&m);
                    let lens_tris = m.tags.iter().filter(|&&t| t == TAG_LENS).count();
                    assert!(lens_tris > 0);
                    assert!(summary.max_edge_mm_by_tag[&TAG_LENS] < 2.0 * sizing.lens, "{} {tier}", d.name);
                    eprintln!("{} {mode:?} {tier}: {} triangles ({lens_tris} lens)", d.name, summary.triangles);
                }
            }
        }
        // Switching the lens off restores the plain quarter model.
        let mut d = presets::lens_demo();
        d.lens.enabled = false;
        let m = bem_body(&d, &MeshSizing::quick());
        assert_eq!(m.symmetry, Symmetry::Xy);
        assert!(!m.tags.contains(&TAG_LENS));
    }

    /// −6 dB beamwidth (deg) on the horizontal arc of `bem_body(d)`.
    fn horizontal_beamwidth(d: &WaveguideDesign, sizing: &MeshSizing, freqs: &[f64]) -> Vec<f64> {
        horizontal_beamwidth_at(d, sizing, freqs, horn_bem::Precision::F64)
    }

    fn horizontal_beamwidth_at(d: &WaveguideDesign, sizing: &MeshSizing, freqs: &[f64], precision: horn_bem::Precision) -> Vec<f64> {
        let m = bem_body(d, sizing);
        let mesh = horn_bem::BemMesh {
            vertices: m.vertices.iter().map(|v| [v[0] * 1e-3, v[1] * 1e-3, (v[2] - d.depth) * 1e-3]).collect(),
            triangles: m.triangles,
            tags: m.tags,
        };
        let symmetry = match m.symmetry {
            Symmetry::Off => horn_bem::Symmetry::Off,
            Symmetry::X => horn_bem::Symmetry::X,
            Symmetry::Xy => horn_bem::Symmetry::XY,
        };
        let angles: Vec<f64> = (0..=36).map(|i| i as f64 * 2.5).collect();
        let pts = angles.iter().map(|a| { let t = a.to_radians(); [2.0 * t.sin(), 0.0, 2.0 * t.cos()] }).collect();
        let prep = horn_bem::PreparedProblem::new(
            horn_bem::Problem {
                mesh,
                velocities: std::collections::HashMap::from([(TAG_SOURCE, horn_bem::Complex64::new(1.0, 0.0))]),
                element_velocities: None,
                observation_points: pts,
            },
            horn_bem::SolveOptions { symmetry, precision, ..Default::default() },
        )
        .unwrap();
        freqs
            .iter()
            .map(|&f| {
                let r = horn_bem::solve_frequency(&prep, f).unwrap();
                let db: Vec<f64> = r.pressure_at_points.iter().map(|p| 20.0 * p.norm().log10()).collect();
                let i = db.iter().position(|&v| v < db[0] - 6.0).unwrap_or(db.len() - 1);
                // Interpolate the −6 dB crossing; full angle.
                let (a0, a1, v0, v1) = (angles[i - 1], angles[i], db[i - 1], db[i]);
                2.0 * (a0 + (a1 - a0) * (db[0] - 6.0 - v0) / (v1 - v0))
            })
            .collect()
    }

    /// The lens spreads the horizontal beam of its narrow horn. Slow (two
    /// BEM solves per frequency): `cargo test --release -p horn-mesh -- --ignored lens`.
    #[test]
    #[ignore]
    fn lens_widens_the_horizontal_beam() {
        let with = presets::lens_demo();
        let mut without = with.clone();
        without.lens.enabled = false;
        let sz = MeshSizing::lens_quick();
        let freqs = [2000.0, 4000.0];
        let bw_lens = horizontal_beamwidth(&with, &sz, &freqs);
        let bw_bare = horizontal_beamwidth(&without, &sz, &freqs);
        eprintln!("H −6 dB beamwidth at {freqs:?} Hz: bare {bw_bare:.0?}°, with lens {bw_lens:.0?}°");
        assert!(bw_lens[1] > bw_bare[1] + 15.0, "lens {bw_lens:?} vs bare {bw_bare:?}");
        // Thin-plate results converge: halving or growing the plate
        // thickness barely moves the beam.
        for t in [1.0, 3.0] {
            let mut d = with.clone();
            d.lens.thickness = t;
            let bw = horizontal_beamwidth(&d, &sz, &freqs);
            eprintln!("  plates {t} mm: {bw:.0?}°");
            for (a, b) in bw.iter().zip(&bw_lens) {
                assert!((a - b).abs() < 6.0, "thickness {t}: {bw:?} vs {bw_lens:?}");
            }
        }
        // The studio solves in f32: nearly coincident plate faces must not
        // spoil the conditioning.
        let bw32 = horizontal_beamwidth_at(&with, &sz, &freqs, horn_bem::Precision::F32);
        eprintln!("  f32: {bw32:.1?}° vs f64 {bw_lens:.1?}°");
        for (a, b) in bw32.iter().zip(&bw_lens) {
            assert!((a - b).abs() < 1.0, "f32 {bw32:?} vs f64 {bw_lens:?}");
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
                for overhang in [45.0, 90.0] {
                    let mut d = d.clone();
                    d.print.ledge = ledge;
                    d.print.max_overhang_deg = overhang;
                    let p = print_body(&d, &MeshSizing::quick());
                    assert!(p.report.watertight, "{} {:?} {overhang}: {:?}", d.name, ledge, p.mesh.edge_report());
                    assert!(p.report.volume_cm3 > 10.0, "{}", d.name);
                    assert_eq!(p.mesh.size_stats().slivers, 0, "{} {:?} {overhang} slivers", d.name, ledge);
                }
            }
        }
    }

    #[test]
    fn print_tier_bodies_are_watertight_with_a_finer_outer_table() {
        assert_eq!(OuterBody::table_size(&presets::round_os(), &MeshSizing::preview()), (OuterBody::N_THETA, OuterBody::N_Z));
        for d in [presets::cross_ribs_c4(), presets::round_os()] {
            for through in [false, true] {
                let mut d = d.clone();
                if through {
                    d.print.driver.hole_style = HoleStyle::Through;
                }
                let (n_theta, n_z) = OuterBody::table_size(&d, &MeshSizing::print());
                assert!(n_theta > OuterBody::N_THETA && n_z >= OuterBody::N_Z, "{}: {n_theta}×{n_z}", d.name);
                assert_eq!(n_theta % 4, 0);
                let p = print_body(&d, &MeshSizing::print());
                assert!(p.report.watertight, "{} through={through}: {:?}", d.name, p.mesh.edge_report());
                assert!(p.report.volume_cm3 > 10.0, "{}", d.name);
                assert_eq!(p.mesh.size_stats().slivers, 0, "{} through={through} slivers", d.name);
            }
        }
    }

    #[test]
    fn flat_base_bodies_are_watertight_and_flat() {
        for (d, kind) in presets::all().into_iter().flat_map(|d| [(d.clone(), BaseKind::Flat), (d.clone(), BaseKind::Plinth), (d, BaseKind::Legs)]) {
            let mut d = d.clone();
            d.print.base.kind = kind;
            for overhang in [45.0, 90.0] {
                d.print.max_overhang_deg = overhang;
                let p = print_body(&d, &MeshSizing::quick());
                assert!(p.report.watertight, "{} {overhang}: {:?}", d.name, p.mesh.edge_report());
                assert_eq!(p.mesh.size_stats().slivers, 0, "{} {overhang} slivers", d.name);
                // The underside reaches the floor plane (plus the ledge gap).
                let y_min = p.mesh.vertices.iter().map(|v| v[1]).fold(f64::INFINITY, f64::min);
                assert!(y_min <= -base_floor(&d) + 1e-6, "{}: {y_min}", d.name);
                // A rolled lip spreads the flat underside further round the
                // body's θ samples, so allow a little chord sag there.
                let sag = if d.is_roundover() { 0.1 } else { 1e-6 };
                assert!(y_min >= -base_floor(&d) - BASE_GAP - sag || !p.report.notes.is_empty(), "{}: {y_min}", d.name);
            }
        }
    }

    #[test]
    fn flat_base_corner_is_rounded() {
        let d = presets::biradial_flat();
        assert_eq!(d.print.base.kind, BaseKind::Flat);
        let s = HornSurface::new(&d);
        let outer = OuterBody::new(&d, &s, 192, 110);
        let floor = base_floor(&d).max(plate_outline(&d).half_extents().1 + BASE_GAP);
        // A table row near the mouth, where the body is wide: the side sits at
        // the body's width there.
        let z = outer.zs[outer.zs.len() * 9 / 10];
        let x = outer.upper(z, 0.0);
        let r = BASE_FILLET.min(0.5 * x).min(0.5 * floor);
        assert!(r > 0.8 * BASE_FILLET, "{r}");
        // On the corner bisector the body sits r(√2 − 1) inside the sharp corner.
        let k = r * (1.0 - std::f64::consts::FRAC_1_SQRT_2);
        let (px, py) = (x - k, -floor + k);
        let theta = py.atan2(px);
        let got = outer.upper(z, theta);
        let want = px.hypot(py);
        assert!((got - want).abs() < 1.0, "corner radius {got} vs {want}");
        // The fill wraps the driver boss in the lower half (no boss/fill crease).
        let zb = outer.z_bottom;
        for k in 1..32 {
            let theta = -PI * k as f64 / 32.0;
            assert!(outer.upper(zb, theta) >= outer.boss_profile(zb) - 1e-6, "{theta}");
        }
    }

    #[test]
    fn box_bodies_are_watertight_blocks() {
        for d in presets::all() {
            let mut d = d.clone();
            d.print.base.kind = BaseKind::Box;
            // The box has its own flat front, so a rolled lip goes back to the flange.
            d.faceplate.style = horn_geometry::waveguide::design::FaceplateStyle::Flange;
            for (width, height, offset) in [(0.0, 0.0, 0.0), (0.0, 0.0, 15.0), (2.0 * plate_size(&d).0, 0.0, 5.0)] {
                d.print.base.width = width;
                d.print.base.height = height;
                d.print.base.offset = offset;
                assert!(d.validate().is_ok(), "{}: {:?}", d.name, d.validate());
                let p = print_body(&d, &MeshSizing::quick());
                assert!(p.report.watertight, "{} {width}: {:?}", d.name, p.mesh.edge_report());
                assert_eq!(p.mesh.size_stats().slivers, 0, "{} {width} slivers", d.name);
                let Outline::RoundedRect { cy, hw, hh, .. } = box_outline(&d) else { unreachable!() };
                let (mut lo, mut hi) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
                for v in &p.mesh.vertices {
                    for k in 0..3 {
                        lo[k] = lo[k].min(v[k]);
                        hi[k] = hi[k].max(v[k]);
                    }
                }
                // Flat bottom on the floor, the box's own width and height,
                // front flush with the mouth and back on the rear face.
                assert!((lo[1] + base_floor(&d)).abs() < 1e-6, "{}: {lo:?}", d.name);
                assert!((hi[1] - (cy + hh)).abs() < 1e-6 && (hi[0] - hw).abs() < 1e-6 && (lo[0] + hw).abs() < 1e-6, "{}: {lo:?} {hi:?}", d.name);
                assert!((hi[2] - d.depth).abs() < 1e-9 && (lo[2] + d.rear_thickness()).abs() < 1e-9);
                assert!(p.holes.iter().all(|h| h.kind != "faceplate"), "{}", d.name);
                // Free-standing BEM model: the box is a finite baffle.
                let mut free = d.clone();
                free.mount.mode = MountMode::Free;
                for sz in [MeshSizing::quick(), MeshSizing::full()] {
                    let m = bem_body(&free, &sz);
                    assert!(m.edge_report().is_closed(), "{} bem: {:?}", d.name, m.edge_report());
                    assert_eq!(m.size_stats().slivers, 0, "{} bem slivers", d.name);
                }
                let full = 4.0 * hw * hh * (d.depth + d.rear_thickness());
                assert!(p.report.volume_cm3 * 1000.0 > 0.6 * full, "{}: {} of {}", d.name, p.report.volume_cm3, full / 1000.0);
            }
        }
    }

    #[test]
    fn pegged_tweeter_seats_on_a_ring_in_a_relief() {
        use horn_geometry::waveguide::design::TweeterSeat;
        for kind in [BaseKind::None, BaseKind::Box] {
            let mut d = presets::dome_tweeter_round();
            d.print.base.kind = kind;
            d.throat.diameter = 33.0;
            let tw = &mut d.print.tweeter;
            tw.seat = TweeterSeat::Pegs;
            tw.land = 0.5;
            tw.dome_diameter = 33.0;
            (tw.screw_count, tw.screw_circle, tw.screw_diameter, tw.screw_depth, tw.screw_angle_deg) = (4, 52.7, 4.3, 5.0, 0.0);
            assert!(d.validate().is_ok(), "{kind:?}: {:?}", d.validate());
            let p = print_body(&d, &MeshSizing::quick());
            assert!(p.report.watertight, "{kind:?}: {:?}", p.mesh.edge_report());
            assert_eq!(p.mesh.size_stats().slivers, 0, "{kind:?} slivers");
            // The back face is the tweeter's face, `land` behind the throat; the
            // relief floor sits `lip_height` in front of it.
            let tw = &d.print.tweeter;
            let zb = -tw.land;
            let z_min = p.mesh.vertices.iter().map(|v| v[2]).fold(f64::INFINITY, f64::min);
            assert!((z_min - zb).abs() < 1e-9, "{z_min}");
            let zf = zb + tw.lip_height;
            let on = |r: f64, z: f64| p.mesh.vertices.iter().any(|v| (v[2] - z).abs() < 1e-9 && (v[0].hypot(v[1]) - r).abs() < 0.05);
            assert!(on(0.5 * tw.relief_diameter, zf) && on(0.5 * tw.lip_diameter, zf) && on(0.5 * tw.lip_diameter, zb));
            let pegs: Vec<_> = p.holes.iter().filter(|h| h.kind == "tweeter_peg").collect();
            assert_eq!(pegs.len(), 4);
            for h in pegs {
                assert!((h.center[0].hypot(h.center[1]) - 26.35).abs() < 1e-9 && (h.z1 - (zf + tw.screw_depth)).abs() < 1e-9);
            }
            assert!(p.report.notes.iter().any(|n| n.contains("Soma Sonus")));
            assert!(!p.report.notes.iter().any(|n| n.contains("horn wall")), "{:?}", p.report.notes);
        }
        // Pegs outside the relief, or a relief deeper than the land, are refused.
        let mut d = presets::dome_tweeter_round();
        d.print.tweeter.seat = TweeterSeat::Pegs;
        d.print.tweeter.lip_height = d.print.tweeter.land + 1.0;
        assert!(d.validate().unwrap_err().iter().any(|e| e.contains("lip_height")));
        d.print.tweeter.lip_height = 0.5;
        d.print.tweeter.screw_circle = 92.0;
        assert!(d.validate().unwrap_err().iter().any(|e| e.contains("pegs must sit in the relief")));
    }

    #[test]
    fn stepped_box_has_a_front_flange() {
        for d in presets::all() {
            let mut d = d.clone();
            d.print.base.kind = BaseKind::Box;
            d.faceplate.style = horn_geometry::waveguide::design::FaceplateStyle::Flange;
            let Outline::RoundedRect { cy, hw, hh, .. } = box_outline(&d) else { unreachable!() };
            for (sw, sh, sd) in [(2.0 * hw + 40.0, 0.0, 8.0), (2.0 * hw + 20.0, 2.0 * hh + 50.0, 5.0)] {
                d.print.base.step_width = sw;
                d.print.base.step_height = sh;
                d.print.base.step_depth = sd;
                d.print.base.step_corner_radius = 9.5;
                assert!(d.validate().is_ok(), "{}: {:?}", d.name, d.validate());
                let p = print_body(&d, &MeshSizing::quick());
                assert!(p.report.watertight, "{} {sw}: {:?}", d.name, p.mesh.edge_report());
                assert_eq!(p.mesh.size_stats().slivers, 0, "{} {sw} slivers", d.name);
                let (st, zs) = box_step(&d).unwrap();
                let Outline::RoundedRect { hw: shw, hh: shh, .. } = st else { unreachable!() };
                let (mut lo, mut hi) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
                for v in &p.mesh.vertices {
                    for k in 0..3 {
                        lo[k] = lo[k].min(v[k]);
                        hi[k] = hi[k].max(v[k]);
                    }
                    // Behind the step the block keeps the box outline.
                    if v[2] < zs - 1e-6 {
                        assert!(v[0].abs() <= hw + 1e-6 && (v[1] - cy).abs() <= hh + 1e-6, "{}: {v:?}", d.name);
                    }
                }
                assert!((hi[0] - shw).abs() < 1e-6 && (lo[0] + shw).abs() < 1e-6, "{}: {lo:?} {hi:?}", d.name);
                assert!((hi[1] - (cy + shh)).abs() < 1e-6 && (lo[1] - (cy - shh)).abs() < 1e-6, "{}: {lo:?} {hi:?}", d.name);
                assert!((zs - (d.depth - sd)).abs() < 1e-12);
                let mut free = d.clone();
                free.mount.mode = MountMode::Free;
                let m = bem_body(&free, &MeshSizing::quick());
                assert!(m.edge_report().is_closed(), "{} bem: {:?}", d.name, m.edge_report());
            }
            // Too small a step, or too deep, is refused.
            d.print.base.step_width = 2.0 * hw;
            assert!(d.validate().unwrap_err().iter().any(|e| e.contains("box step")));
            d.print.base.step_width = 2.0 * hw + 20.0;
            d.print.base.step_depth = d.depth;
            assert!(d.validate().unwrap_err().iter().any(|e| e.contains("step_depth")));
        }
    }

    #[test]
    fn shell_body_rear_is_the_driver_boss() {
        let d = presets::tritonia_tuned();
        assert_eq!(d.print.max_overhang_deg, 90.0);
        let p = print_body(&d, &MeshSizing::quick());
        let rm = 0.5 * d.print.driver.bolt_circle + 0.5 * d.print.driver.hole_outer_diameter() + d.print.wall;
        for w in p.report.rear_footprint_mm {
            assert!((w - 2.0 * rm).abs() < 1.0, "{:?} vs boss Ø{}", p.report.rear_footprint_mm, 2.0 * rm);
        }
        // The shell keeps `wall` around the cavity: sample the outer body.
        let s = HornSurface::new(&d);
        let outer = OuterBody::new(&d, &s, 192, 110);
        for i in 1..40 {
            let z = (d.depth - d.faceplate.thickness) * i as f64 / 40.0;
            for k in 0..32 {
                let t = k as f64 * PI / 16.0;
                assert!(outer.radius(z, t) >= s.radius(z, t) + d.print.wall - 0.05, "z {z} θ {t}");
            }
        }
    }

    #[test]
    fn leg_channel_stays_under_the_plain_body() {
        for d in presets::all() {
            let mut d = d.clone();
            d.print.base.kind = BaseKind::Legs;
            let p = print_body(&d, &MeshSizing::quick());
            assert!(p.report.watertight, "{}", d.name);
            assert_eq!(p.cuts.len(), 1, "{}", d.name);
            let ch = &p.cuts[0];
            let lm = LoftMesh { vertices: ch.vertices.clone(), triangles: ch.triangles.clone(), tags: vec![] };
            assert!(lm.signed_volume() > 0.0);
            assert!(edge_report(&ch.vertices, &ch.triangles, None).is_closed());
            let mut plain = d.clone();
            plain.print.base.kind = BaseKind::None;
            let s = HornSurface::new(&plain);
            let body = OuterBody::new(&plain, &s, 192, 110);
            let y_min = ch.vertices.iter().map(|v| v[1]).fold(f64::INFINITY, f64::min);
            assert!(y_min < -base_floor(&d));
            // Ceiling vertices sit below the plain body at their abscissa.
            for v in ch.vertices.iter().filter(|v| v[1] > y_min + 1e-9 && v[2] >= body.z_bottom) {
                for k in 0..720 {
                    let t = PI * (1.0 + (k as f64 + 0.5) / 720.0);
                    let r = body.radius(v[2], t);
                    if (r * t.cos() - v[0]).abs() < 0.2 {
                        assert!(v[1] < r * t.sin(), "{}: {v:?} cuts the body", d.name);
                    }
                }
            }
        }
    }

    #[test]
    fn tritonia_print_has_expected_holes_and_size() {
        let d = presets::tritonia_like();
        let p = print_body(&d, &MeshSizing::quick());
        assert_eq!(p.holes.iter().filter(|h| h.kind == "faceplate").count(), 8);
        assert_eq!(p.holes.iter().filter(|h| h.kind == "driver").count(), 4);
        assert!((p.report.size_mm[0] - 208.0).abs() < 0.5, "{:?}", p.report.size_mm);
        assert!((p.report.size_mm[2] - (d.depth + d.print.rear_thickness)).abs() < 1e-6);
        assert!(p.report.horn_overhang_area_cm2 < 0.5, "{:?}", p.report);
    }

    #[test]
    fn printed_thread_driver_holes() {
        use horn_geometry::waveguide::design::HoleStyle;
        let mut d = presets::tritonia_tuned();
        let insert = print_body(&d, &MeshSizing::quick());
        d.print.driver.hole_style = HoleStyle::Thread;
        d.validate().unwrap();
        let p = print_body(&d, &MeshSizing::quick());
        let drv: Vec<_> = p.holes.iter().filter(|h| h.kind == "driver").collect();
        assert_eq!(drv.len(), 4);
        for h in &drv {
            let [major, pitch] = h.thread.expect("thread");
            assert!((major - 6.3).abs() < 1e-9 && (pitch - 1.0).abs() < 1e-9, "{major} {pitch}");
            assert!((h.diameter - (6.0 - 1.0825 + 0.3)).abs() < 1e-9);
        }
        assert!(p.holes.iter().filter(|h| h.kind != "driver").all(|h| h.thread.is_none()));
        // The M6 thread is narrower than the 8 mm insert hole: a smaller boss.
        assert!(p.report.rear_footprint_mm[0] < insert.report.rear_footprint_mm[0]);
        assert!(p.report.notes.iter().any(|n| n.contains("printed M6 threads")), "{:?}", p.report.notes);
        // Insert holes serialize without a thread key (older consumers).
        assert!(!serde_json::to_string(&insert.holes[0]).unwrap().contains("thread"));
    }

    fn de250_through() -> WaveguideDesign {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../examples/designs/de250-validation-round130-through.json");
        serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
    }

    #[test]
    fn through_bolt_driver_holes() {
        let d = de250_through();
        d.validate().unwrap();
        let drv = &d.print.driver;
        assert!(drv.is_through());
        let p = print_body(&d, &MeshSizing::quick());
        assert!(p.report.watertight);
        let s = HornSurface::new(&d);
        let outer = OuterBody::new(&d, &s, 192, 110);
        let (rm, zm) = outer.mount.unwrap();
        // A flat flange exactly hole_depth thick, wide enough for the seats.
        assert!(outer.flat_mount);
        assert!((zm - (outer.z_bottom + drv.hole_depth)).abs() < 1e-9);
        assert!((rm - (0.5 * drv.bolt_circle + 0.5 * drv.seat_diameter() + d.print.wall)).abs() < 1e-9);
        assert_eq!(outer.boss_profile(zm + 0.01), 0.0);
        // The mesh has the flange's top face: vertices at z_mount well
        // outside the body, out to the boss edge.
        let top: Vec<f64> = p.mesh.vertices.iter().filter(|v| (v[2] - zm).abs() < 1e-6).map(|v| v[0].hypot(v[1])).collect();
        assert!(top.iter().any(|&r| (r - rm).abs() < 0.5) && top.iter().any(|&r| r < 0.5 * drv.bolt_circle - 0.5 * drv.seat_diameter()));
        let bolts: Vec<_> = p.holes.iter().filter(|h| h.kind == "driver").collect();
        assert_eq!(bolts.len(), 2);
        assert!(!p.holes.iter().any(|h| h.kind == "driver_nut"));
        for b in &bolts {
            // M6: 6.9 mm clearance right through the flange.
            assert!((b.diameter - 6.9).abs() < 1e-9 && b.thread.is_none());
            assert!(b.z0 < outer.z_bottom && b.z1 > zm);
            // Nothing over the nut seat for the clear height.
            assert!(nut_blocked(&outer, b.center, drv.seat_diameter(), zm, zm + NUT_ACCESS).is_none());
        }
        assert!(p.report.notes.iter().any(|n| n.contains("8.0 mm flange to M6 nuts")), "{:?}", p.report.notes);
        assert!(!p.report.notes.iter().any(|n| n.contains("horn wall")), "{:?}", p.report.notes);
    }

    #[test]
    fn through_bolt_under_a_base_gets_nut_pockets() {
        // A flat base wraps the boss's cone, so the seats are pockets cut
        // down through the cone to the flange instead.
        let mut d = de250_through();
        d.print.base.kind = BaseKind::Flat;
        let p = print_body(&d, &MeshSizing::quick());
        let s = HornSurface::new(&d);
        let outer = OuterBody::new(&d, &s, 192, 110);
        assert!(!outer.flat_mount);
        let (_, zm) = outer.mount.unwrap();
        let nuts: Vec<_> = p.holes.iter().filter(|h| h.kind == "driver_nut").collect();
        assert_eq!(nuts.len(), 2);
        for n in nuts {
            assert!((n.diameter - 17.0).abs() < 1e-9 && n.z0 == zm);
        }
    }

    #[test]
    fn through_bolt_nuts_buried_in_a_45_degree_body() {
        // The stock validation horn's chamfer grows the body at 45° from
        // the flange, so the wall closes in right over the nuts.
        let mut d = presets::de250_validation();
        d.print.driver = de250_through().print.driver;
        let p = print_body(&d, &MeshSizing::quick());
        assert!(p.report.watertight);
        assert!(p.report.notes.iter().any(|n| n.contains("mm is clear over the driver nuts")), "{:?}", p.report.notes);
        // So does the rolled lip's default 45° taper.
        let mut d = de250_through();
        d.faceplate.lip_taper_deg = 45.0;
        let p = print_body(&d, &MeshSizing::quick());
        assert!(p.report.watertight);
        assert!(p.report.notes.iter().any(|n| n.contains("mm is clear over the driver nuts")), "{:?}", p.report.notes);
        // Under a base the boss keeps its cone: the pockets are cut down to
        // the flange but run into the wall.
        d.print.base.kind = BaseKind::Flat;
        let p = print_body(&d, &MeshSizing::quick());
        assert!(p.holes.iter().any(|h| h.kind == "driver_nut"));
        assert!(p.report.notes.iter().any(|n| n.contains("nut seats are buried")), "{:?}", p.report.notes);
    }

    #[test]
    fn lip_taper_slims_the_body() {
        // At 45° the lip's taper fills the body out to a cone; at 90° the
        // body follows max overhang and clears the space around the throat.
        let mut d = de250_through();
        let s = HornSurface::new(&d);
        let slim = OuterBody::new(&d, &s, 64, 110);
        d.faceplate.lip_taper_deg = 45.0;
        let cone = OuterBody::new(&d, &s, 64, 110);
        let zm = slim.mount.unwrap().1;
        assert!(cone.upper(zm, 0.0) > 0.5 * d.print.driver.bolt_circle, "{}", cone.upper(zm, 0.0));
        assert!(slim.upper(zm, 0.0) < 0.5 * (d.print.driver.bolt_circle - d.print.driver.seat_diameter()), "{}", slim.upper(zm, 0.0));
        d.faceplate.lip_taper_deg = 30.0;
        assert!(d.validate().unwrap_err().iter().any(|e| e.contains("lip_taper_deg")));
    }

        fn as_lip(d: &WaveguideDesign, rho: f64) -> WaveguideDesign {
        let mut d = d.clone();
        d.faceplate.style = horn_geometry::waveguide::design::FaceplateStyle::Roundover;
        d.faceplate.lip_radius = rho.clamp(d.print.wall, 0.5 * d.depth);
        d.mount.mode = MountMode::Free;
        // The box mount has its own flat front.
        if d.print.base.kind == BaseKind::Box {
            d.print.base.kind = BaseKind::None;
        }
        d.validate().unwrap_or_else(|e| panic!("{}: {:?}", d.name, e));
        d
    }

    #[test]
    fn roundover_bodies_are_closed_and_watertight() {
        for d in presets::all() {
            for rho in [0.0, 12.0, 25.0] {
                let d = as_lip(&d, rho);
                let m = bem_body(&d, &MeshSizing::quick());
                assert!(m.edge_report().is_closed(), "{} ρ{rho}: {:?}", d.name, m.edge_report());
                assert!(m.signed_volume() > 0.0, "{} ρ{rho}", d.name);
                assert_eq!(m.size_stats().slivers, 0, "{} ρ{rho} BEM slivers", d.name);
                for overhang in [45.0, 90.0] {
                    let mut d = d.clone();
                    d.print.max_overhang_deg = overhang;
                    let p = print_body(&d, &MeshSizing::quick());
                    assert!(p.report.watertight, "{} ρ{rho} {overhang}: {:?}", d.name, p.mesh.edge_report());
                    assert!(p.report.volume_cm3 > 10.0, "{}", d.name);
                    assert_eq!(p.mesh.size_stats().slivers, 0, "{} ρ{rho} {overhang} slivers", d.name);
                }
            }
        }
    }

    #[test]
    fn roundover_bases_are_watertight_and_flat() {
        for d in presets::all() {
            for kind in [BaseKind::Flat, BaseKind::Plinth, BaseKind::Legs] {
                let mut d = as_lip(&d, 12.0);
                d.print.base.kind = kind;
                for overhang in [45.0, 90.0] {
                    d.print.max_overhang_deg = overhang;
                    let p = print_body(&d, &MeshSizing::quick());
                    assert!(p.report.watertight, "{} {kind:?} {overhang}: {:?}", d.name, p.mesh.edge_report());
                    assert_eq!(p.mesh.size_stats().slivers, 0, "{} {kind:?} {overhang} slivers", d.name);
                    let y_min = p.mesh.vertices.iter().map(|v| v[1]).fold(f64::INFINITY, f64::min);
                    assert!(y_min <= -base_floor(&d) + 1e-6, "{}: {y_min}", d.name);
                    // Chord sag, as in flat_base_bodies_are_watertight_and_flat.
                    assert!(y_min >= -base_floor(&d) - BASE_GAP - 0.1 || !p.report.notes.is_empty(), "{}: {y_min}", d.name);
                }
                if kind == BaseKind::Legs {
                    assert_eq!(print_body(&d, &MeshSizing::quick()).cuts.len(), 1, "{}", d.name);
                }
            }
        }
    }

    #[test]
    fn roundover_has_no_faceplate_holes() {
        let d = as_lip(&presets::tritonia_like(), 12.0);
        assert_eq!(d.faceplate.hole_count, 8);
        let p = print_body(&d, &MeshSizing::quick());
        assert_eq!(p.holes.iter().filter(|h| h.kind == "faceplate").count(), 0);
        assert_eq!(p.holes.iter().filter(|h| h.kind == "driver").count(), 4);
    }

    #[test]
    fn roundover_lip_fits_its_extents_and_prints_support_free() {
        for d in presets::all() {
            let mut d = as_lip(&d, 15.0);
            d.print.max_overhang_deg = 45.0;
            let lip = Lip::new(&d).unwrap();
            let p = print_body(&d, &MeshSizing::quick());
            let z_max = p.mesh.vertices.iter().map(|v| v[2]).fold(f64::NEG_INFINITY, f64::max);
            assert!(z_max >= d.depth - 1e-9 && z_max <= d.depth + lip.protrusion() + 1e-6, "{}: front at {z_max}", d.name);
            let (w, _) = plate_size(&d);
            assert!((p.report.size_mm[0] - w).abs() < 0.5, "{}: {:?} vs {w}", d.name, p.report.size_mm);
            let (_, top, bottom) = lip.extents();
            assert!((p.report.size_mm[1] - (top + bottom)).abs() < 0.5, "{}: {:?}", d.name, p.report.size_mm);
            // Nothing on the lip or the join band overhangs past 45°, give or
            // take faceting (the 45° body below facets a few degrees past it,
            // as with the chamfer ledge).
            let lim = -(48f64.to_radians().sin());
            let mut over = 0.0;
            for (t, &tag) in p.mesh.triangles.iter().zip(&p.mesh.tags) {
                let [a, b, c] = t.map(|i| p.mesh.vertices[i as usize]);
                if tag == TAG_HORN || a[2].min(b[2]).min(c[2]) < lip.join_z() - 1e-9 {
                    continue;
                }
                let n = cross(sub(b, a), sub(c, a));
                if n[2] / norm(n) < lim {
                    over += 0.5 * norm(n);
                }
            }
            assert!(over < 1.0, "{}: {over} mm² of lip overhang", d.name);
        }
        // A wall tangent to the baffle leaves the lip flush with the rim plane.
        let d = presets::free_round_lip();
        assert!(Lip::new(&d).unwrap().protrusion() < 0.5);
    }

    #[test]
    fn roundover_keeps_the_wall() {
        for d in presets::all() {
            let d = as_lip(&d, 0.0);
            let s = HornSurface::new(&d);
            let lip = Lip::new(&d).unwrap();
            let outer = OuterBody::new(&d, &s, 192, 110);
            let wall = d.print.wall;
            for k in 0..64 {
                let t = (k as f64 + 0.5) * PI / 32.0;
                for i in 1..40 {
                    let z = outer.z_top * i as f64 / 40.0;
                    assert!(outer.radius(z, t) >= s.radius(z, t) + wall - 0.05, "{}: z {z} θ {t}", d.name);
                }
                // The join band from the arc end down to the body.
                let (re, ze) = lip.end(t);
                for i in 0..=20 {
                    let u = i as f64 / 20.0;
                    let z = lerp(ze, outer.z_top, u);
                    let r = lerp(re, outer.radius(outer.z_top, t), u);
                    assert!(r >= s.radius(z, t) + 0.5 * wall, "{}: band at z {z} θ {t}", d.name);
                }
            }
        }
    }

    fn as_dome(d: &WaveguideDesign) -> WaveguideDesign {
        let mut d = d.clone();
        d.print.driver.kind = horn_geometry::waveguide::design::DriverKind::DomeTweeter;
        d
    }

    #[test]
    fn dome_mount_on_every_preset_is_closed_and_watertight() {
        for d in presets::all() {
            // A pegged seat's relief must stay behind the throat (land >= lip_height).
            let min_land = if d.is_pegged() { d.print.tweeter.lip_height } else { 0.0 };
            for land in [min_land, 2.0] {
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

    fn with_plug(d: &WaveguideDesign, diameter: f64, length: f64, nose: horn_geometry::waveguide::phase_plug::PlugNose) -> WaveguideDesign {
        let mut d = d.clone();
        d.phase_plug = PhasePlug { enabled: true, diameter, length, nose_length: 0.5 * diameter, nose };
        d
    }

    /// A plug on a flat piston or on a dome: the body stays closed and
    /// passes the solver's checks, the plug is rigid, and the driven area
    /// is the ring left around it.
    #[test]
    fn phase_plug_bodies_are_closed_rings_around_the_plug() {
        use horn_geometry::waveguide::phase_plug::PlugNose;
        for (base, diameter, length) in [(presets::round_os(), 12.0, 20.0), (presets::tritonia_tuned(), 18.0, 10.0), (presets::dome_tweeter_round(), 16.0, 8.0)] {
            for nose in [PlugNose::Round, PlugNose::Ogive, PlugNose::Cone] {
                for mode in [MountMode::Baffle, MountMode::Free] {
                    let mut d = with_plug(&base, diameter, length, nose);
                    d.mount.mode = mode;
                    assert!(d.validate().is_ok(), "{}: {:?}", d.name, d.validate());
                    for sizing in [MeshSizing::quick(), MeshSizing::full()] {
                        let m = bem_body(&d, &sizing);
                        assert!(m.edge_report().is_closed(), "{} {nose:?} {mode:?}", d.name);
                        assert!(m.signed_volume() > 0.0);
                        assert_eq!(m.size_stats().slivers, 0, "{} {nose:?} {mode:?}", d.name);
                        bem_check(&d, &sizing).unwrap_or_else(|e| panic!("{} {nose:?} {mode:?}: {e}", d.name));
                        // The tip is rigid wall; no source vertex is inside the plug radius.
                        let rp = 0.5 * diameter;
                        let tip = m.vertices.iter().map(|v| v[2]).fold(f64::NEG_INFINITY, f64::max);
                        assert!(tip >= length - 1e-9);
                        let mut area = 0.0;
                        for (t, &tag) in m.triangles.iter().zip(&m.tags) {
                            let [a, b, c] = t.map(|i| m.vertices[i as usize]);
                            if tag == TAG_SOURCE {
                                for v in [a, b, c] {
                                    assert!(v[0].hypot(v[1]) >= rp - 1e-9, "source inside the plug: {v:?}");
                                }
                                area += 0.5 * cross(sub(b, a), sub(c, a))[2];
                            }
                        }
                        // Projected source area of the quarter model.
                        let want = 0.25 * d.source_area();
                        assert!((area / want - 1.0).abs() < 0.03, "{} area {area} vs {want}", d.name);
                    }
                }
            }
        }
    }

    /// The solver sees the plug: it is rigid surface in the problem, it
    /// carries pressure and force, and it changes the radiated field beyond
    /// what the ring source alone does (the plain body with the source's
    /// centre made rigid).
    #[test]
    fn horn_bem_sees_the_phase_plug() {
        use horn_bem::{solve_frequency, Complex64, PreparedProblem, Problem, SolveOptions};
        let d = presets::dome_tweeter_plug();
        let mut plain = d.clone();
        plain.phase_plug.enabled = false;
        let rp = d.phase_plug.radius();
        let solve = |m: &TaggedMesh, tags: Vec<u32>| {
            let mesh = horn_bem::BemMesh {
                vertices: m.vertices.iter().map(|v| [v[0] * 1e-3, v[1] * 1e-3, (v[2] - d.depth) * 1e-3]).collect(),
                triangles: m.triangles.clone(),
                tags,
            };
            let problem = Problem {
                mesh,
                velocities: std::collections::HashMap::from([(TAG_SOURCE, Complex64::new(1.0, 0.0))]),
                element_velocities: None,
                observation_points: vec![[0.0, 0.0, 2.0], [2.0 * 0.866, 0.0, 1.0]],
            };
            let opts = SolveOptions { symmetry: horn_bem::Symmetry::XY, compute_surface_pressure: true, ..SolveOptions::default() };
            solve_frequency(&PreparedProblem::new(problem, opts).unwrap(), 10_000.0).unwrap()
        };
        let with = bem_body(&d, &MeshSizing::quick());
        let n_plug = with.tags.iter().filter(|&&t| t == TAG_PLUG).count();
        assert!(n_plug >= 8, "{n_plug} plug triangles");
        assert_eq!(bem_summary(&with).triangles_by_tag[&TAG_PLUG], n_plug);
        let r = solve(&with, with.tags.clone());
        let sp = r.surface_pressure.as_ref().unwrap();
        let mean = |tag: u32| {
            let v: Vec<f64> = sp.iter().zip(&with.tags).filter(|(_, &t)| t == tag).map(|(p, _)| p.norm()).collect();
            v.iter().sum::<f64>() / v.len() as f64
        };
        assert!(mean(TAG_PLUG) > 0.3 * mean(TAG_SOURCE), "plug {} vs source {}", mean(TAG_PLUG), mean(TAG_SOURCE));
        assert!(r.force_by_tag[&TAG_PLUG].norm() > 0.0);
        // Ring source alone: the plain body, centre of the source rigid.
        let plain_m = bem_body(&plain, &MeshSizing::quick());
        let ring_tags: Vec<u32> = plain_m
            .triangles
            .iter()
            .zip(&plain_m.tags)
            .map(|(t, &tag)| {
                let c = t.iter().fold([0.0; 2], |a, &i| [a[0] + plain_m.vertices[i as usize][0] / 3.0, a[1] + plain_m.vertices[i as usize][1] / 3.0]);
                if tag == TAG_SOURCE && c[0].hypot(c[1]) < rp { TAG_HORN } else { tag }
            })
            .collect();
        let ring = solve(&plain_m, ring_tags);
        let db = |r: &horn_bem::FrequencyResult, i: usize| 20.0 * r.pressure_at_points[i].norm().log10();
        let off = |r: &horn_bem::FrequencyResult| db(r, 1) - db(r, 0);
        assert!((off(&r) - off(&ring)).abs() > 1.0, "60° re on-axis: plug {:.2} dB, ring only {:.2} dB", off(&r), off(&ring));
    }

    #[test]
    fn phase_plug_prints_as_its_own_closed_solid() {
        let d = presets::dome_tweeter_plug();
        let p = print_body(&d, &MeshSizing::preview());
        let plug = p.plug.expect("plug solid");
        let rep = crate::quality::edge_report(&plug.vertices, &plug.triangles, None);
        assert!(rep.is_closed(), "{rep:?}");
        let z_lo = plug.vertices.iter().map(|v| v[2]).fold(f64::INFINITY, f64::min);
        let z_hi = plug.vertices.iter().map(|v| v[2]).fold(f64::NEG_INFINITY, f64::max);
        assert!((z_lo - d.plug_base_z()).abs() < 1e-9 && (z_hi - d.phase_plug.length).abs() < 1e-9, "{z_lo} {z_hi}");
        assert!(print_body(&presets::dome_tweeter_round(), &MeshSizing::preview()).plug.is_none());
    }

    #[test]
    fn phase_plug_limits() {
        use horn_geometry::waveguide::phase_plug::PlugNose;
        let d = presets::round_os();
        // Wider than the throat less 1 mm all round.
        assert!(with_plug(&d, d.throat.diameter - 1.0, 10.0, PlugNose::Round).validate().is_err());
        // Tip beyond the mouth.
        assert!(with_plug(&d, 10.0, d.depth, PlugNose::Round).validate().is_err());
        // On a dome the tip must clear the plug's base on the dome.
        let dome = presets::dome_tweeter_round();
        assert!(with_plug(&dome, 10.0, 1.0, PlugNose::Round).validate().is_err());
        assert!(with_plug(&dome, 10.0, 4.0, PlugNose::Round).validate().is_ok());
    }
}

