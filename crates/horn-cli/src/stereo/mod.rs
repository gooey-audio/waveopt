//! `box stereo`: finite-radius horizontal transfer functions of separate
//! pistons. Geometry × frequency is the expensive part. Every mix reuses
//! those complex fields, including on subsequent invocations.

mod coverage;
mod dsp;
mod field;

use std::path::PathBuf;

use anyhow::{ensure, Context, Result};
use horn_bem::Complex64 as C;
use horn_mesh::cabinet_bem::{validate_stereo_with_centre, Guide, Piston};
use serde::{Deserialize, Serialize};

#[derive(clap::Args)]
pub struct Args {
    /// TOML study, e.g. specs/stereo-pair.toml
    spec: PathBuf,
    /// Report and field cache directory (default runs/stereo/<spec stem>[-points])
    #[arg(short, long)]
    out: Option<PathBuf>,
    /// Free-space point-source control, no baffle or guides, exact finite distances
    #[arg(long)]
    points: bool,
    /// Only flush pistons, omitting the guide search
    #[arg(long)]
    flat: bool,
    /// Replace the centre spacings in mm (comma-separated)
    #[arg(long, value_delimiter = ',')]
    spacing_mm: Vec<f64>,
    /// Replace frequency grid (increasing comma list or lo:hi:n in Hz)
    #[arg(long)]
    freqs: Option<String>,
    /// Override BEM mesh target edge (mm)
    #[arg(long)]
    edge_mm: Option<f64>,
    /// Export the meshed cabinets (closed acoustic surfaces in mm) as STL
    #[arg(long, conflicts_with = "points")]
    stl: bool,
    /// Export complex mixed responses at every sample to responses.csv
    #[arg(long)]
    csv: bool,
    /// Additional named XYZ field samples (JSON array of {name, xyz_m})
    #[arg(long)]
    probes: Option<PathBuf>,
    /// Evaluate only the routes. Write the complex drive bank to stdout as JSON
    #[arg(long, conflicts_with_all = ["points", "stl", "csv", "out", "probes"])]
    weights_only: bool,
    /// Factor even and odd X blocks separately on exactly mirrored cabinets
    #[arg(long, conflicts_with_all = ["points", "weights_only"])]
    parity: bool,
    /// Dense matrix and LU precision (f32 or f64). Integration always uses f64
    #[arg(long, default_value = "f32", value_parser = crate::enclosure::parse_precision, conflicts_with_all = ["points", "weights_only"])]
    precision: horn_bem::Precision,
    /// Worker threads (default all cores)
    #[arg(short = 'j', long)]
    threads: Option<usize>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Probe {
    name: String,
    xyz_m: [f64; 3],
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Spec {
    size_mm: [f64; 3],
    pair_radius_mm: f64,
    #[serde(default)]
    pair_y_mm: f64,
    centre: Option<Piston>,
    #[serde(default)]
    listener_y_mm: f64,
    spacings_mm: Vec<f64>,
    #[serde(default)]
    guides: Vec<Guide>,
    #[serde(default)]
    centre_guides: Vec<Guide>,
    #[serde(default)]
    probes: Vec<Probe>,
    frequencies_hz: Vec<f64>,
    distances_m: Vec<f64>,
    step_deg: f64,
    sector_deg: f64,
    edge_mm: f64,
    mixes: Vec<dsp::Mix>,
}

#[derive(Clone, Debug, Serialize)]
struct Layout {
    spacing_mm: f64,
    guide: Option<Guide>,
    centre_guide: Option<Guide>,
    pistons: Vec<Piston>,
}

#[derive(Serialize)]
struct Rejection {
    spacing_mm: f64,
    guide: Option<Guide>,
    centre_guide: Option<Guide>,
    reason: String,
}

impl Spec {
    fn validate(&self) -> Result<()> {
        let increasing = |a: &[f64]| {
            !a.is_empty()
                && a.iter().all(|v| v.is_finite() && *v > 0.0)
                && a.windows(2).all(|w| w[1] > w[0])
        };
        ensure!(
            increasing(&self.frequencies_hz),
            "frequencies_hz must be positive and increasing"
        );
        ensure!(
            increasing(&self.distances_m),
            "distances_m must be positive and increasing"
        );
        ensure!(
            self.distances_m[0] > self.size_mm[0] / 2000.0,
            "listener arcs must extend beyond the cabinet sides"
        );
        ensure!(
            self.listener_y_mm.is_finite(),
            "listener_y_mm must be finite"
        );
        ensure!(
            increasing(&self.spacings_mm),
            "spacings_mm must be positive and increasing"
        );
        ensure!(
            self.edge_mm.is_finite() && self.edge_mm >= 3.0,
            "edge_mm must be at least 3 mm"
        );
        let mut names = std::collections::HashSet::new();
        let [w, h, d] = self.size_mm.map(|v| v * 1e-3);
        for probe in &self.probes {
            let [x, y, z] = probe.xyz_m;
            ensure!(
                !probe.name.trim().is_empty() && names.insert(&probe.name),
                "probe names must be unique and nonempty"
            );
            ensure!(
                probe.xyz_m.iter().all(|v| v.is_finite())
                    && (x.abs() > w / 2.0 || y.abs() > h / 2.0 || z > 0.0 || z < -d),
                "probe {:?} must lie outside the cabinet envelope",
                probe.name
            );
        }
        ensure!(
            self.centre.is_some() || self.centre_guides.is_empty(),
            "centre_guides need a centre piston"
        );
        let cells = 90.0 / self.step_deg;
        ensure!(
            (1.0..=900.0).contains(&cells) && (cells.round() - cells).abs() < 1e-8,
            "step_deg must divide 90° evenly and be at least 0.1°"
        );
        ensure!(
            (self.step_deg..=90.0).contains(&self.sector_deg),
            "sector_deg must be between step_deg and 90°"
        );
        ensure!(
            !self.mixes.is_empty(),
            "provide at least one [[mixes]] entry"
        );
        for (i, mix) in self.mixes.iter().enumerate() {
            mix.validate(self.n_drivers())?;
            ensure!(
                !self.mixes[..i].iter().any(|m| m.name == mix.name),
                "duplicate mix name {:?}",
                mix.name
            );
        }
        Ok(())
    }

    fn n_drivers(&self) -> usize {
        if self.centre.is_some() {
            3
        } else {
            2
        }
    }

    fn angles(&self) -> Vec<f64> {
        let n = (90.0 / self.step_deg).round() as i32;
        (-n..=n).map(|i| i as f64 * 90.0 / n as f64).collect()
    }

    fn layouts(&self) -> (Vec<Layout>, Vec<Rejection>) {
        let mut layouts = Vec::new();
        let mut skipped = Vec::new();
        for &spacing_mm in &self.spacings_mm {
            let mut pistons = [-0.5, 0.5]
                .map(|sign| Piston {
                    x_mm: sign * spacing_mm,
                    y_mm: self.pair_y_mm,
                    radius_mm: self.pair_radius_mm,
                })
                .to_vec();
            pistons.extend(self.centre);
            for guide in std::iter::once(None).chain(self.guides.iter().copied().map(Some)) {
                for centre_guide in
                    std::iter::once(None).chain(self.centre_guides.iter().copied().map(Some))
                {
                    match validate_stereo_with_centre(self.size_mm, &pistons, guide, centre_guide) {
                        Ok(()) => layouts.push(Layout {
                            spacing_mm,
                            guide,
                            centre_guide,
                            pistons: pistons.clone(),
                        }),
                        Err(reason) => skipped.push(Rejection {
                            spacing_mm,
                            guide,
                            centre_guide,
                            reason,
                        }),
                    }
                }
            }
        }
        (layouts, skipped)
    }
}

/// Diagnostic for the plain, in-phase pair only. No cabinet, amplitude
/// mismatch, delay, guide or distance corrections enter this formula.
fn first_null_deg(spacing_mm: f64, hz: f64) -> Option<f64> {
    let s = horn_lem::C / (2.0 * spacing_mm * 1e-3 * hz);
    (s <= 1.0).then(|| s.asin().to_degrees())
}

#[derive(Serialize)]
struct Geometry {
    #[serde(flatten)]
    layout: Layout,
    first_null_hz: f64,
    first_null_deg: Vec<Option<f64>>,
    #[serde(flatten)]
    field: field::Field,
}

#[derive(Serialize)]
struct MixResponse {
    name: String,
    /// [frequency][piston][Mid, Side]
    weights: Vec<Vec<[C; 2]>>,
}

#[derive(Serialize)]
struct Study {
    kind: &'static str,
    version: u32,
    model: &'static str,
    solver_revision: Option<&'static str>,
    sound_speed_m_s: f64,
    volume_velocity_m3_s: f64,
    x_parity: bool,
    matrix_precision: Option<horn_bem::Precision>,
    spec: Spec,
    angles_deg: Vec<f64>,
    geometries: Vec<Geometry>,
    skipped: Vec<Rejection>,
    mixes: Vec<MixResponse>,
    rankings: Vec<coverage::Ranking>,
}

fn report(json: &str) -> String {
    // A mix name may contain a closing script tag.
    include_str!("report.html").replacen("__STEREO_JSON__", &json.replace('<', "\\u003c"), 1)
}

pub fn run(args: Args) -> Result<()> {
    let mut spec: Spec = toml::from_str(
        &std::fs::read_to_string(&args.spec)
            .with_context(|| format!("reading {}", args.spec.display()))?,
    )
    .context("reading stereo study")?;
    if let Some(f) = args.freqs {
        spec.frequencies_hz = crate::enclosure::parse_freqs(&f)?;
    }
    if !args.spacing_mm.is_empty() {
        spec.spacings_mm = args.spacing_mm;
    }
    if args.flat || args.points {
        spec.guides.clear();
        spec.centre_guides.clear();
    }
    if let Some(edge) = args.edge_mm {
        spec.edge_mm = edge;
    }
    if let Some(path) = args.probes {
        spec.probes = serde_json::from_slice(&std::fs::read(&path)?)
            .with_context(|| format!("reading probes from {}", path.display()))?;
    }
    spec.validate()?;
    let mixes: Vec<_> = spec
        .mixes
        .iter()
        .map(|m| MixResponse {
            name: m.name.clone(),
            weights: spec
                .frequencies_hz
                .iter()
                .map(|&f| m.weights(f, spec.n_drivers()))
                .collect(),
        })
        .collect();
    if args.weights_only {
        serde_json::to_writer(std::io::stdout(), &mixes)?;
        return Ok(());
    }
    ensure!(
        !args.parity || spec.centre.is_none_or(|p| p.x_mm == 0.0),
        "--parity requires a centred third piston"
    );
    let (layouts, skipped) = spec.layouts();
    for r in &skipped {
        eprintln!(
            "skipping {} mm, {:?}, {:?}: {}",
            r.spacing_mm, r.guide, r.centre_guide, r.reason
        );
    }
    ensure!(!layouts.is_empty(), "no feasible layouts");
    if let Some(n) = args.threads {
        rayon::ThreadPoolBuilder::new()
            .num_threads(n)
            .build_global()?;
    }
    let out = args.out.unwrap_or_else(|| {
        let stem = args.spec.file_stem().unwrap_or_default().to_string_lossy();
        PathBuf::from("runs/stereo").join(format!(
            "{stem}{}",
            if args.points { "-points" } else { "" }
        ))
    });
    std::fs::create_dir_all(&out)?;
    let angles_deg = spec.angles();
    let model = if args.points { "points" } else { "bem" };
    let mut geometries = Vec::new();
    let mut rankings = Vec::new();
    let points = field::observers(&spec, &angles_deg);
    eprintln!(
        "{model}: {} layouts × {} frequencies × {} observers, {} mixes",
        layouts.len(),
        spec.frequencies_hz.len(),
        points.len(),
        mixes.len()
    );
    for (g, layout) in layouts.into_iter().enumerate() {
        eprintln!(
            "geometry {g}: {} mm, {:?}, {:?}",
            layout.spacing_mm, layout.guide, layout.centre_guide
        );
        let field = if args.points {
            field::points(&spec, &layout, &points)
        } else {
            let stl = args.stl.then(|| out.join(format!("geometry-{g}.stl")));
            field::bem(
                &spec,
                &layout,
                &points,
                &out.join("fields"),
                stl.as_deref(),
                args.parity,
                args.precision,
            )
            .with_context(|| format!("geometry {g}"))?
        };
        for warning in &field.warnings {
            eprintln!("  warning: {warning}");
        }
        for (m, mix) in mixes.iter().enumerate() {
            rankings.push(coverage::rank(&spec, &angles_deg, &field, mix, g, m));
        }
        geometries.push(Geometry {
            first_null_hz: horn_lem::C / (2.0 * layout.spacing_mm * 1e-3),
            first_null_deg: spec
                .frequencies_hz
                .iter()
                .map(|&f| first_null_deg(layout.spacing_mm, f))
                .collect(),
            layout,
            field,
        });
    }
    let spread = |r: &coverage::Ranking| r.spread_db.unwrap_or(f64::INFINITY);
    rankings.sort_by(|a, b| spread(a).total_cmp(&spread(b)));
    let study = Study {
        kind: "stereo_study",
        version: 1,
        model,
        solver_revision: if args.points {
            None
        } else {
            field::solver_revision()
        },
        sound_speed_m_s: horn_lem::C,
        volume_velocity_m3_s: field::FLOW,
        x_parity: args.parity,
        matrix_precision: (!args.points).then_some(args.precision),
        spec,
        angles_deg,
        geometries,
        skipped,
        mixes,
        rankings,
    };
    let json = serde_json::to_string(&study)?;
    std::fs::write(out.join("study.json"), &json)?;
    std::fs::write(out.join("index.html"), report(&json))?;
    if args.csv {
        coverage::export_csv(&study, &out.join("responses.csv"))?;
    }
    eprintln!(
        "report: {}  ·  data: {}",
        out.join("index.html").display(),
        out.join("study.json").display()
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn examples_fit_and_crossovers_preserve_total_mid_flow_magnitude() {
        for text in [
            include_str!("../../../../specs/stereo-pair.toml"),
            include_str!("../../../../specs/stereo-crossover.toml"),
        ] {
            let spec: Spec = toml::from_str(text).unwrap();
            spec.validate().unwrap();
            let (layouts, skipped) = spec.layouts();
            assert_eq!(
                layouts.len(),
                spec.spacings_mm.len() * (1 + spec.guides.len()) * (1 + spec.centre_guides.len())
            );
            assert!(skipped.is_empty());
            for mix in &spec.mixes {
                if mix.routes.iter().any(|r| r.delay_ms != 0.0) {
                    continue;
                }
                for &f in &spec.frequencies_hz {
                    let drives = mix.weights(f, spec.n_drivers());
                    let mid: C = drives.iter().map(|d| d[0]).sum();
                    let side: C = drives.iter().map(|d| d[1]).sum();
                    assert!((mid.norm() - 2.0).abs() < 1e-10, "{} at {f}", mix.name);
                    assert!(side.norm() < 1e-10);
                }
            }
        }
    }

    #[test]
    fn rejects_bad_grids_and_keeps_feasible_designs() {
        let mut s: Spec =
            toml::from_str(include_str!("../../../../specs/stereo-pair.toml")).unwrap();
        s.spacings_mm = vec![50.0, 196.0];
        assert_eq!(s.layouts().0.len(), 1 + s.guides.len());
        assert_eq!(s.layouts().1.len(), 1 + s.guides.len());
        for step in [0.0, 7.0, 100.0, f64::NAN] {
            s.step_deg = step;
            assert!(s.validate().is_err());
        }
        s.step_deg = 1.0;
        s.distances_m = vec![s.size_mm[0] / 2000.0];
        assert!(s.validate().is_err());
        s.distances_m = vec![1.0];
        s.frequencies_hz.reverse();
        assert!(s.validate().is_err());
    }

    #[test]
    fn probes_must_be_named_unique_and_outside_the_cabinet() {
        let mut spec: Spec =
            toml::from_str(include_str!("../../../../specs/stereo-crossover.toml")).unwrap();
        let xyz = spec.probes[0].xyz_m;
        for point in [[0.0; 3], [0.0, 0.0, -0.01], [f64::NAN, 0.0, 1.0]] {
            spec.probes[0].xyz_m = point;
            assert!(spec.validate().is_err());
        }
        spec.probes[0].xyz_m = xyz;
        spec.probes[0].name.clear();
        assert!(spec.validate().is_err());
        spec.probes[0].name = spec.probes[1].name.clone();
        assert!(spec.validate().is_err());
    }

    #[test]
    fn standalone_report_escapes_user_labels() {
        let payload = r#"{"label":"</script><script>alert(1)</script>"}"#;
        let html = report(payload);
        assert!(!html.contains("__STEREO_JSON__"));
        assert!(!html.contains("<script>alert(1)"));
        assert!(html.contains(r#"\u003c/script>"#));
    }
}
