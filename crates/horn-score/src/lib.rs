//! horn-score: enclosure scores, a port of `waveopt_studio.enclosure_score`
//! (M4): `flat` (a target curve with weights) and `preference` (Olive 2004
//! terms, a "preference proxy").
//!
//! Both scorers read one [`Context`]: the on-axis complex pressure `P(f)`,
//! the lumped excursion, port velocity and power, and optional H/V orbits.
//! Every term is a formula with a ramp (1 at `good`, 0 at `bad`). Terms with
//! no input are left out and the weights of the others are renormalised to
//! 100. The distortion (`lem.nonlinear`) and structure (panel radiation)
//! terms have no inputs here yet, so they are always absent, exactly as in
//! Python when those inputs are `None`. The formulas are listed in
//! docs/enclosure.md ("Scores").

mod context;
pub mod dsp;
mod evaluate;
mod target;
pub mod waveguide;

use std::str::FromStr;

pub use context::Context;
pub use evaluate::{evaluate, BandError, Evaluation};
pub use num_complex::Complex64;
pub use target::{Smoothing, Target, TargetKind, DEFAULT_BAND};

pub const P_REF: f64 = 20e-6;
/// horn-lem's speed of sound: P carries e^{−jωd/C}.
pub const C: f64 = 343.0;

/// `FLAT_WEIGHTS` without the absent `distortion` (10) and `structure` (10).
pub const FLAT_WEIGHTS: [(&str, f64); 5] = [("target_error", 30.0), ("extension", 15.0), ("ripple", 15.0), ("time_domain", 15.0), ("headroom", 15.0)];
/// `PREF_WEIGHTS` without the absent `distortion` (10).
pub const PREF_WEIGHTS: [(&str, f64); 7] = [("nbd_on", 20.0), ("nbd_pir", 15.0), ("sm", 10.0), ("lfx", 15.0), ("tilt", 10.0), ("time_domain", 10.0), ("headroom", 10.0)];
/// Subscore keys Python reports as `null` because their inputs are absent.
pub const FLAT_ABSENT: [&str; 2] = ["distortion", "structure"];
pub const PREF_ABSENT: [&str; 1] = ["distortion"];

/// H/V orbits (`metrics.Polars`): `h[freq][angle]`, `v[freq][angle]`
/// complex pressures (Pa), angles −180..180°.
#[derive(Clone, Debug)]
pub struct Polars {
    pub freqs: Vec<f64>,
    pub angles: Vec<f64>,
    pub h: Vec<Vec<Complex64>>,
    pub v: Vec<Vec<Complex64>>,
}

impl Polars {
    /// `Polars.sorted`: rows in increasing frequency.
    pub fn sorted(&self) -> Polars {
        let mut order: Vec<usize> = (0..self.freqs.len()).collect();
        order.sort_by(|&a, &b| self.freqs[a].total_cmp(&self.freqs[b]));
        Polars {
            freqs: order.iter().map(|&i| self.freqs[i]).collect(),
            angles: self.angles.clone(),
            h: order.iter().map(|&i| self.h[i].clone()).collect(),
            v: order.iter().map(|&i| self.v[i].clone()).collect(),
        }
    }

    fn check(&self) -> Result<(), String> {
        let (nf, na) = (self.freqs.len(), self.angles.len());
        let ok = |m: &[Vec<Complex64>]| m.len() == nf && m.iter().all(|r| r.len() == na);
        if ok(&self.h) && ok(&self.v) {
            Ok(())
        } else {
            Err(format!("polars: h and v must be {nf} × {na} (freqs × angles)"))
        }
    }
}

/// The headline scorer (`SCORERS`); both are always computed.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scorer {
    Flat,
    Preference,
}

impl Scorer {
    pub fn as_str(self) -> &'static str {
        match self {
            Scorer::Flat => "flat",
            Scorer::Preference => "preference",
        }
    }
}

impl FromStr for Scorer {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s {
            "flat" => Ok(Scorer::Flat),
            "preference" => Ok(Scorer::Preference),
            _ => Err("scorer must be one of flat, preference".into()),
        }
    }
}

/// `renormalised`: score (0–100) over the subscores that are present and
/// the weights actually used, scaled to sum to 100.
pub fn renormalised(subscores: &[(&str, Option<f64>)], weights: &[(&str, f64)]) -> (f64, Vec<(String, f64)>) {
    let get = |k: &str| subscores.iter().find(|(n, _)| *n == k).and_then(|(_, v)| *v);
    let present: Vec<(&str, f64, f64)> = weights.iter().filter_map(|&(k, w)| get(k).map(|s| (k, w, s))).collect();
    let total: f64 = present.iter().map(|p| p.1).sum();
    if total <= 0.0 {
        return (f64::NAN, vec![]);
    }
    let used: Vec<(String, f64)> = present.iter().map(|&(k, w, _)| (k.to_string(), 100.0 * w / total)).collect();
    let score = used.iter().zip(&present).map(|((_, u), p)| u * p.2).sum();
    (score, used)
}

/// `verdict`: Excellent ≥ 80, Good ≥ 65, Fair ≥ 50, else Problematic.
pub fn verdict(score: f64) -> &'static str {
    if !score.is_finite() {
        "Unknown"
    } else if score >= 80.0 {
        "Excellent"
    } else if score >= 65.0 {
        "Good"
    } else if score >= 50.0 {
        "Fair"
    } else {
        "Problematic"
    }
}

/// Port of `score()`: `{scorer, score, verdict, subscores, weights,
/// notes_good, notes_bad, figures, curves, scores{flat, preference},
/// target}`, non-finite numbers as null. Both scorers are always computed;
/// `scorer` picks the headline. `Err` for a user-chosen band without half
/// an octave inside the sweep (Python's `BandError`) or for inconsistent
/// input lengths; the default band that does not fit gives the unscored
/// result (`score` null, verdict "Unknown", the reason in `notes_bad`).
pub fn score(ctx: &Context, scorer: Scorer) -> Result<serde_json::Value, String> {
    match evaluate(ctx) {
        Ok(ev) => Ok(evaluate::scored_json(&ev, ctx, scorer)),
        Err(BandError::Band(msg)) => {
            // Only a band the user chose is an error: the default band does
            // not fit every valid sweep (e.g. 10–25 Hz).
            if ctx.target.band_hz != DEFAULT_BAND {
                return Err(msg);
            }
            Ok(evaluate::unscored_json(ctx, scorer))
        }
        Err(BandError::Input(msg)) => Err(msg),
    }
}
