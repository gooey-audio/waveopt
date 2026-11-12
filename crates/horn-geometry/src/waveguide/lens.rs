//! Path-length acoustic lens in front of the mouth (JBL HL89 / HL91 /
//! 537-500 style), `lens.enabled`.
//!
//! A stack of thin plates forces the sound between them along a path longer
//! than the lens depth, which slows the wave down by the path index n. A
//! lens that is deeper at its ends than on the axis therefore delays the
//! edges and spreads the beam horizontally:
//!
//! - Slant plate (Kock): flat plates tilted by α about the x axis, n = 1/cos α.
//! - Serpentine: plates bent into a filleted zigzag of ±β segments along the
//!   depth, n ≈ 1/cos β. The same index in a shorter stack height.
//!
//! Plan outline: to turn an incoming wavefront of radius R (0 = plane) into
//! one that appears to come from a focus F behind the lens, the extra delay
//! at x is Δ(x) = (√(F²+x²) − F) − (√(R²+x²) − R), so the depth is
//! T(x) = T0 + Δ(x)/(n − 1), a hyperbola. F follows from the target spread:
//! F = (W/2) / tan(spread/2).
//!
//! Frame: plates span x in [−W/2, W/2] and are stacked along y. Plate k has
//! its rear edge at (y_k, z_back) and its centreline in the y-z plane is
//! (y_k + Z(w), z_back + w) for w in [0, T(x)]. Each plate is that curve
//! extruded along x, `thickness` thick about the centreline.

use serde::{Deserialize, Serialize};

use super::design::{MountMode, WaveguideDesign};
use super::lip::Lip;

/// Speed of sound used for the channel cutoff readout (m/s).
const SOUND_SPEED: f64 = 343.0;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum LensKind {
    /// Flat plates tilted by `slant_deg` (Kock slant-plate lens).
    #[default]
    SlantPlate,
    /// Plates bent into a ±`zigzag_deg` waveform (HL89 "Gold Wing").
    Serpentine,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Lens {
    pub enabled: bool,
    pub kind: LensKind,
    /// Plate length along x (mm).
    pub width: f64,
    /// Stack height at the rear edge, outer plate faces (mm).
    pub height: f64,
    pub plate_count: u32,
    /// Plate thickness (mm).
    pub thickness: f64,
    /// Lens depth T0 on the axis (mm).
    pub center_depth: f64,
    /// Target full horizontal spread (deg); sets the virtual focus F.
    pub spread_deg: f64,
    /// Radius of the wavefront arriving from the horn (mm, 0 = plane).
    pub wavefront_radius: f64,
    /// Slant plate: plate tilt from the axis (deg).
    pub slant_deg: f64,
    /// Serpentine: zigzag segment angle from the axis (deg).
    pub zigzag_deg: f64,
    /// Serpentine: axial period of the zigzag (mm).
    pub zigzag_period: f64,
    /// Serpentine: fillet radius of the zigzag corners (mm).
    pub corner_radius: f64,
    /// Air gap between the mouth's front face and the plates (mm).
    pub standoff: f64,
}

impl Default for Lens {
    fn default() -> Self {
        Self {
            enabled: false,
            kind: LensKind::SlantPlate,
            width: 250.0,
            height: 150.0,
            plate_count: 10,
            thickness: 2.0,
            center_depth: 8.0,
            spread_deg: 90.0,
            wavefront_radius: 0.0,
            slant_deg: 45.0,
            zigzag_deg: 45.0,
            zigzag_period: 40.0,
            corner_radius: 5.0,
            standoff: 3.0,
        }
    }
}

impl Lens {
    /// Untouched default section (omitted from saved JSON).
    pub fn is_unset(&self) -> bool {
        *self == Self::default()
    }

    /// An enabled slant-plate lens sized to cover the mouth of `d`.
    pub fn sized_for(d: &WaveguideDesign) -> Self {
        let width = (1.4 * d.rim.width).max(d.rim.width + 40.0).round();
        let height = d.rim.height.round();
        let plate_count = ((height / 16.0).round() as u32 + 1).clamp(3, 40);
        Self { enabled: true, width, height, plate_count, ..Self::default() }
    }

    /// Angle of the plate segments from the axis (rad).
    pub fn angle(&self) -> f64 {
        match self.kind {
            LensKind::SlantPlate => self.slant_deg,
            LensKind::Serpentine => self.zigzag_deg,
        }
        .to_radians()
    }

    pub fn validation_errors(&self, d: &WaveguideDesign) -> Vec<String> {
        let mut errs = Vec::new();
        if !self.enabled {
            return errs;
        }
        let ranges = [
            ("lens.width", self.width, 20.0, 1200.0),
            ("lens.height", self.height, 10.0, 1200.0),
            ("lens.thickness", self.thickness, 0.8, 6.0),
            ("lens.center_depth", self.center_depth, 0.0, 300.0),
            ("lens.spread_deg", self.spread_deg, 10.0, 160.0),
            ("lens.wavefront_radius", self.wavefront_radius, 0.0, 5000.0),
            ("lens.slant_deg", self.slant_deg, 15.0, 60.0),
            ("lens.zigzag_deg", self.zigzag_deg, 20.0, 60.0),
            ("lens.zigzag_period", self.zigzag_period, 4.0, 200.0),
            ("lens.corner_radius", self.corner_radius, 0.0, 50.0),
            ("lens.standoff", self.standoff, 1.0, 100.0),
        ];
        for (name, v, lo, hi) in ranges {
            if !(v.is_finite() && (lo..=hi).contains(&v)) {
                errs.push(format!("{name} must be within {lo}..{hi}"));
            }
        }
        if !(2..=40).contains(&self.plate_count) {
            errs.push("lens.plate_count must be within 2..40".into());
        }
        if !errs.is_empty() {
            return errs;
        }
        let t = self.thickness;
        if self.kind == LensKind::Serpentine {
            let b = self.angle();
            if self.corner_radius < t {
                errs.push("lens.corner_radius must be at least the plate thickness".into());
            }
            if self.corner_radius > self.zigzag_period / (4.0 * b.sin()) {
                errs.push("lens.corner_radius is too large for the zigzag period (the fillets would overlap)".into());
            }
            if self.zigzag_period < 4.0 * t {
                errs.push("lens.zigzag_period must be at least 4 × the plate thickness".into());
            }
            if !errs.is_empty() {
                return errs;
            }
        }
        let g = LensGeom::new(d);
        if g.gap < (0.5 * t).max(2.0) {
            errs.push(format!("lens plates are too close: {:.1} mm gap (fewer plates, or a taller stack)", g.gap));
        }
        if g.min_depth < t.max(3.0) {
            errs.push(format!("lens is too shallow: {:.1} mm somewhere along x (raise lens.center_depth)", g.min_depth));
        }
        if g.edge_depth > 400.0 {
            errs.push(format!("lens is {:.0} mm deep at its ends: raise the plate angle or lower the spread", g.edge_depth));
        }
        errs
    }
}

/// Derived lens geometry for a design (mm, radians, throat at z = 0).
#[derive(Debug, Clone)]
pub struct LensGeom {
    pub kind: LensKind,
    pub half_width: f64,
    pub thickness: f64,
    /// Plate angle from the axis (rad).
    pub angle: f64,
    /// Path index: path length between the plates per unit lens depth.
    pub index: f64,
    /// Virtual focus distance behind the lens (mm).
    pub focus: f64,
    pub wavefront_radius: f64,
    pub center_depth: f64,
    /// Depth at x = ±W/2 and the minimum over x (mm).
    pub edge_depth: f64,
    pub min_depth: f64,
    /// Rear-edge pitch and the perpendicular air gap between plates (mm).
    pub pitch: f64,
    pub gap: f64,
    /// First cross mode of a channel, c / 2·gap (Hz).
    pub gap_cutoff_hz: f64,
    /// Rear-edge plane of the plate centrelines (mm).
    pub z_back: f64,
    /// Rear-edge heights of the plate centrelines (mm).
    pub plate_y: Vec<f64>,
    // Serpentine waveform: period, amplitude, fillet radius.
    period: f64,
    amplitude: f64,
    radius: f64,
}

impl LensGeom {
    pub fn new(d: &WaveguideDesign) -> Self {
        let l = &d.lens;
        let angle = l.angle();
        let (period, radius) = (l.zigzag_period.max(1e-6), l.corner_radius.max(0.0));
        let amplitude = 0.25 * period * angle.tan();
        let index = match l.kind {
            LensKind::SlantPlate => 1.0 / angle.cos(),
            LensKind::Serpentine => {
                // Per half period: straight runs at 1/cos β plus the fillet arc 2ρβ.
                let half = 0.5 * period;
                let arc_w = 2.0 * radius * angle.sin();
                ((half - arc_w).max(0.0) / angle.cos() + 2.0 * radius * angle) / half
            }
        };
        let half_width = 0.5 * l.width;
        let focus = half_width / (0.5 * l.spread_deg.to_radians()).tan();
        let n = l.plate_count.max(2) as usize;
        let t = l.thickness;
        let pitch = (l.height - t) / (n - 1) as f64;
        let gap = pitch * angle.cos() - t;
        let front = d.depth + if d.is_roundover() { Lip::new(d).map_or(0.0, |lip| lip.protrusion()) } else { 0.0 };
        let mut g = Self {
            kind: l.kind,
            half_width,
            thickness: t,
            angle,
            index,
            focus,
            wavefront_radius: l.wavefront_radius,
            center_depth: l.center_depth,
            edge_depth: 0.0,
            min_depth: 0.0,
            pitch,
            gap,
            gap_cutoff_hz: if gap > 0.0 { SOUND_SPEED * 1e3 / (2.0 * gap) } else { 0.0 },
            z_back: front + l.standoff + 0.5 * t,
            plate_y: (0..n).map(|k| -0.5 * l.height + 0.5 * t + k as f64 * pitch).collect(),
            period,
            amplitude,
            radius,
        };
        g.edge_depth = g.depth_at(half_width);
        g.min_depth = (0..=64).map(|i| g.depth_at(half_width * i as f64 / 64.0)).fold(f64::INFINITY, f64::min);
        g
    }

    /// Lens depth T(x) (mm).
    pub fn depth_at(&self, x: f64) -> f64 {
        let sag = |r: f64| if r > 0.0 { (r * r + x * x).sqrt() - r } else { 0.0 };
        let delay = sag(self.focus) - sag(self.wavefront_radius);
        self.center_depth + delay / (self.index - 1.0).max(1e-6)
    }

    /// Centreline offset Z(w) along y at depth w behind the rear edge.
    pub fn offset(&self, w: f64) -> f64 {
        match self.kind {
            LensKind::SlantPlate => w * self.angle.tan(),
            LensKind::Serpentine => self.zigzag(w).0,
        }
    }

    /// dZ/dw.
    pub fn slope(&self, w: f64) -> f64 {
        match self.kind {
            LensKind::SlantPlate => self.angle.tan(),
            LensKind::Serpentine => self.zigzag(w).1,
        }
    }

    /// Unit normal (ny, nz) of the centreline in the y-z plane.
    pub fn normal(&self, w: f64) -> (f64, f64) {
        let s = self.slope(w);
        let k = (1.0 + s * s).sqrt();
        (1.0 / k, -s / k)
    }

    /// Filleted triangle wave (value, slope): zero at w = 0 and rising,
    /// corners at P/4 + kP/2 rounded with circular arcs.
    fn zigzag(&self, w: f64) -> (f64, f64) {
        let (p, a, b) = (self.period, self.amplitude, self.angle);
        let half = 0.5 * p;
        // Nearest corner: peaks at P/4 + kP, troughs at 3P/4 + kP.
        let k = ((w - 0.25 * p) / half).round();
        let wc = 0.25 * p + k * half;
        let sign = if (k as i64).rem_euclid(2) == 0 { 1.0 } else { -1.0 };
        let u = w - wc;
        let rho = self.radius;
        if u.abs() < rho * b.sin() {
            let root = (rho * rho - u * u).max(0.0).sqrt();
            let z = a - rho / b.cos() + root;
            let dz = -u / root.max(1e-12);
            (sign * z, sign * dz)
        } else {
            (sign * (a - u.abs() * b.tan()), -sign * u.signum() * b.tan())
        }
    }

    /// Depths w in (0, w_max) where the serpentine centreline changes from
    /// a straight run to a fillet (mesh rows are forced through them).
    pub fn junctions(&self, w_max: f64) -> Vec<f64> {
        if self.kind != LensKind::Serpentine {
            return vec![];
        }
        let du = self.radius * self.angle.sin();
        let mut out = Vec::new();
        let mut wc = 0.25 * self.period;
        while wc - du < w_max {
            for w in [wc - du, wc + du] {
                if w > 1e-9 && w < w_max - 1e-9 && out.last().map_or(true, |&l: &f64| w - l > 1e-9) {
                    out.push(w);
                }
            }
            wc += 0.5 * self.period;
        }
        out
    }

    /// Plate centreline point (y, z) for plate `k` at depth w.
    pub fn centreline(&self, k: usize, w: f64) -> (f64, f64) {
        (self.plate_y[k] + self.offset(w), self.z_back + w)
    }

    /// Front edge of the lens (z) over x >= 0, for the plan view: pairs
    /// (x, z_front) plus the rear plane.
    pub fn plan(&self, n: usize) -> Vec<[f64; 2]> {
        (0..=n)
            .map(|i| {
                let x = self.half_width * i as f64 / n as f64;
                [x, self.z_back + self.depth_at(x)]
            })
            .collect()
    }

    /// Vertical extent (min y, max y) of the stack, including the slant rise.
    pub fn y_extent(&self) -> (f64, f64) {
        let t = 0.5 * self.thickness;
        let (lo, hi) = (self.plate_y[0], *self.plate_y.last().unwrap());
        let ws: Vec<f64> = (0..=64).map(|i| self.edge_depth * i as f64 / 64.0).collect();
        let (mut zmin, mut zmax) = (f64::INFINITY, f64::NEG_INFINITY);
        for &w in &ws {
            zmin = zmin.min(self.offset(w));
            zmax = zmax.max(self.offset(w));
        }
        (lo + zmin - t, hi + zmax + t)
    }
}

/// Findings for the instant checks: (warnings, info lines).
pub fn findings(d: &WaveguideDesign) -> (Vec<String>, Vec<String>) {
    let (mut warn, mut info) = (Vec::new(), Vec::new());
    let l = &d.lens;
    if !l.enabled || !l.validation_errors(d).is_empty() {
        return (warn, info);
    }
    let g = LensGeom::new(d);
    if l.width < d.rim.width {
        warn.push(format!("lens is narrower than the mouth ({:.0} < {:.0} mm): sound passes round its ends", l.width, d.rim.width));
    }
    if l.height < d.rim.height {
        warn.push(format!("lens stack is shorter than the mouth ({:.0} < {:.0} mm): sound leaks above and below", l.height, d.rim.height));
    }
    if g.gap_cutoff_hz < 12_000.0 {
        warn.push(format!("plate gap {:.1} mm: channels stop behaving as a lens above ~{:.1} kHz", g.gap, g.gap_cutoff_hz * 1e-3));
    }
    if d.mount.mode == MountMode::Baffle {
        let (y0, y1) = g.y_extent();
        let hb = 0.5 * d.mount.baffle_height;
        let ay = d.mount.axis_offset_y;
        if g.half_width > 0.5 * d.mount.baffle_width || y1 + ay > hb || y0 + ay < -hb {
            warn.push("lens overhangs the baffle".into());
        }
    }
    info.push(format!(
        "lens: index {:.3}, focus {:.0} mm behind, depth {:.0} mm on axis to {:.0} mm at the ends",
        g.index, g.focus, g.center_depth, g.edge_depth
    ));
    info.push(format!("lens plates: pitch {:.1} mm, gap {:.1} mm, channel cutoff {:.1} kHz", g.pitch, g.gap, g.gap_cutoff_hz * 1e-3));
    info.push("the lens is not top/bottom symmetric: the BEM solves a half model".into());
    (warn, info)
}

/// The lens section of `profile_json`: plan outline (x, z) for x >= 0 and
/// each plate's centreline (z, y) at x = 0 and at the ends.
#[derive(Debug, Clone, Serialize)]
pub struct LensProfile {
    pub z_back: f64,
    pub plan: Vec<[f64; 2]>,
    pub plates_axis: Vec<Vec<[f64; 2]>>,
    pub plates_edge: Vec<Vec<[f64; 2]>>,
    pub thickness: f64,
    pub index: f64,
    pub focus: f64,
    pub edge_depth: f64,
    pub pitch: f64,
    pub gap: f64,
    pub gap_cutoff_hz: f64,
}

pub fn profile(d: &WaveguideDesign, n: usize) -> Option<LensProfile> {
    if !d.lens.enabled || !d.lens.validation_errors(d).is_empty() {
        return None;
    }
    let g = LensGeom::new(d);
    let section = |w_max: f64| -> Vec<Vec<[f64; 2]>> {
        let m = (n / 2).max(24);
        (0..g.plate_y.len())
            .map(|k| {
                (0..=m)
                    .map(|i| {
                        let (y, z) = g.centreline(k, w_max * i as f64 / m as f64);
                        [z, y]
                    })
                    .collect()
            })
            .collect()
    };
    Some(LensProfile {
        z_back: g.z_back,
        plan: g.plan(n.min(96)),
        plates_axis: section(g.center_depth),
        plates_edge: section(g.edge_depth),
        thickness: g.thickness,
        index: g.index,
        focus: g.focus,
        edge_depth: g.edge_depth,
        pitch: g.pitch,
        gap: g.gap,
        gap_cutoff_hz: g.gap_cutoff_hz,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::presets;

    fn with_lens(lens: Lens) -> WaveguideDesign {
        let mut d = presets::round_os();
        d.lens = lens;
        d
    }

    #[test]
    fn plane_lens_depth_follows_the_hyperbola() {
        let d = with_lens(Lens { enabled: true, wavefront_radius: 0.0, ..Lens::default() });
        let g = LensGeom::new(&d);
        assert!((g.index - 2f64.sqrt()).abs() < 1e-12);
        assert!((g.focus - 125.0).abs() < 1e-9);
        let expect = 8.0 + (125f64.hypot(125.0) - 125.0) / (2f64.sqrt() - 1.0);
        assert!((g.edge_depth - expect).abs() < 1e-9);
        assert_eq!(g.depth_at(0.0), 8.0);
        assert_eq!(g.min_depth, 8.0);
    }

    #[test]
    fn serpentine_waveform_is_continuous_and_filleted() {
        let d = with_lens(Lens { enabled: true, kind: LensKind::Serpentine, zigzag_period: 40.0, corner_radius: 5.0, ..Lens::default() });
        let g = LensGeom::new(&d);
        assert!(g.index > 1.0 && g.index < 1.0 / g.angle.cos());
        assert!(g.offset(0.0).abs() < 1e-12);
        assert!((g.slope(0.0) - 1.0).abs() < 1e-12);
        // Continuous value and slope, bounded slope, zero mean over a period.
        let (mut mean, n) = (0.0, 4000);
        let h = 40.0 / n as f64;
        for i in 0..n {
            let w = i as f64 * h;
            let (z0, z1) = (g.offset(w), g.offset(w + h));
            assert!((z1 - z0).abs() <= h * 1.0 + 1e-9, "jump at {w}");
            assert!((g.slope(w) - g.slope(w + h)).abs() < 0.05, "kink at {w}");
            mean += z0 * h / 40.0;
        }
        assert!(mean.abs() < 1e-3, "mean {mean}");
        // The peak is cut down by the fillet.
        assert!(g.offset(10.0) < g.amplitude && g.offset(10.0) > g.amplitude - 5.0);
        let j = g.junctions(40.0);
        assert_eq!(j.len(), 4);
        assert!((j[0] - (10.0 - 5.0 * g.angle.sin())).abs() < 1e-9);
    }

    #[test]
    fn validation_catches_crowded_shallow_and_folded_plates() {
        let mut d = with_lens(Lens { enabled: true, ..Lens::default() });
        assert!(d.lens.validation_errors(&d).is_empty(), "{:?}", d.lens.validation_errors(&d));
        d.lens.plate_count = 40;
        assert!(d.lens.validation_errors(&d).iter().any(|e| e.contains("too close")));
        d.lens.plate_count = 10;
        d.lens.center_depth = 1.0;
        assert!(d.lens.validation_errors(&d).iter().any(|e| e.contains("too shallow")));
        d.lens.center_depth = 8.0;
        d.lens.slant_deg = 16.0;
        d.lens.spread_deg = 150.0;
        assert!(d.lens.validation_errors(&d).iter().any(|e| e.contains("deep at its ends")));
        let mut d = with_lens(Lens { enabled: true, kind: LensKind::Serpentine, ..Lens::default() });
        d.lens.corner_radius = 1.0;
        assert!(d.lens.validation_errors(&d).iter().any(|e| e.contains("at least the plate thickness")));
        d.lens.corner_radius = 20.0;
        assert!(d.lens.validation_errors(&d).iter().any(|e| e.contains("too large")));
        // Disabled lenses are never checked.
        d.lens.enabled = false;
        assert!(d.validate().is_ok());
    }

    #[test]
    fn unset_lens_is_omitted_from_json() {
        let d = presets::round_os();
        assert!(!serde_json::to_string(&d).unwrap().contains("\"lens\""));
        let d = with_lens(Lens::sized_for(&presets::round_os()));
        let json = serde_json::to_string(&d).unwrap();
        assert!(json.contains("\"lens\""));
        let back: WaveguideDesign = serde_json::from_str(&json).unwrap();
        assert_eq!(back, d);
        assert!(d.validate().is_ok(), "{:?}", d.validate());
    }

    #[test]
    fn sized_lens_covers_the_mouth() {
        for d0 in presets::all() {
            let mut d = d0.clone();
            d.lens = Lens::sized_for(&d0);
            let errs = d.lens.validation_errors(&d);
            assert!(errs.is_empty(), "{}: {errs:?}", d.name);
            assert!(d.lens.width > d.rim.width);
        }
    }

    #[test]
    fn y_extent_includes_the_slant_rise() {
        let d = with_lens(Lens { enabled: true, ..Lens::default() });
        let g = LensGeom::new(&d);
        let (y0, y1) = g.y_extent();
        assert!((y0 - (-75.0)).abs() < 1e-9);
        assert!((y1 - (75.0 + g.edge_depth)).abs() < 1e-6);
    }
}
