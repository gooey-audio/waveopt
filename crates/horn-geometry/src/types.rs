//! Core types for horn geometry.

use nalgebra::{Point3, Vector3};
use serde::{Deserialize, Serialize};

/// A 3D point (vertex) in the horn mesh.
pub type Vertex = Point3<f64>;

/// A 3D normal vector.
pub type Normal = Vector3<f64>;

/// A triangle face referencing vertex indices.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct Triangle {
    pub a: usize,
    pub b: usize,
    pub c: usize,
}

/// A complete surface mesh for a horn/waveguide.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HornMesh {
    /// Vertices in 3D space.
    pub vertices: Vec<Vertex>,
    /// Triangle faces (indices into vertices).
    pub faces: Vec<Triangle>,
    /// Face normals (one per face).
    pub normals: Vec<Normal>,
    /// Optional vertex normals.
    pub vertex_normals: Option<Vec<Normal>>,
}

impl HornMesh {
    pub fn new() -> Self {
        Self {
            vertices: Vec::new(),
            faces: Vec::new(),
            normals: Vec::new(),
            vertex_normals: None,
        }
    }

    pub fn vertex_count(&self) -> usize {
        self.vertices.len()
    }

    pub fn face_count(&self) -> usize {
        self.faces.len()
    }

    /// Compute face normals from vertex positions.
    pub fn compute_face_normals(&mut self) {
        self.normals = self
            .faces
            .iter()
            .map(|tri| {
                let a = self.vertices[tri.a];
                let b = self.vertices[tri.b];
                let c = self.vertices[tri.c];
                let ab = b - a;
                let ac = c - a;
                ab.cross(&ac).normalize()
            })
            .collect();
    }
}

impl Default for HornMesh {
    fn default() -> Self {
        Self::new()
    }
}

/// Horn type enumeration.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
pub enum HornType {
    #[default]
    /// Axisymmetric horn (revolved 2D profile around central axis).
    Axisymmetric,
    /// Rectangular waveguide with separate horizontal/vertical profiles.
    Rectangular,
    /// Elliptical waveguide.
    Elliptical,
    /// Freeform spline-defined horn.
    SplineDefined,
}

/// Flare profile types for the horn wall contour.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub enum FlareProfile {
    Conical,
    Exponential,
    Hyperbolic { t: f64 },
    Tractrix,
    /// Le Cléac'h flare.
    LeCleach,
    /// OS waveguide (Oblate Spheroidal).
    Oswg,
    /// Custom spline-defined profile.
    Spline,
}

/// 2D point used for profile curves.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct ProfilePoint {
    /// Distance along the horn axis.
    pub x: f64,
    /// Radius at this axial position.
    pub radius: f64,
}
