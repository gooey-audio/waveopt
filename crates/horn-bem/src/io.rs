//! The JSON problem schema shared by the `horn-bem` CLI and the browser
//! (wasm) solver. See the crate README for the fields.

use crate::{BemMesh, Complex64, Problem, SolveOptions};
use serde::Deserialize;
use std::collections::HashMap;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct JsonInput {
    pub mesh: BemMesh,
    #[serde(default)]
    pub velocities: HashMap<u32, Complex64>,
    #[serde(default)]
    pub element_velocities: Option<Vec<Complex64>>,
    /// Native CLI only: one normal velocity vector per frequency, in mesh triangle order.
    #[serde(default)]
    pub element_velocities_by_frequency: Option<Vec<Vec<Complex64>>>,
    #[serde(default)]
    pub observation_points: Vec<[f64; 3]>,
    /// Required by the CLI; the wasm solver takes frequencies one call at a time.
    #[serde(default)]
    pub frequencies: Option<Vec<f64>>,
    #[serde(default)]
    pub options: SolveOptions,
}

impl JsonInput {
    /// Split into the problem, the frequency list and the solve options.
    pub fn into_parts(self) -> (Problem, Option<Vec<f64>>, SolveOptions) {
        let problem = Problem {
            mesh: self.mesh,
            velocities: self.velocities,
            element_velocities: self.element_velocities,
            observation_points: self.observation_points,
        };
        (problem, self.frequencies, self.options)
    }
}
