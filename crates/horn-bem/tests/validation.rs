//! Validation against analytic solutions. Run with
//! `cargo test -p horn-bem --release -- --nocapture` to see the error tables.

use horn_bem::testing::*;
use horn_bem::*;
use std::collections::HashMap;
use std::f64::consts::PI;

const A: f64 = 0.1;
const RHO: f64 = 1.21;
const C0: f64 = 343.0;

fn freq_for_ka(ka: f64) -> f64 {
    ka * C0 / (2.0 * PI * A)
}

fn unit_velocity(tag: u32) -> HashMap<u32, Complex64> {
    HashMap::from([(tag, Complex64::new(1.0, 0.0))])
}

/// Directions (unit vectors) for far-field checks.
fn directions() -> Vec<[f64; 3]> {
    let mut d = vec![
        [0.0, 0.0, 1.0],
        [0.0, 0.0, -1.0],
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [-0.6, 0.0, 0.8],
    ];
    let s = 1.0 / 3f64.sqrt();
    d.push([s, -s, s]);
    d.push([-s, -s, -s]);
    d
}

fn points_at(r: f64, dirs: &[[f64; 3]]) -> Vec<[f64; 3]> {
    dirs.iter()
        .map(|d| [d[0] * r, d[1] * r, d[2] * r])
        .collect()
}

#[test]
fn pulsating_sphere_field_impedance_and_burton_miller() {
    let mesh = icosphere(A, 10, 1); // 2000 triangles
    let dirs = directions();
    let r_obs = 2.0;
    // Far points at r = 2 m, then near-field points down to 2 mm (≈ 0.17 h)
    // from the surface.
    let near_r = [0.102, 0.11, 0.15];
    let mut obs = points_at(r_obs, &dirs);
    for r in near_r {
        obs.extend(points_at(r, &dirs[..3]));
    }
    let n_far = dirs.len();
    let problem = Problem {
        mesh: mesh.clone(),
        velocities: unit_velocity(1),
        element_velocities: None,
        observation_points: obs.clone(),
    };
    let prep = PreparedProblem::new(problem.clone(), SolveOptions::default()).unwrap();
    let prep_cbie = PreparedProblem::new(
        problem,
        SolveOptions {
            burton_miller: false,
            ..Default::default()
        },
    )
    .unwrap();
    eprintln!(
        "\npulsating sphere a=0.1 m, {} triangles, |p| at r=2 m vs analytic",
        prep.num_unknowns()
    );
    eprintln!("   ka     max dB err  max phase err   Z err(%)  ReZ err(%)  near-field dB err  [CBIE-only dB err]");
    let kas = [0.1, 0.5, 1.0, 2.0, PI, 4.0, 5.0];
    for &ka in &kas {
        let f = freq_for_ka(ka);
        let res = solve_frequency(&prep, f).unwrap();
        let k = res.wavenumber;
        let exact = pulsating_sphere_pressure(A, r_obs, k, RHO, C0, Complex64::new(1.0, 0.0));
        let mut max_db: f64 = 0.0;
        let mut max_ph: f64 = 0.0;
        for p in &res.pressure_at_points[..n_far] {
            assert!(p.re.is_finite() && p.im.is_finite());
            max_db = max_db.max(db_ratio(*p, exact).abs());
            max_ph = max_ph.max(phase_diff_deg(*p, exact).abs());
        }
        let mut near_db: f64 = 0.0;
        for (p, x) in res.pressure_at_points[n_far..].iter().zip(&obs[n_far..]) {
            let r = (x[0] * x[0] + x[1] * x[1] + x[2] * x[2]).sqrt();
            let ex = pulsating_sphere_pressure(A, r, k, RHO, C0, Complex64::new(1.0, 0.0));
            near_db = near_db.max(db_ratio(*p, ex).abs());
            max_ph = max_ph.max(phase_diff_deg(*p, ex).abs());
        }
        let z = res.impedance_by_tag[&1];
        let z_exact = pulsating_sphere_impedance(A, k, RHO, C0);
        let z_err = (z - z_exact).norm() / z_exact.norm() * 100.0;
        let r_err = (z.re - z_exact.re).abs() / z_exact.re * 100.0;
        let cbie = if (ka - PI).abs() < 1e-9 || ka == 2.0 {
            let rc = solve_frequency(&prep_cbie, f).unwrap();
            let e = rc.pressure_at_points[..n_far]
                .iter()
                .map(|p| db_ratio(*p, exact).abs())
                .fold(0.0, f64::max);
            format!("{e:.3}")
        } else {
            String::new()
        };
        eprintln!(
            "{ka:7.4} {max_db:10.4} {max_ph:12.3} {z_err:10.3} {r_err:10.3} {near_db:14.4}       {cbie}"
        );
        assert!(max_db < 0.3, "ka={ka}: dB error {max_db}");
        assert!(near_db < 0.3, "ka={ka}: near-field dB error {near_db}");
        assert!(max_ph < 3.0, "ka={ka}: phase error {max_ph}");
        assert!(z_err < 2.0, "ka={ka}: impedance error {z_err}%");
        assert!(r_err < 2.0, "ka={ka}: radiation resistance error {r_err}%");
        assert!(z.re > 0.0, "radiation resistance must be positive");
    }
}

#[test]
fn oscillating_sphere_dipole() {
    let mesh = icosphere(A, 10, 1);
    // v_n = U cos θ = U n_z with U = 1 m/s, evaluated as the element average
    // of n_z (exact for flat elements).
    let prep0 = PreparedProblem::new(
        Problem {
            mesh: mesh.clone(),
            ..Default::default()
        },
        SolveOptions::default(),
    )
    .unwrap();
    let vn: Vec<Complex64> = prep0
        .normals()
        .iter()
        .map(|n| Complex64::new(n[2], 0.0))
        .collect();
    let r_obs = 2.0;
    let thetas: Vec<f64> = (0..=12).map(|i| i as f64 * PI / 12.0).collect();
    let pts: Vec<[f64; 3]> = thetas
        .iter()
        .map(|t| {
            [
                r_obs * t.sin() * 0.6,
                r_obs * t.sin() * 0.8,
                r_obs * t.cos(),
            ]
        })
        .collect();
    let prep = PreparedProblem::new(
        Problem {
            mesh,
            velocities: unit_velocity(1),
            element_velocities: Some(vn),
            observation_points: pts,
        },
        SolveOptions {
            compute_surface_pressure: true,
            ..Default::default()
        },
    )
    .unwrap();
    eprintln!(
        "\noscillating sphere (dipole), {} triangles",
        prep.num_unknowns()
    );
    eprintln!("   ka   max dB err (|cosθ|>0.25)  max phase err  null depth (dB)  Fz/U err(%)");
    for &ka in &[0.2, 1.0, 2.0, PI, 4.4934, 5.0] {
        let res = solve_frequency(&prep, freq_for_ka(ka)).unwrap();
        let k = res.wavenumber;
        let mut max_db: f64 = 0.0;
        let mut max_ph: f64 = 0.0;
        let on_axis = res.pressure_at_points[0].norm();
        let mut null = 0.0;
        for (t, p) in thetas.iter().zip(&res.pressure_at_points) {
            let ex = oscillating_sphere_pressure(
                A,
                r_obs,
                t.cos(),
                k,
                RHO,
                C0,
                Complex64::new(1.0, 0.0),
            );
            if t.cos().abs() > 0.25 {
                max_db = max_db.max(db_ratio(*p, ex).abs());
                max_ph = max_ph.max(phase_diff_deg(*p, ex).abs());
            }
            if (t - PI / 2.0).abs() < 1e-9 {
                null = 20.0 * (p.norm() / on_axis).log10();
            }
        }
        // Mechanical impedance Fz/U = ∫ p n_z dS.
        let sp = res.surface_pressure.as_ref().unwrap();
        let fz: Complex64 = sp
            .iter()
            .zip(prep.normals())
            .zip(prep.areas())
            .map(|((p, n), a)| p * n[2] * a)
            .sum();
        let z_ex = oscillating_sphere_impedance(A, k, RHO, C0);
        let z_err = (fz - z_ex).norm() / z_ex.norm() * 100.0;
        eprintln!("{ka:6.3} {max_db:16.4} {max_ph:18.3} {null:14.1} {z_err:12.3}");
        assert!(max_db < 0.3, "ka={ka} dB {max_db}");
        assert!(max_ph < 3.0, "ka={ka} phase {max_ph}");
        assert!(null < -30.0, "ka={ka}: dipole null only {null} dB");
        assert!(z_err < 2.0, "ka={ka}: Fz/U error {z_err}%");
    }
}

#[test]
fn symmetry_modes_agree_on_sphere() {
    let full = octasphere(A, 16, 1); // 2048 triangles
    let pts = points_at(1.5, &directions());
    let mut results = Vec::new();
    for sym in [Symmetry::Off, Symmetry::X, Symmetry::XY] {
        let mesh = restrict_to_symmetry(&full, sym);
        let prep = PreparedProblem::new(
            Problem {
                mesh,
                velocities: unit_velocity(1),
                element_velocities: None,
                observation_points: pts.clone(),
            },
            SolveOptions {
                symmetry: sym,
                ..Default::default()
            },
        )
        .unwrap();
        let r = solve_frequency(&prep, freq_for_ka(2.5)).unwrap();
        eprintln!(
            "symmetry {sym:?}: N = {:5}, assembly {:.3}s, LU {:.3}s",
            r.num_unknowns, r.timings.assembly_s, r.timings.lu_s
        );
        results.push(r);
    }
    let k = results[0].wavenumber;
    let exact = pulsating_sphere_pressure(A, 1.5, k, RHO, C0, Complex64::new(1.0, 0.0));
    let mut max_sym: f64 = 0.0;
    for r in &results[1..] {
        for (p, p0) in r
            .pressure_at_points
            .iter()
            .zip(&results[0].pressure_at_points)
        {
            max_sym = max_sym.max(db_ratio(*p, *p0).abs());
            assert!(phase_diff_deg(*p, *p0).abs() < 0.5);
        }
        let z = r.impedance_by_tag[&1];
        let z0 = results[0].impedance_by_tag[&1];
        assert!((z - z0).norm() / z0.norm() < 1e-3);
    }
    let max_exact = results[0]
        .pressure_at_points
        .iter()
        .map(|p| db_ratio(*p, exact).abs())
        .fold(0.0, f64::max);
    eprintln!("symmetry: max |Off − X/XY| = {max_sym:.2e} dB, Off vs analytic {max_exact:.3} dB");
    assert!(max_sym < 0.1, "symmetry mismatch {max_sym} dB");
    assert!(max_exact < 0.3);
}

#[test]
fn interior_point_source_reproduced() {
    // Neumann data = normal derivative of an interior monopole; the exterior
    // solution must equal the monopole field.
    let full = octasphere(A, 16, 1);
    let pts: Vec<[f64; 3]> = points_at(0.5, &directions())
        .into_iter()
        .chain([[0.0, 0.0, 0.15], [0.12, 0.05, -0.02]])
        .collect();
    eprintln!("\ninterior monopole reproduction");
    eprintln!(" symmetry  source position        ka    max dB err  max phase err");
    let cases = [
        (Symmetry::Off, [0.03, -0.02, 0.04]),
        (Symmetry::X, [0.0, 0.03, -0.02]),
        (Symmetry::XY, [0.0, 0.0, 0.03]),
    ];
    for (sym, x0) in cases {
        let mesh = restrict_to_symmetry(&full, sym);
        let prep = PreparedProblem::new(
            Problem {
                mesh,
                velocities: HashMap::new(),
                element_velocities: None,
                observation_points: pts.clone(),
            },
            SolveOptions {
                symmetry: sym,
                ..Default::default()
            },
        )
        .unwrap();
        for &ka in &[0.3, PI, 4.5] {
            let f = freq_for_ka(ka);
            let omega = 2.0 * PI * f;
            let k = omega / C0;
            // Element-averaged ∂p/∂n (4x4 collapsed Gauss rule per element).
            let rule = horn_bem::quadrature::tri_rule_collapsed(4);
            let m = prep.mesh();
            let vn: Vec<Complex64> = m
                .triangles
                .iter()
                .zip(prep.normals())
                .map(|(t, n)| {
                    let v = t.map(|i| m.vertices[i as usize]);
                    let mut s = Complex64::new(0.0, 0.0);
                    for (b, w) in rule.bary.iter().zip(&rule.w) {
                        let y = [0, 1, 2].map(|d| b[0] * v[0][d] + b[1] * v[1][d] + b[2] * v[2][d]);
                        s += monopole_normal_derivative(y, *n, x0, k) * *w;
                    }
                    // v_n = (∂p/∂n) / (-iωρ)
                    s / Complex64::new(0.0, -omega * RHO)
                })
                .collect();
            let res = solve_frequency_with_velocities(&prep, f, &vn).unwrap();
            let mut max_db: f64 = 0.0;
            let mut max_ph: f64 = 0.0;
            for (x, p) in pts.iter().zip(&res.pressure_at_points) {
                let mut ex = monopole(*x, x0, k);
                // Image sources for the symmetric problems.
                for refl in match sym {
                    Symmetry::Off => vec![],
                    Symmetry::X => vec![[-1.0, 1.0, 1.0]],
                    Symmetry::XY => vec![[-1.0, 1.0, 1.0], [1.0, -1.0, 1.0], [-1.0, -1.0, 1.0]],
                } {
                    let xi = [x0[0] * refl[0], x0[1] * refl[1], x0[2] * refl[2]];
                    if xi != x0 {
                        ex += monopole(*x, xi, k);
                    }
                }
                max_db = max_db.max(db_ratio(*p, ex).abs());
                max_ph = max_ph.max(phase_diff_deg(*p, ex).abs());
            }
            eprintln!(" {sym:?}  {x0:?}  {ka:6.3} {max_db:10.4} {max_ph:12.3}");
            assert!(max_db < 0.3, "{sym:?} ka={ka}: {max_db} dB");
            assert!(max_ph < 3.0, "{sym:?} ka={ka}: {max_ph} deg");
        }
    }
}

/// Thin plates (acoustic lens slabs) next to a source body: the Neumann
/// data of an interior monopole on every element, plate included, must
/// reproduce the monopole outside both bodies. The plate's faces are only
/// `t` apart with elements up to 6t wide, so this exercises the
/// near-singular quadrature across the slab against an exact answer.
#[test]
fn thin_slab_beside_interior_source() {
    let sphere = octasphere(A, 10, 1);
    eprintln!("\nthin slab beside an interior monopole");
    eprintln!(" symmetry  t (mm)  h (mm)   ka    max dB err  max phase err");
    // Off the x = 0 plane, so the half model has a distinct image source.
    let x0 = [0.02, 0.01, 0.02];
    for sym in [Symmetry::Off, Symmetry::X] {
        for &t in &[0.0015f64, 0.003, 0.0045] {
            let h = (6.0 * t).min(0.012);
            // 10 mm above the sphere, 120 × 90 mm, thin along z.
            let slab = thin_slab([0.0, 0.0, A + 0.01 + 0.5 * t], [0.12, 0.09, t], h, 31);
            let mesh = restrict_to_symmetry(&merge(&sphere, &slab), sym);
            let pts: Vec<[f64; 3]> = points_at(0.6, &directions())
                .into_iter()
                .chain([[0.0, 0.0, A + 0.05], [0.03, -0.02, A + 0.03], [0.07, 0.0, A + 0.012]])
                .collect();
            let prep = PreparedProblem::new(
                Problem { mesh, velocities: HashMap::new(), element_velocities: None, observation_points: pts.clone() },
                SolveOptions { symmetry: sym, ..Default::default() },
            )
            .unwrap();
            for &ka in &[0.5, 3.0] {
                let f = freq_for_ka(ka);
                let omega = 2.0 * PI * f;
                let k = omega / C0;
                let rule = horn_bem::quadrature::tri_rule_collapsed(4);
                let m = prep.mesh();
                let vn: Vec<Complex64> = m
                    .triangles
                    .iter()
                    .zip(prep.normals())
                    .map(|(tri, n)| {
                        let v = tri.map(|i| m.vertices[i as usize]);
                        let mut s = Complex64::new(0.0, 0.0);
                        for (b, w) in rule.bary.iter().zip(&rule.w) {
                            let y = [0, 1, 2].map(|d| b[0] * v[0][d] + b[1] * v[1][d] + b[2] * v[2][d]);
                            // The half model mirrors the data: the exact field is
                            // the source plus its image.
                            s += monopole_normal_derivative(y, *n, x0, k) * *w;
                            if sym == Symmetry::X {
                                s += monopole_normal_derivative(y, *n, [-x0[0], x0[1], x0[2]], k) * *w;
                            }
                        }
                        s / Complex64::new(0.0, -omega * RHO)
                    })
                    .collect();
                let res = solve_frequency_with_velocities(&prep, f, &vn).unwrap();
                let (mut max_db, mut max_ph) = (0.0f64, 0.0f64);
                for (x, p) in pts.iter().zip(&res.pressure_at_points) {
                    let mut ex = monopole(*x, x0, k);
                    if sym == Symmetry::X {
                        ex += monopole(*x, [-x0[0], x0[1], x0[2]], k);
                    }
                    max_db = max_db.max(db_ratio(*p, ex).abs());
                    max_ph = max_ph.max(phase_diff_deg(*p, ex).abs());
                }
                eprintln!(" {sym:?}  {:6.1} {:7.1} {ka:6.2} {max_db:10.4} {max_ph:12.3}", t * 1e3, h * 1e3);
                assert!(max_db < 0.3, "{sym:?} t={t} ka={ka}: {max_db} dB");
                assert!(max_ph < 3.0, "{sym:?} t={t} ka={ka}: {max_ph} deg");
            }
        }
    }
}

#[test]
fn recessed_cylinder_symmetry_and_sanity() {
    let full = recessed_cylinder(0.1, 0.2, 0.05, 0.03, 32, 0.012);
    let mut pts: Vec<[f64; 3]> = (0..=6)
        .map(|i| {
            let t = i as f64 * PI / 6.0;
            [1.0 * t.sin() * 0.8, 1.0 * t.sin() * 0.6, 1.0 * t.cos()]
        })
        .collect();
    pts.push([0.0, 0.0, 50.0]);
    pts.push([30.0, 0.0, -40.0]);
    let freqs = [5.0, 500.0, 1500.0, 3000.0];
    let mut all = Vec::new();
    for sym in [Symmetry::Off, Symmetry::X, Symmetry::XY] {
        let mesh = restrict_to_symmetry(&full, sym);
        let prep = PreparedProblem::new(
            Problem {
                mesh,
                velocities: unit_velocity(2),
                element_velocities: None,
                observation_points: pts.clone(),
            },
            SolveOptions {
                symmetry: sym,
                ..Default::default()
            },
        )
        .unwrap();
        let res = solve_sweep(&prep, &freqs, |r| {
            assert!(r
                .pressure_at_points
                .iter()
                .all(|p| p.re.is_finite() && p.im.is_finite()));
            assert!(r
                .impedance_by_tag
                .values()
                .all(|z| z.re.is_finite() && z.im.is_finite()));
        })
        .unwrap();
        eprintln!("recessed cylinder {sym:?}: N = {}", prep.num_unknowns());
        all.push(res);
    }
    let mut max_sym: f64 = 0.0;
    for res in &all[1..] {
        for (r, r0) in res.iter().zip(&all[0]) {
            for (p, p0) in r.pressure_at_points.iter().zip(&r0.pressure_at_points) {
                max_sym = max_sym.max(db_ratio(*p, *p0).abs());
            }
            let z = r.impedance_by_tag[&2];
            let z0 = r0.impedance_by_tag[&2];
            assert!((z - z0).norm() / z0.norm() < 1e-3);
        }
    }
    // Low-frequency limit (5 Hz, kL ≈ 0.02): compact monopole with volume
    // velocity Q = v π r_d².
    let r50 = &all[0][0];
    let q = PI * 0.05 * 0.05;
    let omega = 2.0 * PI * 5.0;
    let lf_err = r50.pressure_at_points[7..]
        .iter()
        .zip(&pts[7..])
        .map(|(p, x)| {
            let r = (x[0] * x[0] + x[1] * x[1] + x[2] * x[2]).sqrt();
            let p_mono = omega * RHO * q / (4.0 * PI * r);
            20.0 * (p.norm() / p_mono).log10()
        })
        .fold(0.0f64, |a, b| a.max(b.abs()));
    for (f, r) in freqs.iter().zip(&all[0]) {
        let z = r.impedance_by_tag[&2];
        eprintln!(
            "  f={f:6} Hz  Z_disc = {:.4e} {:+.4e}i  |p(axis,1m)| = {:.4e} Pa  P = {:.3e} W",
            z.re,
            z.im,
            r.pressure_at_points[0].norm(),
            r.radiated_power
        );
        assert!(z.re > 0.0);
        assert!(r.radiated_power > 0.0);
    }
    eprintln!("recessed cylinder: max |Off − X/XY| = {max_sym:.2e} dB; 5 Hz vs compact monopole {lf_err:.3} dB");
    assert!(max_sym < 0.1);
    assert!(lf_err < 0.1);
}

#[test]
fn f32_precision_matches_f64() {
    let mesh = icosphere(A, 8, 1);
    let pts = points_at(2.0, &directions());
    let mk = |precision| {
        PreparedProblem::new(
            Problem {
                mesh: mesh.clone(),
                velocities: unit_velocity(1),
                element_velocities: None,
                observation_points: pts.clone(),
            },
            SolveOptions {
                precision,
                ..Default::default()
            },
        )
        .unwrap()
    };
    let f = freq_for_ka(2.0);
    let r64 = solve_frequency(&mk(Precision::F64), f).unwrap();
    let r32 = solve_frequency(&mk(Precision::F32), f).unwrap();
    let max = r64
        .pressure_at_points
        .iter()
        .zip(&r32.pressure_at_points)
        .map(|(a, b)| (a - b).norm() / a.norm())
        .fold(0.0, f64::max);
    eprintln!("f32 vs f64 max relative difference: {max:.2e}");
    assert!(max < 1e-4);
}

#[test]
fn burton_miller_suppresses_fictitious_resonance_on_cylinder() {
    // The recessed cylinder (XY-reduced) has a fictitious CBIE resonance near
    // 1650 Hz for this mesh. Scan across it: the Burton–Miller result must be
    // smooth (small second difference) while the plain CBIE spikes.
    let full = recessed_cylinder(0.1, 0.2, 0.05, 0.03, 32, 0.012);
    let mesh = restrict_to_symmetry(&full, Symmetry::XY);
    let mk = |bm: bool| {
        PreparedProblem::new(
            Problem {
                mesh: mesh.clone(),
                velocities: unit_velocity(2),
                element_velocities: None,
                observation_points: vec![[0.0, 0.0, 2.0]],
            },
            SolveOptions {
                symmetry: Symmetry::XY,
                burton_miller: bm,
                ..Default::default()
            },
        )
        .unwrap()
    };
    let (bm, cbie) = (mk(true), mk(false));
    let freqs: Vec<f64> = (0..=40).map(|i| 1600.0 + 2.5 * i as f64).collect();
    let zb: Vec<Complex64> = solve_sweep(&bm, &freqs, |_| {})
        .unwrap()
        .iter()
        .map(|r| r.impedance_by_tag[&2])
        .collect();
    let zc: Vec<Complex64> = solve_sweep(&cbie, &freqs, |_| {})
        .unwrap()
        .iter()
        .map(|r| r.impedance_by_tag[&2])
        .collect();
    let second_diff = |z: &[Complex64]| {
        (1..z.len() - 1)
            .map(|i| (z[i - 1] - 2.0 * z[i] + z[i + 1]).norm() / z[i].norm())
            .fold(0.0, f64::max)
    };
    let (sb, sc) = (second_diff(&zb), second_diff(&zc));
    let max_dev = zb
        .iter()
        .zip(&zc)
        .map(|(b, c)| (b - c).norm() / b.norm())
        .fold(0.0, f64::max);
    eprintln!(
        "fictitious-frequency scan 1600–1700 Hz: max 2nd difference BM {:.2e}, CBIE {:.2e}; max |Z_cbie − Z_bm|/|Z| = {:.1}%",
        sb,
        sc,
        max_dev * 100.0
    );
    assert!(sb < 1e-3, "Burton–Miller impedance not smooth: {sb}");
    assert!(sc > 10.0 * sb, "expected a CBIE resonance in the scan");
}

/// Animation requests append slice points and request the existing constant
/// element pressure. Neither option may change the microphone solution.
#[test]
fn animation_slice_complex_pressure_and_outgoing_phase() {
    let mesh = icosphere(A, 6, 1);
    let microphones = vec![[0.0, 0.0, 2.0], [2.0, 0.0, 0.0]];
    let base_problem = Problem {
        mesh,
        velocities: unit_velocity(1),
        element_velocities: None,
        observation_points: microphones.clone(),
    };
    let base = PreparedProblem::new(base_problem.clone(), SolveOptions::default()).unwrap();
    let mut field_problem = base_problem;
    // Horizontal and vertical slices, including a radial pair to check travel.
    let mut slices = vec![[0.0, 0.0, 0.3], [0.0, 0.0, 0.32]];
    for axis in [0, 1] {
        for transverse in [-0.2, 0.0, 0.2] {
            for z in [0.2, 0.4] {
                let mut point = [0.0, 0.0, z];
                point[axis] = transverse;
                slices.push(point);
            }
        }
    }
    field_problem.observation_points.extend(slices.clone());
    let prepared = PreparedProblem::new(
        field_problem,
        SolveOptions {
            compute_surface_pressure: true,
            ..Default::default()
        },
    )
    .unwrap();
    for f in [400.0, 1000.0] {
        let ordinary = solve_frequency(&base, f).unwrap();
        let field = solve_frequency(&prepared, f).unwrap();
        assert_eq!(
            field.surface_pressure.as_ref().unwrap().len(),
            prepared.num_unknowns()
        );
        for (a, b) in ordinary
            .pressure_at_points
            .iter()
            .zip(&field.pressure_at_points)
        {
            assert!(
                (*a - *b).norm() < 1e-10,
                "visualization changed microphones"
            );
        }
        for (x, p) in slices
            .iter()
            .zip(&field.pressure_at_points[microphones.len()..])
        {
            let r = x.iter().map(|v| v * v).sum::<f64>().sqrt();
            let exact = pulsating_sphere_pressure(
                A,
                r,
                field.wavenumber,
                RHO,
                C0,
                Complex64::new(1.0, 0.0),
            );
            assert!(
                (*p - exact).norm() / exact.norm() < 0.04,
                "complex slice pressure differs from analytic sphere"
            );
        }
        let p0 = field.pressure_at_points[microphones.len()];
        let p1 = field.pressure_at_points[microphones.len() + 1];
        let phase_step = field.wavenumber * 0.02;
        // With exp(+iωt), an outgoing wave loses spatial phase. Advancing
        // time by k Δr makes the next, more distant point reach the crest.
        assert!(((p1 / p0).arg() + phase_step).abs() < 0.02);
        let crest_phase = -p0.arg();
        let at_crest = (p1 * Complex64::from_polar(1.0, crest_phase + phase_step)).re / p1.norm();
        assert!(at_crest > 0.999);
    }
}
