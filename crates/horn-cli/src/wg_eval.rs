//! `horn-cli wg evaluate`: mesh, solve and score one waveguide design in one
//! process, the same pipeline as the studio's `JobManager` (`horn-cli wg bem`
//! → `horn-bem` → `metrics.analyze`) without Python. A search worker (local or
//! in a Modal sandbox) needs only this binary.
//!
//! Input: a design JSON (path, `-` for stdin, or `preset:<name>`). Output: one
//! JSON object on stdout with the analysis (`metrics.analyze` keys plus
//! `mesh_resolution`), the mesh summary and timings; `--raw` adds the polars.

use std::collections::BTreeMap;
use std::io::Write as _;
use std::time::Instant;

use anyhow::{bail, Context as _, Result};
use clap::Args;
use horn_bem::{BemMesh, Complex64 as C, FrequencyResult, Precision, PreparedProblem, Problem, SolveOptions, Symmetry};
use horn_geometry::waveguide::{symmetry::Symmetry as WgSymmetry, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, bem_summary, MeshSizing};
use horn_score::waveguide::{analyze_with_resolution, mesh_resolution, F_TOP};
use horn_score::Polars;
use serde::Serialize;
use serde_json::json;

/// Version of this command's output and pipeline. Bump it when a change
/// alters results, so evaluator caches keyed on it miss.
pub const EVALUATE_VERSION: u32 = 1;
/// Observation arcs: radius and step, as `beat.request.SolveSpec` defaults.
const DISTANCE_M: f64 = 2.0;
const STEP_DEG: f64 = 5.0;
/// The throat (source) tag, driven at 1 m/s.
const SOURCE_TAG: u32 = 2;

#[derive(Args)]
pub struct EvaluateArgs {
    /// Design JSON path, `-` (stdin) or `preset:<name>`
    pub design: String,
    /// Tier: quick | full | lens-quick | lens-full (mesh and frequencies, as the studio's TIERS)
    #[arg(long, default_value = "full")]
    pub tier: String,
    /// BEM mesh scale (0.1..=1; smaller is finer)
    #[arg(long, default_value_t = 1.0)]
    pub scale: f64,
    /// Matrix precision: f32 (the studio's default) | f64
    #[arg(long, default_value = "f32")]
    pub precision: String,
    /// Rayon threads (default: all cores)
    #[arg(long)]
    pub threads: Option<usize>,
    /// Frequencies solved at once (default: as many as threads and memory allow)
    #[arg(long)]
    pub concurrency: Option<usize>,
    /// Memory budget for the in-flight matrices, GB (default: 60 % of RAM)
    #[arg(long)]
    pub max_memory_gb: Option<f64>,
    /// Also print the raw polars (h, v, z per frequency)
    #[arg(long)]
    pub raw: bool,
    /// Print the tier definitions and exit (design is ignored)
    #[arg(long)]
    pub tiers: bool,
}

/// A waveguide tier: mesh sizing name, frequencies and the top of the judged band.
#[derive(Clone, Debug, Serialize)]
pub struct Tier {
    pub name: &'static str,
    pub mesh: &'static str,
    pub freqs: Vec<f64>,
    pub step_deg: f64,
    pub f_top: f64,
}

/// `np.geomspace(lo, hi, n)`.
fn geomspace(lo: f64, hi: f64, n: usize) -> Vec<f64> {
    let (a, b) = (lo.log10(), hi.log10());
    let step = (b - a) / (n - 1) as f64;
    let mut v: Vec<f64> = (0..n).map(|i| 10f64.powf(a + i as f64 * step)).collect();
    v[0] = lo;
    v[n - 1] = hi;
    v
}

/// The waveguide tiers of `jobs.TIERS`.
pub fn tiers() -> Vec<Tier> {
    vec![
        Tier { name: "quick", mesh: "quick", freqs: geomspace(400.0, 16000.0, 16), step_deg: STEP_DEG, f_top: F_TOP },
        Tier { name: "full", mesh: "full", freqs: geomspace(250.0, 20000.0, 32), step_deg: STEP_DEG, f_top: F_TOP },
        Tier { name: "lens-quick", mesh: "lens-quick", freqs: geomspace(300.0, 5000.0, 16), step_deg: STEP_DEG, f_top: 5000.0 },
        Tier { name: "lens-full", mesh: "lens-full", freqs: geomspace(250.0, 8000.0, 24), step_deg: STEP_DEG, f_top: 8000.0 },
    ]
}

/// Largest dense matrix allowed (`geometry.max_matrix_bytes`).
fn max_matrix_bytes() -> f64 {
    if let Some(gb) = std::env::var("WAVEOPT_MAX_MATRIX_GB").ok().and_then(|v| v.parse::<f64>().ok()) {
        return gb * 1e9;
    }
    0.5 * crate::cabinet_bem::physical_memory_bytes() as f64
}

fn c2(z: &C) -> [f64; 2] {
    [z.re, z.im]
}

pub fn run(args: EvaluateArgs) -> Result<()> {
    if args.tiers {
        return emit(&serde_json::to_value(tiers())?);
    }
    if let Some(n) = args.threads {
        rayon::ThreadPoolBuilder::new().num_threads(n).build_global().context("configuring the thread pool")?;
    }
    let d: WaveguideDesign = crate::wg::read_design(&args.design)?;
    let out = evaluate(&d, &args)?;
    emit(&out)
}

fn emit(v: &serde_json::Value) -> Result<()> {
    let stdout = std::io::stdout();
    let mut lock = stdout.lock();
    serde_json::to_writer(&mut lock, v)?;
    lock.write_all(b"\n")?;
    Ok(())
}

pub fn evaluate(d: &WaveguideDesign, args: &EvaluateArgs) -> Result<serde_json::Value> {
    let t0 = Instant::now();
    let tier = tiers().into_iter().find(|t| t.name == args.tier).with_context(|| format!("unknown waveguide tier {}", args.tier))?;
    let precision = match args.precision.as_str() {
        "f32" => Precision::F32,
        "f64" => Precision::F64,
        p => bail!("precision must be f32 or f64, not {p}"),
    };
    if let Err(e) = d.validate() {
        bail!("invalid design: {}", e.join("; "));
    }

    // 1. Mesh (as `horn-cli wg bem --tier <mesh> --scale <scale>`).
    let t = Instant::now();
    let sizing = MeshSizing::by_name(tier.mesh).context("tier mesh sizing")?.refined(args.scale).map_err(anyhow::Error::msg)?;
    let m = bem_body(d, &sizing);
    let summary = bem_summary(&m);
    let mesh_s = t.elapsed().as_secs_f64();
    let need = 8.0 * (m.triangles.len() as f64).powi(2);
    let limit = max_matrix_bytes();
    if need > limit {
        bail!(
            "mesh × {}: {} triangles needs a {:.1} GB matrix; limit {:.1} GB (set WAVEOPT_MAX_MATRIX_GB to raise it)",
            args.scale,
            m.triangles.len(),
            need / 1e9,
            limit / 1e9
        );
    }
    let resolution = mesh_resolution(&summary.max_edge_mm_by_tag, tier.freqs.iter().cloned().fold(f64::NEG_INFINITY, f64::max));

    // 2. Problem: metres, mouth plane at z = 0 (as `RustBem.solve`), throat driven at 1 m/s.
    let depth_m = d.depth / 1000.0;
    let vertices: Vec<[f64; 3]> = m.vertices.iter().map(|v| [v[0] * 1e-3, v[1] * 1e-3, v[2] * 1e-3 - depth_m]).collect();
    let symmetry = match m.symmetry {
        WgSymmetry::Off => Symmetry::Off,
        WgSymmetry::X => Symmetry::X,
        WgSymmetry::Xy => Symmetry::XY,
    };
    let (angles, hpts, vpts) = crate::cabinet_bem::arc_points(DISTANCE_M, tier.step_deg);
    let n_arc = angles.len();
    let mut points = hpts;
    points.extend(vpts);
    let problem = Problem {
        mesh: BemMesh { vertices, triangles: m.triangles.clone(), tags: m.tags.clone() },
        velocities: [(SOURCE_TAG, C::new(1.0, 0.0))].into_iter().collect(),
        element_velocities: None,
        observation_points: points,
    };
    let options = SolveOptions { symmetry, precision, ..SolveOptions::default() };
    let prep = PreparedProblem::new(problem, options).context("preparing the BEM problem")?;
    let unknowns = prep.num_unknowns();

    // 3. Sweep: one frequency per thread while the matrices fit in memory (as `box bem`); the
    // threads left over go to each LU. horn-bem's own sweep runs frequencies one after another
    // above 2,500 unknowns, which leaves most cores idle on a half model.
    let threads = rayon::current_num_threads();
    let budget = args.max_memory_gb.map(|g| g * 1e9).unwrap_or(0.6 * crate::cabinet_bem::physical_memory_bytes() as f64);
    let mut plan = horn_bem::SweepPlan::auto(&prep, tier.freqs.len(), budget as usize);
    if let Some(k) = args.concurrency {
        let k = k.clamp(1, tier.freqs.len());
        plan = horn_bem::SweepPlan { concurrency: k, lu_threads: (threads / k).max(1) };
    }
    let t = Instant::now();
    let excitation = vec![prep.element_velocities().to_vec()];
    let results: Vec<FrequencyResult> = horn_bem::solve_sweep_multi_planned(&prep, &tier.freqs, &excitation, plan, |_| {})
        .context("BEM sweep")?
        .into_iter()
        .map(|mut r| r.swap_remove(0))
        .collect();
    let solve_s = t.elapsed().as_secs_f64();

    // 4. Score.
    let t = Instant::now();
    let polars = Polars {
        freqs: results.iter().map(|r| r.frequency_hz).collect(),
        angles: angles.clone(),
        h: results.iter().map(|r| r.pressure_at_points[..n_arc].to_vec()).collect(),
        v: results.iter().map(|r| r.pressure_at_points[n_arc..2 * n_arc].to_vec()).collect(),
    };
    let z: Vec<C> = results
        .iter()
        .map(|r| r.impedance_by_tag.get(&SOURCE_TAG).or_else(|| r.impedance_by_tag.values().next()).copied().unwrap_or(C::new(f64::NAN, f64::NAN)))
        .collect();
    let throat_area = std::f64::consts::PI * (d.source_radius() / 1000.0).powi(2);
    let analysis = analyze_with_resolution(&polars, Some(&z), Some(throat_area), tier.f_top, resolution);
    let analyze_s = t.elapsed().as_secs_f64();

    let mut out = json!({
        "kind": "wg-evaluate",
        "version": EVALUATE_VERSION,
        "name": d.name,
        "tier": tier.name,
        "mesh_scale": args.scale,
        "precision": args.precision,
        "mesh": {
            "summary": summary,
            "sizing": sizing,
            "unknowns": unknowns,
            "depth_mm": d.depth,
            "throat_radius_mm": d.throat_radius(),
            "source_radius_mm": d.source_radius(),
        },
        "throat_area_m2": throat_area,
        "timings": {
            "mesh_s": mesh_s,
            "setup_s": prep.setup_seconds(),
            "solve_s": solve_s,
            "analyze_s": analyze_s,
            "total_s": t0.elapsed().as_secs_f64(),
            "threads": threads,
            "concurrency": plan.concurrency,
            "lu_threads": plan.lu_threads,
        },
        "analysis": analysis,
    });
    if args.raw {
        let rows = |m: &[Vec<C>]| -> Vec<Vec<[f64; 2]>> { m.iter().map(|r| r.iter().map(c2).collect()).collect() };
        let imp: Vec<BTreeMap<u32, [f64; 2]>> = results.iter().map(|r| r.impedance_by_tag.iter().map(|(k, v)| (*k, c2(v))).collect()).collect();
        out["raw"] = json!({
            "freqs": polars.freqs,
            "angles": polars.angles,
            "h": rows(&polars.h),
            "v": rows(&polars.v),
            "z": z.iter().map(c2).collect::<Vec<_>>(),
            "impedance_by_tag": imp,
        });
    }
    Ok(out)
}
