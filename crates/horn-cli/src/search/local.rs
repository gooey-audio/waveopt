//! Coordinate search in the unit cube (port of `common.coordinate_search`).

use super::sample::Rng;

/// The outcome of one step.
pub enum Outcome {
    /// Invalid design: costs no solve.
    Rejected,
    /// The solve failed: costs no solve either.
    Failed,
    /// Objective (lower is better).
    Value(f64),
}

pub struct SearchResult {
    /// Index (the `evaluate` call) of the best step, None if nothing beat the start.
    pub best: Option<usize>,
    pub best_unit: Vec<f64>,
    pub best_objective: f64,
    /// `evaluate` calls.
    pub attempts: usize,
    pub solves: usize,
    pub rejected: usize,
}

/// Each pass visits the knobs in random order and tries one step up and
/// one down (random order) from the current point, clamped to [0, 1]; the
/// first step that improves the objective by more than 1e-4 is taken and
/// the pass moves on. Steps start at `step` (fraction of each range) and
/// halve after a pass without improvement. Ends after `budget` solves,
/// `8 · budget` attempts, or when every step is below `min_step`.
/// `evaluate(index, unit, knob, signed_step)`.
pub fn coordinate_search(
    start: &[f64],
    start_objective: f64,
    budget: usize,
    step: f64,
    min_step: f64,
    rng: &mut Rng,
    mut evaluate: impl FnMut(usize, &[f64], usize, f64) -> Outcome,
) -> SearchResult {
    let n = start.len();
    let (mut cur, mut cur_obj) = (start.to_vec(), start_objective);
    let mut best = None;
    let mut steps = vec![step; n];
    let (mut solves, mut attempts, mut rejected) = (0, 0, 0);
    while n > 0 && solves < budget && attempts < 8 * budget && steps.iter().cloned().fold(0.0, f64::max) >= min_step {
        let mut improved = false;
        let mut order: Vec<usize> = (0..n).collect();
        rng.shuffle(&mut order);
        'knobs: for j in order {
            if solves >= budget {
                break;
            }
            let signs = if rng.f64() < 0.5 { [1.0, -1.0] } else { [-1.0, 1.0] };
            for sign in signs {
                if solves >= budget {
                    break 'knobs;
                }
                let mut u = cur.clone();
                u[j] = (u[j] + sign * steps[j]).clamp(0.0, 1.0);
                if u[j] == cur[j] {
                    continue;
                }
                let index = attempts;
                attempts += 1;
                let out = evaluate(index, &u, j, sign * steps[j]);
                let objective = match out {
                    Outcome::Rejected => {
                        rejected += 1;
                        None
                    }
                    Outcome::Failed => None,
                    Outcome::Value(v) => {
                        solves += 1;
                        Some(v)
                    }
                };
                if let Some(v) = objective {
                    if v < cur_obj - 1e-4 {
                        cur = u;
                        cur_obj = v;
                        best = Some(index);
                        improved = true;
                        continue 'knobs;
                    }
                }
            }
        }
        if !improved {
            steps.iter_mut().for_each(|s| *s *= 0.5);
        }
    }
    SearchResult { best, best_unit: cur, best_objective: cur_obj, attempts, solves, rejected }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn converges_on_a_quadratic() {
        let f = |u: &[f64]| (u[0] - 0.3).powi(2) + 2.0 * (u[1] - 0.7).powi(2);
        let start = [0.9, 0.1];
        let r = coordinate_search(&start, f(&start), 60, 0.12, 0.005, &mut Rng::new(3), |_, u, _, _| Outcome::Value(f(u)));
        assert!(r.best.is_some());
        assert!((r.best_unit[0] - 0.3).abs() < 0.03 && (r.best_unit[1] - 0.7).abs() < 0.03, "{:?}", r.best_unit);
        assert!(r.solves <= 60);
        let r = coordinate_search(&start, f(&start), 5, 0.12, 0.005, &mut Rng::new(4), |_, u, _, _| Outcome::Value(f(u) + 1.0));
        assert_eq!(r.solves, 5, "the budget is a hard cap");
    }

    #[test]
    fn rejected_steps_cost_no_solve() {
        // Up is invalid, down is worse: every pass tries both and halves.
        let start = [0.5];
        let r = coordinate_search(&start, 0.0, 3, 0.12, 0.001, &mut Rng::new(1), |_, u, _, _| if u[0] > 0.5 { Outcome::Rejected } else { Outcome::Value(0.5 - u[0]) });
        assert_eq!(r.solves, 3);
        // One rejection per pass, except that the last pass may stop at the budget first.
        assert!((2..=3).contains(&r.rejected), "{}", r.rejected);
        assert_eq!(r.attempts, r.solves + r.rejected);
        assert!(r.best.is_none() && r.best_unit == start);
    }
}
