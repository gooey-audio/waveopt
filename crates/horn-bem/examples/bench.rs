//! Timing benchmark: `cargo run -p horn-bem --release --example bench [-- f32]`.
//!
//! Prints per-frequency timings (assembly, RHS, LU, solve, field) for
//! N ≈ 1k, 2k, 4k unknowns on two bodies:
//! * `sphere`: pulsating icosphere (every element driven — worst case RHS),
//! * `horn-like`: recessed cylinder with only the cavity disc driven.

use horn_bem::testing::*;
use horn_bem::*;
use std::collections::HashMap;

fn run(name: &str, mesh: BemMesh, tag: u32, precision: Precision, freq: f64) {
    let pts: Vec<[f64; 3]> = (0..100)
        .map(|i| {
            let t = i as f64 / 99.0 * std::f64::consts::PI;
            [2.0 * t.sin(), 0.0, 2.0 * t.cos()]
        })
        .collect();
    let prep = PreparedProblem::new(
        Problem {
            mesh,
            velocities: HashMap::from([(tag, Complex64::new(1.0, 0.0))]),
            element_velocities: None,
            observation_points: pts,
        },
        SolveOptions {
            precision,
            ..Default::default()
        },
    )
    .unwrap();
    // Warm-up (thread pool, page faults), then report the best of 3 runs
    // (the machine is shared; best-of filters out interference).
    let _ = solve_frequency(&prep, freq).unwrap();
    let mut best: Option<Timings> = None;
    for _ in 0..3 {
        let r = solve_frequency(&prep, freq).unwrap();
        if best.is_none_or(|b| r.timings.total_s < b.total_s) {
            best = Some(r.timings);
        }
    }
    let t = best.unwrap();
    println!(
        "| {name:10} | {:5} | {:?} | {:6.3} | {:8.3} | {:6.3} | {:6.3} | {:6.3} | {:6.3} | {:6.3} |",
        prep.num_unknowns(),
        precision,
        prep.setup_seconds(),
        t.assembly_s,
        t.rhs_s,
        t.lu_s,
        t.solve_s,
        t.field_s,
        t.total_s
    );
}

fn main() {
    let precisions: Vec<Precision> = if std::env::args().any(|a| a == "f32") {
        vec![Precision::F32]
    } else if std::env::args().any(|a| a == "both") {
        vec![Precision::F64, Precision::F32]
    } else {
        vec![Precision::F64]
    };
    println!("threads: {}", rayon::current_num_threads());
    println!(
        "| body       |     N | prec | setup  | assembly |   rhs  |   LU   | solve  | field  | total  |"
    );
    println!(
        "|------------|-------|------|--------|----------|--------|--------|--------|--------|--------|"
    );
    for &prec in &precisions {
        for &n in &[7usize, 10, 14] {
            run("sphere", icosphere(0.1, n, 1), 1, prec, 1000.0);
        }
        for &(nt, h) in &[(28usize, 0.0125), (40, 0.0088), (56, 0.0063)] {
            run(
                "horn-like",
                recessed_cylinder(0.1, 0.2, 0.05, 0.03, nt, h),
                2,
                prec,
                1000.0,
            );
        }
    }
}
