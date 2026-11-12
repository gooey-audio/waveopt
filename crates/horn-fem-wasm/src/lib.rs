//! horn-fem-wasm: the cabinet vibration solver for the browser. Kept apart
//! from horn-wasm so the modeller does not download faer's sparse solver;
//! the studio runs it in one dedicated Web Worker. The work is chunked
//! (`modes` per variant, then `solve` over frequency ranges) so the worker
//! can report progress and a cancel lands between chunks.

use horn_fem::{Problem, Variant};
use wasm_bindgen::prelude::*;

fn err(e: impl std::fmt::Display) -> JsValue {
    JsValue::from_str(&e.to_string())
}

#[wasm_bindgen]
pub struct Fem {
    problem: Problem,
    current: Option<(usize, Variant)>,
    results: Vec<(String, serde_json::Value)>,
}

/// `{errors, structure}` for a `{design, structure}` or design JSON.
#[wasm_bindgen]
pub fn check(json: &str) -> Result<String, JsValue> {
    let v: serde_json::Value = serde_json::from_str(json).map_err(err)?;
    let (errors, structure) = horn_fem::check(&v);
    Ok(serde_json::json!({ "errors": errors, "structure": structure }).to_string())
}

#[wasm_bindgen]
pub fn materials() -> String {
    horn_fem::materials_json().to_string()
}

#[wasm_bindgen]
impl Fem {
    /// Validates the input and solves the lumped circuit sweep.
    #[wasm_bindgen(constructor)]
    pub fn new(json: &str) -> Result<Fem, JsValue> {
        let v: serde_json::Value = serde_json::from_str(json).map_err(err)?;
        Ok(Fem { problem: Problem::new(&v).map_err(err)?, current: None, results: vec![] })
    }

    /// Structural DOFs (before supports), for the browser budget.
    pub fn dofs(&self) -> usize {
        horn_fem::dof_estimate(&self.problem.settings)
    }

    /// Variant labels, JSON array (e.g. `["braced","unbraced"]`).
    pub fn stages(&self) -> String {
        serde_json::to_string(&self.problem.stages.iter().map(|s| &s.0).collect::<Vec<_>>()).unwrap()
    }

    pub fn frequencies(&self) -> Vec<f64> {
        self.problem.freqs().to_vec()
    }

    /// Build variant `stage` and compute its modes (the slow step).
    pub fn modes(&mut self, stage: usize) -> Result<usize, JsValue> {
        if stage >= self.problem.stages.len() {
            return Err(err("no such stage"));
        }
        let v = self.problem.prepare(stage).map_err(err)?;
        let n = v.mode_frequencies.len();
        self.current = Some((stage, v));
        Ok(n)
    }

    /// Solve the current variant up to frequency index `until` (exclusive).
    pub fn solve(&mut self, until: usize) -> Result<usize, JsValue> {
        let (_, v) = self.current.as_mut().ok_or_else(|| err("call modes() first"))?;
        self.problem.solve(v, until).map_err(err)?;
        Ok(v.done())
    }

    /// Store the current variant's result.
    pub fn finish_stage(&mut self) -> Result<(), JsValue> {
        let (stage, v) = self.current.take().ok_or_else(|| err("call modes() first"))?;
        if v.done() < self.problem.freqs().len() {
            return Err(err("variant sweep is incomplete"));
        }
        if self.problem.settings.radiation {
            return Err(err("wall radiation requires the local horn-bem backend"));
        }
        self.results.push((self.problem.stages[stage].0.clone(), self.problem.variant_result(&v)));
        Ok(())
    }

    /// The analysis JSON (same shape as `horn-cli box vibration`).
    pub fn finish(&mut self) -> String {
        self.problem.output(std::mem::take(&mut self.results)).to_string()
    }
}
