//! Flare profile computations for horn wall contours.
//!
//! Implements various horn flare profiles: conical, exponential, hyperbolic,
//! tractrix, Le Cléac'h, and OS waveguide.

use crate::types::{FlareProfile, ProfilePoint};

/// Generate a flare profile curve as a set of (x, radius) points.
///
/// # Arguments
/// * `profile` - The flare profile type
/// * `throat_radius` - Radius at x=0 (throat)
/// * `mouth_radius` - Radius at x=length (mouth)
/// * `length` - Total horn length
/// * `t_param` - T parameter for hyperbolic (optional)
/// * `num_points` - Number of sample points along the curve
pub fn generate_flare_profile(
    profile: FlareProfile,
    throat_radius: f64,
    mouth_radius: f64,
    length: f64,
    t_param: Option<f64>,
    num_points: usize,
) -> Vec<ProfilePoint> {
    match profile {
        FlareProfile::Conical => conical(throat_radius, mouth_radius, length, num_points),
        FlareProfile::Exponential => exponential(throat_radius, mouth_radius, length, num_points),
        FlareProfile::Hyperbolic { t } => hyperbolic(throat_radius, mouth_radius, length, t, num_points),
        FlareProfile::Tractrix => tractrix(throat_radius, mouth_radius, length, num_points),
        FlareProfile::LeCleach => lecleach(throat_radius, mouth_radius, length, t_param.unwrap_or(0.7), num_points),
        FlareProfile::Oswg => oswg(throat_radius, mouth_radius, length, num_points),
        FlareProfile::Spline => exponential(throat_radius, mouth_radius, length, num_points), // fallback
    }
}

/// Conical (straight-sided) flare.
/// r(x) = r0 + (r1 - r0) * (x / L)
fn conical(r0: f64, r1: f64, length: f64, n: usize) -> Vec<ProfilePoint> {
    (0..=n)
        .map(|i| {
            let x = length * (i as f64) / (n as f64);
            let r = r0 + (r1 - r0) * (x / length);
            ProfilePoint { x, radius: r }
        })
        .collect()
}

/// Exponential flare.
/// r(x) = r0 * exp(m * x)  where m = ln(r1/r0) / L
fn exponential(r0: f64, r1: f64, length: f64, n: usize) -> Vec<ProfilePoint> {
    let m = (r1 / r0).ln() / length;
    (0..=n)
        .map(|i| {
            let x = length * (i as f64) / (n as f64);
            let r = r0 * (m * x).exp();
            ProfilePoint { x, radius: r }
        })
        .collect()
}

/// Hyperbolic flare.
/// r(x) = r0 * (cosh(m*x) + T*sinh(m*x))
/// where m is set to match the mouth radius.
fn hyperbolic(r0: f64, r1: f64, length: f64, t: f64, n: usize) -> Vec<ProfilePoint> {
    // Solve for m such that r(length) = r1
    // r1 = r0 * (cosh(m*L) + T*sinh(m*L))
    // Use Newton's method to find m
    let m = solve_hyperbolic_m(r0, r1, length, t);

    (0..=n)
        .map(|i| {
            let x = length * (i as f64) / (n as f64);
            let r = r0 * ((m * x).cosh() + t * (m * x).sinh());
            ProfilePoint { x, radius: r }
        })
        .collect()
}

/// Newton solver for hyperbolic flare parameter m.
fn solve_hyperbolic_m(r0: f64, r1: f64, length: f64, t: f64) -> f64 {
    let target = r1 / r0;
    let mut m = (target).ln() / length; // initial guess from exponential
    for _ in 0..50 {
        let cosh_ml = (m * length).cosh();
        let sinh_ml = (m * length).sinh();
        let f = cosh_ml + t * sinh_ml - target;
        let df = length * (sinh_ml + t * cosh_ml);
        if df.abs() < 1e-12 {
            break;
        }
        m -= f / df;
        if m <= 0.0 {
            m = 1e-6;
        }
    }
    m
}

/// Tractrix flare.
/// The tractrix is the curve traced by a point dragged by a string of constant
/// length from a point moving along the axis.
fn tractrix(r0: f64, r1: f64, length: f64, n: usize) -> Vec<ProfilePoint> {
    // The tractrix curve: x = a * arccosh(a/r) - sqrt(a^2 - r^2)
    // We need to fit this to go from r0 to r1 over length L.
    // a is the tractrix parameter (the asymptotic radius).
    let a = r1; // The asymptotic radius is the mouth radius

    // Find the starting x position for the throat radius
    let x0 = tractrix_x(a, r0);

    // Find the ending x position for the mouth radius
    let x1 = tractrix_x(a, r1 * 0.99); // approach, not quite reach asymptote

    let x_span = x1 - x0;

    (0..=n)
        .map(|i| {
            let t = i as f64 / n as f64;
            let x_target = x0 + t * x_span;
            // Solve for r given x
            let r = tractrix_r(a, x_target).max(r0);
            // Map x to [0, length]
            let x = length * t;
            ProfilePoint { x, radius: r }
        })
        .collect()
}

fn tractrix_x(a: f64, r: f64) -> f64 {
    if r >= a * 0.999 {
        return 0.0;
    }
    let ar = a / r;
    a * ar.acosh() - (a * a - r * r).sqrt()
}

fn tractrix_r(a: f64, x: f64) -> f64 {
    // Use bisection to find r given x
    let mut lo = 0.001 * a;
    let mut hi = 0.999 * a;
    for _ in 0..60 {
        let mid = (lo + hi) / 2.0;
        let x_mid = tractrix_x(a, mid);
        if x_mid < x {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    (lo + hi) / 2.0
}

/// Le Cléac'h flare — a quasi-cylindrical wave profile.
/// This is an approximation using a modified exponential with a smoothing
/// factor that reduces the rate of expansion near the throat.
fn lecleach(r0: f64, r1: f64, length: f64, smoothing: f64, n: usize) -> Vec<ProfilePoint> {
    let m = (r1 / r0).ln() / length;

    (0..=n)
        .map(|i| {
            let x = length * (i as f64) / (n as f64);
            // Smooth the transition: blend exponential with a slower start
            let smooth_factor = 1.0 - (1.0 - smoothing) * (-5.0 * x / length).exp();
            let r_exp = r0 * (m * x).exp();
            let r_linear = r0 + (r1 - r0) * (x / length);
            let r = r_linear + smooth_factor * (r_exp - r_linear);
            ProfilePoint { x, radius: r }
        })
        .collect()
}

/// OS waveguide (Oblate Spheroidal) profile.
/// r(x) = sqrt(r0^2 + (tan(alpha) * x)^2)
/// where alpha is the half-coverage angle.
fn oswg(r0: f64, r1: f64, length: f64, n: usize) -> Vec<ProfilePoint> {
    // The OS profile is defined by the coverage angle.
    // tan(alpha) = (r1 - r0) / length roughly for large horns.
    // More precisely, tan(alpha) determines the asymptote slope.
    let tan_alpha = (r1 - r0) / length;

    (0..=n)
        .map(|i| {
            let x = length * (i as f64) / (n as f64);
            let r = (r0 * r0 + (tan_alpha * x).powi(2)).sqrt();
            ProfilePoint { x, radius: r }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_conical_profile() {
        let pts = conical(0.01, 0.1, 0.2, 10);
        assert_eq!(pts.len(), 11);
        assert!((pts[0].radius - 0.01).abs() < 1e-10);
        assert!((pts[10].radius - 0.1).abs() < 1e-10);
    }

    #[test]
    fn test_exponential_monotonic() {
        let pts = exponential(0.01, 0.1, 0.2, 100);
        for w in pts.windows(2) {
            assert!(w[1].radius >= w[0].radius);
        }
    }

    #[test]
    fn test_oswg_profile() {
        let pts = oswg(0.01, 0.1, 0.2, 10);
        assert!(pts[10].radius > pts[0].radius);
    }
}
