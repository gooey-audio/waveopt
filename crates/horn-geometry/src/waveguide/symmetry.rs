//! Numerical mirror-symmetry detection (drives BEM model reduction).

use std::f64::consts::PI;

use serde::{Deserialize, Serialize};

use super::design::{MountMode, WaveguideDesign};
use super::surface::HornSurface;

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

/// Detect the strongest symmetry of the horn wall plus mounting.
pub fn detect(d: &WaveguideDesign) -> Symmetry {
    let s = HornSurface::new(d);
    let tol = 1e-7 * d.rim.width.max(d.rim.height);
    let zs = [0.17, 0.43, 0.71, 0.93].map(|f| f * d.depth);
    let thetas: Vec<f64> = (0..37).map(|i| 0.013 + i as f64 * PI / 37.0).collect();
    let mut mirror_x = true; // x -> -x : theta -> pi - theta
    let mut mirror_y = true; // y -> -y : theta -> -theta
    for &z in &zs {
        for &th in &thetas {
            let r = s.radius(z, th);
            if (r - s.radius(z, PI - th)).abs() > tol {
                mirror_x = false;
            }
            if (r - s.radius(z, -th)).abs() > tol {
                mirror_y = false;
            }
        }
    }
    if d.mount.mode == MountMode::Baffle && d.mount.axis_offset_y.abs() > 1e-9 {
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
    use crate::waveguide::presets;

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
}
