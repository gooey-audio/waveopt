//! horn-geometry: Parametric horn/waveguide geometry generation.
//!
//! This crate generates horn and waveguide surface geometries from parametric
//! descriptions. Supports axisymmetric (revolved), rectangular, and spline-defined
//! freeform profiles.

pub mod axisymmetric;
pub mod enclosure;
pub mod error;
pub mod ocarina;
pub mod params;
pub mod profile;
pub mod rectangular;
pub mod spline;
pub mod types;
pub mod waveguide;

pub use params::HornParams;
pub use types::*;
