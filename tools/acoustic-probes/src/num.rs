//! Small numerics shared by the probes: sampling, a derivative-free local
//! search, fits and rank correlation.

use horn_bem::Complex64 as C;

/// xorshift64*: enough for sampling plans, and reproducible from the seed.
pub struct Rng(u64);

impl Rng {
    pub fn new(seed: u64) -> Self {
        Self(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1)
    }

    pub fn next(&mut self) -> f64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        (self.0.wrapping_mul(0x2545_F491_4F6C_DD1D) >> 11) as f64 / (1u64 << 53) as f64
    }

    fn shuffle(&mut self, v: &mut [usize]) {
        for i in (1..v.len()).rev() {
            let j = (self.next() * (i + 1) as f64) as usize;
            v.swap(i, j.min(i));
        }
    }
}

/// Latin hypercube of `n` points in the unit cube of `dim` dimensions.
pub fn latin_hypercube(n: usize, dim: usize, rng: &mut Rng) -> Vec<Vec<f64>> {
    let mut out = vec![vec![0.0; dim]; n];
    for d in 0..dim {
        let mut order: Vec<usize> = (0..n).collect();
        rng.shuffle(&mut order);
        for (i, &slot) in order.iter().enumerate() {
            out[i][d] = (slot as f64 + rng.next()) / n as f64;
        }
    }
    out
}

/// Compass search in the unit cube: try ±step on each coordinate, keep any
/// improvement, halve the step after a pass without one. `eval` returns
/// `None` for an invalid point. Returns the best point, its value and the
/// evaluations spent.
pub fn compass_search(x0: &[f64], f0: f64, step0: f64, budget: usize, rng: &mut Rng, mut eval: impl FnMut(&[f64]) -> Option<f64>) -> (Vec<f64>, f64, usize) {
    let (mut x, mut fx, mut step, mut used) = (x0.to_vec(), f0, step0, 0usize);
    while used < budget && step > 0.01 {
        let mut order: Vec<usize> = (0..x.len()).collect();
        rng.shuffle(&mut order);
        let mut improved = false;
        for &d in &order {
            for sign in [1.0, -1.0] {
                if used >= budget {
                    break;
                }
                let mut y = x.clone();
                y[d] = (y[d] + sign * step).clamp(0.0, 1.0);
                if (y[d] - x[d]).abs() < 1e-9 {
                    continue;
                }
                used += 1;
                if let Some(fy) = eval(&y) {
                    if fy < fx {
                        x = y;
                        fx = fy;
                        improved = true;
                        break;
                    }
                }
            }
        }
        if !improved {
            step *= 0.5;
        }
    }
    (x, fx, used)
}

/// `n` log-spaced values from `lo` to `hi` inclusive.
pub fn geomspace(lo: f64, hi: f64, n: usize) -> Vec<f64> {
    (0..n).map(|i| lo * (hi / lo).powf(i as f64 / (n - 1) as f64)).collect()
}

pub fn db(x: f64) -> f64 {
    20.0 * x.max(1e-300).log10()
}

pub fn mean(v: &[f64]) -> f64 {
    if v.is_empty() { f64::NAN } else { v.iter().sum::<f64>() / v.len() as f64 }
}

/// Mean of `y` over the frequencies in `[lo, hi]`.
pub fn band_mean(f: &[f64], y: &[f64], lo: f64, hi: f64) -> f64 {
    mean(&f.iter().zip(y).filter(|(f, y)| **f >= lo && **f <= hi && y.is_finite()).map(|(_, y)| *y).collect::<Vec<_>>())
}

/// Largest minus smallest `y` over the frequencies in `[lo, hi]`.
pub fn band_range(f: &[f64], y: &[f64], lo: f64, hi: f64) -> f64 {
    let v: Vec<f64> = f.iter().zip(y).filter(|(f, y)| **f >= lo && **f <= hi && y.is_finite()).map(|(_, y)| *y).collect();
    if v.is_empty() {
        return f64::NAN;
    }
    v.iter().cloned().fold(f64::NEG_INFINITY, f64::max) - v.iter().cloned().fold(f64::INFINITY, f64::min)
}

/// Least-squares polynomial of `degree` through (x, y), returned as fitted values.
pub fn polyfit_values(x: &[f64], y: &[f64], degree: usize) -> Vec<f64> {
    let n = degree + 1;
    let mx = mean(x);
    let sx = (x.iter().map(|v| (v - mx).powi(2)).sum::<f64>() / x.len() as f64).sqrt().max(1e-300);
    let t: Vec<f64> = x.iter().map(|v| (v - mx) / sx).collect();
    let mut a = vec![vec![0.0f64; n + 1]; n];
    for (ti, yi) in t.iter().zip(y) {
        let basis: Vec<f64> = (0..n).map(|p| ti.powi(p as i32)).collect();
        for r in 0..n {
            for c in 0..n {
                a[r][c] += basis[r] * basis[c];
            }
            a[r][n] += basis[r] * yi;
        }
    }
    for col in 0..n {
        let piv = (col..n).max_by(|&i, &j| a[i][col].abs().total_cmp(&a[j][col].abs())).unwrap();
        a.swap(col, piv);
        if a[col][col].abs() < 1e-300 {
            continue;
        }
        for r in 0..n {
            if r != col {
                let k = a[r][col] / a[col][col];
                for c in col..=n {
                    a[r][c] -= k * a[col][c];
                }
            }
        }
    }
    let coef: Vec<f64> = (0..n).map(|i| if a[i][i].abs() < 1e-300 { 0.0 } else { a[i][n] / a[i][i] }).collect();
    t.iter().map(|ti| (0..n).map(|p| coef[p] * ti.powi(p as i32)).sum()).collect()
}

/// Ripple of a response: RMS deviation (dB) from its own quadratic trend in
/// log frequency over `[lo, hi]`. A smooth tilt or baffle step does not
/// count; peaks and dips do.
pub fn ripple_db(f: &[f64], y_db: &[f64], lo: f64, hi: f64) -> f64 {
    let idx: Vec<usize> = (0..f.len()).filter(|&i| f[i] >= lo && f[i] <= hi).collect();
    if idx.len() < 5 {
        return f64::NAN;
    }
    let x: Vec<f64> = idx.iter().map(|&i| f[i].log2()).collect();
    let y: Vec<f64> = idx.iter().map(|&i| y_db[i]).collect();
    let fit = polyfit_values(&x, &y, 2);
    (y.iter().zip(&fit).map(|(a, b)| (a - b).powi(2)).sum::<f64>() / y.len() as f64).sqrt()
}

/// Phase of each value, unwrapped along the slice.
pub fn unwrapped_phase(p: &[C]) -> Vec<f64> {
    let mut out = Vec::with_capacity(p.len());
    let mut prev = 0.0;
    for (i, z) in p.iter().enumerate() {
        let mut ph = z.arg();
        if i > 0 {
            while ph - prev > std::f64::consts::PI {
                ph -= 2.0 * std::f64::consts::PI;
            }
            while ph - prev < -std::f64::consts::PI {
                ph += 2.0 * std::f64::consts::PI;
            }
        }
        out.push(ph);
        prev = ph;
    }
    out
}

/// Bessel J1 from its integral form (trapezoid on a periodic integrand).
pub fn bessel_j1(x: f64) -> f64 {
    let n = 400;
    (0..n).map(|i| std::f64::consts::PI * (i as f64 + 0.5) / n as f64).map(|t| (t - x * t.sin()).cos()).sum::<f64>() / n as f64
}

fn ranks(v: &[f64]) -> Vec<f64> {
    let mut order: Vec<usize> = (0..v.len()).collect();
    order.sort_by(|&a, &b| v[a].total_cmp(&v[b]));
    let mut r = vec![0.0; v.len()];
    for (rank, &i) in order.iter().enumerate() {
        r[i] = rank as f64;
    }
    r
}

/// Spearman rank correlation of two equally long series.
pub fn spearman(a: &[f64], b: &[f64]) -> f64 {
    let (ra, rb) = (ranks(a), ranks(b));
    let (ma, mb) = (mean(&ra), mean(&rb));
    let cov: f64 = ra.iter().zip(&rb).map(|(x, y)| (x - ma) * (y - mb)).sum();
    let va: f64 = ra.iter().map(|x| (x - ma).powi(2)).sum();
    let vb: f64 = rb.iter().map(|y| (y - mb).powi(2)).sum();
    if va == 0.0 || vb == 0.0 { 0.0 } else { cov / (va * vb).sqrt() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn latin_hypercube_fills_every_stratum_once() {
        let pts = latin_hypercube(16, 3, &mut Rng::new(7));
        for d in 0..3 {
            let mut bins: Vec<usize> = pts.iter().map(|p| (p[d] * 16.0) as usize).collect();
            bins.sort();
            assert_eq!(bins, (0..16).collect::<Vec<_>>());
        }
    }

    #[test]
    fn compass_search_finds_a_quadratic_minimum() {
        let f = |x: &[f64]| Some((x[0] - 0.3).powi(2) + (x[1] - 0.8).powi(2));
        let x0 = [0.5, 0.5];
        let (x, fx, _) = compass_search(&x0, f(&x0).unwrap(), 0.2, 200, &mut Rng::new(1), f);
        assert!(fx < 1e-3, "{x:?} {fx}");
    }

    #[test]
    fn ripple_ignores_a_tilt_and_sees_a_wobble() {
        let f = geomspace(500.0, 8000.0, 40);
        let tilt: Vec<f64> = f.iter().map(|x| 3.0 * x.log2()).collect();
        assert!(ripple_db(&f, &tilt, 500.0, 8000.0) < 1e-9);
        let wobble: Vec<f64> = f.iter().map(|x| 3.0 * x.log2() + 2.0 * (12.0 * x.log2()).sin()).collect();
        let r = ripple_db(&f, &wobble, 500.0, 8000.0);
        assert!((r - 2.0 / 2f64.sqrt()).abs() < 0.3, "{r}");
    }

    #[test]
    fn bessel_j1_matches_known_values() {
        assert!((bessel_j1(1.0) - 0.440_050_585_7).abs() < 1e-8);
        assert!((bessel_j1(5.0) + 0.327_579_137_6).abs() < 1e-8);
    }
}
