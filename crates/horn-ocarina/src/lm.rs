//! Small box-bounded Levenberg–Marquardt with a forward-difference
//! Jacobian; problems here have at most a few dozen unknowns.

use nalgebra::{DMatrix, DVector};

pub struct Fit {
    pub x: Vec<f64>,
    /// Jacobian at the solution (rows = residuals).
    pub jacobian: DMatrix<f64>,
}

/// Minimise ½‖r(x)‖² with `lo ≤ x ≤ hi`. `step` sets the finite-difference
/// step per unknown.
pub fn minimize<F: Fn(&[f64]) -> Vec<f64>>(r: F, x0: &[f64], lo: &[f64], hi: &[f64], step: &[f64], max_iter: usize) -> Fit {
    let n = x0.len();
    let clamp = |x: &mut Vec<f64>| {
        for i in 0..n {
            x[i] = x[i].clamp(lo[i], hi[i]);
        }
    };
    let mut x = x0.to_vec();
    clamp(&mut x);
    let mut res = DVector::from_vec(r(&x));
    let mut cost = 0.5 * res.norm_squared();
    let mut lambda = 1e-3;
    let jac = |x: &[f64], res: &DVector<f64>| {
        let m = res.len();
        let mut j = DMatrix::zeros(m, n);
        for i in 0..n {
            let mut xp = x.to_vec();
            // Step inwards at an upper bound so the probe stays feasible.
            let h = if xp[i] + step[i] > hi[i] { -step[i] } else { step[i] };
            xp[i] += h;
            let rp = r(&xp);
            for k in 0..m {
                j[(k, i)] = (rp[k] - res[k]) / h;
            }
        }
        j
    };
    let mut j = jac(&x, &res);
    let mut it = 0;
    while it < max_iter {
        it += 1;
        let jt = j.transpose();
        let jtj = &jt * &j;
        let g = &jt * &res;
        // Freeze unknowns pinned at a bound whose gradient pushes outward.
        let free: Vec<bool> = (0..n).map(|i| !((x[i] <= lo[i] && g[i] > 0.0) || (x[i] >= hi[i] && g[i] < 0.0))).collect();
        let mut improved = false;
        for _ in 0..12 {
            let mut a = jtj.clone();
            for i in 0..n {
                a[(i, i)] += lambda * (jtj[(i, i)].max(1e-12));
                if !free[i] {
                    for k in 0..n {
                        a[(i, k)] = 0.0;
                        a[(k, i)] = 0.0;
                    }
                    a[(i, i)] = 1.0;
                }
            }
            let mut rhs = -g.clone();
            for i in 0..n {
                if !free[i] {
                    rhs[i] = 0.0;
                }
            }
            let Some(dx) = a.lu().solve(&rhs) else {
                lambda *= 10.0;
                continue;
            };
            let mut xn: Vec<f64> = (0..n).map(|i| x[i] + dx[i]).collect();
            clamp(&mut xn);
            let rn = DVector::from_vec(r(&xn));
            let cn = 0.5 * rn.norm_squared();
            if cn.is_finite() && cn < cost {
                let gain = cost - cn;
                x = xn;
                res = rn;
                cost = cn;
                lambda = (lambda * 0.3).max(1e-12);
                improved = gain > 1e-14 * (1.0 + cost);
                break;
            }
            lambda *= 10.0;
        }
        if !improved {
            break;
        }
        j = jac(&x, &res);
    }
    Fit { x, jacobian: j }
}
