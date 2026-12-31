//! Throat pinch: folds pressed into the wall just past the throat, so a round
//! exit opens through an X (or star) section before relaxing onto the
//! ordinary wall. Displacement is relative to the local radius and vanishes,
//! with its first two derivatives, at the throat and at `release`, so the
//! driver match, the rest of the horn and the rim are untouched.
use std::f64::consts::PI;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Pinch {
    pub enabled: bool,
    /// Fold depth of the left and right walls, as a fraction of the local
    /// radius. Positive folds towards the axis, negative bulges outward.
    pub side: f64,
    /// Fold depth of the top and bottom walls.
    pub top: f64,
    /// Fold depth on the four diagonals. With `side` and `top` this makes an
    /// eight-fold star; negative deepens the arms of the X.
    pub diagonal: f64,
    /// Depth fraction where the folds are deepest.
    pub position: f64,
    /// Depth fraction where the folds have died out.
    pub release: f64,
    /// Fold narrowness: walls follow |cos|^(2 × sharpness).
    pub sharpness: f64,
    /// Share of the folded-away section area given back by widening the
    /// whole section: 1 keeps the area expansion of the unfolded horn.
    pub relief: f64,
}

impl Default for Pinch {
    fn default() -> Self {
        Self { enabled: false, side: 0.35, top: 0.35, diagonal: 0.0, position: 0.2, release: 0.7, sharpness: 3.0, relief: 1.0 }
    }
}

impl Pinch {
    /// Untouched: left out of the design JSON, so older designs keep their form.
    pub fn is_unset(&self) -> bool {
        *self == Self::default()
    }

    pub fn is_active(&self) -> bool {
        self.enabled && [self.side, self.top, self.diagonal].iter().any(|&a| a != 0.0)
    }

    pub fn validation_errors(&self) -> Vec<String> {
        let mut errors = Vec::new();
        for (name, value, min, max) in [
            ("side", self.side, -0.4, 0.7),
            ("top", self.top, -0.4, 0.7),
            ("diagonal", self.diagonal, -0.4, 0.7),
            ("position", self.position, 0.02, 0.8),
            ("release", self.release, 0.1, 1.0),
            ("sharpness", self.sharpness, 1.0, 12.0),
            ("relief", self.relief, 0.0, 1.0),
        ] {
            if !value.is_finite() || !(min..=max).contains(&value) {
                errors.push(format!("pinch.{name} must be finite and within {min}..{max}"));
            }
        }
        if self.release - self.position < 0.05 - 1e-9 {
            errors.push("pinch.release must be at least 0.05 beyond pinch.position".into());
        }
        errors
    }

    /// 0 at the throat, 1 at `position`, 0 from `release` on; C2 throughout.
    pub fn envelope(&self, t: f64) -> f64 {
        let ease = |x: f64| {
            let x = x.clamp(0.0, 1.0);
            x * x * x * (10.0 + x * (-15.0 + 6.0 * x))
        };
        if t <= self.position {
            ease(t / self.position)
        } else {
            ease((self.release - t) / (self.release - self.position))
        }
    }

    /// Fold depth around the section at full envelope.
    fn section(&self, theta: f64) -> f64 {
        let p = self.sharpness;
        self.side * (theta.cos().powi(2)).powf(p)
            + self.top * (theta.sin().powi(2)).powf(p)
            + self.diagonal * ((2.0 * theta).sin().powi(2)).powf(p)
    }

    /// Mean and mean square of the fold depth around the section, used to
    /// restore the area of a (locally near-round) section.
    pub fn moments(&self) -> (f64, f64) {
        if !self.is_active() {
            return (0.0, 0.0);
        }
        let n = 256;
        let (mut m1, mut m2) = (0.0, 0.0);
        for i in 0..n {
            let g = self.section(0.5 * PI * (i as f64 + 0.5) / n as f64);
            m1 += g / n as f64;
            m2 += g * g / n as f64;
        }
        (m1, m2)
    }

    /// Multiplier on the wall radius. `moments` is [`Pinch::moments`].
    pub fn factor(&self, theta: f64, t: f64, moments: (f64, f64)) -> f64 {
        if !self.is_active() {
            return 1.0;
        }
        let e = self.envelope(t);
        if e == 0.0 {
            return 1.0;
        }
        let area = 1.0 - 2.0 * e * moments.0 + e * e * moments.1;
        (1.0 - e * self.section(theta)) * area.max(1e-3).powf(-0.5 * self.relief)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::{presets, symmetry::detect, HornSurface, Symmetry, WaveguideDesign};

    fn pinched() -> WaveguideDesign {
        let mut d = presets::round_os();
        d.pinch = Pinch { enabled: true, side: 0.45, top: 0.3, diagonal: -0.05, ..Pinch::default() };
        d
    }

    fn area(s: &HornSurface, t: f64) -> f64 {
        let n = 720;
        (0..n).map(|i| s.radius(t * s.length, 2.0 * PI * i as f64 / n as f64).powi(2)).sum::<f64>() * PI / n as f64
    }

    #[test]
    fn unset_pinch_is_not_serialised_and_disabled_pinch_does_nothing() {
        let d = presets::round_os();
        assert!(serde_json::to_value(&d).unwrap().get("pinch").is_none());
        let mut off = pinched();
        assert!(serde_json::to_value(&off).unwrap().get("pinch").is_some());
        off.pinch.enabled = false;
        let (a, b) = (HornSurface::new(&d), HornSurface::new(&off));
        for i in 0..500 {
            let (z, th) = (d.depth * i as f64 / 499.0, 0.37 * i as f64);
            assert_eq!(a.radius(z, th), b.radius(z, th));
        }
    }

    #[test]
    fn throat_rim_and_wall_past_the_release_are_untouched() {
        let d = pinched();
        let mut plain = d.clone();
        plain.pinch.enabled = false;
        let (s, b) = (HornSurface::new(&d), HornSurface::new(&plain));
        for i in 0..90 {
            let th = i as f64 * PI / 45.0;
            for t in [0.0, d.pinch.release, 0.85, 1.0] {
                let z = t * d.depth;
                assert!((s.radius(z, th) - b.radius(z, th)).abs() < 1e-9);
                assert!((s.wall_angle(z, th) - b.wall_angle(z, th)).abs() < 1e-4);
            }
        }
        let z = d.pinch.position * d.depth;
        assert!(s.radius(z, 0.0) < 0.8 * b.radius(z, 0.0), "side wall folds in");
        assert!(s.radius(z, 0.25 * PI) > b.radius(z, 0.25 * PI), "diagonal opens");
    }

    #[test]
    fn full_relief_keeps_the_area_of_a_round_section() {
        let mut d = pinched();
        d.profile.term_s_hv = 0.0;
        d.profile.coverage_v_deg = d.profile.coverage_h_deg;
        let mut plain = d.clone();
        plain.pinch.enabled = false;
        let b = HornSurface::new(&plain);
        let s = HornSurface::new(&d);
        for t in [0.05, 0.2, 0.4, 0.6] {
            assert!((area(&s, t) / area(&b, t) - 1.0).abs() < 1e-6, "t = {t}");
        }
        d.pinch.relief = 0.0;
        assert!(area(&HornSurface::new(&d), 0.2) < 0.8 * area(&b, 0.2));
    }

    #[test]
    fn keeps_both_mirror_planes() {
        let d = pinched();
        assert_eq!(detect(&d), Symmetry::Xy);
        let s = HornSurface::new(&d);
        for i in 0..101 {
            let th = i as f64 * 0.0623;
            let r = s.radius(0.2 * d.depth, th);
            assert!((r - s.radius(0.2 * d.depth, -th)).abs() < 1e-9);
            assert!((r - s.radius(0.2 * d.depth, PI - th)).abs() < 1e-9);
        }
    }

    #[test]
    fn bad_parameters_are_rejected() {
        for (key, value) in [("side", 0.9), ("top", -0.6), ("position", 0.0), ("release", 0.2), ("sharpness", 0.5), ("relief", 1.5)] {
            let mut json = serde_json::to_value(Pinch::default()).unwrap();
            json[key] = serde_json::json!(value);
            let p: Pinch = serde_json::from_value(json).unwrap();
            assert!(!p.validation_errors().is_empty(), "{key}");
        }
        assert!(Pinch::default().validation_errors().is_empty());
        assert!(!Pinch { side: f64::NAN, ..Pinch::default() }.validation_errors().is_empty());
    }
}
