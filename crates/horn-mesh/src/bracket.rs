//! Bent steel L-brackets (`BaseKind::Brackets`): a pair sandwiched between
//! the driver flange and the horn's rear face, held by the driver bolts,
//! with feet bent rearward under the driver and screwed to the cabinet top.
//! Output is a flat pattern (SVG + DXF) per bracket plus preview solids in
//! the body frame (throat at z = 0, +y up).

use std::f64::consts::PI;
use std::fmt::Write as _;

use horn_geometry::waveguide::design::{BaseKind, WaveguideDesign};
use horn_geometry::waveguide::shapes::{base_floor, mount_axis_height};
use serde::{Deserialize, Serialize};

use crate::waveguide_mesh::{heightfield, SolidMesh};

/// K-factor for the bend allowance of mild steel bent in a press brake.
pub const K_FACTOR: f64 = 0.44;

/// One bracket's flat pattern: a `width` × `length` rectangle, `v` measured
/// from the top edge of the upright leg down to the end of the foot, `u`
/// from the left edge as seen from the horn side.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FlatPattern {
    pub name: String,
    pub width: f64,
    pub length: f64,
    /// (u, v, diameter).
    pub holes: Vec<[f64; 3]>,
    /// Bend centre line (v), and the start and end of the bend zone.
    pub bend: f64,
    pub bend_zone: [f64; 2],
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BracketReport {
    pub thickness_mm: f64,
    pub inside_radius_mm: f64,
    pub k_factor: f64,
    pub bend_allowance_mm: f64,
    /// Horn axis above the cabinet top.
    pub axis_height_mm: f64,
    /// Outside height of the upright leg, cabinet to top edge.
    pub leg_height_mm: f64,
    pub foot_length_mm: f64,
    pub patterns: Vec<FlatPattern>,
    pub notes: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Brackets {
    pub svg: String,
    pub dxf: String,
    /// Bent brackets in the body frame, for the preview only.
    pub preview: Vec<SolidMesh>,
    pub report: BracketReport,
}

pub fn brackets(d: &WaveguideDesign) -> Option<Brackets> {
    if d.print.base.kind != BaseKind::Brackets || d.is_dome() {
        return None;
    }
    let b = &d.print.base.bracket;
    let drv = &d.print.driver;
    if drv.bolt_count == 0 {
        return None;
    }
    let t = b.thickness;
    let ri = if b.bend_radius > 0.0 { b.bend_radius } else { t };
    let margin = if b.edge_margin > 0.0 { b.edge_margin } else { 1.5 * b.bolt_clearance };
    let h_axis = mount_axis_height(d);
    let floor = -h_axis;
    let zb = -d.rear_thickness();
    let x_min = d.throat_radius() + 1.5;
    let mut notes = Vec::new();

    let bolts: Vec<(f64, f64, f64)> = (0..drv.bolt_count)
        .map(|k| {
            let a = drv.angle_deg + 360.0 * k as f64 / drv.bolt_count as f64;
            let (s, c) = a.to_radians().sin_cos();
            (a, 0.5 * drv.bolt_circle * c, 0.5 * drv.bolt_circle * s)
        })
        .collect();
    let reach = x_min + 0.5 * b.bolt_clearance + 1.0;
    for &(a, x, _) in &bolts {
        if x.abs() < reach {
            notes.push(format!("The bolt at {:.0}° sits too close to the throat for either bracket; it fastens the driver only.", a.rem_euclid(360.0)));
        }
    }
    let ba = 0.5 * PI * (ri + K_FACTOR * t);
    let foot_flat = b.foot_length - (ri + t);
    let mut patterns = Vec::new();
    let mut preview = Vec::new();
    let mut leg_height: f64 = 0.0;
    for (name, sign) in [("left", -1.0), ("right", 1.0)] {
        let mine: Vec<(f64, f64)> = bolts.iter().filter(|&&(_, x, _)| sign * x >= reach).map(|&(_, x, y)| (sign * x, y)).collect();
        if mine.is_empty() {
            notes.push(format!("No driver bolt reaches the {name} bracket; it is left out."));
            continue;
        }
        let x_in = mine.iter().map(|p| p.0).fold(f64::INFINITY, f64::min) - margin;
        let x_in = x_in.max(x_min);
        // At least MIN_WIDTH wide, grown outward, so the upright does not twist.
        let x_out = (mine.iter().map(|p| p.0).fold(f64::NEG_INFINITY, f64::max) + margin).max(x_in + MIN_WIDTH);
        let y_top = mine.iter().map(|p| p.1).fold(f64::NEG_INFINITY, f64::max) + margin;
        let lv = y_top - floor;
        leg_height = leg_height.max(lv);
        let leg_flat = lv - (ri + t);
        let width = x_out - x_in;
        let length = leg_flat + ba + foot_flat;
        // Seen from the horn side: +x to the right.
        let (x_left, x_right) = if sign > 0.0 { (x_in, x_out) } else { (-x_out, -x_in) };
        let mut holes: Vec<[f64; 3]> = mine.iter().map(|&(x, y)| [sign * x - x_left, y_top - y, b.bolt_clearance]).collect();
        // Foot screws in a row down the middle of the foot, clear of the bend.
        let d_hole = b.foot_hole_diameter;
        let edge = (ri + t) + d_hole; // from the outside of the bend
        let span = b.foot_length - edge - d_hole;
        let mut n_foot = b.foot_holes;
        while n_foot > 1 && span < (n_foot - 1) as f64 * (d_hole + 4.0) {
            n_foot -= 1;
        }
        if span < 0.0 {
            n_foot = 0;
        }
        if n_foot < b.foot_holes {
            notes.push(format!("The {name} foot is {:.0} mm long: {n_foot} of {} screw holes fit.", b.foot_length, b.foot_holes));
        }
        // v of a point on the foot `a` mm from the outside of the bend.
        let v_at = |a: f64| leg_flat + ba + (a - (ri + t));
        for k in 0..n_foot {
            let a = if n_foot == 1 { edge + 0.5 * span } else { edge + span * k as f64 / (n_foot - 1) as f64 };
            holes.push([0.5 * width, v_at(a), d_hole]);
        }
        patterns.push(FlatPattern {
            name: name.into(),
            width,
            length,
            holes,
            bend: leg_flat + 0.5 * ba,
            bend_zone: [leg_flat, leg_flat + ba],
        });
        // Preview: the upright against the rear face and the foot behind it.
        let xs = [x_left, x_right];
        preview.push(heightfield(&xs, &[zb - t, zb], &[vec![y_top, y_top], vec![y_top, y_top]], floor));
        let ft = floor + t;
        preview.push(heightfield(&xs, &[zb - b.foot_length, zb - t], &[vec![ft, ft], vec![ft, ft]], floor));
    }
    if patterns.is_empty() {
        return None;
    }
    notes.push(format!(
        "The brackets sit between the driver and the horn: use driver bolts {t:.1} mm longer than usual (the threaded inserts are {:.0} mm deep).",
        drv.hole_depth
    ));
    if h_axis > base_floor(d) + 0.05 {
        notes.push(format!("The brackets hold the horn axis {h_axis:.0} mm above the cabinet so the driver body clears the feet and screw heads."));
    }
    let report = BracketReport {
        thickness_mm: t,
        inside_radius_mm: ri,
        k_factor: K_FACTOR,
        bend_allowance_mm: ba,
        axis_height_mm: h_axis,
        leg_height_mm: leg_height,
        foot_length_mm: b.foot_length,
        patterns,
        notes,
    };
    Some(Brackets { svg: to_svg(&report, &d.name), dxf: to_dxf(&report), preview, report })
}

/// Narrowest bracket upright (mm).
const MIN_WIDTH: f64 = 30.0;
const GAP: f64 = 45.0;
const PAD: f64 = 12.0;

/// Both flat patterns side by side at 1:1 (mm), cut lines solid, the bend
/// dashed, with sizes and hole positions.
pub fn to_svg(r: &BracketReport, title: &str) -> String {
    let total_w: f64 = (r.patterns.iter().map(|p| p.width).sum::<f64>() + GAP * r.patterns.len() as f64 + 2.0 * PAD).max(200.0);
    let max_l = r.patterns.iter().map(|p| p.length).fold(0.0, f64::max);
    let header = 32.0;
    let total_h = max_l + header + 2.0 * PAD + 14.0;
    let mut s = String::new();
    let _ = writeln!(
        s,
        r#"<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2}mm" height="{h:.2}mm" viewBox="0 0 {w:.2} {h:.2}" font-family="Helvetica, Arial, sans-serif">"#,
        w = total_w,
        h = total_h
    );
    let _ = writeln!(s, r##"<rect width="100%" height="100%" fill="#fff"/>"##);
    let _ = writeln!(s, r#"<text x="{PAD}" y="{:.2}" font-size="4.2" font-weight="bold">{}</text>"#, PAD + 2.0, xml(title));
    let _ = writeln!(s, r#"<text x="{PAD}" y="{:.2}" font-size="3.4">Steel bracket flat patterns, 1:1, mm. Viewed from the horn side; print at 100%.</text>"#, PAD + 8.0);
    let _ = writeln!(
        s,
        r#"<text x="{PAD}" y="{:.2}" font-size="3">{:.1} mm sheet · bend 90° away from the horn at the dashed line · inside radius {:.1} mm</text>"#,
        PAD + 13.0,
        r.thickness_mm,
        r.inside_radius_mm
    );
    let _ = writeln!(
        s,
        r#"<text x="{PAD}" y="{:.2}" font-size="3">K {:.2} · bend allowance {:.2} mm · upright {:.1} mm tall outside · horn axis {:.1} mm above the cabinet</text>"#,
        PAD + 17.5,
        r.k_factor,
        r.bend_allowance_mm,
        r.leg_height_mm,
        r.axis_height_mm
    );
    let mut x0 = PAD;
    let y0 = PAD + header;
    for p in &r.patterns {
        let _ = writeln!(s, r##"<g transform="translate({x0:.3} {y0:.3})" fill="none" stroke="#000" stroke-width="0.25">"##);
        let _ = writeln!(s, r#"<rect x="0" y="0" width="{:.3}" height="{:.3}"/>"#, p.width, p.length);
        for h in &p.holes {
            let _ = writeln!(s, r#"<circle cx="{:.3}" cy="{:.3}" r="{:.3}"/>"#, h[0], h[1], 0.5 * h[2]);
            let _ = writeln!(s, r#"<path d="M{:.3} {:.3}h2M{:.3} {:.3}v2" stroke-width="0.1" transform="translate(-1 -1)"/>"#, h[0], h[1] + 1.0, h[0] + 1.0, h[1]);
        }
        let _ = writeln!(s, r##"<line x1="0" y1="{b:.3}" x2="{w:.3}" y2="{b:.3}" stroke="#c0392b" stroke-dasharray="2 1"/>"##, b = p.bend, w = p.width);
        for z in p.bend_zone {
            let _ = writeln!(s, r##"<line x1="0" y1="{z:.3}" x2="{w:.3}" y2="{z:.3}" stroke="#c0392b" stroke-width="0.1" stroke-dasharray="0.6 0.6"/>"##, w = p.width);
        }
        let _ = writeln!(s, "</g>");
        let _ = writeln!(s, r##"<g transform="translate({x0:.3} {y0:.3})" font-size="2.6" fill="#000">"##);
        let _ = writeln!(s, r#"<text x="0" y="-2">{} · make 1 · {:.1} × {:.1}</text>"#, xml(&p.name), p.width, p.length);
        for h in &p.holes {
            let _ = writeln!(s, r#"<text x="{:.3}" y="{:.3}" font-size="2.2">Ø{:.1} at {:.1}, {:.1}</text>"#, p.width + 2.0, h[1] + 0.8, h[2], h[0], h[1]);
        }
        let _ = writeln!(s, r##"<text x="{:.3}" y="{:.3}" font-size="2.2" fill="#c0392b">bend line at {:.1}</text>"##, p.width + 2.0, p.bend + 0.8, p.bend);
        let _ = writeln!(s, "</g>");
        x0 += p.width + GAP;
    }
    let _ = writeln!(s, "</svg>");
    s
}

fn xml(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

/// Minimal ASCII DXF (R12 entities, mm): CUT outlines and holes, BEND
/// centre lines, NOTES labels. +y is up, so v runs downward.
pub fn to_dxf(r: &BracketReport) -> String {
    let mut s = String::new();
    s.push_str("0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n");
    let line = |s: &mut String, layer: &str, a: (f64, f64), b: (f64, f64)| {
        let _ = write!(s, "0\nLINE\n8\n{layer}\n10\n{:.4}\n20\n{:.4}\n30\n0.0\n11\n{:.4}\n21\n{:.4}\n31\n0.0\n", a.0, a.1, b.0, b.1);
    };
    let mut x0 = 0.0;
    for p in &r.patterns {
        let (w, l) = (p.width, p.length);
        let c = [(0.0, 0.0), (w, 0.0), (w, -l), (0.0, -l)];
        for k in 0..4 {
            line(&mut s, "CUT", (x0 + c[k].0, c[k].1), (x0 + c[(k + 1) % 4].0, c[(k + 1) % 4].1));
        }
        for h in &p.holes {
            let _ = write!(s, "0\nCIRCLE\n8\nCUT\n10\n{:.4}\n20\n{:.4}\n30\n0.0\n40\n{:.4}\n", x0 + h[0], -h[1], 0.5 * h[2]);
        }
        line(&mut s, "BEND", (x0, -p.bend), (x0 + w, -p.bend));
        let _ = write!(s, "0\nTEXT\n8\nNOTES\n10\n{:.4}\n20\n{:.4}\n30\n0.0\n40\n2.5\n1\n{} {:.1} mm, bend 90 deg R{:.1}\n", x0, 3.0, p.name, r.thickness_mm, r.inside_radius_mm);
        x0 += w + GAP;
    }
    s.push_str("0\nENDSEC\n0\nEOF\n");
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::waveguide::presets;

    fn design() -> WaveguideDesign {
        let mut d = presets::all().into_iter().find(|d| !d.is_dome()).unwrap();
        d.print.base.kind = BaseKind::Brackets;
        d.print.driver.bolt_count = 4;
        d.print.driver.bolt_circle = 76.2;
        d.print.driver.angle_deg = 45.0;
        d
    }

    #[test]
    fn flat_patterns_match_the_bolt_circle() {
        let d = design();
        assert!(d.validate().is_ok(), "{:?}", d.validate());
        let br = brackets(&d).unwrap();
        let r = &br.report;
        assert_eq!(r.patterns.len(), 2);
        let b = &d.print.base.bracket;
        let ri = b.thickness;
        let ba = 0.5 * PI * (ri + K_FACTOR * b.thickness);
        assert!((r.bend_allowance_mm - ba).abs() < 1e-9);
        let rc = 0.5 * 76.2;
        let h = mount_axis_height(&d);
        for p in &r.patterns {
            // Developed length: both flats plus the bend allowance.
            let flats = (r.leg_height_mm - (ri + b.thickness)) + (b.foot_length - (ri + b.thickness));
            assert!((p.length - (flats + ba)).abs() < 1e-9, "{} vs {}", p.length, flats + ba);
            let bolts: Vec<&[f64; 3]> = p.holes.iter().filter(|h| (h[2] - b.bolt_clearance).abs() < 1e-9).collect();
            assert_eq!(bolts.len(), 2);
            // The two bolts are a chord of the bolt circle, 90° apart.
            let (a, c) = (bolts[0], bolts[1]);
            let chord = ((a[0] - c[0]).powi(2) + (a[1] - c[1]).powi(2)).sqrt();
            assert!((chord - rc * 2f64.sqrt()).abs() < 1e-6, "{chord}");
            // The upper bolt sits (axis height + bolt y) above the cabinet.
            let top = bolts.iter().map(|h| h[1]).fold(f64::INFINITY, f64::min);
            assert!((r.leg_height_mm - top - (h + rc * 0.5f64.sqrt())).abs() < 1e-6);
            assert!(p.holes.iter().all(|h| h[0] - 0.5 * h[2] > 0.0 && h[0] + 0.5 * h[2] < p.width && h[1] > 0.0 && h[1] < p.length));
        }
        assert_eq!(br.preview.len(), 4);
        assert!(br.svg.starts_with("<svg") && br.svg.trim_end().ends_with("</svg>"));
        assert_eq!(br.svg.matches("<circle").count(), r.patterns.iter().map(|p| p.holes.len()).sum::<usize>());
        assert!(br.dxf.starts_with("0\nSECTION") && br.dxf.ends_with("0\nEOF\n"));
        assert_eq!(br.dxf.matches("\nCIRCLE\n").count(), 8);
        // Group codes and values alternate: an even number of lines.
        assert_eq!(br.dxf.lines().count() % 2, 0);
    }

    #[test]
    fn a_top_bolt_is_left_to_the_driver() {
        let mut d = design();
        d.print.driver.bolt_count = 3;
        d.print.driver.bolt_circle = 57.0;
        d.print.driver.angle_deg = 90.0;
        let br = brackets(&d).unwrap();
        assert_eq!(br.report.patterns.len(), 2);
        assert!(br.report.notes.iter().any(|n| n.contains("90°")));
    }
}
