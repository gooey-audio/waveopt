//! Mid-entry study: the horn with midrange ports as an acoustic two-port.
//!
//! `entry` asked whether ports in the horn wall are worth a search. This
//! module is the solver front end for designing one. It takes a batch of
//! jobs (port layouts, optionally with a real duct and chamber behind each
//! port), solves the throat and the midrange surface from one factorisation
//! per frequency, and writes everything a network model needs:
//!
//! - `field[drive][plane][frequency][angle]`: complex pressure at 2 m per
//!   unit volume velocity of that drive (Pa per m³/s);
//! - `z[a][b][frequency]`: mean pressure over surface `a` per unit volume
//!   velocity of surface `b` (Pa·s/m³), the two-port impedance matrix.
//!
//! Volume velocity is positive into the air. Time dependence is exp(+iωt).
//! With these, a driver, a chamber, a port duct and a throat termination can
//! be closed round the horn afterwards without another solve
//! (`midnet.py`).
//!
//! A job without ports is the unported horn (`geometry: "none"`, throat
//! drive only): the baseline for what real ports do to the compression
//! driver. A thick model wall changes the outer shape, so compare rows
//! solved with the same `--wall-mm` and `--rear-mm`.
//!
//! Every solve is appended to a ledger, and a batch stops before it would
//! pass its budget, so a study cannot overrun its share of the machine.
//! `--dry-run` builds every job's mesh and prints its size, or why it was
//! rejected, without solving.

use std::io::Write as _;
use std::path::{Path, PathBuf};

use anyhow::{bail, Context, Result};
use horn_bem::Complex64 as C;
use horn_mesh::waveguide_mesh::{MeshSizing, TAG_ENCLOSURE, TAG_HORN, TAG_SOURCE};
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::bem::{arc, sweep, Model};
use crate::entry::{load_design, Horn, TAG_PORT};
use crate::num::geomspace;

/// The driven midrange surface: the port patch, or the cone behind a real port.
pub const TAG_MID: u32 = TAG_PORT;
const RADIUS_M: f64 = 2.0;

fn ninety() -> f64 {
    90.0
}

/// Where the ports sit on the horn wall.
#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
pub struct Ports {
    /// Port centre, distance from the throat along the axis (mm).
    pub x: f64,
    /// Port length along the axis (mm).
    pub length: f64,
    /// Port width round the wall (mm).
    pub width: f64,
    /// Where round the wall the port is centred, from the horizontal plane
    /// (deg): 0 = the two side walls, 90 = top and bottom, anything between
    /// gives four ports, one per quadrant.
    #[serde(default = "ninety")]
    pub angle_deg: f64,
}

/// A real port: a duct through the wall into a chamber closed by the cone.
/// `None` on a job means the port is a patch of wall moving uniformly.
#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
pub struct Chamber {
    /// Duct length through the wall (mm).
    pub duct_mm: f64,
    /// Chamber depth between the duct and the cone (mm).
    pub depth_mm: f64,
    /// Cone area over the duct's cross-section (≥ 1).
    pub expand: f64,
    /// Element size in the cavity (mm); 0 takes the wall's own size at the port, at most 6 mm.
    #[serde(default)]
    pub h_mm: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Job {
    pub id: String,
    #[serde(default)]
    pub origin: String,
    /// `None`: the horn without ports, throat drive only (the baseline).
    #[serde(default)]
    pub ports: Option<Ports>,
    #[serde(default)]
    pub chamber: Option<Chamber>,
}

/// A model ready to solve, with the throat on `TAG_SOURCE` and the driven
/// midrange surface on `TAG_MID`.
pub struct Built {
    pub model: Model,
    /// "patch" or "real".
    pub geometry: &'static str,
    /// Open area of all ports together, at the horn wall (m²).
    pub port_area: f64,
    /// Share of the wall the ports take over their own length of horn (0..1).
    pub wall_fraction: f64,
    /// Ports on the whole horn (2 or 4).
    pub n_ports: usize,
    /// For real ports: volume of one duct and of one chamber (m³).
    pub duct_volume: f64,
    pub chamber_volume: f64,
    /// For real ports: cross-section of one duct, square to its axis (m²).
    pub duct_area: f64,
    /// For real ports: area of one cone (m²).
    pub cone_area: f64,
    /// For real ports: element size in the cavity (m), how far back the cavity
    /// reaches (from the throat plane, m) and how far out from the axis (m).
    pub cavity_h: f64,
    pub cavity_z_min: f64,
    pub cavity_r_max: f64,
}

/// Square off a selection of wall triangles. Picking triangles by their
/// centroid leaves a saw-toothed edge; a real port cannot be cut along one.
/// A triangle outside the selection with two selected neighbours is taken
/// in, and a selected triangle with two edges on the outline is dropped,
/// until nothing changes. The outline then runs along the mesh with no
/// teeth, and its corners are cut off.
fn tidy(model: &Model, selected: &mut [bool]) {
    use std::collections::HashMap;
    let wall: Vec<usize> = (0..model.triangles.len()).filter(|&i| model.tags[i] == TAG_HORN).collect();
    let mut owner: HashMap<(u32, u32), usize> = HashMap::new();
    for &i in &wall {
        let t = model.triangles[i];
        for k in 0..3 {
            owner.insert((t[k], t[(k + 1) % 3]), i);
        }
    }
    let on_plane = |a: u32, b: u32| (0..2).any(|k| model.vertices[a as usize][k].abs() < 1e-9 && model.vertices[b as usize][k].abs() < 1e-9);
    // Across each edge: a wall triangle, the mirror image of this one, or something that is not wall.
    enum Side {
        Wall(usize),
        Mirror,
        Other,
    }
    let sides = |i: usize| -> [Side; 3] {
        let t = model.triangles[i];
        [0, 1, 2].map(|k| {
            let (a, b) = (t[k], t[(k + 1) % 3]);
            match owner.get(&(b, a)) {
                Some(&j) => Side::Wall(j),
                None if on_plane(a, b) => Side::Mirror,
                None => Side::Other,
            }
        })
    };
    for _ in 0..40 {
        let mut changed = false;
        for &i in &wall {
            if !selected[i] && sides(i).iter().filter(|s| matches!(s, Side::Wall(j) if selected[*j])).count() >= 2 {
                selected[i] = true;
                changed = true;
            }
        }
        for &i in &wall {
            if selected[i] && sides(i).iter().filter(|s| matches!(s, Side::Other) || matches!(s, Side::Wall(j) if !selected[*j])).count() >= 2 {
                selected[i] = false;
                changed = true;
            }
        }
        if !changed {
            break;
        }
    }
}

/// Mark the port patches on the horn wall. Returns the model, the total port
/// area (m²), the wall fraction and the number of ports.
pub fn mark_ports(horn: &Horn, p: &Ports) -> Result<(Model, f64, f64, usize)> {
    if !(0.0..=90.0).contains(&p.angle_deg) {
        bail!("angle_deg {} outside 0..90", p.angle_deg);
    }
    let mut model = horn.model.clone();
    let depth = horn.design.depth * 1e-3;
    let (x, half_len, half_w) = (p.x * 1e-3, 0.5 * p.length * 1e-3, 0.5 * p.width * 1e-3);
    let theta0 = p.angle_deg.to_radians();
    // The quarter model holds x ≥ 0, y ≥ 0; a port centred on a mirror plane is half in it.
    let n = {
        let inside = |c: [f64; 3]| -> bool {
            let along = c[2] + depth;
            let r = c[0].hypot(c[1]);
            let theta = c[1].atan2(c[0]);
            (along - x).abs() <= half_len && r * (theta - theta0).abs() <= half_w
        };
        let mut selected: Vec<bool> = (0..model.triangles.len()).map(|i| model.tags[i] == TAG_HORN && inside(model.centroid(i))).collect();
        tidy(&model, &mut selected);
        let mut n = 0;
        for (i, s) in selected.iter().enumerate() {
            if *s {
                model.tags[i] = TAG_MID;
                n += 1;
            }
        }
        n
    };
    if n < 3 {
        bail!("the port covers only {n} wall elements");
    }
    let on_plane = p.angle_deg < 1e-6 || p.angle_deg > 90.0 - 1e-6;
    let touches_plane = (0..model.triangles.len()).any(|i| model.tags[i] == TAG_MID && model.triangles[i].iter().any(|&v| model.vertices[v as usize][0].abs() < 1e-9 || model.vertices[v as usize][1].abs() < 1e-9));
    if !on_plane && touches_plane {
        bail!("a port at {}° reaches a mirror plane and would merge with its image; move it or narrow it", p.angle_deg);
    }
    let area = model.tag_area(TAG_MID);
    let band: f64 = (0..model.triangles.len())
        .filter(|&i| (model.tags[i] == TAG_HORN || model.tags[i] == TAG_MID) && (model.centroid(i)[2] + depth - x).abs() <= half_len)
        .map(|i| model.area(i))
        .sum::<f64>()
        * model.symmetry.factor();
    Ok((model, area, area / band.max(1e-12), if on_plane { 2 } else { 4 }))
}

/// Build the model for a job. Without ports it is the horn as it stands
/// (the baseline, throat drive only). Patch ports are marked on the wall;
/// real ports are cut through it (see `realgeo`).
pub fn build(horn: &Horn, job: &Job) -> Result<Built> {
    match (&job.ports, &job.chamber) {
        (None, None) => Ok(Built { model: horn.model.clone(), geometry: "none", port_area: 0.0, wall_fraction: 0.0, n_ports: 0, duct_volume: 0.0, chamber_volume: 0.0, duct_area: 0.0, cone_area: 0.0, cavity_h: 0.0, cavity_z_min: 0.0, cavity_r_max: 0.0 }),
        (None, Some(_)) => bail!("a chamber needs ports"),
        (Some(p), None) => {
            let (model, port_area, wall_fraction, n_ports) = mark_ports(horn, p)?;
            Ok(Built { model, geometry: "patch", port_area, wall_fraction, n_ports, duct_volume: 0.0, chamber_volume: 0.0, duct_area: 0.0, cone_area: 0.0, cavity_h: 0.0, cavity_z_min: 0.0, cavity_r_max: 0.0 })
        }
        (Some(p), Some(ch)) => crate::realgeo::build(horn, p, ch),
    }
}

type Cx = [f64; 2];

fn cx(v: C) -> Cx {
    [v.re, v.im]
}

#[derive(Clone, Debug, Serialize)]
pub struct Row {
    pub id: String,
    pub origin: String,
    /// "patch": the port is a patch of wall moving uniformly. "real": a duct and chamber, the cone moving.
    /// "none": the horn without ports (`ports` is null, and `field`, `z`, `power` hold only "throat").
    pub geometry: String,
    pub ports: Option<Ports>,
    pub chamber: Option<Chamber>,
    pub n_ports: usize,
    pub unknowns: usize,
    pub seconds: f64,
    pub threads: usize,
    /// Areas over the whole horn, mirror images included (m²).
    pub throat_area_m2: f64,
    pub port_area_m2: f64,
    /// Area of the driven midrange surface: the ports (patch) or the cones (real).
    pub mid_area_m2: f64,
    pub wall_fraction: f64,
    /// Real ports only: volume of one duct and one chamber (m³).
    pub duct_volume_m3: f64,
    pub chamber_volume_m3: f64,
    /// Real ports only: cross-section of one duct square to its axis, and area of one cone (m²).
    pub duct_area_m2: f64,
    pub cone_area_m2: f64,
    /// Real ports only: element size in the cavity, how far back the cavity reaches
    /// (from the throat plane; negative is behind it) and how far out from the axis (mm).
    pub cavity_h_mm: f64,
    pub cavity_z_min_mm: f64,
    pub cavity_r_max_mm: f64,
    pub freqs: Vec<f64>,
    /// Observation angles from the axis (deg), the same in both planes.
    pub angles_deg: Vec<f64>,
    pub radius_m: f64,
    /// Pressure at `radius_m` per unit volume velocity (Pa per m³/s), as [re, im]:
    /// field[drive]["h" | "v"][frequency][angle], drive = "throat" | "mid".
    pub field: serde_json::Value,
    /// Mean pressure over surface a per unit volume velocity of surface b (Pa·s/m³):
    /// z[a][b][frequency], a, b = "throat" | "mid".
    pub z: serde_json::Value,
    /// Radiated power per squared volume velocity amplitude, each drive alone (W per (m³/s)²).
    pub power: serde_json::Value,
}

pub fn evaluate(horn: &Horn, job: &Job, freqs: &[f64], threads: usize) -> Result<Row> {
    let built = build(horn, job)?;
    let model = &built.model;
    let angles: Vec<f64> = (0..=18).map(|i| 5.0 * i as f64).collect();
    let na = angles.len();
    let mut points = arc(false, RADIUS_M, &angles);
    points.extend(arc(true, RADIUS_M, &angles));
    let (tags, names): (Vec<u32>, Vec<&str>) = if built.geometry == "none" { (vec![TAG_SOURCE], vec!["throat"]) } else { (vec![TAG_SOURCE, TAG_MID], vec!["throat", "mid"]) };
    let sw = sweep(model, &tags, points, freqs)?;
    let areas: Vec<f64> = tags.iter().map(|&t| model.tag_area(t)).collect();

    let mut field = serde_json::Map::new();
    let mut z = serde_json::Map::new();
    let mut power = serde_json::Map::new();
    for (b, name) in names.iter().enumerate() {
        // Each drive ran at 1 m/s over its surface: volume velocity = its area.
        let u = areas[b];
        let plane = |start: usize| -> Vec<Vec<Cx>> { sw.results.iter().map(|r| r[b].pressure_at_points[start..start + na].iter().map(|p| cx(*p / u)).collect()).collect() };
        field.insert((*name).into(), json!({ "h": plane(0), "v": plane(na) }));
        power.insert((*name).into(), json!(sw.results.iter().map(|r| r[b].radiated_power / (u * u)).collect::<Vec<f64>>()));
    }
    for (a, an) in names.iter().enumerate() {
        let mut row = serde_json::Map::new();
        for (b, bn) in names.iter().enumerate() {
            let v: Vec<Cx> = sw
                .results
                .iter()
                .map(|r| {
                    let f = r[b].force_by_tag.get(&tags[a]).copied().unwrap_or(C::new(0.0, 0.0));
                    cx(f / (areas[a] * areas[b]))
                })
                .collect();
            row.insert((*bn).into(), json!(v));
        }
        z.insert((*an).into(), serde_json::Value::Object(row));
    }

    Ok(Row {
        id: job.id.clone(),
        origin: job.origin.clone(),
        geometry: built.geometry.into(),
        ports: job.ports,
        chamber: job.chamber,
        n_ports: built.n_ports,
        unknowns: sw.unknowns,
        seconds: sw.seconds,
        threads,
        throat_area_m2: areas[0],
        port_area_m2: built.port_area,
        mid_area_m2: areas.get(1).copied().unwrap_or(0.0),
        wall_fraction: built.wall_fraction,
        duct_volume_m3: built.duct_volume,
        chamber_volume_m3: built.chamber_volume,
        duct_area_m2: built.duct_area,
        cone_area_m2: built.cone_area,
        cavity_h_mm: built.cavity_h * 1e3,
        cavity_z_min_mm: built.cavity_z_min * 1e3,
        cavity_r_max_mm: built.cavity_r_max * 1e3,
        freqs: freqs.to_vec(),
        angles_deg: angles,
        radius_m: RADIUS_M,
        field: serde_json::Value::Object(field),
        z: serde_json::Value::Object(z),
        power: serde_json::Value::Object(power),
    })
}

pub struct Args {
    pub jobs: PathBuf,
    pub out: PathBuf,
    pub points: PathBuf,
    pub design_id: String,
    /// Element sizes (mm): throat, mouth, outer body, rear.
    pub sizing: [f64; 4],
    /// Thickness of the horn wall in the model (mm); 0 keeps the design's own.
    pub wall_mm: f64,
    /// Thickness of the body behind the throat plane in the model (mm); 0 keeps the design's own.
    pub rear_mm: f64,
    pub fmin: f64,
    pub fmax: f64,
    pub nf: usize,
    /// Core-seconds this batch may spend (solve seconds × threads).
    pub budget_s: f64,
    pub study: String,
    pub ledger: PathBuf,
    /// Build every job's mesh and print what it is, or why it was rejected, without solving.
    pub dry_run: bool,
}

pub fn threads() -> usize {
    std::env::var("RAYON_NUM_THREADS").ok().and_then(|v| v.parse().ok()).filter(|&n| n > 0).unwrap_or_else(|| std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1))
}

pub fn load_horn(points: &Path, design_id: &str, sizing: [f64; 4], wall_mm: f64, rear_mm: f64) -> Result<Horn> {
    let mut design = load_design(points, design_id)?;
    if wall_mm > 0.0 {
        design.print.wall = wall_mm;
    }
    if rear_mm > 0.0 {
        design.print.rear_thickness = rear_mm;
    }
    let sizing = MeshSizing { throat: sizing[0], mouth: sizing[1], baffle: sizing[2], rear: sizing[3], lens: 8.0 };
    Horn::new(design, &sizing)
}

/// Core-seconds already in the ledger, all studies together.
pub fn ledger_total(ledger: &Path) -> f64 {
    let Ok(text) = std::fs::read_to_string(ledger) else { return 0.0 };
    text.lines().filter_map(|l| serde_json::from_str::<serde_json::Value>(l).ok()).map(|v| v["core_seconds"].as_f64().unwrap_or(0.0)).sum()
}

pub fn run(args: Args) -> Result<()> {
    let horn = load_horn(&args.points, &args.design_id, args.sizing, args.wall_mm, args.rear_mm)?;
    let freqs = geomspace(args.fmin, args.fmax, args.nf);
    let threads = threads();
    let text = std::fs::read_to_string(&args.jobs).with_context(|| format!("reading {}", args.jobs.display()))?;
    let jobs: Vec<Job> = text.lines().filter(|l| !l.trim().is_empty()).map(serde_json::from_str).collect::<Result<_, _>>().context("parsing jobs")?;
    if args.dry_run {
        // One JSON object per job on stdout; nothing is solved, written or charged.
        for job in &jobs {
            let v = match build(&horn, job) {
                Ok(b) => json!({
                    "id": job.id, "ok": true, "geometry": b.geometry, "unknowns": b.model.triangles.len(), "n_ports": b.n_ports,
                    "port_area_cm2": b.port_area * 1e4, "wall_fraction": b.wall_fraction,
                    "duct_area_cm2": b.duct_area * 1e4, "cone_area_cm2": b.cone_area * 1e4,
                    "duct_volume_cm3": b.duct_volume * 1e6, "chamber_volume_cm3": b.chamber_volume * 1e6,
                    "cavity_h_mm": b.cavity_h * 1e3, "cavity_z_min_mm": b.cavity_z_min * 1e3, "cavity_r_max_mm": b.cavity_r_max * 1e3,
                }),
                Err(e) => json!({ "id": job.id, "ok": false, "error": format!("{e:#}") }),
            };
            println!("{v}");
        }
        return Ok(());
    }
    if let Some(dir) = args.out.parent() {
        std::fs::create_dir_all(dir)?;
    }
    if let Some(dir) = args.ledger.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let mut out = std::fs::OpenOptions::new().create(true).append(true).open(&args.out)?;
    let mut ledger = std::fs::OpenOptions::new().create(true).append(true).open(&args.ledger)?;
    let mut spent = 0.0;
    let mut last = 0.0;
    for (i, job) in jobs.iter().enumerate() {
        if spent + last > args.budget_s {
            eprintln!("budget: {spent:.0} of {:.0} core-seconds spent, {} jobs not run", args.budget_s, jobs.len() - i);
            break;
        }
        match evaluate(&horn, job, &freqs, threads) {
            Ok(r) => {
                last = r.seconds * threads as f64;
                spent += last;
                let p = r.ports.unwrap_or(Ports { x: 0.0, length: 0.0, width: 0.0, angle_deg: 0.0 });
                eprintln!(
                    "{:>12} {:<5} x {:>4.0} mm {:>2.0}×{:<2.0} at {:>2.0}°  {} ports {:>5.1} cm²  N {:>4} {:>5.1}s  ({spent:.0}/{:.0} core-s)",
                    r.id,
                    r.geometry,
                    p.x,
                    p.length,
                    p.width,
                    p.angle_deg,
                    r.n_ports,
                    r.port_area_m2 * 1e4,
                    r.unknowns,
                    r.seconds,
                    args.budget_s
                );
                writeln!(out, "{}", serde_json::to_string(&r)?)?;
                writeln!(ledger, "{}", json!({ "study": args.study, "id": r.id, "geometry": r.geometry, "unknowns": r.unknowns, "frequencies": freqs.len(), "seconds": r.seconds, "threads": threads, "core_seconds": last }))?;
            }
            Err(e) => eprintln!("{:>12} rejected: {e:#}", job.id),
        }
    }
    eprintln!("{}: {spent:.0} core-seconds this batch, {:.0} in the ledger", args.study, ledger_total(&args.ledger));
    Ok(())
}

/// The horn's wall and outer shell in the two principal planes, for drawing
/// and for checking that a driver fits: (distance from the throat, distance
/// from the axis) in mm.
pub fn horn_profile(points: &Path, design_id: &str, sizing: [f64; 4], wall_mm: f64, rear_mm: f64, out: &Path) -> Result<()> {
    let horn = load_horn(points, design_id, sizing, wall_mm, rear_mm)?;
    let m = &horn.model;
    let depth = horn.design.depth * 1e-3;
    let line = |tag: u32, axis: usize| -> Vec<[f64; 2]> {
        let other = 1 - axis;
        let mut pts: Vec<[f64; 2]> = Vec::new();
        for (i, t) in m.triangles.iter().enumerate() {
            if m.tags[i] != tag {
                continue;
            }
            for &v in t {
                let p = m.vertices[v as usize];
                if p[other].abs() < 1e-9 {
                    pts.push([(p[2] + depth) * 1e3, p[axis] * 1e3]);
                }
            }
        }
        pts.sort_by(|a, b| a[0].total_cmp(&b[0]).then(a[1].total_cmp(&b[1])));
        pts.dedup_by(|a, b| (a[0] - b[0]).abs() < 1e-6 && (a[1] - b[1]).abs() < 1e-6);
        pts
    };
    let d = &horn.design;
    let v = json!({
        "design": design_id,
        "depth_mm": d.depth,
        "mouth_mm": [d.rim.width, d.rim.height],
        "throat_diameter_mm": d.throat.diameter,
        "coverage_deg": [d.profile.coverage_h_deg, d.profile.coverage_v_deg],
        "wall_mm": d.print.wall,
        "rear_mm": d.rear_thickness(),
        "unknowns": m.triangles.len(),
        // (z from the throat, x) of the side wall in the horizontal plane and (z, y) of the top wall in the vertical plane
        "wall_h": line(TAG_HORN, 0),
        "wall_v": line(TAG_HORN, 1),
        "outer_h": line(TAG_ENCLOSURE, 0),
        "outer_v": line(TAG_ENCLOSURE, 1),
    });
    if let Some(dir) = out.parent() {
        std::fs::create_dir_all(dir)?;
    }
    std::fs::write(out, serde_json::to_string(&v)?)?;
    eprintln!("wrote {}", out.display());
    Ok(())
}

/// Write one job's reduced model for inspection and drawing: vertices in mm
/// with z measured from the throat, triangles and tags.
pub fn mesh_dump(points: &Path, design_id: &str, sizing: [f64; 4], wall_mm: f64, rear_mm: f64, job: &str, out: &Path) -> Result<()> {
    let horn = load_horn(points, design_id, sizing, wall_mm, rear_mm)?;
    let job: Job = serde_json::from_str(job).context("parsing the job")?;
    let built = build(&horn, &job)?;
    let m = &built.model;
    let depth = horn.design.depth;
    let vertices: Vec<[f64; 3]> = m.vertices.iter().map(|v| [v[0] * 1e3, v[1] * 1e3, v[2] * 1e3 + depth]).collect();
    let v = json!({
        "design": design_id,
        "id": job.id,
        "geometry": built.geometry,
        "symmetry": "xy",
        "tags": { "horn": TAG_HORN, "throat": TAG_SOURCE, "outer": TAG_ENCLOSURE, "mid": TAG_MID, "cavity": crate::realgeo::TAG_CAVITY },
        "n_ports": built.n_ports,
        "port_area_cm2": built.port_area * 1e4,
        "duct_area_cm2": built.duct_area * 1e4,
        "cone_area_cm2": built.cone_area * 1e4,
        "duct_volume_cm3": built.duct_volume * 1e6,
        "chamber_volume_cm3": built.chamber_volume * 1e6,
        "cavity_h_mm": built.cavity_h * 1e3,
        "cavity_z_min_mm": built.cavity_z_min * 1e3,
        "cavity_r_max_mm": built.cavity_r_max * 1e3,
        // Solid volume of the whole body, mirror images included.
        "solid_volume_cm3": 4.0 * crate::realgeo::reduced_volume(m) * 1e6,
        "vertices_mm": vertices,
        "triangles": m.triangles,
        "triangle_tags": m.tags,
    });
    if let Some(dir) = out.parent() {
        std::fs::create_dir_all(dir)?;
    }
    std::fs::write(out, serde_json::to_string(&v)?)?;
    eprintln!(
        "wrote {}: {} triangles, {} ports {:.2} cm², duct {:.2} cm³, chamber {:.2} cm³",
        out.display(),
        m.triangles.len(),
        built.n_ports,
        built.port_area * 1e4,
        built.duct_volume * 1e6,
        built.chamber_volume * 1e6
    );
    Ok(())
}
