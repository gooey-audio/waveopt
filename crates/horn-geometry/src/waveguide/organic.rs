//! Smooth, endpoint-preserving organic shaping. All displacement is acoustic
//! geometry, shared by preview, print and BEM. Dimensions are mm and degrees.
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FlowSymmetry {
    Mirrored,
    Spiral,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FlowCurve {
    Sweep,
    Bow,
    SCurve,
    Return,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Organic {
    pub enabled: bool,
    pub symmetry: FlowSymmetry,
    /// Signed strength: mirrored paths bend by at most 0.4 radians;
    /// spiral paths rotate by at most 120 degrees.
    pub flow: f64,
    pub curve: FlowCurve,
    pub progression: f64,
    pub swell_position: f64,
    /// Fraction of the available distance from the peak to either endpoint.
    pub swell_width: f64,
    /// Exponential taper of crease/flute sharpness along the axis.
    pub width_taper: f64,
    /// Even count keeps the botanical cross-section aligned to both mirrors.
    pub petal_count: u32,
    pub petal_depth: f64,
    /// Smooth lobe fullness; 1 gives a sinusoidal cross-section.
    pub petal_roundness: f64,
}

impl Default for Organic {
    fn default() -> Self {
        Self {
            enabled: false,
            symmetry: FlowSymmetry::Mirrored,
            flow: 0.0,
            curve: FlowCurve::Sweep,
            progression: 1.0,
            swell_position: 0.55,
            swell_width: 1.0,
            width_taper: 0.0,
            petal_count: 6,
            petal_depth: 0.0,
            petal_roundness: 1.0,
        }
    }
}

impl Organic {
    pub fn validation_errors(&self) -> Vec<String> {
        let mut errors = Vec::new();
        for (name, value, min, max) in [
            ("flow", self.flow, -1.0, 1.0),
            ("progression", self.progression, 0.5, 3.0),
            ("swell_position", self.swell_position, 0.2, 0.8),
            ("swell_width", self.swell_width, 0.2, 1.0),
            ("width_taper", self.width_taper, -1.0, 1.0),
            ("petal_depth", self.petal_depth, -12.0, 12.0),
            ("petal_roundness", self.petal_roundness, 0.5, 3.0),
        ] {
            if !value.is_finite() || !(min..=max).contains(&value) {
                errors.push(format!(
                    "organic.{name} must be finite and within {min}..{max}"
                ));
            }
        }
        if !(4..=12).contains(&self.petal_count) || self.petal_count % 2 != 0 {
            errors.push("organic.petal_count must be an even number within 4..12".into());
        }
        errors
    }

    /// Compact C2 window: value and first two derivatives vanish at the edges.
    pub fn envelope(&self, t: f64) -> f64 {
        if !self.enabled {
            return 1.0;
        }
        let distance = if t < self.swell_position {
            self.swell_position
        } else {
            1.0 - self.swell_position
        };
        let u = ((t - self.swell_position) / (distance * self.swell_width))
            .abs()
            .min(1.0);
        1.0 - u.powi(3) * (10.0 + u * (-15.0 + 6.0 * u))
    }

    fn travel(&self, t: f64) -> f64 {
        let u = t.clamp(0.0, 1.0).powf(self.progression);
        let ease = |x: f64| x * x * (3.0 - 2.0 * x);
        match self.curve {
            FlowCurve::Sweep => ease(u),
            FlowCurve::Bow => (std::f64::consts::PI * u).sin().powi(2),
            FlowCurve::SCurve => (2.0 * std::f64::consts::PI * u).sin(),
            FlowCurve::Return => {
                let peak = self.swell_position;
                if u < peak {
                    ease(u / peak)
                } else {
                    ease((1.0 - u) / (1.0 - peak))
                }
            }
        }
    }

    /// One smooth coordinate deformation, not a sum of counter-rotating waves.
    /// For mirrored flow d(theta')/d(theta) >= 0.2, so paths never cross.
    /// It commutes with both axial reflections and fixes the quadrant seams.
    pub fn angle(&self, theta: f64, t: f64) -> f64 {
        if !self.enabled {
            return theta;
        }
        let amount = self.flow * self.travel(t);
        match self.symmetry {
            FlowSymmetry::Mirrored => theta - 0.4 * amount * (2.0 * theta).sin(),
            FlowSymmetry::Spiral => theta - 120.0_f64.to_radians() * amount,
        }
    }

    pub fn sharpness_scale(&self, t: f64) -> f64 {
        if self.enabled {
            2.0_f64.powf(self.width_taper * (2.0 * t - 1.0))
        } else {
            1.0
        }
    }

    pub fn petals(&self, theta: f64, t: f64) -> f64 {
        if !self.enabled || self.petal_depth == 0.0 {
            return 0.0;
        }
        let c = (self.petal_count as f64 * self.angle(theta, t)).cos();
        // Smooth rational shaping avoids cusps at the valleys, even for broad lobes.
        let q = self.petal_roundness * self.sharpness_scale(t);
        let lobe = c / (q + (1.0 - q) * c * c).sqrt();
        self.petal_depth * self.envelope(t) * lobe
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::{
        presets,
        symmetry::{detect, Symmetry},
        HornSurface, WaveguideDesign,
    };
    use std::f64::consts::PI;

    #[test]
    fn old_json_and_disabled_shaping_preserve_geometry() {
        let d = presets::tritonia_like();
        let mut json = serde_json::to_value(&d).unwrap();
        json.as_object_mut().unwrap().remove("organic");
        let old: WaveguideDesign = serde_json::from_value(json).unwrap();
        assert_eq!(old, d);
        let mut changed = d.clone();
        changed.organic = presets::shell().organic;
        changed.organic.petal_depth = 12.0;
        changed.organic.enabled = false;
        let a = HornSurface::new(&old);
        let b = HornSurface::new(&changed);
        for i in 0..31 {
            for j in 0..71 {
                let z = d.depth * i as f64 / 30.0;
                let theta = 2.0 * PI * j as f64 / 71.0;
                assert_eq!(a.radius(z, theta), b.radius(z, theta));
            }
        }
    }

    #[test]
    fn swell_has_smooth_edges_and_exact_peak() {
        for position in [0.2, 0.55, 0.8] {
            for width in [0.2, 0.7, 1.0] {
                let o = Organic {
                    enabled: true,
                    swell_position: position,
                    swell_width: width,
                    ..Organic::default()
                };
                assert_eq!(o.envelope(position), 1.0);
                assert_eq!(o.envelope(0.0), 0.0);
                assert_eq!(o.envelope(1.0), 0.0);
                let left = position * (1.0 - width);
                let right = position + (1.0 - position) * width;
                assert!(o.envelope(left + 1e-6) < 1e-10);
                assert!(o.envelope(right - 1e-6) < 1e-10);
            }
        }
    }

    #[test]
    fn mirrored_paths_are_smooth_ordered_and_reflect_exactly() {
        for curve in [
            FlowCurve::Sweep,
            FlowCurve::Bow,
            FlowCurve::SCurve,
            FlowCurve::Return,
        ] {
            for flow in [-1.0, 1.0] {
                let o = Organic {
                    enabled: true,
                    curve,
                    flow,
                    ..Organic::default()
                };
                for i in 0..41 {
                    let t = i as f64 / 40.0;
                    for j in 0..101 {
                        let th = 2.0 * PI * j as f64 / 101.0;
                        assert!((o.angle(-th, t) + o.angle(th, t)).abs() < 1e-12);
                        assert!((o.angle(PI - th, t) - (PI - o.angle(th, t))).abs() < 1e-12);
                        assert!(o.angle(th + 1e-5, t) > o.angle(th, t));
                    }
                }
            }
        }
    }

    #[test]
    fn organic_symmetry_matches_actual_wall_and_mounting() {
        for mut d in [presets::petal(), presets::current()] {
            d.flutes.count = 12;
            d.flutes.depth = 1.0;
            for curve in [
                FlowCurve::Sweep,
                FlowCurve::Bow,
                FlowCurve::SCurve,
                FlowCurve::Return,
            ] {
                d.organic.curve = curve;
                assert_eq!(detect(&d), Symmetry::Xy);
                let s = HornSurface::new(&d);
                for t in [0.13, 0.31, 0.54, 0.73, 0.92] {
                    for i in 0..103 {
                        let th = 2.0 * PI * i as f64 / 103.0;
                        let r = s.radius(t * d.depth, th);
                        assert!((r - s.radius(t * d.depth, -th)).abs() < 1e-9);
                        assert!((r - s.radius(t * d.depth, PI - th)).abs() < 1e-9);
                    }
                }
            }
            d.mount.axis_offset_y = 10.0;
            assert_eq!(detect(&d), Symmetry::X);
        }
        let mut shell = presets::shell();
        assert_eq!(detect(&shell), Symmetry::Off);
        let s = HornSurface::new(&shell);
        assert!(
            (s.radius(0.6 * shell.depth, 0.3) - s.radius(0.6 * shell.depth, -0.3)).abs() > 0.01
        );
        shell.organic.flow = 0.0;
        assert_eq!(detect(&shell), Symmetry::Xy);
        shell.creases[0].phase_deg = 7.0;
        assert_eq!(detect(&shell), Symmetry::Off);
        shell.creases.clear();
        shell.organic.flow = 1.0;
        assert_eq!(detect(&shell), Symmetry::Xy); // no active feature to twist
    }

    #[test]
    fn styles_modify_interior_but_preserve_throat_and_rim_tangents() {
        for d in [presets::petal(), presets::current(), presets::shell()] {
            let s = HornSurface::new(&d);
            let mut base = d.clone();
            base.creases.clear();
            base.organic.enabled = false;
            let b = HornSurface::new(&base);
            let mut changed = false;
            for i in 0..101 {
                let th = i as f64 * 2.0 * PI / 101.0;
                for t in [0.0, 1.0] {
                    assert!((s.radius(t * d.depth, th) - b.radius(t * d.depth, th)).abs() < 1e-9);
                    assert!(
                        (s.wall_angle(t * d.depth, th) - b.wall_angle(t * d.depth, th)).abs()
                            < 1e-5
                    );
                }
                changed |= (s.radius(0.6 * d.depth, th) - b.radius(0.6 * d.depth, th)).abs() > 0.1;
            }
            assert!(changed, "{} must visibly change the wall", d.name);
        }
    }

    #[test]
    fn reversal_and_progression_control_spiral_paths() {
        let mut o = Organic {
            enabled: true,
            symmetry: FlowSymmetry::Spiral,
            flow: 1.0,
            curve: FlowCurve::Return,
            ..Organic::default()
        };
        assert_eq!(o.angle(0.3, 0.0), 0.3);
        assert_eq!(o.angle(0.3, 1.0), 0.3);
        assert!((o.angle(0.0, o.swell_position) + 120.0_f64.to_radians()).abs() < 1e-12);
        o.curve = FlowCurve::Sweep;
        let before = o.angle(0.0, 0.5);
        o.progression = 2.0;
        assert!(o.angle(0.0, 0.5).abs() < before.abs());
    }

    #[test]
    fn imported_invalid_parameters_are_rejected() {
        for (key, value) in [
            ("flow", 1.1),
            ("progression", 0.0),
            ("swell_position", 1.0),
            ("swell_width", 0.0),
            ("width_taper", 2.0),
            ("petal_count", 5.0),
            ("petal_depth", 13.0),
            ("petal_roundness", -1.0),
        ] {
            let mut json = serde_json::to_value(Organic::default()).unwrap();
            json[key] = if key == "petal_count" {
                serde_json::json!(value as u32)
            } else {
                serde_json::json!(value)
            };
            let o: Organic = serde_json::from_value(json).unwrap();
            assert!(!o.validation_errors().is_empty(), "{key}");
        }
        let o = Organic {
            flow: f64::NAN,
            ..Organic::default()
        };
        assert!(!o.validation_errors().is_empty());
    }

    #[test]
    fn organic_presets_start_without_pinching() {
        for d in [presets::petal(), presets::current(), presets::shell()] {
            let report = crate::waveguide::checks::instant_report(&d);
            assert!(report.min_flare_slope >= 0.0, "{} pinches", d.name);
            assert!(!report.findings.iter().any(|f| f.code == "sharp_crease"), "{}", d.name);
        }
    }
}
