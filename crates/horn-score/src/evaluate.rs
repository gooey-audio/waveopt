//! `evaluate`, `_headroom`, `_curves`, `_scored`, `_unscored`.

use num_complex::Complex64;
use serde_json::{json, Map, Value};

use crate::dsp::{self, argmax_bool, interp, interp_all, mean, nanmax, nanmean, np_round, py_round, ramp, smooth, spl};
use crate::target::{Smoothing, TargetKind};
use crate::{renormalised, verdict, Context, Scorer, FLAT_ABSENT, FLAT_WEIGHTS, PREF_ABSENT, PREF_WEIGHTS, P_REF};

const DENSE_PER_OCT: f64 = 48.0;
const PIR_TILT_DB_OCT: f64 = -0.5;
const PREF_BAND_HI: f64 = 3000.0;
const NBD_FROM_HZ: f64 = 100.0;
const LFX_REF_HZ: f64 = 300.0;

/// Why `evaluate` could not score.
#[derive(Clone, Debug, PartialEq)]
pub enum BandError {
    /// `BandError`: the target band has less than half an octave inside the
    /// solved range.
    Band(String),
    /// Inconsistent input lengths (Python would raise an IndexError).
    Input(String),
}

/// All terms of both scorers, the figures and what `_curves` needs.
pub struct Evaluation {
    /// Subscores in `FLAT_WEIGHTS` / `PREF_WEIGHTS` order (`None` = absent).
    pub flat: Vec<(&'static str, Option<f64>)>,
    pub preference: Vec<(&'static str, Option<f64>)>,
    pub figures: Map<String, Value>,
    pub gate: f64,
    pub notes_good: Vec<String>,
    pub notes_bad: Vec<String>,
    /// Dense grid: freqs, on-axis SPL, smoothed SPL, fitted target (dB).
    pub fd: Vec<f64>,
    pub sd: Vec<f64>,
    pub s_t: Vec<f64>,
    pub target_db: Vec<f64>,
    /// Group delay (ms) of the scored P on `ctx.f`.
    pub gd_ms: Vec<f64>,
    /// The scored P (after the protective highpass).
    pub p: Vec<Complex64>,
    pub band_hi: f64,
}

/// A JSON number, null when not finite (`_clean`).
fn num(x: f64) -> Value {
    if x.is_finite() {
        json!(x)
    } else {
        Value::Null
    }
}

/// Python's `{x:g}`.
pub fn fmt_g(x: f64) -> String {
    if !x.is_finite() {
        return if x.is_nan() { "nan".into() } else if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if x == 0.0 {
        return "0".into();
    }
    let e = format!("{x:.5e}");
    let (mant, exp) = e.split_once('e').unwrap_or((&e, "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    let strip = |s: &str| if s.contains('.') { s.trim_end_matches('0').trim_end_matches('.').to_string() } else { s.to_string() };
    if (-4..6).contains(&exp) {
        strip(&format!("{x:.*}", (5 - exp) as usize))
    } else {
        format!("{}e{}{:02}", strip(mant), if exp < 0 { '-' } else { '+' }, exp.abs())
    }
}

/// `_band_mask`.
fn band_mask(f: &[f64], lo: f64, hi: f64) -> Vec<bool> {
    f.iter().map(|&v| v >= lo * (1.0 - 1e-9) && v <= hi * (1.0 + 1e-9)).collect()
}

/// Python's `max(a, b)`: `a` unless `b` is greater (so a NaN `a` stays).
fn py_max(a: f64, b: f64) -> f64 {
    if b > a {
        b
    } else {
        a
    }
}

fn masked<'a>(v: &'a [f64], m: &'a [bool]) -> impl Iterator<Item = f64> + 'a {
    v.iter().zip(m).filter(|(_, &m)| m).map(|(x, _)| *x)
}

/// `enclosure_metrics._crossing_below`: the first log-interpolated crossing
/// of `level` walking down from `start`.
pub fn crossing_below(f: &[f64], y: &[f64], start: usize, level: f64) -> Option<f64> {
    (1..=start.min(y.len().saturating_sub(1))).rev().find_map(|i| {
        let (a, b) = (y[i - 1], y[i]);
        (a.is_finite() && b.is_finite() && a <= level && level < b).then(|| {
            let t = (b - level) / (b - a);
            (f[i].ln() + t * (f[i - 1].ln() - f[i].ln())).exp()
        })
    })
}

/// `_crossing`: the first frequency below f[start] where y falls to `level`;
/// when it never does, the bottom of the data if y stays above the level
/// there (extension beyond the data), else f[start].
pub fn crossing(f: &[f64], y: &[f64], start: usize, level: f64) -> f64 {
    crossing_below(f, y, start, level).unwrap_or_else(|| if y[..=start].iter().all(|&v| v > level) { f[0] } else { f[start] })
}

/// `_dense`: the on-axis SPL interpolated onto 48 points per octave.
fn dense(f: &[f64], p: &[Complex64]) -> (Vec<f64>, Vec<f64>) {
    let lf: Vec<f64> = f.iter().map(|v| v.log2()).collect();
    let s: Vec<f64> = p.iter().map(|z| spl(*z)).collect();
    // np.arange(start, stop, step): ceil((stop − start)/step) samples at
    // start + i·((start + step) − start).
    let (start, stop, step) = (lf[0], lf[lf.len() - 1] + 1e-9, 1.0 / DENSE_PER_OCT);
    let n = ((stop - start) / step).ceil().max(0.0) as usize;
    let delta = (start + step) - start;
    let x: Vec<f64> = (0..n).map(|i| start + i as f64 * delta).collect();
    (x.iter().map(|v| 2f64.powf(*v)).collect(), interp_all(&x, &lf, &s))
}

/// `_spin_on_dense`: PIR and SP on the dense grid, the on-axis curve plus
/// the orbit curves' offset from the orbit on-axis (log f, held at the
/// ends). Without orbits both are the on-axis curve.
fn spin_on_dense(ctx: &Context, fd: &[f64], sd: &[f64]) -> (Vec<f64>, Vec<f64>) {
    match &ctx.polars {
        Some(p) if p.freqs.len() >= 2 => {
            let p = p.sorted();
            let spin = dsp::spinorama(&p);
            let lx: Vec<f64> = p.freqs.iter().map(|v| v.ln()).collect();
            let d = |c: &[f64]| -> Vec<f64> { c.iter().zip(&spin.on_axis).map(|(a, b)| a - b).collect() };
            let (dp, ds) = (d(&spin.pir), d(&spin.sound_power));
            let pir = fd.iter().zip(sd).map(|(f, s)| s + interp(f.ln(), &lx, &dp)).collect();
            let sp = fd.iter().zip(sd).map(|(f, s)| s + interp(f.ln(), &lx, &ds)).collect();
            (pir, sp)
        }
        _ => (sd.to_vec(), sd.to_vec()),
    }
}

/// `_headroom`: headroom at the drive V_nl (`drive_v`, else the voltage that
/// gives `target.max_spl_db` in the passband, else the solve voltage).
fn headroom(ctx: &Context, band: &[bool], hp: &[Complex64], level_db: f64, em: &[bool], figs: &mut Map<String, Value>) -> Option<f64> {
    let t = &ctx.target;
    let v_nl = match (ctx.drive_v, t.max_spl_db) {
        (Some(v), _) => v,
        (None, Some(m)) if level_db.is_finite() => ctx.voltage * 10f64.powf((m - level_db) / 20.0),
        _ => ctx.voltage,
    };
    let scale = v_nl / ctx.voltage;
    figs.insert("drive_v".into(), num(v_nl));
    let hpm: Vec<f64> = hp.iter().map(|z| z.norm()).collect();
    let any_band = band.iter().any(|&b| b);
    let peak = |x: &[f64], nan_skip: bool| {
        let it = x.iter().zip(&hpm).zip(band).filter(|(_, &b)| b).map(|((x, h), _)| x * h);
        if nan_skip {
            nanmax(it)
        } else {
            dsp::max(it)
        }
    };
    let mut parts: Vec<(f64, f64)> = vec![]; // (weight, part)
    let mut margins: Vec<f64> = vec![];
    for (x, &xm) in ctx.excursion_mm.iter().zip(&ctx.xmax_mm) {
        if xm > 0.0 && any_band {
            margins.push(20.0 * (xm / py_max(peak(x, false) * scale, 1e-12)).log10());
        }
    }
    if let (Some(x), Some(xm)) = (&ctx.pr_excursion_mm, ctx.pr_xmax_mm.filter(|&v| v != 0.0)) {
        if any_band {
            margins.push(20.0 * (xm / py_max(peak(x, true) * scale, 1e-12)).log10());
        }
    }
    if let Some(&first) = margins.first() {
        // Python's min(): NaN only when it comes first.
        let m = margins[1..].iter().fold(first, |m, &x| if x < m { x } else { m });
        figs.insert("x_margin_db".into(), num(m));
        parts.push((0.4, ramp(m, 6.0, -6.0)));
    }
    if let Some(v) = ctx.port_velocity_ms.as_ref().filter(|_| any_band) {
        let pv = peak(v, true) * scale;
        figs.insert("port_velocity_ms".into(), num(pv));
        parts.push((0.25, ramp(pv, 8.0, 20.0)));
    }
    let ratios: Vec<f64> = ctx
        .power_w
        .iter()
        .zip(&ctx.pe_w)
        .filter(|(_, &pe)| pe > 0.0 && any_band)
        .map(|(pw, pe)| dsp::max(pw.iter().zip(&hpm).zip(band).filter(|(_, &b)| b).map(|((p, h), _)| p * h * h)) * scale * scale / pe)
        .collect();
    if let Some(&first) = ratios.first() {
        let r = ratios[1..].iter().fold(first, |m, &x| if x > m { x } else { m });
        figs.insert("power_ratio".into(), num(r));
        parts.push((0.15, ramp(r, 0.5, 1.5)));
    }
    if let Some(ms) = ctx.max_spl_db.as_ref().filter(|_| em.iter().any(|&b| b)) {
        let m = nanmean(masked(ms, em));
        figs.insert("max_spl_db".into(), num(m));
        if let Some(want) = t.max_spl_db {
            parts.push((0.2, ramp(m - want, 0.0, -8.0)));
        }
    }
    if parts.is_empty() {
        return None;
    }
    Some(parts.iter().map(|(w, p)| w * p).sum::<f64>() / parts.iter().map(|(w, _)| w).sum::<f64>())
}

fn check_lengths(ctx: &Context) -> Result<(), String> {
    let n = ctx.f.len();
    let bad = |name: &str, len: usize| if len == n { Ok(()) } else { Err(format!("{name} has {len} values for {n} frequencies")) };
    bad("p", ctx.p.len())?;
    for v in ctx.excursion_mm.iter().chain(&ctx.power_w) {
        bad("a per-slot excursion/power curve", v.len())?;
    }
    for (name, v) in [("port_velocity_ms", &ctx.port_velocity_ms), ("pr_excursion_mm", &ctx.pr_excursion_mm), ("max_spl_db", &ctx.max_spl_db), ("summation_db", &ctx.summation_db)] {
        if let Some(v) = v {
            bad(name, v.len())?;
        }
    }
    if ctx.f.iter().any(|&v| !(v > 0.0 && v.is_finite())) || ctx.f.windows(2).any(|w| w[1] <= w[0]) {
        return Err("frequencies must be positive and increasing".into());
    }
    match &ctx.polars {
        Some(p) => p.check(),
        None => Ok(()),
    }
}

/// Port of `evaluate`: all terms of both scorers, the figures and the curves.
pub fn evaluate(ctx: &Context) -> Result<Evaluation, BandError> {
    check_lengths(ctx).map_err(BandError::Input)?;
    let t = &ctx.target;
    let f = &ctx.f;
    let n = f.len();
    let (f_first, f_last) = (f.first().copied().unwrap_or(f64::NAN), f.last().copied().unwrap_or(f64::NAN));
    let lo = t.band_hz[0].max(f_first);
    let hi = t.band_hz[1].min(f_last);
    if n < 8 || hi < lo * 2f64.sqrt() {
        return Err(BandError::Band(format!(
            "target.band_hz {}–{} Hz needs at least half an octave of the solved {}–{} Hz",
            fmt_g(t.band_hz[0]),
            fmt_g(t.band_hz[1]),
            fmt_g(f_first),
            fmt_g(f_last)
        )));
    }
    let hp: Vec<Complex64> = match t.highpass_hz.filter(|&h| h != 0.0) {
        Some(fc) => f.iter().map(|&v| dsp::butterworth_hp2(v, fc)).collect(),
        None => vec![Complex64::new(1.0, 0.0); n],
    };
    let ctx_p: Vec<Complex64> = ctx.p.iter().zip(&hp).map(|(a, b)| a * b).collect();
    let (fd, sd) = dense(f, &ctx_p);
    let mut figs = Map::new();
    figs.insert("source".into(), json!(ctx.source));
    figs.insert("band_hz".into(), json!([num(lo), num(hi)]));
    let (mut good, mut bad): (Vec<String>, Vec<String>) = (vec![], vec![]);

    // Level fit and residual over the error band (above 2·f3 target).
    let tcurve: Vec<f64> = fd.iter().map(|&v| t.curve(v)).collect();
    let s_t = smooth(&fd, &sd, t.smoothing);
    let mut e_lo = lo.max(2.0 * t.f3_hz);
    if e_lo >= hi / 1.5 {
        e_lo = lo;
    }
    let em = band_mask(&fd, e_lo, hi);
    let mut w: Vec<f64> = fd.iter().zip(&em).map(|(&v, &m)| if m { t.weight(v) } else { 0.0 }).collect();
    if w.iter().sum::<f64>() <= 0.0 {
        w = em.iter().map(|&m| if m { 1.0 } else { 0.0 }).collect();
    }
    let wsum: f64 = w.iter().sum();
    let level = (0..fd.len()).map(|i| w[i] * (s_t[i] - tcurve[i])).sum::<f64>() / wsum;
    let r: Vec<f64> = (0..fd.len()).map(|i| s_t[i] - tcurve[i] - level).collect();
    let err = ((0..fd.len()).map(|i| w[i] * r[i] * r[i]).sum::<f64>() / wsum).sqrt();
    figs.insert("error_band_hz".into(), json!([num(e_lo), num(hi)]));
    figs.insert("level_db".into(), num(level));
    figs.insert("target_error_db".into(), num(err));

    // Extension: −3/−6/−10 dB crossings of the raw curve against the target.
    let y: Vec<f64> = sd.iter().zip(&tcurve).map(|(a, b)| a - b).collect();
    let start = argmax_bool(&em);
    let f3 = crossing(&fd, &y, start, level - 3.0);
    let f6 = crossing(&fd, &y, start, level - 6.0);
    let f10 = crossing(&fd, &y, start, level - 10.0);
    let (t3, t6, t10) = (t.f3_hz, t.t6(), t.t10());
    for (k, v) in [("f3_hz", f3), ("f6_hz", f6), ("f10_hz", f10), ("target_f3_hz", t3), ("target_f6_hz", t6), ("target_f10_hz", t10)] {
        figs.insert(k.into(), num(v));
    }
    let extension = 0.5 * ramp(f3, t3, 1.8 * t3) + 0.3 * ramp(f6, t6, 1.8 * t6) + 0.2 * ramp(f10, t10, 1.8 * t10);

    // Ripple: peak-to-peak residual and the 1/12 − 1/3 oct roughness.
    let pp = dsp::max(masked(&r, &em)) - dsp::min(masked(&r, &em));
    let (s12, s3) = (smooth(&fd, &sd, Smoothing::Twelfth), smooth(&fd, &sd, Smoothing::Third));
    let diff: Vec<f64> = s12.iter().zip(&s3).map(|(a, b)| (a - b) * (a - b)).collect();
    let rough = mean(masked(&diff, &em)).sqrt();
    let ripple = (ramp(pp, 1.5, 8.0) * ramp(rough, 0.3, 2.0)).sqrt();
    figs.insert("ripple_pp_db".into(), num(pp));
    figs.insert("roughness_db".into(), num(rough));

    // Time domain.
    let gd = dsp::group_delay_ms(f, &ctx_p);
    let gm = band_mask(f, lo.max(f10), hi);
    let ratio: Vec<f64> = gd.iter().zip(f).map(|(g, &v)| g / dsp::gd_threshold_ms(v)).collect();
    let gd_excess = if gm.iter().any(|&m| m) { dsp::max(masked(&ratio, &gm)) } else { f64::NAN };
    let f_r = ctx.f_res.filter(|&v| v != 0.0).unwrap_or(f3);
    let dc = dsp::decay_cycles(f, &ctx_p, f_r, hi, dsp::N_FFT);
    figs.insert("gd_excess".into(), num(gd_excess));
    figs.insert("decay_cycles".into(), num(dc));
    figs.insert("decay_hz".into(), num(f_r));
    let time_domain = (gd_excess.is_finite() && dc.is_finite()).then(|| 0.6 * ramp(gd_excess, 0.5, 2.0) + 0.4 * ramp(dc, 2.5, 7.0));

    let em_orig = band_mask(f, e_lo, hi);
    let band_orig = band_mask(f, lo, hi);
    let any_em = em_orig.iter().any(|&m| m);
    let spl_p: Vec<f64> = ctx_p.iter().map(|z| spl(*z)).collect();
    let pass_db = if any_em { mean(masked(&spl_p, &em_orig)) } else { level };
    let headroom = headroom(ctx, &band_orig, &hp, pass_db, &em_orig, &mut figs);

    // Preference proxy terms (20 Hz–3 kHz).
    let p_hi = PREF_BAND_HI.min(f_last);
    let on20 = smooth(&fd, &sd, Smoothing::Twentieth);
    let (pir_d, sp_d) = spin_on_dense(ctx, &fd, &sd);
    let pir20 = smooth(&fd, &pir_d, Smoothing::Twentieth);
    let sp20 = smooth(&fd, &sp_d, Smoothing::Twentieth);
    let nbd_on = dsp::nbd(&fd, &on20, NBD_FROM_HZ, p_hi);
    let nbd_pir = dsp::nbd(&fd, &pir20, NBD_FROM_HZ, p_hi);
    let (sm, slope) = dsp::smoothness(&fd, &pir20, NBD_FROM_HZ, p_hi);
    let ref_lo = if p_hi >= 2.0 * LFX_REF_HZ { LFX_REF_HZ } else { p_hi / 2.0 };
    let rm = band_mask(&fd, ref_lo, p_hi);
    let f6_sp = if rm.iter().any(|&m| m) {
        let sp_mean = mean(masked(&sp20, &rm));
        crossing(&fd, &sp20, argmax_bool(&rm), sp_mean - 6.0)
    } else {
        f64::NAN
    };
    let lfx = if f6_sp.is_finite() { (f6_sp / LFX_REF_HZ).log10() } else { f64::NAN };
    let has_orbits = ctx.polars.is_some();
    let want_tilt = if has_orbits { PIR_TILT_DB_OCT } else { t.on_axis_tilt() };
    let pref_proxy = if [nbd_on, nbd_pir, f6_sp, sm].iter().all(|v| v.is_finite()) { dsp::olive_pref(nbd_on, nbd_pir, f6_sp, sm) } else { f64::NAN };
    for (k, v) in [("nbd_on", nbd_on), ("nbd_pir", nbd_pir), ("sm_pir", sm), ("pir_tilt_db_oct", slope), ("pir_tilt_target_db_oct", want_tilt), ("f6_sp_hz", f6_sp), ("lfx", lfx), ("pref_proxy", pref_proxy)] {
        figs.insert(k.into(), num(v));
    }
    figs.insert("pir_from_orbits".into(), json!(has_orbits));

    let opt = |x: f64, good: f64, bad: f64| x.is_finite().then(|| ramp(x, good, bad));
    let flat = vec![
        ("target_error", Some(ramp(err, 1.0, 6.0))),
        ("extension", Some(extension)),
        ("ripple", Some(ripple)),
        ("time_domain", time_domain),
        ("headroom", headroom),
    ];
    let preference = vec![
        ("nbd_on", opt(nbd_on, 0.15, 0.6)),
        ("nbd_pir", opt(nbd_pir, 0.15, 0.6)),
        ("sm", opt(sm, 0.9, 0.4)),
        ("lfx", opt(lfx, (30.0 / LFX_REF_HZ).log10(), (120.0 / LFX_REF_HZ).log10())),
        ("tilt", opt((slope - want_tilt).abs(), 0.25, 1.5)),
        ("time_domain", time_domain),
        ("headroom", headroom),
    ];

    // Polarity/summation gate: several slots whose lumped outputs cancel.
    let mut gate = 1.0;
    let mut summation = f64::NAN;
    if let Some(s) = ctx.summation_db.as_ref().filter(|_| any_em) {
        summation = dsp::median(&masked(s, &em_orig).collect::<Vec<_>>());
        figs.insert("summation_db".into(), num(summation));
        gate = ramp(summation, -6.0, -20.0);
    }
    figs.insert("summation_gate".into(), num(gate));

    // Notes.
    let tname = match t.kind {
        TargetKind::Flat => "flat".to_string(),
        TargetKind::Tilt => format!("{:+.1} dB/oct", t.tilt_db_oct),
        TargetKind::Table => "table".to_string(),
    };
    let note = format!("{err:.1} dB RMS from the {tname} target over {e_lo:.0}–{hi:.0} Hz ({} oct smoothing).", t.smoothing.as_str());
    if err <= 2.0 { &mut good } else { &mut bad }.push(note);
    if f3 >= e_lo * (1.0 - 1e-9) {
        bad.push(format!("On axis the response is already 3 dB below the fitted level at {e_lo:.0} Hz, the bottom of the error band (F6 {f6:.0} Hz, F10 {f10:.0} Hz; target F3 {t3:.0} Hz): a baffle step or an early roll-off."));
    } else {
        let note = format!("F3 {f3:.0} Hz, F6 {f6:.0} Hz, F10 {f10:.0} Hz on axis (target F3 {t3:.0} Hz).");
        if f3 <= 1.1 * t3 { &mut good } else { &mut bad }.push(note);
    }
    if pp > 3.0 {
        bad.push(format!("Response ripple {pp:.1} dB peak to peak about the target."));
    }
    if gd_excess.is_finite() {
        let note = format!("Group delay peaks at {gd_excess:.2}× the audibility threshold (Blauert & Laws).");
        if gd_excess <= 1.0 { &mut good } else { &mut bad }.push(note);
    }
    if dc.is_finite() && dc > 4.5 {
        bad.push(format!("Rings for {dc:.1} cycles to −20 dB around {f_r:.0} Hz."));
    }
    let fig = |k: &str| figs.get(k).and_then(Value::as_f64);
    let drive = fig("drive_v").unwrap_or(f64::NAN);
    if let Some(m) = fig("x_margin_db").filter(|&m| m < 0.0) {
        bad.push(format!("Excursion exceeds Xmax by {:.1} dB at {drive:.1} V.", -m));
    }
    if let Some(v) = fig("port_velocity_ms").filter(|&v| v > 17.0) {
        bad.push(format!("Port air velocity reaches {v:.0} m/s at {drive:.1} V: expect chuffing."));
    }
    if let Some(r) = fig("power_ratio").filter(|&r| r > 1.0) {
        bad.push(format!("Input power reaches {r:.1}× Pe at {drive:.1} V."));
    }
    if gate < 1.0 {
        bad.push(format!("The driver slots cancel each other ({summation:.0} dB against their in-phase sum): check polarity. The score is scaled by {gate:.2}."));
    }
    if pref_proxy.is_finite() {
        let pir = if has_orbits { "from the orbits" } else { "= on axis" };
        good.push(format!("Preference proxy (Olive 2004 terms, 20 Hz–3 kHz, PIR {pir}): {pref_proxy:.1}."));
    }
    let target_db = tcurve.iter().map(|c| c + level).collect();
    Ok(Evaluation { flat, preference, figures: figs, gate, notes_good: good, notes_bad: bad, fd, sd, s_t, target_db, gd_ms: gd, p: ctx_p, band_hi: hi })
}

/// `_scored`: one scorer's block.
fn scored(sub: &[(&str, Option<f64>)], absent: &[&str], weights: &[(&str, f64)], gate: f64) -> Map<String, Value> {
    let (s, used) = renormalised(sub, weights);
    let s = s * gate;
    let mut subs: Map<String, Value> = sub.iter().map(|(k, v)| (k.to_string(), v.map_or(Value::Null, |v| num(py_round(v, 4))))).collect();
    for k in absent {
        subs.insert(k.to_string(), Value::Null);
    }
    let mut out = Map::new();
    out.insert("score".into(), num(py_round(s, 1)));
    out.insert("verdict".into(), json!(verdict(s)));
    out.insert("subscores".into(), Value::Object(subs));
    out.insert("weights".into(), Value::Object(used.into_iter().map(|(k, w)| (k, num(w))).collect()));
    out
}

fn rounded(v: impl IntoIterator<Item = f64>, d: i32) -> Value {
    Value::Array(v.into_iter().map(|x| num(np_round(x, d))).collect())
}

/// `_curves`: the plotted curves (every 2nd dense point; impulse and step
/// over −2…100 ms, at most ~400 points).
fn curves(ev: &Evaluation, ctx: &Context) -> Value {
    let sel = |v: &[f64]| v.iter().step_by(2).copied().collect::<Vec<_>>();
    let fc = sel(&ev.fd);
    let lf: Vec<f64> = ctx.f.iter().map(|v| v.ln()).collect();
    let (t, imp, step) = dsp::impulse_step(&ctx.f, &ev.p, ev.band_hi, dsp::N_FFT);
    let level = ev.figures.get("level_db").and_then(Value::as_f64).unwrap_or(f64::NAN);
    let norm = P_REF * 10f64.powf(level / 20.0);
    let win: Vec<usize> = (0..t.len()).filter(|&i| t[i] >= -0.002 && t[i] <= 0.1).collect();
    let k = (win.len() / 400).max(1);
    let peak = dsp::max(win.iter().map(|&i| imp[i].abs()));
    let peak = if peak == 0.0 || peak.is_nan() { 1.0 } else { peak };
    let pick = |v: &[f64], scale: f64| win.iter().step_by(k).map(|&i| v[i] * scale).collect::<Vec<_>>();
    let t_ms = rounded(pick(&t, 1e3), 3);
    json!({
        "freqs": rounded(fc.iter().copied(), 3),
        "spl_axis": rounded(sel(&ev.sd), 2),
        "spl_smoothed": rounded(sel(&ev.s_t), 2),
        "target_db": rounded(sel(&ev.target_db), 2),
        "gd_ms": rounded(fc.iter().map(|v| interp(v.ln(), &lf, &ev.gd_ms)), 3),
        "gd_threshold_ms": rounded(fc.iter().map(|&v| dsp::gd_threshold_ms(v)), 3),
        "impulse": {"t_ms": t_ms.clone(), "y": rounded(pick(&imp, 1.0 / peak), 4)},
        "step": {"t_ms": t_ms, "y": rounded(pick(&step, 1.0 / norm), 4)},
    })
}

fn target_json(ctx: &Context) -> Value {
    serde_json::to_value(&ctx.target).unwrap_or(Value::Null)
}

/// The output of `score` for an evaluated context.
pub(crate) fn scored_json(ev: &Evaluation, ctx: &Context, scorer: Scorer) -> Value {
    let flat = scored(&ev.flat, &FLAT_ABSENT, &FLAT_WEIGHTS, ev.gate);
    let mut pref = scored(&ev.preference, &PREF_ABSENT, &PREF_WEIGHTS, ev.gate);
    pref.insert("label".into(), json!("preference proxy"));
    let head = if scorer == Scorer::Flat { &flat } else { &pref };
    json!({
        "scorer": scorer.as_str(),
        "score": head["score"],
        "verdict": head["verdict"],
        "subscores": head["subscores"],
        "weights": head["weights"],
        "notes_good": ev.notes_good,
        "notes_bad": ev.notes_bad,
        "figures": ev.figures,
        "curves": curves(ev, ctx),
        "scores": {"flat": flat, "preference": pref},
        "target": target_json(ctx),
    })
}

/// `_unscored`: the result shape of `score` with no score.
pub(crate) fn unscored_json(ctx: &Context, scorer: Scorer) -> Value {
    let (f0, f1) = (ctx.f.first().copied().unwrap_or(f64::NAN), ctx.f.last().copied().unwrap_or(f64::NAN));
    let note = format!(
        "Not scored: the default scoring band {}–{} Hz needs at least half an octave of the solved {}–{} Hz. Set target.band_hz inside the sweep to score it.",
        fmt_g(crate::DEFAULT_BAND[0]),
        fmt_g(crate::DEFAULT_BAND[1]),
        fmt_g(f0),
        fmt_g(f1)
    );
    let empty = json!({"score": null, "verdict": "Unknown", "subscores": {}, "weights": {}});
    let mut pref = empty.clone();
    pref["label"] = json!("preference proxy");
    json!({
        "scorer": scorer.as_str(),
        "score": null,
        "verdict": "Unknown",
        "subscores": {},
        "weights": {},
        "notes_good": [],
        "notes_bad": [note],
        "figures": {"source": ctx.source, "scored": false},
        "curves": {},
        "scores": {"flat": empty, "preference": pref},
        "target": target_json(ctx),
    })
}

#[cfg(test)]
mod tests {
    use super::fmt_g;

    #[test]
    fn fmt_g_matches_python() {
        let cases = [(20.0, "20"), (3000.0, "3000"), (10.0, "10"), (25.000000001, "25"), (20000.0, "20000"), (1e6, "1e+06"), (1e-4, "0.0001"), (1.5e-5, "1.5e-05"), (123456.7, "123457"), (31.25, "31.25"), (-2.5, "-2.5"), (0.0, "0")];
        for (x, want) in cases {
            assert_eq!(fmt_g(x), want, "{x}");
        }
    }
}
