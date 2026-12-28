//! The horn wall as a function r(z, theta): OS-SE profile per azimuth,
//! coverage-angle crease layers, morph onto the fixed rim, and flutes.
//!
//! OS-SE (Ath): r(z) = sqrt((k r0)^2 + 2 k r0 z tan(a0) + z^2 tan^2(alpha))
//!                    + r0 (1 - k) + (s L / q) (1 - (1 - (q z / L)^n)^(1/n))

use std::f64::consts::PI;

use super::design::{CoverageMode, CreaseKind, WaveguideDesign};
use super::shapes::{rim_outline, Outline};

const MIN_ALPHA: f64 = 2.0 * PI / 180.0;
const MAX_ALPHA: f64 = 85.0 * PI / 180.0;

/// Evaluator for the inner horn wall.
#[derive(Debug, Clone)]
pub struct HornSurface {
    pub r0: f64,
    pub length: f64,
    k: f64,
    tan_a0: f64,
    n: f64,
    q: f64,
    s0: f64,
    s_hv: f64,
    guide: f64,
    mode: CoverageMode,
    half_h: f64,
    half_v: f64,
    skew: f64,
    taper: f64,
    layers: Vec<(CreaseKind, f64, f64, f64, f64)>,
    twist: f64,
    fixed_part: f64,
    rate: f64,
    flute_count: u32,
    flute_depth: f64,
    flute_sharp: f64,
    flute_start: f64,
    flute_end: f64,
    flute_phase: f64,
    flute_mean: f64,
    organic: super::organic::Organic,
    pinch: super::pinch::Pinch,
    sculpt: Vec<super::sculpt::Bump>,
    pinch_moments: (f64, f64),
    pub rim: Outline,
}

impl HornSurface {
    pub fn new(d: &WaveguideDesign) -> Self {
        let deg = PI / 180.0;
        let p = &d.profile;
        let f = &d.flutes;
        let flute_mean = {
            let m = 2048;
            (0..m)
                .map(|i| ((i as f64 + 0.5) / m as f64 * PI).cos().abs().powf(f.sharpness.max(0.01)))
                .sum::<f64>()
                / m as f64
        };
        Self {
            r0: d.throat_radius(),
            length: d.depth,
            k: p.os_k,
            tan_a0: (d.throat.angle_deg * deg).tan(),
            n: p.term_n.max(1.0),
            q: p.term_q.clamp(1e-3, 1.0),
            s0: p.term_s,
            s_hv: p.term_s_hv,
            guide: p.guide_fraction,
            mode: p.coverage_mode,
            half_h: 0.5 * p.coverage_h_deg * deg,
            half_v: 0.5 * p.coverage_v_deg * deg,
            skew: p.v_skew_deg * deg,
            taper: p.h_taper_deg * deg,
            layers: d
                .creases
                .iter()
                .map(|c| (c.kind, c.harmonic as f64, c.amplitude_deg * deg, c.sharpness.max(0.01), c.phase_deg * deg))
                .collect(),
            twist: d.crease_twist_deg * deg,
            fixed_part: d.morph.fixed_part.clamp(0.0, 0.999),
            rate: d.morph.rate.max(1e-3),
            flute_count: f.count,
            flute_depth: f.depth,
            flute_sharp: f.sharpness.max(0.01),
            flute_start: f.start,
            flute_end: f.end,
            flute_phase: f.phase_deg * deg,
            flute_mean,
            organic: d.organic.clone(),
            pinch: d.pinch.clone(),
            sculpt: d.sculpt.clone(),
            pinch_moments: d.pinch.moments(),
            rim: rim_outline(d),
        }
    }

    /// Termination flare s(theta).
    fn term_s(&self, theta: f64) -> f64 {
        self.s0 + self.s_hv * theta.cos().powi(2)
    }

    /// Termination term T(z, theta).
    fn termination(&self, z: f64, theta: f64) -> f64 {
        let l = self.length;
        let x = (self.q * z / l).clamp(0.0, 1.0);
        let inner = (1.0 - x.powf(self.n)).max(0.0).powf(1.0 / self.n);
        self.term_s(theta) * l / self.q * (1.0 - inner)
    }

    /// OS part without termination.
    fn os(&self, z: f64, tan_alpha: f64) -> f64 {
        let kr = self.k * self.r0;
        (kr * kr + 2.0 * kr * z * self.tan_a0 + z * z * tan_alpha * tan_alpha).max(0.0).sqrt()
            + self.r0 * (1.0 - self.k)
    }

    /// Base coverage half-angle before crease layers.
    pub fn base_alpha(&self, theta: f64) -> f64 {
        match self.mode {
            CoverageMode::Manual => {
                // Keele's defined-coverage horn: skew aims the vertical
                // pattern down, taper narrows H coverage towards the top.
                let s = theta.sin();
                let s2 = s * s;
                let half_h = self.half_h - 0.25 * self.taper * s;
                let half_v = self.half_v - 0.5 * self.skew * s;
                half_h * (1.0 - s2) + half_v * s2
            }
            CoverageMode::Auto => {
                let l = self.length;
                let kr = self.k * self.r0;
                let target = self.guide * self.rim.radius(theta);
                let a = target - self.r0 * (1.0 - self.k) - self.termination(l, theta);
                if a <= 0.0 {
                    return MIN_ALPHA;
                }
                let t2 = (a * a - kr * kr - 2.0 * kr * l * self.tan_a0) / (l * l);
                if t2 <= 0.0 {
                    MIN_ALPHA
                } else {
                    t2.sqrt().atan().clamp(MIN_ALPHA, MAX_ALPHA)
                }
            }
        }
    }

    /// Crease modulation (radians of coverage angle) at azimuth and depth fraction.
    pub fn crease(&self, theta: f64, t: f64) -> f64 {
        let twist = self.twist * t;
        let theta = self.organic.angle(theta, t);
        let scale = self.organic.sharpness_scale(t);
        self.layers
            .iter()
            .map(|&(kind, m, amp, p, phase)| {
                let c = (m * (theta - phase - twist)).cos();
                let g = match kind {
                    CreaseKind::Signed => c.signum() * c.abs().powf(p * scale),
                    CreaseKind::Peaks => c.abs().powf(p * scale),
                };
                amp * g * self.organic.envelope(t)
            })
            .sum()
    }

    /// Final coverage half-angle alpha(theta, t).
    pub fn alpha(&self, theta: f64, t: f64) -> f64 {
        (self.base_alpha(theta) + self.crease(theta, t)).clamp(MIN_ALPHA, MAX_ALPHA)
    }

    /// OS-SE radius before morph.
    pub fn r_osse(&self, z: f64, theta: f64) -> f64 {
        let t = (z / self.length).clamp(0.0, 1.0);
        self.os(z, self.alpha(theta, t).tan()) + self.termination(z, theta)
    }

    fn morph_weight(&self, t: f64) -> f64 {
        if t <= self.fixed_part {
            0.0
        } else {
            ((t - self.fixed_part) / (1.0 - self.fixed_part)).powf(self.rate)
        }
    }

    fn flute(&self, theta: f64, t: f64) -> f64 {
        if self.flute_count == 0 || self.flute_depth == 0.0 || t <= self.flute_start || t >= self.flute_end {
            return 0.0;
        }
        let u = (t - self.flute_start) / (self.flute_end - self.flute_start);
        let env = (PI * u).sin().powi(2);
        let theta = self.organic.angle(theta, t);
        let g = (0.5 * self.flute_count as f64 * (theta - self.flute_phase)).cos().abs().powf(self.flute_sharp * self.organic.sharpness_scale(t));
        self.flute_depth * env * self.organic.envelope(t) * (g - self.flute_mean)
    }

    /// Wall radius at axial position z (0..=L) and azimuth theta.
    pub fn radius(&self, z: f64, theta: f64) -> f64 {
        let l = self.length;
        let z = z.clamp(0.0, l);
        let t = z / l;
        let base = self.r_osse(z, theta);
        let w = self.morph_weight(t);
        let r = if w > 0.0 {
            base + w * (self.rim.radius(theta) - self.r_osse(l, theta))
        } else {
            base
        };
        let r = r * self.pinch.factor(theta, t, self.pinch_moments) * super::sculpt::factor(&self.sculpt, theta, t);
        (r + self.flute(theta, t) + self.organic.petals(theta, t)).max(0.05 * self.r0)
    }

    pub fn point(&self, z: f64, theta: f64) -> [f64; 3] {
        let r = self.radius(z, theta);
        [r * theta.cos(), r * theta.sin(), z]
    }

    /// Deepest point of the horn cavity below the axis (mm, positive) over
    /// `z0..z1`: max r(z, θ)·|sin θ| on the lower half. The bore (r0) below
    /// the throat.
    pub fn depth_below(&self, z0: f64, z1: f64) -> f64 {
        let n_theta = 96;
        let n_z = (((z1 - z0) / 0.5).ceil() as usize).max(1);
        let mut out: f64 = 0.0;
        for i in 0..=n_z {
            let z = z0 + (z1 - z0) * i as f64 / n_z as f64;
            if z <= 0.0 {
                out = out.max(self.r0);
                continue;
            }
            let z = z.min(self.length);
            for k in 0..n_theta {
                let theta = std::f64::consts::PI * (1.0 + (k as f64 + 0.5) / n_theta as f64);
                out = out.max(self.radius(z, theta) * -theta.sin());
            }
        }
        out
    }

    /// Wall angle from the axis (radians) in the meridian plane.
    pub fn wall_angle(&self, z: f64, theta: f64) -> f64 {
        let h = 1e-4 * self.length;
        let z0 = (z - h).max(0.0);
        let z1 = (z + h).min(self.length);
        let dr = self.radius(z1, theta) - self.radius(z0, theta);
        dr.atan2(z1 - z0)
    }

    /// Axial sample positions spaced by arc length along the longest
    /// meridian so that consecutive rings are about `h` apart. Clustering
    /// near the mouth handles the steep termination flare.
    pub fn axial_stations(&self, h_throat: f64, h_mouth: f64, n_theta: usize) -> Vec<f64> {
        let l = self.length;
        let m = 1200;
        let thetas: Vec<f64> = (0..n_theta).map(|i| (i as f64 + 0.5) * 2.0 * PI / n_theta as f64).collect();
        // Dense z grid clustered at the mouth.
        let zs: Vec<f64> = (0..=m).map(|i| {
            let u = i as f64 / m as f64;
            l * (1.0 - (1.0 - u).powi(3)) * 0.5 + l * u * 0.5
        }).collect();
        let mut cum = vec![0.0; zs.len()];
        let mut prev: Vec<f64> = thetas.iter().map(|&th| self.radius(0.0, th)).collect();
        for i in 1..zs.len() {
            let dz = zs[i] - zs[i - 1];
            let mut ds_max: f64 = 0.0;
            for (j, &th) in thetas.iter().enumerate() {
                let r = self.radius(zs[i], th);
                ds_max = ds_max.max((dz * dz + (r - prev[j]).powi(2)).sqrt());
                prev[j] = r;
            }
            cum[i] = cum[i - 1] + ds_max;
        }
        let total = cum[zs.len() - 1];
        // March along arc length with a linearly graded target size, then
        // rescale so the last station lands exactly on the mouth.
        let mut arc = vec![0.0];
        let mut s = 0.0;
        while s < total {
            let h = (h_throat + (h_mouth - h_throat) * (s / total)).max(1e-3);
            s += h;
            arc.push(s);
        }
        if arc.len() > 2 && (s - total) > 0.5 * (s - arc[arc.len() - 2]) {
            // Closer to drop the overshooting station.
            arc.pop();
        }
        let scale = total / arc.last().copied().unwrap_or(total).max(1e-12);
        let mut stations: Vec<f64> = arc.iter().map(|&a| interp(&cum, &zs, a * scale)).collect();
        stations[0] = 0.0;
        *stations.last_mut().unwrap() = l;
        stations
    }

    /// Meridian arc length (mm) at azimuth theta.
    pub fn meridian_length(&self, theta: f64) -> f64 {
        let m = 800;
        let l = self.length;
        let mut len = 0.0;
        let mut prev = (0.0, self.radius(0.0, theta));
        for i in 1..=m {
            let u = i as f64 / m as f64;
            let z = l * (1.0 - (1.0 - u).powi(2));
            let r = self.radius(z, theta);
            len += ((z - prev.0).powi(2) + (r - prev.1).powi(2)).sqrt();
            prev = (z, r);
        }
        len
    }
}

/// Linear interpolation of y(x) for monotonically increasing xs.
pub fn interp(xs: &[f64], ys: &[f64], x: f64) -> f64 {
    if x <= xs[0] {
        return ys[0];
    }
    let n = xs.len();
    if x >= xs[n - 1] {
        return ys[n - 1];
    }
    let mut lo = 0;
    let mut hi = n - 1;
    while hi - lo > 1 {
        let mid = (lo + hi) / 2;
        if xs[mid] <= x {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    let t = (x - xs[lo]) / (xs[hi] - xs[lo]).max(1e-300);
    ys[lo] + t * (ys[hi] - ys[lo])
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::presets;

    #[test]
    fn throat_radius_and_rim_are_exact() {
        for d in presets::all() {
            let s = HornSurface::new(&d);
            for i in 0..36 {
                let th = i as f64 * PI / 18.0;
                assert!((s.radius(0.0, th) - s.r0).abs() < 1e-6 * s.r0, "{}: throat", d.name);
                let rim = s.rim.radius(th);
                assert!((s.radius(d.depth, th) - rim).abs() < 1e-6 * rim, "{}: rim mismatch at {th}", d.name);
            }
        }
    }

    #[test]
    fn throat_wall_angle_matches_a0() {
        let mut d = presets::tritonia_like();
        d.throat.angle_deg = 10.0;
        d.creases.clear();
        let s = HornSurface::new(&d);
        let a = s.wall_angle(1e-3, 0.3).to_degrees();
        assert!((a - 10.0).abs() < 0.5, "angle {a}");
    }

    #[test]
    fn manual_coverage_asymptote() {
        let mut d = presets::tritonia_like();
        d.profile.coverage_mode = CoverageMode::Manual;
        d.profile.coverage_h_deg = 90.0;
        d.profile.coverage_v_deg = 60.0;
        d.creases.clear();
        let s = HornSurface::new(&d);
        assert!((s.base_alpha(0.0).to_degrees() - 45.0).abs() < 1e-9);
        assert!((s.base_alpha(PI / 2.0).to_degrees() - 30.0).abs() < 1e-9);

        d.profile.v_skew_deg = 30.0;
        d.profile.h_taper_deg = 40.0;
        let s = HornSurface::new(&d);
        assert!((s.base_alpha(0.0).to_degrees() - 45.0).abs() < 1e-9);
        assert!((s.base_alpha(PI).to_degrees() - 45.0).abs() < 1e-9);
        assert!((s.base_alpha(PI / 2.0).to_degrees() - 15.0).abs() < 1e-9, "up = V/2 - skew/2");
        assert!((s.base_alpha(-PI / 2.0).to_degrees() - 45.0).abs() < 1e-9, "down = V/2 + skew/2");
        // Left/right mirror survives; top/bottom does not.
        for th in [0.3, 1.0, 1.4] {
            assert!((s.base_alpha(th) - s.base_alpha(PI - th)).abs() < 1e-12);
            assert!(s.base_alpha(-th) > s.base_alpha(th));
        }
    }

    #[test]
    fn zero_skew_and_taper_are_unchanged() {
        for d in presets::all().into_iter().filter(|d| d.profile.v_skew_deg == 0.0 && d.profile.h_taper_deg == 0.0) {
            let mut m = d.clone();
            m.profile.coverage_mode = CoverageMode::Manual;
            let s = HornSurface::new(&m);
            let deg = PI / 180.0;
            let (hh, hv) = (0.5 * m.profile.coverage_h_deg * deg, 0.5 * m.profile.coverage_v_deg * deg);
            for i in 0..36 {
                let th = i as f64 * PI / 18.0;
                let s2 = th.sin().powi(2);
                assert_eq!(s.base_alpha(th), hh * (1.0 - s2) + hv * s2, "{}", d.name);
            }
        }
    }

    #[test]
    fn tritonia_layers_reproduce_formula() {
        let d = presets::tritonia_like();
        let s = HornSurface::new(&d);
        for i in 0..90 {
            let th = i as f64 * PI / 45.0;
            let expect = -7.0 * (2.0 * th).cos().powi(5) - 16.0 * th.sin().powi(12);
            assert!((s.crease(th, 0.5).to_degrees() - expect).abs() < 1e-9);
        }
    }

    #[test]
    fn stations_cover_depth() {
        let d = presets::tritonia_like();
        let s = HornSurface::new(&d);
        let st = s.axial_stations(4.0, 10.0, 32);
        assert_eq!(st[0], 0.0);
        assert!((st.last().unwrap() - d.depth).abs() < 1e-9);
        for w in st.windows(2) {
            assert!(w[1] > w[0]);
        }
    }
}
