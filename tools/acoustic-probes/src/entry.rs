//! Probe 4: bring the midrange in through the wall of an existing horn.
//!
//! A horn that already controls directivity can carry a second band: small
//! midrange drivers firing through ports in the wall near the throat see
//! the same flare, so they gain level from it and radiate from nearly the
//! same place as the compression driver. The catch is the reflection off
//! the throat, which notches the midrange where the port is a quarter
//! wavelength from it.
//!
//! This probe takes a horn from a published search, marks patches of its
//! wall as ports, and solves the throat and the ports from one
//! factorisation per frequency. For each port position it reports the
//! midrange gain, how high the midrange reaches before the notch, how far
//! apart in time the two sources are, and how well they sum off axis.

use std::io::Write as _;

use anyhow::{bail, Context, Result};
use horn_bem::{Complex64 as C, Symmetry};
use horn_geometry::waveguide::{symmetry::Symmetry as WgSymmetry, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, MeshSizing, TAG_HORN, TAG_SOURCE};
use horn_score::waveguide::beamwidth;
use serde::Serialize;
use serde_json::json;

use crate::bem::{arc, half_space_reference, sweep, Model};
use crate::num::{band_mean, band_range, compass_search, db, geomspace, Rng};
use crate::wg::delay_position;

pub const TAG_PORT: u32 = 8;
const RADIUS_M: f64 = 2.0;
/// The band the midrange has to cover to meet a DE250 at about 1.6 kHz.
const MID_BAND: (f64, f64) = (500.0, 1600.0);

/// Where the ports sit on the wall.
#[derive(Clone, Copy, Debug, Serialize)]
pub struct Ports {
    /// Port centre, distance from the throat along the axis (mm).
    pub x: f64,
    /// Port length along the axis (mm).
    pub length: f64,
    /// Port width round the wall (mm).
    pub width: f64,
    /// true: in the top and bottom walls; false: in the side walls.
    pub vertical: bool,
}

#[derive(Clone, Debug, Serialize)]
pub struct Row {
    pub id: String,
    pub origin: String,
    pub knobs: Vec<f64>,
    pub ports: Ports,
    pub unknowns: usize,
    pub seconds: f64,
    /// Area of the two ports together (cm²).
    pub port_area_cm2: f64,
    /// Share of the horn wall the ports take in the stretch of horn they sit in (0..1).
    pub wall_fraction: f64,
    /// Mean on-axis level of the ports over 500 Hz–1.6 kHz re the same volume velocity on an infinite baffle (dB).
    pub mid_gain_db: f64,
    /// Largest minus smallest level over that band (dB).
    pub mid_range_db: f64,
    /// First frequency above 700 Hz where the ports fall 6 dB below their 500–1000 Hz mean (Hz; NaN if never).
    pub mid_top_hz: f64,
    /// Ports minus throat, on-axis delay as a distance, 900–1400 Hz (mm; positive = the ports are in front).
    pub offset_mm: f64,
    /// Worst loss of the in-phase sum of both sources inside the coverage window, per crossover frequency (dB).
    pub sum_loss_db: Vec<f64>,
    /// Beamwidth H, V of the ports and of the throat at each crossover frequency (deg).
    pub beamwidth_mid: Vec<[f64; 2]>,
    pub beamwidth_throat: Vec<[f64; 2]>,
    pub crossovers_hz: Vec<f64>,
    pub freqs: Vec<f64>,
    pub mid_db: Vec<f64>,
    pub throat_db: Vec<f64>,
    pub mid_delay_mm: Vec<f64>,
    pub throat_delay_mm: Vec<f64>,
}

pub struct Horn {
    pub design: WaveguideDesign,
    pub model: Model,
}

impl Horn {
    pub fn new(design: WaveguideDesign, sizing: &MeshSizing) -> Result<Self> {
        if let Err(e) = design.validate() {
            bail!("invalid design: {}", e.join("; "));
        }
        let m = bem_body(&design, sizing);
        let symmetry = match m.symmetry {
            WgSymmetry::Xy => Symmetry::XY,
            other => bail!("the probe needs a design with both mirror planes, not {other:?}"),
        };
        let model = Model::from_mm(&m.vertices, m.triangles.clone(), m.tags.clone(), symmetry, [0.0, 0.0, -design.depth]);
        Ok(Self { design, model })
    }

    /// The horn with two ports marked on its wall, their total area (m²) and
    /// the share of the wall they take over their own length of horn.
    pub fn with_ports(&self, p: &Ports) -> Result<(Model, f64, f64)> {
        let mut model = self.model.clone();
        let depth = self.design.depth * 1e-3;
        let (x, half_len, half_w) = (p.x * 1e-3, 0.5 * p.length * 1e-3, 0.5 * p.width * 1e-3);
        let n = model.retag(TAG_HORN, TAG_PORT, |c| {
            let along = c[2] + depth; // from the throat
            let r = c[0].hypot(c[1]);
            // Arc distance from the wall's centre line: the x axis (side walls) or the y axis (top and bottom).
            let theta = if p.vertical { c[0].atan2(c[1]) } else { c[1].atan2(c[0]) };
            (along - x).abs() <= half_len && r * theta.abs() <= half_w
        });
        if n < 3 {
            bail!("the port covers only {n} wall elements");
        }
        // Two ports: the quarter model holds half of one.
        let area = model.tag_area(TAG_PORT);
        let band: f64 = (0..model.triangles.len())
            .filter(|&i| (model.tags[i] == TAG_HORN || model.tags[i] == TAG_PORT) && (model.centroid(i)[2] + depth - x).abs() <= half_len)
            .map(|i| model.area(i))
            .sum::<f64>()
            * model.symmetry.factor();
        Ok((model, area, area / band.max(1e-12)))
    }
}

/// First frequency above `from` where `y` falls below `limit`, interpolated in log frequency.
fn first_below(f: &[f64], y: &[f64], from: f64, limit: f64) -> f64 {
    for i in 1..f.len() {
        if f[i] > from && y[i] < limit && y[i - 1] >= limit {
            let t = (limit - y[i - 1]) / (y[i] - y[i - 1]);
            return f[i - 1] * (f[i] / f[i - 1]).powf(t);
        }
    }
    f64::NAN
}

pub fn evaluate(horn: &Horn, ports: &Ports, id: &str, origin: &str, knobs: &[f64], freqs: &[f64]) -> Result<Row> {
    let (model, port_area, wall_fraction) = horn.with_ports(ports)?;
    let angles: Vec<f64> = (-12..=12).map(|i| 7.5 * i as f64).collect();
    let na = angles.len();
    let mut points = arc(false, RADIUS_M, &angles);
    points.extend(arc(true, RADIUS_M, &angles));
    let sw = sweep(&model, &[TAG_SOURCE, TAG_PORT], points, freqs)?;
    let i0 = na / 2;
    let (throat_axis, mid_axis) = (sw.at(0, i0), sw.at(1, i0));
    let throat_area = model.tag_area(TAG_SOURCE);
    let level = |p: &[C], u: f64| -> Vec<f64> { p.iter().zip(freqs).map(|(p, f)| db(p.norm() / half_space_reference(*f, u, RADIUS_M))).collect() };
    let (throat_db, mid_db) = (level(&throat_axis, throat_area), level(&mid_axis, port_area));
    let z_ref = -0.5 * horn.design.depth * 1e-3;
    let to_mm = |v: Vec<f64>| -> Vec<f64> { v.into_iter().map(|z| z * 1e3).collect() };
    let throat_delay = to_mm(delay_position(&throat_axis, freqs, RADIUS_M, z_ref));
    let mid_delay = to_mm(delay_position(&mid_axis, freqs, RADIUS_M, z_ref));
    let offset: Vec<f64> = mid_delay.iter().zip(&throat_delay).map(|(m, t)| m - t).collect();

    // At each candidate crossover: the two sources level-matched and in phase on axis, as a
    // crossover would leave them. Off axis they stay in phase only if they share a wavefront.
    let crossovers = [1000.0, 1250.0, 1600.0];
    let window = [horn.design.profile.coverage_h_deg / 2.0, horn.design.profile.coverage_v_deg / 2.0];
    let (mut sum_loss, mut bw_mid, mut bw_throat, mut used) = (vec![], vec![], vec![], vec![]);
    for fc in crossovers {
        let i = (0..freqs.len()).min_by(|&a, &b| (freqs[a] / fc).ln().abs().total_cmp(&(freqs[b] / fc).ln().abs())).unwrap();
        used.push(freqs[i]);
        let mut worst: f64 = 0.0;
        let mut bm = [0.0; 2];
        let mut bt = [0.0; 2];
        for (plane, start) in [(0usize, 0usize), (1, na)] {
            let t: Vec<C> = (0..na).map(|j| sw.results[i][0].pressure_at_points[start + j] / throat_axis[i]).collect();
            let m: Vec<C> = (0..na).map(|j| sw.results[i][1].pressure_at_points[start + j] / mid_axis[i]).collect();
            for j in 0..na {
                if angles[j].abs() <= window[plane] + 1e-9 {
                    worst = worst.min(db((t[j] + m[j]).norm() / (t[j].norm() + m[j].norm())));
                }
            }
            let norm_db = |v: &[C]| -> Vec<f64> { v.iter().map(|x| db(x.norm())).collect() };
            bt[plane] = beamwidth(&norm_db(&t), &angles);
            bm[plane] = beamwidth(&norm_db(&m), &angles);
        }
        sum_loss.push(worst);
        bw_mid.push(bm);
        bw_throat.push(bt);
    }

    let passband = band_mean(freqs, &mid_db, 500.0, 1000.0);
    Ok(Row {
        id: id.into(),
        origin: origin.into(),
        knobs: knobs.to_vec(),
        ports: *ports,
        unknowns: sw.unknowns,
        seconds: sw.seconds,
        port_area_cm2: port_area * 1e4,
        wall_fraction,
        mid_gain_db: band_mean(freqs, &mid_db, MID_BAND.0, MID_BAND.1),
        mid_range_db: band_range(freqs, &mid_db, MID_BAND.0, MID_BAND.1),
        mid_top_hz: first_below(freqs, &mid_db, 700.0, passband - 6.0),
        offset_mm: band_mean(freqs, &offset, 900.0, 1400.0),
        sum_loss_db: sum_loss,
        beamwidth_mid: bw_mid,
        beamwidth_throat: bw_throat,
        crossovers_hz: used,
        freqs: freqs.to_vec(),
        mid_db,
        throat_db,
        mid_delay_mm: mid_delay,
        throat_delay_mm: throat_delay,
    })
}

/// Lower is better: a loud, even midrange up to the crossover, from ports
/// that leave the compression driver most of its wall (at most 30 % of the
/// wall where they sit) and are large enough to pass a midrange driver's
/// output (at least 12 cm² together).
pub fn objective(r: &Row) -> f64 {
    -r.mid_gain_db + 0.5 * r.mid_range_db + 20.0 * (r.wall_fraction - 0.30).max(0.0) + 0.5 * (12.0 - r.port_area_cm2).max(0.0)
}

pub struct Args {
    pub out: std::path::PathBuf,
    pub points: std::path::PathBuf,
    pub design_id: String,
    pub local: usize,
    pub seed: u64,
}

const KNOBS: [(&str, f64, f64); 3] = [("x", 12.0, 85.0), ("length", 12.0, 40.0), ("width", 10.0, 60.0)];

fn build(x: &[f64], vertical: bool) -> Ports {
    let v: Vec<f64> = KNOBS.iter().zip(x).map(|((_, lo, hi), u)| lo + (hi - lo) * u).collect();
    Ports { x: v[0], length: v[1], width: v[2], vertical }
}

pub fn load_design(points: &std::path::Path, id: &str) -> Result<WaveguideDesign> {
    let text = std::fs::read_to_string(points).with_context(|| format!("reading {}", points.display()))?;
    let all: Vec<serde_json::Value> = serde_json::from_str(&text)?;
    let hit = all.iter().find(|p| p["id"] == id).with_context(|| format!("no design {id} in {}", points.display()))?;
    Ok(serde_json::from_value(hit["design"].clone())?)
}

pub fn run(args: Args) -> Result<()> {
    std::fs::create_dir_all(&args.out)?;
    let horn = Horn::new(load_design(&args.points, &args.design_id)?, &MeshSizing::quick())?;
    let freqs = geomspace(250.0, 4000.0, 26);
    let mut rng = Rng::new(args.seed);
    let mut log = std::fs::File::create(args.out.join("rows.jsonl"))?;
    let mut rows: Vec<Row> = Vec::new();
    let mut solve = |id: &str, origin: &str, p: &Ports, x: &[f64], rows: &mut Vec<Row>| -> Option<usize> {
        match evaluate(&horn, p, id, origin, x, &freqs) {
            Ok(r) => {
                eprintln!(
                    "{id:>10} {origin:<7} {} x {:>4.0} mm {:>2.0}×{:<2.0} {:>4.1} cm² ({:>2.0}% of wall)  N {:>4} {:>4.1}s  gain {:>5.1} dB ±{:>4.1}  top {:>5.0} Hz  offset {:>6.1} mm  sum loss {:?}",
                    if p.vertical { "V" } else { "H" },
                    p.x,
                    p.length,
                    p.width,
                    r.port_area_cm2,
                    100.0 * r.wall_fraction,
                    r.unknowns,
                    r.seconds,
                    r.mid_gain_db,
                    0.5 * r.mid_range_db,
                    r.mid_top_hz,
                    r.offset_mm,
                    r.sum_loss_db.iter().map(|x| (x * 10.0).round() / 10.0).collect::<Vec<_>>()
                );
                writeln!(log, "{}", serde_json::to_string(&r).unwrap()).ok();
                rows.push(r);
                Some(rows.len() - 1)
            }
            Err(e) => {
                eprintln!("{id:>10} {origin:<7} rejected: {e:#}");
                None
            }
        }
    };

    // Grid: port position along the horn, on the side walls and on the top and bottom walls.
    for vertical in [false, true] {
        for (i, x) in [14.0, 22.0, 30.0, 38.0, 47.0, 57.0, 68.0, 80.0].iter().enumerate() {
            let p = Ports { x: *x, length: 24.0, width: 40.0, vertical };
            let u: Vec<f64> = [p.x, p.length, p.width].iter().zip(KNOBS).map(|(v, (_, lo, hi))| (v - lo) / (hi - lo)).collect();
            solve(&format!("{}-{}", if vertical { "V" } else { "H" }, i + 1), "grid", &p, &u, &mut rows);
        }
    }

    // Refine position and port size from the best grid point of each wall.
    for vertical in [false, true] {
        let Some(start) = (0..rows.len()).filter(|&i| rows[i].ports.vertical == vertical).min_by(|&a, &b| objective(&rows[a]).total_cmp(&objective(&rows[b]))) else { continue };
        let (x0, f0) = (rows[start].knobs.clone(), objective(&rows[start]));
        let name = if vertical { "localV" } else { "localH" };
        let mut count = 0;
        let (_, best, used) = compass_search(&x0, f0, 0.12, args.local / 2, &mut rng, |x| {
            count += 1;
            solve(&format!("{name}-{count:02}"), name, &build(x, vertical), x, &mut rows).map(|i| objective(&rows[i]))
        });
        eprintln!("{name}: {f0:.2} → {best:.2} in {used} solves");
    }

    let best = rows.iter().min_by(|a, b| objective(a).total_cmp(&objective(b))).map(|r| r.id.clone());
    let summary = json!({
        "probe": "entry",
        "design": args.design_id,
        "depth_mm": horn.design.depth,
        "mouth_mm": [horn.design.rim.width, horn.design.rim.height],
        "mid_band_hz": [MID_BAND.0, MID_BAND.1],
        "designs": rows.len(),
        "solve_seconds": rows.iter().map(|r| r.seconds).sum::<f64>(),
        "best": best,
    });
    std::fs::write(args.out.join("summary.json"), serde_json::to_string_pretty(&summary)?)?;
    eprintln!("wrote {}", args.out.display());
    Ok(())
}

/// Re-solve named rows on the studio's Full mesh and print what moved.
pub fn check(out: &std::path::Path, points: &std::path::Path, design_id: &str, ids: &[String]) -> Result<()> {
    let horn = Horn::new(load_design(points, design_id)?, &MeshSizing::full())?;
    let text = std::fs::read_to_string(out.join("rows.jsonl"))?;
    let freqs = geomspace(250.0, 4000.0, 26);
    let mut log = std::fs::File::create(out.join("check.jsonl"))?;
    for line in text.lines() {
        let v: serde_json::Value = serde_json::from_str(line)?;
        let id = v["id"].as_str().unwrap_or_default().to_string();
        if !ids.contains(&id) {
            continue;
        }
        let p = &v["ports"];
        let ports = Ports { x: p["x"].as_f64().unwrap(), length: p["length"].as_f64().unwrap(), width: p["width"].as_f64().unwrap(), vertical: p["vertical"].as_bool().unwrap() };
        let r = evaluate(&horn, &ports, &id, "check", &[], &freqs)?;
        let was = |k: &str| v[k].as_f64().unwrap_or(f64::NAN);
        eprintln!(
            "{id:>10} full mesh N {:>4} {:>5.1}s  area {:.1} cm² (was {:.1})  gain {:.2} dB (was {:.2})  range {:.2} (was {:.2})  top {:.0} Hz (was {:.0})  offset {:.1} mm (was {:.1})  sum loss {:?}",
            r.unknowns,
            r.seconds,
            r.port_area_cm2,
            was("port_area_cm2"),
            r.mid_gain_db,
            was("mid_gain_db"),
            r.mid_range_db,
            was("mid_range_db"),
            r.mid_top_hz,
            was("mid_top_hz"),
            r.offset_mm,
            was("offset_mm"),
            r.sum_loss_db.iter().map(|x| (x * 10.0).round() / 10.0).collect::<Vec<_>>()
        );
        writeln!(log, "{}", serde_json::to_string(&r)?)?;
    }
    Ok(())
}
