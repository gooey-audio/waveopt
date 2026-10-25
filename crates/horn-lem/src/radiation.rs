//! Rigid circular piston in an infinite baffle (2π):
//! Za = (ρc/S) · [R1(2ka) + j X1(2ka)], R1(x) = 1 − 2J1(x)/x,
//! X1(x) = 2H1(x)/x (Struve H1 via the Aarts & Janssen approximation).

use std::f64::consts::PI;

use num_complex::Complex64;

use crate::{C, RHO};

/// Bessel J0 (rational approximations, |error| < 1e-8).
pub fn bessel_j0(x: f64) -> f64 {
    let ax = x.abs();
    if ax < 8.0 {
        let y = x * x;
        let n = 57568490574.0 + y * (-13362590354.0 + y * (651619640.7 + y * (-11214424.18 + y * (77392.33017 + y * (-184.9052456)))));
        let d = 57568490411.0 + y * (1029532985.0 + y * (9494680.718 + y * (59272.64853 + y * (267.8532712 + y))));
        n / d
    } else {
        let z = 8.0 / ax;
        let y = z * z;
        let xx = ax - 0.785398164;
        let p = 1.0 + y * (-0.1098628627e-2 + y * (0.2734510407e-4 + y * (-0.2073370639e-5 + y * 0.2093887211e-6)));
        let q = -0.1562499995e-1 + y * (0.1430488765e-3 + y * (-0.6911147651e-5 + y * (0.7621095161e-6 - y * 0.934935152e-7)));
        (0.636619772 / ax).sqrt() * (xx.cos() * p - z * xx.sin() * q)
    }
}

/// Bessel J1 (rational approximations, |error| < 1e-8).
pub fn bessel_j1(x: f64) -> f64 {
    let ax = x.abs();
    if ax < 8.0 {
        let y = x * x;
        let n = x * (72362614232.0 + y * (-7895059235.0 + y * (242396853.1 + y * (-2972611.439 + y * (15704.48260 + y * (-30.16036606))))));
        let d = 144725228442.0 + y * (2300535178.0 + y * (18583304.74 + y * (99447.43394 + y * (376.9991397 + y))));
        n / d
    } else {
        let z = 8.0 / ax;
        let y = z * z;
        let xx = ax - 2.356194491;
        let p = 1.0 + y * (0.183105e-2 + y * (-0.3516396496e-4 + y * (0.2457520174e-5 + y * (-0.240337019e-6))));
        let q = 0.04687499995 + y * (-0.2002690873e-3 + y * (0.8449199096e-5 + y * (-0.88228987e-6 + y * 0.105787412e-6)));
        let v = (0.636619772 / ax).sqrt() * (xx.cos() * p - z * xx.sin() * q);
        if x < 0.0 { -v } else { v }
    }
}

/// Struve H1. Power series below x = 10, Aarts & Janssen (2003) above
/// (absolute error < 5e-3 there, where X1 is already small).
pub fn struve_h1(x: f64) -> f64 {
    if x.abs() < 10.0 {
        // H1(x) = Σ (−1)^m (x/2)^(2m+2) / (Γ(m+3/2) Γ(m+5/2))
        let h = 0.5 * x;
        let mut g1 = 0.5 * PI.sqrt(); // Γ(3/2)
        let mut g2 = 0.75 * PI.sqrt(); // Γ(5/2)
        let mut term_pow = h * h;
        let mut sum = 0.0;
        for m in 0..40 {
            let t = term_pow / (g1 * g2);
            sum += if m % 2 == 0 { t } else { -t };
            if t.abs() < 1e-17 {
                break;
            }
            let mf = m as f64;
            g1 *= mf + 1.5;
            g2 *= mf + 2.5;
            term_pow *= h * h;
        }
        sum
    } else {
        2.0 / PI - bessel_j0(x) + (16.0 / PI - 5.0) * x.sin() / x + (12.0 - 36.0 / PI) * (1.0 - x.cos()) / (x * x)
    }
}

/// Normalised piston resistance R1(2ka).
pub fn r1(ka: f64) -> f64 {
    let x = 2.0 * ka;
    if x < 1e-3 {
        return ka * ka / 2.0;
    }
    1.0 - 2.0 * bessel_j1(x) / x
}

/// Normalised piston reactance X1(2ka).
pub fn x1(ka: f64) -> f64 {
    let x = 2.0 * ka;
    if x < 1e-6 {
        return 8.0 * ka / (3.0 * PI);
    }
    2.0 * struve_h1(x) / x
}

/// Acoustic radiation impedance (Pa·s/m³) of a baffled piston of radius `a`.
pub fn piston_za(freq: f64, a: f64) -> Complex64 {
    let k = 2.0 * PI * freq / C;
    let s = PI * a * a;
    Complex64::new(r1(k * a), x1(k * a)) * (RHO * C / s)
}
