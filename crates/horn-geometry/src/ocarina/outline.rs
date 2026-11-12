//! 2D polygon helpers for the extruded body: area, orientation, fillets,
//! inward offset, containment and distances.

use std::f64::consts::PI;

pub type P2 = [f64; 2];

fn sub(a: P2, b: P2) -> P2 {
    [a[0] - b[0], a[1] - b[1]]
}
fn add(a: P2, b: P2) -> P2 {
    [a[0] + b[0], a[1] + b[1]]
}
fn mul(a: P2, s: f64) -> P2 {
    [a[0] * s, a[1] * s]
}
fn dot(a: P2, b: P2) -> f64 {
    a[0] * b[0] + a[1] * b[1]
}
fn cross(a: P2, b: P2) -> f64 {
    a[0] * b[1] - a[1] * b[0]
}
fn len(a: P2) -> f64 {
    a[0].hypot(a[1])
}
fn unit(a: P2) -> P2 {
    let l = len(a).max(1e-300);
    [a[0] / l, a[1] / l]
}
/// Left normal of a direction (inward for a counter-clockwise polygon).
fn left(a: P2) -> P2 {
    [-a[1], a[0]]
}

/// Signed area (mm², positive for counter-clockwise).
pub fn signed_area(p: &[P2]) -> f64 {
    let n = p.len();
    (0..n).map(|i| cross(p[i], p[(i + 1) % n])).sum::<f64>() * 0.5
}

pub fn area(p: &[P2]) -> f64 {
    signed_area(p).abs()
}

/// Area centroid.
pub fn centroid(p: &[P2]) -> P2 {
    let n = p.len();
    let a = signed_area(p);
    if a.abs() < 1e-12 {
        return mul(p.iter().fold([0.0, 0.0], |s, &q| add(s, q)), 1.0 / n.max(1) as f64);
    }
    let mut c = [0.0, 0.0];
    for i in 0..n {
        let (q, r) = (p[i], p[(i + 1) % n]);
        let w = cross(q, r);
        c[0] += (q[0] + r[0]) * w;
        c[1] += (q[1] + r[1]) * w;
    }
    mul(c, 1.0 / (6.0 * a))
}

/// Counter-clockwise copy with duplicate consecutive points removed.
pub fn normalized(p: &[P2]) -> Vec<P2> {
    let mut q: Vec<P2> = Vec::with_capacity(p.len());
    for &v in p {
        if q.last().map_or(true, |&l| len(sub(v, l)) > 1e-9) {
            q.push(v);
        }
    }
    while q.len() > 1 && len(sub(q[0], *q.last().unwrap())) <= 1e-9 {
        q.pop();
    }
    if signed_area(&q) < 0.0 {
        q.reverse();
    }
    q
}

pub fn bbox(p: &[P2]) -> (P2, P2) {
    let mut lo = [f64::INFINITY; 2];
    let mut hi = [f64::NEG_INFINITY; 2];
    for v in p {
        for k in 0..2 {
            lo[k] = lo[k].min(v[k]);
            hi[k] = hi[k].max(v[k]);
        }
    }
    (lo, hi)
}

fn segments_cross(a: P2, b: P2, c: P2, d: P2) -> bool {
    let d1 = cross(sub(b, a), sub(c, a));
    let d2 = cross(sub(b, a), sub(d, a));
    let d3 = cross(sub(d, c), sub(a, c));
    let d4 = cross(sub(d, c), sub(b, c));
    d1 * d2 < 0.0 && d3 * d4 < 0.0
}

/// True when no two non-adjacent edges cross.
pub fn is_simple(p: &[P2]) -> bool {
    let n = p.len();
    if n < 3 {
        return false;
    }
    for i in 0..n {
        for j in i + 1..n {
            if j == i + 1 || (i == 0 && j == n - 1) {
                continue;
            }
            if segments_cross(p[i], p[(i + 1) % n], p[j], p[(j + 1) % n]) {
                return false;
            }
        }
    }
    true
}

pub fn contains(p: &[P2], q: P2) -> bool {
    let n = p.len();
    let mut inside = false;
    let mut j = n - 1;
    for i in 0..n {
        let (a, b) = (p[i], p[j]);
        if (a[1] > q[1]) != (b[1] > q[1]) && q[0] < (b[0] - a[0]) * (q[1] - a[1]) / (b[1] - a[1]) + a[0] {
            inside = !inside;
        }
        j = i;
    }
    inside
}

/// Distance from `q` to the polygon boundary.
pub fn boundary_distance(p: &[P2], q: P2) -> f64 {
    let n = p.len();
    (0..n)
        .map(|i| {
            let (a, b) = (p[i], p[(i + 1) % n]);
            let ab = sub(b, a);
            let t = (dot(sub(q, a), ab) / dot(ab, ab).max(1e-300)).clamp(0.0, 1.0);
            len(sub(q, add(a, mul(ab, t))))
        })
        .fold(f64::INFINITY, f64::min)
}

/// Highest crossing of the vertical line through `x` with the boundary.
pub fn top_at(p: &[P2], x: f64) -> Option<f64> {
    let n = p.len();
    let mut best: Option<f64> = None;
    for i in 0..n {
        let (a, b) = (p[i], p[(i + 1) % n]);
        if (a[0] <= x && x <= b[0]) || (b[0] <= x && x <= a[0]) {
            let y = if (b[0] - a[0]).abs() < 1e-12 { a[1].max(b[1]) } else { a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]) };
            best = Some(best.map_or(y, |v: f64| v.max(y)));
        }
    }
    best
}

/// Sharp-corner inward offset by `d` (mm) of a counter-clockwise polygon,
/// mitred at every vertex. Collapsed or inverted results are left for the
/// caller's validity checks.
pub fn offset_sharp(p: &[P2], d: f64) -> Vec<P2> {
    let n = p.len();
    (0..n)
        .map(|i| {
            let (a, v, b) = (p[(i + n - 1) % n], p[i], p[(i + 1) % n]);
            let ea = unit(sub(v, a));
            let eb = unit(sub(b, v));
            let na = left(ea);
            let nb = left(eb);
            // Lines v + na·d + s·ea and v + nb·d + t·eb meet at v + m.
            let denom = cross(ea, eb);
            if denom.abs() < 1e-9 {
                return add(v, mul(na, d));
            }
            let pa = add(v, mul(na, d));
            let pb = add(v, mul(nb, d));
            let s = cross(sub(pb, pa), eb) / denom;
            add(pa, mul(ea, s))
        })
        .collect()
}

/// Corner radii used at each vertex of `p` for nominal radius `r`: the
/// fillet is shrunk where the adjacent edges are too short to hold it.
fn fitted_radii(p: &[P2], r: &[f64]) -> Vec<f64> {
    let n = p.len();
    let tan_half: Vec<f64> = (0..n)
        .map(|i| {
            let ea = unit(sub(p[i], p[(i + n - 1) % n]));
            let eb = unit(sub(p[(i + 1) % n], p[i]));
            let theta = cross(ea, eb).atan2(dot(ea, eb)).abs();
            (0.5 * theta).tan()
        })
        .collect();
    (0..n)
        .map(|i| {
            let la = len(sub(p[i], p[(i + n - 1) % n]));
            let lb = len(sub(p[(i + 1) % n], p[i]));
            let t = tan_half[i].max(1e-9);
            r[i].max(0.0).min(0.5 * la / t).min(0.5 * lb / t)
        })
        .collect()
}

/// Polygon `p` with each corner filleted by its radius in `r` (mm),
/// arcs split into chords of at most `step` mm.
pub fn fillet(p: &[P2], r: &[f64], step: f64) -> Vec<P2> {
    let n = p.len();
    let r = fitted_radii(p, r);
    let mut out = Vec::new();
    for i in 0..n {
        let (a, v, b) = (p[(i + n - 1) % n], p[i], p[(i + 1) % n]);
        let ea = unit(sub(v, a));
        let eb = unit(sub(b, v));
        let turn = cross(ea, eb).atan2(dot(ea, eb));
        let ri = r[i];
        if ri < 1e-6 || turn.abs() < 1e-6 {
            out.push(v);
            continue;
        }
        let td = ri * (0.5 * turn.abs()).tan();
        let t1 = sub(v, mul(ea, td));
        let side = if turn > 0.0 { 1.0 } else { -1.0 };
        let c = add(t1, mul(left(ea), ri * side));
        let a0 = (t1[1] - c[1]).atan2(t1[0] - c[0]);
        let segs = ((ri * turn.abs()) / step.max(0.05)).ceil().max(2.0) as usize;
        for k in 0..=segs {
            let ang = a0 + turn * k as f64 / segs as f64;
            out.push([c[0] + ri * ang.cos(), c[1] + ri * ang.sin()]);
        }
    }
    out
}

/// Convex (left-turn) flag per vertex of a counter-clockwise polygon.
pub fn convex_flags(p: &[P2]) -> Vec<bool> {
    let n = p.len();
    (0..n).map(|i| cross(sub(p[i], p[(i + n - 1) % n]), sub(p[(i + 1) % n], p[i])) >= 0.0).collect()
}

/// Outer and inner outlines of a rounded shell: `corners` (sharp,
/// counter-clockwise) filleted by `radius`, and the same offset inward by
/// `wall` with radii reduced at convex corners and grown at concave ones,
/// which is the exact offset of the filleted outline.
pub fn shell_outlines(corners: &[P2], radius: f64, wall: f64, step: f64) -> (Vec<P2>, Vec<P2>) {
    let convex = convex_flags(corners);
    let r_out: Vec<f64> = vec![radius; corners.len()];
    let r_fit = fitted_radii(corners, &r_out);
    let inner_sharp = offset_sharp(corners, wall);
    let r_in: Vec<f64> = r_fit.iter().zip(&convex).map(|(&r, &cv)| if cv { (r - wall).max(0.0) } else { r + wall }).collect();
    (fillet(corners, &r_fit, step), fillet(&inner_sharp, &r_in, step))
}

/// Angle (degrees) of edge `a → b` from horizontal, 0..90.
pub fn slope_deg(a: P2, b: P2) -> f64 {
    let d = sub(b, a);
    d[1].abs().atan2(d[0].abs()) * 180.0 / PI
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rect(w: f64, h: f64) -> Vec<P2> {
        vec![[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]]
    }

    #[test]
    fn area_and_orientation() {
        let r = rect(40.0, 20.0);
        assert!((signed_area(&r) - 800.0).abs() < 1e-9);
        let mut cw = r.clone();
        cw.reverse();
        assert!((signed_area(&normalized(&cw)) - 800.0).abs() < 1e-9);
        let c = centroid(&r);
        assert!((c[0] - 20.0).abs() < 1e-9 && (c[1] - 10.0).abs() < 1e-9);
    }

    #[test]
    fn sharp_offset_of_rectangle() {
        let o = offset_sharp(&rect(40.0, 20.0), 2.0);
        assert!((area(&o) - 36.0 * 16.0).abs() < 1e-9);
    }

    #[test]
    fn rounded_rectangle_area_is_analytic() {
        let (outer, inner) = shell_outlines(&rect(40.0, 20.0), 5.0, 2.0, 0.05);
        let rounded = |w: f64, h: f64, r: f64| w * h - (4.0 - PI) * r * r;
        assert!((area(&outer) - rounded(40.0, 20.0, 5.0)).abs() < 0.05, "{}", area(&outer));
        assert!((area(&inner) - rounded(36.0, 16.0, 3.0)).abs() < 0.05, "{}", area(&inner));
        assert!(is_simple(&inner));
    }

    #[test]
    fn hexagon_offset_matches_inradius() {
        let hex: Vec<P2> = (0..6).map(|k| {
            let a = k as f64 * PI / 3.0;
            [10.0 * a.cos(), 10.0 * a.sin()]
        }).collect();
        let inner = offset_sharp(&hex, 1.0);
        // Regular hexagon with circumradius R: area 3√3/2 R²; inradius drops by 1.
        let r_in = 10.0 * (PI / 6.0).cos() - 1.0;
        let big_r = r_in / (PI / 6.0).cos();
        assert!((area(&inner) - 1.5 * 3f64.sqrt() * big_r * big_r).abs() < 1e-9);
    }

    #[test]
    fn containment_distance_and_top() {
        let r = rect(40.0, 20.0);
        assert!(contains(&r, [10.0, 10.0]));
        assert!(!contains(&r, [50.0, 10.0]));
        assert!((boundary_distance(&r, [10.0, 5.0]) - 5.0).abs() < 1e-12);
        assert!((top_at(&r, 12.0).unwrap() - 20.0).abs() < 1e-12);
        let bow = vec![[0.0, 0.0], [10.0, 10.0], [10.0, 0.0], [0.0, 10.0]];
        assert!(!is_simple(&bow));
    }
}
