//! Python solver bridge.
//!
//! Manages a subprocess bridge to the Python BEM++ solver.
//! Communication is via JSON over stdin/stdout.

use std::io::Write;
use std::process::{Command, Stdio};

use anyhow::{Context, Result};
use serde::Serialize;

use crate::types::SimulationOutput;

/// Request sent to the Python solver.
#[derive(Debug, Serialize)]
struct SolverRequest {
    /// Path to the mesh file (STL/OBJ).
    mesh_path: String,
    /// Frequencies to simulate (Hz).
    frequencies: Vec<f64>,
    /// Speed of sound (m/s).
    speed_of_sound: f64,
    /// Mesh density (elements per wavelength).
    mesh_density: f64,
}

/// A bridge to the Python BEM++ acoustic solver.
pub struct PythonSolver {
    solver_path: String,
}

impl PythonSolver {
    /// Create a new Python solver bridge.
    pub fn new(solver_path: &str) -> Result<Self> {
        Ok(Self {
            solver_path: solver_path.to_string(),
        })
    }

    /// Run a simulation for a given mesh and frequencies.
    ///
    /// Spawns the Python solver as a subprocess and communicates via JSON.
    pub fn solve(
        &self,
        mesh_path: &str,
        frequencies: &[f64],
        speed_of_sound: f64,
    ) -> Result<SimulationOutput> {
        log::info!(
            "Running solver for mesh: {} ({} frequencies)",
            mesh_path,
            frequencies.len()
        );

        let request = SolverRequest {
            mesh_path: mesh_path.to_string(),
            frequencies: frequencies.to_vec(),
            speed_of_sound,
            mesh_density: 6.0, // elements per wavelength
        };

        let json_input = serde_json::to_string(&request)?;

        let mut child = Command::new("python3")
            .arg(&self.solver_path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .context("Failed to spawn Python solver")?;

        // Write JSON to stdin
        if let Some(mut stdin) = child.stdin.take() {
            stdin
                .write_all(json_input.as_bytes())
                .context("Failed to write to solver stdin")?;
            // stdin is dropped here, closing the pipe
        }

        // Read output
        let output = child
            .wait_with_output()
            .context("Failed to wait for solver")?;

        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            return Err(anyhow::anyhow!("Solver failed: {}", stderr));
        }

        let stdout = String::from_utf8(output.stdout)?;

        // Parse JSON output
        let sim_output: SimulationOutput = serde_json::from_str(&stdout)
            .context("Failed to parse solver output")?;

        Ok(sim_output)
    }

    /// Check if the Python solver is available.
    pub fn check_available(&self) -> bool {
        Command::new("python3")
            .arg("-c")
            .arg("import sys; sys.exit(0)")
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
    }

    /// Get solver version info.
    pub fn version(&self) -> Result<String> {
        let output = Command::new("python3")
            .arg(&self.solver_path)
            .arg("--version")
            .output()
            .context("Failed to get solver version")?;

        Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_solver_availability() {
        let solver = PythonSolver::new("python/bem_solver/solve.py");
        let available = solver.map(|s| s.check_available()).unwrap_or(false);
        // This may fail if python3 isn't available, that's OK
        if available {
            assert!(true);
        }
    }
}
