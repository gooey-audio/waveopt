//! Planar outlines (rim, faceplate, baffle) as star-shaped polar functions.

use std::f64::consts::PI;

use super::design::{RimShape, WaveguideDesign};
use super::lip::Lip;

/// A convex planar outline, star-shaped about the origin (the horn axis).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Outline {
    /// Rounded rectangle centred at (cx, cy) with half sizes (hw, hh).
    RoundedRect { cx: f64, cy: f64, hw: f64, hh: f64, r: f64 },
    /// Ellipse centred at (cx, cy) with semi-axes (a, b).
    Ellipse { cx: f64, cy: f64, a: f64, b: f64 },
    /// Superellipse |x'/a|^n + |y'/b|^n = 1 centred at (cx, cy).
    Superellipse { cx: f64, cy: f64, a: f64, b: f64, n: f64 },
}

impl Outline {
    /// Distance from the origin to the outline along azimuth `theta`.
    pub fn radius(&self, theta: f64) -> f64 {
        let (s, c) = theta.sin_cos();
        match *self {
            Outline::Ellipse { cx, cy, a, b } if cx == 0.0 && cy == 0.0 => 1.0 / ((c / a).powi(2) + (s / b).powi(2)).sqrt(),
            Outline::Superellipse { cx, cy, a, b, n } if cx == 0.0 && cy == 0.0 => {
                ((c / a).abs().powf(n) + (s / b).abs().powf(n)).powf(-1.0 / n)
            }
            Outline::Ellipse { .. } | Outline::Superellipse { .. } => self.radius_bisect(c, s),
            Outline::RoundedRect { cx, cy, hw, hh, r } => {
                if cx == 0.0 && cy == 0.0 {
                    rounded_rect_ray(hw, hh, r, c.abs(), s.abs())
                } else {
                    self.radius_bisect(c, s)
                }
            }
        }
    }

    /// Point on the outline at azimuth `theta`.
    pub fn point(&self, theta: f64) -> [f64; 2] {
        let r = self.radius(theta);
        [r * theta.cos(), r * theta.sin()]
    }

    /// Signed distance (exact for rounded rectangles, approximate otherwise).
    pub fn sdf(&self, x: f64, y: f64) -> f64 {
        match *self {
            Outline::RoundedRect { cx, cy, hw, hh, r } => {
                let qx = (x - cx).abs() - (hw - r);
                let qy = (y - cy).abs() - (hh - r);
                let ox = qx.max(0.0);
                let oy = qy.max(0.0);
                (ox * ox + oy * oy).sqrt() + qx.max(qy).min(0.0) - r
            }
            _ => {
                let theta = y.atan2(x);
                (x * x + y * y).sqrt() - self.radius(theta)
            }
        }
    }

    /// Negative inside, zero on the outline, positive outside; monotone
    /// along any ray from an interior point. The level function behind
    /// `radius` for off-centre shapes.
    fn implicit(&self, x: f64, y: f64) -> f64 {
        match *self {
            Outline::RoundedRect { .. } => self.sdf(x, y),
            Outline::Ellipse { cx, cy, a, b } => ((x - cx) / a).hypot((y - cy) / b) - 1.0,
            Outline::Superellipse { cx, cy, a, b, n } => {
                (((x - cx) / a).abs().powf(n) + ((y - cy) / b).abs().powf(n)).powf(1.0 / n) - 1.0
            }
        }
    }

    /// Outline offset outward by `d` (exact for rounded rectangles).
    pub fn offset(&self, d: f64) -> Outline {
        match *self {
            Outline::RoundedRect { cx, cy, hw, hh, r } => Outline::RoundedRect {
                cx,
                cy,
                hw: hw + d,
                hh: hh + d,
                r: (r + d).max(0.0),
            },
            Outline::Ellipse { cx, cy, a, b } => Outline::Ellipse { cx, cy, a: a + d, b: b + d },
            Outline::Superellipse { cx, cy, a, b, n } => Outline::Superellipse { cx, cy, a: a + d, b: b + d, n },
        }
    }

    /// Half extents (x, y) of the bounding box measured from the origin.
    pub fn half_extents(&self) -> (f64, f64) {
        match *self {
            Outline::RoundedRect { cx, cy, hw, hh, .. }
            | Outline::Ellipse { cx, cy, a: hw, b: hh }
            | Outline::Superellipse { cx, cy, a: hw, b: hh, .. } => (cx.abs() + hw, cy.abs() + hh),
        }
    }

    fn radius_bisect(&self, c: f64, s: f64) -> f64 {
        let (ex, ey) = self.half_extents();
        let mut lo = 0.0;
        let mut hi = 2.0 * (ex * ex + ey * ey).sqrt() + 1.0;
        for _ in 0..64 {
            let mid = 0.5 * (lo + hi);
            if self.implicit(mid * c, mid * s) < 0.0 {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        0.5 * (lo + hi)
    }

    /// Perimeter over an azimuth range (numerical).
    pub fn perimeter(&self, theta0: f64, theta1: f64) -> f64 {
        let n = 512;
        let mut len = 0.0;
        let mut prev = self.point(theta0);
        for i in 1..=n {
            let t = theta0 + (theta1 - theta0) * i as f64 / n as f64;
            let p = self.point(t);
            len += ((p[0] - prev[0]).powi(2) + (p[1] - prev[1]).powi(2)).sqrt();
            prev = p;
        }
        len
    }
}

/// Ray from the origin with direction (c, s), c, s >= 0, against a centred
/// rounded rectangle.
fn rounded_rect_ray(hw: f64, hh: f64, r: f64, c: f64, s: f64) -> f64 {
    let tx = if c > 1e-15 { hw / c } else { f64::INFINITY };
    let ty = if s > 1e-15 { hh / s } else { f64::INFINITY };
    let t = tx.min(ty);
    let (x, y) = (t * c, t * s);
    let (kx, ky) = (hw - r, hh - r);
    if r <= 0.0 || x <= kx || y <= ky {
        return t;
    }
    // Corner arc centred at (kx, ky): |t d - k| = r, take the far root.
    let b = c * kx + s * ky;
    let cc = kx * kx + ky * ky - r * r;
    let disc = (b * b - cc).max(0.0);
    b + disc.sqrt()
}

/// The rim outline of a design.
pub fn rim_outline(d: &WaveguideDesign) -> Outline {
    let a = 0.5 * d.rim.width;
    let b = 0.5 * d.rim.height;
    let cy = d.rim.offset_y;
    match d.rim.shape {
        RimShape::Rectangle => Outline::RoundedRect {
            cx: 0.0,
            cy,
            hw: a,
            hh: b,
            r: d.rim.corner_radius.clamp(0.0, a.min(b)),
        },
        RimShape::Oval => Outline::Ellipse { cx: 0.0, cy, a, b },
        RimShape::Superellipse => Outline::Superellipse { cx: 0.0, cy, a, b, n: d.rim.exponent },
    }
}

/// The faceplate outline: rim grown by the flange margin.
pub fn plate_outline(d: &WaveguideDesign) -> Outline {
    let m = d.faceplate.margin;
    match rim_outline(d) {
        // A plate corner rounder than the rim corner grown by the margin
        // would cut into the mouth: cap it so the flange is >= m wide.
        // Without a flange the plate is the rim itself (no partial band).
        Outline::RoundedRect { cx, cy, hw, hh, r } => Outline::RoundedRect {
            cx,
            cy,
            hw: hw + m,
            hh: hh + m,
            r: if m > 1e-6 { d.faceplate.corner_radius.clamp(0.0, (hw + m).min(hh + m)).min(r + m) } else { r },
        },
        other => other.offset(m),
    }
}

/// Front size (width, height) in mm: the faceplate, or the rolled lip's
/// outer edge (twice the larger half extent, so the horn axis stays centred).
pub fn plate_size(d: &WaveguideDesign) -> (f64, f64) {
    match Lip::new(d) {
        Some(lip) => {
            let (x, top, bottom) = lip.extents();
            (2.0 * x, 2.0 * top.max(bottom))
        }
        None => {
            let (x, y) = plate_outline(d).half_extents();
            (2.0 * x, 2.0 * y)
        }
    }
}

/// Distance from the horn axis down to the front's bottom edge (mm): the
/// faceplate edge, or the lowest point of the rolled lip.
pub fn front_bottom(d: &WaveguideDesign) -> f64 {
    match Lip::new(d) {
        Some(lip) => lip.extents().2,
        None => plate_outline(d).half_extents().1,
    }
}

/// Height where the outer body starts below the front: the flange's ledge,
/// or the join under the rolled lip.
pub fn front_top_z(d: &WaveguideDesign) -> f64 {
    match Lip::new(d) {
        Some(lip) => lip.join_z(),
        None => d.depth - d.faceplate.thickness,
    }
}

/// Distance from the horn axis down to the base floor plane (mm): the
/// front's bottom edge plus `print.base.offset`. The cabinet top.
pub fn base_floor(d: &WaveguideDesign) -> f64 {
    front_bottom(d) + d.print.base.offset
}

/// The solid block of a `BaseKind::Box` mount, seen from the front: its
/// bottom on the floor plane, `print.base.width` wide (0 = the faceplate
/// width) and `print.base.height` tall (0 = up to the faceplate's top edge).
pub fn box_outline(d: &WaveguideDesign) -> Outline {
    let b = &d.print.base;
    let floor = base_floor(d);
    let (pw, ph) = plate_outline(d).half_extents();
    let hw = if b.width > 0.0 { 0.5 * b.width } else { pw };
    let height = if b.height > 0.0 { b.height } else { floor + ph };
    let hh = 0.5 * height;
    Outline::RoundedRect { cx: 0.0, cy: hh - floor, hw, hh, r: b.corner_radius.clamp(0.0, hw.min(hh)) }
}

/// The front step of a `BaseKind::Box` mount, if any: its outline (centred
/// on the box) and the height its back face sits at (`depth - step_depth`).
pub fn box_step(d: &WaveguideDesign) -> Option<(Outline, f64)> {
    use super::design::BaseKind;
    let b = &d.print.base;
    if b.kind != BaseKind::Box || b.step_width <= 0.0 {
        return None;
    }
    let Outline::RoundedRect { cx, cy, hw: bw, hh: bh, .. } = box_outline(d) else { unreachable!() };
    let hw = 0.5 * b.step_width;
    // Height 0: the same overhang above and below as at the sides.
    let hh = if b.step_height > 0.0 { 0.5 * b.step_height } else { bh + hw - bw };
    let r = b.step_corner_radius.clamp(0.0, hw.min(hh));
    Some((Outline::RoundedRect { cx, cy, hw, hh, r }, d.depth - b.step_depth))
}

/// Smallest material under the driver body in a cradle stand's saddle (mm).
pub const STAND_MIN_SADDLE: f64 = 3.0;

/// Horn axis height above the cabinet top for a mount that holds the
/// driver from below (stand, brackets): the base floor, raised when the
/// driver body would otherwise reach the cabinet.
pub fn mount_axis_height(d: &WaveguideDesign) -> f64 {
    use super::design::BaseKind;
    let r = 0.5 * d.print.driver.body_diameter;
    let b = &d.print.base;
    let need = match b.kind {
        BaseKind::Stand => r + b.stand.fit + STAND_MIN_SADDLE,
        BaseKind::Brackets => r + b.bracket.thickness + 4.0,
        _ => 0.0,
    };
    base_floor(d).max(need)
}

/// Baffle front outline (box enclosure), relative to the horn axis.
pub fn baffle_outline(d: &WaveguideDesign) -> Outline {
    let m = &d.mount;
    Outline::RoundedRect {
        cx: 0.0,
        cy: -m.axis_offset_y,
        hw: 0.5 * m.baffle_width,
        hh: 0.5 * m.baffle_height,
        r: m.edge_radius.max(1.0).min(0.5 * m.baffle_width.min(m.baffle_height)),
    }
}

/// Wrap an angle to [0, 2π).
pub fn wrap(theta: f64) -> f64 {
    theta.rem_euclid(2.0 * PI)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounded_rect_axes_and_corner() {
        let o = Outline::RoundedRect { cx: 0.0, cy: 0.0, hw: 100.0, hh: 50.0, r: 10.0 };
        assert!((o.radius(0.0) - 100.0).abs() < 1e-9);
        assert!((o.radius(PI / 2.0) - 50.0).abs() < 1e-9);
        assert!((o.radius(PI) - 100.0).abs() < 1e-9);
        // Corner point lies on the arc.
        let th = (45.0f64).atan2(95.0);
        let p = o.point(th);
        assert!(o.sdf(p[0], p[1]).abs() < 1e-9);
        let p = o.point(0.6);
        assert!(o.sdf(p[0], p[1]).abs() < 1e-9);
    }

    #[test]
    fn offset_rect_bisection_matches_sdf() {
        let o = Outline::RoundedRect { cx: 0.0, cy: -40.0, hw: 130.0, hh: 160.0, r: 12.0 };
        for i in 0..64 {
            let th = i as f64 * 2.0 * PI / 64.0;
            let p = o.point(th);
            assert!(o.sdf(p[0], p[1]).abs() < 1e-7);
        }
    }

    #[test]
    fn ellipse_and_superellipse() {
        let e = Outline::Ellipse { cx: 0.0, cy: 0.0, a: 90.0, b: 60.0 };
        assert!((e.radius(0.0) - 90.0).abs() < 1e-9);
        assert!((e.radius(PI / 2.0) - 60.0).abs() < 1e-9);
        let s = Outline::Superellipse { cx: 0.0, cy: 0.0, a: 90.0, b: 60.0, n: 4.0 };
        let p = s.point(0.7);
        let f = (p[0] / 90.0).abs().powf(4.0) + (p[1] / 60.0).abs().powf(4.0);
        assert!((f - 1.0).abs() < 1e-9);
    }

    #[test]
    fn off_centre_ellipse_and_superellipse() {
        for o in [
            Outline::Ellipse { cx: 0.0, cy: -20.0, a: 130.0, b: 80.0 },
            Outline::Superellipse { cx: 0.0, cy: 25.0, a: 130.0, b: 80.0, n: 3.5 },
            Outline::Superellipse { cx: 0.0, cy: -20.0, a: 130.0, b: 80.0, n: 1.2 },
        ] {
            let (cx, cy, a, b, n) = match o {
                Outline::Ellipse { cx, cy, a, b } => (cx, cy, a, b, 2.0),
                Outline::Superellipse { cx, cy, a, b, n } => (cx, cy, a, b, n),
                _ => unreachable!(),
            };
            for i in 0..72 {
                let p = o.point(i as f64 * 2.0 * PI / 72.0);
                let f = ((p[0] - cx) / a).abs().powf(n) + ((p[1] - cy) / b).abs().powf(n);
                assert!((f - 1.0).abs() < 1e-9, "{o:?} at {i}: {f}");
            }
            assert!((o.radius(0.5 * PI) - (b + cy)).abs() < 1e-9);
            assert!((o.radius(-0.5 * PI) - (b - cy)).abs() < 1e-9);
            assert_eq!(o.half_extents(), (a, b + cy.abs()));
            let g = o.offset(10.0);
            assert_eq!(g.half_extents(), (a + 10.0, b + 10.0 + cy.abs()));
        }
    }
}
