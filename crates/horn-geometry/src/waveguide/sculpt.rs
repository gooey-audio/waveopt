//! Wall sculpting: a list of smooth bumps on the horn wall, each a lobe
//! pattern `cos(harmonic θ)` pressed into a window of the depth. Harmonic 0 is
//! a ring (a waist or a bulge). Enough of them describe any smooth wall that
//! keeps both mirror planes, which is what searches need to find useful
//! deformations without being told a shape. The throat and rim never move.
use serde::{Deserialize, Serialize};

pub const MAX_BUMPS: usize = 64;

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Bump {
    /// Lobes around the axis: 0 is a ring, 2 trades width for height, 4 trades
    /// the walls for the diagonals. Even, so both mirror planes stay.
    pub harmonic: u32,
    /// Depth fraction at the centre of the bump.
    pub position: f64,
    /// Half-length of the bump, as a depth fraction. The bump must end before
    /// the throat and the rim.
    pub width: f64,
    /// Height as the natural log of the radius ratio (0.1 is about 10 %).
    /// Positive opens the left and right walls, negative closes them.
    pub amount: f64,
}

impl Default for Bump {
    fn default() -> Self {
        Self { harmonic: 0, position: 0.3, width: 0.2, amount: 0.0 }
    }
}

pub fn validation_errors(bumps: &[Bump]) -> Vec<String> {
    let mut errors = Vec::new();
    if bumps.len() > MAX_BUMPS {
        errors.push(format!("sculpt takes at most {MAX_BUMPS} bumps"));
    }
    for (i, b) in bumps.iter().enumerate() {
        if b.harmonic % 2 != 0 || b.harmonic > 16 {
            errors.push(format!("sculpt[{i}].harmonic must be even and at most 16"));
        }
        if !b.amount.is_finite() || b.amount.abs() > 1.0 {
            errors.push(format!("sculpt[{i}].amount must be within -1..1"));
        }
        let inside = b.width >= 0.02 && b.position - b.width >= -1e-9 && b.position + b.width <= 1.0 + 1e-9;
        if !inside {
            errors.push(format!("sculpt[{i}] must be at least 0.02 wide and stay between the throat and the rim"));
        }
    }
    errors
}

/// Multiplier on the wall radius; C2 along the depth.
pub fn factor(bumps: &[Bump], theta: f64, t: f64) -> f64 {
    let mut log = 0.0;
    for b in bumps {
        let x = (t - b.position) / b.width;
        if x.abs() < 1.0 {
            log += b.amount * (1.0 - x * x).powi(3) * (b.harmonic as f64 * theta).cos();
        }
    }
    log.exp()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::{presets, symmetry::detect, HornSurface, Symmetry};

    #[test]
    fn bumps_move_only_their_window_and_keep_the_mirrors() {
        let plain = presets::round_os();
        assert!(serde_json::to_value(&plain).unwrap().get("sculpt").is_none());
        let mut d = plain.clone();
        d.sculpt = vec![Bump { harmonic: 4, position: 0.4, width: 0.2, amount: 0.2 }, Bump { amount: -0.1, position: 0.2, width: 0.2, harmonic: 0 }];
        assert!(d.validate().is_ok());
        assert_eq!(detect(&d), Symmetry::Xy);
        let (s, b) = (HornSurface::new(&d), HornSurface::new(&plain));
        for i in 0..64 {
            let th = i as f64 * 0.1;
            for t in [0.0, 0.6, 0.8, 1.0] {
                assert_eq!(s.radius(t * d.depth, th), b.radius(t * d.depth, th));
            }
            let z = 0.3 * d.depth;
            assert!((s.radius(z, th) - s.radius(z, -th)).abs() < 1e-9);
            assert!((s.radius(z, th) - s.radius(z, std::f64::consts::PI - th)).abs() < 1e-9);
        }
        let z = 0.4 * d.depth;
        assert!((s.radius(z, 0.0) / b.radius(z, 0.0) - 0.2f64.exp()).abs() < 1e-9);
        let back: crate::waveguide::WaveguideDesign = serde_json::from_str(&serde_json::to_string(&d).unwrap()).unwrap();
        assert_eq!(back, d);
    }

    #[test]
    fn bad_bumps_are_rejected() {
        let ok = Bump::default();
        assert!(validation_errors(&[ok]).is_empty());
        for b in [Bump { harmonic: 3, ..ok }, Bump { width: 0.4, ..ok }, Bump { position: 0.95, ..ok }, Bump { amount: f64::NAN, ..ok }, Bump { width: 0.0, ..ok }] {
            assert!(!validation_errors(&[b]).is_empty(), "{b:?}");
        }
        assert!(!validation_errors(&[ok; MAX_BUMPS + 1]).is_empty());
    }
}
