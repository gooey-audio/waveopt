//! Error types for horn-geometry.

use thiserror::Error;

#[derive(Error, Debug)]
pub enum GeometryError {
    #[error("Invalid parameter: {0}")]
    InvalidParameter(String),

    #[error("Self-intersection detected at position {0}")]
    SelfIntersection(f64),

    #[error("Profile generation failed: {0}")]
    ProfileError(String),

    #[error("Invalid cross-section at position {0}")]
    InvalidCrossSection(f64),
}

pub type Result<T> = std::result::Result<T, GeometryError>;
