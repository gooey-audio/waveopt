//! Resolved geometry of an ocarina: scaled outlines, cavity volume, hole
//! and voicing placement in 3D. Everything the meshers, the lumped model
//! and the checks need comes from here, so they always agree.

use serde::Serialize;

use super::design::*;
use super::outline::{self, P2};

/// Speed of sound (m/s) at `t` °C.
pub fn speed_of_sound(t_c: f64) -> f64 {
    331.3 * (1.0 + t_c / 273.15).sqrt()
}

/// Centre spacing of neighbouring finger holes (mm).
const FINGER_PITCH: f64 = 20.0;

/// Chord length used for outline arcs (mm).
const ARC_STEP: f64 = 1.0;

#[derive(Debug, Clone, Serialize)]
pub struct HoleGeom {
    /// Centre on the face (mm, scaled).
    pub centre: P2,
    /// +1 front, −1 back.
    pub side: f64,
    /// Acoustic diameter (mm).
    pub diameter: f64,
    /// Diameter to print (mm): acoustic − bias + compensation.
    pub printed_diameter: f64,
    /// Bore length through the wall, less half the chamfer (mm).
    pub length: f64,
    /// Smallest web to another hole or the window on the same face, and
    /// clearance to the inner side wall (mm).
    pub web: f64,
    pub margin: f64,
}

/// The window and the voicing parts around it (mm, scaled frame).
#[derive(Debug, Clone, Serialize)]
pub struct VoicingGeom {
    pub side: f64,
    /// Window, x from x0 to x1, y from the labium edge `y_lab` up to the
    /// windway exit `y_exit`.
    pub x0: f64,
    pub x1: f64,
    pub y_lab: f64,
    pub y_exit: f64,
    /// Acoustic area (mm²) and effective neck length (mm).
    pub area: f64,
    pub neck: f64,
    /// Face plane and the inner wall plane on the window side (signed z).
    pub z_face: f64,
    pub z_inner: f64,
    /// Labium tip height (inner side of the flat) and jet centre (signed z).
    pub z_tip: f64,
    pub z_jet: f64,
    /// Windway duct: z range (signed, low..high), entry at the mouthpiece end.
    pub ww_z0: f64,
    pub ww_z1: f64,
    pub ww_entry: f64,
    /// Mouthpiece block: x, y and z ranges.
    pub mp_x: [f64; 2],
    pub mp_y: [f64; 2],
    pub mp_z: [f64; 2],
    /// Solid block that closes the windway floor inside the cavity.
    pub block_x: [f64; 2],
    pub block_y: [f64; 2],
    pub block_z: [f64; 2],
    /// Labium ramp run along −y from the tip to the face (mm).
    pub ramp: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct OcarinaGeometry {
    pub outer: Vec<P2>,
    pub inner: Vec<P2>,
    pub thickness: f64,
    pub wall: f64,
    /// Cavity volume (mm³), voicing block subtracted.
    pub volume: f64,
    pub holes: Vec<HoleGeom>,
    pub voicing: VoicingGeom,
    /// Longest inner dimension (mm) and its first standing-wave mode (Hz).
    pub inner_length: f64,
    pub f_mode1: f64,
    /// Overall size with the mouthpiece (mm): outline bbox and thickness.
    pub size: [f64; 3],
}

impl OcarinaDesign {
    /// Outer outline corners at the current scale (counter-clockwise).
    pub fn corners(&self) -> Vec<P2> {
        let s = self.body.scale;
        outline::normalized(&self.body.outline.iter().map(|p| [p[0] * s, p[1] * s]).collect::<Vec<_>>())
    }

    pub fn geometry(&self) -> OcarinaGeometry {
        let b = &self.body;
        let s = b.scale;
        let corners = self.corners();
        let (outer, inner) = outline::shell_outlines(&corners, b.corner_radius, b.wall, ARC_STEP);
        let t = b.wall;
        let th = b.thickness;
        let v = &self.voicing;

        // Voicing: window under the inner top wall at the mouthpiece.
        let side = v.window_face.sign();
        let xc = v.x * s;
        let (x0, x1) = (xc - 0.5 * v.windway_width, xc + 0.5 * v.windway_width);
        let tops: Vec<f64> = (0..=8).filter_map(|k| outline::top_at(&inner, x0 + (x1 - x0) * k as f64 / 8.0)).collect();
        let outer_tops: Vec<f64> = (0..=8)
            .filter_map(|k| outline::top_at(&outer, xc - 0.5 * v.mouthpiece_width + v.mouthpiece_width * k as f64 / 8.0))
            .collect();
        let y_exit = tops.iter().copied().fold(f64::INFINITY, f64::min);
        let y_in_top = tops.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        let y_out_low = outer_tops.iter().copied().fold(f64::INFINITY, f64::min);
        let y_out_top = outer_tops.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        let y_lab = y_exit - v.window_length;
        let z_face = side * 0.5 * th;
        let z_inner = side * (0.5 * th - t);
        let z_tip = z_inner + side * v.edge_thickness;
        let z_jet = z_inner + side * (0.5 * v.edge_thickness + v.edge_offset);
        let (ww_a, ww_b) = (z_jet - side * 0.5 * v.windway_height, z_jet + side * 0.5 * v.windway_height);
        let (ww_z0, ww_z1) = (ww_a.min(ww_b), ww_a.max(ww_b));
        let mp_y = [y_out_low - 0.5, y_out_top + v.mouthpiece_length];
        let mp_far = z_face - side * v.mouthpiece_height;
        let mp_z = [z_face.min(mp_far), z_face.max(mp_far)];
        let floor = ww_a - side * t; // windway floor wall
        let block_x = [x0 - t, x1 + t];
        let block_y = [y_exit, y_in_top + t];
        let block_z = [z_face.min(floor), z_face.max(floor)];
        let ramp = (t - v.edge_thickness).max(0.0) / v.labium_angle_deg.to_radians().tan().max(1e-3);
        let area = v.windway_width * v.window_length;
        // Neck: the full wall at the windway side, the tip flat at the labium.
        let neck = 0.5 * (t + v.edge_thickness);

        // Cavity: inner prism less the voicing block where it sits inside.
        let inner_th = (th - 2.0 * t).max(0.0);
        let mut volume = outline::area(&inner) * inner_th;
        let n = 16;
        let mut block_area = 0.0;
        for k in 0..n {
            let x = block_x[0] + (block_x[1] - block_x[0]) * (k as f64 + 0.5) / n as f64;
            if let Some(top) = outline::top_at(&inner, x) {
                block_area += (top - y_exit).max(0.0) * (block_x[1] - block_x[0]) / n as f64;
            }
        }
        volume -= block_area * (block_z[1] - block_z[0]).min(inner_th);

        let m = &self.model;
        let pr = &self.print;
        let holes: Vec<HoleGeom> = self
            .holes
            .iter()
            .map(|h| HoleGeom {
                centre: [h.x * s, h.y * s],
                side: h.face.sign(),
                diameter: h.diameter,
                printed_diameter: h.diameter - m.d_bias + pr.hole_compensation,
                length: (t - 0.5 * pr.chamfer.min(t)).max(0.1),
                web: f64::INFINITY,
                margin: outline::boundary_distance(&inner, [h.x * s, h.y * s]) - 0.5 * h.diameter,
            })
            .collect();
        let mut holes = holes;
        let win_c = [xc, 0.5 * (y_lab + y_exit)];
        let win_r = 0.5 * (v.windway_width.powi(2) + v.window_length.powi(2)).sqrt();
        for i in 0..holes.len() {
            let mut web = f64::INFINITY;
            for j in 0..holes.len() {
                if i != j && holes[i].side == holes[j].side {
                    let d = (holes[i].centre[0] - holes[j].centre[0]).hypot(holes[i].centre[1] - holes[j].centre[1]);
                    web = web.min(d - 0.5 * (holes[i].diameter + holes[j].diameter));
                }
            }
            if holes[i].side == side {
                let d = (holes[i].centre[0] - win_c[0]).hypot(holes[i].centre[1] - win_c[1]);
                web = web.min(d - 0.5 * holes[i].diameter - win_r);
            }
            holes[i].web = web;
        }

        let mut inner_length: f64 = 0.0;
        for a in &inner {
            for c in &inner {
                inner_length = inner_length.max((a[0] - c[0]).hypot(a[1] - c[1]));
            }
        }
        let cs = speed_of_sound(self.tuning.temperature_c) * 1000.0;
        let (lo, hi) = outline::bbox(&outer);
        OcarinaGeometry {
            outer,
            inner,
            thickness: th,
            wall: t,
            volume: volume.max(0.0),
            holes,
            voicing: VoicingGeom {
                side,
                x0,
                x1,
                y_lab,
                y_exit,
                area,
                neck,
                z_face,
                z_inner,
                z_tip,
                z_jet,
                ww_z0,
                ww_z1,
                ww_entry: mp_y[1],
                mp_x: [xc - 0.5 * v.mouthpiece_width, xc + 0.5 * v.mouthpiece_width],
                mp_y,
                mp_z,
                block_x,
                block_y,
                block_z,
                ramp,
            },
            inner_length,
            f_mode1: if inner_length > 0.0 { cs / (2.0 * inner_length) } else { f64::INFINITY },
            size: [hi[0] - lo[0], mp_y[1].max(hi[1]) - lo[1], th],
        }
    }

    /// Spread `n` finger holes over the front face (two rows below the
    /// window) with `thumbs` of them (at most 2) on the back, in opening
    /// order: the lower row right to left, then the upper row, then the
    /// thumbs. Diameters are kept where a hole already exists.
    pub fn layout_holes(&mut self, n: usize, thumbs: usize) {
        let g = self.geometry();
        let s = self.body.scale;
        let n_back = thumbs.min(2).min(n);
        let n_front = n - n_back;
        let margin = 0.5 * self.tuning.d_max.min(9.0) + 2.0;
        let (lo, _) = outline::bbox(&g.inner);
        let y_top = g.voicing.y_lab - 12.0;
        let rows: Vec<usize> = if n_front <= 3 { vec![n_front] } else { vec![n_front / 2, n_front - n_front / 2] };
        let span = (y_top - lo[1] - 2.0 * margin).max(1.0);
        let row_y: Vec<f64> = match rows.len() {
            1 => vec![lo[1] + margin + 0.5 * span],
            _ => vec![lo[1] + margin + 0.3 * span, lo[1] + margin + 0.8 * span],
        };
        let mut pts: Vec<(P2, Face, String)> = Vec::new();
        for (r, (&count, &y)) in rows.iter().zip(&row_y).enumerate() {
            let (xl, xr) = row_extent(&g.inner, y, margin);
            // Finger pitch about 20 mm, centred in the row.
            let pitch = if count > 1 { ((xr - xl) / (count - 1) as f64).min(FINGER_PITCH) } else { 0.0 };
            let xm = 0.5 * (xl + xr);
            for k in 0..count {
                let x = xm + pitch * (0.5 * (count - 1) as f64 - k as f64);
                let hand = if rows.len() == 1 || r == 1 { "L" } else { "R" };
                let label = if rows.len() == 1 { format!("F{}", k + 1) } else { format!("{hand}{}", count - k) };
                pts.push(([x, y], Face::Front, label));
            }
        }
        let yb = lo[1] + margin + 0.6 * span;
        let (xl, xr) = row_extent(&g.inner, yb, margin);
        for k in 0..n_back {
            let x = if n_back == 1 { 0.5 * (xl + xr) } else { xl + (xr - xl) * (0.3 + 0.4 * k as f64) };
            pts.push(([x, yb], Face::Back, if k == 0 { "LT".into() } else { "RT".into() }));
        }
        let old = std::mem::take(&mut self.holes);
        self.holes = pts
            .into_iter()
            .enumerate()
            .map(|(i, (p, face, finger))| Hole {
                x: p[0] / s,
                y: p[1] / s,
                diameter: old.get(i).map_or(0.5 * (self.tuning.d_min + self.tuning.d_max.min(8.0)), |h| h.diameter),
                face,
                finger,
            })
            .collect();
    }
}

/// Usable x range for holes centred at height y: the inner outline's
/// span over y ± margin, shrunk by `margin`.
fn row_extent(inner: &[P2], y: f64, margin: f64) -> (f64, f64) {
    let spans = [-1.0, -0.5, 0.0, 0.5, 1.0].map(|k| span_at(inner, y + k * margin, margin));
    let l = spans.iter().map(|s| s.0).fold(f64::NEG_INFINITY, f64::max);
    let r = spans.iter().map(|s| s.1).fold(f64::INFINITY, f64::min);
    if l < r {
        (l, r)
    } else {
        let m = 0.5 * (l + r);
        (m, m)
    }
}

fn span_at(inner: &[P2], y: f64, margin: f64) -> (f64, f64) {
    let n = inner.len();
    let mut xs: Vec<f64> = Vec::new();
    for i in 0..n {
        let (a, b) = (inner[i], inner[(i + 1) % n]);
        if (a[1] <= y && y < b[1]) || (b[1] <= y && y < a[1]) {
            xs.push(a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]));
        }
    }
    if xs.len() < 2 {
        let (lo, hi) = outline::bbox(inner);
        return (lo[0] + margin, hi[0] - margin);
    }
    let l = xs.iter().copied().fold(f64::INFINITY, f64::min) + margin;
    let r = xs.iter().copied().fold(f64::NEG_INFINITY, f64::max) - margin;
    if l < r {
        (l, r)
    } else {
        let m = 0.5 * (l + r);
        (m, m)
    }
}
