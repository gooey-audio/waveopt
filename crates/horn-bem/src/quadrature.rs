//! Quadrature rules: Gauss–Legendre on intervals and symmetric rules on triangles.

use std::sync::OnceLock;

/// Gauss–Legendre nodes and weights on `[-1, 1]`, computed by Newton iteration
/// on the Legendre recurrence (accurate to machine precision).
pub fn gauss_legendre(n: usize) -> (Vec<f64>, Vec<f64>) {
    assert!(n >= 1);
    let mut x = vec![0.0; n];
    let mut w = vec![0.0; n];
    let m = n.div_ceil(2);
    for i in 0..m {
        // Initial guess (Tricomi / Chebyshev-like).
        let mut z = (std::f64::consts::PI * (i as f64 + 0.75) / (n as f64 + 0.5)).cos();
        let mut dp = 0.0;
        for _ in 0..100 {
            let mut p0 = 1.0;
            let mut p1 = 0.0;
            for j in 0..n {
                let p2 = p1;
                p1 = p0;
                p0 = ((2 * j + 1) as f64 * z * p1 - j as f64 * p2) / (j + 1) as f64;
            }
            // p0 = P_n(z), p1 = P_{n-1}(z)
            dp = n as f64 * (z * p0 - p1) / (z * z - 1.0);
            let dz = p0 / dp;
            z -= dz;
            if dz.abs() < 1e-16 {
                break;
            }
        }
        x[i] = -z;
        x[n - 1 - i] = z;
        let wi = 2.0 / ((1.0 - z * z) * dp * dp);
        w[i] = wi;
        w[n - 1 - i] = wi;
    }
    (x, w)
}

/// Gauss–Legendre on `[0, 1]`.
pub fn gauss_legendre_01(n: usize) -> (Vec<f64>, Vec<f64>) {
    let (x, w) = gauss_legendre(n);
    (
        x.iter().map(|&t| 0.5 * (t + 1.0)).collect(),
        w.iter().map(|&t| 0.5 * t).collect(),
    )
}

/// Cached Gauss–Legendre rules on `[0, 1]` for orders 1..=64.
pub fn gl01_cached(n: usize) -> &'static (Vec<f64>, Vec<f64>) {
    static CACHE: OnceLock<Vec<(Vec<f64>, Vec<f64>)>> = OnceLock::new();
    let c = CACHE.get_or_init(|| (1..=64).map(gauss_legendre_01).collect());
    &c[n.clamp(1, 64) - 1]
}

/// A triangle rule in barycentric coordinates; weights sum to 1 (multiply by area).
#[derive(Clone, Debug)]
pub struct TriRule {
    pub bary: Vec<[f64; 3]>,
    pub w: Vec<f64>,
}

/// Degree-2, 3-point rule (interior points).
pub fn tri_rule_3() -> TriRule {
    let a = 2.0 / 3.0;
    let b = 1.0 / 6.0;
    TriRule {
        bary: vec![[a, b, b], [b, a, b], [b, b, a]],
        w: vec![1.0 / 3.0; 3],
    }
}

/// Degree-5, 7-point Radon rule (exact closed-form coefficients).
pub fn tri_rule_7() -> TriRule {
    let s15 = 15f64.sqrt();
    let a1 = (6.0 - s15) / 21.0;
    let b1 = (9.0 + 2.0 * s15) / 21.0;
    let w1 = (155.0 - s15) / 1200.0;
    let a2 = (6.0 + s15) / 21.0;
    let b2 = (9.0 - 2.0 * s15) / 21.0;
    let w2 = (155.0 + s15) / 1200.0;
    let t = 1.0 / 3.0;
    TriRule {
        bary: vec![
            [t, t, t],
            [b1, a1, a1],
            [a1, b1, a1],
            [a1, a1, b1],
            [b2, a2, a2],
            [a2, b2, a2],
            [a2, a2, b2],
        ],
        w: vec![9.0 / 40.0, w1, w1, w1, w2, w2, w2],
    }
}

/// Collapsed (Duffy / Stroud conical product) Gauss–Legendre rule with `n*n`
/// points; exact for polynomials of degree `2n-2` on the triangle.
pub fn tri_rule_collapsed(n: usize) -> TriRule {
    let (u, wu) = gauss_legendre_01(n);
    let mut bary = Vec::with_capacity(n * n);
    let mut w = Vec::with_capacity(n * n);
    for i in 0..n {
        for j in 0..n {
            // (s,t) = (u_i, u_j (1 - u_i)), Jacobian (1-u_i), reference area 1/2.
            let s = u[i];
            let t = u[j] * (1.0 - u[i]);
            bary.push([1.0 - s - t, s, t]);
            w.push(2.0 * wu[i] * wu[j] * (1.0 - u[i]));
        }
    }
    TriRule { bary, w }
}

/// Cached collapsed rules of orders 1..=48.
pub fn collapsed_cached(n: usize) -> &'static TriRule {
    static CACHE: OnceLock<Vec<TriRule>> = OnceLock::new();
    let c = CACHE.get_or_init(|| (1..=48).map(tri_rule_collapsed).collect());
    &c[n.clamp(1, 48) - 1]
}

pub fn rule7_cached() -> &'static TriRule {
    static R: OnceLock<TriRule> = OnceLock::new();
    R.get_or_init(tri_rule_7)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn integrate_monomial(rule: &TriRule, p: i32, q: i32) -> f64 {
        // On reference triangle (0,0),(1,0),(0,1) with area 1/2.
        rule.bary
            .iter()
            .zip(&rule.w)
            .map(|(b, w)| w * 0.5 * b[1].powi(p) * b[2].powi(q))
            .sum()
    }

    fn exact(p: i32, q: i32) -> f64 {
        // ∫ s^p t^q over reference triangle = p! q! / (p+q+2)!
        let f = |n: i32| (1..=n).map(|v| v as f64).product::<f64>();
        f(p) * f(q) / f(p + q + 2)
    }

    #[test]
    fn gl_exactness() {
        let (x, w) = gauss_legendre(10);
        let s: f64 = x.iter().zip(&w).map(|(x, w)| w * x.powi(18)).sum();
        assert!((s - 2.0 / 19.0).abs() < 1e-14);
    }

    #[test]
    fn triangle_rules_exact() {
        for (rule, deg) in [
            (tri_rule_3(), 2),
            (tri_rule_7(), 5),
            (tri_rule_collapsed(6), 10),
        ] {
            for p in 0..=deg {
                for q in 0..=(deg - p) {
                    let e = integrate_monomial(&rule, p, q);
                    assert!(
                        (e - exact(p, q)).abs() < 1e-14,
                        "deg {deg} p {p} q {q}: {e} vs {}",
                        exact(p, q)
                    );
                }
            }
        }
    }
}
