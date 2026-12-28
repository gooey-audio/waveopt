//! `horn-cli wg evaluate`: mesh, solve and score one waveguide design in one
//! process, the same pipeline as the studio's `JobManager` (`horn-cli wg bem`
//! → `horn-bem` → `metrics.analyze`) without Python. A search worker (local or
//! in a Modal sandbox) needs only this binary.
//!
//! Input: a design JSON (path, `-` for stdin, or `preset:<name>`). Output: one
//! JSON object on stdout with the analysis (`metrics.analyze` keys plus
//! `mesh_resolution`), the mesh summary and timings; `--raw` adds the polars.
//!
//! `horn-cli wg evaluate-batch` keeps one process, and with `--backend cuda`
//! one GPU context, open for many designs. Each stdin line is
//! `{"id", "design", "tier"?, "scale"?, "precision"?}`; each stdout line is the
//! `evaluate` object plus `id`, or `{"id", "error"}`, in input order. A GPU
//! failure adds `"infra": true` and ends the process: the design is not at
//! fault, so the caller can retry it in a fresh one.
//!
//! A line with a `probe` object is solved without scoring: the caller picks the
//! frequencies, the mesh sizes of each part of the band and the half-planes, and
//! gets the complex pressures back (kind `wg-probe`). For studies whose
//! objective is not the studio score, e.g. one that looks at the diagonals.

use std::collections::BTreeMap;
use std::io::{BufRead as _, Write as _};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use anyhow::{bail, Context as _, Result};
use clap::{Args, ValueEnum};
use horn_bem::{BemMesh, Complex64 as C, FrequencyResult, Precision, PreparedProblem, Problem, SolveOptions, Symmetry};
use horn_geometry::waveguide::{symmetry::Symmetry as WgSymmetry, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, bem_summary, MeshSizing, TaggedMesh};
use horn_score::waveguide::{analyze_with_resolution, mesh_resolution, F_TOP};
use horn_score::Polars;
use serde::{Deserialize, Serialize};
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
    #[command(flatten)]
    pub solve: SolveArgs,
    /// Rayon threads (default: all cores)
    #[arg(long)]
    pub threads: Option<usize>,
    /// Print the tier definitions and exit (design is ignored)
    #[arg(long)]
    pub tiers: bool,
}

#[derive(Args)]
pub struct BatchArgs {
    #[command(flatten)]
    pub solve: SolveArgs,
    /// Rayon threads (default: all cores)
    #[arg(long)]
    pub threads: Option<usize>,
    /// Exit after this many seconds without a request (a cloud worker whose client died)
    #[arg(long)]
    pub idle_exit: Option<u64>,
}

/// Where the matrices are assembled and factorised.
#[derive(Clone, Copy, Debug, PartialEq, Eq, ValueEnum)]
pub enum Backend {
    Cpu,
    /// NVIDIA GPU (needs a build with `--features cuda`)
    Cuda,
}

/// How to solve a design; in a batch, the defaults a request can override.
#[derive(Args, Clone)]
pub struct SolveArgs {
    /// cpu | cuda. The CUDA sweep runs one frequency at a time
    #[arg(long, value_enum, default_value = "cpu")]
    pub backend: Backend,
    /// Tier: quick | full | lens-quick | lens-full (mesh and frequencies, as the studio's TIERS)
    #[arg(long, default_value = "full")]
    pub tier: String,
    /// BEM mesh scale (0.1..=1; smaller is finer)
    #[arg(long, default_value_t = 1.0)]
    pub scale: f64,
    /// Matrix precision: f32 (the studio's default) | f64
    #[arg(long, default_value = "f32")]
    pub precision: String,
    /// Frequencies solved at once (default: as many as threads and memory allow)
    #[arg(long)]
    pub concurrency: Option<usize>,
    /// Memory budget for the in-flight matrices, GB (default: 60 % of RAM)
    #[arg(long)]
    pub max_memory_gb: Option<f64>,
    /// Also print the raw polars (h, v, z per frequency)
    #[arg(long)]
    pub raw: bool,
}

/// One line of `evaluate-batch` input.
#[derive(Deserialize)]
struct BatchRequest {
    id: String,
    design: WaveguideDesign,
    tier: Option<String>,
    scale: Option<f64>,
    precision: Option<String>,
    probe: Option<Probe>,
}

/// Raw pressures on half-planes through the axis, instead of a tier and its score.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Probe {
    /// Parts of the band, each on its own mesh.
    bands: Vec<ProbeBand>,
    /// Azimuths of the half-planes, degrees from +x towards +y.
    planes_deg: Vec<f64>,
    /// Angles off the axis in every half-plane, degrees.
    theta_deg: Vec<f64>,
    /// Also solve the exit driven with velocity (r/a)^2, (r/a)^4, ... up to this many shapes in all (default 1,
    /// the flat piston). They share one factorisation, and any smooth round wavefront is a sum of them.
    /// `p` then has one more level: `[frequency][shape][plane][angle]`.
    #[serde(default)]
    radial_shapes: Option<usize>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct ProbeBand {
    freqs: Vec<f64>,
    /// Element sizes, mm: throat, mouth, baffle, rear.
    sizes: [f64; 4],
}

/// The solver of one process. A CUDA context and its compiled kernels are
/// opened once and shared by every design.
pub enum Engine {
    Cpu,
    #[cfg(feature = "cuda")]
    Cuda { solver: horn_bem::CudaSolver, device: String },
}

impl Engine {
    pub fn new(backend: Backend) -> Result<Self> {
        match backend {
            Backend::Cpu => Ok(Engine::Cpu),
            #[cfg(feature = "cuda")]
            Backend::Cuda => {
                let solver = horn_bem::CudaSolver::new(0).context("opening the GPU")?;
                let device = solver.device_name().context("opening the GPU")?;
                Ok(Engine::Cuda { solver, device })
            }
            #[cfg(not(feature = "cuda"))]
            Backend::Cuda => bail!("this horn-cli has no GPU solver: build it with `--features cuda`"),
        }
    }

    /// Refuse a matrix that cannot fit. On the CPU that is the host's memory;
    /// on a GPU only an explicit WAVEOPT_MAX_MATRIX_GB, else the allocation fails.
    fn matrix_limit(&self) -> Option<f64> {
        let explicit = std::env::var("WAVEOPT_MAX_MATRIX_GB").ok().and_then(|v| v.parse::<f64>().ok()).map(|gb| gb * 1e9);
        match self {
            Engine::Cpu => explicit.or(Some(0.5 * crate::cabinet_bem::physical_memory_bytes() as f64)),
            #[cfg(feature = "cuda")]
            Engine::Cuda { .. } => explicit,
        }
    }

    /// Solve every frequency; also what ran it, for the `timings` object.
    fn sweep(&mut self, prep: &PreparedProblem, freqs: &[f64], args: &SolveArgs) -> Result<(Vec<FrequencyResult>, serde_json::Value)> {
        match self {
            Engine::Cpu => {
                // One frequency per thread while the matrices fit in memory (as `box bem`); the threads
                // left over go to each LU. The solver's own sweep runs frequencies one after another
                // above 2,500 unknowns, which leaves most cores idle on a half model.
                let threads = rayon::current_num_threads();
                let budget = args.max_memory_gb.map(|g| g * 1e9).unwrap_or(0.6 * crate::cabinet_bem::physical_memory_bytes() as f64);
                let mut plan = horn_bem::SweepPlan::auto(prep, freqs.len(), budget as usize);
                if let Some(k) = args.concurrency {
                    let k = k.clamp(1, freqs.len());
                    plan = horn_bem::SweepPlan { concurrency: k, lu_threads: (threads / k).max(1) };
                }
                let excitation = vec![prep.element_velocities().to_vec()];
                let results = horn_bem::solve_sweep_multi_planned(prep, freqs, &excitation, plan, |_| {})?;
                let results = results.into_iter().map(|mut r| r.swap_remove(0)).collect();
                Ok((results, json!({ "backend": "cpu", "concurrency": plan.concurrency, "lu_threads": plan.lu_threads })))
            }
            #[cfg(feature = "cuda")]
            Engine::Cuda { solver, device } => {
                let mut problem = solver.prepare(prep)?;
                let results = freqs.iter().map(|&f| problem.solve(f)).collect::<Result<Vec<_>, _>>()?;
                Ok((results, json!({ "backend": "cuda", "device": device, "concurrency": 1 })))
            }
        }
    }
}

/// Did the GPU fail, rather than the design?
fn is_infra(e: &anyhow::Error) -> bool {
    #[cfg(feature = "cuda")]
    return e.chain().any(|c| matches!(c.downcast_ref::<horn_bem::BemError>(), Some(horn_bem::BemError::Cuda(_))));
    #[cfg(not(feature = "cuda"))]
    {
        let _ = e;
        false
    }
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

fn c2(z: &C) -> [f64; 2] {
    [z.re, z.im]
}

pub fn run(args: EvaluateArgs) -> Result<()> {
    if args.tiers {
        return emit(&serde_json::to_value(tiers())?);
    }
    set_threads(args.threads)?;
    let d: WaveguideDesign = crate::wg::read_design(&args.design)?;
    emit(&evaluate(&d, &args.solve, &mut Engine::new(args.solve.backend)?)?)
}

fn set_threads(n: Option<usize>) -> Result<()> {
    if let Some(n) = n {
        rayon::ThreadPoolBuilder::new().num_threads(n).build_global().context("configuring the thread pool")?;
    }
    Ok(())
}

pub fn run_batch(args: BatchArgs) -> Result<()> {
    set_threads(args.threads)?;
    let mut engine = Engine::new(args.solve.backend)?;
    // stdin on its own thread, so a silent client can time out.
    let (tx, rx) = mpsc::sync_channel::<std::io::Result<String>>(1);
    std::thread::spawn(move || {
        for line in std::io::stdin().lock().lines() {
            if tx.send(line).is_err() {
                return;
            }
        }
    });
    loop {
        let line = match args.idle_exit {
            Some(s) => match rx.recv_timeout(Duration::from_secs(s)) {
                Err(mpsc::RecvTimeoutError::Timeout) => return Ok(()),
                r => r.ok(),
            },
            None => rx.recv().ok(),
        };
        let Some(line) = line else { return Ok(()) };
        let line = line.context("reading stdin")?;
        if line.trim().is_empty() {
            continue;
        }
        let (row, infra) = batch_line(&line, &args.solve, &mut engine);
        emit(&row)?;
        if infra {
            bail!("the GPU failed: {}", row["error"].as_str().unwrap_or_default());
        }
    }
}

/// One request to one output row, and whether the GPU (not the design) failed.
fn batch_line(line: &str, defaults: &SolveArgs, engine: &mut Engine) -> (serde_json::Value, bool) {
    let r: BatchRequest = match serde_json::from_str(line) {
        Ok(r) => r,
        Err(e) => {
            let id = serde_json::from_str::<serde_json::Value>(line).ok().and_then(|v| v.get("id").cloned());
            return (json!({ "id": id, "error": format!("parsing request: {e}") }), false);
        }
    };
    let args = SolveArgs {
        tier: r.tier.unwrap_or_else(|| defaults.tier.clone()),
        scale: r.scale.unwrap_or(defaults.scale),
        precision: r.precision.unwrap_or_else(|| defaults.precision.clone()),
        ..defaults.clone()
    };
    let solved = match &r.probe {
        Some(p) => probe(&r.design, p, &args, engine),
        None => evaluate(&r.design, &args, engine),
    };
    match solved {
        Ok(mut out) => {
            out["id"] = json!(r.id);
            (out, false)
        }
        Err(e) if is_infra(&e) => (json!({ "id": r.id, "error": format!("{e:#}"), "infra": true }), true),
        Err(e) => (json!({ "id": r.id, "error": format!("{e:#}") }), false),
    }
}

fn emit(v: &serde_json::Value) -> Result<()> {
    let stdout = std::io::stdout();
    let mut lock = stdout.lock();
    serde_json::to_writer(&mut lock, v)?;
    lock.write_all(b"\n")?;
    lock.flush()?;
    Ok(())
}

fn precision(args: &SolveArgs) -> Result<Precision> {
    match args.precision.as_str() {
        "f32" => Ok(Precision::F32),
        "f64" => Ok(Precision::F64),
        p => bail!("precision must be f32 or f64, not {p}"),
    }
}

/// Refuse a mesh whose matrix cannot fit.
fn check_matrix(m: &TaggedMesh, scale: f64, engine: &Engine) -> Result<()> {
    let need = 8.0 * (m.triangles.len() as f64).powi(2);
    if let Some(limit) = engine.matrix_limit().filter(|&limit| need > limit) {
        bail!(
            "mesh × {}: {} triangles needs a {:.1} GB matrix; limit {:.1} GB (set WAVEOPT_MAX_MATRIX_GB to raise it)",
            scale,
            m.triangles.len(),
            need / 1e9,
            limit / 1e9
        );
    }
    Ok(())
}

/// The BEM problem of a meshed design: metres, mouth plane at z = 0 (as
/// `RustBem.solve`), throat driven at 1 m/s.
fn prepare(m: &TaggedMesh, depth_mm: f64, points: Vec<[f64; 3]>, precision: Precision) -> Result<PreparedProblem> {
    let depth_m = depth_mm / 1000.0;
    let vertices: Vec<[f64; 3]> = m.vertices.iter().map(|v| [v[0] * 1e-3, v[1] * 1e-3, v[2] * 1e-3 - depth_m]).collect();
    let symmetry = match m.symmetry {
        WgSymmetry::Off => Symmetry::Off,
        WgSymmetry::X => Symmetry::X,
        WgSymmetry::Xy => Symmetry::XY,
    };
    let problem = Problem {
        mesh: BemMesh { vertices, triangles: m.triangles.clone(), tags: m.tags.clone() },
        velocities: [(SOURCE_TAG, C::new(1.0, 0.0))].into_iter().collect(),
        element_velocities: None,
        observation_points: points,
    };
    let options = SolveOptions { symmetry, precision, ..SolveOptions::default() };
    PreparedProblem::new(problem, options).context("preparing the BEM problem")
}

fn throat_impedance(r: &FrequencyResult) -> C {
    r.impedance_by_tag.get(&SOURCE_TAG).or_else(|| r.impedance_by_tag.values().next()).copied().unwrap_or(C::new(f64::NAN, f64::NAN))
}

/// Solve a design at the caller's frequencies and half-planes. `p` is
/// `[frequency][plane][angle]` as `[re, im]` at 2 m, frequencies in band order.
fn probe(d: &WaveguideDesign, probe: &Probe, args: &SolveArgs, engine: &mut Engine) -> Result<serde_json::Value> {
    let t0 = Instant::now();
    let precision = precision(args)?;
    if let Err(e) = d.validate() {
        bail!("invalid design: {}", e.join("; "));
    }
    let positive = |v: &[f64]| !v.is_empty() && v.iter().all(|x| x.is_finite() && *x > 0.0);
    if probe.bands.is_empty() || !probe.bands.iter().all(|b| positive(&b.freqs) && positive(&b.sizes)) {
        bail!("probe bands need positive frequencies and mesh sizes");
    }
    if probe.planes_deg.is_empty() || probe.theta_deg.is_empty() {
        bail!("probe needs planes_deg and theta_deg");
    }
    let shapes = probe.radial_shapes.unwrap_or(1);
    if !(1..=6).contains(&shapes) {
        bail!("radial_shapes must be within 1..6");
    }
    let points: Vec<[f64; 3]> = probe
        .planes_deg
        .iter()
        .flat_map(|az| {
            let (sa, ca) = az.to_radians().sin_cos();
            probe.theta_deg.iter().map(move |t| {
                let (st, ct) = t.to_radians().sin_cos();
                [DISTANCE_M * st * ca, DISTANCE_M * st * sa, DISTANCE_M * ct]
            })
        })
        .collect();
    let (mut freqs, mut p, mut z, mut unknowns, mut ran) = (vec![], vec![], vec![], vec![], json!(null));
    for band in &probe.bands {
        let [throat, mouth, baffle, rear] = band.sizes;
        let m = bem_body(d, &MeshSizing { throat, mouth, baffle, rear, lens: mouth });
        check_matrix(&m, 1.0, engine)?;
        let prep = prepare(&m, d.depth, points.clone(), precision)?;
        unknowns.push(prep.num_unknowns());
        let planes = |r: &FrequencyResult| -> Vec<Vec<[f64; 2]>> {
            r.pressure_at_points.chunks(probe.theta_deg.len()).map(|row| row.iter().map(c2).collect()).collect()
        };
        if probe.radial_shapes.is_some() {
            let a = d.source_radius();
            let excitations: Vec<Vec<C>> = (0..shapes)
                .map(|n| {
                    m.triangles
                        .iter()
                        .zip(prep.element_velocities())
                        .map(|(t, v)| {
                            let c = |k: usize| t.iter().map(|&i| m.vertices[i as usize][k]).sum::<f64>() / 3.0;
                            *v * ((c(0).powi(2) + c(1).powi(2)) / (a * a)).min(1.0).powi(n as i32)
                        })
                        .collect()
                })
                .collect();
            let results = match engine {
                Engine::Cpu => {
                    let plan = horn_bem::SweepPlan { concurrency: 1, lu_threads: rayon::current_num_threads() };
                    horn_bem::solve_sweep_multi_planned(&prep, &band.freqs, &excitations, plan, |_| {})?
                }
                #[cfg(feature = "cuda")]
                Engine::Cuda { solver, device } => {
                    ran = json!({ "backend": "cuda", "device": device, "concurrency": 1 });
                    let mut problem = solver.prepare(&prep)?;
                    let drives: Vec<&[C]> = excitations.iter().map(Vec::as_slice).collect();
                    band.freqs.iter().map(|&f| problem.solve_multi(f, &drives)).collect::<Result<Vec<_>, _>>()?
                }
            };
            for r in results {
                freqs.push(r[0].frequency_hz);
                z.push(c2(&throat_impedance(&r[0])));
                p.push(json!(r.iter().map(planes).collect::<Vec<_>>()));
            }
            continue;
        }
        let (results, how) = engine.sweep(&prep, &band.freqs, args).context("BEM sweep")?;
        ran = how;
        for r in &results {
            freqs.push(r.frequency_hz);
            p.push(json!(planes(r)));
            z.push(c2(&throat_impedance(r)));
        }
    }
    Ok(json!({
        "kind": "wg-probe",
        "version": EVALUATE_VERSION,
        "name": d.name,
        "precision": args.precision,
        "freqs": freqs,
        "p": p,
        "z": z,
        "unknowns": unknowns,
        "solver": ran,
        "timings": { "total_s": t0.elapsed().as_secs_f64(), "threads": rayon::current_num_threads() },
    }))
}

pub fn evaluate(d: &WaveguideDesign, args: &SolveArgs, engine: &mut Engine) -> Result<serde_json::Value> {
    let t0 = Instant::now();
    let tier = tiers().into_iter().find(|t| t.name == args.tier).with_context(|| format!("unknown waveguide tier {}", args.tier))?;
    let precision = precision(args)?;
    if let Err(e) = d.validate() {
        bail!("invalid design: {}", e.join("; "));
    }

    // 1. Mesh (as `horn-cli wg bem --tier <mesh> --scale <scale>`).
    let t = Instant::now();
    let sizing = MeshSizing::by_name(tier.mesh).context("tier mesh sizing")?.refined(args.scale).map_err(anyhow::Error::msg)?;
    let m = bem_body(d, &sizing);
    let summary = bem_summary(&m);
    let mesh_s = t.elapsed().as_secs_f64();
    check_matrix(&m, args.scale, engine)?;
    let resolution = mesh_resolution(&summary.max_edge_mm_by_tag, tier.freqs.iter().cloned().fold(f64::NEG_INFINITY, f64::max));

    // 2. Problem: metres, mouth plane at z = 0 (as `RustBem.solve`), throat driven at 1 m/s.
    let (angles, hpts, vpts) = crate::cabinet_bem::arc_points(DISTANCE_M, tier.step_deg);
    let n_arc = angles.len();
    let mut points = hpts;
    points.extend(vpts);
    let prep = prepare(&m, d.depth, points, precision)?;
    let unknowns = prep.num_unknowns();

    // 3. Sweep.
    let t = Instant::now();
    let (results, ran) = engine.sweep(&prep, &tier.freqs, args).context("BEM sweep")?;
    let solve_s = t.elapsed().as_secs_f64();

    // 4. Score.
    let t = Instant::now();
    let polars = Polars {
        freqs: results.iter().map(|r| r.frequency_hz).collect(),
        angles: angles.clone(),
        h: results.iter().map(|r| r.pressure_at_points[..n_arc].to_vec()).collect(),
        v: results.iter().map(|r| r.pressure_at_points[n_arc..2 * n_arc].to_vec()).collect(),
    };
    let z: Vec<C> = results.iter().map(throat_impedance).collect();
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
            "threads": rayon::current_num_threads(),
        },
        "solver": ran,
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

#[cfg(test)]
mod tests {
    use super::*;

    fn args() -> SolveArgs {
        SolveArgs { backend: Backend::Cpu, tier: "quick".into(), scale: 1.0, precision: "f32".into(), concurrency: None, max_memory_gb: Some(1.0), raw: false }
    }

    #[test]
    fn batch_rows_match_evaluate_and_bad_designs_do_not_stop_the_batch() {
        let d = horn_geometry::waveguide::presets::by_name("Round OS").unwrap();
        let mut bad = d.clone();
        bad.depth = -5.0;
        let mut engine = Engine::Cpu;

        let (row, infra) = batch_line(&json!({ "id": "bad", "design": bad }).to_string(), &args(), &mut engine);
        assert_eq!((row["id"].as_str(), infra), (Some("bad"), false));
        assert!(row["error"].as_str().unwrap().contains("invalid design"), "{row}");

        let (row, infra) = batch_line(r#"{"id":"broken","design":3}"#, &args(), &mut engine);
        assert_eq!((row["id"].as_str(), infra), (Some("broken"), false));
        assert!(row["error"].is_string());

        // The request's tier overrides the batch default.
        let defaults = SolveArgs { tier: "full".into(), ..args() };
        let (row, _) = batch_line(&json!({ "id": "a", "design": d, "tier": "quick" }).to_string(), &defaults, &mut engine);
        let single = evaluate(&d, &args(), &mut engine).unwrap();
        assert_eq!(row["id"], "a");
        assert_eq!(row["tier"], "quick");
        assert_eq!(row["analysis"]["score"], single["analysis"]["score"]);
        assert_eq!(row["solver"]["backend"], "cpu");
    }

    #[test]
    fn a_probe_returns_the_same_pressures_as_the_tier() {
        let d = horn_geometry::waveguide::presets::by_name("Round OS").unwrap();
        let tier = tiers().into_iter().find(|t| t.name == "quick").unwrap();
        let s = MeshSizing::quick();
        let req = json!({ "id": "p", "design": d, "probe": {
            "bands": [{ "freqs": [tier.freqs[0]], "sizes": [s.throat, s.mouth, s.baffle, s.rear] }],
            "planes_deg": [0.0, 90.0], "theta_deg": [0.0, 45.0],
        }});
        let (row, infra) = batch_line(&req.to_string(), &args(), &mut Engine::Cpu);
        assert!(!infra && row["error"].is_null(), "{row}");
        let full = evaluate(&d, &SolveArgs { raw: true, ..args() }, &mut Engine::Cpu).unwrap();
        // The arcs run -180..180 in 5 degree steps: 45 degrees is entry 45.
        for (plane, arc) in ["h", "v"].iter().enumerate() {
            for k in 0..2 {
                let (a, b) = (row["p"][0][plane][1][k].as_f64().unwrap(), full["raw"][arc][0][45][k].as_f64().unwrap());
                assert!((a - b).abs() <= 1e-6 * b.abs().max(1e-3), "{arc} {a} {b}");
            }
        }
        // The first radial shape is the flat piston.
        let mut shaped = req.clone();
        shaped["probe"]["radial_shapes"] = json!(3);
        let (many, _) = batch_line(&shaped.to_string(), &args(), &mut Engine::Cpu);
        assert_eq!(many["p"][0].as_array().unwrap().len(), 3, "{many}");
        for plane in 0..2 {
            let (a, b) = (many["p"][0][0][plane][1][0].as_f64().unwrap(), row["p"][0][plane][1][0].as_f64().unwrap());
            assert!((a - b).abs() <= 1e-5 * b.abs().max(1e-3), "{a} {b}");
        }
        let (row, _) = batch_line(&json!({ "id": "x", "design": d, "probe": { "bands": [], "planes_deg": [0.0], "theta_deg": [0.0] }}).to_string(), &args(), &mut Engine::Cpu);
        assert!(row["error"].as_str().unwrap().contains("probe bands"));
    }

    #[cfg(not(feature = "cuda"))]
    #[test]
    fn cuda_needs_the_feature() {
        assert!(Engine::new(Backend::Cuda).err().unwrap().to_string().contains("--features cuda"));
    }

    /// The GPU against the CPU on a real design. Needs an NVIDIA GPU.
    #[cfg(feature = "cuda")]
    #[test]
    #[ignore]
    fn cuda_matches_cpu() {
        let d = horn_geometry::waveguide::presets::by_name("Round OS").unwrap();
        let cpu = evaluate(&d, &args(), &mut Engine::Cpu).unwrap();
        let gpu = evaluate(&d, &args(), &mut Engine::new(Backend::Cuda).unwrap()).unwrap();
        assert_eq!(gpu["solver"]["backend"], "cuda");
        let (a, b) = (cpu["analysis"]["score"].as_f64().unwrap(), gpu["analysis"]["score"].as_f64().unwrap());
        assert!((a - b).abs() <= 0.1, "cpu {a} gpu {b}");
    }
}
