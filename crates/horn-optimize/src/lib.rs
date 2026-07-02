//! horn-optimize: Optimization engine and Python solver bridge.
//!
//! This crate provides:
//! - Objective function evaluation for horn acoustic performance
//! - Python subprocess bridge for BEM++ acoustic simulation
//! - Optimization algorithms (via argmin)
//! - Results tracking and persistence

pub mod bridge;
pub mod metrics;
pub mod objective;
pub mod optimizer;
pub mod types;

pub use bridge::PythonSolver;
pub use metrics::AcousticMetrics;
pub use objective::evaluate_objective;
pub use types::*;

/// Run a complete optimization for a horn design problem.
///
/// This is the main entry point for the optimization workflow.
pub fn run_optimization(
    config_path: &str,
    output_dir: &str,
) -> Result<OptimizationResult, anyhow::Error> {
    let config = std::fs::read_to_string(config_path)?;
    let problem: OptimizationProblem = toml::from_str(&config)?;

    log::info!("Loaded optimization problem: {}", problem.name);
    log::info!(
        "Parameters: {:?}, Target frequencies: {:?}",
        problem.params.keys(),
        problem.frequencies
    );

    let solver = PythonSolver::new(&problem.python_solver_path)?;

    optimizer::run_optimization_loop(&problem, solver, output_dir)
}
