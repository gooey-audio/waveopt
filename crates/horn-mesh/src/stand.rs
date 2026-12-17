//! Separate mounting parts for a waveguide on a cabinet top: the printed
//! cradle stand (`BaseKind::Stand`). Built in the body frame (throat at
//! z = 0, +y up), floor on the cabinet top at `y = -mount_axis_height`.

use std::f64::consts::PI;

use horn_geometry::waveguide::design::{BaseKind, WaveguideDesign};
use horn_geometry::waveguide::shapes::{base_floor, front_top_z, mount_axis_height};
use serde::{Deserialize, Serialize};

use crate::waveguide_mesh::{heightfield, underside_grid, SolidMesh};

/// A part printed separately from the horn body: the union of `solids`
/// minus `cuts`. Exporters rotate it +90° about x and lift it by
/// `-floor_y`, so the floor (`y = floor_y`) lands on the bed at z = 0.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Part {
    pub name: String,
    pub solids: Vec<SolidMesh>,
    pub cuts: Vec<SolidMesh>,
    pub floor_y: f64,
    pub notes: Vec<String>,
}

/// Thinnest pad under the horn before it is reported (mm).
const MIN_PAD: f64 = 2.0;

/// Width of the cheek beside the saddle, at the saddle lip height (mm).
const CHEEK: f64 = 6.0;

/// The cradle stand: a saddle under the driver body with screw feet either
/// side, plus an arm whose pad follows the horn's underside.
pub fn stand_part(d: &WaveguideDesign) -> Option<Part> {
    if d.print.base.kind != BaseKind::Stand {
        return None;
    }
    let st = &d.print.base.stand;
    let drv = &d.print.driver;
    let h_axis = mount_axis_height(d);
    let floor = -h_axis;
    let zb = -d.rear_thickness();
    let rf = 0.5 * drv.body_diameter + st.fit;
    let wrap = st.wrap_deg.to_radians();
    let mut notes = Vec::new();

    // Cradle: one profile across x, extruded along the driver body.
    let x_saddle = rf * wrap.sin();
    let y_lip = -rf * wrap.cos();
    let foot_top = (floor + st.foot_thickness).min(y_lip);
    let x_cheek = x_saddle + CHEEK;
    let feet = st.foot_width > 0.5;
    let x_out = if feet { x_cheek + 1.0 + st.foot_width } else { x_cheek };
    let mut prof: Vec<(f64, f64)> = Vec::new();
    let n_arc = ((2.0 * wrap / 2f64.to_radians()).ceil() as usize).max(8);
    for k in 0..=n_arc {
        let phi = -wrap + 2.0 * wrap * k as f64 / n_arc as f64;
        prof.push((rf * phi.sin(), -rf * phi.cos()));
    }
    let mut right = vec![(x_cheek, y_lip)];
    if feet {
        right.push((x_cheek + 1.0, foot_top));
        right.push((x_out, foot_top));
    }
    let mut xs_h: Vec<(f64, f64)> = right.iter().rev().map(|&(x, y)| (-x, y)).collect();
    xs_h.extend(prof);
    xs_h.extend(right);
    let body_len = drv.body_length;
    let len = if st.cradle_length > 0.0 { st.cradle_length } else { (0.6 * body_len).max(20.0) }.min(body_len.max(20.0));
    // The driver face sits `spacer` behind the rear face (a brace between them).
    let z_face = zb - drv.spacer.max(0.0);
    let zc = z_face - 0.5 * body_len;
    let z1 = (zc + 0.5 * len).min(z_face - 0.5);
    let z0 = z1 - len;
    let xs: Vec<f64> = xs_h.iter().map(|p| p.0).collect();
    let hs: Vec<Vec<f64>> = xs_h.iter().map(|p| vec![p.1, p.1]).collect();
    let mut solids = vec![heightfield(&xs, &[z0, z1], &hs, floor)];

    // Arm and pad under the horn.
    if st.arm && drv.spacer > 0.0 {
        notes.push(format!(
            "The arm runs under the {:.1} mm spacer between driver and horn. A brace standing on the cabinet there needs a notch for it, or turn the arm off.",
            drv.spacer
        ));
    }
    if st.arm {
        let zl = front_top_z(d);
        let z_pe = if st.pad_reach > 0.0 { zb + st.pad_reach } else { zl - 2.0 }.clamp(zb + 2.0, d.depth - 1.0);
        let z_ps = (z_pe - st.pad_length).max(zb + 1.0);
        let za = z1 - 2.0;
        let half = 0.5 * st.arm_width;
        let n_x = ((st.arm_width / 2.0).ceil() as usize).max(2);
        let xs: Vec<f64> = (0..=n_x).map(|i| -half + st.arm_width * i as f64 / n_x as f64).collect();
        let mut zs: Vec<f64> = Vec::new();
        let n_beam = (((z_ps - za) / 2.0).ceil() as usize).max(2);
        for j in 0..n_beam {
            zs.push(za + (z_ps - za) * j as f64 / n_beam as f64);
        }
        let n_pad = (((z_pe - z_ps) / 1.0).ceil() as usize).max(2);
        for j in 0..=n_pad {
            zs.push(z_ps + (z_pe - z_ps) * j as f64 / n_pad as f64);
        }
        let under = underside_grid(d, &xs, &zs);
        let beam = floor + st.arm_thickness;
        let mut thinnest = f64::INFINITY;
        let hs: Vec<Vec<f64>> = xs
            .iter()
            .enumerate()
            .map(|(i, &x)| {
                zs.iter()
                    .enumerate()
                    .map(|(j, &z)| {
                        let under_horn = under[i][j].map(|y| y - st.fit);
                        let top = if z < zb {
                            // Under the driver body: stay below the saddle.
                            let saddle = if x.abs() < rf { -(rf * rf - x * x).sqrt() } else { f64::INFINITY };
                            beam.min(saddle - 0.5)
                        } else if z >= z_ps - 1e-9 {
                            under_horn.unwrap_or(beam)
                        } else {
                            under_horn.map_or(beam, |u| beam.min(u))
                        };
                        if z >= z_ps - 1e-9 {
                            thinnest = thinnest.min(top - floor);
                        }
                        top.max(floor + 0.5)
                    })
                    .collect()
            })
            .collect();
        if thinnest < MIN_PAD {
            notes.push(format!(
                "The stand's pad is only {:.1} mm thick under the horn. Raise Base below plate, or move the pad with Pad reach.",
                thinnest.max(0.0)
            ));
        }
        solids.push(heightfield(&xs, &zs, &hs, floor));
    }

    // Countersunk screw holes through the feet.
    let mut cuts = Vec::new();
    if feet && st.screw_count > 0 {
        let xf = x_cheek + 1.0 + 0.5 * st.foot_width;
        let zs: Vec<f64> = if st.screw_count >= 4 { vec![z0 + 0.25 * len, z0 + 0.75 * len] } else { vec![0.5 * (z0 + z1)] };
        let r = 0.5 * st.screw_diameter;
        let head = st.screw_diameter; // 90° countersink to twice the shank
        for &z in &zs {
            for x in [-xf, xf] {
                cuts.push(frustum_y(x, z, r, r, floor - 1.0, foot_top + 1.0, 24));
                let sink = (foot_top - head + r).max(floor + 1.0);
                cuts.push(frustum_y(x, z, r, head + 1.0, sink, foot_top + 1.0, 24));
            }
        }
    }
    if h_axis > base_floor(d) + 0.05 {
        notes.push(format!("The stand holds the horn axis {h_axis:.0} mm above the cabinet to clear the driver body."));
    }
    Some(Part { name: "stand".into(), solids, cuts, floor_y: floor, notes })
}

/// Closed vertical frustum (an n-gon prism when `r0 == r1`) centred on
/// (x, z), radius `r0` at `y0` to `r1` at `y1`.
pub(crate) fn frustum_y(x: f64, z: f64, r0: f64, r1: f64, y0: f64, y1: f64, n: usize) -> SolidMesh {
    let mut vertices = Vec::with_capacity(2 * n + 2);
    for (r, y) in [(r0, y0), (r1, y1)] {
        for k in 0..n {
            let t = 2.0 * PI * k as f64 / n as f64;
            vertices.push([x + r * t.cos(), y, z + r * t.sin()]);
        }
    }
    vertices.push([x, y0, z]);
    vertices.push([x, y1, z]);
    let (cb, ct) = ((2 * n) as u32, (2 * n + 1) as u32);
    let mut triangles = Vec::with_capacity(4 * n);
    for k in 0..n {
        let (a, b) = (k as u32, ((k + 1) % n) as u32);
        let (c, e) = (a + n as u32, b + n as u32);
        // Outward: azimuth runs from +x towards +z, which is clockwise seen
        // from +y.
        triangles.push([a, c, e]);
        triangles.push([a, e, b]);
        triangles.push([cb, a, b]);
        triangles.push([ct, e, c]);
    }
    SolidMesh { vertices, triangles }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::loft::LoftMesh;
    use crate::quality::edge_report;
    use horn_geometry::waveguide::presets;
    use horn_geometry::waveguide::shapes::STAND_MIN_SADDLE;

    fn closed(m: &SolidMesh) -> (bool, f64) {
        let lm = LoftMesh { vertices: m.vertices.clone(), triangles: m.triangles.clone(), tags: vec![0; m.triangles.len()] };
        (edge_report(&lm.vertices, &lm.triangles, None).is_closed(), lm.signed_volume())
    }

    #[test]
    fn frustum_is_closed_and_outward() {
        let (ok, v) = closed(&frustum_y(1.0, 2.0, 3.0, 5.0, -1.0, 4.0, 24));
        assert!(ok);
        let exact = PI * 5.0 / 3.0 * (9.0 + 15.0 + 25.0);
        assert!((v - exact).abs() < 0.03 * exact, "{v} vs {exact}");
    }

    #[test]
    fn stand_parts_are_closed_and_clear_the_horn() {
        for d in presets::all() {
            let mut d = d.clone();
            d.print.base.kind = BaseKind::Stand;
            for (offset, body) in [(0.0, 110.0), (10.0, 80.0), (0.0, 260.0)] {
                d.print.base.offset = offset;
                d.print.driver.body_diameter = body;
                assert!(d.validate().is_ok(), "{}: {:?}", d.name, d.validate());
                let p = stand_part(&d).unwrap();
                let h = mount_axis_height(&d);
                assert!(h >= base_floor(&d) - 1e-9);
                assert!((p.floor_y + h).abs() < 1e-9);
                assert_eq!(p.solids.len(), 2);
                assert_eq!(p.cuts.len(), 4);
                for s in p.solids.iter().chain(&p.cuts) {
                    let (ok, v) = closed(s);
                    assert!(ok && v > 0.0, "{}: closed {ok} volume {v}", d.name);
                }
                // The saddle keeps material under the driver and never
                // enters the driver body's cylinder.
                let rf = 0.5 * body + d.print.base.stand.fit;
                let cradle = &p.solids[0];
                for v in &cradle.vertices {
                    assert!(v[0] * v[0] + v[1] * v[1] >= rf * rf - 1e-6, "{}: cradle vertex {v:?} inside the driver", d.name);
                    assert!(v[2] < -d.rear_thickness(), "{}: cradle reaches the horn {v:?}", d.name);
                }
                assert!(-rf - p.floor_y >= STAND_MIN_SADDLE - 1e-9, "{}: saddle too thin", d.name);
                // The pad stays under the horn body (checked against a finer sampling).
                let arm = &p.solids[1];
                let zb = -d.rear_thickness();
                let tops: Vec<[f64; 3]> = arm.vertices.iter().copied().filter(|v| v[1] > p.floor_y + 1e-9 && v[2] > zb + 0.5).collect();
                assert!(!tops.is_empty());
                for v in tops.iter().step_by(37) {
                    if let Some(u) = underside_grid(&d, &[v[0]], &[v[2]])[0][0] {
                        assert!(v[1] <= u + 1e-6 || v[1] <= p.floor_y + 0.5 + 1e-9, "{}: pad {v:?} above the horn underside {u}", d.name);
                    }
                }
            }
        }
    }

    #[test]
    fn saddle_follows_the_driver_behind_a_spacer() {
        // A brace between the driver and the horn moves the driver back; the
        // saddle stays centred under its body and clear of the brace.
        let mut d = presets::all().into_iter().next().unwrap();
        d.print.base.kind = BaseKind::Stand;
        d.print.base.stand.arm = false;
        d.print.driver.body_length = 70.0;
        let span = |d: &WaveguideDesign| {
            let p = stand_part(d).unwrap();
            let zs = p.solids[0].vertices.iter().map(|v| v[2]);
            (zs.clone().fold(f64::INFINITY, f64::min), zs.fold(f64::NEG_INFINITY, f64::max))
        };
        let (a0, a1) = span(&d);
        d.print.driver.spacer = 14.7;
        assert!(d.validate().is_ok(), "{:?}", d.validate());
        let (b0, b1) = span(&d);
        assert!((a0 - 14.7 - b0).abs() < 1e-9 && (a1 - 14.7 - b1).abs() < 1e-9);
        assert!(b1 < -d.rear_thickness() - 14.7);
        d.print.driver.spacer = 61.0;
        assert!(d.validate().is_err());
    }

    #[test]
    fn stand_axis_rises_for_a_large_driver() {
        let mut d = presets::all().into_iter().next().unwrap();
        d.print.base.kind = BaseKind::Stand;
        d.print.driver.body_diameter = 2.0 * base_floor(&d) + 40.0;
        let h = mount_axis_height(&d);
        assert!((h - (0.5 * d.print.driver.body_diameter + d.print.base.stand.fit + STAND_MIN_SADDLE)).abs() < 1e-9);
        assert!(stand_part(&d).unwrap().notes.iter().any(|n| n.contains("clear the driver")));
    }
}
