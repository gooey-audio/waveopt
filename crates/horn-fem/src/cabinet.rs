//! Cabinet geometry → panels, openings, braces, shelves and extra
//! excitations (port of `vibroacoustics.validate` / `build`).
//!
//! Coordinates: the baffle's outer face is z = 0, the cabinet extends to
//! z = −D; x right, y up, centred on the baffle. Each wall may have its own
//! thickness, so the interior box starts at `inner_min` and is `dims` big.

use horn_geometry::enclosure::design::{BoxType, PortPosition, PortShape, Wiring};
use horn_geometry::enclosure::EnclosureDesign;
use num_complex::Complex64;
use serde_json::Value;

use crate::assembly::Assembly;
use crate::element::Section;
use crate::panel::{dot, driver_tag, excitation_tag, port_tag, Hole, Panel, TAG_WINDOW};
use crate::settings::{Axis, ExcitationKind, Material, Pressure, Settings, Wall};

/// Most driver slots and ports (or passive radiators) the cabinet model takes.
pub const MAX_DRIVERS: usize = 4;
pub const MAX_PORTS: usize = 4;

#[derive(Debug, Clone, Copy)]
pub struct Geometry {
    /// Outer width, height, depth (m).
    pub outer: [f64; 3],
    /// Wall thickness by [`Wall::index`] (m).
    pub t: [f64; 6],
    pub inner_min: [f64; 3],
    /// Interior width, height, depth (m).
    pub dims: [f64; 3],
}

impl Geometry {
    pub fn new(outer: [f64; 3], t: [f64; 6]) -> Self {
        let [w, h, d] = outer;
        let [tf, tr, tl, trt, tb, tt] = t;
        Self { outer, t, inner_min: [-w / 2.0 + tl, -h / 2.0 + tb, -d + tr], dims: [w - tl - trt, h - tb - tt, d - tf - tr] }
    }

    /// Centre of a wall's outer face.
    pub fn outer_centre(&self, wall: Wall) -> [f64; 3] {
        let [w, h, d] = self.outer;
        match wall {
            Wall::Front => [0.0, 0.0, 0.0],
            Wall::Rear => [0.0, 0.0, -d],
            Wall::Left => [-w / 2.0, 0.0, -d / 2.0],
            Wall::Right => [w / 2.0, 0.0, -d / 2.0],
            Wall::Bottom => [0.0, -h / 2.0, -d / 2.0],
            Wall::Top => [0.0, h / 2.0, -d / 2.0],
        }
    }

    /// Interior wall panel frame: (origin, u, v, normal, a, b).
    pub fn frame(&self, wall: Wall) -> ([f64; 3], [f64; 3], [f64; 3], [f64; 3], f64, f64) {
        let [x0, y0, z0] = self.inner_min;
        let [w, h, d] = self.dims;
        let (ex, ey, ez) = ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]);
        match wall {
            Wall::Front => ([x0, y0, z0 + d], ex, ey, ez, w, h),
            Wall::Rear => ([x0, y0, z0], ex, ey, [0.0, 0.0, -1.0], w, h),
            Wall::Left => ([x0, y0, z0], ey, ez, [-1.0, 0.0, 0.0], h, d),
            Wall::Right => ([x0 + w, y0, z0], ey, ez, ex, h, d),
            Wall::Bottom => ([x0, y0, z0], ex, ez, [0.0, -1.0, 0.0], w, d),
            Wall::Top => ([x0, y0 + h, z0], ex, ez, ey, w, d),
        }
    }

    /// Interior volume (m³).
    pub fn volume(&self) -> f64 {
        self.dims.iter().product()
    }
}

/// Section of a plate from a material, thickness and grain.
pub fn section(m: &Material, t: f64, grain: u32) -> Section {
    match m.orthotropic {
        None => Section::isotropic(t, m.young_pa, m.poisson, m.density_kg_m3, m.loss_factor),
        Some(o) => {
            let g13 = o.g13_pa.unwrap_or(o.g12_pa);
            let g23 = o.g23_pa.unwrap_or(o.g12_pa);
            Section::orthotropic(t, m.young_pa, o.e2_pa, m.poisson, o.g12_pa, g13, g23, m.density_kg_m3, m.loss_factor, grain == 90)
        }
    }
}

/// Extra driver motor in SI units.
#[derive(Debug, Clone, Copy)]
pub struct MotorSi {
    pub bl: f64,
    pub re: f64,
    pub le: f64,
    pub mms: f64,
    pub cms: f64,
    pub rms: f64,
    pub voltage: f64,
}

#[derive(Debug, Clone)]
pub struct ExcitationModel {
    pub wall: Wall,
    pub panel: usize,
    pub kind: ExcitationKind,
    /// Prescribed RMS force phasor (force kind).
    pub force: Complex64,
    pub motor: Option<MotorSi>,
    pub sd: f64,
    pub radius: f64,
    pub mass: f64,
    pub cavity_source: bool,
    /// Global centre on the wall's outer face (m) and outward normal.
    pub centre: [f64; 3],
    pub normal: [f64; 3],
    /// Cutout centre in panel coordinates (m).
    pub local: [f64; 2],
}

#[derive(Debug, Clone)]
pub struct ShelfModel {
    pub panel: usize,
    pub axis: Axis,
    pub mass: f64,
    pub volume: f64,
    pub ties: usize,
}

pub struct Model {
    pub asm: Assembly,
    pub geom: Geometry,
    /// Openings by wall index (radiators and excitation cutouts).
    pub holes: [Vec<Hole>; 6],
    pub excitations: Vec<ExcitationModel>,
    pub shelves: Vec<ShelfModel>,
    /// Driver slots and port (or passive-radiator) openings.
    pub drivers: usize,
    pub ports: usize,
}

fn cabinet_dims(d: &EnclosureDesign) -> [f64; 3] {
    let c = &d.cabinet;
    [c.width * 1e-3, c.height * 1e-3, c.depth * 1e-3]
}

/// Wall thicknesses (m) with the per-panel overrides.
pub fn thicknesses(d: &EnclosureDesign, s: &Settings) -> [f64; 6] {
    let mut t = [d.cabinet.wall * 1e-3; 6];
    for w in Wall::ALL {
        if let Some(th) = s.panels.get(w).and_then(|p| p.thickness_mm) {
            t[w.index()] = th * 1e-3;
        }
    }
    t
}

/// Design-level checks of `vibroacoustics.validate` (settings validated separately).
pub fn check_design(raw: &Value, d: &EnclosureDesign, s: &Settings) -> Vec<String> {
    if raw.get("kind").and_then(Value::as_str) != Some("enclosure") {
        return vec!["vibration analysis requires an enclosure design".into()];
    }
    let source = raw.pointer("/cabinet/source").and_then(Value::as_str).unwrap_or("parametric");
    if source != "parametric" {
        return vec!["vibration analysis currently supports rectangular parametric cabinets only".into()];
    }
    if d.box_.box_type == BoxType::InfiniteBaffle {
        return vec!["vibration analysis requires a closed, vented or passive-radiator cabinet".into()];
    }
    let mut errs = Vec::new();
    let dims = cabinet_dims(d);
    let t = thicknesses(d, s);
    let g = Geometry::new(dims, t);
    let ok_dims = dims.iter().all(|x| x.is_finite() && *x <= 3.0) && t.iter().all(|x| x.is_finite() && (0.003..=0.1).contains(x)) && g.dims.iter().all(|&x| x > 0.03);
    if !ok_dims {
        errs.push("cabinet needs finite dimensions up to 3000 mm and 3–100 mm walls, with at least 30 mm clear interior spans".into());
    } else {
        for w in Wall::ALL {
            let (_, _, _, _, a, b) = g.frame(w);
            if t[w.index()] / a.min(b) > 0.2 {
                errs.push("wall thickness exceeds 20% of the panel span; use a solid-element model".into());
                break;
            }
        }
    }
    let n = d.drivers.len();
    if n > MAX_DRIVERS {
        errs.push(format!("vibration analysis supports at most {MAX_DRIVERS} drivers; this design has {n}"));
    }
    let c = &d.cabinet;
    if n <= 1 {
        let (sx, sy) = d.drivers.first().map_or((c.driver_x, c.driver_y), |s| (s.x, s.y));
        for (k, v) in [("driver_x", sx), ("driver_y", sy)] {
            if !v.is_finite() {
                errs.push(format!("cabinet.{k} must be finite"));
            }
        }
    } else {
        for (i, s) in d.drivers.iter().enumerate() {
            for (k, v) in [("x", s.x), ("y", s.y)] {
                if !v.is_finite() {
                    errs.push(format!("drivers.{i}.{k} must be finite"));
                }
            }
        }
    }
    for (k, v) in [("port_x", c.port_x), ("port_y", c.port_y)] {
        if !v.is_finite() {
            errs.push(format!("cabinet.{k} must be finite"));
        }
    }
    if d.box_.box_type == BoxType::Vented && !(1..=MAX_PORTS as u32).contains(&d.box_.port.count) {
        errs.push(format!("vibration analysis supports 1 to {MAX_PORTS} ports"));
    }
    if d.box_.box_type == BoxType::PassiveRadiator && !(1..=MAX_PORTS as u32).contains(&d.box_.pr.count) {
        errs.push(format!("vibration analysis supports 1 to {MAX_PORTS} passive radiators"));
    }
    if n > 1 {
        let shared = d.wiring == Wiring::Series || d.sim.rg != 0.0;
        if s.pressure == Pressure::Coupled && shared {
            errs.push(
                "coupled pressure with several drivers needs parallel wiring and sim.rg = 0 (drivers that do not share a source); use pressure \"uniform\"".into(),
            );
        }
        if s.pressure == Pressure::Uniform && s.excitations.iter().any(|e| e.cavity_source) {
            errs.push("extra cavity sources with several drivers need pressure \"coupled\"".into());
        }
    }
    errs
}

fn overlap(a: &Hole, b: &Hole) -> bool {
    (a.cx - b.cx).abs() < a.rx + b.rx && (a.cy - b.cy).abs() < a.ry + b.ry
}

/// Port of `vibroacoustics.build`, generalised to per-wall sections,
/// extra excitations and shelf braces.
pub fn build(d: &EnclosureDesign, s: &Settings) -> Result<Model, String> {
    let g = Geometry::new(cabinet_dims(d), thicknesses(d, s));
    let [w, h, _] = g.dims;
    let local = |wall: Wall, x: f64, y: f64| {
        let (origin, u, v, ..) = g.frame(wall);
        let centre = g.outer_centre(wall);
        let rel = [centre[0] - origin[0], centre[1] - origin[1], centre[2] - origin[2]];
        [dot(rel, u) + x, dot(rel, v) + y]
    };
    let mut holes: [Vec<Hole>; 6] = Default::default();
    d.slot0()?;
    if d.drivers.len() > MAX_DRIVERS {
        return Err(format!("vibration analysis supports at most {MAX_DRIVERS} drivers"));
    }
    for (k, slot) in d.drivers.iter().enumerate() {
        let rad = (slot.driver.sd * 1e-4 / std::f64::consts::PI).sqrt();
        let [dx, dy] = local(Wall::Front, slot.x * 1e-3, slot.y * 1e-3);
        holes[0].push(Hole { cx: dx, cy: dy, rx: rad, ry: rad, tag: driver_tag(k), round: true });
    }
    let bt = d.box_.box_type;
    if bt == BoxType::Vented || bt == BoxType::PassiveRadiator {
        let (rx, ry, round) = if bt == BoxType::PassiveRadiator {
            let r = (d.box_.pr.sp * 1e-4 / std::f64::consts::PI).sqrt();
            (r, r, true)
        } else {
            match d.box_.port.shape {
                PortShape::Round { diameter } => (diameter * 0.0005, diameter * 0.0005, true),
                PortShape::Rect { width, height } => (width * 0.0005, height * 0.0005, false),
            }
        };
        let wall = if d.box_.port.position == PortPosition::Rear { Wall::Rear } else { Wall::Front };
        // One opening per `port_spots()` entry (a row centred on port_x/y);
        // the sizes keep the single-port arithmetic.
        let spots = d.port_spots();
        if spots.len() > MAX_PORTS {
            return Err(format!("vibration analysis supports at most {MAX_PORTS} ports"));
        }
        for (j, spot) in spots.iter().enumerate() {
            let [px, py] = local(wall, spot.x * 1e-3, spot.y * 1e-3);
            holes[wall.index()].push(Hole { cx: px, cy: py, rx, ry, tag: port_tag(j), round });
        }
    }
    for wall in [Wall::Front, Wall::Rear] {
        let list = &holes[wall.index()];
        for hole in list {
            if !(hole.rx < hole.cx && hole.cx < w - hole.rx && hole.ry < hole.cy && hole.cy < h - hole.ry) {
                return Err(format!("radiator must fit inside the supported span of the {} panel", wall.name()));
            }
        }
        for (i, a) in list.iter().enumerate() {
            if list[i + 1..].iter().any(|b| overlap(a, b)) {
                return Err(format!("radiator bounding boxes overlap on the {} panel", wall.name()));
            }
        }
    }
    // Extra excitation cutouts.
    let mut ex_local = Vec::new();
    for (i, e) in s.excitations.iter().enumerate() {
        let wi = e.panel.index();
        let [cx, cy] = local(e.panel, e.x_mm * 1e-3, e.y_mm * 1e-3);
        let r = e.radius_mm * 1e-3;
        let hole = Hole { cx, cy, rx: r, ry: r, tag: excitation_tag(i), round: true };
        let (.., a, b) = g.frame(e.panel);
        if !(r < cx && cx < a - r && r < cy && cy < b - r) {
            return Err(format!("excitation {} must fit inside the supported span of the {} panel", i + 1, e.panel.name()));
        }
        if holes[wi].iter().any(|o| overlap(o, &hole)) {
            return Err(format!("excitation {} cutout overlaps another opening on the {} panel", i + 1, e.panel.name()));
        }
        holes[wi].push(hole);
        ex_local.push([cx, cy]);
    }
    let n = s.divisions as usize;
    let mut panels = Vec::new();
    for wall in Wall::ALL {
        let (origin, u, v, normal, a, b) = g.frame(wall);
        let p = s.panels.get(wall);
        let m = p.and_then(|p| p.material.as_ref()).unwrap_or(&s.material);
        let sec = section(m, g.t[wall.index()], p.map(|p| p.grain).unwrap_or(0));
        panels.push(Panel::new(wall.name(), origin, u, v, normal, a, b, n, holes[wall.index()].clone(), sec));
    }
    check_shelves(&g, s)?;
    for (i, sh) in s.shelves.iter().enumerate() {
        let (origin, u, v, normal, a, b) = shelf_frame(&g, sh.axis, sh.position);
        let m = sh.material.as_ref().unwrap_or(&s.material);
        let mut sh_holes = vec![];
        if let Some(win) = sh.window {
            sh_holes.push(Hole { cx: win.u * a, cy: win.v * b, rx: win.width * a / 2.0, ry: win.height * b / 2.0, tag: TAG_WINDOW + i as u32, round: false });
        }
        panels.push(Panel::new(&format!("shelf {}", i + 1), origin, u, v, normal, a, b, n, sh_holes, section(m, sh.thickness_mm * 1e-3, 0)));
    }
    let mut asm = Assembly::new(panels, 6, s.support, s.edge_rotation_stiffness);
    for k in 0..d.drivers.len() {
        let mount = asm.mount_vector(0, driver_tag(k), s.driver_mass_kg)?;
        asm.mounts.push(mount);
    }

    // Tie braces (Python `build`).
    let pairs = |axis: Axis| match axis {
        Axis::X => (Wall::Left, Wall::Right, g.dims[0]),
        Axis::Y => (Wall::Bottom, Wall::Top, g.dims[1]),
        Axis::Z => (Wall::Front, Wall::Rear, g.dims[2]),
    };
    let brace_group = asm.group(s.material.loss_factor);
    let mut seen: Vec<(Axis, f64, f64, f64, f64)> = vec![];
    for brace in &s.braces {
        let (wi, wj, length) = pairs(brace.axis);
        let (pi, pj) = (wi.index(), wj.index());
        let (pa, pb) = (asm.panels[pi].a, asm.panels[pi].b);
        let (x, y) = (brace.u * pa, brace.v * pb);
        let (width, depth) = (brace.width_mm * 1e-3, brace.depth_mm * 1e-3);
        if x.min(pa - x) <= width / 2.0 || y.min(pb - y) <= depth / 2.0 {
            return Err("brace cross-section extends beyond a panel".into());
        }
        for &(axis, bx, by, bw, bd) in &seen {
            if axis == brace.axis && (x - bx).abs() < (width + bw) / 2.0 && (y - by).abs() < (depth + bd) / 2.0 {
                return Err("parallel braces overlap".into());
            }
        }
        seen.push((brace.axis, x, y, width, depth));
        for p in [pi, pj] {
            for xx in [x - width / 2.0, x, x + width / 2.0] {
                for yy in [y - depth / 2.0, y, y + depth / 2.0] {
                    asm.panels[p].weights(xx, yy)?;
                }
            }
        }
        for (k, sh) in s.shelves.iter().enumerate() {
            check_brace_shelf(&g, brace.axis, brace.u, brace.v, width, depth, sh, &asm.panels[6 + k], k)?;
        }
        let area = width * depth;
        // Two identical adhesive joints in series with the axial bar.
        let kbar = s.material.young_pa * area / length;
        let effective_young = (1.0 / (1.0 / kbar + 2.0 / brace.joint_stiffness_n_m)) * length / area;
        asm.add_brace(pi, pj, x, y, area, length, effective_young, s.material.density_kg_m3, brace_group)?;
    }

    let mut shelves = Vec::new();
    for i in 0..s.shelves.len() {
        shelves.push(add_shelf(&mut asm, s, i)?);
    }

    let mut excitations = Vec::new();
    for (i, e) in s.excitations.iter().enumerate() {
        let wi = e.panel.index();
        let mount = asm.mount_vector(wi, excitation_tag(i), e.mass_kg)?;
        asm.ex_mount.push(mount);
        let r = e.radius_mm * 1e-3;
        let motor = (e.kind == ExcitationKind::Motor).then(|| {
            let m = e.motor.clone().unwrap_or_default();
            MotorSi { bl: m.bl, re: m.re, le: m.le_mh * 1e-3, mms: m.mms_g * 1e-3, cms: m.cms_mm_n * 1e-3, rms: m.rms, voltage: m.voltage.unwrap_or(d.sim.voltage) }
        });
        let (origin, u, v, normal, ..) = g.frame(e.panel);
        let [cx, cy] = ex_local[i];
        let mut centre = [origin[0] + u[0] * cx + v[0] * cy, origin[1] + u[1] * cx + v[1] * cy, origin[2] + u[2] * cx + v[2] * cy];
        // Move onto the outer face.
        for k in 0..3 {
            centre[k] += normal[k] * g.t[wi];
        }
        excitations.push(ExcitationModel {
            wall: e.panel,
            panel: wi,
            kind: e.kind,
            force: Complex64::from_polar(e.force_n, e.phase_deg.to_radians()),
            motor,
            sd: e.sd_cm2.map(|a| a * 1e-4).unwrap_or(std::f64::consts::PI * r * r),
            radius: r,
            mass: e.mass_kg,
            cavity_source: e.cavity_source && e.kind == ExcitationKind::Motor,
            centre,
            normal,
            local: [cx, cy],
        });
    }
    let ports = holes.iter().flatten().filter(|h| crate::panel::port_of(h.tag).is_some()).count();
    Ok(Model { asm, geom: g, holes, excitations, shelves, drivers: d.drivers.len(), ports })
}

/// Shelf plane frame: (origin, u, v, normal, a, b). The `u`/`v` axes match
/// the tie-brace convention for the same axis.
pub fn shelf_frame(g: &Geometry, axis: Axis, position: f64) -> ([f64; 3], [f64; 3], [f64; 3], [f64; 3], f64, f64) {
    let [x0, y0, z0] = g.inner_min;
    let [w, h, d] = g.dims;
    let (ex, ey, ez) = ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]);
    match axis {
        Axis::X => ([x0 + position * w, y0, z0], ey, ez, ex, h, d),
        Axis::Y => ([x0, y0 + position * h, z0], ex, ez, ey, w, d),
        Axis::Z => ([x0, y0, z0 + position * d], ex, ey, ez, w, h),
    }
}

/// Walls met by the shelf edges u = 0, u = a, v = 0, v = b.
fn shelf_walls(axis: Axis) -> [Wall; 4] {
    match axis {
        Axis::X => [Wall::Bottom, Wall::Top, Wall::Rear, Wall::Front],
        Axis::Y => [Wall::Left, Wall::Right, Wall::Rear, Wall::Front],
        Axis::Z => [Wall::Left, Wall::Right, Wall::Bottom, Wall::Top],
    }
}

fn axis_index(a: Axis) -> usize {
    match a {
        Axis::X => 0,
        Axis::Y => 1,
        Axis::Z => 2,
    }
}

fn check_shelves(g: &Geometry, s: &Settings) -> Result<(), String> {
    for (i, a) in s.shelves.iter().enumerate() {
        for (j, b) in s.shelves.iter().enumerate().skip(i + 1) {
            if a.axis != b.axis {
                return Err(format!("shelf braces {} and {} are on different axes and would intersect; use one axis", i + 1, j + 1));
            }
            let span = g.dims[axis_index(a.axis)];
            if ((a.position - b.position) * span).abs() < (a.thickness_mm + b.thickness_mm) * 0.5e-3 {
                return Err(format!("shelf braces {} and {} overlap", i + 1, j + 1));
            }
        }
    }
    Ok(())
}

/// Reject tie braces through solid shelf regions or running inside a shelf.
#[allow(clippy::too_many_arguments)]
fn check_brace_shelf(g: &Geometry, axis: Axis, u: f64, v: f64, width: f64, depth: f64, sh: &crate::settings::Shelf, shelf: &Panel, k: usize) -> Result<(), String> {
    if axis == sh.axis {
        let (x, y) = (u * shelf.a, v * shelf.b);
        for xx in [x - width / 2.0, x, x + width / 2.0] {
            for yy in [y - depth / 2.0, y, y + depth / 2.0] {
                if shelf.is_solid_at(xx, yy) {
                    return Err(format!("a tie brace crosses solid shelf {}; move it inside the shelf window", k + 1));
                }
            }
        }
        return Ok(());
    }
    // The brace runs parallel to the shelf plane: its (u, v) axes are the
    // two interior axes other than its own, in x, y, z order.
    let others: Vec<usize> = (0..3).filter(|&a| a != axis_index(axis)).collect();
    let s_axis = axis_index(sh.axis);
    let (frac, size) = if others[0] == s_axis { (u, width) } else { (v, depth) };
    let span = g.dims[s_axis];
    if ((frac - sh.position) * span).abs() < (size + sh.thickness_mm * 1e-3) / 2.0 {
        return Err(format!("a tie brace runs inside shelf {}", k + 1));
    }
    Ok(())
}

fn add_shelf(asm: &mut Assembly, s: &Settings, i: usize) -> Result<ShelfModel, String> {
    let sh = &s.shelves[i];
    let pi = 6 + i;
    let m = sh.material.clone().unwrap_or_else(|| s.material.clone());
    let t = sh.thickness_mm * 1e-3;
    let group = asm.group(m.loss_factor);
    let (a, b, n) = (asm.panels[pi].a, asm.panels[pi].b, asm.panels[pi].n);
    let walls = shelf_walls(sh.axis);
    let shelf = asm.panels[pi].clone();
    let wall_local = |asm: &Assembly, wall: Wall, p: [f64; 3]| {
        let wp = &asm.panels[wall.index()];
        let rel = [p[0] - wp.origin[0], p[1] - wp.origin[1], p[2] - wp.origin[2]];
        (dot(rel, wp.u).clamp(0.0, wp.a), dot(rel, wp.v).clamp(0.0, wp.b))
    };
    let e2 = m.orthotropic.map(|o| o.e2_pa).unwrap_or(m.young_pa);
    let mut ties = 0;
    // Membrane: distributed ties between the walls on opposite shelf edges,
    // skipped where the line crosses the window.
    for (dir, span, len, young, (wa, wb)) in [(0usize, b, a, m.young_pa, (walls[0], walls[1])), (1, a, b, e2, (walls[2], walls[3]))] {
        let ds = span / n as f64;
        for k in 0..n {
            let sv = (k as f64 + 0.5) * ds;
            let blocked = (0..=4 * n).any(|q| {
                let along = len * q as f64 / (4 * n) as f64;
                let (x, y) = if dir == 0 { (along, sv) } else { (sv, along) };
                !shelf.is_solid_at(x, y)
            });
            if blocked {
                continue;
            }
            let (pa, pb) = if dir == 0 { (shelf.point(0.0, sv), shelf.point(a, sv)) } else { (shelf.point(sv, 0.0), shelf.point(sv, b)) };
            let (xa, ya) = wall_local(asm, wa, pa);
            let (xb, yb) = wall_local(asm, wb, pb);
            let va = asm.w_vector(wa.index(), xa, ya).map_err(|_| format!("shelf brace {} meets the {} panel inside an opening", i + 1, wa.name()))?;
            let vb = asm.w_vector(wb.index(), xb, yb).map_err(|_| format!("shelf brace {} meets the {} panel inside an opening", i + 1, wb.name()))?;
            let kbar = young * t * ds / len;
            let kj = sh.joint_stiffness_n_m * ds;
            asm.add_tie(&va, &vb, 1.0 / (1.0 / kbar + 2.0 / kj), m.density_kg_m3 * t * ds * len, group);
            ties += 1;
        }
    }
    // Rotational coupling along each junction: the glue line of width t
    // gives k_rot = k_joint t² / 12 per metre.
    let k_rot = sh.joint_stiffness_n_m * t * t / 12.0;
    for (edge, wall) in walls.iter().enumerate() {
        let along_u = edge >= 2;
        let span = if along_u { a } else { b };
        let ds = span / n as f64;
        let dir = if along_u { shelf.u } else { shelf.v };
        for k in 0..n {
            let sv = (k as f64 + 0.5) * ds;
            let (x, y) = match edge {
                0 => (0.0, sv),
                1 => (a, sv),
                2 => (sv, 0.0),
                _ => (sv, b),
            };
            let p = shelf.point(x, y);
            let (wx, wy) = wall_local(asm, *wall, p);
            let rw = asm.rotation_vector(wall.index(), wx, wy, dir).map_err(|_| format!("shelf brace {} meets the {} panel inside an opening", i + 1, wall.name()))?;
            let rs = asm.rotation_vector(pi, x.min(a * (1.0 - 1e-9)), y.min(b * (1.0 - 1e-9)), dir)?;
            asm.add_penalty(&rw, &rs, k_rot * ds, group);
        }
    }
    let solid: f64 = shelf.active.iter().filter(|&&x| x).count() as f64 * a * b / (n * n) as f64;
    let mass = m.density_kg_m3 * t * solid;
    asm.brace_mass += mass;
    asm.brace_volume += t * solid;
    Ok(ShelfModel { panel: pi, axis: sh.axis, mass, volume: t * solid, ties })
}
