//! Probe 3: quarter-wave trenches in the baffle around a driver.
//!
//! Antenna engineers cut "choke rings" round an aperture to stop current
//! running along the ground plane to its edge. The acoustic counterpart is
//! an annular trench in the baffle: at the frequency where it is a quarter
//! wavelength deep its mouth is a pressure release, and near that frequency
//! it re-radiates with a phase set by its depth. The question is whether a
//! few such rings can cancel the ripple that a baffle edge puts on a
//! tweeter's response, as an alternative to a large edge radius.
//!
//! The model is a body of revolution: a flat piston in the end of a
//! cylinder, with trenches of chosen radius, width and depth. A trench
//! opens straight forward, so it comes out of a two-part mould.

use std::f64::consts::PI;
use std::io::Write as _;

use anyhow::{bail, Result};
use horn_bem::Symmetry;
use horn_mesh::loft::{LoftMesh, Station, ThetaRange};
use horn_mesh::quality::edge_report;
use serde::Serialize;
use serde_json::json;

use crate::bem::{arc, half_space_reference, sweep, Model};
use crate::num::{compass_search, db, geomspace, latin_hypercube, ripple_db, Rng};

pub const TAG_BODY: u32 = 3;
pub const TAG_PISTON: u32 = 2;
pub const TAG_TRENCH: u32 = 8;

/// One annular trench: inner radius, width and depth (mm).
#[derive(Clone, Copy, Debug, Serialize)]
pub struct Ring {
    pub radius: f64,
    pub width: f64,
    pub depth: f64,
}

#[derive(Clone, Debug, Serialize)]
pub struct Baffle {
    /// Piston radius (mm).
    pub piston: f64,
    /// Baffle (cylinder) radius (mm).
    pub radius: f64,
    /// Cabinet depth (mm).
    pub depth: f64,
    /// Front edge radius (mm).
    pub edge: f64,
    pub rings: Vec<Ring>,
}

/// One node of the meridian: radius, height, the element size there, and
/// the tag of the surface that ends at it.
#[derive(Clone, Copy)]
struct Node {
    r: f64,
    z: f64,
    h: f64,
    tag: u32,
}

/// Revolve a meridian (first and last node on the axis) through a quarter turn.
fn revolve(nodes: &[Node]) -> LoftMesh {
    let range = ThetaRange::open(0.0, 0.5 * PI);
    let mut m = LoftMesh::new();
    let station = |m: &mut LoftMesh, r: f64, z: f64, h: f64| -> Station {
        if r < 1e-6 {
            m.pole([0.0, 0.0, z])
        } else {
            m.ring(range, h, 2, |t| [r * t.cos(), r * t.sin(), z])
        }
    };
    let mut prev = station(&mut m, nodes[0].r, nodes[0].z, nodes[0].h);
    for w in nodes.windows(2) {
        let (a, b) = (w[0], w[1]);
        let len = (b.r - a.r).hypot(b.z - a.z);
        let n = ((len / (0.5 * (a.h + b.h))).round() as usize).max(1);
        for i in 1..=n {
            let u = i as f64 / n as f64;
            let next = station(&mut m, a.r + (b.r - a.r) * u, a.z + (b.z - a.z) * u, a.h + (b.h - a.h) * u);
            m.stitch(&prev, &next, range, b.tag);
            prev = next;
        }
    }
    m.orient_outward();
    m
}

impl Baffle {
    /// Rings sorted outward, or why the layout cannot be built.
    fn checked_rings(&self) -> Result<Vec<Ring>> {
        let mut rings: Vec<Ring> = self.rings.iter().copied().filter(|r| r.depth >= 3.0).collect();
        rings.sort_by(|a, b| a.radius.total_cmp(&b.radius));
        let mut inner = self.piston + 4.0;
        for r in &rings {
            if r.radius < inner {
                bail!("ring at {:.0} mm overlaps what is inside it", r.radius);
            }
            inner = r.radius + r.width + 4.0;
        }
        if inner > self.radius - self.edge.max(2.0) {
            bail!("rings run into the baffle edge");
        }
        if rings.iter().any(|r| r.depth > self.depth - 20.0) {
            bail!("a ring is deeper than the cabinet");
        }
        Ok(rings)
    }

    /// Quarter model in millimetres, baffle plane at z = 0, with element size `h` on the front.
    pub fn mesh(&self, h: f64) -> Result<LoftMesh> {
        let rings = self.checked_rings()?;
        let hp = h.min(self.piston / 2.0);
        let mut nodes = vec![Node { r: 0.0, z: 0.0, h: hp, tag: TAG_PISTON }, Node { r: self.piston, z: 0.0, h: hp, tag: TAG_PISTON }];
        for r in &rings {
            // At least two elements down a wall, but never finer than 4 mm: a shallow trench
            // would otherwise cost more unknowns than the rest of the baffle.
            let hw = h.min((r.depth / 2.0).max(4.0));
            nodes.push(Node { r: r.radius, z: 0.0, h: hw, tag: TAG_BODY });
            nodes.push(Node { r: r.radius, z: -r.depth, h: hw.min(r.width), tag: TAG_TRENCH });
            nodes.push(Node { r: r.radius + r.width, z: -r.depth, h: hw.min(r.width), tag: TAG_TRENCH });
            nodes.push(Node { r: r.radius + r.width, z: 0.0, h: hw, tag: TAG_TRENCH });
        }
        let e = self.edge.max(0.0);
        nodes.push(Node { r: self.radius - e, z: 0.0, h, tag: TAG_BODY });
        if e > 0.5 {
            let n = ((0.5 * PI * e / h).ceil() as usize).max(2);
            for i in 1..=n {
                let phi = 0.5 * PI * i as f64 / n as f64;
                nodes.push(Node { r: self.radius - e + e * phi.sin(), z: -e * (1.0 - phi.cos()), h, tag: TAG_BODY });
            }
        }
        // Coarser away from the front: the side and back only shape the diffraction.
        let (side, back) = (2.2 * h, 4.0 * h);
        nodes.push(Node { r: self.radius, z: -0.35 * self.depth, h: side, tag: TAG_BODY });
        nodes.push(Node { r: self.radius, z: -self.depth, h: back, tag: TAG_BODY });
        nodes.push(Node { r: 0.0, z: -self.depth, h: back, tag: TAG_BODY });
        let m = revolve(&nodes);
        let rep = edge_report(&m.vertices, &m.triangles, Some(horn_geometry::waveguide::Symmetry::Xy));
        if !rep.is_closed() {
            bail!("mesh is not closed: {rep:?}");
        }
        Ok(m)
    }
}

const RADIUS_M: f64 = 2.0;
const BAND: (f64, f64) = (900.0, 8000.0);

#[derive(Clone, Debug, Serialize)]
pub struct Row {
    pub id: String,
    pub origin: String,
    pub knobs: Vec<f64>,
    pub baffle: Baffle,
    pub unknowns: usize,
    pub seconds: f64,
    /// The objective: RMS of the ripple at 0, 15, 30 and 45° (dB).
    pub ripple_db: f64,
    pub ripple_axis_db: f64,
    pub ripple_60_db: f64,
    /// Ripple of the radiated power (dB).
    pub ripple_power_db: f64,
    /// Mean level 0–30° over 1.5–3 kHz re the piston on an infinite baffle (dB).
    pub level_xo_db: f64,
    pub freqs: Vec<f64>,
    pub angles: Vec<f64>,
    /// Level re the piston on an infinite baffle, `[angle][frequency]` (dB).
    pub level_db: Vec<Vec<f64>>,
    pub power_db: Vec<f64>,
}

pub fn evaluate(b: &Baffle, id: &str, origin: &str, knobs: &[f64], freqs: &[f64], h: f64) -> Result<Row> {
    let m = b.mesh(h)?;
    let model = Model::from_mm(&m.vertices, m.triangles.clone(), m.tags.clone(), Symmetry::XY, [0.0; 3]);
    let angles: Vec<f64> = (0..=12).map(|i| 7.5 * i as f64).collect();
    let sw = sweep(&model, &[TAG_PISTON], arc(false, RADIUS_M, &angles), freqs)?;
    let u = model.tag_area(TAG_PISTON);
    let level_db: Vec<Vec<f64>> = (0..angles.len()).map(|j| sw.at(0, j).iter().zip(freqs).map(|(p, f)| db(p.norm() / half_space_reference(*f, u, RADIUS_M))).collect()).collect();
    // Power re a monopole of the same volume velocity on an infinite baffle: ρ c k² U² / 4π.
    let power_db: Vec<f64> = sw
        .results
        .iter()
        .zip(freqs)
        .map(|(r, f)| {
            let k = 2.0 * PI * f / crate::bem::C0;
            0.5 * db(r[0].radiated_power / (crate::bem::RHO * crate::bem::C0 * k * k * u * u / (4.0 * PI)))
        })
        .collect();
    let at = |deg: f64| angles.iter().position(|a| (a - deg).abs() < 1e-9).unwrap();
    let rip = |deg: f64| ripple_db(freqs, &level_db[at(deg)], BAND.0, BAND.1);
    let window = [0.0, 15.0, 30.0, 45.0];
    let ripple = (window.iter().map(|&a| rip(a).powi(2)).sum::<f64>() / window.len() as f64).sqrt();
    let level_xo = {
        let idx: Vec<usize> = (0..freqs.len()).filter(|&i| freqs[i] >= 1500.0 && freqs[i] <= 3000.0).collect();
        let sum: f64 = idx.iter().map(|&i| [0.0, 15.0, 30.0].iter().map(|&a| level_db[at(a)][i]).sum::<f64>() / 3.0).sum();
        sum / idx.len().max(1) as f64
    };
    Ok(Row {
        id: id.into(),
        origin: origin.into(),
        knobs: knobs.to_vec(),
        baffle: b.clone(),
        unknowns: sw.unknowns,
        seconds: sw.seconds,
        ripple_db: ripple,
        ripple_axis_db: rip(0.0),
        ripple_60_db: rip(60.0),
        ripple_power_db: ripple_db(freqs, &power_db, BAND.0, BAND.1),
        level_xo_db: level_xo,
        freqs: freqs.to_vec(),
        angles,
        level_db,
        power_db,
    })
}

pub struct Args {
    pub out: std::path::PathBuf,
    pub samples: usize,
    pub local: usize,
    pub seed: u64,
    pub rings: usize,
    pub h: f64,
}

/// Per ring: radius (fraction of the free baffle), width and depth.
fn knob_ranges(base: &Baffle) -> [(f64, f64); 3] {
    [(base.piston + 6.0, base.radius - 22.0), (4.0, 12.0), (0.0, 60.0)]
}

fn build(base: &Baffle, x: &[f64]) -> Baffle {
    let k = knob_ranges(base);
    let rings = x.chunks(3).map(|c| Ring { radius: k[0].0 + (k[0].1 - k[0].0) * c[0], width: k[1].0 + (k[1].1 - k[1].0) * c[1], depth: k[2].0 + (k[2].1 - k[2].0) * c[2] }).collect();
    Baffle { rings, ..base.clone() }
}

pub fn run(args: Args) -> Result<()> {
    std::fs::create_dir_all(&args.out)?;
    let freqs = geomspace(700.0, 9000.0, 36);
    // A 1 in dome as a flat piston, centred in a 220 mm round baffle 250 mm deep: the worst
    // case for edge ripple, because every part of the edge is the same distance away.
    let base = Baffle { piston: 14.0, radius: 110.0, depth: 250.0, edge: 3.0, rings: vec![] };
    let mut rng = Rng::new(args.seed);
    let mut log = std::fs::File::create(args.out.join("rows.jsonl"))?;
    let mut rows: Vec<Row> = Vec::new();
    let mut solve = |id: &str, origin: &str, b: &Baffle, x: &[f64], rows: &mut Vec<Row>| -> Option<usize> {
        match evaluate(b, id, origin, x, &freqs, args.h) {
            Ok(r) => {
                let rings: Vec<String> = b.rings.iter().filter(|r| r.depth >= 3.0).map(|r| format!("r{:.0} w{:.0} d{:.0}", r.radius, r.width, r.depth)).collect();
                eprintln!(
                    "{id:>10} {origin:<9} N {:>4} {:>5.1}s ripple {:>5.2} dB (axis {:>5.2}, 60° {:>5.2}, power {:>5.2}) xo level {:>5.1}  edge {:.0}  {}",
                    r.unknowns,
                    r.seconds,
                    r.ripple_db,
                    r.ripple_axis_db,
                    r.ripple_60_db,
                    r.ripple_power_db,
                    r.level_xo_db,
                    b.edge,
                    rings.join(" | ")
                );
                writeln!(log, "{}", serde_json::to_string(&r).unwrap()).ok();
                rows.push(r);
                Some(rows.len() - 1)
            }
            Err(e) => {
                eprintln!("{id:>10} {origin:<9} rejected: {e:#}");
                None
            }
        }
    };

    // Baselines: the plain baffle, and the usual cure, a larger edge radius.
    for edge in [3.0, 12.0, 25.0, 40.0] {
        solve(&format!("edge-{edge:.0}"), "baseline", &Baffle { edge, ..base.clone() }, &[], &mut rows);
    }

    let dim = 3 * args.rings;
    let mut n = 0;
    'draw: for round in 0..20 {
        for x in latin_hypercube(args.samples, dim, &mut rng) {
            let b = build(&base, &x);
            if b.checked_rings().is_err() {
                continue;
            }
            n += 1;
            solve(&format!("s{round}-{n:03}"), "sample", &b, &x, &mut rows);
            if n >= args.samples {
                break 'draw;
            }
        }
    }

    // Local search from the two best samples.
    let mut starts: Vec<usize> = (0..rows.len()).filter(|&i| rows[i].origin == "sample").collect();
    starts.sort_by(|&a, &b| rows[a].ripple_db.total_cmp(&rows[b].ripple_db));
    for (run, &start) in starts.iter().take(2).enumerate() {
        let (x0, f0) = (rows[start].knobs.clone(), rows[start].ripple_db);
        let name = format!("local{}", run + 1);
        eprintln!("local search {name} from {} ({f0:.2} dB)", rows[start].id);
        let mut count = 0;
        let (_, best, used) = compass_search(&x0, f0, 0.12, args.local / 2, &mut rng, |x| {
            count += 1;
            let b = build(&base, x);
            solve(&format!("{name}-{count:03}"), &name, &b, x, &mut rows).map(|i| rows[i].ripple_db)
        });
        eprintln!("local search {name}: {f0:.2} → {best:.2} dB in {used} solves");
    }

    let best = rows.iter().filter(|r| r.origin != "baseline").min_by(|a, b| a.ripple_db.total_cmp(&b.ripple_db)).map(|r| r.id.clone());
    let summary = json!({
        "probe": "rings",
        "band_hz": [BAND.0, BAND.1],
        "base": base,
        "rings": args.rings,
        "element_mm": args.h,
        "designs": rows.len(),
        "solve_seconds": rows.iter().map(|r| r.seconds).sum::<f64>(),
        "best": best,
    });
    std::fs::write(args.out.join("summary.json"), serde_json::to_string_pretty(&summary)?)?;
    eprintln!("wrote {}", args.out.display());
    Ok(())
}

/// Re-solve named rows on a finer mesh and a denser frequency grid.
pub fn check(out: &std::path::Path, ids: &[String], h: f64, n_freqs: usize) -> Result<()> {
    let text = std::fs::read_to_string(out.join("rows.jsonl"))?;
    let freqs = geomspace(700.0, 9000.0, n_freqs);
    let mut log = std::fs::File::create(out.join("check.jsonl"))?;
    for line in text.lines() {
        let v: serde_json::Value = serde_json::from_str(line)?;
        let id = v["id"].as_str().unwrap_or_default().to_string();
        if !ids.contains(&id) {
            continue;
        }
        let b = &v["baffle"];
        let baffle = Baffle {
            piston: b["piston"].as_f64().unwrap(),
            radius: b["radius"].as_f64().unwrap(),
            depth: b["depth"].as_f64().unwrap(),
            edge: b["edge"].as_f64().unwrap(),
            rings: b["rings"].as_array().unwrap().iter().map(|r| Ring { radius: r["radius"].as_f64().unwrap(), width: r["width"].as_f64().unwrap(), depth: r["depth"].as_f64().unwrap() }).collect(),
        };
        let r = evaluate(&baffle, &id, "check", &[], &freqs, h)?;
        eprintln!(
            "{id:>10} check N {:>4} {:>5.1}s ripple {:>5.2} dB (was {:>5.2}) axis {:>5.2} 60° {:>5.2} power {:>5.2}",
            r.unknowns,
            r.seconds,
            r.ripple_db,
            v["ripple_db"].as_f64().unwrap_or(f64::NAN),
            r.ripple_axis_db,
            r.ripple_60_db,
            r.ripple_power_db
        );
        writeln!(log, "{}", serde_json::to_string(&r)?)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_plain_and_the_ringed_baffle_are_closed_solids() {
        let mut b = Baffle { piston: 14.0, radius: 110.0, depth: 250.0, edge: 3.0, rings: vec![] };
        let plain = b.mesh(9.0).unwrap();
        b.rings = vec![Ring { radius: 40.0, width: 6.0, depth: 30.0 }, Ring { radius: 70.0, width: 8.0, depth: 45.0 }];
        let ringed = b.mesh(9.0).unwrap();
        assert!(ringed.triangles.len() > plain.triangles.len());
        // A trench removes its own volume from the solid (quarter model).
        let removed: f64 = b.rings.iter().map(|r| PI * ((r.radius + r.width).powi(2) - r.radius.powi(2)) * r.depth).sum::<f64>() / 4.0;
        let got = plain.signed_volume() - ringed.signed_volume();
        assert!((got - removed).abs() / removed < 0.05, "removed {got}, expected {removed}");
    }

    #[test]
    fn overlapping_rings_are_refused() {
        let b = Baffle { piston: 14.0, radius: 110.0, depth: 250.0, edge: 3.0, rings: vec![Ring { radius: 40.0, width: 8.0, depth: 30.0 }, Ring { radius: 45.0, width: 8.0, depth: 30.0 }] };
        assert!(b.mesh(9.0).is_err());
    }
}
