//! Public input/output types (all serde-serialisable; complex numbers are `[re, im]`).

use num_complex::Complex64;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};

/// Triangle surface mesh of the radiating body.
///
/// * `vertices` in metres.
/// * `triangles` are counter-clockwise when seen from the fluid, so the
///   right-hand normal `(v1-v0)×(v2-v0)` points out of the solid into the air.
/// * `tags[i]` is the boundary tag of triangle `i`.
#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct BemMesh {
    pub vertices: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
    pub tags: Vec<u32>,
}

/// Geometric symmetry exploited with the image method.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum Symmetry {
    /// Full mesh, no images.
    #[default]
    #[serde(alias = "off", alias = "none", alias = "None")]
    Off,
    /// Mesh contains only `x >= 0`; solution is even in `x`.
    #[serde(alias = "x")]
    X,
    /// Mesh contains only `x >= 0, y >= 0`; solution is even in `x` and `y`.
    #[serde(alias = "xy", alias = "Xy")]
    XY,
}

impl Symmetry {
    /// Number of copies of the reduced mesh that make up the full body.
    pub fn factor(self) -> f64 {
        match self {
            Symmetry::Off => 1.0,
            Symmetry::X => 2.0,
            Symmetry::XY => 4.0,
        }
    }

    /// Reflection sign vectors (identity first).
    pub(crate) fn reflections(self) -> Vec<[f64; 3]> {
        match self {
            Symmetry::Off => vec![[1.0, 1.0, 1.0]],
            Symmetry::X => vec![[1.0, 1.0, 1.0], [-1.0, 1.0, 1.0]],
            Symmetry::XY => vec![
                [1.0, 1.0, 1.0],
                [-1.0, 1.0, 1.0],
                [1.0, -1.0, 1.0],
                [-1.0, -1.0, 1.0],
            ],
        }
    }
}

/// Floating-point precision of the dense matrix and LU factorisation.
/// Integration is always carried out in f64.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum Precision {
    #[default]
    #[serde(alias = "f64", alias = "double")]
    F64,
    #[serde(alias = "f32", alias = "single")]
    F32,
}

/// Controls the element integration. Distances are measured from the target
/// point to the element centroid and expressed relative to the element
/// diameter `h` (longest edge).
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct QuadratureOptions {
    /// `d/h >= far_ratio` (and `k h <= max_kh_far`): 3-point rule.
    pub far_ratio: f64,
    /// `near_ratio <= d/h < far_ratio`: 7-point degree-5 rule.
    /// `d/h < near_ratio`: recursive 1→4 subdivision until every leaf
    /// satisfies `d/h_leaf >= near_ratio`, then 7-point rule on each leaf.
    pub near_ratio: f64,
    /// Maximum subdivision depth for near-singular integrals.
    pub max_depth: u32,
    /// Elements with `k h` above this never use the 3-point rule.
    pub max_kh_far: f64,
    /// Leaves with `k h` above this are subdivided further (large elements
    /// relative to the wavelength).
    pub max_kh_leaf: f64,
    /// Gauss–Legendre points per edge for the angular integral of the
    /// singular self terms (polar coordinates around the centroid).
    pub self_angular_order: usize,
    /// Replace the centroid-collocated static `K'` of near element pairs in
    /// the hypersingular equation by its element average (strongly improves
    /// surface pressure / radiation resistance at low `ka`; see README).
    pub kp_element_average: bool,
    /// Maximum subdivision depth of the source element for that average.
    pub kp_average_depth: u32,
}

impl Default for QuadratureOptions {
    fn default() -> Self {
        Self {
            far_ratio: 4.0,
            near_ratio: 2.0,
            max_depth: 8,
            max_kh_far: 0.8,
            max_kh_leaf: 1.5,
            self_angular_order: 12,
            kp_element_average: true,
            kp_average_depth: 3,
        }
    }
}

/// Solver options. All fields have defaults (`SolveOptions::default()`).
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct SolveOptions {
    pub symmetry: Symmetry,
    /// Speed of sound in m/s.
    pub sound_speed: f64,
    /// Fluid density in kg/m³.
    pub density: f64,
    pub precision: Precision,
    pub quadrature: QuadratureOptions,
    /// Use the Burton–Miller combined formulation (default). Setting this to
    /// `false` solves the plain conventional BIE, which fails near interior
    /// Dirichlet eigenfrequencies; only useful for diagnostics.
    pub burton_miller: bool,
    /// Return the surface pressure per element of the reduced mesh.
    pub compute_surface_pressure: bool,
    /// Vertices closer than `snap_tolerance × bbox diagonal` to an active
    /// symmetry plane are snapped onto it.
    pub snap_tolerance: f64,
    /// Allow open edges that do not lie on an active symmetry plane.
    /// Results for open (non-closed) surfaces are not physically meaningful
    /// with this formulation; intended for diagnostics only.
    pub allow_open_edges: bool,
    /// Radius `R` of a ball containing the full (symmetry-expanded) body,
    /// used to place the Burton–Miller coupling ramp. `None` (default):
    /// half the bounding-box diagonal of the full body.
    pub reference_radius: Option<f64>,
    /// Burton–Miller coupling `α = -i s(kR) / k` with `s` a smooth (cubic
    /// Hermite) step from 0 at `kR = coupling_ramp[0]` to 1 at
    /// `kR = coupling_ramp[1]`. No fictitious (interior Dirichlet)
    /// resonance can exist below `kR = π` (domain monotonicity), so the
    /// default `[1.0, 2.5]` uses the plain, more accurate CBIE at low
    /// frequencies and full Burton–Miller well before the first possible
    /// fictitious frequency. `[0.0, 0.0]` gives the classic `α = -i/k`
    /// at all frequencies. See README ("coupling parameter").
    pub coupling_ramp: [f64; 2],
    /// `solve_sweep` solves several frequencies concurrently when the number
    /// of unknowns is at most this (and one matrix per thread fits in
    /// 2 GiB); above it, frequencies run one after another with all threads.
    /// `0` disables concurrent frequencies.
    pub parallel_frequencies_max_n: usize,
}

impl Default for SolveOptions {
    fn default() -> Self {
        Self {
            symmetry: Symmetry::Off,
            sound_speed: 343.0,
            density: 1.21,
            precision: Precision::F64,
            quadrature: QuadratureOptions::default(),
            burton_miller: true,
            compute_surface_pressure: false,
            snap_tolerance: 1e-6,
            allow_open_edges: false,
            reference_radius: None,
            coupling_ramp: [1.0, 2.5],
            parallel_frequencies_max_n: 2500,
        }
    }
}

/// A radiation problem: mesh, excitation and observation points.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Problem {
    pub mesh: BemMesh,
    /// Normal velocity amplitude (m/s, along the outward normal) per tag.
    /// Tags not listed are rigid.
    #[serde(default)]
    pub velocities: HashMap<u32, Complex64>,
    /// Optional per-triangle normal velocity; if present it replaces the
    /// per-tag velocities as Neumann data (the tag map is then only used to
    /// normalise the per-tag impedance).
    #[serde(default)]
    pub element_velocities: Option<Vec<Complex64>>,
    /// Field points in metres.
    #[serde(default)]
    pub observation_points: Vec<[f64; 3]>,
}

/// Wall-clock timings of one frequency solve, in seconds.
#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Timings {
    /// Matrix assembly.
    pub assembly_s: f64,
    /// Right-hand side assembly.
    pub rhs_s: f64,
    /// LU factorisation.
    pub lu_s: f64,
    /// Forward/back substitution.
    pub solve_s: f64,
    /// Field evaluation at observation points.
    pub field_s: f64,
    /// Total.
    pub total_s: f64,
}

/// Result of one frequency.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FrequencyResult {
    pub frequency_hz: f64,
    /// Wavenumber k = ω/c (rad/m).
    pub wavenumber: f64,
    /// Complex pressure (Pa) at each observation point.
    pub pressure_at_points: Vec<Complex64>,
    /// Radiation impedance `Z = F / v` (N·s/m) per driven tag, where
    /// `F = ∫ p dS` over the full (symmetry-expanded) tag surface and `v` is
    /// the tag's velocity from `Problem::velocities`. Tags with zero or
    /// missing velocity are omitted.
    pub impedance_by_tag: BTreeMap<u32, Complex64>,
    /// `F = ∫ p dS` (N) per tag over the full body (all tags).
    pub force_by_tag: BTreeMap<u32, Complex64>,
    /// Time-averaged radiated power `½ Re ∫ p v̄ₙ dS` (W) over the full body.
    pub radiated_power: f64,
    /// Pressure per triangle of the reduced mesh (if requested).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub surface_pressure: Option<Vec<Complex64>>,
    pub num_unknowns: usize,
    pub timings: Timings,
}

/// Errors returned by mesh validation and the solver.
#[derive(Debug, thiserror::Error)]
pub enum BemError {
    #[error("mesh has no triangles")]
    EmptyMesh,
    #[error("tags length {tags} does not match triangle count {triangles}")]
    TagCountMismatch { tags: usize, triangles: usize },
    #[error("triangle {tri} references vertex {vertex}, but the mesh has {num_vertices} vertices")]
    VertexIndexOutOfRange {
        tri: usize,
        vertex: u32,
        num_vertices: usize,
    },
    #[error("vertex {index} has non-finite coordinates")]
    NonFiniteVertex { index: usize },
    #[error("triangle {tri} is degenerate (area {area:e} m²)")]
    DegenerateTriangle { tri: usize, area: f64 },
    #[error("vertex {index} at {position:?} lies on the wrong side of the {plane} symmetry plane")]
    WrongSideOfSymmetryPlane {
        index: usize,
        position: [f64; 3],
        plane: &'static str,
    },
    #[error("triangle {tri} lies inside the {plane} symmetry plane")]
    TriangleInSymmetryPlane { tri: usize, plane: &'static str },
    #[error("inconsistent orientation: directed edge ({a}, {b}) is used by more than one triangle (first at triangle {tri})")]
    InconsistentOrientation { a: u32, b: u32, tri: usize },
    #[error("non-manifold edge ({a}, {b}) shared by {count} triangles")]
    NonManifoldEdge { a: u32, b: u32, count: usize },
    #[error("open edge ({a}, {b}) of triangle {tri} does not lie on an active symmetry plane (mesh must be closed)")]
    OpenEdge { a: u32, b: u32, tri: usize },
    #[error("normals point into the solid: signed volume ∫ x·n_x dS = {volume:e} m³ must be > 0 (triangles must be CCW seen from the fluid)")]
    InvertedOrientation { volume: f64 },
    #[error("element_velocities has length {got}, expected {expected}")]
    ElementVelocityCount { got: usize, expected: usize },
    #[error("invalid input: {0}")]
    InvalidInput(String),
    #[error("invalid frequency {0} Hz (must be finite and > 0)")]
    InvalidFrequency(f64),
    #[error("linear solve failed (singular or non-finite system) at {0} Hz")]
    SingularSystem(f64),
}
