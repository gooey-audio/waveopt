//! Analytical checks (ports of the Python `test_vibroacoustics` limits)
//! plus checks of the new orthotropic, energy and field outputs.

use std::f64::consts::PI;

use horn_fem::assembly::{Assembly, Csr};
use horn_fem::cabinet::section;
use horn_fem::cavity::{coupled_response, Coefficients};
use horn_fem::circuit::{basket_force, coefficients};
use horn_fem::eigen::{dense, lowest_modes};
use horn_fem::panel::Panel;
use horn_fem::settings::{Material, Support};
use horn_geometry::enclosure::design::{PortPosition, Polarity, Wiring};
use horn_geometry::enclosure::{presets, EnclosureDesign};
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
            let c = coefficients(&lem, i, d.sim.voltage, 1).unwrap();
            let w = 2.0 * PI * lem.freqs[i];
            let (_, p, flow) = coupled_response(w, &[], &[vec![]], &[vec![]], &[0.0], &[vec![1.0; 3]], &c, 0.04, lem.coupling.as_ref().unwrap().box_model.vb_eff, &[], &[]);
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
    let c = Coefficients { zc: 1.0 / Complex64::new(0.0, w * compliance), admittance: vec![zero; 3], free_flow: vec![zero], f0: vec![Complex64::new(1.0, 0.0)], reaction: vec![zero] };
    let (q, ..) = coupled_response(w, &[Complex64::new(stiffness, 0.0)], &[vec![area]], &[vec![1.0]], &[0.0], &[vec![1.0; 3]], &c, 0.04, 0.01, &[], &[]);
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

fn structure(d: &EnclosureDesign, st: serde_json::Value) -> serde_json::Value {
    let mut v = serde_json::to_value(d).unwrap();
    v["structure"] = st;
    v
}

fn holes(variant: &serde_json::Value, panel: usize) -> Vec<u64> {
    variant["panels"][panel]["holes"].as_array().unwrap().iter().map(|h| h["tag"].as_u64().unwrap()).collect()
}

fn forces(variant: &serde_json::Value) -> Vec<Vec<Complex64>> {
    variant["basket_force_n"]
        .as_array()
        .unwrap()
        .iter()
        .map(|d| d.as_array().unwrap().iter().map(|z| Complex64::new(z[0].as_f64().unwrap(), z[1].as_f64().unwrap())).collect())
        .collect()
}

/// Twice `vented_20l` in one box: two drivers, two ports of the same size
/// and length, twice the net volume. Every driver then sees exactly the
/// single driver's conditions (leak, absorption and port loss all scale
/// with the volume), so each basket carries the single-driver force.
fn doubled(wiring: Wiring) -> (EnclosureDesign, EnclosureDesign) {
    let one = presets::vented_20l();
    let mut two = one.clone();
    two.cabinet.width = 300.0;
    two.cabinet.height = 640.0;
    two.box_.vb = 2.0 * one.box_.vb;
    two.box_.port.count = 2;
    two.drivers[0].y = 150.0;
    let mut second = two.drivers[0].clone();
    second.y = -60.0;
    two.drivers.push(second);
    two.cabinet.port_y = -240.0;
    two.wiring = wiring;
    if wiring == Wiring::Series {
        two.sim.voltage *= 2.0;
    }
    two.mirror_slot0();
    (one, two)
}

#[test]
fn two_driver_uniform_run_has_two_holes_and_the_single_driver_force() {
    let st = json!({"divisions": 8, "modes": 16, "n_freqs": 8, "f_max": 600, "compare_unbraced": false, "field": false});
    let (one, _) = doubled(Wiring::Parallel);
    let single = horn_fem::run(&structure(&one, st.clone()), |_| Ok(())).unwrap();
    let f1 = forces(&single["variants"]["braced"]);
    assert_eq!(single["version"], 3);
    assert_eq!(f1.len(), 1);
    for wiring in [Wiring::Parallel, Wiring::Series] {
        let (_, two) = doubled(wiring);
        let v = structure(&two, st.clone());
        assert!(horn_fem::check(&v).0.is_empty(), "{:?}", horn_fem::check(&v).0);
        let out = horn_fem::run(&v, |_| Ok(())).unwrap();
        let var = &out["variants"]["braced"];
        // Front panel: two cones (tags 10 and 31) and two ports (20, 21).
        assert_eq!(holes(var, 0), vec![10, 31, 20, 21], "{wiring:?}");
        let f2 = forces(var);
        assert_eq!(f2.len(), 2);
        for (i, f) in f1[0].iter().enumerate() {
            for (k, fk) in f2.iter().enumerate() {
                assert!((fk[i] / f - 1.0).norm() < 1e-9, "{wiring:?} slot {k} at {i}: {} vs {f}", fk[i]);
            }
            // The summed force is twice the single driver's.
            assert!(((f2[0][i] + f2[1][i]) / (2.0 * f) - 1.0).norm() < 1e-9);
        }
        // Same box pressure as the single driver (it is set by the lumped node).
        let p1 = single["variants"]["braced"]["box_pressure_pa"].as_array().unwrap();
        let p2 = var["box_pressure_pa"].as_array().unwrap();
        for (a, b) in p1.iter().zip(p2) {
            assert!((a.as_f64().unwrap() / b.as_f64().unwrap() - 1.0).abs() < 1e-9);
        }
        assert!(var["warnings"].as_array().unwrap().iter().any(|w| w.as_str().unwrap().starts_with("2 drivers")));
    }
}

#[test]
fn single_driver_basket_force_matches_the_lumped_current() {
    // −s·Bl·i + Zs·u from the network equals f0 + R·Ud of the coefficients.
    for mut d in [presets::vented_20l(), presets::closed_10l(), presets::pr_sub()] {
        for (rg, inverted) in [(0.0, false), (0.4, true)] {
            d.sim.rg = rg;
            d.drivers[0].polarity = if inverted { Polarity::Inverted } else { Polarity::Normal };
            let lem = horn_lem::solve(&d, Load::Lumped).unwrap();
            for i in [0, 37, 120, 199] {
                let c = coefficients(&lem, i, d.sim.voltage, 1).unwrap();
                let ud = Complex64::new(lem.ud[i][0], lem.ud[i][1]);
                let legacy = c.f0[0] + c.reaction[0] * ud;
                let exact = basket_force(&lem, i, 0).unwrap();
                assert!((exact - legacy).norm() <= 1e-9 * legacy.norm(), "{} rg {rg}: {exact} vs {legacy}", d.name);
            }
        }
    }
}

#[test]
fn coupled_rigid_limit_with_two_drivers_and_two_ports_matches_the_lumped_circuit() {
    let d = presets::two_woofer_vented();
    assert_eq!((d.drivers.len(), d.box_.port.count), (2, 2));
    let lem = horn_lem::solve(&d, Load::Lumped).unwrap();
    let (net, _) = Network::new(&d, Load::Lumped).unwrap();
    for i in [0, 50, 100, 199] {
        let c = coefficients(&lem, i, d.sim.voltage, 2).unwrap();
        assert_eq!(c.admittance.len(), 5);
        let w = 2.0 * PI * lem.freqs[i];
        let (_, p, flow) = coupled_response(w, &[], &[vec![]], &[vec![], vec![]], &[0.0], &[vec![1.0; 5]], &c, 0.04, lem.coupling.as_ref().unwrap().box_model.vb_eff, &[], &[]);
        let pt = net.solve_at(lem.freqs[i]);
        assert!((p[0] / pt.pb - 1.0).norm() < 1e-10);
        for (f, slot) in flow.iter().zip(&pt.slots) {
            assert!((f / slot.ud - 1.0).norm() < 1e-10);
        }
        assert!((flow[2] - flow[3]).norm() <= 1e-12 * flow[2].norm());
        assert!((flow[2] + flow[3] + flow[4] - (pt.up + pt.ul)).norm() <= 1e-10 * pt.up.norm().max(1e-15));
    }
}

#[test]
fn multi_driver_and_multi_port_designs_build_and_solve() {
    let st = json!({"divisions": 8, "modes": 16, "n_freqs": 8, "f_max": 600, "compare_unbraced": false, "field": false});
    // Two ports with a single driver, front and rear; two passive radiators.
    for (name, rear) in [("vented", false), ("vented", true), ("pr", true)] {
        let mut d = if name == "pr" { presets::pr_sub() } else { presets::vented_20l() };
        if name == "pr" {
            d.box_.pr.count = 2;
            d.cabinet.width = 560.0;
        } else {
            d.box_.port.count = 2;
            d.box_.port.position = if rear { PortPosition::Rear } else { PortPosition::Front };
        }
        d.sync();
        for pressure in ["uniform", "coupled"] {
            let mut s = st.clone();
            s["pressure"] = json!(pressure);
            let v = structure(&d, s);
            assert!(horn_fem::check(&v).0.is_empty(), "{name} {pressure}: {:?}", horn_fem::check(&v).0);
            let out = horn_fem::run(&v, |_| Ok(())).unwrap();
            let var = &out["variants"]["braced"];
            let wall = if rear { 1 } else { 0 };
            let tags = holes(var, wall);
            assert!(tags.ends_with(&[20, 21]), "{name} {pressure}: {tags:?}");
            assert!(var["panel_velocity_rms_mm_s"].as_array().unwrap().iter().all(|x| x.as_f64().unwrap().is_finite()));
        }
    }
    // The two-woofer preset solves in both pressure models.
    for pressure in ["uniform", "coupled"] {
        let mut s = st.clone();
        s["pressure"] = json!(pressure);
        let out = horn_fem::run(&structure(&presets::two_woofer_vented(), s), |_| Ok(())).unwrap();
        assert_eq!(holes(&out["variants"]["braced"], 0), vec![10, 31, 20, 21]);
    }
}

#[test]
fn unsupported_multi_driver_cases_error_clearly() {
    let st = json!({"divisions": 6, "modes": 12, "n_freqs": 8, "pressure": "coupled"});
    let mut d = presets::two_woofer_vented();
    d.sim.rg = 0.3;
    let (errs, _) = horn_fem::check(&structure(&d, st.clone()));
    assert!(errs.iter().any(|e| e.contains("coupled pressure with several drivers")), "{errs:?}");
    let mut d = presets::two_woofer_vented();
    d.wiring = Wiring::Series;
    let (errs, _) = horn_fem::check(&structure(&d, st.clone()));
    assert!(errs.iter().any(|e| e.contains("parallel wiring")), "{errs:?}");
    // Uniform pressure takes series wiring and rg.
    let mut s = st.clone();
    s["pressure"] = json!("uniform");
    assert!(horn_fem::check(&structure(&d, s.clone())).0.is_empty());
    // Extra cavity sources need the coupled model with several drivers.
    s["excitations"] = json!([{"panel": "rear", "y_mm": 60, "radius_mm": 50, "kind": "motor", "cavity_source": true}]);
    let (errs, _) = horn_fem::check(&structure(&presets::two_woofer_vented(), s));
    assert!(errs.iter().any(|e| e.contains("extra cavity sources")), "{errs:?}");
    // Five ports.
    let mut d = presets::vented_20l();
    d.box_.port.count = 5;
    let (errs, _) = horn_fem::check(&structure(&d, json!({"divisions": 6})));
    assert!(errs.iter().any(|e| e.contains("1 to 4 ports")), "{errs:?}");
}
