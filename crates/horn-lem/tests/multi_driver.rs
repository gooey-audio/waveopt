//! N-driver network (enclosure search M2): single-driver numbers frozen
//! from before the network, wiring, polarity, filters and the radiation
//! matrix against closed forms.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::*;
use horn_geometry::enclosure::presets;
use horn_lem::circuit::{butterworth_lowpass, BoxModel, Network};
use horn_lem::load::{HTable, RadiationMatrix, RadiationTable, ZaTable};
use horn_lem::radiation::piston_za;
use horn_lem::sweep::{geomspace, spl_db};
use horn_lem::{solve, DriverSi, LemResponse, Load, C, RHO};
use num_complex::Complex64;
use serde_json::Value;

/// `LemResponse` of every case in [`frozen_cases`], written by the
/// single-driver closed form before the N-driver network (ebs/m01).
const FROZEN: &str = include_str!("fixtures/single_driver_frozen.json");

/// Synthetic BEM-like radiation load: a scaled piston on the cone, a
/// piston on the port, a half-space monopole mutual term between them and
/// monopole transfers. The grid (16 points, 30 Hz – 1.5 kHz) does not
/// line up with the sweeps, so interpolation and both out-of-range sides
/// are exercised.
fn synthetic_table(cone_radius: f64, distance: f64) -> RadiationTable {
    let freqs: Vec<f64> = (0..16).map(|i| 30.0 * 50f64.powf(i as f64 / 15.0)).collect();
    let k = |f: f64| 2.0 * PI * f / C;
    let pair = |z: Complex64| [z.re, z.im];
    let monopole = |f: f64, r: f64| Complex64::new(0.0, 2.0 * PI * f * RHO) * Complex64::from_polar(1.0, -k(f) * r) / (2.0 * PI * r);
    RadiationTable {
        frequencies: freqs.clone(),
        za: ZaTable {
            cone: freqs.iter().map(|&f| pair(piston_za(f, cone_radius) * Complex64::new(1.05, 0.02))).collect(),
            port: Some(freqs.iter().map(|&f| pair(piston_za(f, 0.025))).collect()),
            cone_port: Some(freqs.iter().map(|&f| pair(monopole(f, 0.2))).collect()),
        },
        h_axis: HTable {
            cone: freqs.iter().map(|&f| pair(monopole(f, distance))).collect(),
            port: Some(freqs.iter().map(|&f| pair(monopole(f, distance * 1.02) * 0.97)).collect()),
        },
        distance_m: distance,
        ..RadiationTable::default()
    }
}

/// Every single-driver case frozen before the N-driver network: each
/// built-in preset (at 24 sweep points) with the lumped, piston and
/// synthetic tabulated loads, plus a vented box with source resistance.
fn frozen_cases() -> Vec<(String, EnclosureDesign, Load)> {
    let mut out = Vec::new();
    for mut d in presets::all().into_iter().filter(|d| d.drivers.len() == 1) {
        d.sim.n = 24;
        let a = (d.drivers[0].driver.sd * 1e-4 / PI).sqrt();
        let table = synthetic_table(a, d.sim.distance);
        out.push((format!("{} / lumped", d.name), d.clone(), Load::Lumped));
        out.push((format!("{} / piston", d.name), d.clone(), Load::Piston2pi));
        out.push((format!("{} / tabulated", d.name), d, Load::Tabulated(table)));
    }
    let mut d = presets::vented_20l();
    d.sim.n = 24;
    d.sim.rg = 0.5;
    out.push(("Vented 20 L rg 0.5 / lumped".into(), d, Load::Lumped));
    out
}

/// Every key of `old` is in `new` with the same value (numbers to `tol`
/// relative to the largest magnitude of their array, so that entries that
/// cancel to near zero are judged on the array's scale).
fn same(old: &Value, new: &Value, path: &str, scale: f64, tol: f64, worst: &mut f64) {
    match (old, new) {
        (Value::Object(a), Value::Object(b)) => {
            for (k, v) in a {
                let w = b.get(k).unwrap_or_else(|| panic!("{path}/{k} missing"));
                same(v, w, &format!("{path}/{k}"), 0.0, tol, worst);
            }
        }
        (Value::Array(a), Value::Array(b)) => {
            assert_eq!(a.len(), b.len(), "{path}: length");
            let s = a.iter().flat_map(|v| if let Value::Array(x) = v { x.clone() } else { vec![v.clone()] }).filter_map(|v| v.as_f64()).fold(0.0f64, |m, x| m.max(x.abs()));
            for (i, (x, y)) in a.iter().zip(b).enumerate() {
                same(x, y, &format!("{path}[{i}]"), s, tol, worst);
            }
        }
        (Value::Number(_), Value::Number(_)) => {
            let (x, y) = (old.as_f64().unwrap(), new.as_f64().unwrap());
            let rel = (x - y).abs() / x.abs().max(y.abs()).max(scale).max(1e-300);
            *worst = worst.max(rel);
            assert!(rel <= tol, "{path}: {x} vs {y} ({rel:.1e})");
        }
        _ => assert_eq!(old, new, "{path}"),
    }
}

#[test]
fn single_driver_responses_match_the_frozen_closed_form() {
    let frozen: Value = serde_json::from_str(FROZEN).unwrap();
    let cases = frozen_cases();
    assert_eq!(cases.len(), frozen.as_object().unwrap().len());
    let mut worst = 0.0;
    for (name, d, load) in cases {
        let r = solve(&d, load).unwrap_or_else(|e| panic!("{name}: {e}"));
        let new = serde_json::to_value(&r).unwrap();
        same(&frozen[&name], &new, &name, 0.0, 1e-9, &mut worst);
        assert_eq!(r.drivers.len(), 1);
        assert_eq!(r.derived.n_drivers, 1);
    }
    eprintln!("largest relative change against the frozen closed form: {worst:.2e}");
}

/// The single-driver solve from before the N-driver network, verbatim
/// apart from taking its inputs as arguments: (Ud, Up, Ul, i, Zin, pb, p, p_bem).
#[allow(clippy::type_complexity, clippy::too_many_arguments)]
fn frozen_point(d: &DriverSi, bx: &BoxModel, rg: f64, voltage: f64, distance: f64, space: Space, load: &Load, freq: f64) -> (Complex64, Complex64, Complex64, Complex64, Complex64, Complex64, Complex64, Option<Complex64>) {
    let w = 2.0 * PI * freq;
    let jw = Complex64::new(0.0, w);
    let sd = d.sd;
    let e = Complex64::new(voltage, 0.0);
    let mut ze = Complex64::new(d.re + rg, w * d.le);
    if d.semi_k > 0.0 {
        ze += jw.powf(d.semi_n) * d.semi_k;
    }
    let mass = match load {
        Load::Lumped => d.mms,
        _ => d.mmd + 8.0 / 3.0 * RHO * d.a.powi(3),
    };
    let zm = Complex64::new(d.rms, 0.0) + jw * mass + 1.0 / (jw * d.cms);
    let zero = Complex64::new(0.0, 0.0);
    let (za_cc, za_cp, za_pp, tab_port) = match load {
        Load::Lumped => (zero, zero, zero, false),
        Load::Piston2pi => (piston_za(freq, d.a), zero, zero, false),
        Load::Tabulated(t) => {
            let zcc = if t.in_range(freq) || freq < t.frequencies[0] { t.za_cone(freq) } else { piston_za(freq, d.a) };
            let have_port = bx.port.is_some() && t.za.port.is_some();
            let zcp = if bx.port.is_some() { t.za_cone_port(freq).unwrap_or(zero) } else { zero };
            let zpp = if have_port { t.za_port(freq).unwrap_or(zero) } else { zero };
            (zcc, zcp, zpp, have_port)
        }
    };
    let (g, pb_per_u, ral) = if bx.box_type == BoxType::InfiniteBaffle {
        (zero, zero, None)
    } else {
        let zc = Complex64::new(bx.rab, 0.0) + 1.0 / (jw * bx.cab);
        let ral = bx.ral;
        let y = 1.0 / zc + ral.map(|r| Complex64::new(1.0 / r, 0.0)).unwrap_or(zero);
        match bx.port {
            Some(p) => {
                let map = if tab_port { p.map - p.map_outer } else { p.map };
                let mut zp = Complex64::new(p.rap, 0.0) + jw * map;
                if let Some(cap) = p.cap {
                    zp += 1.0 / (jw * cap);
                }
                let zpt = zp + za_pp;
                let g = -(1.0 + y * za_cp) * sd / (1.0 + y * zpt);
                (g, zpt * g + za_cp * sd, ral)
            }
            None => (zero, -sd / y, ral),
        }
    };
    let bl = d.bl;
    let z_tot = zm + bl * bl / ze + za_cc * sd * sd + za_cp * g * sd - pb_per_u * sd;
    let u = (e * bl / ze) / z_tot;
    let ud = u * sd;
    let up = g * u;
    let pb = pb_per_u * u;
    let ul = ral.map(|r| pb / r).unwrap_or(zero);
    let i = (e - u * bl) / ze;
    let v_drv = e - i * rg;
    let z_in = v_drv / i;
    let omega = if space == Space::Half { 2.0 * PI } else { 4.0 * PI };
    let mono = |q: Complex64| Complex64::new(0.0, w * RHO) * q * Complex64::from_polar(1.0, -w / C * distance) / (omega * distance);
    let p = mono(ud) + mono(up + ul);
    let p_bem = match load {
        Load::Tabulated(t) if t.in_range(freq) => {
            let hc = t.h_cone(freq);
            let hp = t.h_port(freq).unwrap_or(hc);
            Some(ud * hc + (up + ul) * hp)
        }
        _ => None,
    };
    (ud, up, ul, i, z_in, pb, p, p_bem)
}

#[test]
fn single_driver_points_match_a_frozen_copy_of_the_closed_form() {
    let close = |a: Complex64, b: Complex64, what: &str, f: f64, name: &str| {
        assert!((a - b).norm() <= 1e-9 * a.norm().max(b.norm()) + 1e-300, "{name} {f} Hz {what}: {a} vs {b}");
    };
    for (name, mut d, load) in frozen_cases() {
        d.sim.n = 200;
        let (net, _) = Network::new(&d, load.clone()).unwrap();
        for f in geomspace(d.sim.f_lo, d.sim.f_hi, d.sim.n) {
            let p = net.solve_at(f);
            let (ud, up, ul, i, z_in, pb, pr, p_bem) = frozen_point(&net.drv, &net.bx, net.rg, net.voltage, net.distance, net.space, &load, f);
            close(p.ud, ud, "Ud", f, &name);
            close(p.up, up, "Up", f, &name);
            close(p.ul, ul, "Ul", f, &name);
            close(p.i, i, "i", f, &name);
            close(p.z_in, z_in, "Zin", f, &name);
            close(p.pb, pb, "pb", f, &name);
            close(p.p, pr, "p", f, &name);
            assert_eq!(p.p_bem.is_some(), p_bem.is_some());
            if let (Some(a), Some(b)) = (p.p_bem, p_bem) {
                close(a, b, "p_bem", f, &name);
            }
        }
    }
}

/// A driver with exact, loss-free box values (no fill, no losses beyond
/// the suspension) so that doubling the box doubles every element.
fn base(box_type: BoxType) -> EnclosureDesign {
    let mut d = presets::vented_20l();
    d.drivers[0].driver = Driver { fs: Some(30.0), qes: Some(0.4), qms: Some(4.0), vas: Some(40.0), re: 6.0, le: 0.5, sd: 130.0, xmax: 6.0, pe: 60.0, ..Driver::default() };
    d.box_ = BoxSpec { box_type, vb: 20.0, fill: Fill::None, qa: 30.0, ql: 7.0, qp: 50.0, fb: Some(35.0), ..BoxSpec::default() };
    d.box_.port.length = None;
    d.sim = SimSpec { f_lo: 10.0, f_hi: 2000.0, n: 120, ..SimSpec::default() };
    d.cabinet.height = 600.0;
    d.cabinet.port_y = -250.0;
    d.drivers[0].y = 150.0;
    d.mirror_slot0();
    d
}

/// `d` with a second copy of slot 0 at y = −20 and twice the box volume.
fn doubled(d: &EnclosureDesign, wiring: Wiring, polarity: Polarity) -> EnclosureDesign {
    let mut two = d.clone();
    let mut second = two.drivers[0].clone();
    second.y = -20.0;
    second.polarity = polarity;
    two.drivers.push(second);
    two.wiring = wiring;
    two.box_.vb *= 2.0;
    assert!(two.validate().is_ok(), "{:?}", two.validate());
    two
}

fn db_close(a: f64, b: f64, tol: f64, what: &str) {
    assert!((a - b).abs() <= tol, "{what}: {a} vs {b}");
}

#[test]
fn two_parallel_drivers_in_twice_the_box_add_six_db() {
    for box_type in [BoxType::Closed, BoxType::Vented, BoxType::InfiniteBaffle] {
        for load in [Load::Lumped, Load::Piston2pi] {
            let one = base(box_type);
            let r1 = solve(&one, load.clone()).unwrap();
            let r2 = solve(&doubled(&one, Wiring::Parallel, Polarity::Normal), load.clone()).unwrap();
            assert_eq!(r2.drivers.len(), 2);
            assert_eq!(r2.derived.n_drivers, 2);
            assert!((r2.derived.sd_total_cm2 - 260.0).abs() < 1e-9);
            assert!((r2.derived.alpha - r1.derived.alpha).abs() < 1e-12, "α is Σ Vas / Vb");
            for k in 0..r1.freqs.len() {
                let what = format!("{box_type:?} {} {} Hz", r1.radiation, r1.freqs[k]);
                db_close(r2.spl[k], r1.spl[k] + 20.0 * 2f64.log10(), 1e-9, &what);
                assert!((r2.z_mag[k] / r1.z_mag[k] - 0.5).abs() < 1e-9, "{what}: |Z|");
                assert!((r2.excursion_mm[k] / r1.excursion_mm[k] - 1.0).abs() < 1e-9, "{what}: x");
                for dr in &r2.drivers {
                    assert!((dr.excursion_mm[k] / r1.excursion_mm[k] - 1.0).abs() < 1e-9, "{what}: driver x");
                    assert!((dr.current_a[k] / r1.current_a[k] - 1.0).abs() < 1e-9, "{what}: driver i");
                    db_close(dr.spl[k], r1.spl_cone[k], 1e-9, &what);
                }
                assert!((r2.current_a[k] / r1.current_a[k] - 2.0).abs() < 1e-9, "{what}: amp current");
                assert!((r2.power_w[k] / r1.power_w[k] - 2.0).abs() < 1e-9, "{what}: power");
            }
            assert!((r2.derived.spl_passband_db - r1.derived.spl_passband_db - 20.0 * 2f64.log10()).abs() < 1e-9);
            assert!((r2.derived.sensitivity_db - r1.derived.sensitivity_db - 20.0 * 2f64.log10()).abs() < 1e-9);
            // Same excursion and twice the current per volt: max SPL rises by 6 dB too.
            assert!((r2.derived.max_spl_passband_db - r1.derived.max_spl_passband_db - 20.0 * 2f64.log10()).abs() < 1e-6, "{} vs {}", r2.derived.max_spl_passband_db, r1.derived.max_spl_passband_db);
        }
    }
}

#[test]
fn two_series_drivers_in_twice_the_box_keep_the_spl_and_double_the_impedance() {
    for box_type in [BoxType::Closed, BoxType::Vented] {
        let one = base(box_type);
        let r1 = solve(&one, Load::Lumped).unwrap();
        let r2 = solve(&doubled(&one, Wiring::Series, Polarity::Normal), Load::Lumped).unwrap();
        for k in 0..r1.freqs.len() {
            let what = format!("{box_type:?} {} Hz", r1.freqs[k]);
            db_close(r2.spl[k], r1.spl[k], 1e-9, &what);
            assert!((r2.z_mag[k] / r1.z_mag[k] - 2.0).abs() < 1e-9, "{what}: |Z|");
            assert!((r2.current_a[k] / r1.current_a[k] - 0.5).abs() < 1e-9, "{what}: current");
            assert!((r2.drivers[0].current_a[k] - r2.current_a[k]).abs() <= 1e-12 * r2.current_a[k], "{what}: series current");
        }
        assert!((r2.derived.sensitivity_db - r1.derived.sensitivity_db).abs() < 1e-9);
    }
}

#[test]
fn an_inverted_pair_cancels() {
    for wiring in [Wiring::Parallel, Wiring::Series] {
        for box_type in [BoxType::Closed, BoxType::Vented] {
            let one = base(box_type);
            let normal = solve(&doubled(&one, wiring, Polarity::Normal), Load::Lumped).unwrap();
            let inverted = solve(&doubled(&one, wiring, Polarity::Inverted), Load::Lumped).unwrap();
            for k in (0..normal.freqs.len()).filter(|&k| normal.freqs[k] < 200.0) {
                assert!(inverted.spl[k] <= normal.spl[k] - 40.0, "{wiring:?} {box_type:?} {} Hz: {} vs {}", normal.freqs[k], inverted.spl[k], normal.spl[k]);
                // The cones move in opposite directions by the same amount.
                let (a, b) = (&inverted.drivers[0].ud[k], &inverted.drivers[1].ud[k]);
                assert!((a[0] + b[0]).hypot(a[1] + b[1]) <= 1e-9 * a[0].hypot(a[1]));
            }
            // Nothing drives the box, so there is no port output.
            assert!(inverted.box_pressure_pa.iter().zip(&normal.box_pressure_pa).all(|(a, b)| a[0].hypot(a[1]) <= 1e-9 * b[0].hypot(b[1])));
        }
    }
}

#[test]
fn an_inverted_pair_sees_its_own_driver_impedance() {
    // Identical inverted pair in one closed box with source resistance and
    // no mutual terms: the box pressure cancels, so each driver sees only
    // its own Ze + Bl²/Zm′.
    for load in [Load::Lumped, Load::Piston2pi] {
        for wiring in [Wiring::Parallel, Wiring::Series] {
            let mut one = base(BoxType::Closed);
            one.sim.rg = 0.5;
            let two = doubled(&one, wiring, Polarity::Inverted);
            let (net, _) = Network::new(&two, load.clone()).unwrap();
            let s = &net.slots[0];
            let d = &s.drv;
            for f in [15.0, 30.0, 47.0, 120.0, 900.0] {
                let w = 2.0 * PI * f;
                let jw = Complex64::new(0.0, w);
                let za = if matches!(load, Load::Piston2pi) { piston_za(f, d.a) } else { Complex64::new(0.0, 0.0) };
                let zm = Complex64::new(d.rms, 0.0) + jw * net.moving_mass_of(0) + 1.0 / (jw * d.cms) + d.sd * d.sd * za;
                let one_driver = s.coil(w) + d.bl * d.bl / zm;
                let want = match wiring {
                    Wiring::Parallel => one_driver / 2.0,
                    Wiring::Series => one_driver * 2.0,
                };
                let got = net.solve_at(f).z_in;
                assert!((got - want).norm() <= 1e-9 * want.norm(), "{wiring:?} {f} Hz: {got} vs {want}");
            }
        }
    }
}

#[test]
fn butterworth_lowpass_magnitude() {
    for n in 1..=4 {
        for x in [0.1f64, 0.5, 1.0, 2.0, 7.0] {
            let want = 1.0 / (1.0 + x.powi(2 * n as i32)).sqrt();
            assert!((butterworth_lowpass(x, n).norm() - want).abs() < 1e-12, "order {n} at {x}");
        }
        assert!((20.0 * butterworth_lowpass(1.0, n).norm().log10() + 3.0103).abs() < 1e-4);
    }
    // Second order: H(s) = 1/(s² + √2 s + 1).
    let s = Complex64::new(0.0, 1.7);
    let want = 1.0 / (s * s + 2f64.sqrt() * s + 1.0);
    assert!((butterworth_lowpass(1.7, 2) - want).norm() < 1e-12);
}

#[test]
fn lowpass_filter_shapes_the_drive() {
    let none = base(BoxType::Closed);
    let mut lp = none.clone();
    let fc = 300.0;
    lp.drivers[0].filter = DriverFilter::Lowpass { fc, order: 2 };
    let (a, _) = Network::new(&none, Load::Lumped).unwrap();
    let (b, _) = Network::new(&lp, Load::Lumped).unwrap();
    let rel = |f: f64| 20.0 * (b.solve_at(f).p.norm() / a.solve_at(f).p.norm()).log10();
    assert!((rel(fc) + 3.0103).abs() < 1e-3, "{}", rel(fc));
    for x in [0.25f64, 0.5, 2.0, 4.0] {
        let want = -10.0 * (1.0 + x.powi(4)).log10();
        assert!((rel(x * fc) - want).abs() < 1e-9, "{x} fc: {} vs {want}", rel(x * fc));
    }
    let slope = rel(8.0 * fc) - rel(4.0 * fc);
    assert!((slope + 12.0).abs() < 0.1, "slope {slope} dB/oct");
}

#[test]
fn series_inductor_current() {
    // A motor too weak to matter: the current is e/(Ze + jωL + R).
    let mut d = base(BoxType::Closed);
    d.drivers[0].driver = Driver { bl: Some(1e-4), mms: Some(20.0), cms: Some(1.0), rms: Some(1.0), re: 6.0, le: 0.5, sd: 130.0, ..Driver::default() };
    d.drivers[0].filter = DriverFilter::SeriesInductor { l_mh: 1.0, r_ohm: 0.0 };
    d.mirror_slot0();
    assert!(d.validate().is_ok(), "{:?}", d.validate());
    let r = solve(&d, Load::Lumped).unwrap();
    for (k, &f) in r.freqs.iter().enumerate() {
        let w = 2.0 * PI * f;
        let want = d.sim.voltage / Complex64::new(6.0, w * (0.5e-3 + 1e-3)).norm();
        assert!((r.current_a[k] / want - 1.0).abs() < 1e-6, "{f} Hz: {} vs {want}", r.current_a[k]);
        assert!((r.drivers[0].current_a[k] / want - 1.0).abs() < 1e-6);
    }
    // In general a series inductor is the same circuit as a coil with
    // Le + L and Re + R (power is counted at the coil, not in the inductor).
    let mut inductor = base(BoxType::Vented);
    inductor.drivers[0].filter = DriverFilter::SeriesInductor { l_mh: 1.0, r_ohm: 0.3 };
    let mut coil = base(BoxType::Vented);
    coil.drivers[0].driver.le += 1.0;
    coil.drivers[0].driver.re += 0.3;
    coil.drivers[0].driver.qes = Some(0.4 * 6.3 / 6.0); // same Bl with the larger Re
    let (a, b) = (solve(&inductor, Load::Lumped).unwrap(), solve(&coil, Load::Lumped).unwrap());
    for k in 0..a.freqs.len() {
        db_close(a.spl[k], b.spl[k], 1e-9, "spl");
        assert!((a.z_mag[k] / b.z_mag[k] - 1.0).abs() < 1e-9);
        assert!((a.current_a[k] / b.current_a[k] - 1.0).abs() < 1e-9);
        assert!((a.power_w[k] / b.power_w[k] - 1.0).abs() < 1e-9, "the amplifier delivers the same power");
        let i2r = a.current_a[k].powi(2) * 0.3;
        assert!((a.drivers[0].power_w[k] + i2r - a.power_w[k]).abs() < 1e-9 * a.power_w[k], "driver power excludes the inductor loss");
    }
}

/// Piston self terms and monopole transfers on `freqs` for `n` cones of
/// radius `a` and an optional port, as a matrix table with zero mutuals.
fn piston_matrix(freqs: &[f64], a: f64, n: usize, port: bool, distance: f64) -> RadiationTable {
    let pair = |z: Complex64| [z.re, z.im];
    let h = |f: f64| pair(Complex64::new(0.0, 2.0 * PI * f * RHO) * Complex64::from_polar(1.0, -2.0 * PI * f / C * distance) / (2.0 * PI * distance));
    let mut names: Vec<String> = (0..n).map(|k| format!("cone{k}")).collect();
    let mut selfs: Vec<Vec<[f64; 2]>> = (0..n).map(|_| freqs.iter().map(|&f| pair(piston_za(f, a))).collect()).collect();
    if port {
        names.push("port".into());
        selfs.push(freqs.iter().map(|&f| pair(piston_za(f, 0.03))).collect());
    }
    let r = names.len();
    let za = (0..r).map(|i| (0..r).map(|j| if i == j { selfs[i].clone() } else { vec![[0.0, 0.0]; freqs.len()] }).collect()).collect();
    RadiationTable {
        frequencies: freqs.to_vec(),
        za: ZaTable::default(),
        h_axis: HTable::default(),
        distance_m: distance,
        matrix: Some(RadiationMatrix { names, za, h_axis: (0..r).map(|_| freqs.iter().map(|&f| h(f)).collect()).collect() }),
    }
}

/// The same loads as a legacy grouped table.
fn as_legacy(m: &RadiationTable) -> RadiationTable {
    let mx = m.matrix.as_ref().unwrap();
    let port = mx.names.iter().position(|n| n == "port");
    RadiationTable {
        frequencies: m.frequencies.clone(),
        za: ZaTable { cone: mx.za[0][0].clone(), port: port.map(|p| mx.za[p][p].clone()), cone_port: None },
        h_axis: HTable { cone: mx.h_axis[0].clone(), port: port.map(|p| mx.h_axis[p].clone()) },
        distance_m: m.distance_m,
        matrix: None,
    }
}

fn assert_same_response(a: &LemResponse, b: &LemResponse, what: &str) {
    for k in 0..a.freqs.len() {
        db_close(a.spl[k], b.spl[k], 1e-9, what);
        assert!((a.z_mag[k] / b.z_mag[k] - 1.0).abs() < 1e-9, "{what}");
        assert_eq!(a.spl_bem.as_ref().unwrap()[k].is_some(), b.spl_bem.as_ref().unwrap()[k].is_some());
        if let (Some(x), Some(y)) = (a.spl_bem.as_ref().unwrap()[k], b.spl_bem.as_ref().unwrap()[k]) {
            db_close(x, y, 1e-9, what);
        }
    }
}

#[test]
fn matrix_with_piston_self_terms_and_no_mutuals_equals_the_legacy_table() {
    let one = base(BoxType::Vented);
    let a = (130e-4 / PI).sqrt();
    // A coarser grid than the sweep, starting above it: interpolation and
    // both out-of-range sides are exercised.
    let grid = geomspace(25.0, 1500.0, 20);
    {
        let d = one.clone();
        let m = piston_matrix(&grid, a, 1, true, d.sim.distance);
        let rm = solve(&d, Load::Tabulated(m.clone())).unwrap();
        let rl = solve(&d, Load::Tabulated(as_legacy(&m))).unwrap();
        assert_same_response(&rm, &rl, "1 driver");
        assert!(!rl.notes.iter().any(|s| s.contains("grouped cone")), "{:?}", rl.notes);
        assert!(!rm.notes.iter().any(|s| s.contains("grouped cone")), "{:?}", rm.notes);
        // spl and spl_bem come from the complex pressures.
        for k in 0..rm.freqs.len() {
            let p = rm.p_complex[k];
            db_close(spl_db(Complex64::new(p[0], p[1])), rm.spl[k], 1e-12, "p_complex");
            if let Some(p) = rm.p_bem.as_ref().unwrap()[k] {
                db_close(spl_db(Complex64::new(p[0], p[1])), rm.spl_bem.as_ref().unwrap()[k].unwrap(), 1e-12, "p_bem");
            }
        }
    }
}

/// Half-space monopole mutual impedance at spacing `d`.
fn monopole_mutual(f: f64, d: f64) -> Complex64 {
    let k = 2.0 * PI * f / C;
    Complex64::new(0.0, 2.0 * PI * f * RHO) * Complex64::from_polar(1.0, -k * d) / (2.0 * PI * d)
}

#[test]
fn a_grouped_table_is_the_load_of_the_cones_moving_together() {
    // The studio's BEM job drives every cone at once and writes
    // za.cone = F_group / A_group², which for N identical in-phase cones
    // with self Zs and mutual Zm is (Zs + (N−1)·Zm)/N. Every cone must see
    // that value for every cone pair to recover the matrix solve.
    let d = doubled(&base(BoxType::Vented), Wiring::Parallel, Polarity::Normal);
    let a = (130e-4 / PI).sqrt();
    let sweep = geomspace(d.sim.f_lo, d.sim.f_hi, d.sim.n);
    let pair = |z: Complex64| [z.re, z.im];
    let zm = |f: f64| monopole_mutual(f, 0.18);
    let zcp = |f: f64| monopole_mutual(f, 0.22);
    // Grid nodes on sweep points, starting above the sweep (and in the
    // first case ending below it): in range both sides are exact; below
    // the table both scale as Re ∝ f², Im ∝ f; above it both fall back to
    // isolated pistons. The grouped cone–port term keeps its old interp_z
    // extrapolation above the table (single-driver results are frozen),
    // so the case with a cone–port term ends at the sweep's end.
    for (grid, port_coupling) in [(&sweep[20..sweep.len() - 20], false), (&sweep[20..], true)] {
        let mut m = piston_matrix(grid, a, 2, true, d.sim.distance);
        let mx = m.matrix.as_mut().unwrap();
        mx.za[0][1] = grid.iter().map(|&f| pair(zm(f))).collect();
        mx.za[1][0] = mx.za[0][1].clone();
        if port_coupling {
            for k in 0..2 {
                mx.za[k][2] = grid.iter().map(|&f| pair(zcp(f))).collect();
                mx.za[2][k] = mx.za[k][2].clone();
            }
        }
        let mut grouped = as_legacy(&m);
        let grouped_cone: Vec<[f64; 2]> = grid.iter().map(|&f| pair((piston_za(f, a) + zm(f)) * 0.5)).collect();
        grouped.za.cone = grouped_cone.clone();
        grouped.za.cone_port = port_coupling.then(|| grid.iter().map(|&f| pair(zcp(f))).collect());
        let what = format!("grouped vs matrix, cone–port {port_coupling}");
        let rm = solve(&d, Load::Tabulated(m)).unwrap();
        let rg = solve(&d, Load::Tabulated(grouped)).unwrap();
        assert!(rg.notes.iter().any(|s| s.contains("grouped cone")), "{:?}", rg.notes);
        assert_same_response(&rm, &rg, &what);
        for k in 0..sweep.len() {
            assert!((rm.excursion_mm[k] / rg.excursion_mm[k] - 1.0).abs() < 1e-9, "{what}");
        }
        // Reading za.cone as a self term with no cone–cone coupling (each
        // cone sees only (Zs + Zm)/2) is a different answer.
        let mut selfs_only = piston_matrix(grid, a, 2, true, d.sim.distance);
        for k in 0..2 {
            selfs_only.matrix.as_mut().unwrap().za[k][k] = grouped_cone.clone();
        }
        let r0 = solve(&d, Load::Tabulated(selfs_only)).unwrap();
        let worst = rm.spl.iter().zip(&r0.spl).map(|(x, y)| (x - y).abs()).fold(0.0, f64::max);
        assert!(worst > 0.15, "{what}: {worst}");
    }
}

/// Two-radiator matrix on 100 and 400 Hz with self terms `s` and mutual
/// terms `m01` (row 0, column 1) and `m10`.
fn two_point_matrix(s: [[f64; 2]; 2], m01: [[f64; 2]; 2], m10: [[f64; 2]; 2]) -> RadiationTable {
    RadiationTable {
        frequencies: vec![100.0, 400.0],
        distance_m: 1.0,
        matrix: Some(RadiationMatrix {
            names: vec!["cone0".into(), "cone1".into()],
            za: vec![vec![s.to_vec(), m01.to_vec()], vec![m10.to_vec(), s.to_vec()]],
            h_axis: vec![vec![[0.0, 1.0]; 2]; 2],
        }),
        ..RadiationTable::default()
    }
}

fn z_close(got: Complex64, want: Complex64, what: &str) {
    assert!((got - want).norm() < 1e-12 * want.norm().max(1.0), "{what}: {got} vs {want}");
}

#[test]
fn mutual_terms_interpolate_as_plain_complex_values_in_log_f() {
    // Mutual 1+2j at 100 Hz and 3−4j at 400 Hz. 200 Hz is halfway in log f.
    let s = [[10.0, 20.0], [160.0, 80.0]];
    let m = [[1.0, 2.0], [3.0, -4.0]];
    let t = two_point_matrix(s, m, m);
    let z = |r: f64, i: f64| Complex64::new(r, i);
    // In range: plain complex, linear in log f (not Re/f², Im/f, which
    // would give 2.375 − 1j).
    z_close(t.matrix_za(0, 1, 200.0), z(2.0, -1.0), "mutual at 200 Hz");
    z_close(t.matrix_za(1, 0, 200.0), z(2.0, -1.0), "mutual at 200 Hz, reversed");
    let w = (150f64 / 100.0).ln() / 4f64.ln();
    z_close(t.matrix_za(0, 1, 150.0), z(1.0 + 2.0 * w, 2.0 - 6.0 * w), "mutual at 150 Hz");
    z_close(t.matrix_za(0, 1, 100.0), z(1.0, 2.0), "mutual on the first node");
    z_close(t.matrix_za(0, 1, 400.0), z(3.0, -4.0), "mutual on the last node");
    // Below the table: Re ∝ f², Im ∝ f from the first point.
    z_close(t.matrix_za(0, 1, 50.0), z(0.25, 1.0), "mutual at 50 Hz");
    z_close(t.matrix_za(0, 1, 20.0), z(0.04, 0.4), "mutual at 20 Hz");
    // Above the table: zero.
    z_close(t.matrix_za(0, 1, 400.5), z(0.0, 0.0), "mutual at 400.5 Hz");
    z_close(t.matrix_za(0, 1, 800.0), z(0.0, 0.0), "mutual at 800 Hz");
    // Diagonals keep interp_z: Re/f² and Im/f linear in log f, so
    // 10/1e4 and 160/16e4 both give Re = 1e-3·f², 20/100 and 80/400 Im = 0.2·f.
    z_close(t.matrix_za(0, 0, 200.0), z(40.0, 40.0), "self at 200 Hz");
    z_close(t.matrix_za(1, 1, 800.0), z(640.0, 160.0), "self at 800 Hz (extrapolated)");
    z_close(t.matrix_za(0, 0, 50.0), z(2.5, 10.0), "self at 50 Hz");
    // Reciprocity: the two directions are averaged.
    let t = two_point_matrix(s, m, [[3.0, 0.0], [1.0, 0.0]]);
    z_close(t.matrix_za(0, 1, 200.0), z(2.0, -0.5), "averaged mutual at 200 Hz");
    z_close(t.matrix_za(1, 0, 200.0), z(2.0, -0.5), "averaged mutual at 200 Hz, reversed");
}

#[test]
fn matrix_asymmetry_is_relative_to_the_larger_term_with_a_floor() {
    let s = [[1e3, 0.0], [1e3, 0.0]];
    // 1.3 vs 0.7: 0.6 / 1.3 apart, well above the 1 % floor of 1e3.
    let t = two_point_matrix([[100.0, 0.0], [100.0, 0.0]], [[1.3, 0.0], [1.3, 0.0]], [[0.7, 0.0], [0.7, 0.0]]);
    let (rel, a, b) = t.matrix_asymmetry().unwrap();
    assert!((rel - 0.6 / 1.3).abs() < 1e-12, "{rel}");
    assert_eq!((a.as_str(), b.as_str()), ("cone0", "cone1"));
    // A mutual term passing through zero: 1e-3 vs 0 would be 100 % apart,
    // but the floor 0.01·√(|Za_00||Za_11|) = 10 makes it 1e-4.
    let t = two_point_matrix(s, [[1e-3, 0.0], [5.0, 0.0]], [[0.0, 0.0], [5.0, 0.0]]);
    let (rel, _, _) = t.matrix_asymmetry().unwrap();
    assert!((rel - 1e-4).abs() < 1e-15, "{rel}");
    // Symmetric: zero.
    let t = two_point_matrix(s, [[2.0, 1.0], [5.0, 0.0]], [[2.0, 1.0], [5.0, 0.0]]);
    assert_eq!(t.matrix_asymmetry().unwrap().0, 0.0);
}

#[test]
fn mutual_terms_couple_the_cones() {
    // Two identical cones moving together with self Z and mutual M load
    // each other like one cone with Z + M in half the box.
    let one = base(BoxType::Closed);
    let two = doubled(&one, Wiring::Parallel, Polarity::Normal);
    let a = (130e-4 / PI).sqrt();
    let freqs = geomspace(one.sim.f_lo, one.sim.f_hi, one.sim.n);
    let pair = |z: Complex64| [z.re, z.im];
    let mutual = |f: f64| {
        let k = 2.0 * PI * f / C;
        let d = 0.17;
        Complex64::new(0.0, 2.0 * PI * f * RHO) * Complex64::from_polar(1.0, -k * d) / (2.0 * PI * d)
    };
    let mut m = piston_matrix(&freqs, a, 2, false, one.sim.distance);
    let mx = m.matrix.as_mut().unwrap();
    // Asymmetric on purpose: the solver averages the two directions.
    mx.za[0][1] = freqs.iter().map(|&f| pair(mutual(f) * 1.3)).collect();
    mx.za[1][0] = freqs.iter().map(|&f| pair(mutual(f) * 0.7)).collect();
    let r2 = solve(&two, Load::Tabulated(m.clone())).unwrap();
    assert!(r2.notes.iter().any(|s| s.contains("not reciprocal")), "{:?}", r2.notes);
    let mut single = piston_matrix(&freqs, a, 1, false, one.sim.distance);
    single.matrix.as_mut().unwrap().za[0][0] = freqs.iter().map(|&f| pair(piston_za(f, a) + mutual(f))).collect();
    let r1 = solve(&one, Load::Tabulated(single)).unwrap();
    for k in 0..freqs.len() {
        db_close(r2.spl[k], r1.spl[k] + 20.0 * 2f64.log10(), 1e-9, "spl");
        db_close(r2.spl_bem.as_ref().unwrap()[k].unwrap(), r1.spl_bem.as_ref().unwrap()[k].unwrap() + 20.0 * 2f64.log10(), 1e-9, "spl_bem");
        assert!((r2.excursion_mm[k] / r1.excursion_mm[k] - 1.0).abs() < 1e-9);
    }
    // Without the mutual term the answer differs.
    let r0 = solve(&two, Load::Tabulated(piston_matrix(&freqs, a, 2, false, one.sim.distance))).unwrap();
    assert!(r0.spl.iter().zip(&r2.spl).any(|(a, b)| (a - b).abs() > 0.1));
}

#[test]
fn radiation_matrix_validation() {
    let d = doubled(&base(BoxType::Vented), Wiring::Parallel, Polarity::Normal);
    let grid = geomspace(25.0, 1500.0, 8);
    let a = 0.064;
    // A matrix-only table needs no grouped terms and round-trips through JSON.
    let m = piston_matrix(&grid, a, 2, true, 1.0);
    let back: RadiationTable = serde_json::from_str(&serde_json::to_string(&m).unwrap()).unwrap();
    assert!(back.validate().is_ok());
    assert!(solve(&d, Load::Tabulated(back)).is_ok());
    // Legacy JSON (no matrix) still parses.
    let legacy: RadiationTable = serde_json::from_str(&serde_json::to_string(&as_legacy(&m)).unwrap()).unwrap();
    assert!(legacy.matrix.is_none() && legacy.validate().is_ok());
    let err = |t: RadiationTable| solve(&d, Load::Tabulated(t)).unwrap_err();
    // Slot 1 has no row.
    assert!(err(piston_matrix(&grid, a, 1, true, 1.0)).contains("no `cone1`"));
    let mut t = m.clone();
    t.matrix.as_mut().unwrap().names[2] = "vent".into();
    assert!(err(t).contains("`cone<k>` or `port`"));
    let mut t = m.clone();
    t.matrix.as_mut().unwrap().names[1] = "cone0".into();
    assert!(err(t).contains("twice"));
    let mut t = m.clone();
    t.matrix.as_mut().unwrap().za[1].pop();
    assert!(err(t).contains("3 × 3"));
    let mut t = m.clone();
    t.matrix.as_mut().unwrap().za[0][1].pop();
    assert!(err(t).contains("matrix.za[cone0][cone1] has 7 values"));
    let mut t = m.clone();
    t.matrix.as_mut().unwrap().h_axis.pop();
    assert!(err(t).contains("h_axis has 2 rows"));
    // Without a matrix the grouped cone terms are required.
    let mut t = m;
    t.matrix = None;
    assert!(err(t).contains("za.cone has 0 values"));
}

#[test]
fn design_validation_for_slots() {
    let one = base(BoxType::Closed);
    let mut d = doubled(&one, Wiring::Series, Polarity::Normal);
    d.drivers[1].filter = DriverFilter::Lowpass { fc: 300.0, order: 2 };
    assert!(solve(&d, Load::Lumped).unwrap_err().contains("series wiring"));
    let mut d = doubled(&one, Wiring::Parallel, Polarity::Normal);
    d.drivers[1].filter = DriverFilter::Lowpass { fc: 300.0, order: 5 };
    assert!(solve(&d, Load::Lumped).unwrap_err().contains("drivers.1.filter.order"));
    d.drivers[1].filter = DriverFilter::None;
    d.drivers[1].driver.re = 0.0;
    assert!(solve(&d, Load::Lumped).unwrap_err().contains("drivers.1.driver.re"));
    let mut d = one.clone();
    d.drivers = vec![one.drivers[0].clone(); 5];
    assert!(solve(&d, Load::Lumped).unwrap_err().contains("1 to 4 drivers"));
    d.drivers.clear();
    assert!(solve(&d, Load::Lumped).is_err());
}

#[test]
fn mixed_drivers_and_filters_solve() {
    // 2.5-way style: a full-range driver and a low-passed woofer of a
    // different model, inverted, with a series inductor on the first.
    let mut d = presets::two_woofer_vented();
    d.drivers[0].filter = DriverFilter::SeriesInductor { l_mh: 0.5, r_ohm: 0.2 };
    d.drivers[1].driver = presets::closed_10l().drivers[0].driver.clone();
    d.drivers[1].filter = DriverFilter::Lowpass { fc: 400.0, order: 2 };
    d.drivers[1].polarity = Polarity::Inverted;
    d.sync();
    assert!(d.validate().is_ok(), "{:?}", d.validate());
    let r = solve(&d, Load::Lumped).unwrap();
    assert_eq!(r.drivers_si.len(), 2);
    assert_ne!(r.drivers_si[0], r.drivers_si[1]);
    assert!(r.spl.iter().chain(r.z_mag.iter()).all(|v| v.is_finite()));
    // Legacy fields: ud is the sum, excursion the larger of the two.
    for k in 0..r.freqs.len() {
        let s = [0, 1].map(|j| r.drivers[j].ud[k]);
        assert!((r.ud[k][0] - s[0][0] - s[1][0]).abs() <= 1e-12 * r.ud[k][0].hypot(r.ud[k][1]) + 1e-18);
        assert_eq!(r.excursion_mm[k], r.drivers[0].excursion_mm[k].max(r.drivers[1].excursion_mm[k]));
    }
    // The low-passed woofer falls away above its cut-off.
    let at = |f: f64| r.freqs.iter().position(|&x| x >= f).unwrap();
    assert!(r.drivers[1].spl[at(1600.0)] < r.drivers[0].spl[at(1600.0)] - 15.0);
    let c = r.coupling.as_ref().unwrap();
    assert_eq!(c.drivers.len(), 2);
    assert_eq!(c.drivers[1].sign, -1.0);
}

#[test]
fn two_woofer_preset() {
    let d = presets::two_woofer_vented();
    assert_eq!(d.name, "2 × RS180 vented");
    assert!(presets::all().iter().any(|p| p.name == d.name));
    assert_eq!(d.drivers.len(), 2);
    assert!(d.validate().is_ok(), "{:?}", d.validate());
    assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
    let mut s = d.clone();
    s.sync();
    assert_eq!(s, d, "the preset is synced");
    let r = solve(&d, Load::Lumped).unwrap();
    assert_eq!(r.drivers.len(), 2);
    assert!(r.derived.f3.is_some());
    // Two 8 Ω drivers in parallel: a 4 Ω load.
    assert!(r.derived.z_min > 3.0 && r.derived.z_min < 6.0, "{}", r.derived.z_min);
    assert!(r.warnings.is_empty(), "{:?}", r.warnings);
}
