//! Optimization engine.
//!
//! Implements optimization algorithms for horn design:
//! - Nelder-Mead simplex search
//! - Random search (parameter sweep)
//! - Particle swarm optimization (simplified)

use std::collections::HashMap;

use anyhow::Result;
use rand::Rng;

use crate::bridge::PythonSolver;
use crate::objective::evaluate_objective;
use crate::types::{
    IterationRecord, OptimizationMethod, OptimizationProblem, OptimizationResult,
    ParamBounds,
};

/// Run the optimization loop for a given problem.
pub fn run_optimization_loop(
    problem: &OptimizationProblem,
    solver: PythonSolver,
    output_dir: &str,
) -> Result<OptimizationResult> {
    // Generate initial mesh
    let mesh_path = generate_and_export_mesh(&problem.params, output_dir)?;

    // Pre-compute param names and bounds for the optimization
    let _param_names: Vec<String> = problem.param_bounds.keys().cloned().collect();
    let _param_bounds: HashMap<String, ParamBounds> = problem.param_bounds.clone();

    let mut rng = rand::thread_rng();

    // Run optimization based on method
    match problem.optimizer_settings.method {
        OptimizationMethod::NelderMead => {
            run_nelder_mead(problem, &solver, &mesh_path, output_dir, &mut rng)
        }
        OptimizationMethod::RandomSearch => {
            run_random_search(problem, &solver, &mesh_path, output_dir, &mut rng)
        }
        OptimizationMethod::ParticleSwarm => {
            run_particle_swarm(problem, &solver, &mesh_path, output_dir, &mut rng)
        }
        OptimizationMethod::BayesianOptimization => {
            // Fall back to random search for now
            log::warn!("Bayesian optimization not yet implemented, falling back to random search");
            run_random_search(problem, &solver, &mesh_path, output_dir, &mut rng)
        }
    }
}

/// Generate a mesh from params and export to a file.
fn generate_and_export_mesh(
    params: &HashMap<String, f64>,
    output_dir: &str,
) -> Result<String> {
    use horn_geometry::types::HornType;
    use horn_mesh::export::write_stl_file;

    let hp = crate::types::params_to_horn_params(params);

    let mesh = match hp.horn_type {
        HornType::Axisymmetric | HornType::SplineDefined => {
            horn_geometry::axisymmetric::generate_axisymmetric(&hp)?
        }
        HornType::Rectangular | HornType::Elliptical => {
            horn_geometry::rectangular::generate_rectangular(&hp)?
        }
    };

    let mesh_path = format!("{}/current_horn.stl", output_dir);
    std::fs::create_dir_all(output_dir)?;
    write_stl_file(&mesh, &mesh_path)
        .map_err(|e| anyhow::anyhow!("STL export failed: {}", e))?;

    Ok(mesh_path)
}

/// Nelder-Mead simplex optimization.
fn run_nelder_mead(
    problem: &OptimizationProblem,
    solver: &PythonSolver,
    mesh_path: &str,
    output_dir: &str,
    _rng: &mut impl Rng,
) -> Result<OptimizationResult> {
    let param_names: Vec<String> = problem.param_bounds.keys().cloned().collect();
    let n = param_names.len();

    if n == 0 {
        return Ok(OptimizationResult {
            problem_name: problem.name.clone(),
            best_params: problem.params.clone(),
            best_objective: 0.0,
            iterations: vec![],
            final_metrics: None,
            best_mesh_path: Some(mesh_path.to_string()),
        });
    }

    // Initialize simplex
    let mut simplex: Vec<Vec<f64>> = Vec::with_capacity(n + 1);
    let initial: Vec<f64> = param_names
        .iter()
        .map(|name| *problem.params.get(name).unwrap_or(&0.5))
        .collect();
    simplex.push(initial.clone());

    // Create n additional points by perturbing each parameter
    for i in 0..n {
        let mut point = initial.clone();
        let bounds = &problem.param_bounds[&param_names[i]];
        let step = (bounds.max - bounds.min) * 0.1;
        point[i] = (point[i] + step).clamp(bounds.min, bounds.max);
        simplex.push(point);
    }

    // Evaluate initial simplex
    let mut values: Vec<f64> = Vec::with_capacity(n + 1);
    let mut records: Vec<IterationRecord> = Vec::new();

    for point in &simplex {
        let params = params_from_vec(&param_names, point);
        let mesh_path = generate_and_export_mesh(&params, output_dir)?;
        // Use a representative frequency for evaluation
        let freq = problem.frequencies.first().copied().unwrap_or(1000.0) as u32;
        let (obj, _metrics) = evaluate_objective(
            &params,
            freq,
            solver,
            &mesh_path,
            &problem.targets,
            problem.speed_of_sound,
        )?;
        values.push(obj);
    }

    let max_iter = problem.optimizer_settings.max_iterations as usize;

    for iter in 0..max_iter {
        // Sort simplex by value
        let mut indices: Vec<usize> = (0..simplex.len()).collect();
        indices.sort_by(|&a, &b| values[a].partial_cmp(&values[b]).unwrap());

        let best_idx = indices[0];
        let worst_idx = indices[n];
        let second_worst_idx = indices[n - 1];

        // Centroid of all except worst
        let mut centroid = vec![0.0; n];
        for &idx in indices.iter().take(n) {
            for j in 0..n {
                centroid[j] += simplex[idx][j];
            }
        }
        for j in 0..n {
            centroid[j] /= n as f64;
        }

        // Reflect
        let mut reflected = vec![0.0; n];
        for j in 0..n {
            reflected[j] = 2.0 * centroid[j] - simplex[worst_idx][j];
            let bounds = &problem.param_bounds[&param_names[j]];
            reflected[j] = reflected[j].clamp(bounds.min, bounds.max);
        }

        let params = params_from_vec(&param_names, &reflected);
        let mesh_path = generate_and_export_mesh(&params, output_dir)?;
        let freq = problem.frequencies.first().copied().unwrap_or(1000.0) as u32;
        let (reflected_val, metrics) = evaluate_objective(
            &params,
            freq,
            solver,
            &mesh_path,
            &problem.targets,
            problem.speed_of_sound,
        )?;

        if reflected_val < values[second_worst_idx] {
            // Reflection is good, replace worst
            simplex[worst_idx] = reflected;
            values[worst_idx] = reflected_val;
        } else {
            // Contraction
            let mut contracted = vec![0.0; n];
            for j in 0..n {
                contracted[j] = 0.5 * (centroid[j] + simplex[worst_idx][j]);
            }
            let params = params_from_vec(&param_names, &contracted);
            let mesh_path = generate_and_export_mesh(&params, output_dir)?;
            let freq = problem.frequencies.first().copied().unwrap_or(1000.0) as u32;
            let (contracted_val, _) = evaluate_objective(
                &params,
                freq,
                solver,
                &mesh_path,
                &problem.targets,
                problem.speed_of_sound,
            )?;

            simplex[worst_idx] = contracted;
            values[worst_idx] = contracted_val;
        }

        // Record best
        let best_params = params_from_vec(&param_names, &simplex[best_idx]);
        records.push(IterationRecord {
            iteration: iter,
            params: best_params.clone(),
            objective_value: values[best_idx],
            metrics,
        });

        log::info!(
            "Iteration {}: best objective = {:.4}",
            iter,
            values[best_idx]
        );

        // Convergence check
        let range = values[indices[n]] - values[indices[0]];
        if range < problem.optimizer_settings.tolerance {
            log::info!("Converged at iteration {}", iter);
            break;
        }
    }

    let best_params = params_from_vec(&param_names, &simplex[0]);
    let best_mesh = generate_and_export_mesh(&best_params, output_dir)?;

    Ok(OptimizationResult {
        problem_name: problem.name.clone(),
        best_params,
        best_objective: values[0],
        iterations: records,
        final_metrics: None,
        best_mesh_path: Some(best_mesh),
    })
}

/// Random search optimization.
fn run_random_search(
    problem: &OptimizationProblem,
    solver: &PythonSolver,
    _mesh_path: &str,
    output_dir: &str,
    rng: &mut impl Rng,
) -> Result<OptimizationResult> {
    let param_names: Vec<String> = problem.param_bounds.keys().cloned().collect();
    let _n = param_names.len();
    let max_iter = problem.optimizer_settings.max_iterations as usize;
    let freq = problem.frequencies.first().copied().unwrap_or(1000.0) as u32;

    let mut best_params = problem.params.clone();
    let mut best_value = f64::MAX;
    let mut records = Vec::new();

    for iter in 0..max_iter {
        // Random point within bounds
        let mut params = HashMap::new();
        for name in &param_names {
            let bounds = &problem.param_bounds[name];
            let val = rng.gen_range(bounds.min..bounds.max);
            params.insert(name.clone(), val);
        }

        let mesh_path = generate_and_export_mesh(&params, output_dir)?;
        let (obj, _metrics) = evaluate_objective(
            &params,
            freq,
            solver,
            &mesh_path,
            &problem.targets,
            problem.speed_of_sound,
        )?;

        if obj < best_value {
            best_value = obj;
            best_params = params.clone();
            log::info!("Iteration {}: new best objective = {:.4}", iter, obj);
        }

        records.push(IterationRecord {
            iteration: iter,
            params,
            objective_value: obj,
            metrics: _metrics,
        });
    }

    let best_mesh = generate_and_export_mesh(&best_params, output_dir)?;

    Ok(OptimizationResult {
        problem_name: problem.name.clone(),
        best_params,
        best_objective: best_value,
        iterations: records,
        final_metrics: None,
        best_mesh_path: Some(best_mesh),
    })
}

/// Simplified particle swarm optimization.
fn run_particle_swarm(
    problem: &OptimizationProblem,
    solver: &PythonSolver,
    _mesh_path: &str,
    output_dir: &str,
    rng: &mut impl Rng,
) -> Result<OptimizationResult> {
    let param_names: Vec<String> = problem.param_bounds.keys().cloned().collect();
    let n = param_names.len();
    let pop_size = problem.optimizer_settings.population_size.max(5);
    let max_iter = problem.optimizer_settings.max_iterations as usize;
    let freq = problem.frequencies.first().copied().unwrap_or(1000.0) as u32;

    // Initialize particles
    #[derive(Clone)]
    struct Particle {
        position: Vec<f64>,
        velocity: Vec<f64>,
        best_position: Vec<f64>,
        best_value: f64,
    }

    let mut swarm: Vec<Particle> = (0..pop_size)
        .map(|_| {
            let mut pos = Vec::with_capacity(n);
            for name in &param_names {
                let bounds = &problem.param_bounds[name];
                pos.push(rng.gen_range(bounds.min..bounds.max));
            }
            Particle {
                position: pos.clone(),
                velocity: vec![0.0; n],
                best_position: pos,
                best_value: f64::MAX,
            }
        })
        .collect();

    let mut global_best_pos = swarm[0].position.clone();
    let mut global_best_value = f64::MAX;
    let mut records = Vec::new();

    for iter in 0..max_iter {
        for p in &mut swarm {
            let params = params_from_vec(&param_names, &p.position);
            let mesh_path = generate_and_export_mesh(&params, output_dir)?;
            let (obj, metrics) = evaluate_objective(
                &params,
                freq,
                solver,
                &mesh_path,
                &problem.targets,
                problem.speed_of_sound,
            )?;

            if obj < p.best_value {
                p.best_value = obj;
                p.best_position = p.position.clone();
            }

            if obj < global_best_value {
                global_best_value = obj;
                global_best_pos = p.position.clone();
                log::info!("Iteration {}: new global best = {:.4}", iter, obj);
            }

            if iter == 0 {
                records.push(IterationRecord {
                    iteration: iter,
                    params,
                    objective_value: obj,
                    metrics,
                });
            }
        }

        // Update velocities and positions
        let w = 0.7; // inertia
        let c1 = 1.5; // cognitive
        let c2 = 1.5; // social

        for p in &mut swarm {
            for j in 0..n {
                let r1: f64 = rng.gen();
                let r2: f64 = rng.gen();
                p.velocity[j] = w * p.velocity[j]
                    + c1 * r1 * (p.best_position[j] - p.position[j])
                    + c2 * r2 * (global_best_pos[j] - p.position[j]);

                p.position[j] += p.velocity[j];

                // Clamp to bounds
                let bounds = &problem.param_bounds[&param_names[j]];
                p.position[j] = p.position[j].clamp(bounds.min, bounds.max);
            }
        }
    }

    let best_params = params_from_vec(&param_names, &global_best_pos);
    let best_mesh = generate_and_export_mesh(&best_params, output_dir)?;

    Ok(OptimizationResult {
        problem_name: problem.name.clone(),
        best_params,
        best_objective: global_best_value,
        iterations: records,
        final_metrics: None,
        best_mesh_path: Some(best_mesh),
    })
}

/// Convert a vector of values back into a parameter hashmap.
fn params_from_vec(names: &[String], values: &[f64]) -> HashMap<String, f64> {
    names.iter().zip(values.iter()).map(|(n, &v)| (n.clone(), v)).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::rngs::StdRng;
    use rand::SeedableRng;

    #[test]
    fn test_params_from_vec() {
        let names = vec!["a".to_string(), "b".to_string()];
        let values = vec![1.0, 2.0];
        let params = params_from_vec(&names, &values);
        assert_eq!(params["a"], 1.0);
        assert_eq!(params["b"], 2.0);
    }
}
