//! One assembly and LU for several excitations gives the same answers as
//! one solve per excitation (headless enclosure plan, H1).

use horn_bem::testing::{icosphere, pulsating_sphere_pressure};
use horn_bem::*;
use std::collections::HashMap;

fn hemisphere_excitations(prep: &PreparedProblem) -> Vec<Vec<Complex64>> {
    let upper: Vec<Complex64> = prep
        .centroids()
        .iter()
        .map(|c| Complex64::new(if c[2] >= 0.0 { 1.0 } else { 0.0 }, 0.0))
        .collect();
    let lower: Vec<Complex64> = upper.iter().map(|v| Complex64::new(1.0, 0.0) - v).collect();
    vec![upper, lower]
}

fn problem() -> Problem {
    Problem {
        mesh: icosphere(0.1, 6, 1),
        velocities: HashMap::new(),
        element_velocities: None,
        observation_points: vec![[0.0, 0.0, 1.0], [0.7, 0.0, -0.7], [0.0, 1.5, 0.0]],
    }
}

fn rel(a: Complex64, b: Complex64) -> f64 {
    (a - b).norm() / b.norm().max(1e-300)
}

#[test]
fn multi_equals_separate_solves() {
    for (precision, tol) in [(Precision::F64, 1e-10), (Precision::F32, 1e-5)] {
        let opts = SolveOptions { precision, ..SolveOptions::default() };
        let prep = PreparedProblem::new(problem(), opts).unwrap();
        let ex = hemisphere_excitations(&prep);
        for f in [150.0, 900.0] {
            let multi = solve_frequency_multi(&prep, f, &ex).unwrap();
            assert_eq!(multi.len(), 2);
            for (m, e) in multi.iter().zip(&ex) {
                let one = solve_frequency_with_velocities(&prep, f, e).unwrap();
                for (a, b) in m.pressure_at_points.iter().zip(&one.pressure_at_points) {
                    assert!(rel(*a, *b) < tol, "{precision:?} {f} Hz: {a} vs {b}");
                }
                for (tag, fb) in &one.force_by_tag {
                    assert!(rel(m.force_by_tag[tag], *fb) < tol);
                }
                assert!((m.radiated_power - one.radiated_power).abs() <= tol * one.radiated_power.abs());
            }
        }
    }
}

#[test]
fn two_hemispheres_sum_to_a_pulsating_sphere() {
    let prep = PreparedProblem::new(problem(), SolveOptions::default()).unwrap();
    let ex = hemisphere_excitations(&prep);
    let (rho, c) = (prep.options().density, prep.options().sound_speed);
    for f in [100.0, 400.0] {
        let k = 2.0 * std::f64::consts::PI * f / c;
        let r = solve_frequency_multi(&prep, f, &ex).unwrap();
        for (i, x) in prep.observation_points().iter().enumerate() {
            let p = r[0].pressure_at_points[i] + r[1].pressure_at_points[i];
            let dist = (x[0] * x[0] + x[1] * x[1] + x[2] * x[2]).sqrt();
            let want = pulsating_sphere_pressure(0.1, dist, k, rho, c, Complex64::new(1.0, 0.0));
            assert!(testing::db_ratio(p, want).abs() < 0.2, "{f} Hz point {i}: {p} vs {want}");
        }
    }
}

#[test]
fn sweep_multi_delivers_in_order() {
    let prep = PreparedProblem::new(problem(), SolveOptions::default()).unwrap();
    let ex = hemisphere_excitations(&prep);
    let freqs = [80.0, 200.0, 500.0, 1200.0];
    let mut seen = Vec::new();
    let all = solve_sweep_multi(&prep, &freqs, &ex, |r| {
        assert_eq!(r.len(), 2);
        seen.push(r[0].frequency_hz);
    })
    .unwrap();
    assert_eq!(seen, freqs);
    assert_eq!(all.len(), 4);
    let single = solve_frequency_multi(&prep, 500.0, &ex).unwrap();
    assert!(rel(all[2][1].pressure_at_points[0], single[1].pressure_at_points[0]) < 1e-12);
}

#[test]
fn planned_sweep_matches_for_any_concurrency() {
    let prep = PreparedProblem::new(problem(), SolveOptions::default()).unwrap();
    let ex = hemisphere_excitations(&prep);
    let freqs = [80.0, 200.0, 500.0, 1200.0, 1500.0];
    let base = solve_sweep_multi(&prep, &freqs, &ex, |_| {}).unwrap();
    for plan in [SweepPlan { concurrency: 1, lu_threads: 1 }, SweepPlan { concurrency: 3, lu_threads: 1 }, SweepPlan { concurrency: 8, lu_threads: 2 }] {
        let mut seen = Vec::new();
        let r = solve_sweep_multi_planned(&prep, &freqs, &ex, plan, |r| seen.push(r[0].frequency_hz)).unwrap();
        assert_eq!(seen, freqs, "{plan:?}");
        for (a, b) in r.iter().flatten().zip(base.iter().flatten()) {
            assert!(rel(a.pressure_at_points[0], b.pressure_at_points[0]) < 1e-10, "{plan:?}");
        }
    }
    let auto = SweepPlan::auto(&prep, freqs.len(), 1 << 30);
    assert!(auto.concurrency >= 1 && auto.concurrency <= freqs.len());
    assert_eq!(SweepPlan::auto(&prep, 5, 1).concurrency, 1, "no memory: one at a time");
}
