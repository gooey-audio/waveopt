//! Parameter definitions for horn geometry.

use serde::{Deserialize, Serialize};

use crate::types::{FlareProfile, HornType};

/// Complete set of parameters defining a horn geometry.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HornParams {
    /// Type of horn to generate.
    #[serde(default)]
    pub horn_type: HornType,

    // --- Throat parameters ---
    /// Throat radius in meters (axisymmetric) or half-width (rectangular).
    pub throat_radius: f64,

    /// Throat height for rectangular horns (meters).
    #[serde(default)]
    pub throat_height: Option<f64>,

    // --- Mouth parameters ---
    /// Mouth radius in meters (axisymmetric) or half-width (rectangular).
    pub mouth_radius: f64,

    /// Mouth height for rectangular horns (meters).
    #[serde(default)]
    pub mouth_height: Option<f64>,

    // --- Horn dimensions ---
    /// Horn length along the axis (meters).
    pub horn_length: f64,

    // --- Flare control ---
    /// Flare profile type.
    #[serde(default = "default_flare")]
    pub flare_profile: FlareProfile,

    /// Hyperbolic flare T parameter (only for Hyperbolic profile).
    #[serde(default)]
    pub flare_t: Option<f64>,

    /// Mouth roundover radius (meters). 0 = sharp termination.
    #[serde(default)]
    pub mouth_roundover: f64,

    // --- Mesh quality ---
    /// Number of circumferential divisions (resolution around axis).
    #[serde(default = "default_circumferential_divisions")]
    pub circumferential_divisions: usize,

    /// Number of axial divisions along the horn length.
    #[serde(default = "default_axial_divisions")]
    pub axial_divisions: usize,

    /// Minimum wall thickness for manufacturability (meters).
    #[serde(default)]
    pub wall_thickness: f64,

    // --- Source ---
    /// Frequency range for simulation (Hz).
    #[serde(default = "default_frequencies")]
    pub frequencies: Vec<f64>,

    /// Speed of sound (m/s).
    #[serde(default = "default_speed_of_sound")]
    pub speed_of_sound: f64,
}

fn default_flare() -> FlareProfile {
    FlareProfile::Exponential
}

fn default_circumferential_divisions() -> usize {
    64
}

fn default_axial_divisions() -> usize {
    128
}

fn default_frequencies() -> Vec<f64> {
    vec![
        500.0, 750.0, 1000.0, 1500.0, 2000.0, 3000.0,
        5000.0, 8000.0, 12000.0, 16000.0,
    ]
}

fn default_speed_of_sound() -> f64 {
    343.0
}

impl HornParams {
    /// Create a default axisymmetric exponential horn.
    pub fn default_exponential() -> Self {
        Self {
            horn_type: HornType::Axisymmetric,
            throat_radius: 0.0127,    // 1" throat
            throat_height: None,
            mouth_radius: 0.15,        // 30cm mouth
            mouth_height: None,
            horn_length: 0.25,         // 25cm deep
            flare_profile: FlareProfile::Exponential,
            flare_t: None,
            mouth_roundover: 0.01,
            circumferential_divisions: 64,
            axial_divisions: 128,
            wall_thickness: 0.004,
            frequencies: default_frequencies(),
            speed_of_sound: 343.0,
        }
    }

    /// Create a default 90x60 rectangular waveguide.
    pub fn default_rectangular_waveguide() -> Self {
        Self {
            horn_type: HornType::Rectangular,
            throat_radius: 0.0127,       // half-width at throat
            throat_height: Some(0.0127), // half-height at throat
            mouth_radius: 0.12,           // half-width at mouth (90°)
            mouth_height: Some(0.08),     // half-height at mouth (60°)
            horn_length: 0.15,
            flare_profile: FlareProfile::Oswg,
            flare_t: None,
            mouth_roundover: 0.015,
            circumferential_divisions: 64,
            axial_divisions: 128,
            wall_thickness: 0.004,
            frequencies: default_frequencies(),
            speed_of_sound: 343.0,
        }
    }

    /// Validate parameters.
    pub fn validate(&self) -> Result<(), crate::error::GeometryError> {
        use crate::error::GeometryError;

        if self.throat_radius <= 0.0 {
            return Err(GeometryError::InvalidParameter(
                "throat_radius must be positive".into(),
            ));
        }
        if self.mouth_radius <= 0.0 {
            return Err(GeometryError::InvalidParameter(
                "mouth_radius must be positive".into(),
            ));
        }
        if self.horn_length <= 0.0 {
            return Err(GeometryError::InvalidParameter(
                "horn_length must be positive".into(),
            ));
        }
        if self.mouth_radius < self.throat_radius {
            return Err(GeometryError::InvalidParameter(
                "mouth_radius must be >= throat_radius".into(),
            ));
        }
        if self.circumferential_divisions < 3 {
            return Err(GeometryError::InvalidParameter(
                "circumferential_divisions must be >= 3".into(),
            ));
        }
        if self.axial_divisions < 2 {
            return Err(GeometryError::InvalidParameter(
                "axial_divisions must be >= 2".into(),
            ));
        }
        if let Some(f) = self.frequencies.iter().find(|&&f| f <= 0.0) {
            return Err(GeometryError::InvalidParameter(format!(
                "frequency {} must be positive", f
            )));
        }

        Ok(())
    }
}

impl Default for HornParams {
    fn default() -> Self {
        Self::default_exponential()
    }
}
