//! Regression and speed test on a real studio mesh: the quick-tier
//! "Round OS 90°" waveguide (528 triangles, XY symmetry, coarse enclosure
//! elements up to kh ≈ 22 at 16 kHz), 16 frequencies 400 Hz – 16 kHz,
//! 146 field points on H/V arcs at 2 m, f32 — exactly what the studio's
//! quick tier sends to the CLI (`tests/data/round_os90_quick.json`,
//! produced by `horn-cli wg bem "preset:Round OS 90°" --tier quick` and
//! `rust_bem.py`).
//!
//! Checks
//! * results stay within 0.3 dB (all 146 points × 16 frequencies) and 1 %
//!   in throat impedance of the reference output recorded before the
//!   speed-up (`tests/data/round_os90_quick_reference.json`);
//! * the sweep takes less than `LIMIT_S_PER_FREQ` per frequency (release
//!   builds only; set `HORN_BEM_SKIP_PERF=1` to skip on slow machines).
//!   Before the speed-up it took 1.8 s per frequency on the 6-CPU VM.

use horn_bem::*;
use serde_json::Value;
use std::time::Instant;

const LIMIT_S_PER_FREQ: f64 = 0.5;

#[test]
fn round_os90_quick_tier_regression_and_speed() {
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/data/");
    let input: Value = serde_json::from_str(
        &std::fs::read_to_string(format!("{dir}round_os90_quick.json")).unwrap(),
    )
    .unwrap();
    let reference: Value = serde_json::from_str(
        &std::fs::read_to_string(format!("{dir}round_os90_quick_reference.json")).unwrap(),
    )
    .unwrap();
    let problem: Problem = serde_json::from_value(input.clone()).unwrap();
    let options: SolveOptions = serde_json::from_value(input["options"].clone()).unwrap();
    let freqs: Vec<f64> = serde_json::from_value(input["frequencies"].clone()).unwrap();
    assert_eq!(options.symmetry, Symmetry::XY);

    let t0 = Instant::now();
    let prep = PreparedProblem::new(problem, options).unwrap();
    let results = solve_sweep(&prep, &freqs, |_| {}).unwrap();
    let elapsed = t0.elapsed().as_secs_f64();
    let per_freq = elapsed / freqs.len() as f64;

    let refs = reference["results"].as_array().unwrap();
    let before: f64 = refs
        .iter()
        .map(|r| r["total_s_before"].as_f64().unwrap())
        .sum();
    let mut max_db: f64 = 0.0;
    let mut max_z: f64 = 0.0;
    for (r, rf) in results.iter().zip(refs) {
        assert_eq!(r.frequency_hz, rf["frequency_hz"].as_f64().unwrap());
        let pr: Vec<[f64; 2]> = serde_json::from_value(rf["pressure_at_points"].clone()).unwrap();
        for (p, q) in r.pressure_at_points.iter().zip(&pr) {
            let q = Complex64::new(q[0], q[1]);
            max_db = max_db.max((20.0 * (p.norm() / q.norm()).log10()).abs());
        }
        let zr: [f64; 2] = serde_json::from_value(rf["impedance_tag2"].clone()).unwrap();
        let zr = Complex64::new(zr[0], zr[1]);
        max_z = max_z.max((r.impedance_by_tag[&2] - zr).norm() / zr.norm());
    }
    eprintln!(
        "Round OS 90° quick: N = {}, {} freqs in {elapsed:.2} s ({per_freq:.3} s/freq; before: {before:.1} s); \
         max |ΔL| vs reference {max_db:.2e} dB, max |ΔZ|/|Z| {max_z:.2e}",
        prep.num_unknowns(),
        freqs.len()
    );
    assert!(max_db < 0.3, "pressure deviates {max_db} dB from reference");
    assert!(max_z < 0.01, "impedance deviates {max_z} from reference");
    if !cfg!(debug_assertions) && std::env::var_os("HORN_BEM_SKIP_PERF").is_none() {
        assert!(
            per_freq < LIMIT_S_PER_FREQ,
            "too slow: {per_freq:.3} s per frequency (limit {LIMIT_S_PER_FREQ})"
        );
    }
}
