//! Conservative parameter-based mirror symmetry (drives BEM model reduction).

use std::f64::consts::PI;

use serde::{Deserialize, Serialize};

use super::design::{CreaseKind, MountMode, WaveguideDesign};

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
    let mut mirror_x = true; // x -> -x : theta -> pi - theta
    let mut mirror_y = true; // y -> -y : theta -> -theta

    // A periodic even feature has mirror axes every half-period. Rim, base
    // profile, morph and centered mounting outlines already have both mirrors.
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
    for f in [&d.flutes, &d.lobes] {
        if f.count > 0 && f.depth != 0.0 {
            if f.twist_deg != 0.0 {
                return Symmetry::Off;
            }
            let phase = f.phase_deg.rem_euclid(360.0);
            mirror_x &= aligned(f.count as f64 * (90.0 - phase) / 180.0);
            mirror_y &= aligned(f.count as f64 * phase / 180.0);
        }
    }
    // tilt·sin(θ) is odd under θ → −θ and even under θ → π − θ.
    if d.profile.tilt_deg != 0.0 {
        mirror_y = false;
    }
    if d.mount.mode == MountMode::Baffle && d.mount.axis_offset_y != 0.0 {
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
    fn lobes_tilt_and_spiral_relief() {
        let mut d = presets::round_os();
        d.lobes.count = 4;
        d.lobes.depth = 10.0;
        assert_eq!(detect(&d), Symmetry::Xy);
        let s = HornSurface::new(&d);
        let z = 0.6 * d.depth;
        // four lobes: peaks on the axes, valleys on the diagonals
        assert!(s.radius(z, 0.0) - s.radius(z, PI / 4.0) > 2.0);
        // ...and the rim stays exact
        assert!((s.radius(d.depth, 0.0) - s.rim.radius(0.0)).abs() < 1e-9);
        d.lobes.count = 3;
        assert_eq!(detect(&d), Symmetry::Off);
        d.lobes.phase_deg = 90.0;
        assert_eq!(detect(&d), Symmetry::X);
        d.lobes.count = 4;
        d.lobes.phase_deg = 0.0;
        d.lobes.twist_deg = 30.0;
        assert_eq!(detect(&d), Symmetry::Off);
        d.lobes.twist_deg = 0.0;
        d.flutes.count = 12;
        d.flutes.depth = 1.0;
        d.flutes.twist_deg = 20.0;
        assert_eq!(detect(&d), Symmetry::Off);
        d.flutes.twist_deg = 0.0;
        d.profile.tilt_deg = 8.0;
        assert_eq!(detect(&d), Symmetry::X);
        let s = HornSurface::new(&d);
        // the upper half flares wider than the lower half
        assert!(s.radius(0.5 * d.depth, PI / 2.0) > s.radius(0.5 * d.depth, -PI / 2.0) + 1.0);
    }
}
