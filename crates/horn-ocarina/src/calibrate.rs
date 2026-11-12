//! Fit model coefficients to measured pitches.
//!
//! Played pitches of a print fit the hole-size bias of the printer
//! (`d_bias`), the end-correction scale `kappa` and the jet offset
//! `cents_offset`. BEM resonances (no jet, exact geometry) fit `kappa` and
//! the window coefficient `beta_window` instead. Gaussian priors keep a fit
//! from a few notes well posed.

use horn_geometry::ocarina::design::{Measurement, OcarinaDesign};
use serde::Serialize;

use crate::lm;
use crate::model::{cents, diameter_for, hole_conductance, Coeffs, Evaluator};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Source {
    /// Played pitches of a print (`calibration.measurements`).
    Played,
    /// BEM passive resonances (`calibration.bem`).
    Bem,
}

#[derive(Debug, Clone, Serialize)]
pub struct Param {
    pub name: &'static str,
    pub value: f64,
    pub sigma: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Residual {
    pub fingering: usize,
    pub note: String,
    pub measured_hz: f64,
    pub before_cents: f64,
    pub after_cents: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Calibration {
    pub source: Source,
    pub params: Vec<Param>,
    pub residuals: Vec<Residual>,
    /// RMS model error before and after (cents).
    pub rms_before: f64,
    pub rms_after: f64,
    /// For BEM fits: per-fingering residual after the fit (cents), to
    /// store as `calibration.bem_offsets_cents`.
    pub offsets_cents: Vec<f64>,
    /// The design with the fitted coefficients applied.
    pub design: OcarinaDesign,
}

/// Measurement noise of a steady played note (cents).
const SIGMA_CENTS: f64 = 5.0;

struct Prior {
    name: &'static str,
    mean: f64,
    sigma: f64,
    lo: f64,
    hi: f64,
}

/// Measurements that still match the current chart.
fn usable<'a>(ev: &Evaluator, list: &'a [Measurement]) -> Vec<&'a Measurement> {
    list.iter().filter(|m| m.hz > 0.0 && ev.fingerings.get(m.fingering).is_some_and(|f| f.open == m.open)).collect()
}

pub fn calibrate(d: &OcarinaDesign, source: Source) -> Result<Calibration, String> {
    let ev = Evaluator::new(d);
    let list = match source {
        Source::Played => &d.calibration.measurements,
        Source::Bem => &d.calibration.bem,
    };
    let meas = usable(&ev, list);
    if meas.is_empty() {
        return Err("no measurements match the current fingering chart".into());
    }
    let base = Coeffs::of(d);
    let m = &d.model;
    let priors: Vec<Prior> = match source {
        Source::Played => vec![
            Prior { name: "d_bias", mean: 0.0, sigma: 0.3, lo: -2.0, hi: 2.0 },
            Prior { name: "kappa", mean: m.kappa, sigma: 0.15, lo: 0.3, hi: 3.0 },
            Prior { name: "cents_offset", mean: m.cents_offset, sigma: 60.0, lo: -400.0, hi: 400.0 },
        ],
        Source::Bem => vec![
            Prior { name: "kappa", mean: m.kappa, sigma: 0.3, lo: 0.3, hi: 3.0 },
            Prior { name: "beta_window", mean: m.beta_window, sigma: 0.5, lo: 0.1, hi: 5.0 },
        ],
    };
    // BEM has no jet: compare passive resonances without the played offset
    // or old BEM offsets.
    let coeffs = |x: &[f64]| -> Coeffs {
        let mut c = base;
        if source == Source::Bem {
            c.cents_offset = 0.0;
        }
        for (p, &v) in priors.iter().zip(x) {
            match p.name {
                "d_bias" => c.d_shift = v,
                "kappa" => c.kappa = v,
                "cents_offset" => c.cents_offset = v,
                "beta_window" => c.beta = v,
                _ => {}
            }
        }
        c
    };
    let diam: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
    let v = ev.geometry.volume;
    let offset = |k: usize| if source == Source::Bem { ev.offset(k) } else { 0.0 };
    let model_cents = |x: &[f64], mm: &Measurement| {
        let c = coeffs(x);
        cents(ev.pitch(mm.fingering, &diam, v, &c), mm.hz) - offset(mm.fingering)
    };
    let residual = |x: &[f64]| -> Vec<f64> {
        let mut r: Vec<f64> = meas.iter().map(|mm| model_cents(x, mm) / SIGMA_CENTS).collect();
        r.extend(priors.iter().zip(x).map(|(p, &v)| (v - p.mean) / p.sigma));
        r
    };
    let x0: Vec<f64> = priors.iter().map(|p| p.mean).collect();
    let lo: Vec<f64> = priors.iter().map(|p| p.lo).collect();
    let hi: Vec<f64> = priors.iter().map(|p| p.hi).collect();
    let step: Vec<f64> = priors.iter().map(|p| 1e-4 * p.sigma).collect();
    let fit = lm::minimize(&residual, &x0, &lo, &hi, &step, 200);
    let jtj = fit.jacobian.transpose() * &fit.jacobian;
    let cov = jtj.try_inverse();
    let params: Vec<Param> = priors
        .iter()
        .enumerate()
        .map(|(i, p)| Param { name: p.name, value: fit.x[i], sigma: cov.as_ref().map_or(f64::NAN, |c| c[(i, i)].max(0.0).sqrt()) })
        .collect();
    let residuals: Vec<Residual> = meas
        .iter()
        .map(|mm| Residual {
            fingering: mm.fingering,
            note: ev.fingerings[mm.fingering].note.clone(),
            measured_hz: mm.hz,
            before_cents: model_cents(&x0, mm),
            after_cents: model_cents(&fit.x, mm),
        })
        .collect();
    let rms = |f: &dyn Fn(&Residual) -> f64| (residuals.iter().map(|r| f(r).powi(2)).sum::<f64>() / residuals.len() as f64).sqrt();

    let mut out = d.clone();
    for p in &params {
        match p.name {
            // Holes really are `d_shift` larger than designed: print the
            // next one that much smaller to land on the design diameter.
            "d_bias" => out.model.d_bias = d.model.d_bias + p.value,
            "kappa" => out.model.kappa = p.value,
            "cents_offset" => out.model.cents_offset = p.value,
            "beta_window" => out.model.beta_window = p.value,
            _ => {}
        }
    }
    let mut offsets_cents = Vec::new();
    if source == Source::Bem {
        // What the coefficients cannot explain stays as a per-note offset.
        offsets_cents = vec![0.0; ev.fingerings.len()];
        for r in &residuals {
            offsets_cents[r.fingering] = -r.after_cents + offset(r.fingering);
        }
        out.calibration.bem_offsets_cents = offsets_cents.clone();
    }
    Ok(Calibration {
        source,
        params,
        rms_before: rms(&|r| r.before_cents),
        rms_after: rms(&|r| r.after_cents),
        residuals,
        offsets_cents,
        design: out,
    })
}

#[derive(Debug, Clone, Serialize)]
pub struct Ream {
    pub hole: usize,
    pub finger: String,
    /// Current acoustic diameter of the print (mm) and the drill size that
    /// brings its note in tune; `None` when the hole would have to shrink.
    pub current: f64,
    pub drill_to: Option<f64>,
    pub note: String,
    pub cents_now: f64,
}

/// Drill-out sizes that fix a print which plays flat on some notes, using
/// a calibrated design. Holes are visited in the chart's order: each note
/// that opens exactly one new hole sets that hole's size. A note can only
/// be raised by enlarging a hole, so sharp notes are reported unfixable.
/// `shift` is the fitted hole-size error of the print (mm, the `d_bias`
/// parameter of a played calibration).
pub fn ream_advice(d: &OcarinaDesign, shift: f64) -> Vec<Ream> {
    let ev = Evaluator::new(d);
    let c = Coeffs::of(d);
    let v = ev.geometry.volume;
    let mut diam: Vec<f64> = d.holes.iter().map(|h| h.diameter + shift).collect();
    let mut out = Vec::new();
    let mut seen: Vec<usize> = Vec::new();
    for (k, f) in ev.fingerings.iter().enumerate() {
        let new: Vec<usize> = f.open.iter().copied().filter(|i| !seen.contains(i)).collect();
        seen.extend(&new);
        if new.len() != 1 {
            continue;
        }
        let i = new[0];
        let now = cents(ev.pitch(k, &diam, v, &c), f.target_hz);
        let length = ev.geometry.holes[i].length;
        // Conductance this fingering needs, less the other open holes.
        let gw = crate::model::window_conductance(&ev.geometry, &c);
        let fp = f.target_hz * 2f64.powf(-(c.cents_offset + ev.offset(k)) / 1200.0);
        let need = c.volume_scale * v * (2.0 * std::f64::consts::PI * fp / ev.c_mm_s).powi(2) - gw;
        let others: f64 = f.open.iter().filter(|&&j| j != i).map(|&j| hole_conductance(diam[j], ev.geometry.holes[j].length, &c)).sum();
        let target = diameter_for((need - others).max(0.0), length, &c);
        let drill = if target > diam[i] + 0.05 { Some(target) } else { None };
        out.push(Ream { hole: i, finger: d.holes[i].finger.clone(), current: diam[i], drill_to: drill, note: f.note.clone(), cents_now: now });
        if let Some(t) = drill {
            diam[i] = t;
        }
    }
    out
}
