//! Analytical checks (ports of the Python `test_vibroacoustics` limits)
//! plus checks of the new orthotropic, energy and field outputs.

use std::f64::consts::PI;

use horn_fem::assembly::{Assembly, Csr};
use horn_fem::cabinet::section;
use horn_fem::cavity::{coupled_response, Coefficients};
use horn_fem::circuit::coefficients;
use horn_fem::eigen::{dense, lowest_modes};
use horn_fem::panel::Panel;
use horn_fem::settings::{Material, Support};
use horn_geometry::enclosure::presets;
use horn_lem::circuit::Network;
use horn_lem::Load;
use num_complex::Complex64;
use serde_json::json;

fn plate_modes(m: &Material, grain: u32, a: f64, b: f64, t: f64, n: usize, count: usize) -> Vec<f64> {
    let p = Panel::new("plate", [0.0; 3], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], a, b, n, vec![], section(m, t, grain));
    let asm = Assembly::new(vec![p], 1, Support::SimplySupported, 0.0);
    let (free, map) = asm.free_map();
    let k = Csr::from_triplets(&asm.k, free.len(), &map, |_| true);
    let mm = Csr::from_triplets(&asm.m, free.len(), &map, |_| true);
    lowest_modes(&k, &mm, count).unwrap().values.iter().map(|l| l.sqrt() / (2.0 * PI)).collect()
}

#[test]
fn simply_supported_plate_converges_to_thin_plate_theory() {
    let m = Material::default();
    let (a, b, t): (f64, f64, f64) = (0.4, 0.3, 0.005);
    let d = m.young_pa * t.powi(3) / (12.0 * (1.0 - m.poisson * m.poisson));
    let exact = PI / 2.0 * (d / (m.density_kg_m3 * t)).sqrt() * (1.0 / (a * a) + 1.0 / (b * b));
    let errs: Vec<f64> = [6, 10, 16].iter().map(|&n| (plate_modes(&m, 0, a, b, t, n, 5)[0] / exact - 1.0).abs()).collect();
    assert!(errs[2] < errs[1] && errs[1] < errs[0], "{errs:?}");
    assert!(errs[2] < 0.01);
}

#[test]
fn orthotropic_plate_matches_navier_solution_and_grain_rotates_it() {
    let m = Material::preset("baltic_birch").unwrap();
    let o = m.orthotropic.unwrap();
    let (a, b, t): (f64, f64, f64) = (0.4, 0.3, 0.005);
    let nu21 = m.poisson * o.e2_pa / m.young_pa;
    let den = 1.0 - m.poisson * nu21;
    let k = t.powi(3) / 12.0 / den;
    let (d11, d22, d12, d66) = (k * m.young_pa, k * o.e2_pa, k * m.poisson * o.e2_pa, t.powi(3) / 12.0 * o.g12_pa);
    // Navier: ω² ρt = π⁴ [D11 (m/a)⁴ + 2(D12 + 2D66)(m/a)²(n/b)² + D22 (n/b)⁴].
    let f = |d11: f64, d22: f64| {
        let (x, y) = (1.0 / a, 1.0 / b);
        (PI.powi(4) * (d11 * x.powi(4) + 2.0 * (d12 + 2.0 * d66) * x * x * y * y + d22 * y.powi(4)) / (m.density_kg_m3 * t)).sqrt() / (2.0 * PI)
    };
    let f0 = plate_modes(&m, 0, a, b, t, 16, 4)[0];
    let f90 = plate_modes(&m, 90, a, b, t, 16, 4)[0];
    assert!((f0 / f(d11, d22) - 1.0).abs() < 0.01, "{f0} vs {}", f(d11, d22));
    assert!((f90 / f(d22, d11) - 1.0).abs() < 0.01, "{f90} vs {}", f(d22, d11));
}

#[test]
fn lanczos_matches_dense_on_a_cabinet() {
    let d = presets::closed_10l();
    let s = horn_fem::Settings::from_value(Some(&json!({"divisions": 6}))).unwrap();
    let model = horn_fem::cabinet::build(&d, &s).unwrap();
    let (free, map) = model.asm.free_map();
    let k = Csr::from_triplets(&model.asm.k, free.len(), &map, |_| true);
    let m = Csr::from_triplets(&model.asm.m, free.len(), &map, |_| true);
    assert!(free.len() > horn_fem::eigen::DENSE_LIMIT);
    let a = lowest_modes(&k, &m, 24).unwrap();
    let b = dense(&k, &m, a.values.len()).unwrap();
    for (x, y) in a.values.iter().zip(&b.values) {
        assert!((x / y - 1.0).abs() < 1e-9);
    }
}

#[test]
fn coupled_rigid_uniform_limit_matches_the_lumped_circuit() {
    for d in [presets::vented_20l(), presets::closed_10l(), presets::pr_sub()] {
        let lem = horn_lem::solve(&d, Load::Lumped).unwrap();
        let (net, _) = Network::new(&d, Load::Lumped).unwrap();
        for i in [0, 50, 100, 199] {
            let c = coefficients(&lem, i, d.sim.voltage).unwrap();
            let w = 2.0 * PI * lem.freqs[i];
            let (_, p, flow) = coupled_response(w, &[], &[vec![]], &[], &[0.0], &[vec![1.0; 3]], &c, 0.04, lem.coupling.as_ref().unwrap().box_model.vb_eff, &[], &[]);
            let pt = net.solve_at(lem.freqs[i]);
            assert!((p[0] / pt.pb - 1.0).norm() < 1e-10);
            assert!((flow[0] / pt.ud - 1.0).norm() < 1e-10);
            assert!((flow[1] + flow[2] - (pt.up + pt.ul)).norm() <= 1e-10 * pt.up.norm().max(1e-15));
        }
    }
}

#[test]
fn compliant_piston_on_an_air_spring() {
    let (w, compliance, stiffness, area) = (10.0, 1e-6, 1e5, 0.1);
    let zero = Complex64::new(0.0, 0.0);
    let c = Coefficients { zc: 1.0 / Complex64::new(0.0, w * compliance), admittance: [zero; 3], free_flow: zero, f0: Complex64::new(1.0, 0.0), reaction: zero };
    let (q, ..) = coupled_response(w, &[Complex64::new(stiffness, 0.0)], &[vec![area]], &[1.0], &[0.0], &[vec![1.0; 3]], &c, 0.04, 0.01, &[], &[]);
    assert!((q[0].re - 1.0 / (stiffness + area * area / compliance)).abs() < 1e-15);
}

#[test]
fn full_run_outputs_are_consistent() {
    let mut d = serde_json::to_value(presets::vented_20l()).unwrap();
    d["structure"] = json!({"divisions": 8, "modes": 24, "n_freqs": 12, "f_max": 600,
        "braces": [{"axis": "x", "u": 0.45, "v": 0.5}], "shelves": [{"axis": "z", "position": 0.3}],
        "panels": {"rear": {"thickness_mm": 12, "material": {"preset": "hdf"}}}});
    let out = horn_fem::run(&d, |_| Ok(())).unwrap();
    for (_, v) in out["variants"].as_object().unwrap() {
        let n = v["frequencies_hz"].as_array().unwrap().len();
        for i in 0..n {
            let s: f64 = v["panels"].as_array().unwrap().iter().chain(v["shelves"].as_array().unwrap()).map(|p| p["energy_fraction"][i].as_f64().unwrap()).sum();
            assert!((s - 1.0).abs() < 1e-9);
        }
        let field = &v["field"];
        let nodes = field["nodes"].as_u64().unwrap() as usize;
        assert_eq!(field["v_db"].as_str().unwrap().len(), (n * nodes * 2).div_ceil(3) * 4);
        assert!(field["max_db"].as_f64().unwrap() > field["min_db"].as_f64().unwrap());
    }
    assert!(out["variants"]["braced"]["brace_mass_kg"].as_f64().unwrap() > 0.0);
    assert_eq!(out["variants"]["braced"]["thickness_mm"]["rear"], 12.0);
}

#[test]
fn n_driver_designs_are_rejected_until_the_n_driver_lift() {
    let mut d = serde_json::to_value(presets::vented_20l()).unwrap();
    d["structure"] = json!({"divisions": 6, "modes": 12, "n_freqs": 8});
    assert!(horn_fem::check(&d).0.is_empty(), "{:?}", horn_fem::check(&d).0);
    let mut second = d["drivers"][0].clone();
    second["y"] = json!(-60.0);
    d["drivers"].as_array_mut().unwrap().push(second);
    let (errs, _) = horn_fem::check(&d);
    assert!(errs.iter().any(|e| e.contains("supports one driver")), "{errs:?}");
    let e = horn_fem::run(&d, |_| Ok(())).unwrap_err();
    assert!(e.contains("supports one driver"), "{e}");
}
