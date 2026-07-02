//! Objective function evaluation.
//!
//! This module computes the objective function value for a given set of
//! horn parameters. The objective combines acoustic metrics with
//! manufacturability penalties.

use std::collections::HashMap;

use anyhow::Result;

use crate::bridge::PythonSolver;
use crate::metrics::{compute_metrics, AcousticMetrics};
use crate::types::OptimizationTargets;

/// Evaluate the objective function for a given parameter set.
///
/// Lower values are better. The objective is a weighted combination of:
/// - SPL flatness
/// - Beamwidth error
/// - Smoothness penalty
/// - Manufacturability penalty
pub fn evaluate_objective(
    params: &HashMap<String, f64>,
    frequency: u32,
    solver: &PythonSolver,
    mesh_path: &str,
    targets: &OptimizationTargets,
    speed_of_sound: f64,
) -> Result<(f64, Option<AcousticMetrics>)> {
    // Run simulation
    let sim_output = solver.solve(mesh_path, &[frequency as f64], speed_of_sound)?;

    // Compute metrics
    let metrics = compute_metrics(&sim_output, targets.beamwidth);

    // Compute objective
    let obj = compute_objective(&metrics, targets, params);

    Ok((obj, Some(metrics)))
}

/// Evaluate the objective function without running a solver (for testing).
pub fn evaluate_objective_dry(
    params: &HashMap<String, f64>,
    metrics: &AcousticMetrics,
    targets: &OptimizationTargets,
) -> f64 {
    compute_objective(metrics, targets, params)
}

/// Compute the composite objective value from metrics and targets.
fn compute_objective(
    metrics: &AcousticMetrics,
    targets: &OptimizationTargets,
    _params: &HashMap<String, f64>,
) -> f64 {
    let mut objective = 0.0;

    // 1. SPL flatness penalty
    objective += targets.flatness_weight * metrics.spl_flatness;

    // 2. Beamwidth error
    if let Some((target_h, _target_v)) = targets.beamwidth {
        let bw_error = (metrics.avg_beamwidth - target_h).abs();
        objective += bw_error / 10.0; // Normalize: 10° error = 1.0 penalty
    }

    // 3. Smoothness penalty
    objective += targets.smoothness_weight * metrics.smoothness_penalty;

    // 4. Composite score inversion (we want to minimize objective)
    objective += 1.0 - metrics.composite_score;

    objective
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_objective_computation() {
        let params = HashMap::new();
        let metrics = AcousticMetrics {
            mean_on_axis_spl: 100.0,
            spl_flatness: 2.0,
            beamwidths: vec![],
            avg_beamwidth: 85.0,
            directivity_indices: vec![],
            avg_directivity_index: 6.0,
            smoothness_penalty: 1.5,
            composite_score: 0.7,
        };

        let targets = OptimizationTargets {
            beamwidth: Some((90.0, 60.0)),
            flatness_weight: 1.0,
            smoothness_weight: 0.5,
            directivity_index: None,
            min_roundover: 0.0,
        };

        let obj = evaluate_objective_dry(&params, &metrics, &targets);
        // Should be positive but not extreme
        assert!(obj > 0.0);
        assert!(obj < 10.0);
    }
}
