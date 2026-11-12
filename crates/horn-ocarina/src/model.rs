//! Lumped Helmholtz model of a vessel flute.
//!
//! The cavity (volume V) is the spring, and every opening is a mass of air
//! in parallel. Opening i has conductance G = A / L_eff (mm), where L_eff is
//! the wall it passes through plus the end corrections. The passive
//! resonance is
//!
//!   f = c / 2π · √( (G_window + Σ_open G_i) / (s_V · V) ),
//!
//! and the played pitch adds `cents_offset` for the jet and blowing pressure.
//! Hole position does not enter until the cavity stops being small against
//! the wavelength, so notes near the first cavity mode get a warning.

use std::f64::consts::PI;

use horn_geometry::ocarina::fingering::{self, Fingering};
use horn_geometry::ocarina::{speed_of_sound, OcarinaDesign, OcarinaGeometry};
use serde::Serialize;

/// Model-only parameters that calibration adjusts, split out of the design
/// so fits can perturb them without cloning geometry.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Coeffs {
    pub alpha_in: f64,
    pub alpha_out: f64,
    pub beta: f64,
    pub kappa: f64,
    pub volume_scale: f64,
    /// Added to every acoustic hole diameter (mm), for "as printed" fits.
    pub d_shift: f64,
    pub cents_offset: f64,
}

impl Coeffs {
    pub fn of(d: &OcarinaDesign) -> Self {
        let m = &d.model;
        Self {
            alpha_in: m.alpha_in,
            alpha_out: m.alpha_out,
            beta: m.beta_window,
            kappa: m.kappa,
            volume_scale: m.volume_scale,
            d_shift: 0.0,
            cents_offset: m.cents_offset,
        }
    }
}

/// Conductance (mm) of a round hole of diameter `d` through `length` mm.
pub fn hole_conductance(d: f64, length: f64, c: &Coeffs) -> f64 {
    let d = d.max(0.0);
    let r = 0.5 * d;
    PI * r * r / (length + c.kappa * (c.alpha_in + c.alpha_out) * r).max(1e-9)
}

/// Diameter (mm) with conductance `g` through `length` mm (inverse of
/// [`hole_conductance`], monotone, by bisection).
pub fn diameter_for(g: f64, length: f64, c: &Coeffs) -> f64 {
    let (mut lo, mut hi) = (0.0, 200.0);
    for _ in 0..80 {
        let mid = 0.5 * (lo + hi);
        if hole_conductance(mid, length, c) < g {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    0.5 * (lo + hi)
}

/// Window conductance (mm): rectangle of `area` through an effective neck.
pub fn window_conductance(g: &OcarinaGeometry, c: &Coeffs) -> f64 {
    let a = g.voicing.area;
    a / (g.voicing.neck + c.kappa * c.beta * a.sqrt()).max(1e-9)
}

/// Passive resonance (Hz) for total conductance `gt` (mm) in volume `v` (mm³).
pub fn helmholtz_hz(gt: f64, v: f64, c_mm_s: f64) -> f64 {
    c_mm_s / (2.0 * PI) * (gt / v.max(1e-9)).max(0.0).sqrt()
}

pub fn cents(f: f64, reference: f64) -> f64 {
    1200.0 * (f / reference).log2()
}

#[derive(Debug, Clone, Serialize)]
pub struct NotePrediction {
    pub note: String,
    pub midi: i32,
    pub target_hz: f64,
    /// Predicted played pitch (Hz) and its error against the target (cents).
    pub hz: f64,
    pub cents: f64,
    pub open: Vec<usize>,
    /// Last BEM resonance and played measurement for this fingering, if any.
    pub bem_hz: Option<f64>,
    pub measured_hz: Option<f64>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Prediction {
    pub notes: Vec<NotePrediction>,
    pub volume_cm3: f64,
    pub window_conductance: f64,
    pub hole_conductance: Vec<f64>,
    pub f_mode1: f64,
    pub speed_of_sound: f64,
    /// Worst |cents| over the notes.
    pub max_error: f64,
}

/// Everything needed to evaluate pitches quickly for one geometry.
pub struct Evaluator {
    pub geometry: OcarinaGeometry,
    pub fingerings: Vec<Fingering>,
    pub c_mm_s: f64,
    offsets: Vec<f64>,
}

impl Evaluator {
    pub fn new(d: &OcarinaDesign) -> Self {
        let geometry = d.geometry();
        let fingerings = fingering::fingerings(d);
        let cal = &d.calibration;
        let offsets = (0..fingerings.len())
            .map(|k| if cal.use_bem_offsets { cal.bem_offsets_cents.get(k).copied().unwrap_or(0.0) } else { 0.0 })
            .collect();
        Self { geometry, fingerings, c_mm_s: speed_of_sound(d.tuning.temperature_c) * 1000.0, offsets }
    }

    /// Hole conductances for acoustic diameters `diam` (mm).
    pub fn hole_g(&self, diam: &[f64], c: &Coeffs) -> Vec<f64> {
        self.geometry.holes.iter().zip(diam).map(|(h, &d)| hole_conductance(d + c.d_shift, h.length, c)).collect()
    }

    /// Played pitch (Hz) of fingering `k`.
    pub fn pitch(&self, k: usize, diam: &[f64], volume: f64, c: &Coeffs) -> f64 {
        let g = self.hole_g(diam, c);
        self.pitch_g(k, &g, volume, c)
    }

    pub fn pitch_g(&self, k: usize, g: &[f64], volume: f64, c: &Coeffs) -> f64 {
        let gt = window_conductance(&self.geometry, c) + self.fingerings[k].open.iter().map(|&i| g.get(i).copied().unwrap_or(0.0)).sum::<f64>();
        let f = helmholtz_hz(gt, c.volume_scale * volume, self.c_mm_s);
        f * 2f64.powf((c.cents_offset + self.offset(k)) / 1200.0)
    }

    /// Fixed per-fingering offset (cents) from BEM calibration.
    pub fn offset(&self, k: usize) -> f64 {
        self.offsets.get(k).copied().unwrap_or(0.0)
    }
}

/// Predicted pitch of every fingering.
pub fn predict(d: &OcarinaDesign) -> Prediction {
    let ev = Evaluator::new(d);
    let c = Coeffs::of(d);
    let diam: Vec<f64> = d.holes.iter().map(|h| h.diameter).collect();
    let g = ev.hole_g(&diam, &c);
    let gw = window_conductance(&ev.geometry, &c);
    let lookup = |list: &Vec<horn_geometry::ocarina::design::Measurement>, k: usize, open: &Vec<usize>| {
        list.iter().rev().find(|m| m.fingering == k && &m.open == open && m.hz > 0.0).map(|m| m.hz)
    };
    let notes: Vec<NotePrediction> = ev
        .fingerings
        .iter()
        .enumerate()
        .map(|(k, f)| {
            let hz = ev.pitch_g(k, &g, ev.geometry.volume, &c);
            let mut warnings = Vec::new();
            if hz > 0.6 * ev.geometry.f_mode1 {
                warnings.push(format!("{:.0}% of the first cavity mode: hole placement starts to matter", 100.0 * hz / ev.geometry.f_mode1));
            }
            NotePrediction {
                note: f.note.clone(),
                midi: f.midi,
                target_hz: f.target_hz,
                hz,
                cents: cents(hz, f.target_hz),
                open: f.open.clone(),
                bem_hz: lookup(&d.calibration.bem, k, &f.open),
                measured_hz: lookup(&d.calibration.measurements, k, &f.open),
                warnings,
            }
        })
        .collect();
    let max_error = notes.iter().map(|n| n.cents.abs()).fold(0.0, f64::max);
    Prediction {
        notes,
        volume_cm3: ev.geometry.volume / 1000.0,
        window_conductance: gw,
        hole_conductance: g,
        f_mode1: ev.geometry.f_mode1,
        speed_of_sound: ev.c_mm_s / 1000.0,
        max_error,
    }
}
