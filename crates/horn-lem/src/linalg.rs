//! Dense complex linear solve for the per-frequency network (at most a
//! dozen unknowns). Gaussian elimination with scaled partial pivoting:
//! the rows mix volts, newtons and pascals, so each pivot is chosen
//! relative to the largest entry of its row. horn-lem keeps no linear
//! algebra dependency so the wasm build stays small.

use num_complex::Complex64;

/// Solve `a · x = b` in place; `a` is row-major `n × n`. Returns `None`
/// when the matrix is singular to working precision.
pub fn solve(a: &mut [Vec<Complex64>], b: &mut [Complex64]) -> Option<Vec<Complex64>> {
    let n = b.len();
    debug_assert!(a.len() == n && a.iter().all(|r| r.len() == n));
    let scale: Vec<f64> = a.iter().map(|r| r.iter().map(|v| v.norm()).fold(0.0, f64::max)).collect();
    if scale.iter().any(|&s| !(s > 0.0 && s.is_finite())) {
        return None;
    }
    let mut perm: Vec<usize> = (0..n).collect();
    for col in 0..n {
        let (best, mag) = (col..n).map(|r| (r, a[perm[r]][col].norm() / scale[perm[r]])).fold((col, -1.0), |m, x| if x.1 > m.1 { x } else { m });
        if mag.is_nan() || mag <= 1e-300 {
            return None;
        }
        perm.swap(col, best);
        let p = perm[col];
        let pivot_row = a[p].clone();
        for &r in &perm[col + 1..] {
            let f = a[r][col] / pivot_row[col];
            if f == Complex64::new(0.0, 0.0) {
                continue;
            }
            a[r][col] = Complex64::new(0.0, 0.0);
            for (x, v) in a[r][col + 1..].iter_mut().zip(&pivot_row[col + 1..]) {
                *x -= f * v;
            }
            let v = b[p];
            b[r] -= f * v;
        }
    }
    let mut x = vec![Complex64::new(0.0, 0.0); n];
    for col in (0..n).rev() {
        let p = perm[col];
        let mut s = b[p];
        for c in col + 1..n {
            s -= a[p][c] * x[c];
        }
        x[col] = s / a[p][col];
    }
    x.iter().all(|v| v.re.is_finite() && v.im.is_finite()).then_some(x)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn c(re: f64, im: f64) -> Complex64 {
        Complex64::new(re, im)
    }

    #[test]
    fn solves_a_known_system() {
        // x = [1 + 2j, −3, 0.5j]
        let x = [c(1.0, 2.0), c(-3.0, 0.0), c(0.0, 0.5)];
        let a0 = vec![vec![c(0.0, 0.0), c(2.0, 1.0), c(1.0, 0.0)], vec![c(4.0, 0.0), c(0.0, -1.0), c(2.0, 2.0)], vec![c(1e-6, 0.0), c(3.0, 0.0), c(-1.0, 0.0)]];
        let mut b: Vec<Complex64> = a0.iter().map(|r| r.iter().zip(&x).map(|(a, x)| a * x).sum()).collect();
        let mut a = a0.clone();
        let got = solve(&mut a, &mut b).unwrap();
        for (g, w) in got.iter().zip(&x) {
            assert!((g - w).norm() < 1e-12, "{g} vs {w}");
        }
    }

    #[test]
    fn badly_scaled_rows_keep_full_precision() {
        // Same system with rows scaled by 1e-9 and 1e9.
        let x = [c(0.3, -0.1), c(2.0, 5.0)];
        let a0 = vec![vec![c(1e-9, 0.0), c(2e-9, 1e-9)], vec![c(3e9, 0.0), c(1e9, -2e9)]];
        let mut b: Vec<Complex64> = a0.iter().map(|r| r.iter().zip(&x).map(|(a, x)| a * x).sum()).collect();
        let got = solve(&mut a0.clone(), &mut b).unwrap();
        for (g, w) in got.iter().zip(&x) {
            assert!((g - w).norm() < 1e-12 * w.norm(), "{g} vs {w}");
        }
    }

    #[test]
    fn singular_is_none() {
        let mut a = vec![vec![c(1.0, 0.0), c(2.0, 0.0)], vec![c(2.0, 0.0), c(4.0, 0.0)]];
        assert!(solve(&mut a, &mut [c(1.0, 0.0), c(2.0, 0.0)]).is_none());
        let mut z = vec![vec![c(0.0, 0.0); 2]; 2];
        assert!(solve(&mut z, &mut [c(1.0, 0.0), c(2.0, 0.0)]).is_none());
    }
}
