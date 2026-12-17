//! Experimental, f32-only benchmark support, not a production solver API.
//!
//! Arrays contain complex32 values: matrices are contiguous row-major `(B,N,N)`
//! and vectors are contiguous `(B,N)`. The C wrapper documents pointer ownership.
//! `parallel` selects concurrent frequencies versus parallel work within each
//! frequency; omission uses the production scheduling rule. Reference always
//! uses `solve_sweep` (including its memory guard). Create forces f32 and surface
//! pressure output, and accepts the CLI's optional, unused `frequencies` field.

use super::*;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

const MAX_N: usize = 16_384;
const MAX_BATCH: usize = 4096;
const MAX_ARRAY_BYTES: usize = 8 * 1024 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    mesh: BemMesh,
    #[serde(default)]
    velocities: HashMap<u32, C>,
    #[serde(default)]
    element_velocities: Option<Vec<C>>,
    #[serde(default)]
    observation_points: Vec<V3>,
    #[serde(default)]
    options: SolveOptions,
    #[serde(default, rename = "frequencies")]
    _frequencies: Vec<f64>,
}

pub fn create(text: &str) -> Result<PreparedProblem, String> {
    let mut input: Input = serde_json::from_str(text).map_err(|e| e.to_string())?;
    if input.mesh.triangles.is_empty() || input.mesh.triangles.len() > MAX_N {
        return Err(format!("triangle count must be in 1..={MAX_N}"));
    }
    input.options.precision = Precision::F32;
    input.options.compute_surface_pressure = true;
    PreparedProblem::new(
        Problem {
            mesh: input.mesh,
            velocities: input.velocities,
            element_velocities: input.element_velocities,
            observation_points: input.observation_points,
        },
        input.options,
    )
    .map_err(|e| e.to_string())
}

#[derive(Clone, Copy, Debug, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Action {
    Assemble,
    Reference,
    Evaluate,
    Lu,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub action: Action,
    pub frequencies: Vec<f64>,
    pub parallel: Option<bool>,
}

impl Request {
    /// Required complex element counts, not float counts. Unused arrays need
    /// zero elements. The raw C ABI cannot detect an undersized allocation.
    pub fn lengths(&self, prep: &PreparedProblem) -> Result<[usize; 3], String> {
        let n = prep.num_unknowns();
        let b = self.frequencies.len();
        if n == 0 || n > MAX_N || b == 0 || b > MAX_BATCH {
            return Err(format!("need 1 <= N <= {MAX_N} and 1 <= B <= {MAX_BATCH}"));
        }
        for &f in &self.frequencies {
            let omega = 2.0 * std::f64::consts::PI * f;
            let k = omega / prep.options.sound_speed;
            if !(f.is_finite()
                && f > 0.0
                && k.is_finite()
                && k > 0.0
                && (omega * prep.options.density).is_finite())
            {
                return Err(format!(
                    "invalid frequency {f} Hz or non-finite derived frequency"
                ));
            }
        }
        let vector = b.checked_mul(n).ok_or("vector length overflow")?;
        let matrix = vector.checked_mul(n).ok_or("matrix length overflow")?;
        let lengths = match self.action {
            Action::Assemble => [matrix, vector, 0],
            Action::Lu => [matrix, vector, vector],
            Action::Evaluate => [0, 0, vector],
            Action::Reference => [0, 0, 0],
        };
        for len in lengths {
            let bytes = len
                .checked_mul(std::mem::size_of::<Complex32>())
                .ok_or("array byte length overflow")?;
            if bytes > MAX_ARRAY_BYTES || bytes > isize::MAX as usize {
                return Err("array exceeds the 8 GiB benchmark capacity limit".into());
            }
        }
        Ok(lengths)
    }
}

fn finite(values: &[Complex32], name: &str) -> Result<(), String> {
    if values
        .iter()
        .any(|z| !z.re.is_finite() || !z.im.is_finite())
    {
        Err(format!("{name} contains non-finite complex32 values"))
    } else {
        Ok(())
    }
}

fn finite_result(r: &FrequencyResult) -> Result<(), String> {
    if !r.wavenumber.is_finite()
        || !r.radiated_power.is_finite()
        || r.pressure_at_points
            .iter()
            .chain(r.force_by_tag.values())
            .chain(r.impedance_by_tag.values())
            .chain(r.surface_pressure.iter().flatten())
            .any(|z| !z.re.is_finite() || !z.im.is_finite())
    {
        return Err(format!("non-finite result at {} Hz", r.frequency_hz));
    }
    Ok(())
}

#[derive(Default, Serialize)]
struct AssemblyTiming {
    quadrature_s: f64,
    assembly_s: f64,
    rhs_s: f64,
    layout_copy_s: f64,
}

/// Execute one benchmark operation. Exact slice lengths are checked. Matrices
/// and RHS are unchanged by LU; evaluate reads pressures without modifying them.
/// `total_s` is wall time (before JSON serialization). Assembly stage values are
/// summed worker times, with individual values in `timings`; LU `lu_s` and
/// `layout_copy_s` are separate wall times for batched phases. LU `lu_s` includes
/// factorization and substitution; `factor_sum_s`/`solve_sum_s` are worker sums.
pub fn run(
    prep: &PreparedProblem,
    request: &Request,
    matrices: &mut [Complex32],
    rhs: &mut [Complex32],
    pressures: &mut [Complex32],
) -> Result<Value, String> {
    let start = Instant::now();
    let expected = request.lengths(prep)?;
    let actual = [matrices.len(), rhs.len(), pressures.len()];
    if actual != expected {
        return Err(format!(
            "array lengths (matrices, rhs, pressures) {actual:?}, expected {expected:?} complex values"
        ));
    }
    let n = prep.num_unknowns();
    let batch = request.frequencies.len();
    let parallel = request
        .parallel
        .unwrap_or_else(|| parallel_sweep(prep, batch));
    let mut output = match request.action {
        Action::Assemble => {
            let assemble = |((a_out, b_out), &f): ((&mut [Complex32], &mut [Complex32]), &f64)| {
                let data =
                    frequency_setup(prep, f, &prep.element_velocity).map_err(|e| e.to_string())?;
                let t = Instant::now();
                let a = assemble_matrix::<Complex32>(prep, data.k, data.alpha, &data.osc);
                let assembly_s = t.elapsed().as_secs_f64();
                let t = Instant::now();
                let b = assemble_rhs(prep, data.k, data.alpha, &data.q, &data.osc);
                let rhs_s = t.elapsed().as_secs_f64();
                let t = Instant::now();
                // Production assembly is column-major; numpy/torch expect rows.
                for i in 0..n {
                    for j in 0..n {
                        a_out[i * n + j] = a[j * n + i];
                    }
                    b_out[i] = Complex32::from_c64(b[i]);
                }
                let layout_copy_s = t.elapsed().as_secs_f64();
                finite(a_out, "assembled matrix")?;
                finite(b_out, "assembled RHS")?;
                Ok::<_, String>(AssemblyTiming {
                    quadrature_s: data.osc_s,
                    assembly_s,
                    rhs_s,
                    layout_copy_s,
                })
            };
            let timings: Vec<AssemblyTiming> = if parallel {
                matrices
                    .par_chunks_mut(n * n)
                    .zip(rhs.par_chunks_mut(n))
                    .zip(request.frequencies.par_iter())
                    .map(assemble)
                    .collect::<Result<_, _>>()?
            } else {
                matrices
                    .chunks_mut(n * n)
                    .zip(rhs.chunks_mut(n))
                    .zip(&request.frequencies)
                    .map(assemble)
                    .collect::<Result<_, _>>()?
            };
            json!({
                "quadrature_s": timings.iter().map(|t| t.quadrature_s).sum::<f64>(),
                "assembly_s": timings.iter().map(|t| t.assembly_s).sum::<f64>(),
                "rhs_s": timings.iter().map(|t| t.rhs_s).sum::<f64>(),
                "layout_copy_s": timings.iter().map(|t| t.layout_copy_s).sum::<f64>(),
                "timings": timings,
                "stage_timing_kind": "summed_worker_seconds",
            })
        }
        Action::Lu => {
            finite(matrices, "matrices")?;
            finite(rhs, "rhs")?;
            let t = Instant::now();
            let copy = |i: usize| {
                let input = &matrices[i * n * n..(i + 1) * n * n];
                let mut a = vec![Complex32::new(0.0, 0.0); n * n];
                for j in 0..n {
                    for row in 0..n {
                        a[j * n + row] = input[row * n + j];
                    }
                }
                (a, rhs[i * n..(i + 1) * n].to_vec())
            };
            let mut systems: Vec<_> = if parallel {
                (0..batch).into_par_iter().map(copy).collect()
            } else {
                (0..batch).map(copy).collect()
            };
            let mut layout_copy_s = t.elapsed().as_secs_f64();
            let t = Instant::now();
            let lu_par = if parallel {
                faer::Par::Seq
            } else {
                faer::Par::rayon(0)
            };
            let solve =
                |(a, b): &mut (Vec<Complex32>, Vec<Complex32>)| lu_solve_in_place(a, n, b, lu_par);
            let timings: Vec<_> = if parallel {
                systems.par_iter_mut().map(solve).collect()
            } else {
                systems.iter_mut().map(solve).collect()
            };
            let lu_s = t.elapsed().as_secs_f64();
            for (_, b) in &systems {
                finite(b, "solved pressures (possibly singular system)")?;
            }
            let t = Instant::now();
            for (out, (_, b)) in pressures.chunks_mut(n).zip(&systems) {
                out.copy_from_slice(b);
            }
            layout_copy_s += t.elapsed().as_secs_f64();
            json!({
                "lu_s": lu_s,
                "layout_copy_s": layout_copy_s,
                "factor_sum_s": timings.iter().map(|t| t.0).sum::<f64>(),
                "solve_sum_s": timings.iter().map(|t| t.1).sum::<f64>(),
                "stage_timing_kind": "wall_seconds",
            })
        }
        Action::Evaluate => {
            finite(pressures, "pressures")?;
            let evaluate = |(&f, p): (&f64, &[Complex32])| {
                let t = Instant::now();
                let data =
                    frequency_setup(prep, f, &prep.element_velocity).map_err(|e| e.to_string())?;
                let p = p.iter().map(|z| z.to_c64()).collect();
                let r = postprocess(
                    prep,
                    f,
                    &prep.element_velocity,
                    &data,
                    p,
                    Timings::default(),
                    t,
                )
                .map_err(|e| e.to_string())?;
                finite_result(&r)?;
                Ok::<_, String>(r)
            };
            let results: Vec<_> = if parallel {
                request
                    .frequencies
                    .par_iter()
                    .zip(pressures.par_chunks(n))
                    .map(evaluate)
                    .collect::<Result<_, _>>()?
            } else {
                request
                    .frequencies
                    .iter()
                    .zip(pressures.chunks(n))
                    .map(evaluate)
                    .collect::<Result<_, _>>()?
            };
            json!({"results": results})
        }
        Action::Reference => {
            // A scheduling override must still go through production solve_sweep.
            let mut overridden;
            let reference = if let Some(parallel) = request.parallel {
                overridden = prep.clone();
                overridden.options.parallel_frequencies_max_n =
                    if parallel { usize::MAX } else { 0 };
                &overridden
            } else {
                prep
            };
            let results =
                solve_sweep(reference, &request.frequencies, |_| {}).map_err(|e| e.to_string())?;
            for r in &results {
                finite_result(r)?;
            }
            json!({"results": results, "parallel": parallel_sweep(reference, batch)})
        }
    };
    output["n"] = json!(n);
    output["batch"] = json!(batch);
    if output.get("parallel").is_none() {
        output["parallel"] = json!(parallel);
    }
    output["setup_s"] = json!(prep.setup_s);
    output["total_s"] = json!(start.elapsed().as_secs_f64());
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn problem() -> PreparedProblem {
        let mut mesh = crate::testing::icosphere(0.1, 1, 1);
        // Break symmetry so a transpose error cannot pass the solve comparison.
        for p in &mut mesh.vertices {
            p[0] *= 1.4;
        }
        let velocities: Vec<_> = (0..mesh.triangles.len())
            .map(|i| C::new(1.0 + i as f64 * 0.03, i as f64 * 0.01))
            .collect();
        create(
            &json!({
                "mesh": mesh, "velocities": {"1": [1.0, 0.0]},
                "element_velocities": velocities,
                "observation_points": [[0.0, 0.0, 2.0], [2.0, 0.0, 0.0]],
            })
            .to_string(),
        )
        .unwrap()
    }

    #[test]
    fn assembled_lu_and_external_postprocess_match_production() {
        let prep = problem();
        let n = prep.num_unknowns();
        for parallel in [false, true] {
            let mut request = Request {
                action: Action::Assemble,
                frequencies: vec![100.0, 1500.0],
                parallel: Some(parallel),
            };
            let mut a = vec![Complex32::default(); 2 * n * n];
            let mut b = vec![Complex32::default(); 2 * n];
            let mut p = b.clone();
            run(&prep, &request, &mut a, &mut b, &mut []).unwrap();
            let original_a = a.clone();
            let original_b = b.clone();
            request.action = Action::Lu;
            run(&prep, &request, &mut a, &mut b, &mut p).unwrap();
            assert_eq!(a, original_a);
            assert_eq!(b, original_b);
            for batch in 0..2 {
                for row in 0..n {
                    let product: Complex32 = (0..n)
                        .map(|col| a[batch * n * n + row * n + col] * p[batch * n + col])
                        .sum();
                    assert!((product - b[batch * n + row]).norm() < 1e-3);
                }
            }
            request.action = Action::Evaluate;
            let external = run(&prep, &request, &mut [], &mut [], &mut p).unwrap();
            request.action = Action::Reference;
            let reference = run(&prep, &request, &mut [], &mut [], &mut []).unwrap();
            let external: Vec<FrequencyResult> =
                serde_json::from_value(external["results"].clone()).unwrap();
            let reference: Vec<FrequencyResult> =
                serde_json::from_value(reference["results"].clone()).unwrap();
            for (mut external, mut reference) in external.into_iter().zip(reference) {
                external.timings = Timings::default();
                reference.timings = Timings::default();
                assert_eq!(
                    serde_json::to_value(external).unwrap(),
                    serde_json::to_value(reference).unwrap()
                );
            }
        }
    }

    #[test]
    fn rejects_bad_frequencies_lengths_and_nonfinite_pressures() {
        let prep = problem();
        let mut request = Request {
            action: Action::Evaluate,
            frequencies: vec![100.0],
            parallel: None,
        };
        assert!(run(&prep, &request, &mut [], &mut [], &mut [])
            .unwrap_err()
            .contains("array lengths"));
        let mut p = vec![Complex32::new(f32::NAN, 0.0); prep.num_unknowns()];
        assert!(run(&prep, &request, &mut [], &mut [], &mut p)
            .unwrap_err()
            .contains("non-finite"));
        for f in [0.0, -1.0, f64::NAN, f64::INFINITY, f64::MAX] {
            request.frequencies = vec![f];
            assert!(request.lengths(&prep).unwrap_err().contains("frequency"));
        }
        request.frequencies.clear();
        assert!(request.lengths(&prep).is_err());
        request.frequencies = vec![100.0; MAX_BATCH + 1];
        assert!(request.lengths(&prep).is_err());
    }
}
