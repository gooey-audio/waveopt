//! Lumped model, tuner and calibration against closed forms and synthetic data.

use std::f64::consts::PI;

use horn_geometry::ocarina::design::{Chart, Measurement, OcarinaDesign};
use horn_geometry::ocarina::{presets, speed_of_sound};
use horn_ocarina::model::{self, cents, hole_conductance, Coeffs};
use horn_ocarina::{calibrate, predict, ream_advice, tune, Source};

#[test]
fn single_opening_matches_closed_form() {
    let d = presets::pendant4();
    let g = d.geometry();
    let c = Coeffs::of(&d);
    let p = predict(&d);
    // All closed: the window alone.
    let a = g.voicing.area;
    let gw = a / (g.voicing.neck + d.model.kappa * d.model.beta_window * a.sqrt());
    let f = speed_of_sound(d.tuning.temperature_c) * 1000.0 / (2.0 * PI) * (gw / g.volume).sqrt();
    assert!((p.notes[0].hz - f).abs() < 1e-9 * f);
    // Conductance grows with diameter, falls with wall.
    assert!(hole_conductance(6.0, 2.0, &c) > hole_conductance(5.0, 2.0, &c));
    assert!(hole_conductance(6.0, 3.0, &c) < hole_conductance(6.0, 2.0, &c));
    assert!((model::diameter_for(hole_conductance(5.3, 2.0, &c), 2.0, &c) - 5.3).abs() < 1e-9);
}

#[test]
fn pitch_rises_with_holes_and_falls_with_volume() {
    let mut d = presets::inline7();
    let p = predict(&d);
    for w in p.notes.windows(2) {
        assert!(w[1].hz > w[0].hz, "{} !> {}", w[1].hz, w[0].hz);
    }
    d.body.scale *= 1.1;
    let q = predict(&d);
    assert!(q.notes[0].hz < p.notes[0].hz);
}

fn assert_tuned(d: &OcarinaDesign, tol: f64) {
    let (t, r) = tune(d).unwrap();
    assert!(r.max_error < tol, "{}: max {:.2} c, limits {:?}, advice {:?}", d.name, r.max_error, r.limits, r.advice);
    let h = &t.tuning;
    for hole in &t.holes {
        assert!(hole.diameter >= h.d_min - 1e-9 && hole.diameter <= h.d_max + 1e-9);
    }
}

#[test]
fn linear_charts_tune_exactly() {
    // Quantised to 0.1 mm, so a couple of cents remain.
    assert_tuned(&presets::inline7(), 4.0);
    assert_tuned(&presets::pendant6(), 4.0);
}

#[test]
fn english_four_hole_is_close() {
    // One size per hole cannot hit all eight notes: the minimax limit is
    // ±12 c and least squares spreads it a little wider.
    assert_tuned(&presets::pendant4(), 16.0);
}

#[test]
fn tuner_round_trip_recovers_diameters() {
    let mut d = presets::inline7();
    d.tuning.quantize = 0.0;
    let (t, _) = tune(&d).unwrap();
    // Re-target the tuned design's own pitches after perturbing it.
    let mut p = t.clone();
    for h in &mut p.holes {
        h.diameter *= 1.15;
    }
    p.body.scale *= 0.93;
    let (back, r) = tune(&p).unwrap();
    assert!(r.max_error < 0.1, "{}", r.max_error);
    for (a, b) in back.holes.iter().zip(&t.holes) {
        assert!((a.diameter - b.diameter).abs() < 0.01, "{} vs {}", a.diameter, b.diameter);
    }
    assert!((back.body.scale - t.body.scale).abs() < 1e-3);
}

#[test]
fn tuner_reports_bounds() {
    let mut d = presets::inline7();
    d.tuning.d_max = 3.5;
    let (_, r) = tune(&d).unwrap();
    assert!(r.max_error > 5.0);
    assert!(r.limits.iter().any(|l| l.contains("maximum")), "{:?}", r.limits);
}

/// Pretend to print `d` with holes `shift` mm too big, a jet that plays
/// `offset` cents sharp and end corrections `kappa`× the model's.
fn synthetic_measurements(d: &OcarinaDesign, shift: f64, kappa: f64, offset: f64, noise: &[f64]) -> Vec<Measurement> {
    let ev = model::Evaluator::new(d);
    let mut c = Coeffs::of(d);
    c.d_shift = shift;
    c.kappa = kappa;
    c.cents_offset = offset;
    let diam: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
    ev.fingerings
        .iter()
        .enumerate()
        .map(|(k, f)| Measurement { fingering: k, hz: ev.pitch(k, &diam, ev.geometry.volume, &c) * 2f64.powf(noise[k % noise.len()] / 1200.0), open: f.open.clone() })
        .collect()
}

/// Played pitch of `d` printed by a printer whose holes come out `bias` mm
/// off the nominal size and whose instrument plays with `kappa`, `offset`.
fn played(d: &OcarinaDesign, bias: f64, kappa: f64, offset: f64) -> Vec<f64> {
    let ev = model::Evaluator::new(d);
    let mut c = Coeffs::of(d);
    // Nominal print = design − model bias; the printer adds its true bias.
    c.d_shift = bias - d.model.d_bias;
    c.kappa = kappa;
    c.cents_offset = offset;
    let diam: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
    (0..ev.fingerings.len()).map(|k| ev.pitch(k, &diam, ev.geometry.volume, &c)).collect()
}

#[test]
fn played_calibration_tunes_the_next_print() {
    let (bias, kappa, offset) = (-0.25, 1.1, 35.0);
    let (mut d, _) = tune(&presets::inline7()).unwrap();
    d.calibration.measurements = synthetic_measurements(&d, bias, kappa, offset, &[1.5, -2.0, 0.5, 2.5, -1.0]);
    let cal = calibrate(&d, Source::Played).unwrap();
    assert!(cal.rms_after < 3.0 && cal.rms_before > 20.0, "{} {}", cal.rms_before, cal.rms_after);
    // The second print, tuned with the fitted model, plays in tune.
    let (next, _) = tune(&cal.design).unwrap();
    let ev = model::Evaluator::new(&next);
    for (k, f) in played(&next, bias, kappa, offset).iter().enumerate() {
        let e = cents(*f, ev.fingerings[k].target_hz);
        assert!(e.abs() < 6.0, "{}: {e:+.1} c", ev.fingerings[k].note);
    }
}

#[test]
fn bem_calibration_fits_window_and_offsets() {
    let (mut d, _) = tune(&presets::pendant6()).unwrap();
    let ev = model::Evaluator::new(&d);
    let mut c = Coeffs::of(&d);
    c.beta = 1.7;
    c.cents_offset = 0.0;
    let diam: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
    d.calibration.bem = ev.fingerings.iter().enumerate().map(|(k, f)| Measurement { fingering: k, hz: ev.pitch(k, &diam, ev.geometry.volume, &c), open: f.open.clone() }).collect();
    let cal = calibrate(&d, Source::Bem).unwrap();
    let beta = cal.params.iter().find(|p| p.name == "beta_window").unwrap().value;
    assert!((beta - 1.7).abs() < 0.05, "{beta}");
    assert!(cal.offsets_cents.iter().all(|o| o.abs() < 1.0));
}

#[test]
fn ream_advice_enlarges_flat_holes() {
    let (d, _) = tune(&presets::inline7()).unwrap();
    // Printed holes came out 0.4 mm small: every note but the lowest is flat.
    let advice = ream_advice(&d, -0.4);
    assert_eq!(advice.len(), d.holes.len());
    for a in &advice {
        assert!(a.cents_now < 0.0, "{} {}", a.note, a.cents_now);
        let drill = a.drill_to.expect("flat hole gets a drill size");
        assert!(drill > a.current && (drill - (a.current + 0.4)).abs() < 0.1, "{} → {drill}", a.current);
    }
}

#[test]
fn english_chart_uses_four_holes() {
    let d = presets::pendant4();
    assert_eq!(d.tuning.chart, Chart::English4);
    let p = predict(&d);
    assert_eq!(p.notes.len(), 8);
    assert_eq!(p.notes[7].note, "C6");
    let _ = cents(1.0, 1.0);
}

#[test]
fn lydian_and_mixolydian_tune() {
    use horn_geometry::ocarina::design::Scale;
    for p in [presets::pendant4(), presets::pendant6(), presets::inline7()] {
        let tol = if p.tuning.chart == Chart::English4 { 14.0 } else { 4.0 };
        for s in [Scale::Lydian, Scale::Mixolydian] {
            let mut d = p.clone();
            d.tuning.scale = s;
            assert_tuned(&d, tol);
        }
    }
}
