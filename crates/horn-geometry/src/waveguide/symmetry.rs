//! Conservative parameter-based mirror symmetry (drives BEM model reduction).

use std::f64::consts::PI;

use serde::{Deserialize, Serialize};

use super::design::{CoverageMode, CreaseKind, MountMode, WaveguideDesign};

/// Model reduction available to the solver. Matches BEAT's modes: `X`
/// keeps x >= 0 (mirror about the x = 0 plane), `XY` keeps the x >= 0,
/// y >= 0 quadrant.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Symmetry {
    Off,
    X,
    Xy,
}

impl Symmetry {
    /// Azimuth range of the reduced model.
    pub fn theta_range(self) -> (f64, f64) {
        match self {
            Symmetry::Off => (0.0, 2.0 * PI),
            Symmetry::X => (-0.5 * PI, 0.5 * PI),
            Symmetry::Xy => (0.0, 0.5 * PI),
        }
    }

    pub fn is_closed_loop(self) -> bool {
        self == Symmetry::Off
    }

    /// Number of mirror images (1, 2 or 4).
    pub fn factor(self) -> usize {
        match self {
            Symmetry::Off => 1,
            Symmetry::X => 2,
            Symmetry::Xy => 4,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Symmetry::Off => "off",
            Symmetry::X => "x",
            Symmetry::Xy => "xy",
        }
    }
}

/// Detect mirrors shared by every active feature and the mounting.
/// Deliberately does not infer symmetry from cancellation between layers or
/// coverage-angle clipping: unnecessary full models are safer than false mirrors.
pub fn detect(d: &WaveguideDesign) -> Symmetry {
    let organic_active = d.organic.enabled && (
        d.organic.petal_depth != 0.0
        || d.creases.iter().any(|c| c.amplitude_deg != 0.0 && c.harmonic > 0)
        || (d.flutes.count > 0 && d.flutes.depth != 0.0)
    );
    if organic_active && d.organic.symmetry == super::organic::FlowSymmetry::Spiral && d.organic.flow != 0.0 {
        return Symmetry::Off;
    }
    let mut mirror_x = true; // x -> -x : theta -> pi - theta
    let mut mirror_y = true; // y -> -y : theta -> -theta

    // A periodic even feature has mirror axes every half-period. A centred
    // rim, the base profile without skew/taper, the morph and centred
    // mounting outlines already have both mirrors.
    let aligned = |cycles: f64| cycles.is_finite() && (cycles - cycles.round()).abs() <= 1e-12;
    for c in &d.creases {
        if c.amplitude_deg == 0.0 || c.harmonic == 0 {
            continue;
        }
        if d.crease_twist_deg != 0.0 {
            return Symmetry::Off;
        }
        let frequency = c.harmonic as f64
            * if c.kind == CreaseKind::Peaks {
                2.0
            } else {
                1.0
            };
        let phase = c.phase_deg.rem_euclid(360.0);
        mirror_x &= aligned(frequency * (90.0 - phase) / 180.0);
        mirror_y &= aligned(frequency * phase / 180.0);
    }
    let f = &d.flutes;
    if f.count > 0 && f.depth != 0.0 {
        let phase = f.phase_deg.rem_euclid(360.0);
        mirror_x &= aligned(f.count as f64 * (90.0 - phase) / 180.0);
        mirror_y &= aligned(f.count as f64 * phase / 180.0);
    }
    if d.mount.mode == MountMode::Baffle && d.mount.axis_offset_y != 0.0 {
        mirror_y = false;
    }
    // Defined-coverage (Keele) asymmetry: the up and down halves differ.
    let manual = d.profile.coverage_mode == CoverageMode::Manual;
    if d.rim.offset_y != 0.0 || manual && (d.profile.v_skew_deg != 0.0 || d.profile.h_taper_deg != 0.0) {
        mirror_y = false;
    }
    // Slant plates tilt one way and a stack of parallel zigzags is never
    // its own mirror image: a lens keeps only the left/right mirror.
    if d.lens.enabled {
        mirror_y = false;
    }
    match (mirror_x, mirror_y) {
        (true, true) => Symmetry::Xy,
        (true, false) => Symmetry::X,
        _ => Symmetry::Off,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::design::CreaseLayer;
    use crate::waveguide::presets;
    use crate::waveguide::surface::HornSurface;

    #[test]
    fn preset_symmetries() {
        assert_eq!(detect(&presets::tritonia_like()), Symmetry::Xy);
        assert_eq!(detect(&presets::flower_oval()), Symmetry::Xy);
        assert_eq!(detect(&presets::vortex()), Symmetry::Off);
        let mut d = presets::tritonia_like();
        d.mount.axis_offset_y = 40.0;
        assert_eq!(detect(&d), Symmetry::X);
        let mut d = presets::tritonia_like();
        d.creases[0].harmonic = 3; // odd signed harmonic breaks the x mirror
        assert_ne!(detect(&d), Symmetry::Xy);
    }

    #[test]
    fn localized_and_sharp_flutes_do_not_hide_asymmetry() {
        let mut d = presets::round_os();
        d.flutes.count = 3;
        d.flutes.depth = 1.0;
        d.flutes.start = 0.20;
        d.flutes.end = 0.40;
        assert_eq!(detect(&d), Symmetry::Off);
        let s = HornSurface::new(&d);
        assert!((s.radius(0.3 * d.depth, 0.0) - s.radius(0.3 * d.depth, PI)).abs() > 0.5);

        d.flutes.sharpness = 1000.0;
        d.flutes.end = 0.20001;
        assert_eq!(detect(&d), Symmetry::Off);
        d.flutes.phase_deg = 90.0;
        assert_eq!(detect(&d), Symmetry::X);
        d.flutes.count = 6;
        assert_eq!(detect(&d), Symmetry::Xy);
        d.flutes.phase_deg = 1.0;
        assert_eq!(detect(&d), Symmetry::Off);
        d.flutes.depth = 0.0;
        assert_eq!(detect(&d), Symmetry::Xy);
    }

    #[test]
    fn crease_mirrors_follow_kind_phase_and_twist() {
        let mut d = presets::round_os();
        for (kind, harmonic, phase, expected) in [
            (CreaseKind::Signed, 3, 0.0, Symmetry::Off),
            (CreaseKind::Signed, 3, 90.0, Symmetry::X),
            (CreaseKind::Signed, 2, 90.0, Symmetry::Xy),
            (CreaseKind::Signed, 2, 45.0, Symmetry::Off),
            (CreaseKind::Peaks, 3, 0.0, Symmetry::Xy),
            (CreaseKind::Peaks, 3, 30.0, Symmetry::Xy),
            (CreaseKind::Peaks, 3, 15.0, Symmetry::Off),
        ] {
            d.creases = vec![CreaseLayer {
                kind,
                harmonic,
                amplitude_deg: 5.0,
                sharpness: 100.0,
                phase_deg: phase,
            }];
            assert_eq!(
                detect(&d),
                expected,
                "{kind:?}, harmonic {harmonic}, phase {phase}"
            );
            let s = HornSurface::new(&d);
            for t in [0.1, 0.3, 0.6, 0.9] {
                for i in 0..101 {
                    let theta = i as f64 * 2.0 * PI / 101.0;
                    let r = s.radius(t * d.depth, theta);
                    if expected != Symmetry::Off {
                        assert!((r - s.radius(t * d.depth, PI - theta)).abs() < 1e-9);
                    }
                    if expected == Symmetry::Xy {
                        assert!((r - s.radius(t * d.depth, -theta)).abs() < 1e-9);
                    }
                }
            }
        }
        d.creases[0].phase_deg = 0.0;
        assert_eq!(detect(&d), Symmetry::Xy);
        d.crease_twist_deg = 1.0;
        assert_eq!(detect(&d), Symmetry::Off);
        d.creases[0].amplitude_deg = 0.0;
        assert_eq!(detect(&d), Symmetry::Xy);
        d.mount.axis_offset_y = 1.0;
        assert_eq!(detect(&d), Symmetry::X);
    }

    #[test]
    fn defined_coverage_breaks_only_the_vertical_mirror() {
        let base = presets::rect_90x60();
        assert_eq!(detect(&base), Symmetry::Xy);
        for (skew, taper, offset) in [(20.0, 0.0, 0.0), (0.0, 30.0, 0.0), (0.0, 0.0, -15.0), (20.0, 30.0, -15.0)] {
            let mut d = base.clone();
            d.profile.v_skew_deg = skew;
            d.profile.h_taper_deg = taper;
            d.rim.offset_y = offset;
            assert_eq!(detect(&d), Symmetry::X, "skew {skew}, taper {taper}, offset {offset}");
            d.mount.axis_offset_y = 30.0;
            assert_eq!(detect(&d), Symmetry::X);
            let s = HornSurface::new(&d);
            for t in [0.2, 0.6, 1.0] {
                for i in 0..48 {
                    let theta = i as f64 * 2.0 * PI / 48.0;
                    assert!((s.radius(t * d.depth, theta) - s.radius(t * d.depth, PI - theta)).abs() < 1e-9);
                }
            }
        }
        // Skew/taper only act in manual mode; the rim offset acts in both.
        let mut d = presets::crease_rect();
        d.profile.v_skew_deg = 20.0;
        assert_eq!(detect(&d), Symmetry::Xy);
        d.rim.offset_y = 10.0;
        assert_eq!(detect(&d), Symmetry::X);
    }

    #[test]
    fn lens_keeps_only_the_left_right_mirror() {
        let mut d = presets::tritonia_like();
        d.lens = crate::waveguide::lens::Lens::sized_for(&d);
        assert_eq!(detect(&d), Symmetry::X);
        d.mount.axis_offset_y = 20.0;
        assert_eq!(detect(&d), Symmetry::X);
        let mut v = presets::vortex();
        v.lens = crate::waveguide::lens::Lens::sized_for(&v);
        assert_eq!(detect(&v), Symmetry::Off);
        d.lens.enabled = false;
        d.mount.axis_offset_y = 0.0;
        assert_eq!(detect(&d), Symmetry::Xy);
    }
}
