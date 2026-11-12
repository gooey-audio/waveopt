//! Preview mesh of a loudspeaker cabinet: a rounded box with the driver
//! cones (one per slot) and the ports (or passive radiators) drawn as flat disks just in
//! front of the walls. Preview only: the disks do not conform to the box
//! (the BEM mesh is built on the server with real imprints). Inside the
//! shell sit the inner wall surface and the port tubes, seen in the
//! viewer's section cut.
//!
//! Units are millimetres; the baffle is the z = 0 plane, the box extends
//! to z = −depth, X is horizontal and Y vertical.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{BoxType, EnclosureDesign, PortPosition};
use horn_geometry::enclosure::PortSpot;
use horn_geometry::waveguide::shapes::Outline;
use horn_geometry::waveguide::Symmetry;
use serde::Serialize;

use crate::loft::{LoftMesh, ThetaRange};
use crate::waveguide_mesh::{TaggedMesh, TAG_CONE, TAG_ENCLOSURE, TAG_PORT};

/// A radiator drawn on the cabinet (mm).
#[derive(Debug, Clone, Serialize)]
pub struct RadiatorSpot {
    pub role: &'static str,
    pub centre: [f64; 3],
    pub normal: [f64; 3],
    /// Round: diameter; rectangular: (width, height).
    pub size: [f64; 2],
    pub round: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct CabinetPreview {
    pub mesh: TaggedMesh,
    pub radiators: Vec<RadiatorSpot>,
}

fn polar(r: f64, t: f64, z: f64) -> [f64; 3] {
    [r * t.cos(), r * t.sin(), z]
}

fn stations(len: f64, h: f64) -> Vec<f64> {
    let n = ((len / h.max(1e-6)).round() as usize).max(1);
    (0..=n).map(|i| i as f64 / n as f64).collect()
}

/// Closed rounded box, baffle at z = 0. `h` is the target edge (mm).
pub fn rounded_box(width: f64, height: f64, depth: f64, edge_radius: f64, h: f64) -> LoftMesh {
    let range = ThetaRange::full();
    let min_seg = 16;
    let re = edge_radius.clamp(0.0, 0.45 * width.min(height).min(depth));
    let outline = Outline::RoundedRect { cx: 0.0, cy: 0.0, hw: 0.5 * width, hh: 0.5 * height, r: re.max(1.0).min(0.5 * width.min(height)) };
    let inner = outline.offset(-re);
    let mut m = LoftMesh::new();
    let (ex, ey) = inner.half_extents();
    let front_len = ex.max(ey);
    let mut prev = m.pole([0.0, 0.0, 0.0]);
    let st = stations(front_len, h);
    for &u in st.iter().skip(1) {
        let ring = m.ring(range, h, min_seg, |t| polar(u * inner.radius(t), t, 0.0));
        m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
        prev = ring;
    }
    let arc = |m: &mut LoftMesh, prev: &mut crate::loft::Station, z0: f64, front: bool| {
        if re <= 0.5 {
            return;
        }
        let nf = ((0.5 * PI * re / h).ceil() as usize).max(2);
        for i in 1..=nf {
            let phi = 0.5 * PI * i as f64 / nf as f64;
            let (o, z) = if front {
                (outline.offset(-re + re * phi.sin()), z0 - re * (1.0 - phi.cos()))
            } else {
                (outline.offset(-re * (1.0 - phi.cos())), z0 - re * phi.sin())
            };
            let ring = m.ring(range, h, min_seg, |t| polar(o.radius(t), t, z));
            m.stitch(prev, &ring, range, TAG_ENCLOSURE);
            *prev = ring;
        }
    };
    arc(&mut m, &mut prev, 0.0, true);
    let (z_side0, z_side1) = (-re, -depth + re);
    for &u in stations(z_side0 - z_side1, h).iter().skip(1) {
        let z = z_side0 + (z_side1 - z_side0) * u;
        let ring = m.ring(range, h, min_seg, |t| polar(outline.radius(t), t, z));
        m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
        prev = ring;
    }
    arc(&mut m, &mut prev, z_side1, false);
    let z_back = -depth;
    let st = stations(front_len, h);
    for (k, &u) in st.iter().enumerate().skip(1) {
        if k == st.len() - 1 {
            let pole = m.pole([0.0, 0.0, z_back]);
            m.stitch(&prev, &pole, range, TAG_ENCLOSURE);
            break;
        }
        let f = 1.0 - u;
        let ring = m.ring(range, h, min_seg, |t| polar(f * inner.radius(t), t, z_back));
        m.stitch(&prev, &ring, range, TAG_ENCLOSURE);
        prev = ring;
    }
    m.orient_outward();
    m
}

/// Flat radiator patch facing +z (front) or −z (rear), wound outward.
fn patch(m: &mut LoftMesh, spot: &RadiatorSpot, tag: u32, h: f64) {
    let [cx, cy, cz] = spot.centre;
    let front = spot.normal[2] > 0.0;
    let base = m.vertices.len() as u32;
    let add_tri = |m: &mut LoftMesh, a: u32, b: u32, c: u32| {
        let t = if front { [a, b, c] } else { [a, c, b] };
        m.triangles.push(t);
        m.tags.push(tag);
    };
    if spot.round {
        let r = 0.5 * spot.size[0];
        let n = ((2.0 * PI * r / h).ceil() as usize).clamp(24, 96);
        m.vertices.push([cx, cy, cz]);
        for i in 0..n {
            let t = 2.0 * PI * i as f64 / n as f64;
            m.vertices.push([cx + r * t.cos(), cy + r * t.sin(), cz]);
        }
        for i in 0..n as u32 {
            add_tri(m, base, base + 1 + i, base + 1 + (i + 1) % n as u32);
        }
    } else {
        let (w, hh) = (0.5 * spot.size[0], 0.5 * spot.size[1]);
        for (dx, dy) in [(-w, -hh), (w, -hh), (w, hh), (-w, hh)] {
            m.vertices.push([cx + dx, cy + dy, cz]);
        }
        add_tri(m, base, base + 1, base + 2);
        add_tri(m, base, base + 2, base + 3);
    }
}

/// Radiators of a parametric design: one cone per driver slot, then ports
/// or passive radiators.
pub fn radiator_spots(d: &EnclosureDesign) -> Vec<RadiatorSpot> {
    let c = &d.cabinet;
    let lift = 0.4;
    let mut out: Vec<RadiatorSpot> = d
        .drivers
        .iter()
        .map(|s| {
            let dia = 2.0 * s.driver.radius_mm();
            RadiatorSpot { role: "cone", centre: [s.x, s.y, lift], normal: [0.0, 0.0, 1.0], size: [dia, dia], round: true }
        })
        .collect();
    let rear = d.box_.port.position == PortPosition::Rear;
    let (z, nz) = if rear { (-c.depth - lift, -1.0) } else { (lift, 1.0) };
    for s in d.port_spots() {
        out.push(RadiatorSpot { role: "port", centre: [s.x, s.y, z], normal: [0.0, 0.0, nz], size: [s.w, s.h], round: s.round });
    }
    out
}

/// Open duct along z from `z0` to `z1` through a port opening (inner
/// surface of a port tube, or the cut-out of a passive radiator).
fn duct(m: &mut LoftMesh, s: &PortSpot, z0: f64, z1: f64, tag: u32, h: f64) {
    let rim: Vec<[f64; 2]> = if s.round {
        let r = 0.5 * s.w;
        let n = ((2.0 * PI * r / h).ceil() as usize).clamp(16, 64);
        (0..n).map(|i| 2.0 * PI * i as f64 / n as f64).map(|t| [s.x + r * t.cos(), s.y + r * t.sin()]).collect()
    } else {
        let (w, hh) = (0.5 * s.w, 0.5 * s.h);
        vec![[s.x - w, s.y - hh], [s.x + w, s.y - hh], [s.x + w, s.y + hh], [s.x - w, s.y + hh]]
    };
    let n = rim.len() as u32;
    let base = m.vertices.len() as u32;
    for z in [z0, z1] {
        m.vertices.extend(rim.iter().map(|p| [p[0], p[1], z]));
    }
    for i in 0..n {
        let j = (i + 1) % n;
        m.triangles.push([base + i, base + j, base + n + j]);
        m.triangles.push([base + i, base + n + j, base + n + i]);
        m.tags.extend([tag, tag]);
    }
}

/// Inner wall surface (facing into the box) and the port tubes, drawn to
/// their real length so an over-long port shows through the back.
fn interior(m: &mut LoftMesh, d: &EnclosureDesign, h: f64) {
    let c = &d.cabinet;
    let t = c.wall;
    let (w, ht, dp) = (c.width - 2.0 * t, c.height - 2.0 * t, c.depth - 2.0 * t);
    if t > 0.0 && w > 0.0 && ht > 0.0 && dp > 0.0 {
        let mut inner = rounded_box(w, ht, dp, (c.edge_radius - t).max(0.0), h);
        inner.translate([0.0, 0.0, -t]);
        let base = m.vertices.len() as u32;
        m.vertices.extend(inner.vertices);
        m.triangles.extend(inner.triangles.iter().map(|&[a, b, c]| [base + a, base + c, base + b]));
        m.tags.extend(inner.tags);
    }
    let rear = d.box_.port.position == PortPosition::Rear;
    let len = match d.box_.box_type {
        BoxType::Vented => d.box_.port.length.unwrap_or(0.0),
        _ => t,
    };
    if len <= 0.0 {
        return;
    }
    let (z0, z1) = if rear { (-c.depth, -c.depth + len) } else { (0.0, -len) };
    for s in d.port_spots() {
        duct(m, &s, z0, z1, TAG_PORT, h);
    }
}

/// Preview body and radiator overlays. `detail` scales the element size.
pub fn cabinet_preview(d: &EnclosureDesign, detail: f64) -> CabinetPreview {
    let c = &d.cabinet;
    let h = (c.width.min(c.height).min(c.depth) / 14.0).clamp(6.0, 30.0) * detail.clamp(0.5, 6.0);
    let mut m = rounded_box(c.width, c.height, c.depth, c.edge_radius, h);
    interior(&mut m, d, h);
    let spots = radiator_spots(d);
    for s in &spots {
        patch(&mut m, s, if s.role == "cone" { TAG_CONE } else { TAG_PORT }, 0.5 * h);
    }
    CabinetPreview { mesh: (m, Symmetry::Off).into(), radiators: spots }
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::enclosure::presets;

    #[test]
    fn box_is_closed_with_the_right_volume() {
        let m = rounded_box(200.0, 300.0, 250.0, 0.0, 15.0);
        assert!(crate::quality::edge_report(&m.vertices, &m.triangles, None).is_closed());
        let v = m.signed_volume();
        let want = 200.0 * 300.0 * 250.0;
        assert!((v / want - 1.0).abs() < 0.01, "{v} vs {want}");
        let r = rounded_box(200.0, 300.0, 250.0, 20.0, 8.0);
        assert!(crate::quality::edge_report(&r.vertices, &r.triangles, None).is_closed());
        assert!(r.signed_volume() < v);
    }

    #[test]
    fn preview_has_cone_and_port_tags() {
        let p = cabinet_preview(&presets::vented_20l(), 1.0);
        assert!(p.mesh.tags.contains(&TAG_CONE));
        assert!(p.mesh.tags.contains(&TAG_PORT));
        assert_eq!(p.radiators.len(), 2);
        let ib = cabinet_preview(&presets::infinite_baffle(), 1.0);
        assert!(!ib.mesh.tags.contains(&TAG_PORT));
    }

    #[test]
    fn preview_has_one_cone_per_driver_slot() {
        use horn_geometry::enclosure::DriverSlot;
        for p in presets::all() {
            let spots = radiator_spots(&p);
            assert_eq!(spots.len(), p.drivers.len() + p.port_spots().len(), "{}", p.name);
        }
        let mut d = presets::vented_20l();
        let drv = d.drivers[0].driver.clone();
        d.drivers = vec![DriverSlot { driver: drv.clone(), x: 0.0, y: 100.0, ..DriverSlot::default() }, DriverSlot { driver: drv, x: 0.0, y: -45.0, ..DriverSlot::default() }];
        d.cabinet.height = 520.0;
        d.cabinet.port_y = -200.0;
        d.sync();
        assert!(d.validate().is_ok(), "{:?}", d.validate());
        let p = cabinet_preview(&d, 1.0);
        let cones: Vec<_> = p.radiators.iter().filter(|r| r.role == "cone").collect();
        assert_eq!(cones.len(), 2);
        assert_eq!(p.radiators.len(), 2 + d.port_spots().len());
        assert!((cones[0].centre[1] - 100.0).abs() < 1e-9 && (cones[1].centre[1] + 45.0).abs() < 1e-9);
        let r = d.drivers[0].driver.radius_mm();
        assert!((cones[1].size[0] - 2.0 * r).abs() < 1e-9);
    }

    #[test]
    fn preview_has_the_port_tube_inside_the_box() {
        let d = presets::vented_20l();
        let len = d.box_.port.length.unwrap();
        let p = cabinet_preview(&d, 1.0);
        let m = &p.mesh;
        let zmin = (0..m.tags.len())
            .filter(|&f| m.tags[f] == TAG_PORT)
            .flat_map(|f| m.triangles[f])
            .map(|i| m.vertices[i as usize][2])
            .fold(f64::INFINITY, f64::min);
        assert!((zmin + len).abs() < 1e-9, "{zmin} vs {len}");
    }
}
