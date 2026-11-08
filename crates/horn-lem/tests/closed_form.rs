//! Lumped model against closed-form results.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::*;
use horn_geometry::enclosure::presets;
use horn_lem::circuit::Network;
use horn_lem::load::{HTable, RadiationTable, ZaTable};
use horn_lem::radiation::{piston_za, r1, x1};
use horn_lem::ts::{lumped_to_ts, ts_to_lumped};
use horn_lem::{solve, Load, C, RHO};

/// Lossless, inductance-free driver in a box.
fn ideal(box_type: BoxType, vb: f64, qts: f64) -> EnclosureDesign {
    let mut d = presets::closed_10l();
    // Qms = 1e4 (nearly lossless suspension); Qes chosen for the target Qts.
    d.drivers[0].driver = Driver { fs: Some(30.0), qes: Some(qts * 1e4 / (1e4 - qts)), qms: Some(1e4), vas: Some(40.0), re: 6.0, le: 0.0, sd: 130.0, xmax: 6.0, pe: 60.0, ..Driver::default() };
    d.box_ = BoxSpec { box_type, vb, fill: Fill::None, qa: 1e12, ql: 0.0, qp: 1e12, fb: None, ..BoxSpec::default() };
    d.sim = SimSpec { f_lo: 2.0, f_hi: 2000.0, n: 800, ..SimSpec::default() };
    d
}

#[test]
fn set_a_b_round_trip() {
    let (fs, qms, qes, vas, re, sd) = (35.7, 4.1, 0.42, 0.0244, 6.4, 0.01247);
    let (cms, mms, rms, bl) = ts_to_lumped(fs, qms, qes, vas, re, sd);
    let (fs2, qms2, qes2, vas2) = lumped_to_ts(bl, mms, cms, rms, re, sd);
    for (a, b) in [(fs, fs2), (qms, qms2), (qes, qes2), (vas, vas2)] {
        assert!(((a - b) / a).abs() < 1e-9, "{a} vs {b}");
    }
}

#[test]
fn set_b_wins_and_reports_discrepancy() {
    let mut d = presets::closed_10l();
    let r = solve(&d, Load::Lumped).unwrap();
    let si = r.driver_si;
    // Same driver given as set B only gives the same response.
    d.drivers[0].driver.bl = Some(si.bl);
    d.drivers[0].driver.mms = Some(si.mms * 1e3);
    d.drivers[0].driver.cms = Some(si.cms * 1e3);
    d.drivers[0].driver.rms = Some(si.rms);
    let r2 = solve(&d, Load::Lumped).unwrap();
    for (a, b) in r.spl.iter().zip(&r2.spl) {
        assert!((a - b).abs() < 1e-9);
    }
    assert!(r2.notes.is_empty(), "{:?}", r2.notes);
    d.drivers[0].driver.bl = Some(si.bl * 1.2);
    let r3 = solve(&d, Load::Lumped).unwrap();
    assert!(r3.notes.iter().any(|n| n.contains("Qes")), "{:?}", r3.notes);
}

#[test]
fn closed_box_matches_second_order_high_pass() {
    let d = ideal(BoxType::Closed, 20.0, 0.4);
    let r = solve(&d, Load::Lumped).unwrap();
    let alpha = 40.0 / 20.0;
    let fc = 30.0 * (1.0f64 + alpha).sqrt();
    let qtc = r.driver_si.qts * (1.0f64 + alpha).sqrt();
    assert!((r.derived.fc.unwrap() - fc).abs() < 1e-9);
    // Impedance peak at Fc.
    let k = (0..r.freqs.len()).max_by(|&a, &b| r.z_mag[a].total_cmp(&r.z_mag[b])).unwrap();
    assert!((r.freqs[k] / fc - 1.0).abs() < 0.01, "peak {} vs {fc}", r.freqs[k]);
    // Passband SPL agrees with η0.
    assert!((r.derived.spl_passband_db - r.derived.sensitivity_db).abs() < 0.1, "{} vs {}", r.derived.spl_passband_db, r.derived.sensitivity_db);
    for (i, &f) in r.freqs.iter().enumerate() {
        let x = f / fc;
        let hp = 20.0 * (x * x / ((1.0 - x * x).powi(2) + (x / qtc).powi(2)).sqrt()).log10();
        let want = r.derived.sensitivity_db + hp;
        assert!((r.spl[i] - want).abs() < 0.05, "{f} Hz: {} vs {want}", r.spl[i]);
        // Group delay of the second-order high-pass.
        let wc = 2.0 * PI * fc;
        let (a, b) = (1.0 - x * x, x / qtc);
        let (da, db) = (-2.0 * x / wc, 1.0 / (qtc * wc));
        let tau = (a * db - b * da) / (a * a + b * b) * 1e3;
        let got = r.group_delay_ms[i];
        assert!((got - tau).abs() <= 0.02 * tau.abs() + 1e-6, "{f} Hz: τ {got} vs {tau}");
    }
}

#[test]
fn closed_box_excursion_asymptote() {
    let d = ideal(BoxType::Closed, 20.0, 0.4);
    let r = solve(&d, Load::Lumped).unwrap();
    let si = r.driver_si;
    let want = 2f64.sqrt() * d.sim.voltage * si.bl * si.cms / (si.re * 3.0) * 1e3;
    assert!((r.excursion_mm[0] / want - 1.0).abs() < 0.01, "{} vs {want}", r.excursion_mm[0]);
}

fn b4() -> EnclosureDesign {
    // B4: Qts = 0.383, α = √2, h = 1 (lossless).
    let mut d = ideal(BoxType::Vented, 40.0 / 2f64.sqrt(), 0.3826);
    d.box_.fb = Some(30.0);
    d.box_.port = Port { count: 1, shape: PortShape::Round { diameter: 70.0 }, length: None, ends: PortEnds::OneFlanged, position: PortPosition::Front };
    d.cabinet.port_y = -100.0;
    d
}

#[test]
fn vented_port_length_round_trip() {
    let d = b4();
    let r = solve(&d, Load::Lumped).unwrap();
    let mut d2 = d.clone();
    d2.box_.fb = None;
    d2.box_.port.length = r.derived.port_length;
    let r2 = solve(&d2, Load::Lumped).unwrap();
    assert!((r2.derived.fb.unwrap() - 30.0).abs() < 1e-9, "{:?}", r2.derived.fb);
}

#[test]
fn vented_impedance_minimum_at_fb() {
    let mut d = b4();
    d.sim = SimSpec { f_lo: 15.0, f_hi: 60.0, n: 3000, ..SimSpec::default() };
    let r = solve(&d, Load::Lumped).unwrap();
    let k = (0..r.freqs.len()).min_by(|&a, &b| r.z_mag[a].total_cmp(&r.z_mag[b])).unwrap();
    assert!((r.freqs[k] / 30.0 - 1.0).abs() < 0.01, "minimum at {}", r.freqs[k]);
    assert!((r.z_mag[k] - 6.0).abs() < 0.05, "|Z| at Fb {}", r.z_mag[k]);
}

#[test]
fn b4_alignment_is_flat_and_fourth_order() {
    let mut d = b4();
    d.sim.n = 1200;
    let r = solve(&d, Load::Lumped).unwrap();
    let pass = r.derived.sensitivity_db;
    let ripple = r.spl.iter().map(|s| s - pass).fold(f64::NEG_INFINITY, f64::max);
    assert!(ripple < 0.2, "ripple {ripple}");
    let at = |f: f64| {
        let k = r.freqs.iter().position(|&x| x >= f).unwrap();
        r.spl[k] + (r.spl[k] - r.spl[k - 1]) * (f.ln() - r.freqs[k].ln()) / (r.freqs[k].ln() - r.freqs[k - 1].ln())
    };
    let slope = at(30.0 / 4.0) - at(30.0 / 8.0);
    assert!((slope - 24.0).abs() < 1.0, "slope {slope} dB/oct");
    // B4 F3 = Fb.
    assert!((r.derived.f3.unwrap() / 30.0 - 1.0).abs() < 0.03, "F3 {:?}", r.derived.f3);
}

#[test]
fn port_cancels_cone_far_below_fb() {
    let d = b4();
    let (net, _) = Network::new(&d, Load::Lumped).unwrap();
    let p = net.solve_at(1.5);
    let ratio = (p.ud + p.up).norm() / p.ud.norm();
    assert!(ratio < 0.01, "|Ud + Up| / |Ud| = {ratio}");
}

#[test]
fn passive_radiator_acoustic_and_mechanical_sets_agree() {
    let d = presets::pr_sub();
    let r = solve(&d, Load::Lumped).unwrap();
    let pr = &d.box_.pr;
    let sp = pr.sp * 1e-4;
    let cap = pr.cmp.unwrap() * 1e-3 * sp * sp;
    let mut d2 = d.clone();
    d2.box_.pr.mmp = None;
    d2.box_.pr.cmp = None;
    d2.box_.pr.fp = r.derived.fp;
    d2.box_.pr.vap = Some(cap * RHO * C * C * 1e3);
    let r2 = solve(&d2, Load::Lumped).unwrap();
    for (a, b) in r.spl.iter().zip(&r2.spl) {
        assert!((a - b).abs() < 1e-6, "{a} vs {b}");
    }
    // The notch sits at the radiator's free resonance.
    let fp = r.derived.fp.unwrap();
    let k = (0..r.freqs.len()).filter(|&i| r.freqs[i] < 2.0 * fp).min_by(|&a, &b| r.spl[a].total_cmp(&r.spl[b])).unwrap();
    assert!(r.freqs[k] < 1.2 * fp, "notch at {} vs Fp {fp}", r.freqs[k]);
}

#[test]
fn piston_small_ka_limits() {
    for ka in [1e-3, 1e-2, 3e-2] {
        assert!((r1(ka) / (ka * ka / 2.0) - 1.0).abs() < 1e-3, "R1({ka}) = {}", r1(ka));
        assert!((x1(ka) / (8.0 * ka / (3.0 * PI)) - 1.0).abs() < 1e-3, "X1({ka}) = {}", x1(ka));
    }
    // High ka: R1 → 1, X1 → 0.
    assert!((r1(50.0) - 1.0).abs() < 0.01);
    assert!(x1(50.0).abs() < 0.05);
}

#[test]
fn piston_load_close_to_lumped_at_low_frequency() {
    let d = presets::closed_10l();
    let a = solve(&d, Load::Lumped).unwrap();
    let b = solve(&d, Load::Piston2pi).unwrap();
    for (i, f) in a.freqs.iter().enumerate() {
        if *f < 100.0 {
            assert!((a.spl[i] - b.spl[i]).abs() < 0.3, "{f} Hz: {} vs {}", a.spl[i], b.spl[i]);
        }
    }
}

#[test]
fn tabulated_piston_equals_piston_mode() {
    let d = presets::closed_10l();
    let reference = solve(&d, Load::Piston2pi).unwrap();
    let a = reference.driver_si.a;
    let freqs = reference.freqs.clone();
    let za: Vec<[f64; 2]> = freqs.iter().map(|&f| { let z = piston_za(f, a); [z.re, z.im] }).collect();
    let r = d.sim.distance;
    let h: Vec<[f64; 2]> = freqs
        .iter()
        .map(|&f| {
            let w = 2.0 * PI * f;
            let p = num_complex::Complex64::new(0.0, w * RHO) * num_complex::Complex64::from_polar(1.0, -w / C * r) / (2.0 * PI * r);
            [p.re, p.im]
        })
        .collect();
    let table = RadiationTable { frequencies: freqs, za: ZaTable { cone: za, port: None, cone_port: None }, h_axis: HTable { cone: h, port: None }, distance_m: r };
    let got = solve(&d, Load::Tabulated(table)).unwrap();
    for (i, s) in reference.spl.iter().enumerate() {
        assert!((got.spl[i] - s).abs() < 1e-6, "{} vs {s}", got.spl[i]);
        let bem = got.spl_bem.as_ref().unwrap()[i].unwrap();
        assert!((bem - s).abs() < 1e-6, "bem {bem} vs {s}");
        assert!(got.baffle_step_db.as_ref().unwrap()[i].unwrap().abs() < 1e-6);
    }
}

#[test]
fn presets_solve() {
    for d in presets::all() {
        let r = solve(&d, Load::Lumped).unwrap_or_else(|e| panic!("{}: {e}", d.name));
        assert_eq!(r.spl.len(), d.sim.n);
        assert!(r.spl.iter().all(|s| s.is_finite()), "{}", d.name);
        assert!(r.derived.f3.is_some(), "{}: no F3", d.name);
        serde_json::to_string(&r).unwrap();
    }
}

#[test]
fn vented_fb_too_high_for_port_is_an_error() {
    let mut d = presets::vented_20l();
    d.box_.fb = Some(400.0);
    d.box_.port.shape = PortShape::Round { diameter: 120.0 };
    d.cabinet.port_y = -100.0;
    assert!(solve(&d, Load::Lumped).unwrap_err().contains("port too short"));
}

#[test]
fn only_one_unfiltered_driver_is_solved_until_the_n_driver_network() {
    let mut d = presets::vented_20l();
    d.cabinet.height = 520.0;
    d.cabinet.port_y = -200.0;
    d.drivers[0].y = 100.0;
    let mut second = d.drivers[0].clone();
    second.y = -45.0;
    d.drivers.push(second);
    d.sync();
    assert!(d.validate().is_ok(), "{:?}", d.validate());
    let e = solve(&d, Load::Lumped).unwrap_err();
    assert!(e.contains("supports one driver"), "{e}");

    let mut d = presets::closed_10l();
    d.drivers[0].filter = DriverFilter::Lowpass { fc: 300.0, order: 2 };
    assert!(solve(&d, Load::Lumped).unwrap_err().contains("filters"));

    // Inverting the only driver changes nothing but adds a note.
    let base = solve(&presets::closed_10l(), Load::Lumped).unwrap();
    let mut d = presets::closed_10l();
    d.drivers[0].polarity = Polarity::Inverted;
    let r = solve(&d, Load::Lumped).unwrap();
    assert_eq!(r.spl, base.spl);
    assert!(r.notes.iter().any(|n| n.contains("polarity")), "{:?}", r.notes);
}
