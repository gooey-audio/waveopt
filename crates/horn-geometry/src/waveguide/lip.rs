//! Rolled lip in place of the faceplate (`faceplate.style = roundover`).
//!
//! Each azimuth is handled in its own meridian half-plane (r, z), like the
//! horn wall and the outer body. A circle of radius ρ starts tangent to the
//! wall at the rim, rolls over the top and past the outermost point, and
//! stops where its tangent points 45° inward and back. A taper runs on
//! from there into the outer shell: at the default 45° the part prints
//! support-free mouth-up; `faceplate.lip_taper_deg` steepens it.
//!
//! With wall angle β at the mouth (from the axis), tangent t = (sinβ, cosβ)
//! and centre c = (R + ρcosβ, L − ρsinβ):
//!   r(φ) = R + ρ(cosβ − cos(β+φ)),  z(φ) = L − ρsinβ + ρsin(β+φ),
//! for φ in [0, 5π/4 − β]. The lip stands ρ(1 − sinβ) proud of the rim
//! plane; with a wall tangent to the baffle (β = 90°) it is flush.
//!
//! The arc is measured along the polar ray, so on rectangle corners the lip
//! is narrower in plan than its radius (exact on circles).

use std::f64::consts::{FRAC_1_SQRT_2, PI};

use super::design::WaveguideDesign;
use super::surface::HornSurface;

/// Azimuth samples for the extents and the join height.
const N_SAMPLES: usize = 720;

#[derive(Debug, Clone)]
pub struct Lip {
    surface: HornSurface,
    rho: f64,
    depth: f64,
    /// Radius lost per mm down the taper: tan(lip_taper_deg), infinite at 90°.
    taper_slope: f64,
    join_z: f64,
    /// (max |x|, max y, max −y) of the outermost edge.
    extents: (f64, f64, f64),
    protrusion: f64,
}

impl Lip {
    /// The lip of a roundover design, `None` for a flange.
    pub fn new(d: &WaveguideDesign) -> Option<Self> {
        d.is_roundover().then(|| Self::with_surface(d, HornSurface::new(d)))
    }

    fn with_surface(d: &WaveguideDesign, surface: HornSurface) -> Self {
        let rho = d.faceplate.lip_radius.max(0.1);
        let taper = d.faceplate.lip_taper_deg.clamp(45.0, 90.0);
        let taper_slope = if taper > 89.99 { f64::INFINITY } else { taper.to_radians().tan() };
        let mut lip = Self { surface, rho, depth: d.depth, taper_slope, join_z: 0.0, extents: (0.0, 0.0, 0.0), protrusion: 0.0 };
        let mut z_end = f64::INFINITY;
        let (mut x, mut y_top, mut y_bot, mut proud) = (0.0f64, 0.0f64, 0.0f64, 0.0f64);
        for i in 0..N_SAMPLES {
            let t = 2.0 * PI * i as f64 / N_SAMPLES as f64;
            let (r, b) = lip.rim(t);
            let ro = r + rho * (1.0 + b.cos());
            x = x.max((ro * t.cos()).abs());
            y_top = y_top.max(ro * t.sin());
            y_bot = y_bot.max(-ro * t.sin());
            proud = proud.max(rho * (1.0 - b.sin()));
            z_end = z_end.min(lip.end(t).1);
        }
        lip.join_z = z_end - (0.25 * rho).clamp(0.5, 4.0);
        lip.extents = (x, y_top, y_bot);
        lip.protrusion = proud;
        lip
    }

    pub fn radius(&self) -> f64 {
        self.rho
    }

    /// Rim radius and wall angle β (from the axis, clamped to [0, π/2]).
    fn rim(&self, theta: f64) -> (f64, f64) {
        let l = self.depth;
        (self.surface.radius(l, theta), self.surface.wall_angle(l, theta).clamp(0.0, 0.5 * PI))
    }

    /// Wall angle at the mouth (radians from the axis).
    pub fn beta(&self, theta: f64) -> f64 {
        self.rim(theta).1
    }

    /// Point (r, z) on the arc, φ = 0 at the rim.
    pub fn rz(&self, theta: f64, phi: f64) -> (f64, f64) {
        let (r, b) = self.rim(theta);
        let rho = self.rho;
        (r + rho * (b.cos() - (b + phi).cos()), self.depth - rho * b.sin() + rho * (b + phi).sin())
    }

    /// Arc parameter of the outermost point.
    pub fn phi_out(&self, theta: f64) -> f64 {
        PI - self.beta(theta)
    }

    /// Arc parameter of the end point (45° tangent).
    pub fn phi_end(&self, theta: f64) -> f64 {
        1.25 * PI - self.beta(theta)
    }

    /// Outermost radius of the lip at an azimuth.
    pub fn outer_radius(&self, theta: f64) -> f64 {
        let (r, b) = self.rim(theta);
        r + self.rho * (1.0 + b.cos())
    }

    /// End of the arc (r, z), where the taper starts.
    pub fn end(&self, theta: f64) -> (f64, f64) {
        let (r, b) = self.rim(theta);
        let rho = self.rho;
        (r + rho * (b.cos() + FRAC_1_SQRT_2), self.depth - rho * (b.sin() + FRAC_1_SQRT_2))
    }

    /// The taper below the arc end: radius at height z (−∞ below the arc
    /// end for a 90° taper, which leaves the body to the shell).
    pub fn taper(&self, theta: f64, z: f64) -> f64 {
        let (re, ze) = self.end(theta);
        let dz = ze - z;
        if dz <= 0.0 { re } else { re - dz * self.taper_slope }
    }

    /// Height where the lip joins the outer body (below every arc end).
    pub fn join_z(&self) -> f64 {
        self.join_z
    }

    /// Half extents of the outermost edge: (max |x|, max y, max −y).
    pub fn extents(&self) -> (f64, f64, f64) {
        self.extents
    }

    /// How far the lip stands in front of the rim plane (mm).
    pub fn protrusion(&self) -> f64 {
        self.protrusion
    }

    /// Side section (z, r) at an azimuth: the arc and the start of the taper.
    pub fn section(&self, theta: f64, n: usize) -> Vec<[f64; 2]> {
        let pe = self.phi_end(theta);
        let mut pts: Vec<[f64; 2]> = (0..=n)
            .map(|i| {
                let (r, z) = self.rz(theta, pe * i as f64 / n as f64);
                [z, r]
            })
            .collect();
        let zj = self.join_z;
        pts.push([zj, self.taper(theta, zj)]);
        pts
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::design::FaceplateStyle;
    use crate::waveguide::presets;

    fn lips() -> Vec<(String, Lip)> {
        presets::all()
            .into_iter()
            .map(|mut d| {
                d.faceplate.style = FaceplateStyle::Roundover;
                d.faceplate.lip_radius = 12.0;
                (d.name.clone(), Lip::new(&d).unwrap())
            })
            .collect()
    }

    #[test]
    fn flange_has_no_lip() {
        assert!(Lip::new(&presets::round_os()).is_none());
    }

    #[test]
    fn arc_starts_on_the_rim_tangent_to_the_wall() {
        for (name, lip) in lips() {
            for i in 0..16 {
                let t = 2.0 * PI * i as f64 / 16.0;
                let (r0, z0) = lip.rz(t, 0.0);
                assert!((r0 - lip.surface.radius(lip.depth, t)).abs() < 1e-9, "{name}");
                assert!((z0 - lip.depth).abs() < 1e-9, "{name}");
                let (r1, z1) = lip.rz(t, 1e-6);
                let ang = (r1 - r0).atan2(z1 - z0);
                assert!((ang - lip.beta(t)).abs() < 0.1f64.to_radians(), "{name}: tangent off at θ={t}");
            }
        }
    }

    #[test]
    fn outer_radius_and_end_match_the_arc() {
        for (name, lip) in lips() {
            for i in 0..8 {
                let t = 2.0 * PI * i as f64 / 8.0 + 0.1;
                let pe = lip.phi_end(t);
                let max_r = (0..=4000).map(|k| lip.rz(t, pe * k as f64 / 4000.0).0).fold(0.0, f64::max);
                assert!((max_r - lip.outer_radius(t)).abs() < 1e-4, "{name}");
                let (re, ze) = lip.end(t);
                let (ra, za) = lip.rz(t, pe);
                assert!((re - ra).abs() < 1e-9 && (ze - za).abs() < 1e-9, "{name}");
                // Tangent at the end runs 45° inward and back.
                let (rb, zb) = lip.rz(t, pe - 1e-6);
                let ang = (ra - rb).atan2(za - zb);
                assert!((ang + 0.75 * PI).abs() < 1e-3, "{name}: end tangent {ang}");
                assert!(lip.join_z() < ze, "{name}");
                assert!(lip.rz(t, pe * 0.37).0 >= lip.surface.radius(lip.depth, t) - 1e-9, "{name}");
            }
        }
    }

    #[test]
    fn protrusion_is_bounded() {
        for (name, lip) in lips() {
            assert!(lip.protrusion() >= 0.0 && lip.protrusion() <= lip.radius() + 1e-9, "{name}");
        }
    }
}
