//! Nonlinearity proxy (enclosure search M5): curve end points, the linear
//! limit, stiff electrical branches and filters, harmonic structure, the
//! port's orifice loss and Strouhal number, and the runtime bound.

use std::time::{Duration, Instant};

use horn_geometry::enclosure::design::*;
use horn_geometry::enclosure::presets;
use horn_lem::circuit::Network;
use horn_lem::nonlinear::{analyze, default_freqs, strouhal, Curves, NonlinearOptions, NonlinearResponse};
use horn_lem::{solve, solve_nonlinear, DriverSi, Load};

fn opts(drive: Option<f64>, freqs: &[f64]) -> NonlinearOptions {
    NonlinearOptions { drive_v: drive, freqs: (!freqs.is_empty()).then(|| freqs.to_vec()) }
}

fn with_curves(mut d: EnclosureDesign, nl: DriverNonlinear) -> EnclosureDesign {
    for s in d.drivers.iter_mut() {
        s.driver.nonlinear = Some(nl);
    }
    d
}

fn all_some(v: &[Option<f64>]) -> Vec<f64> {
    v.iter().map(|x| x.expect("a figure at every frequency")).collect()
}

/// Closed-box version of the two-woofer preset (no port loss).
fn closed_pair() -> EnclosureDesign {
    let mut d = presets::all().into_iter().find(|p| p.drivers.len() == 2).expect("a two-driver preset");
    d.box_.box_type = BoxType::Closed;
    d.box_.fb = None;
    d
}

/// The linear limit: THD under 0.05 % and the fundamental within 0.1 dB of
/// the linear model.
fn assert_linear(name: &str, r: &NonlinearResponse) {
    for (i, f) in r.freqs.iter().enumerate() {
        let thd = r.thd_pct[i].unwrap_or_else(|| panic!("{name}: no THD at {f} Hz"));
        let spl = r.spl_db[i].unwrap();
        assert!(thd < 0.05, "{name}: THD {thd} % at {f} Hz");
        assert!((spl - r.spl_linear_db[i]).abs() < 0.1, "{name}: fundamental {spl} dB vs linear {} dB at {f} Hz", r.spl_linear_db[i]);
        assert!(r.compression_db[i].unwrap().abs() < 0.01, "{name}: compression {:?} at {f} Hz", r.compression_db[i]);
    }
}

#[test]
fn curve_end_points_and_shapes() {
    for p in presets::all() {
        let (drv, _) = DriverSi::from_driver(&p.drivers[0].driver).unwrap();
        for nl in [DriverNonlinear::default(), DriverNonlinear { bl_xmax_ratio: 0.6, cms_xmax_ratio: 0.5, le_xmax_asym: -0.4, bl_asym: 0.0 }] {
            let c = Curves::new(&drv, &nl);
            for x in [drv.xmax, -drv.xmax] {
                let kr = c.kms(x) / c.kms0;
                assert!((kr - 1.0 / nl.cms_xmax_ratio).abs() < 1e-12, "{}: Kms(±Xmax)/Kms0 = {kr}", p.name);
                let br = c.bl(x) / c.bl0;
                assert!((br - nl.bl_xmax_ratio).abs() < 1e-12, "{}: Bl(±Xmax)/Bl0 = {br}", p.name);
                // Cms(±Xmax)/Cms0 is the ratio itself.
                assert!((c.kms0 / c.kms(x) - nl.cms_xmax_ratio).abs() < 1e-12);
            }
            // Le is linear in ξ with slope −c1·Le0 per Xmax.
            let (le, dle) = c.le(0.5 * drv.xmax);
            assert!((le - drv.le * (1.0 - 0.5 * nl.le_xmax_asym)).abs() < 1e-15);
            assert!((dle + drv.le * nl.le_xmax_asym / drv.xmax).abs() < 1e-12);
            assert!((c.le_min() - drv.le * (1.0 - 2.0 * nl.le_xmax_asym.abs())).abs() < 1e-15);
        }
        // Asymmetric Bl: Bl(±Xmax)/Bl0 = ratio ∓ bl_asym.
        let nl = DriverNonlinear { bl_asym: 0.1, ..DriverNonlinear::default() };
        let c = Curves::new(&drv, &nl);
        assert!((c.bl(drv.xmax) / c.bl0 - (0.82 - 0.1)).abs() < 1e-12);
        assert!((c.bl(-drv.xmax) / c.bl0 - (0.82 + 0.1)).abs() < 1e-12);
        // Flat with ratio 1 and no asymmetry, anywhere.
        let c = Curves::new(&drv, &DriverNonlinear::LINEAR);
        for xi in [-3.0, -1.0, 0.3, 2.5] {
            let x = xi * drv.xmax;
            assert_eq!(c.bl(x), drv.bl);
            assert_eq!(c.kms(x), 1.0 / drv.cms);
            assert_eq!(c.le(x), (drv.le, 0.0));
        }
    }
    // Held beyond ±2·Xmax (Bl, Le); Kms keeps stiffening; Le floored at 0
    // (`Curves` alone: validation keeps |le_xmax_asym| ≤ 0.4).
    let (drv, _) = DriverSi::from_driver(&presets::closed_10l().drivers[0].driver).unwrap();
    let c = Curves::new(&drv, &DriverNonlinear { le_xmax_asym: 0.8, ..DriverNonlinear::default() });
    assert_eq!(c.bl(3.0 * drv.xmax), c.bl(2.0 * drv.xmax));
    assert!(c.kms(3.0 * drv.xmax) > c.kms(2.0 * drv.xmax));
    assert_eq!(c.le(1.5 * drv.xmax), (0.0, 0.0));
    assert_eq!(c.le_min(), 0.0);
}

#[test]
fn linear_curves_reproduce_the_linear_model() {
    for d in [presets::closed_10l(), presets::infinite_baffle(), presets::pr_sub(), closed_pair()] {
        let r = analyze(&with_curves(d.clone(), DriverNonlinear::LINEAR), &NonlinearOptions::default()).unwrap();
        assert_linear(&d.name, &r);
        assert_eq!(r.label, "nonlinearity proxy");
    }
    // Series wiring, source resistance, an inverted slot driven alone.
    let mut d = closed_pair();
    d.wiring = Wiring::Series;
    d.sim.rg = 0.4;
    assert_linear("series pair", &analyze(&with_curves(d, DriverNonlinear::LINEAR), &NonlinearOptions::default()).unwrap());
    let mut d = presets::closed_10l();
    d.drivers[0].polarity = Polarity::Inverted;
    assert_linear("inverted single", &analyze(&with_curves(d, DriverNonlinear::LINEAR), &NonlinearOptions::default()).unwrap());
}

#[test]
fn filters_match_the_linear_model_with_and_without_states() {
    // Rg = 0: the low-pass output is exact. Rg > 0: its states are
    // integrated (Butterworth sections against `butterworth_lowpass`).
    for rg in [0.0, 0.5] {
        for order in 1..=4 {
            let mut d = closed_pair();
            d.sim.rg = rg;
            d.drivers[0].filter = DriverFilter::Lowpass { fc: 120.0, order };
            d.drivers[1].filter = DriverFilter::SeriesInductor { l_mh: 1.5, r_ohm: 0.3 };
            let r = analyze(&with_curves(d, DriverNonlinear::LINEAR), &NonlinearOptions::default()).unwrap();
            assert_linear(&format!("rg {rg}, order {order}"), &r);
        }
    }
}

#[test]
fn stiff_electrical_side_is_finite() {
    // SB17NRX2C35-8 (Le 0.15 mH, τ = 26 µs at Le0): the current stays in
    // the state, and with the generic Le curve (Le_min = 0.6·Le0, τ_e =
    // 16 µs, dt = 8 µs) and the largest asymmetry (Le_min = 0.2·Le0) too.
    let d = presets::closed_10l();
    assert_eq!(d.drivers[0].driver.preset.as_deref(), Some("SB Acoustics SB17NRX2C35-8"));
    let (net, _) = Network::new(&d, Load::Lumped).unwrap();
    let f_res = net.bx.fc.unwrap();
    for c1 in [0.2, 0.0, LE_XMAX_ASYM_MAX] {
        let nl = DriverNonlinear { le_xmax_asym: c1, ..DriverNonlinear::default() };
        let r = analyze(&with_curves(d.clone(), nl), &opts(None, &[0.7 * f_res, 20.0])).unwrap();
        assert_eq!(r.quasi_static, vec![false]);
        let tau_min = net.slots[0].drv.le * (1.0 - 2.0 * c1.abs()) / net.slots[0].drv.re;
        assert!(r.dt_us.iter().all(|&dt| dt <= 0.5 * tau_min * 1e6 + 1e-9), "{c1}: dt {:?} µs", r.dt_us);
        for v in [&r.thd_pct, &r.h2_pct, &r.h3_pct, &r.compression_db, &r.spl_db, &r.excursion_mm] {
            assert!(all_some(v).iter().all(|x| x.is_finite()), "{nl:?}: {v:?}");
        }
        assert!(r.thd_pct[1].unwrap() > r.thd_pct[0].unwrap(), "more distortion at 20 Hz");
    }
    // Le = 0 (allowed by validation): quasi-static, and linear curves give
    // the linear model.
    let mut d = with_curves(presets::closed_10l(), DriverNonlinear::LINEAR);
    d.drivers[0].driver.le = 0.0;
    let r = analyze(&d, &opts(None, &[0.7 * f_res, 20.0, 60.0, 200.0])).unwrap();
    assert_eq!(r.quasi_static, vec![true]);
    assert_linear("Le = 0", &r);
}

#[test]
fn le_asymmetry_never_makes_the_coil_quasi_static() {
    // Review finding: the quasi-static choice used Le_min, which reaches 0
    // at |c1| = 0.5, so more Le asymmetry dropped the whole coil inductance
    // (DC160-8: τ = 340 µs at Le0) and gave less H2 and a fundamental off
    // by up to 2 dB; the 18W/8531G00 (τ = 60 µs at Le0) flipped at c1 =
    // 0.34. It now uses Le0; validation caps |c1| at 0.4.
    for name in ["Dayton Audio DC160-8", "Scan-Speak 18W/8531G00"] {
        let mut d = presets::closed_10l();
        d.drivers[0].driver = horn_geometry::enclosure::drivers::by_name(name).unwrap().driver;
        (d.cabinet.width, d.cabinet.height) = (420.0, 500.0);
        let freqs = [50.0, 200.0];
        let mut prev: Option<NonlinearResponse> = None;
        for c1 in [0.0, 0.2, 0.3, LE_XMAX_ASYM_MAX] {
            for sign in [1.0, -1.0] {
                let nl = DriverNonlinear { le_xmax_asym: sign * c1, ..DriverNonlinear::default() };
                let dn = with_curves(d.clone(), nl);
                assert!(dn.validate().is_ok());
                let r = analyze(&dn, &opts(Some(2.83), &freqs)).unwrap();
                assert_eq!(r.quasi_static, vec![false], "{name} c1 {}", sign * c1);
                for (i, f) in freqs.iter().enumerate() {
                    let dl = r.spl_db[i].unwrap() - r.spl_linear_db[i];
                    assert!(dl.abs() < 0.05, "{name} c1 {}: fundamental {dl} dB off the linear model at {f} Hz", sign * c1);
                    if let (Some(p), true) = (&prev, sign > 0.0) {
                        let (h, hp) = (r.h2_pct[i].unwrap(), p.h2_pct[i].unwrap());
                        assert!(h > hp, "{name} c1 {c1}: H2 {h} % not above {hp} % at {f} Hz");
                    }
                }
                if sign > 0.0 {
                    prev = Some(r);
                }
            }
        }
    }
}

#[test]
fn a_5_khz_lowpass_at_20_hz_is_stable() {
    // Filter poles at 2π·5 kHz bound the step when the filter states are
    // integrated (Rg > 0), also for quasi-static branches.
    for name in ["SB Acoustics SB17NRX2C35-8", "Dayton Audio DC160-8", "Dayton Audio RSS265HF-4"] {
        for rg in [0.0, 0.3] {
            let mut d = presets::closed_10l();
            d.drivers[0].driver = horn_geometry::enclosure::drivers::by_name(name).unwrap().driver;
            (d.cabinet.width, d.cabinet.height) = (420.0, 500.0);
            d.drivers[0].filter = DriverFilter::Lowpass { fc: 5000.0, order: 4 };
            d.sim.rg = rg;
            let r = analyze(&d, &opts(None, &[20.0])).unwrap();
            assert!(r.thd_pct[0].is_some_and(f64::is_finite), "{name} rg {rg}: {:?} {:?}", r.thd_pct, r.notes);
            if rg > 0.0 {
                assert!(r.dt_us[0] <= 0.5 / (2.0 * std::f64::consts::PI * 5000.0) * 1e6 + 1e-9, "{name}: dt {} µs", r.dt_us[0]);
            }
            let lin = analyze(&with_curves(d.clone(), DriverNonlinear::LINEAR), &opts(None, &[20.0])).unwrap();
            assert_linear(&format!("{name} rg {rg}"), &lin);
        }
    }
}

#[test]
fn symmetric_curves_give_odd_harmonics_and_asymmetry_gives_even() {
    let d = presets::closed_10l();
    let sym = DriverNonlinear { le_xmax_asym: 0.0, bl_asym: 0.0, ..DriverNonlinear::default() };
    let freqs = [40.0, 60.0, 90.0];
    let r = analyze(&with_curves(d.clone(), sym), &opts(Some(5.0), &freqs)).unwrap();
    let asym = analyze(&with_curves(d.clone(), DriverNonlinear { bl_asym: 0.2, ..sym }), &opts(Some(5.0), &freqs)).unwrap();
    let le_asym = analyze(&with_curves(d, DriverNonlinear { le_xmax_asym: 0.3, ..sym }), &opts(Some(5.0), &freqs)).unwrap();
    for (i, f) in freqs.iter().enumerate() {
        let (h2, h3) = (r.h2_pct[i].unwrap(), r.h3_pct[i].unwrap());
        assert!(h3 > 100.0 * h2, "{f} Hz: H3 {h3} % vs H2 {h2} %");
        assert!(r.dc_offset_mm[i].unwrap().abs() < 1e-6);
        assert!(asym.h2_pct[i].unwrap() > 100.0 * h2, "{f} Hz: Bl asymmetry H2 {:?}", asym.h2_pct[i]);
        assert!(le_asym.h2_pct[i].unwrap() > 10.0 * h2, "{f} Hz: Le asymmetry H2 {:?}", le_asym.h2_pct[i]);
    }
}

#[test]
fn h3_grows_with_drive_squared_at_small_drive() {
    let d = with_curves(presets::closed_10l(), DriverNonlinear { le_xmax_asym: 0.0, ..DriverNonlinear::default() });
    for f in [40.0, 70.0] {
        let a = analyze(&d, &opts(Some(0.25), &[f])).unwrap().h3_pct[0].unwrap();
        let b = analyze(&d, &opts(Some(0.5), &[f])).unwrap().h3_pct[0].unwrap();
        let ratio = b / a;
        assert!((ratio - 4.0).abs() < 0.05 * 4.0, "{f} Hz: H3 ratio {ratio} for 2× drive");
    }
}

#[test]
fn reluctance_force_offsets_the_cone_inwards() {
    // dLe/dx < 0 (Le falls outwards) and F = ½i²·dLe/dx: a DC force
    // ½|I|²·dLe/dx inwards. Infinite baffle, flat Bl and Kms: the DC offset
    // is F/Kms0 (the box adds no DC stiffness).
    let d = with_curves(presets::infinite_baffle(), DriverNonlinear { le_xmax_asym: 0.3, ..DriverNonlinear::LINEAR });
    let (drv, _) = DriverSi::from_driver(&d.drivers[0].driver).unwrap();
    let drive = 10.0;
    let f = 150.0;
    let r = analyze(&d, &opts(Some(drive), &[f])).unwrap();
    assert_eq!(r.quasi_static, vec![false]);
    let (mut net, _) = Network::new(&d, Load::Lumped).unwrap();
    net.voltage = drive;
    let i = net.solve_at(f).slots[0].i.norm();
    let dle = -drv.le * 0.3 / drv.xmax;
    let x_dc = 0.5 * i * i * dle * drv.cms * 1e3;
    let got = r.dc_offset_mm[0].unwrap();
    assert!(got < 0.0);
    assert!((got / x_dc - 1.0).abs() < 0.05, "DC offset {got} mm vs closed form {x_dc} mm");
}

#[test]
fn port_compression_vanishes_at_small_drive_and_rises_with_drive() {
    let d = presets::vented_20l();
    let (net, _) = Network::new(&d, Load::Lumped).unwrap();
    let fb = net.bx.fb.unwrap();
    let drives = [0.1, 0.5, 1.0, 2.83, 5.0, 10.0, 20.0];
    let comp: Vec<f64> = drives.iter().map(|&v| analyze(&d, &opts(Some(v), &[fb])).unwrap().port_compression_db.unwrap()[0]).collect();
    assert!(comp[0] >= 0.0 && comp[0] < 0.05, "0.1 V: {} dB", comp[0]);
    for w in comp.windows(2) {
        assert!(w[1] > w[0], "not monotonic: {comp:?}");
    }
    assert!(comp[drives.len() - 1] > 1.0, "{comp:?}");
    // The velocity is the fixed point: the network with Rap + k_e·ρ·v/S_p
    // gives back v.
    let r = analyze(&d, &opts(Some(10.0), &[fb])).unwrap();
    let v = r.port_velocity_ms.as_ref().unwrap()[0];
    let ke = r.port_k_e.unwrap();
    let sp = net.bx.port.unwrap().sp;
    let mut net10 = net.clone();
    net10.voltage = 10.0;
    let back = 2f64.sqrt() * net10.solve_at_with(fb, ke * horn_lem::RHO * v / sp).up.norm() / sp;
    assert!((back - v).abs() < 1e-6 * v, "fixed point: {v} → {back}");
    assert!(v < r.port_velocity_linear_ms.as_ref().unwrap()[0]);
}

#[test]
fn instantaneous_port_loss_matches_its_describing_function() {
    // With linear driver curves the only nonlinearity is the orifice term
    // (3π/8)·k_e·ρ|v|v, whose fundamental is the bisected Rap,nl: the RK4
    // compression follows the frequency-domain port compression.
    let d = with_curves(presets::vented_20l(), DriverNonlinear::LINEAR);
    let r = analyze(&d, &opts(Some(8.0), &[])).unwrap();
    let pc = r.port_compression_db.as_ref().unwrap();
    for ((f, c), p) in r.freqs.iter().zip(&r.compression_db).zip(pc) {
        let c = c.unwrap();
        assert!((c - p).abs() < 0.05 + 0.05 * p, "{f} Hz: RK4 {c} dB vs port {p} dB");
    }
    assert!(pc.iter().cloned().fold(0.0, f64::max) > 1.0);
}

#[test]
fn port_ends_and_flare_set_the_loss() {
    let mut d = presets::vented_20l();
    let (net, _) = Network::new(&d, Load::Lumped).unwrap();
    let fb = net.bx.fb.unwrap();
    let mut last = f64::INFINITY;
    for (ends, ke) in [(PortEnds::BothFree, 1.0), (PortEnds::OneFlanged, 0.7), (PortEnds::BothFlanged, 0.5)] {
        d.box_.port.ends = ends;
        let r = analyze(&d, &opts(Some(5.0), &[fb])).unwrap();
        assert_eq!(r.port_k_e, Some(ke));
        let c = r.port_compression_db.unwrap()[0];
        assert!(c < last, "{ends:?}: {c} dB");
        last = c;
    }
    d.box_.port.ends = PortEnds::OneFlanged;
    d.box_.port.flare = PortFlare::Radiused;
    let r = analyze(&d, &opts(Some(5.0), &[fb])).unwrap();
    assert!((r.port_k_e.unwrap() - 0.35).abs() < 1e-15);
    // Closed and passive-radiator boxes have no port figures.
    for d in [presets::closed_10l(), presets::pr_sub()] {
        let r = analyze(&d, &opts(None, &[50.0])).unwrap();
        assert!(r.port_compression_db.is_none() && r.strouhal.is_none() && r.port_k_e.is_none());
    }
}

#[test]
fn strouhal_hand_case() {
    // d = 50 mm, 40 Hz, 10 m/s peak: x = 10/(2π·40) = 39.8 mm, St = 0.05/(2π·0.0398) = 0.2.
    let st = strouhal(0.05, 40.0, 10.0).unwrap();
    assert!((st - 0.2).abs() < 1e-12, "{st}");
    let x = 10.0 / (2.0 * std::f64::consts::PI * 40.0);
    assert!((st - 0.05 / (2.0 * std::f64::consts::PI * x)).abs() < 1e-12);
    assert_eq!(strouhal(0.05, 40.0, 0.0), None);
    // The analysis uses the updated velocity and the hydraulic diameter of a slot.
    let mut d = presets::vented_20l();
    d.box_.port.shape = PortShape::Rect { width: 30.0, height: 90.0 };
    d.box_.port.length = None;
    d.box_.fb = Some(40.0);
    let r = analyze(&d, &opts(Some(20.0), &[30.0, 40.0, 80.0])).unwrap();
    assert!((r.port_diameter_mm.unwrap() - 45.0).abs() < 1e-12);
    for i in 0..3 {
        let v = r.port_velocity_ms.as_ref().unwrap()[i];
        let st = r.strouhal.as_ref().unwrap()[i].unwrap();
        assert!((st - 0.045 * r.freqs[i] / v).abs() < 1e-12);
        assert_eq!(r.chuffing_risk.as_ref().unwrap()[i], st < 0.3);
    }
    assert!(r.chuffing_risk.as_ref().unwrap().iter().any(|&c| c), "20 V into a 30×90 mm slot: {:?}", r.strouhal);
}

#[test]
fn default_frequencies_span_0_7_f_res_to_200_hz() {
    for d in presets::all() {
        let (net, _) = Network::new(&d, Load::Lumped).unwrap();
        let f_res = net.slots.iter().map(|s| Some(s.drv.fs)).chain([net.bx.fc, net.bx.fb]).flatten().fold(0.0, f64::max);
        let f = default_freqs(&net);
        assert_eq!(f.len(), 8);
        assert!((f[0] - 0.7 * f_res).abs() < 1e-9 && (f[7] - 200.0).abs() < 1e-9, "{}: {f:?}", d.name);
    }
}

#[test]
fn inverted_pair_cancels_without_ratios() {
    let mut d = closed_pair();
    d.drivers[1].polarity = Polarity::Inverted;
    let r = analyze(&d, &NonlinearOptions::default()).unwrap();
    assert!(r.thd_pct.iter().all(Option::is_none) && r.compression_db.iter().all(Option::is_none));
    assert!(r.excursion_mm.iter().all(Option::is_some));
    assert!(r.notes.iter().any(|n| n.contains("cancel")), "{:?}", r.notes);
}

#[test]
fn every_preset_runs_within_the_time_bound() {
    // The 50 ms per frequency target, on the step count (deterministic):
    // RK4 runs at about 0.3 µs per step (optimised build, idle machine; the
    // SB17 case below takes about 26 ms), so 100 000 steps is the budget.
    // The wall clock is checked too, 4× looser so that a loaded machine
    // (the other tests run in parallel) does not fail it; the unoptimised
    // test build gets 40× more.
    const MAX_STEPS: usize = 100_000;
    let per = Duration::from_millis(if cfg!(debug_assertions) { 8000 } else { 200 });
    let timed = |d: &EnclosureDesign, o: &NonlinearOptions| {
        // Best of three, to ride out a moment of contention.
        (0..3)
            .map(|_| {
                let t = Instant::now();
                let r = analyze(d, o).unwrap();
                (t.elapsed(), r)
            })
            .min_by_key(|(t, _)| *t)
            .unwrap()
    };
    for d in presets::all() {
        let (el, r) = timed(&d, &NonlinearOptions::default());
        assert!(r.steps.iter().all(|&n| n <= MAX_STEPS), "{}: {:?} steps", d.name, r.steps);
        assert!(el < per * r.freqs.len() as u32, "{}: {el:?}", d.name);
        assert!(r.thd_pct.iter().all(|x| x.is_some_and(f64::is_finite)), "{}: {:?}", d.name, r.notes);
        assert!(r.compression_db.iter().all(|x| x.is_some_and(f64::is_finite)));
    }
    // The SB17NRX2C35-8 at 20 Hz with flat Le (τ_e = 0.15 mH / 5.7 Ω =
    // 26 µs, dt = 13 µs): the plan's "about 90 000 steps".
    let d = with_curves(presets::closed_10l(), DriverNonlinear { le_xmax_asym: 0.0, ..DriverNonlinear::default() });
    let (el, r) = timed(&d, &opts(None, &[20.0]));
    assert!((85_000..=95_000).contains(&r.steps[0]), "{} steps", r.steps[0]);
    assert!(el < per, "SB17 at 20 Hz: {el:?} for {} steps", r.steps[0]);
    // With the generic Le curve the current stays in the state too (τ =
    // 26 µs at Le0; Le_min = 0.6·Le0 gives τ_e = 16 µs, dt = 8 µs).
    let (el, r) = timed(&presets::closed_10l(), &opts(None, &[20.0]));
    assert_eq!(r.quasi_static, vec![false]);
    assert!((145_000..=160_000).contains(&r.steps[0]), "{} steps", r.steps[0]);
    assert!(el < per, "SB17 at 20 Hz, generic Le: {el:?} for {} steps", r.steps[0]);
}

#[test]
fn options_and_curves_are_validated() {
    let d = presets::vented_20l();
    for o in [opts(Some(0.0), &[]), opts(Some(f64::NAN), &[]), opts(None, &[1.0]), opts(None, &[50.0, 5000.0]), NonlinearOptions { drive_v: None, freqs: Some(vec![]) }] {
        assert!(analyze(&d, &o).is_err(), "{o:?}");
    }
    for nl in [
        DriverNonlinear { bl_xmax_ratio: 0.0, ..DriverNonlinear::default() },
        DriverNonlinear { cms_xmax_ratio: 1.5, ..DriverNonlinear::default() },
        DriverNonlinear { le_xmax_asym: -1.5, ..DriverNonlinear::default() },
        // Le(x) would reach 0 within ±2·Xmax.
        DriverNonlinear { le_xmax_asym: 0.5, ..DriverNonlinear::default() },
        DriverNonlinear { le_xmax_asym: -0.45, ..DriverNonlinear::default() },
        DriverNonlinear { bl_asym: f64::NAN, ..DriverNonlinear::default() },
    ] {
        let d = with_curves(presets::vented_20l(), nl);
        let errs = d.validate().unwrap_err();
        assert!(errs.iter().any(|e| e.contains("driver.nonlinear.")), "{errs:?}");
        assert!(solve(&d, Load::Lumped).is_err());
    }
}

#[test]
fn json_keeps_old_designs_and_fills_partial_curves() {
    // An old design has neither key and writes neither.
    let d = presets::vented_20l();
    let v = serde_json::to_value(&d).unwrap();
    assert!(v["drivers"][0]["driver"].get("nonlinear").is_none());
    assert!(v["box"]["port"].get("flare").is_none());
    let back: EnclosureDesign = serde_json::from_value(v).unwrap();
    assert_eq!(back, d);
    // A partial `nonlinear` takes the generic defaults for the rest.
    let mut v = serde_json::to_value(&d).unwrap();
    v["drivers"][0]["driver"]["nonlinear"] = serde_json::json!({"bl_asym": 0.1});
    v["box"]["port"]["flare"] = "radiused".into();
    let e: EnclosureDesign = serde_json::from_value(v).unwrap();
    assert_eq!(e.drivers[0].driver.nonlinear, Some(DriverNonlinear { bl_asym: 0.1, ..DriverNonlinear::default() }));
    assert_eq!(e.driver.nonlinear, e.drivers[0].driver.nonlinear, "mirrored into the legacy driver");
    assert_eq!(e.box_.port.flare, PortFlare::Radiused);
    let v = serde_json::to_value(&e).unwrap();
    assert_eq!(v["box"]["port"]["flare"], "radiused");
    assert_eq!(v["drivers"][0]["driver"]["nonlinear"]["bl_xmax_ratio"], 0.82);
    assert!(serde_json::from_value::<EnclosureDesign>(serde_json::json!({"kind": "enclosure", "box": {"port": {"flare": "bent"}}})).is_err());
}

#[test]
fn solve_nonlinear_attaches_the_proxy_and_leaves_the_rest() {
    let d = presets::vented_20l();
    let plain = solve(&d, Load::Lumped).unwrap();
    let with = solve_nonlinear(&d, Load::Lumped, &NonlinearOptions::default()).unwrap();
    assert!(plain.nonlinear.is_none());
    assert!(serde_json::to_value(&plain).unwrap().get("nonlinear").is_none(), "no key without --nonlinear");
    assert_eq!(serde_json::to_value(&plain).unwrap(), {
        let mut v = serde_json::to_value(&with).unwrap();
        v.as_object_mut().unwrap().remove("nonlinear");
        v
    });
    let nl = with.nonlinear.unwrap();
    assert_eq!(nl.drive_v, d.sim.voltage);
    assert_eq!(nl.freqs.len(), 8);
    // The proxy runs on the lumped load whatever the solve's load is.
    let piston = solve_nonlinear(&d, Load::Piston2pi, &NonlinearOptions::default()).unwrap().nonlinear.unwrap();
    assert_eq!(serde_json::to_value(&piston).unwrap(), serde_json::to_value(&nl).unwrap());
}
