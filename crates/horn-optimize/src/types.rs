//! Types for the optimization pipeline.

use horn_geometry::params::HornParams;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// An optimization problem definition.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OptimizationProblem {
    /// Human-readable name.
    pub name: String,

    /// Base horn parameters (used as defaults for optimization).
    pub params: HashMap<String, f64>,

    /// Parameter bounds for optimization.
    #[serde(default)]
    pub param_bounds: HashMap<String, ParamBounds>,

    /// Frequencies to simulate (Hz).
    #[serde(default = "default_freqs")]
    pub frequencies: Vec<f64>,

    /// Target metrics for optimization.
    #[serde(default)]
    pub targets: OptimizationTargets,

    /// Path to the Python solver script.
    #[serde(default = "default_solver_path")]
    pub python_solver_path: String,

    /// Speed of sound (m/s).
    #[serde(default = "default_c")]
    pub speed_of_sound: f64,

    /// Optimization settings.
    #[serde(default)]
    pub optimizer_settings: OptimizerSettings,
}

fn default_freqs() -> Vec<f64> {
    vec![500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
}

fn default_solver_path() -> String {
    "python/bem_solver/solve.py".into()
}

fn default_c() -> f64 {
    343.0
}

/// Bounds for an optimization parameter.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ParamBounds {
    pub min: f64,
    pub max: f64,
}

/// Target metrics for the optimization objective.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OptimizationTargets {
    /// Target beamwidth (-6 dB) in degrees.
    #[serde(default)]
    pub beamwidth: Option<(f64, f64)>, // (horizontal, vertical)

    /// Target on-axis SPL flatness weight.
    #[serde(default)]
    pub flatness_weight: f64,

    /// Smoothness penalty weight.
    #[serde(default)]
    pub smoothness_weight: f64,

    /// Directivity index target.
    #[serde(default)]
    pub directivity_index: Option<f64>,

    /// Minimum mouth roundover for manufacturability.
    #[serde(default)]
    pub min_roundover: f64,
}

impl Default for OptimizationTargets {
    fn default() -> Self {
        Self {
            beamwidth: Some((90.0, 60.0)),
            flatness_weight: 1.0,
            smoothness_weight: 0.5,
            directivity_index: None,
            min_roundover: 0.002,
        }
    }
}

/// Settings for the optimization algorithm.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OptimizerSettings {
    /// Maximum number of iterations.
    #[serde(default = "default_max_iter")]
    pub max_iterations: u64,

    /// Population size (for evolutionary algorithms).
    #[serde(default)]
    pub population_size: usize,

    /// Convergence tolerance.
    #[serde(default)]
    pub tolerance: f64,

    /// Optimization method.
    #[serde(default)]
    pub method: OptimizationMethod,

    /// PSO inertia weight (w).
    #[serde(default = "default_pso_inertia")]
    pub pso_inertia: f64,

    /// PSO cognitive coefficient (c1).
    #[serde(default = "default_pso_cognitive")]
    pub pso_cognitive: f64,

    /// PSO social coefficient (c2).
    #[serde(default = "default_pso_social")]
    pub pso_social: f64,
}

fn default_max_iter() -> u64 {
    50
}

fn default_pso_inertia() -> f64 {
    0.7
}

fn default_pso_cognitive() -> f64 {
    1.5
}

fn default_pso_social() -> f64 {
    1.5
}

impl Default for OptimizerSettings {
    fn default() -> Self {
        Self {
            max_iterations: 50,
            population_size: 20,
            tolerance: 1e-4,
            method: OptimizationMethod::NelderMead,
            pso_inertia: 0.7,
            pso_cognitive: 1.5,
            pso_social: 1.5,
        }
    }
}

/// Available optimization methods.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum OptimizationMethod {
    NelderMead,
    RandomSearch,
    BayesianOptimization,
    ParticleSwarm,
}

impl Default for OptimizationMethod {
    fn default() -> Self {
        Self::NelderMead
    }
}

/// Result of an optimization run.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OptimizationResult {
    /// Problem name.
    pub problem_name: String,

    /// Best parameters found.
    pub best_params: HashMap<String, f64>,

    /// Best objective value (lower is better).
    pub best_objective: f64,

    /// All iterations.
    pub iterations: Vec<IterationRecord>,

    /// Final metrics.
    pub final_metrics: Option<crate::metrics::AcousticMetrics>,

    /// Path to the best mesh file.
    pub best_mesh_path: Option<String>,
}

/// Record of a single optimization iteration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IterationRecord {
    pub iteration: usize,
    pub params: HashMap<String, f64>,
    pub objective_value: f64,
    pub metrics: Option<crate::metrics::AcousticMetrics>,
}

/// Raw simulation output from the Python solver.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SimulationOutput {
    /// Frequency values (Hz).
    pub frequencies: Vec<f64>,

    /// SPL values on-axis (dB).
    pub on_axis_spl: Vec<f64>,

    /// Polar response: for each frequency, SPL at each angle.
    pub polar_response: Vec<PolarSlice>,

    /// Mesh path used.
    pub mesh_path: String,

    /// Any warnings or errors.
    #[serde(default)]
    pub warnings: Vec<String>,
}

/// Polar response slice at one frequency.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PolarSlice {
    pub frequency: f64,
    pub angles_deg: Vec<f64>,
    pub spl_db: Vec<f64>,
}

impl SimulationOutput {
    /// Parse from JSON string (output from Python solver).
    pub fn from_json(json: &str) -> Result<Self, serde_json::Error> {
        serde_json::from_str(json)
    }
}

/// Convert optimization params to HornParams for mesh generation.
pub fn params_to_horn_params(params: &HashMap<String, f64>) -> HornParams {
    let mut hp = HornParams::default();

    macro_rules! set_if_present {
        ($field:ident, $name:expr) => {
            if let Some(&v) = params.get($name) {
                hp.$field = v;
            }
        };
        ($field:ident, $name:expr, usize) => {
            if let Some(&v) = params.get($name) {
                hp.$field = v as usize;
            }
        };
    }

    set_if_present!(throat_radius, "throat_radius");
    set_if_present!(mouth_radius, "mouth_radius");
    set_if_present!(horn_length, "horn_length");
    set_if_present!(mouth_roundover, "mouth_roundover");
    set_if_present!(circumferential_divisions, "circumferential_divisions", usize);
    set_if_present!(axial_divisions, "axial_divisions", usize);

    if let Some(&v) = params.get("throat_height") {
        hp.throat_height = Some(v);
    }
    if let Some(&v) = params.get("mouth_height") {
        hp.mouth_height = Some(v);
    }

    hp
}
