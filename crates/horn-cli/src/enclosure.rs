//! `box` subcommands: JSON interface to the enclosure family (lumped
//! driver/box model), used by the studio server. Designs are read from a
//! file path, `preset:<name>` or `-` (stdin).

use std::io::{Read, Write};

use anyhow::{Context, Result};
use clap::Subcommand;
use horn_geometry::enclosure::{drivers, presets, EnclosureDesign};
use horn_lem::{Load, RadiationTable};
use serde_json::json;

#[derive(Subcommand)]
pub enum BoxCommand {
    /// Study stereo interference, driver spacing, guide geometry and Mid/Side DSP
    Stereo(Box<crate::stereo::Args>),
    /// Print all built-in enclosure presets as a JSON array
    Presets,
    /// Print the built-in drivers and passive radiators
    Drivers,
    /// Validate a design (JSON array of problems, empty when valid)
    Check {
        /// Design JSON path, `preset:<name>` or `-`
        design: String,
    },
    /// Derive the dependent values (net volume from the cabinet, port length
    /// from a target Fb, drivers and ports kept on their panels, slot 0
    /// mirrored into the legacy fields) and print the updated design JSON.
    /// Same as the studio's `enclosure_sync_json`; `solve` does not sync.
    Sync {
        /// Design JSON path, `preset:<name>` or `-`
        design: String,
    },
    /// Lumped-element solve: SPL, impedance, excursion, port velocity, ...
    Solve {
        design: String,
        /// BEM radiation load JSON path. With `-` for both the design and the
        /// load, stdin holds `{"design": ..., "load": ...}`.
        #[arg(long)]
        radiation_load: Option<String>,
        /// Use the baffled-piston radiation impedance instead of the lumped air mass
        #[arg(long)]
        piston: bool,
    },
    /// Cabinet panel vibration (horn-fem): `{design, structure}` or a design
    /// with `structure`. Prints the analysis JSON; with `--progress`, NDJSON
    /// `status` / `freq` lines then `{"type":"analysis","analysis":...}`.
    Vibration {
        design: String,
        #[arg(long)]
        progress: bool,
        /// Only validate: print `{errors, structure}` (normalised settings)
        #[arg(long)]
        check: bool,
    },
    /// Print the structural material presets (JSON array)
    Materials,
    /// Cabinet preview mesh (mm): rounded box plus cone/port disks
    Preview {
        design: String,
        /// Element size scale (1 = default)
        #[arg(long, default_value_t = 1.0)]
        detail: f64,
        /// Write the mesh as STL
        #[arg(long)]
        stl: Option<String>,
        /// The cabinet BEM mesh (closed, conforming radiators) instead
        #[arg(long)]
        bem: bool,
        /// BEM tier for `--bem` (sets the element size)
        #[arg(long, default_value = "lf-quick")]
        tier: String,
    },
    /// Cabinet BEM of a parametric design: mesh, BEM sweep (all radiators
    /// from one LU per frequency), radiation load, lumped model with that
    /// load, polars, figures and score. Progress on stderr; the result JSON
    /// on stdout (or `--out`).
    ///
    /// DESIGN is a JSON path, `preset:<name>`, `blob:<saved design name>`
    /// (the studio's Blob store; needs WAVEOPT_BLOB_TOKEN or
    /// BLOB_READ_WRITE_TOKEN and curl) or `-`.
    Bem {
        design: String,
        /// lf-screen (16 freqs to 1.5 kHz), lf-quick (24 to 2 kHz), lf-full (48 to 3 kHz)
        #[arg(long, default_value = "lf-quick")]
        tier: String,
        /// Override the tier's frequencies: `lo:hi:n` (geometric) or a comma list (Hz)
        #[arg(long)]
        freqs: Option<String>,
        /// Headline scorer: flat or preference (both are always computed)
        #[arg(long, default_value = "flat")]
        scorer: String,
        /// Target JSON (`enclosure_score.Target`): a path or inline JSON
        #[arg(long)]
        target: Option<String>,
        /// Matrix precision: f32 (default, as the studio) or f64
        #[arg(long, default_value = "f32")]
        precision: String,
        /// Worker threads (default: all cores)
        #[arg(long, short = 'j')]
        threads: Option<usize>,
        /// Frequencies solved at once (default: as many as threads and the
        /// memory budget allow; leftover threads go to each LU)
        #[arg(long)]
        concurrency: Option<usize>,
        /// Memory budget for the matrices in flight, GB (default: 60 % of RAM)
        #[arg(long)]
        max_memory_gb: Option<f64>,
        /// Write the result JSON here instead of stdout
        #[arg(long, short = 'o')]
        out: Option<String>,
        /// NDJSON progress events on stderr instead of human lines
        #[arg(long)]
        progress: bool,
        /// No progress on stderr
        #[arg(long, short = 'q')]
        quiet: bool,
        /// Solve only every n-th frequency from i (`i/n`, e.g. `0/4`) and
        /// write a part file; join the parts with `box bem-merge`
        #[arg(long)]
        shard: Option<String>,
    },
    /// Join the part files of `box bem --shard i/n` (any order) and finish
    /// the run: radiation load, lumped model, polars, figures and score.
    /// The result is the same as one unsharded `box bem`.
    BemMerge {
        /// Part files (all n shards of one run)
        #[arg(required = true)]
        parts: Vec<String>,
        /// Write the result JSON here instead of stdout
        #[arg(long, short = 'o')]
        out: Option<String>,
        /// NDJSON progress events on stderr instead of human lines
        #[arg(long)]
        progress: bool,
        /// No progress on stderr
        #[arg(long, short = 'q')]
        quiet: bool,
    },
    /// Enclosure search from a TOML spec (plan H5): sample, lumped screen,
    /// BEM of the best, local search, rescore, select, export. Every stage
    /// is resumable; `--shard i/n` splits the BEM stages over machines.
    Search(Box<crate::search::SearchArgs>),
}

pub(crate) fn read_text(path: &str) -> Result<String> {
    let mut text = String::new();
    if path == "-" {
        std::io::stdin().read_to_string(&mut text)?;
    } else {
        text = std::fs::read_to_string(path).with_context(|| format!("reading {path}"))?;
    }
    Ok(text)
}

/// A saved design from the studio's Blob store (`waveopt/designs/<name>.json`),
/// fetched with curl (no TLS stack in this binary).
fn read_blob(name: &str) -> Result<String> {
    let token = std::env::var("WAVEOPT_BLOB_TOKEN")
        .or_else(|_| std::env::var("BLOB_READ_WRITE_TOKEN"))
        .context("blob: designs need WAVEOPT_BLOB_TOKEN (or BLOB_READ_WRITE_TOKEN)")?;
    let parts: Vec<&str> = token.split('_').collect();
    if parts.len() < 5 || parts[..3] != ["vercel", "blob", "rw"] {
        anyhow::bail!("the blob token is not a Vercel Blob read-write token");
    }
    let prefix = std::env::var("WAVEOPT_DESIGNS_PREFIX").unwrap_or_else(|_| "waveopt/designs/".into());
    let path = format!("{prefix}{name}.json");
    let enc: String = path
        .bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' | b'/' => (b as char).to_string(),
            _ => format!("%{b:02X}"),
        })
        .collect();
    let url = format!("https://{}.private.blob.vercel-storage.com/{enc}?cache=0", parts[3].to_lowercase());
    let out = std::process::Command::new("curl")
        .args(["-sS", "--fail-with-body", "-H"])
        .arg(format!("authorization: Bearer {token}"))
        .arg(&url)
        .output()
        .context("running curl")?;
    if !out.status.success() {
        anyhow::bail!("could not fetch saved design {name:?} from the Blob store: {}", String::from_utf8_lossy(&out.stdout).trim());
    }
    String::from_utf8(out.stdout).context("blob is not UTF-8")
}

pub(crate) fn read_design(path: &str) -> Result<EnclosureDesign> {
    if let Some(name) = path.strip_prefix("preset:") {
        return presets::by_name(name).with_context(|| format!("unknown preset {name}"));
    }
    let text = match path.strip_prefix("blob:") {
        Some(name) => read_blob(name)?,
        None => read_text(path)?,
    };
    let d: EnclosureDesign = serde_json::from_str(&text).context("parsing enclosure JSON")?;
    Ok(d)
}

/// `lo:hi:n` (geometric) or `f1,f2,...` (Hz, increasing).
pub(crate) fn parse_freqs(spec: &str) -> Result<Vec<f64>> {
    let bad = || anyhow::anyhow!("--freqs must be lo:hi:n or a comma list of increasing positive Hz");
    let f: Vec<f64> = if let [lo, hi, n] = spec.split(':').collect::<Vec<_>>()[..] {
        let (lo, hi, n): (f64, f64, usize) = (lo.parse().map_err(|_| bad())?, hi.parse().map_err(|_| bad())?, n.parse().map_err(|_| bad())?);
        if n < 2 {
            return Err(bad());
        }
        (0..n).map(|i| lo * (hi / lo).powf(i as f64 / (n - 1) as f64)).collect()
    } else {
        spec.split(',').map(|x| x.trim().parse::<f64>().map_err(|_| bad())).collect::<Result<_>>()?
    };
    if f.is_empty() || f.iter().any(|x| !(x.is_finite() && *x > 0.0)) || f.windows(2).any(|w| w[1] <= w[0]) {
        return Err(bad());
    }
    Ok(f)
}

/// `--target`: a `horn_score::Target` JSON path or inline JSON; the default target when absent.
pub(crate) fn parse_target(target: Option<&str>) -> Result<horn_score::Target> {
    let target: horn_score::Target = match target {
        None => horn_score::Target::default(),
        Some(s) => {
            let text = if s.trim_start().starts_with('{') { s.to_string() } else { read_text(s)? };
            serde_json::from_str(&text).context("parsing the target JSON")?
        }
    };
    target.validate().map_err(|e| anyhow::anyhow!("{e}"))?;
    Ok(target)
}

/// A file-name-safe version of a design name.
pub(crate) fn slug(name: &str) -> String {
    let s: String = name.chars().map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '.' { c } else { '_' }).collect();
    if s.is_empty() {
        "design".into()
    } else {
        s
    }
}

/// Write a result to `out`, to stdout when it is redirected, or (in a
/// terminal) to `runs/bem/<stem>.json` (gitignored).
fn write_result(result: serde_json::Value, out: Option<String>, stem: &str, quiet: bool) -> Result<()> {
    match out {
        Some(path) => {
            std::fs::write(&path, serde_json::to_vec(&result)?).with_context(|| format!("writing {path}"))?;
            if !quiet {
                eprintln!("  result: {path}");
            }
            Ok(())
        }
        None if std::io::IsTerminal::is_terminal(&std::io::stdout()) => {
            let path = format!("runs/bem/{stem}.json");
            std::fs::create_dir_all("runs/bem")?;
            std::fs::write(&path, serde_json::to_vec(&result)?).with_context(|| format!("writing {path}"))?;
            if !quiet {
                eprintln!("  result: {path}  (stdout gets the JSON when redirected; or use --out FILE)");
            }
            Ok(())
        }
        None => emit(result),
    }
}

fn emit(v: serde_json::Value) -> Result<()> {
    let out = std::io::stdout();
    let mut lock = out.lock();
    serde_json::to_writer(&mut lock, &v)?;
    lock.write_all(b"\n")?;
    Ok(())
}

pub(crate) fn parse_precision(value: &str) -> Result<horn_bem::Precision> {
    match value {
        "f32" => Ok(horn_bem::Precision::F32),
        "f64" => Ok(horn_bem::Precision::F64),
        _ => anyhow::bail!("precision must be f32 or f64"),
    }
}

pub fn run(cmd: BoxCommand) -> Result<()> {
    match cmd {
        BoxCommand::Stereo(args) => crate::stereo::run(*args),
        BoxCommand::Bem { design, tier, freqs, scorer, target, precision, threads, concurrency, max_memory_gb, out, progress, quiet, shard } => {
            if let Some(n) = threads {
                rayon::ThreadPoolBuilder::new().num_threads(n).build_global().context("configuring the thread pool")?;
            }
            let d = read_design(&design)?;
            let mut t = crate::cabinet_bem::tier(&tier)?;
            if let Some(spec) = freqs {
                t.freqs = parse_freqs(&spec)?;
                t.name = format!("{tier}+freqs");
            }
            let target = parse_target(target.as_deref())?;
            let opts = crate::cabinet_bem::Options {
                tier: t,
                precision: parse_precision(&precision)?,
                scorer: scorer.parse().map_err(|e| anyhow::anyhow!("{e}"))?,
                target,
                concurrency,
                max_memory_bytes: max_memory_gb.filter(|g| g.is_finite() && *g > 0.0).map(|g| (g * 1e9) as usize),
            };
            let p = crate::cabinet_bem::Progress::new(progress, quiet);
            let stem = format!("{}-{}", slug(&d.name), opts.tier.name);
            if let Some(s) = shard {
                let (i, n) = crate::cabinet_bem::parse_shard(&s)?;
                let part = crate::cabinet_bem::solve_part(&d, &opts, (i, n), &p)?;
                if !quiet && !progress {
                    eprintln!("  shard {i}/{n}: {} of {} frequencies; join all {n} parts with `horn-cli box bem-merge`", part.freq_idx.len(), opts.tier.freqs.len());
                }
                return write_result(serde_json::to_value(&part)?, out, &format!("{stem}.part-{i}-of-{n}"), quiet || progress);
            }
            let result = crate::cabinet_bem::run(&d, &opts, &p)?;
            write_result(result, out, &stem, quiet || progress)
        }
        BoxCommand::BemMerge { parts, out, progress, quiet } => {
            let parts: Vec<crate::cabinet_bem::Part> = parts
                .iter()
                .map(|path| serde_json::from_str(&read_text(path)?).with_context(|| format!("parsing the part file {path}")))
                .collect::<Result<_>>()?;
            let merged = crate::cabinet_bem::merge(parts)?;
            let stem = format!("{}-{}", slug(&merged.design.name), merged.tier.name);
            let p = crate::cabinet_bem::Progress::new(progress, quiet);
            let result = crate::cabinet_bem::finish(&merged, &p)?;
            write_result(result, out, &stem, quiet || progress)
        }
        BoxCommand::Search(args) => crate::search::run(*args),
        BoxCommand::Presets => emit(serde_json::to_value(presets::all())?),
        BoxCommand::Drivers => emit(json!({ "drivers": drivers::all(), "radiators": drivers::radiators() })),
        BoxCommand::Check { design } => {
            let d = read_design(&design)?;
            emit(json!(d.validate().err().unwrap_or_default()))
        }
        BoxCommand::Sync { design } => {
            let mut d = read_design(&design)?;
            d.sync();
            emit(serde_json::to_value(d)?)
        }
        BoxCommand::Solve { design, radiation_load, piston } => {
            let (d, load) = if design == "-" && radiation_load.as_deref() == Some("-") {
                #[derive(serde::Deserialize)]
                struct Both {
                    design: EnclosureDesign,
                    load: RadiationTable,
                }
                let b: Both = serde_json::from_str(&read_text("-")?).context("parsing {design, load} JSON")?;
                (b.design, Load::Tabulated(b.load))
            } else {
                (read_design(&design)?, Load::Lumped)
            };
            let load = match radiation_load {
                _ if matches!(load, Load::Tabulated(_)) => load,
                Some(path) => {
                    let t: RadiationTable = serde_json::from_str(&read_text(&path)?).context("parsing radiation load JSON")?;
                    Load::Tabulated(t)
                }
                None if piston => Load::Piston2pi,
                None => Load::Lumped,
            };
            let r = horn_lem::solve(&d, load).map_err(|e| anyhow::anyhow!("{e}"))?;
            emit(serde_json::to_value(r)?)
        }
        BoxCommand::Materials => emit(horn_fem::materials_json()),
        BoxCommand::Vibration { design, progress, check } => {
            let v: serde_json::Value = if let Some(name) = design.strip_prefix("preset:") {
                serde_json::to_value(presets::by_name(name).with_context(|| format!("unknown preset {name}"))?)?
            } else {
                serde_json::from_str(&read_text(&design)?).context("parsing vibration JSON")?
            };
            if check {
                let (errors, structure) = horn_fem::check(&v);
                return emit(json!({ "errors": errors, "structure": structure }));
            }
            let analysis = horn_fem::run(&v, |e| {
                if progress {
                    let line = match e {
                        horn_fem::Event::Status(message) => json!({ "type": "status", "message": message }),
                        horn_fem::Event::Freq { stage, done, total, freq } => json!({ "type": "freq", "stage": stage, "done": done, "total": total, "freq": freq }),
                    };
                    emit(line).map_err(|e| e.to_string())?;
                }
                Ok(())
            })
            .map_err(|e| anyhow::anyhow!("{e}"))?;
            if progress {
                emit(json!({ "type": "analysis", "analysis": analysis }))
            } else {
                emit(analysis)
            }
        }
        BoxCommand::Preview { design, detail, stl, bem, tier } => {
            let d = read_design(&design)?;
            if let Err(e) = d.validate() {
                anyhow::bail!("invalid design: {}", e.join("; "));
            }
            if bem {
                let edge = horn_mesh::cabinet_bem::tier_edge_mm(&tier).with_context(|| format!("unknown tier {tier}"))?;
                let m = horn_mesh::cabinet_bem::cabinet_bem_mesh(&d, edge).map_err(|e| anyhow::anyhow!("{e}"))?;
                if let Some(path) = stl {
                    let tm = horn_mesh::waveguide_mesh::TaggedMesh {
                        vertices: m.vertices.clone(),
                        triangles: m.triangles.clone(),
                        tags: m.tags.clone(),
                        symmetry: horn_geometry::waveguide::Symmetry::Off,
                    };
                    horn_mesh::write_stl_file(&tm.to_horn_mesh(), &path).map_err(|e| anyhow::anyhow!("{e}"))?;
                }
                return emit(json!({ "units": "mm", "mesh": m }));
            }
            let p = horn_mesh::cabinet_mesh::cabinet_preview(&d, detail);
            if let Some(path) = stl {
                horn_mesh::write_stl_file(&p.mesh.to_horn_mesh(), &path).map_err(|e| anyhow::anyhow!("{e}"))?;
            }
            emit(json!({ "units": "mm", "mesh": p.mesh, "radiators": p.radiators }))
        }
    }
}
