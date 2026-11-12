//! Resonance frequency from a few BEM impedance samples.
//!
//! Seen from a small piston inside the cavity, the Helmholtz resonance is
//! a parallel resonance: |Z| peaks and Im(Y), Y = 1/Z, changes sign. The
//! BEM has radiation loss only, so the peak is sharp, but Im(Y) is smooth
//! and nearly linear in f there, so a sign change is easy to bracket.

use serde::{Deserialize, Serialize};

/// One BEM sample: frequency (Hz) and the drive-patch impedance.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct Sample {
    pub f: f64,
    pub re: f64,
    pub im: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Resonance {
    /// Estimated resonance (Hz).
    pub f0: f64,
    /// True when two samples straddle the sign change.
    pub bracketed: bool,
    /// Width of the bracket relative to f0 (or the extrapolation distance).
    pub uncertainty: f64,
}

fn im_y(s: &Sample) -> f64 {
    let m = s.re * s.re + s.im * s.im;
    -s.im / m.max(1e-300)
}

/// Locate the Im(Y) zero. With a bracket, interpolates between the two
/// straddling samples (secant). Without one, extrapolates linearly from the
/// two samples nearest the zero so the caller can re-bracket around it.
pub fn fit(samples: &[Sample]) -> Option<Resonance> {
    let mut s: Vec<Sample> = samples.iter().copied().filter(|s| s.f > 0.0 && (s.re.is_finite() && s.im.is_finite())).collect();
    s.sort_by(|a, b| a.f.total_cmp(&b.f));
    s.dedup_by(|a, b| a.f == b.f);
    if s.len() < 2 {
        return None;
    }
    let y: Vec<f64> = s.iter().map(im_y).collect();
    // The narrowest straddling pair wins (refinement samples are dense).
    let mut best: Option<(f64, f64)> = None;
    for i in 0..s.len() - 1 {
        if (y[i] <= 0.0) != (y[i + 1] <= 0.0) {
            let f0 = s[i].f + (s[i + 1].f - s[i].f) * y[i] / (y[i] - y[i + 1]);
            let w = (s[i + 1].f - s[i].f) / f0;
            if best.map_or(true, |(_, bw)| w < bw) {
                best = Some((f0, w));
            }
        }
    }
    if let Some((f0, w)) = best {
        return Some(Resonance { f0, bracketed: true, uncertainty: w });
    }
    // Extrapolate from the end with the smallest |Im Y|.
    let (a, b) = if y[0].abs() < y[y.len() - 1].abs() { (0, 1) } else { (s.len() - 1, s.len() - 2) };
    let slope = (y[b] - y[a]) / (s[b].f - s[a].f);
    let f0 = if slope.abs() > 0.0 { s[a].f - y[a] / slope } else { f64::NAN };
    let f0 = if f0.is_finite() && f0 > 0.0 { f0.clamp(0.5 * s[0].f, 2.0 * s[s.len() - 1].f) } else { if a == 0 { 0.8 * s[0].f } else { 1.25 * s[a].f } };
    Some(Resonance { f0, bracketed: false, uncertainty: (f0 - s[a].f).abs() / f0 })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Parallel resonance Z = 1 / (jωC + 1/(R + jωM)).
    fn z(f: f64, f0: f64) -> Sample {
        let w = 2.0 * std::f64::consts::PI * f;
        let w0 = 2.0 * std::f64::consts::PI * f0;
        let (cap, r) = (1e-6, 0.5);
        let m = 1.0 / (w0 * w0 * cap);
        // Y = jωC + 1/(R + jωM)
        let den = r * r + (w * m).powi(2);
        let yr = r / den;
        let yi = w * cap - w * m / den;
        let my = yr * yr + yi * yi;
        Sample { f, re: yr / my, im: -yi / my }
    }

    #[test]
    fn brackets_and_refines() {
        let f0 = 612.3;
        let coarse: Vec<Sample> = [0.85, 0.95, 1.05, 1.15].iter().map(|k| z(k * 600.0, f0)).collect();
        let r = fit(&coarse).unwrap();
        assert!(r.bracketed);
        assert!((r.f0 - f0).abs() / f0 < 0.01, "{}", r.f0);
        let mut all = coarse.clone();
        all.extend([0.995, 1.0, 1.005].iter().map(|k| z(k * r.f0, f0)));
        let r2 = fit(&all).unwrap();
        assert!((r2.f0 - f0).abs() / f0 < 1e-4, "{}", r2.f0);
    }

    #[test]
    fn extrapolates_without_bracket() {
        let s: Vec<Sample> = [400.0, 450.0].iter().map(|&f| z(f, 520.0)).collect();
        let r = fit(&s).unwrap();
        assert!(!r.bracketed);
        assert!(r.f0 > 450.0, "{}", r.f0);
    }
}
