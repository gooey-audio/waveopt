//! Tweeters and active crossovers (full-range plan F1): active filter
//! transfers, sealed driver chambers and the 2-way preset.

use horn_geometry::enclosure::design::*;
use horn_geometry::enclosure::{drivers, presets};
use horn_lem::circuit::{butterworth_highpass, butterworth_lowpass, filter_transfer, section};
use horn_lem::{solve, Load};
use num_complex::Complex64;

fn active(hp: Option<FilterSection>, lp: Option<FilterSection>) -> DriverFilter {
    DriverFilter::Active { hp, lp, gain_db: 0.0, delay_ms: 0.0 }
}

fn lr(fc: f64, order: u32) -> Option<FilterSection> {
    Some(FilterSection { fc, order, alignment: Alignment::LinkwitzRiley })
}

/// The same woofer twice on an infinite baffle: no box and (lumped load)
/// no mutual radiation, so each slot's pressure is its filter times the
/// single driver's.
fn pair(f0: DriverFilter, f1: DriverFilter, invert_second: bool) -> (EnclosureDesign, EnclosureDesign) {
    let single = presets::infinite_baffle();
    let mut d = single.clone();
    let mut s1 = d.drivers[0].clone();
    s1.y -= 200.0;
    s1.filter = f1;
    if invert_second {
        s1.polarity = Polarity::Inverted;
    }
    d.drivers[0].filter = f0;
    d.drivers.push(s1);
    d.sim.f_hi = 20000.0;
    d.sync();
    let mut one = single;
    one.sim.f_hi = 20000.0;
    (d, one)
}

#[test]
fn highpass_is_the_lowpass_mirrored() {
    for n in 1..=4 {
        for x in [0.1, 0.5, 1.0, 2.0, 10.0] {
            let (h, l) = (butterworth_highpass(x, n), butterworth_lowpass(1.0 / x, n));
            assert!((h.norm() - l.norm()).abs() < 1e-12, "order {n} x {x}");
        }
        assert!((butterworth_highpass(1.0, n).norm() - 0.5f64.sqrt()).abs() < 1e-12);
        assert!((butterworth_highpass(1e3, n).norm() - 1.0).abs() < 1e-5);
    }
    // Linkwitz–Riley: −6 dB at fc; high and low in phase there (LR2: opposite).
    for (order, sign) in [(2, -1.0), (4, 1.0), (8, 1.0)] {
        let h = section(1.0, order, Alignment::LinkwitzRiley, true);
        let l = section(1.0, order, Alignment::LinkwitzRiley, false);
        assert!((h.norm() - 0.5).abs() < 1e-12 && (l.norm() - 0.5).abs() < 1e-12, "LR{order}");
        assert!((h - sign * l).norm() < 1e-12, "LR{order}: {h} vs {l}");
    }
}

#[test]
fn gain_and_delay() {
    let w = 2.0 * std::f64::consts::PI * 1000.0;
    let t = filter_transfer(&DriverFilter::Active { hp: None, lp: None, gain_db: -6.0, delay_ms: 0.25 }, w);
    assert!((t.norm() - 10f64.powf(-0.3)).abs() < 1e-12);
    // 0.25 ms at 1 kHz is a quarter period: −90°.
    assert!((t.arg() + std::f64::consts::FRAC_PI_2).abs() < 1e-12);
}

#[test]
fn lr4_crossover_of_identical_drivers_sums_flat() {
    let (d, one) = pair(active(None, lr(1000.0, 4)), active(lr(1000.0, 4), None), false);
    let (r, s) = (solve(&d, Load::Lumped).unwrap(), solve(&one, Load::Lumped).unwrap());
    for (k, f) in r.freqs.iter().enumerate() {
        assert!((r.spl[k] - s.spl[k]).abs() < 0.01, "{f:.0} Hz: {} vs {}", r.spl[k], s.spl[k]);
    }
    // Each branch is −6 dB at the crossover.
    let k = r.freqs.iter().position(|&f| f >= 1000.0).unwrap();
    let f = r.freqs[k];
    let want = 20.0 * filter_transfer(&active(None, lr(1000.0, 4)), 2.0 * std::f64::consts::PI * f).norm().log10();
    assert!((r.drivers[0].spl[k] - s.spl[k] - want).abs() < 1e-6);
}

#[test]
fn lr2_sums_flat_with_the_tweeter_inverted() {
    let (d, one) = pair(active(None, lr(1500.0, 2)), active(lr(1500.0, 2), None), true);
    let (r, s) = (solve(&d, Load::Lumped).unwrap(), solve(&one, Load::Lumped).unwrap());
    let worst = r.spl.iter().zip(&s.spl).map(|(a, b)| (a - b).abs()).fold(0.0, f64::max);
    assert!(worst < 0.01, "{worst}");
    // In phase it notches at the crossover.
    let (d, _) = pair(active(None, lr(1500.0, 2)), active(lr(1500.0, 2), None), false);
    let r = solve(&d, Load::Lumped).unwrap();
    let k = r.freqs.iter().position(|&f| f >= 1500.0).unwrap();
    assert!(s.spl[k] - r.spl[k] > 20.0, "{}", s.spl[k] - r.spl[k]);
}

#[test]
fn a_sealed_tweeter_does_not_see_the_box() {
    let d = presets::two_way_vented();
    let r = solve(&d, Load::Lumped).unwrap();
    // The same box with a different tuning and volume: the tweeter is unchanged.
    let mut e = d.clone();
    e.box_.port.length = Some(e.box_.port.length.unwrap() * 0.5);
    e.cabinet.depth += 60.0;
    e.sync();
    let r2 = solve(&e, Load::Lumped).unwrap();
    assert!(r.drivers[0].spl.iter().zip(&r2.drivers[0].spl).any(|(a, b)| (a - b).abs() > 0.5), "the woofer must change");
    for (a, b) in r.drivers[1].spl.iter().zip(&r2.drivers[1].spl) {
        assert!((a - b).abs() < 1e-9);
    }
    // ...and equals the tweeter alone on an infinite baffle.
    let mut alone = d.clone();
    alone.drivers = vec![d.drivers[1].clone()];
    alone.box_.box_type = BoxType::InfiniteBaffle;
    alone.mirror_slot0();
    let ra = solve(&alone, Load::Lumped).unwrap();
    for (a, b) in r.drivers[1].spl.iter().zip(&ra.spl) {
        assert!((a - b).abs() < 1e-9);
    }
    // The bass figures come from the woofer, not the 1.35 kHz tweeter.
    assert!(r.derived.f3.unwrap() < 60.0, "{:?}", r.derived.f3);
    assert!((r.derived.alpha - r.drivers_si[0].vas / (r.derived.vb_eff * 1e-3)).abs() < 1e-9);
}

#[test]
fn a_box_slot_with_the_same_driver_does_see_it() {
    let d = presets::two_way_vented();
    let mut e = d.clone();
    e.drivers[1].chamber = Chamber::Box;
    let (r, r2) = (solve(&d, Load::Lumped).unwrap(), solve(&e, Load::Lumped).unwrap());
    let diff = r.drivers[1].excursion_mm.iter().zip(&r2.drivers[1].excursion_mm).map(|(a, b)| (a - b).abs() / a.max(1e-12)).fold(0.0, f64::max);
    assert!(diff > 1e-3, "{diff}");
}

#[test]
fn a_highpass_cuts_the_tweeter_power_at_its_slope() {
    let d = presets::two_way_vented();
    let r = solve(&d, Load::Lumped).unwrap();
    let p = &r.drivers[1].power_w;
    let at = |f: f64| {
        let k = r.freqs.iter().position(|&x| x >= f).unwrap();
        let (f0, f1) = (r.freqs[k - 1], r.freqs[k]);
        let t = (f / f0).ln() / (f1 / f0).ln();
        (p[k - 1].ln() + t * (p[k].ln() - p[k - 1].ln())).exp()
    };
    // LR4: |H|² falls 48 dB/oct well below fc (the coil is about Re there).
    let ratio = at(200.0) / at(100.0);
    assert!((ratio / 256.0 - 1.0).abs() < 0.15, "{ratio}");
    // The tweeter's thermal limit is checked per frequency: max SPL is finite everywhere.
    assert!(r.max_spl.iter().all(|x| x.is_finite()));
}

#[test]
fn tweeter_presets_reproduce_their_sensitivity() {
    for (name, spl) in [("Dayton Audio ND25FA-4", 90.0), ("Dayton Audio DC28F-8", 89.0)] {
        let p = drivers::by_name(name).unwrap();
        let mut d = presets::infinite_baffle();
        d.drivers = vec![DriverSlot { driver: p.driver.clone(), chamber: Chamber::Sealed, ..DriverSlot::default() }];
        d.mirror_slot0();
        d.sim.f_hi = 20000.0;
        let r = solve(&d, Load::Lumped).unwrap();
        // 2.83 V into Re, half space, as horn-lem defines it.
        let re = p.driver.re;
        let s = r.derived.sensitivity_1w_db + 10.0 * (2.83f64 * 2.83 / re).log10();
        assert!((s - spl).abs() < 1e-9, "{name}: {s}");
        assert!(p.driver.vas.unwrap() > 0.0 && p.driver.vas.unwrap() < 0.1, "{name}: Vas {:?} L", p.driver.vas);
    }
}

#[test]
fn active_filters_round_trip_and_validate() {
    let d = presets::two_way_vented();
    let s = serde_json::to_string(&d).unwrap();
    assert!(s.contains(r#""chamber":"sealed""#) && s.contains(r#""kind":"active""#), "{s}");
    let back: EnclosureDesign = serde_json::from_str(&s).unwrap();
    assert_eq!(back, d);
    // A box slot does not write `chamber`, so old designs serialise as before.
    let v = serde_json::to_value(presets::vented_20l()).unwrap();
    assert!(v["drivers"][0].get("chamber").is_none());
    // Defaults: alignment Butterworth, no gain, no delay.
    let f: DriverFilter = serde_json::from_str(r#"{"kind":"active","hp":{"fc":2000,"order":2}}"#).unwrap();
    assert_eq!(f, DriverFilter::Active { hp: Some(FilterSection { fc: 2000.0, order: 2, alignment: Alignment::Butterworth }), lp: None, gain_db: 0.0, delay_ms: 0.0 });
    let mut bad = d.clone();
    bad.drivers[1].filter = active(lr(3000.0, 3), lr(2000.0, 4));
    let errs = bad.validate().unwrap_err().join("; ");
    assert!(errs.contains("order") && errs.contains("below the low-pass"), "{errs}");
    // Unity transfer without sections.
    assert_eq!(filter_transfer(&active(None, None), 1000.0), Complex64::new(1.0, 0.0));
}
