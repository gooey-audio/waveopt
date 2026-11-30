//! Numerical primitives: the numpy semantics the scorer relies on (`interp`,
//! `gradient`, `unwrap`, `median`, `round`) and the frequency/time-domain
//! measures of `enclosure_score.py` and `metrics.py`.

use std::f64::consts::PI;

use num_complex::Complex64;
use rustfft::FftPlanner;

use crate::target::Smoothing;
use crate::{Polars, P_REF};

// ------------------------------------------------------------------ numpy
/// `np.interp`: linear, held at the ends; `xp` increasing.
pub fn interp(x: f64, xp: &[f64], fp: &[f64]) -> f64 {
    let n = xp.len();
    if n == 0 {
        return f64::NAN;
    }
    if x.is_nan() {
        return f64::NAN;
    }
    if x <= xp[0] {
        return fp[0];
    }
    if x >= xp[n - 1] {
        return fp[n - 1];
    }
    // First index with xp[j] > x; x lies in [xp[j-1], xp[j]).
    let j = xp.partition_point(|&v| v <= x);
    let (x0, x1, y0, y1) = (xp[j - 1], xp[j], fp[j - 1], fp[j]);
    if x == x0 {
        return y0;
    }
    (y1 - y0) / (x1 - x0) * (x - x0) + y0
}

pub fn interp_all(x: &[f64], xp: &[f64], fp: &[f64]) -> Vec<f64> {
    x.iter().map(|&v| interp(v, xp, fp)).collect()
}

/// `np.gradient(y, x)` (or unit spacing when `x` is None): second-order
/// central differences inside (non-uniform formula), first order at the ends.
pub fn gradient(y: &[f64], x: Option<&[f64]>) -> Vec<f64> {
    let n = y.len();
    if n < 2 {
        return vec![f64::NAN; n];
    }
    let xs = |i: usize| x.map_or(i as f64, |x| x[i]);
    let mut g = vec![0.0; n];
    g[0] = (y[1] - y[0]) / (xs(1) - xs(0));
    g[n - 1] = (y[n - 1] - y[n - 2]) / (xs(n - 1) - xs(n - 2));
    for i in 1..n - 1 {
        let (d1, d2) = (xs(i) - xs(i - 1), xs(i + 1) - xs(i));
        if x.is_none() {
            g[i] = (y[i + 1] - y[i - 1]) / 2.0;
        } else {
            let a = -d2 / (d1 * (d1 + d2));
            let b = (d2 - d1) / (d1 * d2);
            let c = d1 / (d2 * (d1 + d2));
            g[i] = a * y[i - 1] + b * y[i] + c * y[i + 1];
        }
    }
    g
}

/// `np.unwrap` (period 2π, discontinuity π).
pub fn unwrap(p: &[f64]) -> Vec<f64> {
    let mut out = p.to_vec();
    let mut corr = 0.0;
    for i in 1..p.len() {
        let dd = p[i] - p[i - 1];
        let mut m = (dd + PI).rem_euclid(2.0 * PI) - PI;
        if m == -PI && dd > 0.0 {
            m = PI;
        }
        if dd.abs() >= PI {
            corr += m - dd;
        }
        out[i] = p[i] + corr;
    }
    out
}

/// `np.median` (NaN if any element is NaN or the slice is empty).
pub fn median(v: &[f64]) -> f64 {
    if v.is_empty() || v.iter().any(|x| x.is_nan()) {
        return f64::NAN;
    }
    let mut s = v.to_vec();
    s.sort_by(f64::total_cmp);
    let n = s.len();
    if n % 2 == 1 {
        s[n / 2]
    } else {
        0.5 * (s[n / 2 - 1] + s[n / 2])
    }
}

pub fn mean(v: impl IntoIterator<Item = f64>) -> f64 {
    let (s, n) = v.into_iter().fold((0.0, 0usize), |(s, n), x| (s + x, n + 1));
    if n == 0 {
        f64::NAN
    } else {
        s / n as f64
    }
}

/// `np.nanmean`.
pub fn nanmean(v: impl IntoIterator<Item = f64>) -> f64 {
    mean(v.into_iter().filter(|x| !x.is_nan()))
}

/// `np.max` (NaN propagates; NaN when empty, where numpy raises).
pub fn max(v: impl IntoIterator<Item = f64>) -> f64 {
    let mut it = v.into_iter();
    let Some(first) = it.next() else { return f64::NAN };
    it.fold(first, |m, x| if m.is_nan() || x.is_nan() { f64::NAN } else { m.max(x) })
}

pub fn min(v: impl IntoIterator<Item = f64>) -> f64 {
    -max(v.into_iter().map(|x| -x))
}

/// `np.nanmax` (NaN when every element is NaN).
pub fn nanmax(v: impl IntoIterator<Item = f64>) -> f64 {
    v.into_iter().filter(|x| !x.is_nan()).fold(f64::NAN, f64::max)
}

/// `np.round(x, d)`: half to even on `x·10^d`.
pub fn np_round(x: f64, d: i32) -> f64 {
    let s = 10f64.powi(d);
    (x * s).round_ties_even() / s
}

/// Python's `round(x, d)` (correctly rounded decimal).
pub fn py_round(x: f64, d: usize) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{x:.d$}").parse().unwrap_or(x)
}

/// First index where `mask` is true (`np.argmax` of a boolean array: 0 when none).
pub fn argmax_bool(mask: &[bool]) -> usize {
    mask.iter().position(|&m| m).unwrap_or(0)
}

/// `metrics.spl`: dB re 20 µPa.
pub fn spl(p: Complex64) -> f64 {
    20.0 * (p.norm().max(1e-30) / P_REF).log10()
}

/// `metrics._ramp`: 1 at `good`, 0 at `bad`, linear between; 0.5 when `x`
/// is not finite.
pub fn ramp(x: f64, good: f64, bad: f64) -> f64 {
    if !x.is_finite() {
        return 0.5;
    }
    ((x - bad) / (good - bad)).clamp(0.0, 1.0)
}

/// `metrics.energy_mean_db`: power average of dB curves.
fn energy_mean_db(curves: &[&[f64]]) -> Vec<f64> {
    let n = curves.first().map_or(0, |c| c.len());
    (0..n)
        .map(|i| 10.0 * (curves.iter().map(|c| 10f64.powf(c[i] / 10.0)).sum::<f64>() / curves.len() as f64).log10())
        .collect()
}

// ------------------------------------------------------------- smoothing
/// `smoothing_width_oct`: FWHM (octaves) of the smoothing kernel at `f`.
pub fn smoothing_width_oct(f: f64, kind: Smoothing) -> f64 {
    match kind.fraction() {
        Some(n) => 1.0 / n,
        None => {
            let erb = 24.7 * (4.37 * f / 1000.0 + 1.0); // Glasberg & Moore 1990
            (erb / (f * 2f64.ln())).max(1.0 / 6.0)
        }
    }
}

/// `smooth`: Gaussian smoothing in log2 f (FWHM 1/N oct, or ERB floored at
/// 1/6 oct) of `y` (dB), each sample weighted by its log-frequency cell, the
/// kernel renormalised where it runs off the ends.
pub fn smooth(f: &[f64], y: &[f64], kind: Smoothing) -> Vec<f64> {
    if f.len() < 3 {
        return y.to_vec();
    }
    let x: Vec<f64> = f.iter().map(|v| v.log2()).collect();
    let cell = gradient(&x, None);
    let fwhm = 2.0 * (2.0 * 2f64.ln()).sqrt();
    (0..f.len())
        .map(|i| {
            let sigma = smoothing_width_oct(f[i], kind) / fwhm;
            let (mut num, mut den) = (0.0, 0.0);
            for j in 0..f.len() {
                let d = (x[j] - x[i]) / sigma;
                let k = (-0.5 * d * d).exp() * cell[j];
                num += k * y[j];
                den += k;
            }
            num / den
        })
        .collect()
}

// ------------------------------------------------------------- time domain
const GD_BL_F: [f64; 5] = [500.0, 1000.0, 2000.0, 4000.0, 8000.0];
const GD_BL_MS: [f64; 5] = [3.2, 2.0, 1.0, 1.5, 2.0];

/// `gd_threshold_ms`: Blauert & Laws 1978 at 500 Hz–8 kHz (log-interpolated,
/// held above); below 500 Hz max(3.2 ms, one period), a convention.
pub fn gd_threshold_ms(f: f64) -> f64 {
    if f < 500.0 {
        return 3.2f64.max(1000.0 / f);
    }
    let lx = GD_BL_F.map(f64::ln);
    interp(f.ln(), &lx, &GD_BL_MS)
}

/// `group_delay_ms`: −dφ/dω (ms) from the unwrapped phase, `np.gradient`
/// against ω.
pub fn group_delay_ms(f: &[f64], p: &[Complex64]) -> Vec<f64> {
    let ph = unwrap(&p.iter().map(|z| z.arg()).collect::<Vec<_>>());
    let w: Vec<f64> = f.iter().map(|v| 2.0 * PI * v).collect();
    gradient(&ph, Some(&w)).into_iter().map(|g| -g * 1e3).collect()
}

/// `butterworth_hp2`: s²/(s² + √2 s + 1), s = j f/fc.
pub fn butterworth_hp2(f: f64, fc: f64) -> Complex64 {
    let s = Complex64::new(0.0, f / fc);
    s * s / (s * s + 2f64.sqrt() * s + 1.0)
}

/// `_spectrum`: P on the linear IRFFT grid (Fs = 4·band_hi), magnitude (dB)
/// and unwrapped phase interpolated in log f, the top group delay kept above
/// the data, a half-cosine taper over the lowest 1/3 oct and a zero-phase
/// half-cosine lowpass from band_hi to 1.5·band_hi. Returns (fl, h, fs).
fn spectrum(f: &[f64], p: &[Complex64], band_hi: f64, n: usize) -> (Vec<f64>, Vec<Complex64>, f64) {
    let fs = 4.0 * band_hi;
    let fl: Vec<f64> = (0..=n / 2).map(|i| i as f64 * fs / n as f64).collect();
    let lf_data: Vec<f64> = f.iter().map(|v| v.ln()).collect();
    let mag: Vec<f64> = p.iter().map(|z| 20.0 * z.norm().max(1e-30).log10()).collect();
    let ph = unwrap(&p.iter().map(|z| z.arg()).collect::<Vec<_>>());
    let (f0, fe) = (f[0], f[f.len() - 1]);
    let k = f.len();
    let slope = if k > 1 { (ph[k - 1] - ph[k - 2]) / (f[k - 1] - f[k - 2]) } else { 0.0 };
    let mut h: Vec<Complex64> = fl
        .iter()
        .map(|&v| {
            let fp = if v > 0.0 { v } else { f0 };
            let m = interp(fp.ln(), &lf_data, &mag);
            let a = if v > fe { ph[k - 1] + slope * (v - fe) } else { interp(fp.ln(), &lf_data, &ph) };
            let lo = ((fp / f0).log2() * 3.0).clamp(0.0, 1.0);
            let w_lo = if v < f0 { 0.0 } else { 0.5 - 0.5 * (PI * lo).cos() };
            let hi = ((v - band_hi) / (0.5 * band_hi)).clamp(0.0, 1.0);
            let w_hi = 0.5 + 0.5 * (PI * hi).cos();
            Complex64::from_polar(10f64.powf(m / 20.0), a) * w_lo * w_hi
        })
        .collect();
    h[0] = Complex64::new(0.0, 0.0);
    (fl, h, fs)
}

/// Inverse FFT, normalised by 1/n (`np.fft.ifft`).
fn ifft(mut x: Vec<Complex64>) -> Vec<Complex64> {
    let n = x.len();
    FftPlanner::new().plan_fft_inverse(n).process(&mut x);
    x.iter().map(|z| z / n as f64).collect()
}

/// `np.fft.irfft(h, n)` for even `n` (imaginary parts of DC and Nyquist dropped).
fn irfft(h: &[Complex64], n: usize) -> Vec<f64> {
    let mut full = vec![Complex64::new(0.0, 0.0); n];
    for (k, z) in h.iter().enumerate().take(n / 2 + 1) {
        full[k] = *z;
        if k > 0 && k < n / 2 {
            full[n - k] = z.conj();
        }
    }
    full[0].im = 0.0;
    full[n / 2].im = 0.0;
    ifft(full).into_iter().map(|z| z.re).collect()
}

/// Samples kept before t = 0 (the zero-phase lowpass's pre-ringing).
fn pre(n: usize) -> usize {
    n / 32
}

/// IRFFT length of `impulse_step` and `decay_cycles`.
pub const N_FFT: usize = 8192;

/// `impulse_step`: (t in s, impulse in 1/s per unit of P, step) from an
/// IRFFT of `spectrum`; t starts before 0. The step is the trapezoidal
/// running integral (at t_n, not t_n + T/2).
pub fn impulse_step(f: &[f64], p: &[Complex64], band_hi: f64, n: usize) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let (_, h, fs) = spectrum(f, p, band_hi, n);
    let mut x = irfft(&h, n);
    x.rotate_right(pre(n));
    let t = (0..n).map(|i| (i as f64 - pre(n) as f64) / fs).collect();
    let imp = x.iter().map(|v| v * fs).collect();
    let mut acc = 0.0;
    let step = x
        .iter()
        .map(|v| {
            acc += v;
            acc - 0.5 * v
        })
        .collect();
    (t, imp, step)
}

/// `decay_cycles`: cycles from the envelope peak to the last −20 dB point
/// of P after an octave band-pass around `f_r` (zero phase, cos² in log2 f,
/// FWHM 1 oct); the envelope is the magnitude of the analytic signal.
pub fn decay_cycles(f: &[f64], p: &[Complex64], f_r: f64, band_hi: f64, n: usize) -> f64 {
    let (fl, h, fs) = spectrum(f, p, band_hi, n);
    let mut full = vec![Complex64::new(0.0, 0.0); n];
    for (k, (&v, z)) in fl.iter().zip(&h).enumerate() {
        let x = (v.max(1e-9) / f_r).log2();
        let w = if x.abs() < 1.0 { (0.5 * PI * x).cos().powi(2) } else { 0.0 };
        full[k] = 2.0 * z * w;
    }
    full[0] *= 0.5;
    let mut env: Vec<f64> = ifft(full).iter().map(|z| z.norm()).collect();
    env.rotate_right(pre(n));
    env.truncate(n / 2);
    if !env.iter().any(|&e| e > 0.0) {
        return f64::NAN;
    }
    // np.argmax: the first maximum.
    let k = env.iter().enumerate().fold(0, |b, (i, &e)| if e > env[b] { i } else { b });
    let last = env[k..].iter().rposition(|&e| e >= 0.1 * env[k]).unwrap_or(0);
    last as f64 / fs * f_r
}

// ------------------------------------------------------------- preference
/// `nbd`: narrow-band deviation (Olive 2004), the mean over ½-oct bands from
/// `lo` that fit below `hi` of the mean |y − band mean| (dB).
pub fn nbd(f: &[f64], y: &[f64], lo: f64, hi: f64) -> f64 {
    let mut out = Vec::new();
    let mut k = 0i32;
    while lo * 2f64.powf((k + 1) as f64 / 2.0) <= hi * (1.0 + 1e-9) {
        let (a, b) = (lo * 2f64.powf(k as f64 / 2.0), lo * 2f64.powf((k + 1) as f64 / 2.0));
        let band: Vec<f64> = f.iter().zip(y).filter(|(v, _)| **v >= a && **v <= b).map(|(_, y)| *y).collect();
        if band.len() >= 2 {
            let m = mean(band.iter().copied());
            out.push(mean(band.iter().map(|v| (v - m).abs())));
        }
        k += 1;
    }
    mean(out)
}

/// `smoothness`: (SM, slope dB/oct), r² of a straight-line fit of y against
/// log2 f (Olive 2004), the total sum of squares floored at (0.5 dB)² per
/// point (convention).
pub fn smoothness(f: &[f64], y: &[f64], lo: f64, hi: f64) -> (f64, f64) {
    let (x, ys): (Vec<f64>, Vec<f64>) = f.iter().zip(y).filter(|(v, _)| **v >= lo && **v <= hi).map(|(v, y)| (v.log2(), *y)).unzip();
    if x.len() < 3 {
        return (f64::NAN, f64::NAN);
    }
    let (xm, ym) = (mean(x.iter().copied()), mean(ys.iter().copied()));
    let sxy: f64 = x.iter().zip(&ys).map(|(a, b)| (a - xm) * (b - ym)).sum();
    let sxx: f64 = x.iter().map(|a| (a - xm) * (a - xm)).sum();
    let slope = sxy / sxx;
    let icpt = ym - slope * xm;
    let ss_res: f64 = x.iter().zip(&ys).map(|(a, b)| (b - (slope * a + icpt)).powi(2)).sum();
    let ss_tot = ys.iter().map(|b| (b - ym).powi(2)).sum::<f64>().max(0.25 * x.len() as f64);
    (1.0 - ss_res / ss_tot, slope)
}

/// `olive_pref`: Olive 2004 preference rating with LFX = log10(f6_SP / 1 Hz).
pub fn olive_pref(nbd_on: f64, nbd_pir: f64, f6_sp_hz: f64, sm_pir: f64) -> f64 {
    12.69 - 2.49 * nbd_on - 2.99 * nbd_pir - 4.31 * f6_sp_hz.log10() + 2.32 * sm_pir
}

/// CTA-2034 curves from H/V orbits (`metrics.spinorama`), the ones the
/// scorer reads.
pub struct Spin {
    pub on_axis: Vec<f64>,
    pub listening_window: Vec<f64>,
    pub early_reflections: Vec<f64>,
    pub sound_power: Vec<f64>,
    pub pir: Vec<f64>,
}

/// `metrics.sound_power_weights`: spherical band weights at polar angle θ.
fn sound_power_weight(theta_deg: f64, step: f64) -> f64 {
    let t = theta_deg.to_radians();
    let h = step.to_radians() / 2.0;
    (t - h).clamp(0.0, PI).cos() - (t + h).clamp(0.0, PI).cos()
}

/// `metrics.spinorama` (on axis, sound power and PIR) on the polars' own
/// frequency order.
pub fn spinorama(p: &Polars) -> Spin {
    let to_db = |m: &[Vec<Complex64>]| -> Vec<Vec<f64>> { m.iter().map(|r| r.iter().map(|z| spl(*z)).collect()).collect() };
    let (sh, sv) = (to_db(&p.h), to_db(&p.v));
    let ang = &p.angles;
    let idx = |a: f64| ang.iter().enumerate().fold(0, |b, (i, x)| if (x - a).abs() < (ang[b] - a).abs() { i } else { b });
    let col = |s: &[Vec<f64>], a: f64| -> Vec<f64> {
        let i = idx(a);
        s.iter().map(|r| r[i]).collect()
    };
    let h = |a: f64| col(&sh, a);
    let v = |a: f64| col(&sv, a);
    let mean_of = |cs: Vec<Vec<f64>>| energy_mean_db(&cs.iter().map(Vec::as_slice).collect::<Vec<_>>());
    let on = h(0.0);
    let lw = mean_of(vec![on.clone(), v(10.0), v(-10.0), h(10.0), h(-10.0), h(20.0), h(-20.0), h(30.0), h(-30.0)]);
    let floor = mean_of(vec![v(-20.0), v(-30.0), v(-40.0)]);
    let ceiling = mean_of(vec![v(40.0), v(50.0), v(60.0)]);
    let front = mean_of(vec![on.clone(), h(10.0), h(-10.0), h(20.0), h(-20.0), h(30.0), h(-30.0)]);
    let side = mean_of([40.0, 50.0, 60.0, 70.0, 80.0, -40.0, -50.0, -60.0, -70.0, -80.0].map(h).to_vec());
    let rear_a = [90.0, -90.0, 100.0, -100.0, 110.0, -110.0, 120.0, -120.0, 130.0, -130.0, 140.0, -140.0, 150.0, -150.0, 160.0, -160.0, 170.0, -170.0, 180.0];
    let rear = mean_of(rear_a.map(h).to_vec());
    let er = mean_of(vec![floor, ceiling, front, side, rear]);
    let diffs: Vec<f64> = ang.windows(2).map(|w| w[1] - w[0]).collect();
    let step = median(&diffs);
    let w: Vec<f64> = ang
        .iter()
        .map(|a| {
            let th = a.abs();
            let w = sound_power_weight(th, step);
            if th > 0.0 && th < 180.0 {
                w / 2.0
            } else {
                w
            }
        })
        .collect();
    let wsum: f64 = w.iter().sum();
    let dot = |r: &[f64]| r.iter().zip(&w).map(|(d, w)| 10f64.powf(d / 10.0) * w).sum::<f64>();
    let sp: Vec<f64> = sh.iter().zip(&sv).map(|(a, b)| 10.0 * ((dot(a) + dot(b)) / (2.0 * wsum)).log10()).collect();
    let pir = (0..on.len())
        .map(|i| 10.0 * (0.12 * 10f64.powf(lw[i] / 10.0) + 0.44 * 10f64.powf(er[i] / 10.0) + 0.44 * 10f64.powf(sp[i] / 10.0)).log10())
        .collect();
    Spin { on_axis: on, listening_window: lw, early_reflections: er, sound_power: sp, pir }
}
