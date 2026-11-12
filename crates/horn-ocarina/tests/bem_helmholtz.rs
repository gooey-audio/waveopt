//! The exterior BEM finds Helmholtz resonances: an axisymmetric resonator
//! against the classical formula, and a generated ocarina against the
//! lumped model. Resonance = zero of Im(1/Z) at a driven patch inside.

use horn_bem::testing::{restrict_to_symmetry, revolve_profile};
use horn_bem::{io::JsonInput, solve_frequency, PreparedProblem, Problem, SolveOptions, Symmetry};
use horn_geometry::ocarina::presets;
use horn_mesh::ocarina_mesh::{bem_problem, OcarinaSizing};
use horn_ocarina::model::cents;
use horn_ocarina::resonance::{fit, Sample};

fn resonance(prep: &PreparedProblem, guess: f64) -> f64 {
    let sample = |f: f64| {
        let r = solve_frequency(prep, f).unwrap();
        let z = r.impedance_by_tag[&2];
        Sample { f, re: z.re, im: z.im }
    };
    let mut s: Vec<Sample> = [0.85, 0.95, 1.05, 1.15].iter().map(|k| sample(k * guess)).collect();
    let mut r = fit(&s).unwrap();
    for _ in 0..3 {
        if r.bracketed {
            break;
        }
        s.push(sample(r.f0));
        s.push(sample(1.05 * r.f0));
        r = fit(&s).unwrap();
    }
    assert!(r.bracketed, "no resonance near {guess} Hz");
    s.extend([0.995, 1.005].iter().map(|k| sample(k * r.f0)));
    fit(&s).unwrap().f0
}

/// Cylindrical cavity (radius R, height H) under a plate of thickness L
/// with a central neck of radius a, walls w; floor driven. Lengths in m.
fn resonator(r_cav: f64, h: f64, l: f64, a: f64, w: f64, el: f64) -> PreparedProblem {
    let rw = r_cav + w;
    let profile = [(0.0, -w), (rw, -w), (rw, h + l), (a, h + l), (a, h), (r_cav, h), (r_cav, 0.0), (0.0, 0.0)];
    let tags = [1, 1, 1, 1, 1, 1, 2];
    let mesh = restrict_to_symmetry(&revolve_profile(&profile, &tags, 64, el), Symmetry::XY);
    let problem = Problem { mesh, velocities: [(2, horn_bem::Complex64::new(1.0, 0.0))].into(), element_velocities: None, observation_points: vec![] };
    let options = SolveOptions { symmetry: Symmetry::XY, sound_speed: 343.0, ..SolveOptions::default() };
    PreparedProblem::new(problem, options).unwrap()
}

#[test]
fn axisymmetric_resonator_matches_ingard() {
    let (r_cav, h, l, a, w) = (0.025, 0.040, 0.004, 0.004, 0.003);
    let v = std::f64::consts::PI * r_cav * r_cav * h;
    let s = std::f64::consts::PI * a * a;
    // Ingard: inner end correction 0.85a(1 − 1.25 a/R), outer flanged 0.85a.
    let l_eff = l + 0.85 * a * (1.0 - 1.25 * a / r_cav) + 0.85 * a;
    let f_formula = 343.0 / (2.0 * std::f64::consts::PI) * (s / (v * l_eff)).sqrt();
    let coarse = resonance(&resonator(r_cav, h, l, a, w, 0.002), f_formula);
    let fine = resonance(&resonator(r_cav, h, l, a, w, 0.00125), f_formula);
    eprintln!("formula {f_formula:.1} Hz, BEM {coarse:.1} → {fine:.1} Hz");
    // Constant elements converge about linearly: the neck needs fine cells.
    assert!(cents(coarse, fine).abs() < 30.0 && fine > coarse, "mesh convergence {coarse} vs {fine}");
    assert!((fine / f_formula - 1.0).abs() < 0.03, "BEM {fine:.1} vs formula {f_formula:.1}");
}

fn ocarina_resonance(d: &horn_geometry::ocarina::OcarinaDesign, open: &[usize], guess: f64) -> f64 {
    let p = bem_problem(d, open, OcarinaSizing::quick());
    let input: JsonInput = serde_json::from_value(p["problem"].clone()).unwrap();
    let (problem, _, options) = input.into_parts();
    resonance(&PreparedProblem::new(problem, options).unwrap(), guess)
}

/// Slow (a few 2–3k element solves): `cargo test --release -- --ignored`.
#[test]
#[ignore]
fn generated_ocarina_tracks_the_lumped_model() {
    let (d, _) = horn_ocarina::tune(&presets::pendant4()).unwrap();
    let p = horn_ocarina::predict(&d);
    for k in [0, 7] {
        let note = &p.notes[k];
        let f = ocarina_resonance(&d, &note.open, note.hz);
        let err = cents(f, note.hz);
        eprintln!("{}: lumped {:.1} Hz, BEM {:.1} Hz ({err:+.1} c)", note.note, note.hz, f);
        assert!(err.abs() < 80.0);
    }
}
