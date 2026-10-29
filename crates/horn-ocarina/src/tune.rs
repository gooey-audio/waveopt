//! Auto-tune: size the cavity and the finger holes so every fingering
//! plays its target note.
//!
//! With the window fixed, each fingering k gives one equation
//! G_w + Σ_{i∈open_k} g_i = s_V·V·(2π f_k / c)², linear in (V, g). That
//! gives a good start, then Levenberg–Marquardt on the cents errors of the
//! full model handles the hole-size bounds and over-determined charts.
//! Finally V is turned back into a body scale (or thickness) and the
//! diameters are rounded to printable steps.

use horn_geometry::ocarina::design::{OcarinaDesign, TuneVary};
use nalgebra::{DMatrix, DVector};
use serde::Serialize;

use crate::lm;
use crate::model::{self, cents, diameter_for, hole_conductance, window_conductance, Coeffs, Evaluator, Prediction};

#[derive(Debug, Clone, Serialize)]
pub struct TuneReport {
    pub prediction: Prediction,
    /// RMS and worst error over the notes (cents).
    pub rms: f64,
    pub max_error: f64,
    /// What the solver pushed against.
    pub limits: Vec<String>,
    pub advice: Vec<String>,
}

fn param(d: &OcarinaDesign) -> f64 {
    match d.tuning.vary {
        TuneVary::Scale => d.body.scale,
        TuneVary::Thickness => d.body.thickness,
    }
}

fn set_param(d: &mut OcarinaDesign, p: f64) {
    match d.tuning.vary {
        TuneVary::Scale => d.body.scale = p,
        TuneVary::Thickness => d.body.thickness = p,
    }
}

fn param_range(d: &OcarinaDesign) -> (f64, f64) {
    match d.tuning.vary {
        TuneVary::Scale => (0.4 * d.body.scale, 2.5 * d.body.scale),
        TuneVary::Thickness => (2.0 * d.body.wall + 4.0, 80.0),
    }
}

/// Cavity volume (mm³) of `d` with its size parameter set to `p`.
fn volume_at(d: &OcarinaDesign, p: f64) -> f64 {
    let mut e = d.clone();
    set_param(&mut e, p);
    e.geometry().volume
}

/// Size parameter giving cavity volume `v` (bisection; volume rises with it).
fn param_for_volume(d: &OcarinaDesign, v: f64) -> f64 {
    let (mut lo, mut hi) = param_range(d);
    for _ in 0..60 {
        let mid = 0.5 * (lo + hi);
        if volume_at(d, mid) < v {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    0.5 * (lo + hi)
}

/// Tune `d`; returns the updated design and a report.
pub fn tune(d: &OcarinaDesign) -> Result<(OcarinaDesign, TuneReport), String> {
    let ev = Evaluator::new(d);
    let fing = &ev.fingerings;
    if fing.is_empty() {
        return Err("no notes to tune: check the tonic and the fingering chart".into());
    }
    let c = Coeffs::of(d);
    let t = &d.tuning;
    let n = d.holes.len();
    let used: Vec<usize> = (0..n).filter(|i| fing.iter().any(|f| f.open.contains(i))).collect();
    let lengths: Vec<f64> = ev.geometry.holes.iter().map(|h| h.length).collect();
    let gw = window_conductance(&ev.geometry, &c);
    let (p_lo, p_hi) = param_range(d);
    let (v_lo, v_hi) = (volume_at(d, p_lo), volume_at(d, p_hi));
    if !(v_hi > v_lo && v_lo > 0.0) {
        return Err("the body cannot be resized: check the outline and wall".into());
    }

    // Passive targets: strip the played-pitch offsets.
    let k2: Vec<f64> = (0..fing.len())
        .map(|k| {
            let f = fing[k].target_hz * 2f64.powf(-(c.cents_offset + ev.offset(k)) / 1200.0);
            (2.0 * std::f64::consts::PI * f / ev.c_mm_s).powi(2)
        })
        .collect();

    // Linear start: V from the lowest closed fingering, g by least squares.
    let v0 = fing
        .iter()
        .position(|f| f.open.is_empty())
        .map(|k| gw / (c.volume_scale * k2[k]))
        .unwrap_or(ev.geometry.volume)
        .clamp(v_lo, v_hi);
    let mut d0: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
    if !used.is_empty() {
        let rows: Vec<usize> = (0..fing.len()).filter(|&k| !fing[k].open.is_empty()).collect();
        if !rows.is_empty() {
            let a = DMatrix::from_fn(rows.len(), used.len(), |r, j| if fing[rows[r]].open.contains(&used[j]) { 1.0 / k2[rows[r]] } else { 0.0 });
            let b = DVector::from_fn(rows.len(), |r, _| (c.volume_scale * v0 * k2[rows[r]] - gw) / k2[rows[r]]);
            if let Ok(g) = a.clone().svd(true, true).solve(&b, 1e-12) {
                for (j, &i) in used.iter().enumerate() {
                    let gmin = hole_conductance(t.d_min, lengths[i], &c);
                    let gmax = hole_conductance(t.d_max, lengths[i], &c);
                    d0[i] = diameter_for(g[j].clamp(gmin, gmax), lengths[i], &c) - c.d_shift;
                }
            }
        }
    }

    // Unknowns: ln V, then the used diameters.
    let mut x0 = vec![v0.ln()];
    let mut lo = vec![v_lo.ln()];
    let mut hi = vec![v_hi.ln()];
    let mut step = vec![1e-5];
    for &i in &used {
        x0.push(d0[i].clamp(t.d_min, t.d_max));
        lo.push(t.d_min);
        hi.push(t.d_max);
        step.push(1e-5);
    }
    let mid = 0.5 * (t.d_min + t.d_max);
    let span = t.d_max - t.d_min;
    let unpack = |x: &[f64]| -> (f64, Vec<f64>) {
        let mut diam: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
        for (j, &i) in used.iter().enumerate() {
            diam[i] = x[1 + j];
        }
        (x[0].exp(), diam)
    };
    let residual = |x: &[f64]| -> Vec<f64> {
        let (v, diam) = unpack(x);
        let mut r: Vec<f64> = (0..fing.len()).map(|k| cents(ev.pitch(k, &diam, v, &c), fing[k].target_hz)).collect();
        // A whisper of regularisation picks one answer for charts with
        // more holes than independent notes.
        r.extend(used.iter().enumerate().map(|(j, _)| 1e-3 * (x[1 + j] - mid) / span));
        r
    };
    let fit = lm::minimize(residual, &x0, &lo, &hi, &step, 200);
    let (v, mut diam) = unpack(&fit.x);

    // Round the diameters, then re-fit the volume alone.
    if t.quantize > 0.0 {
        for &i in &used {
            diam[i] = ((diam[i] / t.quantize).round() * t.quantize).clamp(t.d_min, t.d_max);
        }
    }
    let diam_q = diam.clone();
    let vfit = lm::minimize(
        |x: &[f64]| (0..fing.len()).map(|k| cents(ev.pitch(k, &diam_q, x[0].exp(), &c), fing[k].target_hz)).collect(),
        &[v.ln()],
        &[v_lo.ln()],
        &[v_hi.ln()],
        &[1e-6],
        100,
    );
    let v = vfit.x[0].exp();

    let mut out = d.clone();
    for (h, &dd) in out.holes.iter_mut().zip(&diam) {
        h.diameter = dd;
    }
    set_param(&mut out, param_for_volume(d, v));
    // The window and voicing block do not scale, so re-check the volume.
    let vfinal = out.geometry().volume;
    if (vfinal - v).abs() > 1e-3 * v {
        let p = param_for_volume(&out, v);
        set_param(&mut out, p);
    }

    let prediction = model::predict(&out);
    let errs: Vec<f64> = prediction.notes.iter().map(|n| n.cents).collect();
    let rms = (errs.iter().map(|e| e * e).sum::<f64>() / errs.len() as f64).sqrt();
    let max_error = errs.iter().map(|e| e.abs()).fold(0.0, f64::max);
    let mut limits = Vec::new();
    let mut advice = Vec::new();
    for &i in &used {
        let name = format!("hole {}{}", i + 1, if d.holes[i].finger.is_empty() { String::new() } else { format!(" ({})", d.holes[i].finger) });
        if diam[i] <= t.d_min + 1e-6 {
            limits.push(format!("{name} at the {:.1} mm minimum", t.d_min));
        } else if diam[i] >= t.d_max - 1e-6 {
            limits.push(format!("{name} at the {:.1} mm maximum", t.d_max));
        }
    }
    let p = param(&out);
    let label = match t.vary {
        TuneVary::Scale => "body scale",
        TuneVary::Thickness => "thickness",
    };
    if (v - v_lo).abs() < 1e-3 * v_lo || (v - v_hi).abs() < 1e-3 * v_hi {
        limits.push(format!("{label} at its limit ({p:.2})"));
    }
    if max_error > 5.0 {
        let worst = prediction.notes.iter().max_by(|a, b| a.cents.abs().total_cmp(&b.cents.abs())).unwrap();
        let dir = if worst.cents > 0.0 { "sharp" } else { "flat" };
        advice.push(format!("{} stays {:+.0} cents {dir}", worst.note, worst.cents));
        if limits.iter().any(|l| l.contains("minimum")) {
            // Every step scales with the window conductance; a thicker wall
            // lengthens the hole necks so the same step needs a bigger hole.
            advice.push("holes hit the minimum size: widen or lengthen the window, thicken the wall, or lower d min".into());
        }
        if limits.iter().any(|l| l.contains("maximum")) {
            advice.push("holes hit the maximum size: shrink the window, thin the wall, raise d max, or add holes".into());
        }
        if limits.is_empty() {
            advice.push("this chart cannot hit every note exactly with one size per hole; try a chart with more holes".into());
        }
    }
    Ok((out, TuneReport { prediction, rms, max_error, limits, advice }))
}
