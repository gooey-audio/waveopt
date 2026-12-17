//! Instant (no-solver) design checks: rule-of-thumb acoustics, geometric
//! sanity and printability. These run on every slider move.

use std::f64::consts::PI;

use serde::{Deserialize, Serialize};

use super::design::{CoverageMode, FaceplateStyle, MountMode, WaveguideDesign};
use super::lip::Lip;
use super::shapes::{base_floor, box_outline, box_step, front_top_z, mount_axis_height, plate_size, rim_outline};
use super::surface::HornSurface;
use super::symmetry::{detect, Symmetry};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Level {
    Info,
    Warn,
    Error,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Finding {
    pub level: Level,
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstantReport {
    pub symmetry: Symmetry,
    /// Relative solve cost versus a quarter model (1, ~8 or ~64 for LU).
    pub solve_cost_factor: f64,
    /// Nominal full coverage angles at the mouth (deg): horizontal, vertical
    /// (up + down half-angles), diagonal.
    pub coverage_deg: [f64; 3],
    /// Vertical half-angles from the axis (deg): up, down. Equal unless the
    /// design is a defined-coverage (skewed or offset) horn.
    pub coverage_v_up_down_deg: [f64; 2],
    /// Full horizontal coverage (deg) at the bottom and top of the vertical
    /// pattern: differs from `coverage_deg[0]` with a Keele taper.
    pub coverage_h_bottom_top_deg: [f64; 2],
    /// Keele pattern-control frequency estimate (Hz) per plane: H, V.
    pub pattern_control_hz: [f64; 2],
    pub throat_wall_angle_deg: f64,
    /// Smallest wall angle at the rim (deg from axis); ~90 means tangent to the baffle.
    pub min_mouth_wall_angle_deg: f64,
    /// Smallest dr/dz along any meridian (negative = the wall pinches inward).
    pub min_flare_slope: f64,
    /// Smallest cross-section radius of curvature at 80% depth (mm).
    pub min_crease_radius_mm: f64,
    /// Front width × height: the faceplate, or the rolled lip's outer edge.
    pub plate_size_mm: [f64; 2],
    pub front_style: FaceplateStyle,
    pub overall_depth_mm: f64,
    pub fits_bed: bool,
    pub findings: Vec<Finding>,
}

pub fn instant_report(d: &WaveguideDesign) -> InstantReport {
    let s = HornSurface::new(d);
    let mut findings = Vec::new();
    let mut push = |level, code: &str, message: String| findings.push(Finding { level, code: code.into(), message });

    if let Err(errs) = d.validate() {
        for e in errs {
            push(Level::Error, "invalid", e);
        }
    }

    let symmetry = detect(d);
    if d.organic.enabled {
        push(Level::Info, "organic", "Organic shaping changes the acoustic wall in preview, STL and BEM. These sculptural settings are not acoustically optimized; compare against the same design with organic shaping off.".into());
    }
    let (lens_warn, lens_info) = super::lens::findings(d);
    for m in lens_warn {
        push(Level::Warn, "lens", m);
    }
    for m in lens_info {
        push(Level::Info, "lens", m);
    }
    let solve_cost_factor = match symmetry {
        Symmetry::Xy => 1.0,
        Symmetry::X => 8.0,
        Symmetry::Off => 64.0,
    };
    if symmetry != Symmetry::Xy {
        push(
            Level::Info,
            "symmetry",
            format!(
                "Mirror symmetry is {}: the BEM model is {}× larger than a quarter model (≈{}× slower).",
                symmetry.as_str(),
                4 / symmetry.factor(),
                solve_cost_factor
            ),
        );
    }

    if let Some(p) = d.plug() {
        // Tightest annular gap between the plug and the wall in front of
        // the throat (the bore behind it is round at the throat radius).
        let n_z = 60;
        let gap = (0..=n_z)
            .map(|i| p.length * i as f64 / n_z as f64)
            .flat_map(|z| (0..36).map(move |j| (z, j as f64 * PI / 18.0)))
            .map(|(z, th)| s.radius(z, th) - p.radius_at(z, d.plug_base_z()))
            .fold(d.throat_radius() - p.radius(), f64::min);
        let r0 = d.throat_radius();
        let throat_frac = 1.0 - (p.radius() / r0).powi(2);
        let src_frac = 1.0 - (p.radius() / d.source_radius()).powi(2);
        if gap < 1.0 {
            push(Level::Error, "plug_gap", format!("The phase plug comes within {gap:.1} mm of the horn wall: keep at least 1 mm (smaller diameter or shorter plug)."));
        }
        let source = if d.is_dome() { "the dome becomes a ring around the plug (a ring radiator)" } else { "the piston becomes a ring around the plug's base" };
        let mut msg = format!(
            "Phase plug Ø{:.1} mm: {source}, {:.0}% of the driven area, and the throat channel is {:.0}% of the open throat.",
            p.diameter,
            100.0 * src_frac,
            100.0 * throat_frac
        );
        if !d.is_dome() {
            msg += " On a flat piston there are no path differences to equalise, so a plug mostly narrows the top octaves; it pays off on a dome.";
        }
        push(Level::Info, "phase_plug", msg);
    }

    // Nominal coverage: twice the OS-SE asymptotic half-angle, including
    // crease layers. Rule-of-thumb only; BEM gives the real beamwidth.
    let half = |theta: f64| s.alpha(theta, 1.0).to_degrees();
    let (v_up, v_down) = (half(0.5 * PI), half(-0.5 * PI));
    let coverage_deg = [2.0 * half(0.0), v_up + v_down, 2.0 * half(0.25 * PI)];
    let taper = if d.profile.coverage_mode == CoverageMode::Manual { d.profile.h_taper_deg } else { 0.0 };
    let coverage_h_bottom_top_deg = [coverage_deg[0] + 0.5 * taper, coverage_deg[0] - 0.5 * taper];
    let rim = rim_outline(d);
    let w_h = 2.0 * rim.radius(0.0) / 1000.0;
    let w_v = (rim.radius(0.5 * PI) + rim.radius(-0.5 * PI)) / 1000.0;
    if (v_down - v_up).abs() > 0.5 || taper.abs() > 0.5 || d.rim.offset_y != 0.0 {
        let aim = 0.5 * (v_down - v_up);
        let dir = if aim >= 0.0 { "down" } else { "up" };
        let mut msg = format!(
            "Defined-coverage horn: the vertical pattern runs {:.0}° up and {:.0}° down, so the beam aims about {:.0}° {dir}",
            v_up,
            v_down,
            aim.abs()
        );
        if taper.abs() > 0.5 {
            msg += &format!("; H coverage {:.0}° at the bottom → {:.0}° at the top", coverage_h_bottom_top_deg[0], coverage_h_bottom_top_deg[1]);
        }
        if d.rim.offset_y != 0.0 {
            msg += &format!("; the mouth sits {:.0} mm {} the throat axis", d.rim.offset_y.abs(), if d.rim.offset_y > 0.0 { "above" } else { "below" });
        }
        push(Level::Info, "asymmetric", msg + ". Keele, AES preprint 2052 (1983).");
    }
    let keele = |theta_deg: f64, w: f64| 25_300.0 / (theta_deg.max(1.0) * w.max(1e-6));
    let pattern_control_hz = [keele(coverage_deg[0], w_h), keele(coverage_deg[1], w_v)];

    let throat_wall_angle_deg = s.wall_angle(1e-3 * d.depth, 0.0).to_degrees();
    let n_theta = 72;
    let thetas: Vec<f64> = (0..n_theta).map(|i| (i as f64 + 0.25) * 2.0 * PI / n_theta as f64).collect();
    let min_mouth_wall_angle_deg = thetas
        .iter()
        .map(|&th| s.wall_angle(d.depth * 0.9995, th).to_degrees())
        .fold(f64::INFINITY, f64::min);
    let lip = Lip::new(d);
    if let Some(lip) = &lip {
        // The lip carries the wall on smoothly, so a steep mouth only makes
        // it stand proud of the rim plane.
        if lip.protrusion() > 0.5 {
            push(
                Level::Info,
                "lip_proud",
                format!(
                    "The wall leaves the rim at {:.0}° from the axis, so the rolled lip stands {:.1} mm in front of the rim plane.",
                    min_mouth_wall_angle_deg,
                    lip.protrusion()
                ),
            );
        }
        if d.mount.mode == MountMode::Baffle {
            push(
                Level::Warn,
                "roundover_baffle",
                "The rolled lip is meant for a free-standing part, but the simulation still sets it flush in a baffle box. Set Simulation boundary to Part alone.".into(),
            );
        }
    } else if min_mouth_wall_angle_deg < 60.0 {
        push(
            Level::Warn,
            "mouth_angle",
            format!(
                "Wall meets the baffle at only {:.0}° from the axis somewhere on the rim; expect mouth diffraction. Raise term_s or term_q, or lower guide_fraction.",
                min_mouth_wall_angle_deg
            ),
        );
    }

    let nz = 120;
    let mut min_flare_slope = f64::INFINITY;
    for &th in &thetas {
        let mut prev = s.radius(0.0, th);
        for i in 1..=nz {
            let z = d.depth * i as f64 / nz as f64;
            let r = s.radius(z, th);
            min_flare_slope = min_flare_slope.min((r - prev) / (d.depth / nz as f64));
            prev = r;
        }
    }
    if min_flare_slope < 0.0 {
        push(
            Level::Warn,
            "pinch",
            "The wall narrows somewhere along the horn. This can create reflections and need support when printing mouth-up. Reduce shaping depth or flow, broaden the swell, or adjust the rim morph.".into(),
        );
    }

    // Cross-section curvature at 80% depth (polar curve curvature).
    let z = 0.8 * d.depth;
    let m = 720;
    let mut min_crease_radius_mm = f64::INFINITY;
    let h = 2.0 * PI / m as f64;
    for i in 0..m {
        let th = i as f64 * h;
        let r = s.radius(z, th);
        let r1 = (s.radius(z, th + h) - s.radius(z, th - h)) / (2.0 * h);
        let r2 = (s.radius(z, th + h) - 2.0 * r + s.radius(z, th - h)) / (h * h);
        let num = (r * r + r1 * r1).powf(1.5);
        let den = r * r + 2.0 * r1 * r1 - r * r2;
        if den > 1e-12 {
            min_crease_radius_mm = min_crease_radius_mm.min(num / den);
        } else {
            // Locally concave section (a crease ridge pointing inward).
            min_crease_radius_mm = min_crease_radius_mm.min((num / den.abs().max(1e-12)).min(1e6));
        }
    }
    if min_crease_radius_mm < 4.0 {
        push(
            Level::Warn,
            "sharp_crease",
            format!(
                "The sharpest crease has a {:.1} mm radius, which is below 1/8 wavelength at 10 kHz (4.3 mm). It may scatter high frequencies. Lower the crease sharpness.",
                min_crease_radius_mm
            ),
        );
    }

    if (throat_wall_angle_deg - d.throat.angle_deg).abs() > 2.0 {
        push(
            Level::Info,
            "throat_angle",
            format!("Throat wall angle is {:.1}°, but the driver exit is set to {:.1}°.", throat_wall_angle_deg, d.throat.angle_deg),
        );
    }

    for (i, (cov, hz)) in [(coverage_deg[0], pattern_control_hz[0]), (coverage_deg[1], pattern_control_hz[1])].iter().enumerate() {
        let plane = if i == 0 { "horizontal" } else { "vertical" };
        push(
            Level::Info,
            "keele",
            format!("{plane}: about {:.0}° coverage, held down to about {:.0} Hz (Keele estimate). Cross over above about {:.0} Hz.", cov, hz, 1.3 * hz),
        );
    }

    // A box's front is the block (or its front step), not the faceplate.
    let (pw, ph) = match (box_step(d), d.print.base.kind) {
        (Some((o, _)), _) => o.half_extents(),
        (None, super::design::BaseKind::Box) => box_outline(d).half_extents(),
        _ => {
            let (w, h) = plate_size(d);
            (0.5 * w, 0.5 * h)
        }
    };
    let (pw, ph) = (2.0 * pw, 2.0 * ph);
    let overall_depth_mm = d.depth + d.rear_thickness() + lip.as_ref().map_or(0.0, Lip::protrusion);
    let bed = d.print.bed;
    let fits_bed = (pw <= bed[0] && ph <= bed[1] || pw <= bed[1] && ph <= bed[0]) && overall_depth_mm <= bed[2];
    if !fits_bed {
        push(
            Level::Warn,
            "bed",
            format!(
                "The part is {:.0}×{:.0}×{:.0} mm, which exceeds the {:.0}×{:.0}×{:.0} mm build volume.",
                pw, ph, overall_depth_mm, bed[0], bed[1], bed[2]
            ),
        );
    }

    let base = &d.print.base;
    if base.kind.separate() && mount_axis_height(d) > base_floor(d) + 0.05 {
        push(
            Level::Info,
            "base",
            format!(
                "The driver body (Ø{:.0} mm) is larger than the horn's lower edge, so the stand holds the axis {:.0} mm above the cabinet ({:.1} mm higher than the faceplate needs).",
                d.print.driver.body_diameter,
                mount_axis_height(d),
                mount_axis_height(d) - base_floor(d)
            ),
        );
    }
    if base.kind.fills_body() {
        let zl = front_top_z(d);
        let below = s.depth_below(0.0, zl) + d.print.wall;
        let floor = base_floor(d);
        if below > floor + 0.05 {
            push(
                Level::Warn,
                "base",
                format!("The horn wall dips {:.1} mm below the base, so the part will not sit flat. Raise the base offset or the faceplate margin.", below - floor),
            );
        }
    }

    InstantReport {
        symmetry,
        solve_cost_factor,
        coverage_deg,
        coverage_v_up_down_deg: [v_up, v_down],
        coverage_h_bottom_top_deg,
        pattern_control_hz,
        throat_wall_angle_deg,
        min_mouth_wall_angle_deg,
        min_flare_slope,
        min_crease_radius_mm,
        plate_size_mm: [pw, ph],
        front_style: d.faceplate.style,
        overall_depth_mm,
        fits_bed,
        findings,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::presets;

    #[test]
    fn reports_are_finite() {
        for d in presets::all() {
            let r = instant_report(&d);
            assert!(r.coverage_deg.iter().all(|v| v.is_finite()), "{}", d.name);
            assert!(r.pattern_control_hz.iter().all(|v| v.is_finite() && *v > 100.0), "{}", d.name);
            assert!(!r.findings.iter().any(|f| f.level == Level::Error), "{}: {:?}", d.name, r.findings);
        }
    }

    #[test]
    fn roundover_in_a_baffle_warns() {
        let mut d = presets::round_os();
        d.faceplate.style = crate::waveguide::design::FaceplateStyle::Roundover;
        let codes = |d: &WaveguideDesign| instant_report(d).findings.into_iter().map(|f| f.code).collect::<Vec<_>>();
        assert!(codes(&d).contains(&"roundover_baffle".to_string()));
        d.mount.mode = MountMode::Free;
        assert!(!codes(&d).contains(&"roundover_baffle".to_string()));
    }

    #[test]
    fn defined_coverage_reports_up_and_down() {
        let d = presets::keele_defined_coverage();
        let r = instant_report(&d);
        let [up, down] = r.coverage_v_up_down_deg;
        assert!(down > up + 20.0, "up {up}, down {down}");
        assert!((r.coverage_deg[1] - (up + down)).abs() < 1e-9);
        assert!(r.coverage_h_bottom_top_deg[0] > r.coverage_h_bottom_top_deg[1] + 60.0);
        assert!(r.findings.iter().any(|f| f.code == "asymmetric"));
        let r = instant_report(&presets::rect_90x60());
        assert!((r.coverage_v_up_down_deg[0] - r.coverage_v_up_down_deg[1]).abs() < 1e-9);
        assert!(!r.findings.iter().any(|f| f.code == "asymmetric"));
    }
}
