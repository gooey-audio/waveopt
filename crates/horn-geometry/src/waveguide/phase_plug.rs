//! Phase plug: a fixed, axisymmetric central body in front of the
//! diaphragm, the "central member" of Funktion One's cone-driven horns
//! (EP 1 069 803: mounted on the pole piece, a round body of constant
//! section through the throat, ending in a hemispherical nose in the horn).
//!
//! The plug takes the centre of the driven surface, so the source becomes
//! a ring around its base (the cone or dome around a pole-piece plug, as in
//! a ring radiator), and the throat becomes an annular channel. Its
//! profile is a cylinder of `diameter` that ends in a nose of
//! `nose_length`, with the tip `length` in front of the throat plane
//! (z = 0). Dimensions are mm.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PlugNose {
    /// Elliptical nose; hemispherical when `nose_length` is the radius
    /// (the F1 patent's "substantially hemispherical end").
    Round,
    /// Tangent ogive: a pointed bullet that leaves the cylinder tangentially.
    Ogive,
    /// Straight cone to a point.
    Cone,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PhasePlug {
    pub enabled: bool,
    /// Body diameter (mm). The source ring and the throat channel are what
    /// is left around it.
    pub diameter: f64,
    /// Tip position in front of the throat plane z = 0 (mm).
    pub length: f64,
    /// Length of the nose at the front of the body (mm); `length` or more
    /// makes the whole plug a bullet.
    pub nose_length: f64,
    pub nose: PlugNose,
}

impl Default for PhasePlug {
    fn default() -> Self {
        Self { enabled: false, diameter: 12.0, length: 20.0, nose_length: 6.0, nose: PlugNose::Round }
    }
}

impl PhasePlug {
    pub fn is_default(&self) -> bool {
        *self == Self::default()
    }

    pub fn radius(&self) -> f64 {
        0.5 * self.diameter
    }

    /// Plug radius at height z (mm) for a plug standing on `z_base`; 0 at
    /// and beyond the tip. The body is a cylinder up to the nose, and a
    /// nose longer than the plug is cut to its height (a bullet).
    pub fn radius_at(&self, z: f64, z_base: f64) -> f64 {
        let r = self.radius();
        let nose = self.nose_length.min(self.length - z_base).max(1e-9);
        let z0 = self.length - nose;
        if z <= z0 {
            return r;
        }
        if z >= self.length {
            return 0.0;
        }
        let s = (z - z0) / nose;
        match self.nose {
            PlugNose::Round => r * (1.0 - s * s).max(0.0).sqrt(),
            PlugNose::Cone => r * (1.0 - s),
            PlugNose::Ogive => {
                // Circle of radius rho through the tip, tangent to the body.
                let rho = (r * r + nose * nose) / (2.0 * r);
                let x = s * nose;
                ((rho * rho - x * x).max(0.0).sqrt() - (rho - r)).max(0.0)
            }
        }
    }

    /// Range checks that need no horn surface (the clearance to the wall
    /// is in `validate`, which knows the throat and source).
    pub fn validation_errors(&self) -> Vec<String> {
        let mut errs = Vec::new();
        if !self.enabled {
            return errs;
        }
        for (name, v, lo, hi) in [
            ("phase_plug.diameter", self.diameter, 1.0, 400.0),
            ("phase_plug.length", self.length, 0.5, 1000.0),
            ("phase_plug.nose_length", self.nose_length, 0.5, 1000.0),
        ] {
            if !v.is_finite() || !(lo..=hi).contains(&v) {
                errs.push(format!("{name} must be within {lo}..{hi}"));
            }
        }
        errs
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_long_nose_is_cut_to_the_plug() {
        let p = PhasePlug { enabled: true, diameter: 12.0, length: 20.0, nose_length: 50.0, nose: PlugNose::Ogive };
        assert_eq!(p.radius_at(0.0, 0.0), 6.0);
        assert!(p.radius_at(10.0, 0.0) < 6.0);
    }

    #[test]
    fn noses_close_at_the_tip_and_meet_the_body() {
        for nose in [PlugNose::Round, PlugNose::Ogive, PlugNose::Cone] {
            let p = PhasePlug { enabled: true, diameter: 12.0, length: 20.0, nose_length: 8.0, nose };
            assert_eq!(p.radius_at(-5.0, -10.0), 6.0);
            assert!((p.radius_at(12.0, -10.0) - 6.0).abs() < 1e-9, "{nose:?}");
            assert!(p.radius_at(20.0, -10.0).abs() < 1e-9, "{nose:?}");
            let mut last = 6.0;
            for i in 0..=80 {
                let r = p.radius_at(12.0 + 0.1 * i as f64, -10.0);
                assert!(r <= last + 1e-12, "{nose:?} grows at step {i}");
                last = r;
            }
        }
        // A hemispherical nose: r² + (z − z0)² = R².
        let p = PhasePlug { enabled: true, diameter: 12.0, length: 20.0, nose_length: 6.0, nose: PlugNose::Round };
        let r = p.radius_at(17.0, -10.0);
        assert!((r * r + 9.0 - 36.0).abs() < 1e-9);
        // The ogive is fuller than the cone.
        let o = PhasePlug { nose: PlugNose::Ogive, ..p.clone() };
        let c = PhasePlug { nose: PlugNose::Cone, ..p };
        assert!(o.radius_at(17.0, -10.0) > c.radius_at(17.0, -10.0));
    }
}
