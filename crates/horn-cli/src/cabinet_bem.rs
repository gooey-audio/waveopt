//! `box bem`: cabinet BEM of a parametric enclosure, headless (plan H3).
//!
//! mesh (`horn_mesh::cabinet_bem`) → one BEM sweep with one excitation per
//! drive group (`cone<k>`, `port`; one assembly and LU per frequency) →
//! radiation load (port of `jobs._radiation_load`) → lumped model with that
//! load (`horn_lem::solve`) → on-axis response and H/V polars by
//! superposition (`Σ_g U_g h_g`) → figures (port of
//! `enclosure_metrics.analyze`) → score (`horn_score`).

use std::collections::BTreeMap;
use std::io::Write;
use std::time::Instant;

use anyhow::{bail, Context as _, Result};
use horn_bem::{BemMesh, Complex64 as C, FrequencyResult, Precision, PreparedProblem, Problem, SolveOptions, Symmetry};
use horn_geometry::enclosure::design::Space;
use horn_geometry::enclosure::EnclosureDesign;
use horn_lem::load::{HTable, RadiationMatrix, ZaTable};
use horn_lem::{Load, RadiationTable};
use horn_mesh::cabinet_bem::{cabinet_bem_mesh, tier_edge_mm, BemCabinet};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

const SPACE_DB: f64 = 6.020599913279624; // 20 log10 2: 2π → 4π
const P_REF: f64 = 20e-6;

/// A BEM tier (`jobs.TIERS`): frequencies, polar step and mesh size.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Tier {
    pub name: String,
    pub freqs: Vec<f64>,
    pub step_deg: f64,
    pub edge_mm: f64,
}

/// `horn_lem`'s geometric grid, so the tier frequencies are the lumped
/// model's grid exactly (`jobs.tier_frequencies`).
fn geomspace(lo: f64, hi: f64, n: usize) -> Vec<f64> {
    (0..n).map(|i| lo * (hi / lo).powf(i as f64 / (n - 1) as f64)).collect()
}

pub fn tier(name: &str) -> Result<Tier> {
    let (lo, hi, n) = match name {
        "lf-screen" => (20.0, 1500.0, 16),
        "lf-quick" => (20.0, 2000.0, 24),
        "lf-full" => (20.0, 3000.0, 48),
        _ => bail!("unknown tier {name} (lf-screen, lf-quick, lf-full)"),
    };
    Ok(Tier { name: name.into(), freqs: geomspace(lo, hi, n), step_deg: 10.0, edge_mm: tier_edge_mm(name).unwrap_or(28.0) })
}

pub struct Options {
    pub tier: Tier,
    pub precision: Precision,
    pub scorer: horn_score::Scorer,
    pub target: horn_score::Target,
    /// Frequencies solved at once (None: as many as threads and memory allow).
    pub concurrency: Option<usize>,
    /// Memory budget for the matrices in flight (bytes; None: 60 % of RAM).
    pub max_memory_bytes: Option<usize>,
}

/// Physical memory in bytes (Linux `/proc/meminfo`, macOS `sysctl
/// hw.memsize`); 8 GiB when it cannot be read.
pub fn physical_memory_bytes() -> usize {
    if let Ok(text) = std::fs::read_to_string("/proc/meminfo") {
        if let Some(kb) = text.lines().find_map(|l| l.strip_prefix("MemTotal:")).and_then(|v| v.trim().trim_end_matches("kB").trim().parse::<usize>().ok()) {
            return kb * 1024;
        }
    }
    if let Ok(out) = std::process::Command::new("sysctl").args(["-n", "hw.memsize"]).output() {
        if let Ok(b) = String::from_utf8_lossy(&out.stdout).trim().parse::<usize>() {
            return b;
        }
    }
    8 << 30
}

/// Progress reporting on stderr: human lines or NDJSON events.
pub struct Progress {
    ndjson: bool,
    quiet: bool,
    t0: Instant,
}

impl Progress {
    pub fn new(ndjson: bool, quiet: bool) -> Self {
        Self { ndjson, quiet, t0: Instant::now() }
    }
    fn event(&self, v: Value, human: impl FnOnce() -> String) {
        let err = std::io::stderr();
        let mut e = err.lock();
        if self.ndjson {
            let _ = serde_json::to_writer(&mut e, &v);
            let _ = e.write_all(b"\n");
        } else if !self.quiet {
            let _ = writeln!(e, "{}", human());
        }
        let _ = e.flush();
    }
    fn elapsed(&self) -> f64 {
        (self.t0.elapsed().as_secs_f64() * 100.0).round() / 100.0
    }
}

fn fmt_s(s: f64) -> String {
    if s < 60.0 {
        format!("{s:.1} s")
    } else if s < 3600.0 {
        format!("{}m{:02}s", (s / 60.0) as u64, (s % 60.0) as u64)
    } else {
        format!("{}h{:02}m", (s / 3600.0) as u64, ((s % 3600.0) / 60.0) as u64)
    }
}

/// Horizontal (XZ) and vertical (YZ) observation arcs, −180..180°
/// (`beat.request.arc_points`).
pub(crate) fn arc_points(distance: f64, step: f64) -> (Vec<f64>, Vec<[f64; 3]>, Vec<[f64; 3]>) {
    let n = (360.0 / step).round() as usize;
    let angles: Vec<f64> = (0..=n).map(|i| -180.0 + step * i as f64).collect();
    let h = angles.iter().map(|a| a.to_radians()).map(|r| [distance * r.sin(), 0.0, distance * r.cos()]).collect();
    let v = angles.iter().map(|a| a.to_radians()).map(|r| [0.0, distance * r.sin(), distance * r.cos()]).collect();
    (angles, h, v)
}

/// One drive group: its tags, design area and volume velocity per unit
/// excitation.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Group {
    name: String,
    tags: Vec<u32>,
    /// Σ design area (m²) = volume velocity of the excitation (m³/s).
    u: f64,
    /// Σ tagged mesh area, full body (m²).
    area_mesh: f64,
}

/// Per-frequency result of one group driven: transfers per unit volume
/// velocity (`jobs._stage_row`). Complex numbers serialise as `[re, im]`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Row {
    /// `za[l]`: mean pressure on group l per unit volume velocity of this group.
    za: Vec<C>,
    h_axis: C,
    h: Vec<C>,
    v: Vec<C>,
}

fn c2(z: C) -> [f64; 2] {
    [z.re, z.im]
}

fn groups(m: &BemCabinet) -> Vec<Group> {
    let mut out: Vec<Group> = Vec::new();
    let mut names: Vec<String> = m.radiators.iter().map(|r| r.group.clone()).collect();
    names.sort_by_key(|n| if n == "port" { usize::MAX } else { n[4..].parse::<usize>().unwrap_or(usize::MAX - 1) });
    names.dedup();
    for name in names {
        let rs: Vec<_> = m.radiators.iter().filter(|r| r.group == name).collect();
        out.push(Group { name, tags: rs.iter().map(|r| r.tag).collect(), u: rs.iter().map(|r| r.area_design_m2).sum(), area_mesh: rs.iter().map(|r| r.area_mesh_m2).sum() });
    }
    out
}

/// Port of `jobs._radiation_load` from the rows `rows[g][f]` (group g driven).
fn radiation_load(groups: &[Group], freqs: &[f64], rows: &[Vec<Row>], distance: f64) -> (RadiationTable, Option<f64>) {
    let nf = freqs.len();
    let names: Vec<String> = groups.iter().map(|g| g.name.clone()).collect();
    let cones: Vec<usize> = (0..groups.len()).filter(|&i| names[i] != "port").collect();
    let port = names.iter().position(|n| n == "port");
    // za[(i, j)][f]: on i, driven by j.
    let za = |i: usize, j: usize, f: usize| rows[j][f].za[i];
    let h = |i: usize, f: usize| rows[i][f].h_axis;
    let mut t = RadiationTable { frequencies: freqs.to_vec(), distance_m: distance, ..RadiationTable::default() };
    if cones.len() == 1 {
        let c = cones[0];
        t.za = ZaTable {
            cone: (0..nf).map(|f| c2(za(c, c, f))).collect(),
            port: port.map(|p| (0..nf).map(|f| c2(za(p, p, f))).collect()),
            cone_port: port.map(|p| (0..nf).map(|f| c2(0.5 * (za(p, c, f) + za(c, p, f)))).collect()),
        };
        t.h_axis = HTable { cone: (0..nf).map(|f| c2(h(c, f))).collect(), port: port.map(|p| (0..nf).map(|f| c2(h(p, f))).collect()) };
    } else {
        let area: Vec<f64> = groups.iter().map(|g| g.u).collect();
        let a_tot: f64 = cones.iter().map(|&k| area[k]).sum();
        t.za.cone = (0..nf).map(|f| c2(cones.iter().flat_map(|&k| cones.iter().map(move |&l| (k, l))).map(|(k, l)| za(k, l, f) * area[k] * area[l]).sum::<C>() / (a_tot * a_tot))).collect();
        t.h_axis.cone = (0..nf).map(|f| c2(cones.iter().map(|&k| h(k, f) * area[k]).sum::<C>() / a_tot)).collect();
        if let Some(p) = port {
            t.za.port = Some((0..nf).map(|f| c2(za(p, p, f))).collect());
            t.h_axis.port = Some((0..nf).map(|f| c2(h(p, f))).collect());
            t.za.cone_port = Some((0..nf).map(|f| c2(0.5 * cones.iter().map(|&k| (za(p, k, f) + za(k, p, f)) * area[k]).sum::<C>() / a_tot)).collect());
        }
        t.matrix = Some(RadiationMatrix {
            names: names.clone(),
            za: (0..names.len()).map(|i| (0..names.len()).map(|j| (0..nf).map(|f| c2(za(i, j, f))).collect()).collect()).collect(),
            h_axis: (0..names.len()).map(|i| (0..nf).map(|f| c2(h(i, f))).collect()).collect(),
        });
    }
    let mut worst: Option<f64> = None;
    for i in 0..names.len() {
        for j in i + 1..names.len() {
            for f in 0..nf {
                let (x, y) = (za(i, j, f), za(j, i, f));
                let scale = x.norm().max(y.norm()).max(0.01 * (za(i, i, f).norm() * za(j, j, f).norm()).sqrt());
                let rel = if scale > 0.0 { (x - y).norm() / scale } else { 0.0 };
                worst = Some(worst.map_or(rel, |w: f64| w.max(rel)));
            }
        }
    }
    (t, worst)
}

fn crossing_below(f: &[f64], y: &[f64], start: usize, level: f64) -> Option<f64> {
    for i in (1..=start.min(f.len() - 1)).rev() {
        if y[i - 1].is_finite() && y[i].is_finite() && y[i - 1] <= level && level < y[i] {
            let t = (y[i] - level) / (y[i] - y[i - 1]);
            return Some((f[i].ln() + t * (f[i - 1].ln() - f[i].ln())).exp());
        }
    }
    None
}

fn sphere_mean(p: &[C], angles: &[f64]) -> f64 {
    let w: Vec<f64> = angles.iter().map(|a| a.to_radians().sin().abs()).collect();
    let ws: f64 = w.iter().sum();
    p.iter().zip(&w).map(|(z, w)| z.norm_sqr() * w).sum::<f64>() / ws
}

fn round(x: f64, d: i32) -> Value {
    if x.is_finite() {
        let k = 10f64.powi(d);
        json!((x * k).round() / k)
    } else {
        Value::Null
    }
}

/// Port of `enclosure_metrics.analyze` (figures; the score is separate).
/// Returns the figures, good notes and bad notes.
fn figures(lem: &horn_lem::LemResponse, d: &EnclosureDesign, freqs: &[f64], angles: &[f64], ph: &[Vec<C>], pv: &[Vec<C>]) -> (Value, Vec<String>, Vec<String>) {
    let mut out = serde_json::Map::new();
    let mut notes = Vec::new();
    let mut bad = Vec::new();
    let half = d.sim.space == Space::Half;
    let space = if half { SPACE_DB } else { 0.0 };
    let f = &lem.freqs;
    let bem: Vec<f64> = lem.spl_bem.as_ref().map(|v| v.iter().map(|x| x.unwrap_or(f64::NAN)).collect()).unwrap_or_else(|| vec![f64::NAN; f.len()]);
    let rel: Vec<f64> = bem.iter().zip(&lem.spl).map(|(b, s)| b - s + space).collect();
    let ok: Vec<usize> = (0..f.len()).filter(|&i| rel[i].is_finite()).collect();
    let dv = &lem.derived;
    let f_res = [Some(dv.fs), dv.fc, dv.fb].into_iter().flatten().fold(0.0, f64::max);
    if ok.len() >= 4 {
        let fo: Vec<f64> = ok.iter().map(|&i| f[i]).collect();
        let ro: Vec<f64> = ok.iter().map(|&i| rel[i]).collect();
        let n = (fo.len() / 8).max(2);
        let lo = ro[..n].iter().sum::<f64>() / n as f64;
        let hi = ro[ro.len() - n..].iter().sum::<f64>() / n as f64;
        let size = hi - lo;
        let mid = lo + 0.5 * size;
        let f_step = (0..ro.len() - 1).find(|&i| (ro[i] - mid) * (ro[i + 1] - mid) <= 0.0).map(|i| {
            let t = if ro[i + 1] != ro[i] { (mid - ro[i]) / (ro[i + 1] - ro[i]) } else { 0.0 };
            (fo[i].ln() + t * (fo[i + 1].ln() - fo[i].ln())).exp()
        });
        out.insert("baffle_step_db".into(), round(size, 2));
        out.insert("baffle_step_hz".into(), f_step.map_or(Value::Null, |x| round(x, 1)));
        let ripple = ro.windows(2).map(|w| (w[1] - w[0]).abs()).fold(0.0, f64::max);
        out.insert("baffle_ripple_db".into(), round(ripple, 2));
        let last_ok = fo[fo.len() - 1];
        let pb: Vec<bool> = (0..f.len()).map(|i| rel[i].is_finite() && f[i] >= (4.0 * f_res).min(last_ok / 2.0) && f[i] <= (10.0 * f_res).min(last_ok)).collect();
        let bass = dv.spl_passband_db - space;
        let start = pb.iter().position(|&b| b).unwrap_or(ok[ok.len() - 1]);
        let f3 = crossing_below(f, &bem, start, bass - 3.0);
        out.insert("bass_level_4pi_db".into(), round(bass, 2));
        out.insert("f3_bem".into(), f3.map_or(Value::Null, |x| round(x, 1)));
        if lem.max_spl.len() == f.len() {
            let sel: Vec<usize> = if pb.iter().any(|&b| b) { (0..f.len()).filter(|&i| pb[i]).collect() } else { ok.clone() };
            let vals: Vec<f64> = sel.iter().map(|&i| lem.max_spl[i] + bem[i] - lem.spl[i]).filter(|x| x.is_finite()).collect();
            if !vals.is_empty() {
                out.insert("max_spl_bem_db".into(), round(vals.iter().sum::<f64>() / vals.len() as f64, 1));
            }
        }
        if let Some(fs) = f_step {
            notes.push(format!("Baffle step {size:.1} dB centred near {fs:.0} Hz."));
        }
    }
    if !freqs.is_empty() && !ph.is_empty() {
        let i0 = angles.iter().enumerate().min_by(|a, b| a.1.abs().total_cmp(&b.1.abs())).map(|x| x.0).unwrap_or(0);
        let di: Vec<f64> = ph
            .iter()
            .zip(pv)
            .map(|(h, v)| {
                let axis = h[i0].norm_sqr();
                let power = 0.5 * (sphere_mean(h, angles) + sphere_mean(v, angles));
                10.0 * (axis.max(1e-30) / power.max(1e-30)).log10()
            })
            .collect();
        let norm = |p: &[Vec<C>]| -> Vec<Vec<Value>> { p.iter().map(|row| row.iter().map(|z| round(20.0 * (z.norm().max(1e-12) / row[i0].norm().max(1e-12)).log10(), 2)).collect()).collect() };
        let k = (0..freqs.len()).min_by(|&a, &b| (freqs[a] / 1000.0).ln().abs().total_cmp(&(freqs[b] / 1000.0).ln().abs())).unwrap_or(0);
        out.insert("di".into(), json!({"freqs": freqs, "di": di.iter().map(|x| round(*x, 2)).collect::<Vec<_>>()}));
        out.insert("di_1k_db".into(), round(di[k], 2));
        out.insert("polar".into(), json!({"freqs": freqs, "angles": angles, "h_db": norm(ph), "v_db": norm(pv)}));
        out.insert(
            "spl_axis_bem_db".into(),
            json!(ph.iter().map(|row| round(20.0 * (row[i0].norm().max(1e-30) / P_REF).log10(), 2)).collect::<Vec<_>>()),
        );
        if freqs.iter().zip(&di).any(|(&fr, &x)| fr < 2.0 * f_res && x.abs() > 1.5) {
            bad.push("Directivity index exceeds 1.5 dB near resonance: check the mesh (the bass should be omnidirectional).".into());
        }
    }
    for w in &lem.warnings {
        bad.push(w.clone());
    }
    (Value::Object(out), notes, bad)
}

/// The BEM half of a run (mesh and sweep) over a subset of the tier's
/// frequencies: everything [`finish`] needs. `box bem --shard i/n` writes
/// one of these per shard and `box bem-merge` joins them ([`merge`]).
#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Part {
    pub kind: String,
    pub version: u32,
    /// Hash of the design, tier and precision: parts merge only when equal.
    pub key: String,
    pub design: EnclosureDesign,
    pub tier: Tier,
    pub precision: Precision,
    pub scorer: String,
    pub target: horn_score::Target,
    /// `[i, n]`: every n-th frequency from i.
    pub shard: [usize; 2],
    /// Indices into `tier.freqs` solved here, increasing.
    pub freq_idx: Vec<usize>,
    pub groups: Vec<Group>,
    pub angles: Vec<f64>,
    /// `rows[g][k]`: group g driven, frequency `freq_idx[k]`.
    pub rows: Vec<Vec<Row>>,
    pub mesh: Value,
    pub warnings: Vec<String>,
    pub timings: Value,
}

const PART_KIND: &str = "enclosure_bem_part";

/// FNV-1a (64 bit) of the design JSON, the tier and the precision.
fn part_key(d: &EnclosureDesign, tier: &Tier, precision: Precision) -> String {
    let text = format!("{}|{}|{:?}|{}|{}|{:?}", serde_json::to_string(d).unwrap_or_default(), tier.name, tier.freqs, tier.step_deg, tier.edge_mm, precision);
    let mut h: u64 = 0xcbf29ce484222325;
    for b in text.bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    format!("{h:016x}")
}

/// `--shard i/n`: `(i, n)` with `i < n`.
pub fn parse_shard(s: &str) -> Result<(usize, usize)> {
    let bad = || anyhow::anyhow!("--shard must be i/n with 0 <= i < n (e.g. 0/4)");
    let (i, n) = s.split_once('/').ok_or_else(bad)?;
    let (i, n): (usize, usize) = (i.trim().parse().map_err(|_| bad())?, n.trim().parse().map_err(|_| bad())?);
    if n == 0 || i >= n {
        return Err(bad());
    }
    Ok((i, n))
}

/// Run the whole pipeline. Returns the result JSON.
pub fn run(d: &EnclosureDesign, opts: &Options, progress: &Progress) -> Result<Value> {
    let part = solve_part(d, opts, (0, 1), progress)?;
    finish(&part, progress)
}

/// Mesh and BEM sweep of shard `(i, n)` of the tier's frequencies.
pub fn solve_part(d: &EnclosureDesign, opts: &Options, shard: (usize, usize), progress: &Progress) -> Result<Part> {
    if let Err(e) = d.validate() {
        bail!("invalid design: {} (try `horn-cli box sync` first)", e.join("; "));
    }
    let tier = &opts.tier;
    let (si, sn) = shard;
    let freq_idx: Vec<usize> = (si..tier.freqs.len()).step_by(sn.max(1)).collect();
    let freqs: Vec<f64> = freq_idx.iter().map(|&k| tier.freqs[k]).collect();
    if freqs.is_empty() {
        bail!("shard {si}/{sn} has no frequencies (the tier has {})", tier.freqs.len());
    }
    let threads = rayon::current_num_threads();
    progress.event(
        json!({"type": "start", "design": d.name, "tier": tier.name, "freqs": freqs.len(), "shard": [si, sn], "threads": threads, "precision": format!("{:?}", opts.precision)}),
        || {
            format!(
                "box bem: \"{}\" · tier {} ({} freqs, {:.0}–{:.0} Hz{}) · {:?} · {threads} threads",
                d.name,
                tier.name,
                freqs.len(),
                tier.freqs[0],
                tier.freqs[tier.freqs.len() - 1],
                if sn > 1 { format!(", shard {si}/{sn}") } else { String::new() },
                opts.precision
            )
        },
    );

    // 1. Mesh.
    let t = Instant::now();
    let cab = cabinet_bem_mesh(d, tier.edge_mm).map_err(|e| anyhow::anyhow!("meshing the cabinet: {e}"))?;
    let mesh_s = t.elapsed().as_secs_f64();
    let mesh = BemMesh { vertices: cab.vertices.iter().map(|p| p.map(|c| c * 1e-3)).collect(), triangles: cab.triangles.clone(), tags: cab.tags.clone() };
    let symmetry = if cab.symmetry == "x" { Symmetry::X } else { Symmetry::Off };
    horn_bem::check_mesh(&mesh, symmetry).context("cabinet mesh check")?;
    let groups = groups(&cab);
    progress.event(json!({"type": "mesh", "stats": cab.stats, "symmetry": cab.symmetry, "radiators": cab.radiators, "mesh_s": mesh_s}), || {
        let rads: Vec<String> = cab.radiators.iter().map(|r| format!("{}{}", r.name, if r.conforming { "" } else { " (centroid-tagged)" })).collect();
        let mut s = format!(
            "mesh: {} triangles ({}), {} on radiators [{}] · {:.2} s",
            cab.stats.triangles,
            if cab.symmetry == "x" { "X half model" } else { "full model" },
            cab.stats.radiator_triangles,
            rads.join(", "),
            mesh_s
        );
        for w in &cab.stats.warnings {
            s.push_str(&format!("\n  warning: {w}"));
        }
        s
    });

    // 2. Problem: arcs plus the on-axis point of slot 0's cone.
    let distance = d.sim.distance;
    let (angles, hpts, vpts) = arc_points(distance, tier.step_deg);
    let cone0 = cab.radiators.iter().find(|r| r.slot == Some(0)).context("no cone for driver slot 0")?;
    let axis = [0, 1, 2].map(|a| cone0.centre_m[a] + distance * cone0.normal[a]);
    let n_arc = angles.len();
    let mut points = hpts;
    points.extend(vpts);
    points.push(axis);
    let excitations: Vec<Vec<C>> = groups
        .iter()
        .map(|g| {
            let scale: BTreeMap<u32, f64> = cab.radiators.iter().filter(|r| g.tags.contains(&r.tag)).map(|r| (r.tag, r.area_design_m2 / r.area_mesh_m2)).collect();
            cab.tags.iter().map(|t| C::new(scale.get(t).copied().unwrap_or(0.0), 0.0)).collect()
        })
        .collect();
    let options = SolveOptions { symmetry, precision: opts.precision, ..SolveOptions::default() };
    let problem = Problem { mesh, velocities: Default::default(), element_velocities: None, observation_points: points };
    let prep = PreparedProblem::new(problem, options).context("preparing the BEM problem")?;
    let n = prep.num_unknowns();
    let bytes = horn_bem::SweepPlan::matrix_bytes(&prep) as f64;
    let budget = opts.max_memory_bytes.unwrap_or_else(|| (physical_memory_bytes() as f64 * 0.6) as usize);
    let mut plan = horn_bem::SweepPlan::auto(&prep, freqs.len(), budget);
    if let Some(k) = opts.concurrency {
        let k = k.clamp(1, freqs.len().max(1));
        plan = horn_bem::SweepPlan { concurrency: k, lu_threads: (threads / k).max(1) };
    }
    progress.event(
        json!({"type": "status", "stage": "solving", "unknowns": n, "matrix_mb": (bytes / 1e6).round(), "excitations": groups.len(),
               "frequencies": freqs.len(), "concurrency": plan.concurrency, "lu_threads": plan.lu_threads, "memory_budget_gb": (budget as f64 / 1e9 * 10.0).round() / 10.0, "t": progress.elapsed()}),
        || {
            format!(
                "solve: {n} unknowns, {} excitations ({}), {} frequencies · {} in flight × {} LU thread(s) · matrices {:.2} of {:.1} GB",
                groups.len(),
                groups.iter().map(|g| g.name.as_str()).collect::<Vec<_>>().join(", "),
                freqs.len(),
                plan.concurrency,
                plan.lu_threads,
                bytes * plan.concurrency as f64 / 1e9,
                budget as f64 / 1e9
            )
        },
    );

    // 3. Sweep, one assembly + LU per frequency for all groups.
    let t_solve = Instant::now();
    let total = freqs.len();
    let mut done = 0usize;
    let results = horn_bem::solve_sweep_multi_planned(&prep, &freqs, &excitations, plan, |r: &[FrequencyResult]| {
        done += 1;
        let el = t_solve.elapsed().as_secs_f64();
        let eta = el / done as f64 * (total - done) as f64;
        let f = r[0].frequency_hz;
        let tm = r[0].timings;
        progress.event(
            json!({"type": "freq", "done": done, "total": total, "freq": f, "elapsed_s": (el * 100.0).round() / 100.0, "eta_s": eta.round(), "assembly_s": tm.assembly_s, "lu_s": tm.lu_s}),
            || format!("[{done:>3}/{total}] {f:>7.1} Hz  elapsed {:>8}  eta {:>8}  (assembly {:.2} s, LU {:.2} s)", fmt_s(el), fmt_s(eta), tm.assembly_s, tm.lu_s),
        );
    })
    .context("BEM sweep")?;
    let solve_s = t_solve.elapsed().as_secs_f64();

    // 4. Rows per group and frequency.
    let rows: Vec<Vec<Row>> = (0..groups.len())
        .map(|g| {
            results
                .iter()
                .map(|per_f| {
                    let r = &per_f[g];
                    let u = groups[g].u;
                    let za = groups.iter().map(|gl| gl.tags.iter().map(|t| r.force_by_tag.get(t).copied().unwrap_or_default()).sum::<C>() / gl.area_mesh / u).collect();
                    let p = &r.pressure_at_points;
                    Row { za, h_axis: p[2 * n_arc] / u, h: p[..n_arc].iter().map(|z| z / u).collect(), v: p[n_arc..2 * n_arc].iter().map(|z| z / u).collect() }
                })
                .collect()
        })
        .collect();
    Ok(Part {
        kind: PART_KIND.into(),
        version: 1,
        key: part_key(d, tier, opts.precision),
        design: d.clone(),
        tier: tier.clone(),
        precision: opts.precision,
        scorer: opts.scorer.as_str().into(),
        target: opts.target.clone(),
        shard: [si, sn],
        freq_idx,
        groups,
        angles,
        rows,
        mesh: json!({"symmetry": cab.symmetry, "stats": cab.stats, "radiators": cab.radiators, "unknowns": n}),
        warnings: cab.stats.warnings.clone(),
        timings: json!({"mesh_s": mesh_s, "setup_s": prep.setup_seconds(), "solve_s": solve_s, "threads": threads, "concurrency": plan.concurrency, "lu_threads": plan.lu_threads}),
    })
}

/// Join shard parts into one covering every frequency of the tier. Every
/// part must have the same key, and the frequencies must be covered once.
pub fn merge(mut parts: Vec<Part>) -> Result<Part> {
    let Some(first) = parts.first() else { bail!("no parts to merge") };
    for p in &parts {
        if p.kind != PART_KIND {
            bail!("not a box bem part (kind {:?}); write parts with `box bem --shard i/n`", p.kind);
        }
        if p.key != first.key {
            bail!("parts of different runs: key {} vs {} (design, tier or precision differ)", p.key, first.key);
        }
        if p.groups.len() != first.groups.len() || p.groups.iter().zip(&first.groups).any(|(a, b)| a.name != b.name) {
            bail!("parts with different radiator groups");
        }
    }
    let nf = first.tier.freqs.len();
    let mut owner: Vec<Option<(usize, usize)>> = vec![None; nf];
    for (pi, p) in parts.iter().enumerate() {
        if p.rows.iter().any(|r| r.len() != p.freq_idx.len()) {
            bail!("part {} is inconsistent: rows and freq_idx differ in length", pi + 1);
        }
        for (k, &f) in p.freq_idx.iter().enumerate() {
            match owner.get(f) {
                None => bail!("part {} has frequency index {f} outside the tier", pi + 1),
                Some(Some(_)) => bail!("frequency {:.1} Hz is in more than one part", first.tier.freqs[f]),
                Some(None) => owner[f] = Some((pi, k)),
            }
        }
    }
    let missing: Vec<String> = (0..nf).filter(|&f| owner[f].is_none()).map(|f| format!("{:.1}", first.tier.freqs[f])).collect();
    if !missing.is_empty() {
        bail!("{} of {nf} frequencies missing ({} Hz): add the other shards", missing.len(), missing.join(", "));
    }
    let ng = first.groups.len();
    let rows: Vec<Vec<Row>> = (0..ng).map(|g| owner.iter().map(|o| o.map(|(pi, k)| parts[pi].rows[g][k].clone()).expect("checked")).collect()).collect();
    let sum = |key: &str| parts.iter().map(|p| p.timings[key].as_f64().unwrap_or(0.0)).sum::<f64>();
    let max = |key: &str| parts.iter().map(|p| p.timings[key].as_f64().unwrap_or(0.0)).fold(0.0, f64::max);
    let timings = json!({"mesh_s": max("mesh_s"), "setup_s": max("setup_s"), "solve_s": sum("solve_s"), "threads": max("threads"), "concurrency": max("concurrency"), "lu_threads": max("lu_threads"), "shards": parts.len()});
    let mut out = parts.swap_remove(0);
    out.shard = [0, 1];
    out.freq_idx = (0..nf).collect();
    out.rows = rows;
    out.timings = timings;
    Ok(out)
}

/// Radiation load, lumped model, superposition, figures and score from a
/// part covering the whole tier. Returns the result JSON.
pub fn finish(part: &Part, progress: &Progress) -> Result<Value> {
    let d = &part.design;
    let tier = &part.tier;
    let nf = tier.freqs.len();
    if part.freq_idx.len() != nf || part.freq_idx.iter().enumerate().any(|(i, &k)| i != k) {
        bail!("part {}/{} covers {} of {nf} frequencies: merge the shards first (`box bem-merge`)", part.shard[0], part.shard[1], part.freq_idx.len());
    }
    let groups = &part.groups;
    let rows = &part.rows;
    let angles = &part.angles;
    let n_arc = angles.len();
    let distance = d.sim.distance;
    let (load, reciprocity) = radiation_load(groups, &tier.freqs, rows, distance);

    // 5. Lumped model with the BEM load (design grid), and on the BEM grid
    //    for the volume velocities of the superposition.
    let lem = horn_lem::solve(d, Load::Tabulated(load.clone())).map_err(|e| anyhow::anyhow!("lumped model: {e}"))?;
    let (mut ph, mut pv): (Vec<Vec<C>>, Vec<Vec<C>>) = (Vec::new(), Vec::new());
    let mut notes_bad: Vec<String> = Vec::new();
    if nf >= 8 {
        let mut grid = d.clone();
        grid.sim.f_lo = tier.freqs[0];
        grid.sim.f_hi = tier.freqs[nf - 1];
        grid.sim.n = nf;
        let at = horn_lem::solve(&grid, Load::Tabulated(load.clone())).map_err(|e| anyhow::anyhow!("lumped model on the BEM grid: {e}"))?;
        let same = at.freqs.iter().zip(&tier.freqs).all(|(a, b)| (a / b - 1.0).abs() < 1e-9);
        if same {
            ph = vec![vec![C::default(); n_arc]; nf];
            pv = vec![vec![C::default(); n_arc]; nf];
            for (g, grp) in groups.iter().enumerate() {
                let u: Vec<[f64; 2]> = if grp.name == "port" {
                    at.up.clone()
                } else {
                    let k: usize = grp.name[4..].parse().unwrap_or(0);
                    at.drivers.get(k).map(|s| s.ud.clone()).unwrap_or_default()
                };
                for f in 0..nf {
                    let uf = u.get(f).map(|x| C::new(x[0], x[1])).unwrap_or_default();
                    for a in 0..n_arc {
                        ph[f][a] += uf * rows[g][f].h[a];
                        pv[f][a] += uf * rows[g][f].v[a];
                    }
                }
            }
        } else {
            notes_bad.push("The BEM frequencies are not a geometric grid: polars and DI skipped.".into());
        }
    }
    let (mut figs, notes_good, more_bad) = figures(&lem, d, &tier.freqs, angles, &ph, &pv);
    notes_bad.extend(more_bad);
    for w in &part.warnings {
        notes_bad.push(w.clone());
    }
    if let Some(r) = reciprocity {
        if r > 0.1 {
            notes_bad.push(format!("Radiation matrix reciprocity error {:.0} %: refine the mesh.", r * 100.0));
        }
    }

    // 6. Score.
    let scorer: horn_score::Scorer = part.scorer.parse().map_err(|e| anyhow::anyhow!("{e}"))?;
    let polars = (!ph.is_empty()).then(|| horn_score::Polars { freqs: tier.freqs.clone(), angles: angles.clone(), h: ph.clone(), v: pv.clone() });
    let ctx = horn_score::Context::from_lem(&lem, d, polars, part.target.clone());
    let score = horn_score::score(&ctx, scorer).map_err(|e| anyhow::anyhow!("scoring: {e}"))?;

    if let Value::Object(m) = &mut figs {
        m.insert("reciprocity_max_rel".into(), reciprocity.map_or(Value::Null, |x| round(x, 4)));
        m.insert("notes_good".into(), json!(notes_good));
        m.insert("notes_bad".into(), json!(notes_bad));
    }
    let mut timings = part.timings.clone();
    let solve_s = timings["solve_s"].as_f64().unwrap_or(0.0);
    if let Value::Object(m) = &mut timings {
        m.insert("per_freq_s".into(), json!(solve_s / nf as f64));
    }
    let out = json!({
        "kind": "enclosure_bem",
        "version": 1,
        "design": d,
        "tier": {"name": tier.name, "freqs": tier.freqs, "step_deg": tier.step_deg, "edge_mm": tier.edge_mm, "precision": format!("{:?}", part.precision)},
        "mesh": part.mesh,
        "load": load,
        "lem": lem,
        "figures": figs,
        "score": score,
        "timings": timings,
    });
    progress.event(json!({"type": "done", "score": score.get("score"), "verdict": score.get("verdict"), "solve_s": solve_s, "t": progress.elapsed()}), || summary(&out));
    Ok(out)
}

/// Human summary of a run (stderr).
fn summary(out: &Value) -> String {
    let s = &out["score"];
    let fig = &out["figures"];
    let num = |v: &Value, d: usize| v.as_f64().map_or("–".to_string(), |x| format!("{x:.d$}"));
    let mut lines = vec![format!(
        "\nscore ({}): {} — {}   [solve {}, total {}]",
        s["scorer"].as_str().unwrap_or("?"),
        num(&s["score"], 1),
        s["verdict"].as_str().unwrap_or("?"),
        fmt_s(out["timings"]["solve_s"].as_f64().unwrap_or(0.0)),
        fmt_s(out["timings"]["mesh_s"].as_f64().unwrap_or(0.0) + out["timings"]["setup_s"].as_f64().unwrap_or(0.0) + out["timings"]["solve_s"].as_f64().unwrap_or(0.0)),
    )];
    if let Some(sc) = s["scores"].as_object() {
        for (name, v) in sc {
            lines.push(format!("  {name:<11} {:>5}  {}", num(&v["score"], 1), v["verdict"].as_str().unwrap_or("")));
            if let Some(sub) = v["subscores"].as_object() {
                let w = &v["weights"];
                let parts: Vec<String> = sub.iter().filter(|(_, x)| !x.is_null()).map(|(k, x)| format!("{k} {} (w {})", num(x, 2), num(&w[k], 0))).collect();
                lines.push(format!("      {}", parts.join(" · ")));
            }
        }
    }
    let f = &s["figures"];
    lines.push(format!(
        "  F3 {} Hz (target {}) · error {} dB RMS · baffle step {} dB @ {} Hz · DI(1k) {} dB · F3 BEM 4π {} Hz",
        num(&f["f3_hz"], 0),
        num(&f["target_f3_hz"], 0),
        num(&f["target_error_db"], 2),
        num(&fig["baffle_step_db"], 1),
        num(&fig["baffle_step_hz"], 0),
        num(&fig["di_1k_db"], 1),
        num(&fig["f3_bem"], 0),
    ));
    for k in ["notes_good", "notes_bad"] {
        for n in s[k].as_array().into_iter().flatten().chain(fig[k].as_array().into_iter().flatten()) {
            lines.push(format!("  {} {}", if k == "notes_good" { "+" } else { "-" }, n.as_str().unwrap_or("")));
        }
    }
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::enclosure::presets;
    use std::f64::consts::PI;

    const RHO: f64 = 1.21;
    const SOUND: f64 = 343.0;

    /// Point monopoles: self term `ρω²/4πc + jωM`, mutual `jωρ e^{−jkr}/(4πr)`.
    fn monopole(i: usize, j: usize, f: f64, pos: &[[f64; 3]]) -> C {
        let w = 2.0 * PI * f;
        if i == j {
            return C::new(RHO * w * w / (4.0 * PI * SOUND), w * 50.0 * (i + 1) as f64);
        }
        let r = ((0..3).map(|a| (pos[i][a] - pos[j][a]).powi(2)).sum::<f64>()).sqrt();
        C::new(0.0, w * RHO) * C::from_polar(1.0, -w / SOUND * r) / (4.0 * PI * r)
    }

    fn rows(groups: &[Group], freqs: &[f64], pos: &[[f64; 3]]) -> Vec<Vec<Row>> {
        (0..groups.len())
            .map(|j| {
                freqs
                    .iter()
                    .map(|&f| Row { za: (0..groups.len()).map(|i| monopole(i, j, f, pos)).collect(), h_axis: C::new(1.0 + j as f64, -(j as f64)), h: vec![], v: vec![] })
                    .collect()
            })
            .collect()
    }

    #[test]
    fn two_cone_load_groups_the_matrix_by_area() {
        let groups = vec![
            Group { name: "cone0".into(), tags: vec![10], u: 0.0125, area_mesh: 0.0124 },
            Group { name: "cone1".into(), tags: vec![11], u: 0.0100, area_mesh: 0.0100 },
            Group { name: "port".into(), tags: vec![20], u: 0.0020, area_mesh: 0.0020 },
        ];
        let pos = [[0.0, 0.2, 0.0], [0.0, 0.0, 0.0], [0.0, -0.3, 0.0]];
        let freqs = [30.0, 300.0];
        let (t, rec) = radiation_load(&groups, &freqs, &rows(&groups, &freqs, &pos), 1.0);
        assert!(rec.unwrap() < 1e-12, "monopoles are reciprocal");
        let m = t.matrix.as_ref().expect("matrix for two slots");
        assert_eq!(m.names, ["cone0", "cone1", "port"]);
        let (a0, a1) = (0.0125, 0.0100);
        for (f, &fr) in freqs.iter().enumerate() {
            let z = |i, j| monopole(i, j, fr, &pos);
            let want = (z(0, 0) * a0 * a0 + z(0, 1) * a0 * a1 + z(1, 0) * a1 * a0 + z(1, 1) * a1 * a1) / ((a0 + a1) * (a0 + a1));
            let got = C::new(t.za.cone[f][0], t.za.cone[f][1]);
            assert!((got - want).norm() < 1e-12 * want.norm());
            let cp = 0.5 * ((z(2, 0) + z(0, 2)) * a0 + (z(2, 1) + z(1, 2)) * a1) / (a0 + a1);
            let got = t.za.cone_port.as_ref().unwrap()[f];
            assert!((C::new(got[0], got[1]) - cp).norm() < 1e-12 * cp.norm());
            // Mutual term between the cones: jωρ e^{−jkr}/(4πr), r = 0.2 m.
            let w = 2.0 * PI * fr;
            let mutual = C::new(0.0, w * RHO) * C::from_polar(1.0, -w / SOUND * 0.2) / (4.0 * PI * 0.2);
            let got = m.za[0][1][f];
            assert!((C::new(got[0], got[1]) - mutual).norm() < 1e-12 * mutual.norm());
            let h = C::new(t.h_axis.cone[f][0], t.h_axis.cone[f][1]);
            assert!((h - (C::new(1.0, 0.0) * a0 + C::new(2.0, -1.0) * a1) / (a0 + a1)).norm() < 1e-12);
        }
        assert!(t.validate().is_ok());
    }

    #[test]
    fn one_cone_load_is_the_grouped_table() {
        let groups = vec![Group { name: "cone0".into(), tags: vec![10], u: 0.0125, area_mesh: 0.0124 }, Group { name: "port".into(), tags: vec![20], u: 0.002, area_mesh: 0.002 }];
        let pos = [[0.0, 0.07, 0.0], [0.0, -0.12, 0.0]];
        let (t, _) = radiation_load(&groups, &[50.0], &rows(&groups, &[50.0], &pos), 1.0);
        assert!(t.matrix.is_none());
        let z = monopole(0, 0, 50.0, &pos);
        assert_eq!(t.za.cone[0], [z.re, z.im]);
        assert!(t.za.port.is_some() && t.za.cone_port.is_some() && t.h_axis.port.is_some());
    }

    #[test]
    fn coarse_closed_box_end_to_end() {
        let d = presets::closed_10l();
        let tier = Tier { name: "test".into(), freqs: geomspace(20.0, 400.0, 8), step_deg: 10.0, edge_mm: 70.0 };
        let opts = Options { tier, precision: Precision::F64, scorer: horn_score::Scorer::Flat, target: horn_score::Target::default(), concurrency: None, max_memory_bytes: None };
        let out = run(&d, &opts, &Progress::new(false, true)).unwrap();
        // ka ≪ 1: the box is a monopole, Re Za = ρω²/(4πc).
        let za = &out["load"]["za"]["cone"][0];
        let w = 2.0 * PI * 20.0;
        let want = RHO * w * w / (4.0 * PI * SOUND);
        let re = za[0].as_f64().unwrap();
        assert!((re / want - 1.0).abs() < 0.1, "Re Za {re} vs {want}");
        // Omnidirectional bass.
        let di0 = out["figures"]["di"]["di"][0].as_f64().unwrap();
        assert!(di0.abs() < 1.0, "DI at 20 Hz {di0}");
        let step = out["figures"]["baffle_step_db"].as_f64().unwrap();
        assert!(step > 2.0 && step < 9.0, "baffle step {step}");
        let s = out["score"]["score"].as_f64().unwrap();
        assert!((0.0..=100.0).contains(&s));
        assert!(out["score"]["scores"]["preference"]["subscores"]["nbd_pir"].is_number());
    }

    #[test]
    fn shards_merge_to_the_unsharded_run() {
        let d = presets::vented_20l();
        let tier = Tier { name: "test".into(), freqs: geomspace(20.0, 400.0, 8), step_deg: 30.0, edge_mm: 80.0 };
        let opts = Options { tier, precision: Precision::F64, scorer: horn_score::Scorer::Flat, target: horn_score::Target::default(), concurrency: Some(1), max_memory_bytes: None };
        let quiet = Progress::new(false, true);
        let whole = run(&d, &opts, &quiet).unwrap();
        // Through JSON, as `box bem --shard` and `box bem-merge` do.
        let part = |i| -> Part { serde_json::from_str(&serde_json::to_string(&solve_part(&d, &opts, (i, 3), &quiet).unwrap()).unwrap()).unwrap() };
        let parts = vec![part(2), part(0), part(1)];
        assert_eq!(parts[0].freq_idx, [2, 5]);
        let merged = finish(&merge(parts.clone()).unwrap(), &quiet).unwrap();
        // Equal to rounding: the field sums run on rayon, so the last bit
        // can differ between any two runs, sharded or not.
        fn close(a: &Value, b: &Value, path: &str) {
            match (a, b) {
                (Value::Number(x), Value::Number(y)) => {
                    let (x, y) = (x.as_f64().unwrap(), y.as_f64().unwrap());
                    assert!((x - y).abs() <= 1e-9 * x.abs().max(y.abs()).max(1e-6), "{path}: {x} vs {y}");
                }
                (Value::Array(x), Value::Array(y)) => {
                    assert_eq!(x.len(), y.len(), "{path}");
                    x.iter().zip(y).enumerate().for_each(|(i, (x, y))| close(x, y, &format!("{path}[{i}]")));
                }
                (Value::Object(x), Value::Object(y)) => {
                    assert_eq!(x.keys().collect::<Vec<_>>(), y.keys().collect::<Vec<_>>(), "{path}");
                    x.iter().for_each(|(k, v)| close(v, &y[k], &format!("{path}.{k}")));
                }
                _ => assert_eq!(a, b, "{path}"),
            }
        }
        for k in ["load", "lem", "figures", "score", "mesh"] {
            close(&merged[k], &whole[k], k);
        }
        // Missing, duplicate and foreign parts are refused.
        assert!(merge(parts[..2].to_vec()).unwrap_err().to_string().contains("missing"));
        assert!(merge(vec![parts[0].clone(), parts[0].clone(), parts[1].clone(), parts[2].clone()]).unwrap_err().to_string().contains("more than one"));
        let mut other = parts[1].clone();
        other.key = "x".into();
        assert!(merge(vec![parts[0].clone(), other, parts[2].clone()]).is_err());
        assert!(finish(&parts[0], &quiet).is_err(), "a single shard cannot be finished");
        assert!(parse_shard("2/2").is_err() && parse_shard("1/3").unwrap() == (1, 3));
    }

    #[test]
    fn tiers_match_the_studio() {
        let t = tier("lf-quick").unwrap();
        assert_eq!(t.freqs.len(), 24);
        assert!((t.freqs[0] - 20.0).abs() < 1e-12 && (t.freqs[23] - 2000.0).abs() < 1e-9);
        assert_eq!(tier("lf-full").unwrap().edge_mm, 18.0);
        assert!(tier("nope").is_err());
    }
}
