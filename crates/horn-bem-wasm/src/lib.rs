//! horn-bem-wasm: the native Rust BEM solver for the browser. Kept apart
//! from horn-wasm so the modeller page does not download the solver; the
//! studio runs it in Web Workers (one `Solver` per worker, sequential LU).

use horn_bem::io::JsonInput;
use horn_bem::{solve_frequency, PreparedProblem};
use wasm_bindgen::prelude::*;

fn err(e: impl std::fmt::Display) -> JsValue {
    JsValue::from_str(&e.to_string())
}

/// A prepared problem: frequency-independent geometry built once, then
/// solved one frequency per call so the caller can report progress and
/// cancel between frequencies.
#[wasm_bindgen]
pub struct Solver {
    prep: PreparedProblem,
}

#[wasm_bindgen]
impl Solver {
    /// `problem_json` uses the `horn-bem` CLI schema; `frequencies` is ignored.
    #[wasm_bindgen(constructor)]
    pub fn new(problem_json: &str) -> Result<Solver, JsValue> {
        let input: JsonInput = serde_json::from_str(problem_json)
            .map_err(|e| err(format!("invalid JSON input: {e}")))?;
        if input.element_velocities_by_frequency.is_some() {
            return Err(err("frequency-dependent element velocities require the native horn-bem CLI"));
        }
        let (problem, _frequencies, options) = input.into_parts();
        Ok(Solver {
            prep: PreparedProblem::new(problem, options).map_err(err)?,
        })
    }

    #[wasm_bindgen(getter)]
    pub fn unknowns(&self) -> usize {
        self.prep.num_unknowns()
    }

    /// One frequency; the JSON object the CLI prints per line.
    pub fn solve(&self, f_hz: f64) -> Result<String, JsValue> {
        let r = solve_frequency(&self.prep, f_hz).map_err(err)?;
        serde_json::to_string(&r).map_err(err)
    }
}
