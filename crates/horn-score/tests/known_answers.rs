//! Known answers mirrored from python/tests/test_enclosure_score.py (the
//! ones that need no distortion/structure inputs or the Python job runner).

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{EnclosureDesign, Polarity};
use horn_geometry::enclosure::presets;
use horn_lem::{solve, Load, LemResponse};
use horn_score::dsp::{self, N_FFT};
use horn_score::{renormalised, score, Complex64, Context, Polars, Scorer, Smoothing, Target};
use serde_json::{json, Value};

fn geomspace(lo: f64, hi: f64, n: usize) -> Vec<f64> {
    (0..n).map(|i| lo * (hi / lo).powf(i as f64 / (n - 1) as f64)).collect()
}

/// The Python tests' sweep: 400 points, 10 Hz–2 kHz.
fn fgrid() -> Vec<f64> {
    geomspace(10.0, 2000.0, 400)
}

/// 4th-order Butterworth highpass with its −3 dB point at f3.
fn b4(f: f64, f3: f64) -> Complex64 {
    let s = Complex64::new(0.0, f / f3);
    s.powi(4) / (s.powi(4) + 2.6131259 * s.powi(3) + 3.4142136 * s * s + 2.6131259 * s + 1.0)
}

fn b4_ctx(f3: f64) -> Context {
    let f = fgrid();
    let p = f.iter().map(|&v| b4(v, f3)).collect();
    Context::new(f, p)
}

fn ramp(x: f64, good: f64, bad: f64) -> f64 {
    ((x - bad) / (good - bad)).clamp(0.0, 1.0)
}

fn fig(s: &Value, k: &str) -> f64 {
    s["figures"][k].as_f64().unwrap_or(f64::NAN)
}

fn sub(s: &Value, k: &str) -> f64 {
    s["subscores"][k].as_f64().unwrap_or(f64::NAN)
}

fn sc(s: &Value, name: &str) -> f64 {
    s["scores"][name]["score"].as_f64().unwrap_or(f64::NAN)
}

#[track_caller]
fn close(a: f64, b: f64, tol: f64) {
    assert!((a - b).abs() <= tol, "{a} vs {b} (tol {tol})");
}

fn run(ctx: &Context, scorer: Scorer) -> Value {
    score(ctx, scorer).expect("score")
}

/// Closed-form group delay (ms) of an all-pole response with zeros at the
/// origin: Σ σ/((ω − β)² + σ²) over the poles −σ + jβ.
fn pole_group_delay_ms(f: f64, poles: &[Complex64]) -> f64 {
    let w = 2.0 * PI * f;
    1e3 * poles.iter().map(|p| -p.re / ((w - p.im).powi(2) + p.re * p.re)).sum::<f64>()
}

fn b4_poles(f3: f64) -> Vec<Complex64> {
    (0..4).map(|k| 2.0 * PI * f3 * Complex64::from_polar(1.0, PI * (2 * k + 5) as f64 / 8.0)).collect()
}

fn lem(d: &EnclosureDesign) -> LemResponse {
    solve(d, Load::Lumped).expect("lumped solve")
}

fn preset(name: &str) -> EnclosureDesign {
    presets::by_name(name).expect("preset")
}

fn score_lem(d: &EnclosureDesign, target: Target, drive_v: Option<f64>) -> Value {
    let mut ctx = Context::from_lem(&lem(d), d, None, target);
    ctx.drive_v = drive_v;
    run(&ctx, Scorer::Flat)
}

// ------------------------------------------------------------ known answers
#[test]
fn b4_at_40_hz_hits_the_flat_target() {
    let mut ctx = b4_ctx(40.0);
    ctx.f_res = Some(40.0);
    let s = run(&ctx, Scorer::Flat);
    close(s["figures"]["error_band_hz"][0].as_f64().unwrap_or(0.0), 80.0, 1e-9);
    assert!(fig(&s, "target_error_db") < 0.3);
    close(fig(&s, "f3_hz"), 40.0, 1.0);
    close(fig(&s, "f6_hz"), 40.0 * 3f64.powf(-1.0 / 8.0), 0.5);
    close(fig(&s, "f10_hz"), 40.0 * 9f64.powf(-1.0 / 8.0), 0.5);
    assert!(s["score"].as_f64().unwrap_or(0.0) >= 80.0 && s["verdict"] == "Excellent");
}

#[test]
fn irfft_step_of_a_second_order_highpass_matches_the_closed_form() {
    let f = fgrid();
    let (fc, q) = (50.0, 1.0 / 2f64.sqrt());
    let p: Vec<Complex64> = f.iter().map(|&v| dsp::butterworth_hp2(v, fc)).collect();
    let (t, _imp, step) = dsp::impulse_step(&f, &p, 2000.0, N_FFT);
    let w0 = 2.0 * PI * fc;
    let a = w0 / (2.0 * q);
    let wd = w0 * (1.0 - 1.0 / (4.0 * q * q)).sqrt();
    let worst = t
        .iter()
        .zip(&step)
        .filter(|(t, _)| **t >= 1e-3 && **t <= 0.3)
        .map(|(&t, s)| (s - (-a * t).exp() * ((wd * t).cos() - a / wd * (wd * t).sin())).abs())
        .fold(0.0, f64::max);
    assert!(worst < 0.02, "{worst}");
    close(t[1] - t[0], 1.0 / 8000.0, 1e-15);
    assert_eq!(t.len(), 8192);
}

#[test]
fn nbd_of_a_flat_line_is_zero_and_of_a_slope_is_an_eighth_of_it() {
    let fd: Vec<f64> = (0..).map(|i| 2f64.powf(20f64.log2() + i as f64 / 480.0)).take_while(|&f| f < 3000.0).collect();
    assert_eq!(dsp::nbd(&fd, &vec![87.0; fd.len()], 100.0, 3000.0), 0.0);
    let y: Vec<f64> = fd.iter().map(|f| 2.0 * f.log2()).collect();
    close(dsp::nbd(&fd, &y, 100.0, 3000.0), 0.25, 0.0025);
}

#[test]
fn pref_proxy_hand_case_pins_the_constant_and_lfx_units() {
    close(dsp::olive_pref(0.0, 0.0, 40.0, 1.0), 12.69 + 2.32 - 4.31 * 40f64.log10(), 1e-12);
    close(dsp::olive_pref(0.0, 0.0, 40.0, 1.0), 8.105, 0.001);
}

fn dense_grid(lo: f64, hi: f64) -> Vec<f64> {
    (0..).map(|i| 2f64.powf(lo.log2() + i as f64 / 48.0)).take_while(|&f| f < hi).collect()
}

#[test]
fn smoothness_and_tilt_of_a_line() {
    let fd = dense_grid(100.0, 3000.0);
    let y: Vec<f64> = fd.iter().map(|f| -0.5 * f.log2()).collect();
    let (sm, slope) = dsp::smoothness(&fd, &y, 100.0, 3000.0);
    close(sm, 1.0, 1e-9);
    close(slope, -0.5, 1e-9);
    let y: Vec<f64> = (0..fd.len()).map(|i| 0.1 * (i as f64).sin()).collect();
    assert!(dsp::smoothness(&fd, &y, 100.0, 3000.0).0 > 0.95);
}

#[test]
fn group_delay_threshold_values() {
    let want = [10.0, 3.333333, 3.2, 2.0, 1.0, 1.5, 2.0, 2.0];
    for (f, w) in [100.0, 300.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0].iter().zip(want) {
        close(dsp::gd_threshold_ms(*f), w, 1e-5 * w);
    }
    close(dsp::gd_threshold_ms(1000.0 * 2f64.sqrt()), 1.5, 1e-12);
}

#[test]
fn smoothing_keeps_lines_and_widens_with_erb() {
    let fd = dense_grid(20.0, 3000.0);
    let y: Vec<f64> = fd.iter().map(|f| 3.0 * f.log2()).collect();
    for kind in Smoothing::ALL {
        let s = dsp::smooth(&fd, &y, kind);
        for i in (0..fd.len()).filter(|&i| fd[i] > 100.0 && fd[i] < 1000.0) {
            close(s[i], y[i], 1e-6);
        }
    }
    assert!(dsp::smoothing_width_oct(40.0, Smoothing::Erb) > 1.0);
    close(dsp::smoothing_width_oct(10000.0, Smoothing::Erb), 1.0 / 6.0, 1e-15);
    close(dsp::smoothing_width_oct(1.0, Smoothing::Twentieth), 1.0 / 20.0, 1e-15);
    // FWHM: a unit impulse smoothed with 1/3 oct falls to half 1/6 oct away.
    let i = (0..fd.len()).min_by(|&a, &b| (fd[a] - 500.0).abs().total_cmp(&(fd[b] - 500.0).abs())).unwrap_or(0);
    let mut imp = vec![0.0; fd.len()];
    imp[i] = 1.0;
    let out = dsp::smooth(&fd, &imp, Smoothing::Third);
    close(out[i + 8] / out[i], 0.5, 0.5e-6);
}

/// 2nd-order band-pass resonance (s/Q)/(s² + s/Q + 1): −20 dB takes
/// Q·ln10/π cycles.
fn resonance(f: &[f64], f0: f64, q: f64) -> Vec<Complex64> {
    f.iter()
        .map(|&v| {
            let s = Complex64::new(0.0, v / f0);
            (s / q) / (s * s + s / q + 1.0)
        })
        .collect()
}

#[test]
fn decay_cycles_of_a_resonance_match_the_closed_form() {
    let f = fgrid();
    for (q, tol) in [(5.0, 0.35), (10.0, 0.25), (20.0, 0.2)] {
        close(dsp::decay_cycles(&f, &resonance(&f, 50.0, q), 50.0, 2000.0, N_FFT), q * 10f64.ln() / PI, tol);
    }
    // The band-pass's own ringing is the floor: a flat response reads 1.32 cycles.
    let flat = vec![Complex64::new(1.0, 0.0); f.len()];
    close(dsp::decay_cycles(&f, &flat, 50.0, 2000.0, N_FFT), 1.32, 0.02);
    assert!(dsp::decay_cycles(&f, &resonance(&f, 50.0, 10.0), 200.0, 2000.0, N_FFT) < 3.0);
}

#[test]
fn group_delay_and_its_excess_match_the_closed_form() {
    let f = fgrid();
    let p: Vec<Complex64> = f.iter().map(|&v| b4(v, 40.0)).collect();
    let poles = b4_poles(40.0);
    for (g, &v) in dsp::group_delay_ms(&f, &p).iter().zip(&f) {
        let want = pole_group_delay_ms(v, &poles);
        close(*g, want, 0.01 + 0.01 * want.abs());
    }
    // A Q = 4 highpass at 50 Hz.
    let (q, f0) = (4.0, 50.0);
    let hp: Vec<Complex64> = f
        .iter()
        .map(|&v| {
            let s = Complex64::new(0.0, v / f0);
            s * s / (s * s + s / q + 1.0)
        })
        .collect();
    let w0 = 2.0 * PI * f0;
    let poles: Vec<Complex64> = [1.0, -1.0].iter().map(|sg| Complex64::new(-w0 / (2.0 * q), sg * w0 * (1.0 - 1.0 / (4.0 * q * q)).sqrt())).collect();
    let mut ctx = Context::new(f, hp);
    ctx.f_res = Some(f0);
    let s = run(&ctx, Scorer::Flat);
    let closed = geomspace(fig(&s, "f10_hz"), 2000.0, 20000).iter().map(|&v| pole_group_delay_ms(v, &poles) / dsp::gd_threshold_ms(v)).fold(f64::NEG_INFINITY, f64::max);
    close(closed, q / PI, 0.01 * q / PI);
    close(fig(&s, "gd_excess"), closed, 0.01 * closed);
    close(fig(&s, "decay_cycles"), q * 10f64.ln() / PI, 0.4);
    let want = 0.6 * ramp(closed, 0.5, 2.0) + 0.4 * ramp(q * 10f64.ln() / PI, 2.5, 7.0);
    close(sub(&s, "time_domain"), want, 0.04);
    let exact = 0.6 * ramp(fig(&s, "gd_excess"), 0.5, 2.0) + 0.4 * ramp(fig(&s, "decay_cycles"), 2.5, 7.0);
    close(sub(&s, "time_domain"), exact, 1e-4);
}

#[test]
fn extension_mixes_the_three_crossings() {
    let (f3, f6, f10) = (50.0, 50.0 * 3f64.powf(-1.0 / 8.0), 50.0 * 9f64.powf(-1.0 / 8.0));
    let mut ctx = b4_ctx(50.0);
    ctx.target = Target::from_value(&json!({"f6_hz": 40, "f10_hz": 30})).expect("target");
    let s = run(&ctx, Scorer::Flat);
    close(fig(&s, "f3_hz"), f3, 0.1);
    close(fig(&s, "f6_hz"), f6, 0.1);
    close(fig(&s, "f10_hz"), f10, 0.1);
    let want = 0.5 * ramp(f3, 40.0, 72.0) + 0.3 * ramp(f6, 40.0, 72.0) + 0.2 * ramp(f10, 30.0, 54.0);
    close(sub(&s, "extension"), want, 0.002);
    close(want, 0.7435, 1e-4);
}

#[test]
fn ripple_of_a_log_frequency_sine_matches_the_gaussian_attenuation() {
    let (amp, per) = (3.0, 0.5);
    let fr = geomspace(10.0, 8000.0, 800);
    let p = fr.iter().map(|f| Complex64::new(10f64.powf(amp * (2.0 * PI * f.log2() / per).sin() / 20.0), 0.0)).collect();
    let hi = 80.0 * 2f64.powf(4.5);
    let mut ctx = Context::new(fr, p);
    ctx.target = Target::from_value(&json!({"band_hz": [20, hi]})).expect("target");
    let s = run(&ctx, Scorer::Flat);
    let g = |n: f64| {
        let sigma = (1.0 / n) / (2.0 * (2.0 * 2f64.ln()).sqrt());
        (-2.0 * PI * PI * sigma * sigma / (per * per)).exp()
    };
    let (pp, rough) = (2.0 * amp * g(6.0), amp * (g(12.0) - g(3.0)).abs() / 2f64.sqrt());
    close(fig(&s, "ripple_pp_db"), pp, 0.02 * pp);
    close(fig(&s, "roughness_db"), rough, 0.01 * rough);
    let want = (ramp(pp, 1.5, 8.0) * ramp(rough, 0.3, 2.0)).sqrt();
    close(sub(&s, "ripple"), want, 0.005);
    close(want, 0.429, 0.001);
}

#[test]
fn headroom_mixes_its_parts_and_renormalises() {
    let mut ctx = b4_ctx(40.0);
    let n = ctx.f.len();
    ctx.drive_v = Some(2.83);
    ctx.excursion_mm = vec![vec![2.0; n]];
    ctx.xmax_mm = vec![2.0]; // margin 0 dB → 0.5
    ctx.port_velocity_ms = Some(vec![11.0; n]); // → 0.75
    ctx.power_w = vec![vec![1.25; n]];
    ctx.pe_w = vec![1.0]; // P/Pe 1.25 → 0.25
    ctx.max_spl_db = Some(vec![98.0; n]); // 2 dB short of 100 → 0.75
    let part = run(&ctx, Scorer::Flat);
    ctx.target = Target { max_spl_db: Some(100.0), ..Target::default() };
    let full = run(&ctx, Scorer::Flat);
    close(sub(&full, "headroom"), 0.4 * 0.5 + 0.25 * 0.75 + 0.15 * 0.25 + 0.2 * 0.75, 1e-4);
    close(sub(&part, "headroom"), (0.4 * 0.5 + 0.25 * 0.75 + 0.15 * 0.25) / 0.8, 1e-4);
}

#[test]
fn f6_sp_and_lfx_without_orbits() {
    let s = run(&b4_ctx(60.0), Scorer::Preference);
    let f6 = 60.0 * 3f64.powf(-1.0 / 8.0);
    close(fig(&s, "f6_sp_hz"), f6, 0.005 * f6);
    close(fig(&s, "lfx"), (f6 / 300.0).log10(), 0.002);
    close(sub(&s, "lfx"), (120.0 / f6).log10() / 4f64.log10(), 0.003);
}

#[test]
fn summation_gate_scales_the_score_by_its_ramp() {
    let plain = run(&b4_ctx(40.0), Scorer::Flat);
    let mut ctx = b4_ctx(40.0);
    ctx.summation_db = Some(ctx.f.iter().map(|&f| if f < 79.0 { -40.0 } else { -13.0 }).collect());
    let gated = run(&ctx, Scorer::Flat);
    close(fig(&gated, "summation_db"), -13.0, 1e-12);
    close(fig(&gated, "summation_gate"), 0.5, 1e-12);
    for name in ["flat", "preference"] {
        close(sc(&gated, name), 0.5 * sc(&plain, name), 0.06);
    }
    ctx.summation_db = Some(vec![-5.0; ctx.f.len()]);
    assert_eq!(fig(&run(&ctx, Scorer::Flat), "summation_gate"), 1.0);
}

#[test]
fn weights_renormalise_to_100() {
    let (s, used) = renormalised(&[("a", Some(1.0)), ("b", Some(0.5)), ("c", None)], &[("a", 30.0), ("b", 10.0), ("c", 60.0)]);
    assert_eq!(used, vec![("a".to_string(), 75.0), ("b".to_string(), 25.0)]);
    close(s, 87.5, 1e-12);
    let d = preset("Vented 20 L");
    let lumped = score_lem(&d, Target::default(), None);
    let analytic = run(&b4_ctx(40.0), Scorer::Flat);
    for s in [&lumped, &analytic] {
        for name in ["flat", "preference"] {
            let total: f64 = s["scores"][name]["weights"].as_object().expect("weights").values().filter_map(Value::as_f64).sum();
            close(total, 100.0, 1e-9);
        }
    }
    let keys = |s: &Value| s["weights"].as_object().expect("weights").keys().cloned().collect::<Vec<_>>();
    assert_eq!(keys(&lumped), ["extension", "headroom", "ripple", "target_error", "time_domain"]);
    assert_eq!(keys(&analytic), ["extension", "ripple", "target_error", "time_domain"]);
    // The absent terms are reported as null subscores, as in Python.
    assert!(lumped["subscores"]["distortion"].is_null() && lumped["subscores"]["structure"].is_null());
    assert!(lumped["scores"]["preference"]["subscores"]["distortion"].is_null());
}

#[test]
fn headroom_follows_the_drive_level() {
    let d = preset("Vented 20 L");
    let base = score_lem(&d, Target::default(), None);
    let double = score_lem(&d, Target::default(), Some(2.0 * 2.83));
    close(fig(&double, "x_margin_db"), fig(&base, "x_margin_db") - 20.0 * 2f64.log10(), 1e-9);
    close(fig(&double, "port_velocity_ms"), 2.0 * fig(&base, "port_velocity_ms"), 1e-9);
    close(fig(&double, "power_ratio"), 4.0 * fig(&base, "power_ratio"), 1e-9);
    let want = score_lem(&d, Target { max_spl_db: Some(fig(&base, "level_db") + 6.0), ..Target::default() }, None);
    let passband = fig(&want, "drive_v") / 2.83;
    assert!(1.8 < passband && passband < 2.2, "{passband}");
    let hp = score_lem(&d, Target { highpass_hz: Some(30.0), ..Target::default() }, Some(12.0));
    assert!(fig(&hp, "x_margin_db") > fig(&score_lem(&d, Target::default(), Some(12.0)), "x_margin_db"));
}

#[test]
fn target_validation() {
    let t = Target::from_value(&json!({"kind": "tilt", "tilt_db_oct": -1.0, "band_hz": [30, 1500], "f3_hz": 38, "max_spl_db": 102})).expect("target");
    close(t.curve(500.0), 1.0, 1e-12);
    close(t.curve(2000.0), -1.0, 1e-12);
    assert_eq!(Target::from_value(&serde_json::to_value(&t).expect("json")), Ok(t.clone()));
    assert_eq!(serde_json::from_value::<Target>(serde_json::to_value(&t).expect("json")).expect("serde"), t);
    let tab = Target::from_value(&json!({"kind": "table", "points": [[100, 0], [1000, -3]]})).expect("table");
    for (f, want) in [(10.0, 0.0), (316.227766, -1.5), (5000.0, -3.0)] {
        close(tab.curve(f), want, 1e-6);
    }
    let w = Target::from_value(&json!({"weights": [[100, 200, 3]]})).expect("weights");
    assert_eq!((w.weight(50.0), w.weight(150.0)), (1.0, 3.0));
    for (bad, msg) in [
        (json!({"f3": 40}), "unknown target field(s): f3"),
        (json!({"kind": "curve"}), "target.kind must be one of flat, tilt, table"),
        (json!({"smoothing": "1/7"}), "target.smoothing must be one of 1/3, 1/6, 1/12, 1/20, erb"),
        (json!({"f3_hz": true}), "target.f3_hz must be a finite number"),
        (json!({"f3_hz": -1}), "target.f3_hz must be positive"),
        (json!({"band_hz": [300, 30]}), "target.band_hz must be [lo, hi] with 0 < lo < hi"),
        (json!({"kind": "table", "points": [[100, 0]]}), "a table target needs at least two points"),
        (json!({"weights": [[100, 50, 1]]}), "target.weights rows are [f_lo, f_hi, w] with 0 < f_lo < f_hi and w ≥ 0"),
        (json!("flat"), "target must be an object"),
    ] {
        assert_eq!(Target::from_value(&bad), Err(msg.to_string()), "{bad}");
    }
    // A typed target with a NaN (JSON cannot carry one) fails validate().
    assert!(Target { max_spl_db: Some(f64::NAN), ..Target::default() }.validate().is_err());
    assert_eq!(Target::from_value(&Value::Null), Ok(Target::default()));
}

#[test]
fn scorer_parses() {
    assert_eq!("flat".parse::<Scorer>(), Ok(Scorer::Flat));
    assert_eq!("preference".parse::<Scorer>(), Ok(Scorer::Preference));
    assert_eq!("loud".parse::<Scorer>(), Err("scorer must be one of flat, preference".to_string()));
}

// ------------------------------------------------------------ rankings
fn closed_with_qtc(qtc: f64) -> EnclosureDesign {
    let mut d = preset("Closed 10 L");
    let drv = d.drivers[0].driver.clone();
    let (qes, qms, vas) = (drv.qes.expect("qes"), drv.qms.expect("qms"), drv.vas.expect("vas"));
    let qts = 1.0 / (1.0 / qes + 1.0 / qms);
    d.box_.vb = vas / ((qtc / qts).powi(2) - 1.0);
    close(lem(&d).derived.qtc.expect("qtc"), qtc, 0.06);
    d
}

#[test]
fn qtc_1_2_scores_below_qtc_0_7_on_both_scorers() {
    let (lo, hi) = (closed_with_qtc(0.7), closed_with_qtc(1.2));
    let (a, b) = (score_lem(&lo, Target::default(), None), score_lem(&hi, Target::default(), None));
    for name in ["flat", "preference"] {
        assert!(sc(&b, name) < sc(&a, name), "{name}");
    }
}

#[test]
fn an_inverted_pair_scores_below_30() {
    let mut d = preset("2 × RS180 vented");
    d.drivers[1].polarity = Polarity::Inverted;
    let s = score_lem(&d, Target::default(), None);
    assert!(sc(&s, "flat") < 30.0 && sc(&s, "preference") < 30.0);
    assert!(fig(&s, "summation_db") < -20.0);
    assert!(s["notes_bad"].as_array().expect("notes").iter().any(|n| n.as_str().is_some_and(|n| n.contains("polarity"))));
    let ok = score_lem(&preset("2 × RS180 vented"), Target::default(), None);
    assert!(fig(&ok, "summation_db").abs() < 0.5 && fig(&ok, "summation_gate") == 1.0);
}

#[test]
fn preference_runs_with_and_without_orbits() {
    let f_orb = geomspace(20.0, 2000.0, 24);
    let ang: Vec<f64> = (0..37).map(|i| -180.0 + 10.0 * i as f64).collect();
    let axis: Vec<Complex64> = f_orb.iter().map(|&v| b4(v, 40.0)).collect();
    let omni_rows: Vec<Vec<Complex64>> = axis.iter().map(|p| vec![*p; ang.len()]).collect();
    let omni = Polars { freqs: f_orb.clone(), angles: ang.clone(), h: omni_rows.clone(), v: omni_rows };
    let shaped: Vec<Vec<Complex64>> = f_orb
        .iter()
        .zip(&axis)
        .map(|(&f, p)| {
            let k = ((f / 100.0).log2() / 20f64.log2()).clamp(0.0, 1.0);
            ang.iter().map(|a| p * ((1.0 - k) + k * (1.0 + a.to_radians().cos()) / 2.0)).collect()
        })
        .collect();
    let narrow = Polars { freqs: f_orb, angles: ang, h: shaped.clone(), v: shaped };
    let with = |polars: Option<Polars>| {
        let mut ctx = b4_ctx(40.0);
        ctx.f_res = Some(40.0);
        ctx.polars = polars;
        run(&ctx, Scorer::Preference)
    };
    let (plain, with_omni, with_beam) = (with(None), with(Some(omni)), with(Some(narrow)));
    assert!(plain["scorer"] == "preference" && plain["scores"]["preference"]["label"] == "preference proxy");
    assert!(plain["figures"]["pir_from_orbits"] == false && with_omni["figures"]["pir_from_orbits"] == true);
    close(fig(&with_omni, "nbd_pir"), fig(&plain, "nbd_pir"), 1e-9);
    close(fig(&with_omni, "f6_sp_hz"), fig(&plain, "f6_sp_hz"), 1e-9 * fig(&plain, "f6_sp_hz"));
    assert!(fig(&plain, "pir_tilt_target_db_oct") == 0.0 && fig(&with_omni, "pir_tilt_target_db_oct") == -0.5);
    assert!(fig(&with_beam, "pir_tilt_db_oct") < -0.5);
    for s in [&plain, &with_omni, &with_beam] {
        let v = s["score"].as_f64().unwrap_or(-1.0);
        assert!((0.0..=100.0).contains(&v) && fig(s, "pref_proxy").is_finite());
    }
}

/// A B4 heard 2 m away: lumped `p_complex` = B4·e^{−jωd/c} everywhere and
/// BEM `p_bem` = k·B4·e^{−jωd/c} over the middle of the sweep. The scored P
/// is k·B4 throughout, so its group delay is B4's closed form and its level
/// is |k| across both edges.
#[test]
fn p_without_the_delay_has_the_closed_form_group_delay() {
    let f = fgrid();
    let (dist, k) = (2.0, Complex64::from_polar(1.5, 0.3));
    let heard: Vec<Complex64> = f.iter().map(|&v| b4(v, 40.0) * Complex64::from_polar(1.0, -2.0 * PI * v * dist / 343.0)).collect();
    let pair = |z: Complex64| json!([z.re, z.im]);
    let lem = json!({
        "freqs": f,
        "p_complex": heard.iter().map(|z| pair(*z)).collect::<Vec<_>>(),
        "p_bem": heard.iter().zip(&f).map(|(z, &v)| if v > 60.0 && v < 600.0 { pair(k * z) } else { Value::Null }).collect::<Vec<_>>(),
        "excursion_mm": vec![1.0; f.len()],
        "power_w": vec![0.1; f.len()],
    });
    let mut d = preset("Vented 20 L");
    d.sim.distance = dist;
    let ctx = Context::from_lem_json(&lem, &d, None, Target::default()).expect("context");
    assert_eq!(ctx.source, "bem");
    for (p, &v) in ctx.p.iter().zip(&f) {
        close(p.norm() / b4(v, 40.0).norm(), 1.5, 1.5e-9);
    }
    let poles = b4_poles(40.0);
    for (g, &v) in dsp::group_delay_ms(&f, &ctx.p).iter().zip(&f) {
        let want = pole_group_delay_ms(v, &poles);
        close(*g, want, 0.01 + 0.01 * want.abs());
    }
    close(*dsp::group_delay_ms(&f, &heard).last().unwrap_or(&0.0), 1e3 * dist / 343.0, 0.05);
}

// ------------------------------------------------------------ compatibility
#[test]
fn every_preset_scores_with_finite_json() {
    for d in presets::all() {
        let r = lem(&d);
        for scorer in [Scorer::Flat, Scorer::Preference] {
            let ctx = Context::from_lem(&r, &d, None, Target::default());
            let s = run(&ctx, scorer);
            let v = s["score"].as_f64().unwrap_or(-1.0);
            assert!(s["scorer"] == scorer.as_str() && (0.0..=100.0).contains(&v), "{}", d.name);
            assert_eq!(s["score"], s["scores"][scorer.as_str()]["score"]);
            let keys: Vec<&String> = s["curves"].as_object().expect("curves").keys().collect();
            assert_eq!(keys, ["freqs", "gd_ms", "gd_threshold_ms", "impulse", "spl_axis", "spl_smoothed", "step", "target_db"]);
            // The typed and the JSON constructors agree.
            let via_json = Context::from_lem_json(&serde_json::to_value(&r).expect("json"), &d, None, Target::default()).expect("context");
            assert_eq!(run(&via_json, scorer), s, "{}", d.name);
        }
    }
}

#[test]
fn a_sweep_outside_the_default_band_is_unscored_not_an_error() {
    for (lo, hi) in [(10.0, 25.0), (2500.0, 20000.0), (200.0, 260.0)] {
        let mut d = preset("Vented 20 L");
        d.sim.f_lo = lo;
        d.sim.f_hi = hi;
        let r = lem(&d);
        let s = score_lem(&d, Target::default(), None);
        assert!(s["score"].is_null() && s["verdict"] == "Unknown" && s["figures"]["scored"] == false);
        assert!(s["scores"].as_object().expect("scores").values().all(|v| v["score"].is_null()));
        let note = format!("Not scored: the default scoring band 20–3000 Hz needs at least half an octave of the solved {lo}–{hi} Hz. Set target.band_hz inside the sweep to score it.");
        assert_eq!(s["notes_bad"], json!([note]));
        let band = if hi < 5000.0 { [5000.0, 8000.0] } else { [20.0, 100.0] };
        let ctx = Context::from_lem(&r, &d, None, Target { band_hz: band, ..Target::default() });
        let err = score(&ctx, Scorer::Flat).expect_err("a user band that does not fit");
        assert!(err.contains("band_hz"), "{err}");
    }
}
