//! # horn-bem — exterior acoustic BEM for loudspeaker horns and waveguides
//!
//! Native Rust replacement for the BEAT (Julia) evaluation path: a 3-D
//! exterior Helmholtz boundary element solver with
//!
//! * **Burton–Miller** combined formulation (no fictitious interior
//!   resonances), collocation at element centroids with piecewise-constant
//!   pressure on flat triangles;
//! * analytic/polar **singular** self terms (weakly singular `V` and the
//!   Hadamard finite-part hypersingular `W`), adaptive subdivision for
//!   **near-singular** pairs, tiered Gauss rules elsewhere;
//! * **symmetry** by the image method (`Off`, `X`, `XY`);
//! * dense **LU** via `faer` (complex f64 or f32), **rayon**-parallel
//!   assembly, frequency-independent geometry reused across a sweep.
//!
//! ## Conventions
//!
//! * Time dependence **`exp(+iωt)`**; Green's function
//!   `G(x, y) = exp(-ik r) / (4π r)`; outgoing waves are `∝ e^{-ikr}/r`.
//! * Normals point **out of the solid into the fluid** (triangles CCW seen
//!   from the air). Normal velocity `v_n` is along that normal.
//! * Neumann data `∂p/∂n = -iωρ v_n`.
//! * Radiation impedance `Z = F / v` with `F = ∫ p dS` over the tag
//!   (symmetry-expanded to the full body), so `Re Z > 0` (radiation
//!   resistance) and a mass load has `Im Z = +ωM > 0`.
//!
//! To compare with a solver that uses `exp(-iωt)` (`G = e^{ikr}/4πr`), take
//! complex conjugates: `p_theirs = conj(p_ours)`, `Z_theirs = conj(Z_ours)`
//! for real velocity amplitudes. Magnitudes, levels and radiation
//! resistance are identical; phases and reactances change sign. If BEAT is
//! run with its `exp(+iωt)` phasor option, results compare directly.
//!
//! ## Example
//!
//! ```no_run
//! use horn_bem::*;
//! use std::collections::HashMap;
//!
//! let mesh = testing::icosphere(0.1, 10, 1); // 2000 triangles, tag 1
//! let problem = Problem {
//!     mesh,
//!     velocities: HashMap::from([(1, Complex64::new(1.0, 0.0))]),
//!     element_velocities: None,
//!     observation_points: vec![[0.0, 0.0, 2.0]],
//! };
//! let prep = PreparedProblem::new(problem, SolveOptions::default()).unwrap();
//! let results = solve_sweep(&prep, &[100.0, 1000.0, 2000.0], |r| {
//!     println!("{} Hz: p = {}, Z = {}", r.frequency_hz, r.pressure_at_points[0], r.impedance_by_tag[&1]);
//! })
//! .unwrap();
//! # let _ = results;
//! ```
//!
//! See `README.md` for the formulation in detail, validation results and
//! benchmarks, and the `horn-bem` binary for the JSON CLI.

mod geom;
mod integrate;
pub mod io;
mod mesh;
pub mod quadrature;
mod solver;
pub mod testing;
mod types;

pub use num_complex::Complex64;
pub use solver::{
    debug_operators, solve_frequency, solve_frequency_multi, solve_frequency_with_velocities,
    solve_sweep, solve_sweep_multi, solve_sweep_multi_planned, PreparedProblem, SweepPlan,
};
pub use types::{
    BemError, BemMesh, FrequencyResult, Precision, Problem, QuadratureOptions, SolveOptions,
    Symmetry, Timings,
};

/// Check a mesh exactly as [`PreparedProblem::new`] does with default
/// options (snapping, degenerate triangles, manifoldness, orientation,
/// closedness), without preparing the solve.
pub fn check_mesh(mesh: &BemMesh, symmetry: Symmetry) -> Result<(), BemError> {
    let o = SolveOptions::default();
    mesh::validate_mesh(mesh, symmetry, o.snap_tolerance, o.allow_open_edges).map(|_| ())
}
