//! Helmholtz kernels and element integrals (regular, near-singular, singular).
//!
//! Convention: time dependence `exp(+iωt)`, free-space Green's function
//! `G(x,y) = exp(-ik r) / (4π r)`, `r = |x - y|`, `R = x - y`.
//!
//! Integrals over a flat element `e` with outward normal `n_y` for a target
//! point `x` with normal `n_x`:
//!
//! * `V  = ∫ G dS`
//! * `K  = ∫ ∂G/∂n_y dS`          (double layer)
//! * `K' = ∫ ∂G/∂n_x dS`          (adjoint double layer)
//! * `W  = ∫ ∂²G/∂n_x∂n_y dS`     (hypersingular, Hadamard finite part on `e`)

use crate::geom::*;
use crate::mesh::Element;
use crate::quadrature::{collapsed_cached, gl01_cached, rule7_cached};
use crate::types::QuadratureOptions;
use num_complex::Complex64 as C;

pub const INV_4PI: f64 = 0.25 / std::f64::consts::PI;

/// Accumulated element integrals.
#[derive(Clone, Copy, Debug, Default)]
pub struct Ints {
    pub v: C,
    pub k: C,
    pub kp: C,
    pub w: C,
}

/// Which integrals to compute.
pub const MODE_MATRIX: u8 = 0; // K, W
pub const MODE_RHS: u8 = 1; // V, K'
pub const MODE_FIELD: u8 = 2; // V, K
pub const MODE_ALL: u8 = 3; // V, K, K', W

#[inline(always)]
const fn need_v(m: u8) -> bool {
    m == MODE_RHS || m == MODE_FIELD || m == MODE_ALL
}
#[inline(always)]
const fn need_k(m: u8) -> bool {
    m == MODE_MATRIX || m == MODE_FIELD || m == MODE_ALL
}
#[inline(always)]
const fn need_kp(m: u8) -> bool {
    m == MODE_RHS || m == MODE_ALL
}
#[inline(always)]
const fn need_w(m: u8) -> bool {
    m == MODE_MATRIX || m == MODE_ALL
}

/// `(sin x, cos x)` for `0 <= x < ~1e5`: Cody–Waite reduction by π/2 and
/// the fdlibm minimax kernels (error ≲ 2 ulp). Branch-light and roughly
/// twice as fast as the libm call it replaces in the kernel hot loop.
#[inline(always)]
#[allow(clippy::excessive_precision)] // fdlibm constants, kept verbatim
pub fn fast_sin_cos(x: f64) -> (f64, f64) {
    const TWO_OVER_PI: f64 = std::f64::consts::FRAC_2_PI;
    const PIO2_1: f64 = 1.570_796_326_734_125_614_17;
    const PIO2_2: f64 = 6.077_100_506_303_965_976_6e-11;
    const PIO2_3: f64 = 2.022_266_248_711_166_455_8e-21;
    if x.is_nan() || x.abs() >= 1e5 {
        return x.sin_cos();
    }
    let q = (x * TWO_OVER_PI).round();
    let r = ((x - q * PIO2_1) - q * PIO2_2) - q * PIO2_3;
    let z = r * r;
    let sin_r = r + r
        * z
        * (-1.666_666_666_666_663_243_48e-1
            + z * (8.333_333_333_322_489_461_24e-3
                + z * (-1.984_126_982_985_794_931_34e-4
                    + z * (2.755_731_370_707_006_767_89e-6
                        + z * (-2.505_076_025_340_686_341_95e-8
                            + z * 1.589_690_995_211_550_102_21e-10)))));
    let cos_r = 1.0 - 0.5 * z
        + z * z
            * (4.166_666_666_666_660_190_37e-2
                + z * (-1.388_888_888_887_410_957_49e-3
                    + z * (2.480_158_728_947_672_941_78e-5
                        + z * (-2.755_731_435_139_066_330_35e-7
                            + z * (2.087_572_321_298_174_827_90e-9
                                + z * -1.135_964_755_778_819_482_65e-11)))));
    match (q as i64) & 3 {
        0 => (sin_r, cos_r),
        1 => (cos_r, -sin_r),
        2 => (-sin_r, -cos_r),
        _ => (-cos_r, sin_r),
    }
}

/// Add `wt × kernels(x, n_x; y, n_y)` to `acc`.
///
/// With `h = ik + 1/r`:
/// * `G         = e^{-ikr}/(4πr)`
/// * `∂G/∂n_y   =  G h (R·n_y)/r`
/// * `∂G/∂n_x   = -G h (R·n_x)/r`
/// * `∂²G/∂n_x∂n_y = G [ (ik/r + 1/r²)(n_x·n_y) - (3/r² + 3ik/r - k²)(R·n_x)(R·n_y)/r² ]`
#[inline(always)]
pub fn accumulate<const M: u8>(acc: &mut Ints, x: V3, nx: V3, y: V3, ny: V3, wt: f64, k: f64) {
    let r = sub(x, y);
    let r2 = dot(r, r);
    let rr = r2.sqrt();
    let ir = 1.0 / rr;
    let (s, c) = fast_sin_cos(k * rr);
    let gs = wt * INV_4PI * ir;
    let g = C::new(c * gs, -s * gs);
    let h = C::new(ir, k);
    if need_v(M) {
        acc.v += g;
    }
    let rny = dot(r, ny);
    let rnx = dot(r, nx);
    if need_k(M) {
        acc.k += g * h * (rny * ir);
    }
    if need_kp(M) {
        acc.kp -= g * h * (rnx * ir);
    }
    if need_w(M) {
        let ir2 = ir * ir;
        let a = C::new(ir2, k * ir);
        let b = C::new(3.0 * ir2 - k * k, 3.0 * k * ir);
        acc.w += g * (a * dot(nx, ny) - b * (rnx * rny * ir2));
    }
}

/// Order `n` of the collapsed Gauss rule (`n²` points) used for an element
/// (or subdivision leaf) whose size is large compared with the wavelength.
///
/// Accuracy model (measured, `osc_rule_accuracy` test): the rule integrates
/// the `e^{-ikr}` kernels over a triangle of diameter `h` with relative
/// error ≲ 1e-5 when `n ≥ 2.5 + kh/2.2`, for targets at `d/h ≥ 2` in any
/// direction (in-plane targets, which see the full phase range `kh`, are
/// the worst case); this matches the 7-point rule at `kh = 1.5`. It
/// replaces 1→4 subdivision down to `kh_leaf ≤ 1.5`, which costs
/// `7·4^⌈log₂(kh/1.5)⌉` points (1792 at `kh = 22`, vs 169 here).
#[inline]
pub fn osc_order(kh: f64) -> usize {
    ((2.5 + kh / 2.2).ceil() as usize).clamp(4, 48)
}

/// Quadrature points `(y, w·area)` of the oscillation-adapted rule for an
/// element with `k h > max_kh_leaf`; empty otherwise. Computed once per
/// frequency and element.
pub fn oscillatory_rule(el: &Element, k: f64, q: &QuadratureOptions) -> Vec<(V3, f64)> {
    let kh = k * el.h;
    if kh <= q.max_kh_leaf {
        return Vec::new();
    }
    let rule = collapsed_cached(osc_order(kh));
    rule.bary
        .iter()
        .zip(&rule.w)
        .map(|(b, w)| (bary_point(&el.v, *b), w * el.area))
        .collect()
}

/// Integrate over a whole element for a target that is *not* on the element.
///
/// * `d/h < near_ratio`: recursive geometric subdivision ([`subdivide`]).
/// * otherwise, if the element is large compared with the wavelength
///   (`kh > max_kh_leaf`): the precomputed oscillation-adapted rule `osc`
///   (from [`oscillatory_rule`]; must be non-empty exactly in that case);
/// * otherwise the 3-point rule (`d/h ≥ far_ratio`, `kh ≤ max_kh_far`) or
///   the 7-point rule.
#[inline]
pub fn integrate_element<const M: u8>(
    el: &Element,
    x: V3,
    nx: V3,
    k: f64,
    q: &QuadratureOptions,
    osc: &[(V3, f64)],
) -> Ints {
    let mut acc = Ints::default();
    let ratio = dist(x, el.c) / el.h;
    let kh = k * el.h;
    if ratio < q.near_ratio {
        subdivide::<M>(&mut acc, &el.v, el.n, x, nx, k, q, 0);
    } else if kh > q.max_kh_leaf {
        debug_assert!(!osc.is_empty());
        for &(y, w) in osc {
            accumulate::<M>(&mut acc, x, nx, y, el.n, w, k);
        }
    } else if ratio >= q.far_ratio && kh <= q.max_kh_far {
        for &(y, w) in &el.q3 {
            accumulate::<M>(&mut acc, x, nx, y, el.n, w, k);
        }
    } else {
        for &(y, w) in &el.q7 {
            accumulate::<M>(&mut acc, x, nx, y, el.n, w, k);
        }
    }
    acc
}

/// Recursive 1→4 subdivision for near-singular integrals. Leaves satisfy
/// `d/h_leaf ≥ near_ratio` (or the depth limit) and use the 7-point rule,
/// or the oscillation-adapted collapsed rule when `k h_leaf > max_kh_leaf`.
#[allow(clippy::too_many_arguments)]
pub fn subdivide<const M: u8>(
    acc: &mut Ints,
    v: &[V3; 3],
    n: V3,
    x: V3,
    nx: V3,
    k: f64,
    q: &QuadratureOptions,
    depth: u32,
) {
    let c = tri_centroid(v);
    let h = tri_diameter(v);
    let ratio = dist(x, c) / h;
    if depth >= q.max_depth || ratio >= q.near_ratio {
        let area = tri_area(v);
        let rule = if k * h <= q.max_kh_leaf {
            rule7_cached()
        } else {
            collapsed_cached(osc_order(k * h))
        };
        for (b, w) in rule.bary.iter().zip(&rule.w) {
            accumulate::<M>(acc, x, nx, bary_point(v, *b), n, w * area, k);
        }
        return;
    }
    let m01 = scale(add(v[0], v[1]), 0.5);
    let m12 = scale(add(v[1], v[2]), 0.5);
    let m20 = scale(add(v[2], v[0]), 0.5);
    let children = [
        [v[0], m01, m20],
        [m01, v[1], m12],
        [m20, m12, v[2]],
        [m01, m12, m20],
    ];
    for ch in &children {
        subdivide::<M>(acc, ch, n, x, nx, k, q, depth + 1);
    }
}

/// Static (Laplace) element-averaged adjoint double layer
/// `(1/|T|) ∫_T K'_e(x) dS_x` for a target triangle `T` (vertices
/// counter-clockwise about its outward normal) and a source element `e`.
///
/// Evaluated in transposed form `(1/|T|) ∫_e D_T(y) dS_y`, where
/// `D_T(y) = ∫_T ∂G₀(x,y)/∂n_x dS_x = Ω_T(y)/4π` is the solid angle of `T`
/// seen from `y` (closed form, bounded even for `y` next to `T`). The outer
/// integral over `e` is refined towards `T`.
///
/// Why: centroid collocation of `K'` on a faceted surface carries an O(h)
/// artefact (edge layers of `n_x·∇V` next to the facet kinks) whose element
/// average vanishes. Through the Burton–Miller coupling `α = -i/k` that
/// artefact becomes a frequency-independent error `≈ ρc·v·ε'` in the surface
/// pressure, i.e. a large error in the radiation resistance at low `ka`.
/// The solver therefore replaces the collocated static `K'` of near pairs by
/// this average (the dynamic part is smooth and stays collocated).
pub fn averaged_kp_static(t: &[V3; 3], el: &Element, near_ratio: f64, max_depth: u32) -> f64 {
    let mut acc = 0.0;
    avg_outer(&mut acc, &el.v, t, near_ratio, max_depth, 0);
    acc / tri_area(t)
}

fn avg_outer(acc: &mut f64, s: &[V3; 3], t: &[V3; 3], near_ratio: f64, max_depth: u32, depth: u32) {
    let c = tri_centroid(s);
    let h = tri_diameter(s);
    let d = point_triangle_distance(c, t);
    if depth >= max_depth || d >= near_ratio * h {
        let area = tri_area(s);
        let r7 = rule7_cached();
        for (b, w) in r7.bary.iter().zip(&r7.w) {
            *acc += solid_angle(bary_point(s, *b), t) * INV_4PI * w * area;
        }
        return;
    }
    let m01 = scale(add(s[0], s[1]), 0.5);
    let m12 = scale(add(s[1], s[2]), 0.5);
    let m20 = scale(add(s[2], s[0]), 0.5);
    for ch in &[
        [s[0], m01, m20],
        [m01, s[1], m12],
        [m20, m12, s[2]],
        [m01, m12, m20],
    ] {
        avg_outer(acc, ch, t, near_ratio, max_depth, depth + 1);
    }
}

/// `θ - sin θ`, accurate for small θ.
#[inline]
fn theta_minus_sin(t: f64) -> f64 {
    if t.abs() < 0.1 {
        let t2 = t * t;
        t * t2 / 6.0 * (1.0 - t2 / 20.0 * (1.0 - t2 / 42.0 * (1.0 - t2 / 72.0)))
    } else {
        t - t.sin()
    }
}

/// Singular self integrals `(V_ee, W_ee)` for collocation at the centroid of a
/// flat triangle. (`K_ee = K'_ee = 0` because `R·n = 0` on a flat element.)
///
/// Polar coordinates `(ρ, φ)` centred at the centroid, split into the three
/// sub-triangles (centroid, edge). For an edge at perpendicular distance
/// `d` the boundary is `ρ = R(φ) = d / cos φ`. The radial integrals are exact:
///
/// * `V = (1/4π) ∫ dφ ∫_0^R e^{-ikρ} dρ = (1/4π) ∫ (1 - e^{-ikR})/(ik) dφ`
/// * `W = (1/4π) ∫ dφ  f.p.∫_0^R e^{-ikρ}(ik/ρ + 1/ρ²) dρ
///      = -(1/4π) ∫ e^{-ikR}/R dφ - ik/2`
///   (using `d/dρ[-e^{-ikρ}/ρ] = e^{-ikρ}(ik/ρ + 1/ρ²)` and dropping the
///   divergent `1/ε` of the excluded disc, i.e. Hadamard's finite part,
///   which equals the limit of the normal derivative of the double layer.)
///
/// The static (Laplace) parts are integrated analytically:
/// `∫ R dφ = d [asinh(s/d)]`, `∫ dφ/R = [s/√(s²+d²)]/d`, with `s` the
/// tangential coordinate along the edge; the smooth dynamic remainders
/// are integrated with Gauss–Legendre in `φ`.
pub fn self_integrals(el: &Element, k: f64, order: usize) -> (C, C) {
    let x = el.c;
    let n_eff = (order + (4.0 * k * el.h).ceil() as usize).clamp(2, 64);
    let (gx, gw) = gl01_cached(n_eff);
    let mut v = C::new(0.0, 0.0);
    let mut w = C::new(0.0, 0.0);
    for e in 0..3 {
        let a = el.v[e];
        let b = el.v[(e + 1) % 3];
        let ed = sub(b, a);
        let len = norm(ed);
        let t = scale(ed, 1.0 / len);
        let ax = sub(a, x);
        let sa = dot(ax, t);
        let sb = sa + len;
        let d = norm(sub(ax, scale(t, sa)));
        // Static parts.
        v += C::new(INV_4PI * d * ((sb / d).asinh() - (sa / d).asinh()), 0.0);
        let sin_b = sb / (sb * sb + d * d).sqrt();
        let sin_a = sa / (sa * sa + d * d).sqrt();
        w -= C::new(INV_4PI * (sin_b - sin_a) / d, 0.0);
        // Dynamic remainders. Substitution s = d sinh t (s = tangential
        // coordinate along the edge): R = d cosh t, dφ = dt / cosh t. Both
        // remainders are smooth in t; split at the foot of the perpendicular.
        let ta = (sa / d).asinh();
        let tb = (sb / d).asinh();
        let mut pieces = [(ta, tb), (0.0, 0.0)];
        let np = if ta < 0.0 && tb > 0.0 {
            pieces = [(ta, 0.0), (0.0, tb)];
            2
        } else {
            1
        };
        for &(t0, t1) in &pieces[..np] {
            let dt = t1 - t0;
            for (u, wu) in gx.iter().zip(gw) {
                let tt = t0 + u * dt;
                let ch = tt.cosh();
                let rr = d * ch;
                let th = k * rr;
                let sh = (0.5 * th).sin();
                let e_re = -2.0 * sh * sh; // cos θ - 1
                let e_im = theta_minus_sin(th); // θ - sin θ
                let wt = wu * dt / ch * INV_4PI; // dφ / 4π
                                                 // V remainder: i E / k with E = e^{-iθ} - 1 + iθ.
                v += C::new(-e_im, e_re) * (wt / k);
                // W remainder: -(e^{-iθ} - 1)/R.
                w -= C::new(e_re, -th.sin()) * (wt / rr);
            }
        }
    }
    w += C::new(0.0, -0.5 * k);
    (v, w)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::quadrature::gauss_legendre_01;

    fn test_triangles() -> Vec<[V3; 3]> {
        vec![
            // equilateral-ish, tilted
            [[0.0, 0.0, 0.0], [0.02, 0.0, 0.001], [0.01, 0.017, -0.002]],
            // obtuse
            [[0.0, 0.0, 0.0], [0.03, 0.0, 0.0], [0.025, 0.006, 0.0]],
            // right angle, oriented in 3D
            [[0.1, 0.2, 0.3], [0.1, 0.215, 0.3], [0.1, 0.2, 0.31]],
            // skinny
            [[0.0, 0.0, 0.0], [0.04, 0.0, 0.0], [0.02, 0.004, 0.0]],
        ]
    }

    /// Duffy-transformed Gauss quadrature of V over the three sub-triangles.
    fn v_duffy(el: &Element, k: f64, n: usize) -> C {
        let (u, wu) = gauss_legendre_01(n);
        let x = el.c;
        let mut s = Ints::default();
        for e in 0..3 {
            let a = el.v[e];
            let b = el.v[(e + 1) % 3];
            let jac = norm(cross(sub(a, x), sub(b, a)));
            let nseg = 8;
            for sseg in 0..nseg {
                for i in 0..n {
                    for j in 0..n {
                        let vpar = (sseg as f64 + u[j]) / nseg as f64;
                        let y = add(x, scale(add(sub(a, x), scale(sub(b, a), vpar)), u[i]));
                        let wt = wu[i] * wu[j] / nseg as f64 * u[i] * jac;
                        accumulate::<MODE_ALL>(&mut s, x, el.n, y, el.n, wt, k);
                    }
                }
            }
        }
        s.v
    }

    /// Brute force W: numerical integration of the full hypersingular kernel
    /// over the element minus a disc of radius eps, plus the analytic
    /// finite-part value of the disc.
    fn w_exclusion(el: &Element, k: f64, eps: f64, n: usize) -> C {
        let (u, wu) = gauss_legendre_01(n);
        let x = el.c;
        let mut s = Ints::default();
        for e in 0..3 {
            let a = el.v[e];
            let b = el.v[(e + 1) % 3];
            let jac = norm(cross(sub(a, x), sub(b, a)));
            // Further split the edge parameter for accuracy on skinny shapes.
            let nseg = 8;
            for sseg in 0..nseg {
                for j in 0..n {
                    let vpar = (sseg as f64 + u[j]) / nseg as f64;
                    let wv = wu[j] / nseg as f64;
                    let dir = add(sub(a, x), scale(sub(b, a), vpar));
                    let rho = norm(dir);
                    let u0 = eps / rho;
                    let lg = (1.0 / u0).ln();
                    for i in 0..n {
                        // u = u0 (1/u0)^s, du = u ln(1/u0) ds
                        let uu = u0 * (lg * u[i]).exp();
                        let du = uu * lg * wu[i];
                        let y = add(x, scale(dir, uu));
                        accumulate::<MODE_ALL>(&mut s, x, el.n, y, el.n, wv * du * uu * jac, k);
                    }
                }
            }
        }
        let disc = 0.5 * (-C::new((k * eps).cos(), -(k * eps).sin()) / eps - C::new(0.0, k));
        s.w + disc
    }

    #[test]
    fn self_term_v_matches_duffy() {
        for tri in test_triangles() {
            let el = Element::new(tri);
            for &k in &[0.01, 5.0, 50.0, 150.0] {
                let (v, _) = self_integrals(&el, k, 12);
                let vd = v_duffy(&el, k, 48);
                let err = (v - vd).norm() / vd.norm();
                eprintln!("V self  k={k:6} h={:.4}: rel err vs Duffy {err:.2e}", el.h);
                assert!(err < 1e-12, "k={k} h={} V={v} duffy={vd} err={err:e}", el.h);
            }
        }
    }

    #[test]
    fn self_term_w_matches_exclusion_brute_force() {
        for tri in test_triangles() {
            let el = Element::new(tri);
            for &k in &[0.01, 5.0, 50.0, 150.0] {
                let (_, w) = self_integrals(&el, k, 12);
                let wb = w_exclusion(&el, k, 1e-4 * el.h, 40);
                let err = (w - wb).norm() / w.norm();
                eprintln!(
                    "W self  k={k:6} h={:.4}: rel err vs exclusion brute force {err:.2e}",
                    el.h
                );
                assert!(err < 1e-9, "k={k} h={} W={w} brute={wb} err={err:e}", el.h);
            }
        }
    }

    #[test]
    fn self_term_laplace_disc_limit() {
        // Equilateral triangle, centroid = incentre at distance d from every
        // edge, each edge seen under φ ∈ [-π/3, π/3]:
        // W_static = -(1/4π) Σ (sin φ_b - sin φ_a)/d = -(1/4π) 3·2 sin(π/3)/d.
        let s = 0.01;
        let tri = [
            [0.0, 0.0, 0.0],
            [s, 0.0, 0.0],
            [0.5 * s, 0.5 * 3f64.sqrt() * s, 0.0],
        ];
        let el = Element::new(tri);
        let (v, w) = self_integrals(&el, 1e-9, 12);
        let d = s / (2.0 * 3f64.sqrt());
        let w0 = -INV_4PI * 3.0 * 2.0 * (std::f64::consts::PI / 3.0).sin() / d;
        assert!((w.re - w0).abs() < 1e-10 * w0.abs(), "{w} vs {w0}");
        // V static: (1/4π) 3 d [2 asinh(tan(π/3))]
        let v0 = INV_4PI * 3.0 * d * 2.0 * (3f64.sqrt()).asinh();
        assert!((v.re - v0).abs() < 1e-10 * v0, "{v} vs {v0}");
    }

    #[test]
    fn near_field_subdivision_converges() {
        // Target close to (but off) an element: compare default options with a
        // very fine subdivision.
        let el = Element::new([[0.0, 0.0, 0.0], [0.02, 0.0, 0.0], [0.01, 0.017, 0.0]]);
        let fine = QuadratureOptions {
            near_ratio: 12.0,
            max_depth: 12,
            ..Default::default()
        };
        let q = QuadratureOptions::default();
        let k = 30.0;
        // Points: adjacent coplanar centroid, above the element, near an edge.
        let targets: [(V3, V3); 3] = [
            ([0.02, 0.0113, 0.0], [0.0, 0.0, 1.0]),
            ([0.01, 0.006, 0.003], [0.0, 0.6, 0.8]),
            ([0.01, -0.004, 0.002], [0.0, 0.0, 1.0]),
        ];
        for (x, nx) in targets {
            let a = integrate_element::<MODE_ALL>(&el, x, nx, k, &q, &[]);
            let b = integrate_element::<MODE_ALL>(&el, x, nx, k, &fine, &[]);
            for (p, r, name) in [
                (a.v, b.v, "V"),
                (a.k, b.k, "K"),
                (a.kp, b.kp, "K'"),
                (a.w, b.w, "W"),
            ] {
                if r.norm() < 1e-14 {
                    assert!(p.norm() < 1e-12, "{name} should vanish: {p}");
                    continue;
                }
                let err = (p - r).norm() / r.norm();
                eprintln!("near {name:2} at {x:?}: rel err vs fine {err:.2e}");
                assert!(err < 1e-4, "{name} at {x:?}: {p} vs {r} err {err:e}");
            }
        }
    }
}

#[cfg(test)]
mod osc_tests {
    #[test]
    fn fast_sin_cos_accuracy() {
        let mut worst: f64 = 0.0;
        let mut x = 0.0;
        while x < 2.0e4 {
            let (s, c) = super::fast_sin_cos(x);
            let (s0, c0) = x.sin_cos();
            worst = worst.max((s - s0).abs()).max((c - c0).abs());
            x += 0.0137 + x * 1e-4;
        }
        assert!(worst < 1e-13, "fast_sin_cos error {worst:e}");
    }

    use super::*;

    /// Reference: uniform subdivision to depth `d` with a 10x10 collapsed
    /// rule on every leaf.
    fn reference(el: &Element, x: V3, nx: V3, k: f64, d: u32) -> Ints {
        fn rec(acc: &mut Ints, v: &[V3; 3], n: V3, x: V3, nx: V3, k: f64, d: u32) {
            if d == 0 {
                let area = tri_area(v);
                let r = collapsed_cached(10);
                for (b, w) in r.bary.iter().zip(&r.w) {
                    accumulate::<MODE_ALL>(acc, x, nx, bary_point(v, *b), n, w * area, k);
                }
                return;
            }
            let m01 = scale(add(v[0], v[1]), 0.5);
            let m12 = scale(add(v[1], v[2]), 0.5);
            let m20 = scale(add(v[2], v[0]), 0.5);
            for ch in &[
                [v[0], m01, m20],
                [m01, v[1], m12],
                [m20, m12, v[2]],
                [m01, m12, m20],
            ] {
                rec(acc, ch, n, x, nx, k, d - 1);
            }
        }
        let mut acc = Ints::default();
        rec(&mut acc, &el.v, el.n, x, nx, k, d);
        acc
    }

    /// The oscillation-adapted rules for elements up to 3.5 wavelengths
    /// across (kh = 22), at distance ratios 2…30 including in-plane
    /// targets, and near targets (subdivision leaves with large kh).
    #[test]
    fn osc_rule_accuracy() {
        let s = 0.02;
        let el = Element::new([[0.0, 0.0, 0.0], [s, 0.0, 0.0], [0.4 * s, 0.9 * s, 0.0]]);
        let q = QuadratureOptions::default();
        let c = el.c;
        let h = el.h;
        let targets: Vec<(&str, V3, V3)> = vec![
            (
                "in-plane d/h=5",
                add(c, [5.0 * h, 0.3 * h, 0.05 * h]),
                [0.0, 0.6, 0.8],
            ),
            (
                "in-plane d/h=2",
                add(c, [2.0 * h, 0.5 * h, 0.1 * h]),
                [0.6, 0.0, 0.8],
            ),
            (
                "oblique d/h=3",
                add(c, [1.5 * h, 1.5 * h, 2.0 * h]),
                [0.0, 0.0, 1.0],
            ),
            (
                "far d/h=30",
                add(c, [20.0 * h, 0.0, 22.0 * h]),
                [0.0, 0.0, 1.0],
            ),
            (
                "near d/h=0.3",
                add(c, [0.1 * h, 0.05 * h, 0.3 * h]),
                [0.0, 0.6, 0.8],
            ),
            ("adjacent", add(c, [0.0, -0.45 * h, 0.0]), [0.0, 0.0, 1.0]),
        ];
        let mut worst: f64 = 0.0;
        for &kh in &[1.0, 1.6, 3.0, 6.0, 12.0, 22.0] {
            let k = kh / h;
            let osc = oscillatory_rule(&el, k, &q);
            for (name, x, nx) in &targets {
                let a = integrate_element::<MODE_ALL>(&el, *x, *nx, k, &q, &osc);
                let r = reference(&el, *x, *nx, k, 5);
                let scale =
                    r.v.norm()
                        .max(r.k.norm())
                        .max(r.kp.norm())
                        .max(r.w.norm() * h);
                let err = [
                    (a.v, r.v, 1.0),
                    (a.k, r.k, 1.0),
                    (a.kp, r.kp, 1.0),
                    (a.w, r.w, h),
                ]
                .iter()
                .map(|(p, q, f)| (p - q).norm() * f / scale)
                .fold(0.0, f64::max);
                worst = worst.max(err);
                eprintln!("kh={kh:4} n={:2} {name:14}: err {err:.1e}", osc_order(kh));
                assert!(err < 5e-5, "kh={kh} {name}: err {err:e}");
            }
        }
        eprintln!("oscillatory rules: worst error {worst:.1e}");
    }
}
