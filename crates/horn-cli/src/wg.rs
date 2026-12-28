//! `wg` subcommands: JSON interface to the waveguide family, used by the
//! studio server. Designs are read from a file path or `-` (stdin).

use std::io::{Read, Write};

use anyhow::{Context, Result};
use clap::Subcommand;
use horn_geometry::waveguide::{checks, presets, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, bem_payload, print_body, MeshSizing};
use serde_json::json;

#[derive(Subcommand)]
pub enum WgCommand {
    /// Print all built-in presets as a JSON array
    Presets,
    /// Instant checks (rule-of-thumb acoustics, geometry, printability)
    Check {
        /// Design JSON path or `-`
        design: String,
    },
    /// Closed BEM body (mm), reduced by symmetry
    Bem {
        design: String,
        /// Sizing preset: quick | full
        #[arg(long, default_value = "quick")]
        tier: String,
        /// Override sizes: throat,mouth,baffle,rear (mm)
        #[arg(long)]
        sizes: Option<String>,
        /// Multiply all sizes by this (0.1..=1; smaller is finer and slower)
        #[arg(long, default_value_t = 1.0)]
        scale: f64,
        /// Write the mesh as STL instead of JSON
        #[arg(long)]
        stl: Option<String>,
    },
    /// Mesh, solve (horn-bem) and score one design: the studio's waveguide job without Python
    Evaluate(crate::wg_eval::EvaluateArgs),
    /// `evaluate` for a stream of designs in one process: JSON lines in, JSON lines out
    EvaluateBatch(crate::wg_eval::BatchArgs),
    /// Printable solid (no holes) + hole specs + printability report
    Print {
        design: String,
        /// Sizing preset: preview | print (fine, for print/mould masters)
        #[arg(long, default_value = "preview")]
        tier: String,
        /// Write the solid (without holes) as binary STL
        #[arg(long)]
        stl: Option<String>,
        /// Omit the mesh from the JSON output
        #[arg(long)]
        no_mesh: bool,
    },
}

pub(crate) fn read_design(path: &str) -> Result<WaveguideDesign> {
    let mut text = String::new();
    if path == "-" {
        std::io::stdin().read_to_string(&mut text)?;
    } else if let Some(name) = path.strip_prefix("preset:") {
        return presets::by_name(name).with_context(|| format!("unknown preset {name}"));
    } else {
        text = std::fs::read_to_string(path).with_context(|| format!("reading {path}"))?;
    }
    let d: WaveguideDesign = serde_json::from_str(&text).context("parsing design JSON")?;
    Ok(d)
}

fn sizing(tier: &str, sizes: Option<&str>) -> Result<MeshSizing> {
    if let Some(s) = sizes {
        let v: Vec<f64> = s.split(',').map(|x| x.trim().parse()).collect::<Result<_, _>>()?;
        anyhow::ensure!(v.len() == 4 || v.len() == 5, "--sizes needs throat,mouth,baffle,rear[,lens]");
        return Ok(MeshSizing { throat: v[0], mouth: v[1], baffle: v[2], rear: v[3], lens: v.get(4).copied().unwrap_or(v[1]) });
    }
    MeshSizing::by_name(tier).with_context(|| format!("unknown tier {tier}"))
}

fn emit(v: serde_json::Value) -> Result<()> {
    let out = std::io::stdout();
    let mut lock = out.lock();
    serde_json::to_writer(&mut lock, &v)?;
    lock.write_all(b"\n")?;
    Ok(())
}

pub fn run(cmd: WgCommand) -> Result<()> {
    match cmd {
        WgCommand::Presets => emit(serde_json::to_value(presets::all())?),
        WgCommand::Check { design } => {
            let d = read_design(&design)?;
            emit(serde_json::to_value(checks::instant_report(&d))?)
        }
        WgCommand::Bem { design, tier, sizes, scale, stl } => {
            let d = read_design(&design)?;
            if let Err(e) = d.validate() {
                anyhow::bail!("invalid design: {}", e.join("; "));
            }
            let sz = sizing(&tier, sizes.as_deref())?.refined(scale).map_err(anyhow::Error::msg)?;
            let m = bem_body(&d, &sz);
            if let Some(path) = stl {
                horn_mesh::write_stl_file(&m.to_horn_mesh(), &path).map_err(|e| anyhow::anyhow!("{e}"))?;
            }
            emit(bem_payload(&d, &sz, &m))
        }
        WgCommand::Evaluate(args) => crate::wg_eval::run(args),
        WgCommand::EvaluateBatch(args) => crate::wg_eval::run_batch(args),
        WgCommand::Print { design, tier, stl, no_mesh } => {
            let d = read_design(&design)?;
            if let Err(e) = d.validate() {
                anyhow::bail!("invalid design: {}", e.join("; "));
            }
            let p = print_body(&d, &sizing(&tier, None)?);
            if let Some(path) = stl {
                horn_mesh::write_stl_file(&p.mesh.to_horn_mesh(), &path).map_err(|e| anyhow::anyhow!("{e}"))?;
            }
            if no_mesh {
                emit(json!({"units": "mm", "holes": p.holes, "cuts": p.cuts, "parts": p.parts, "brackets": p.brackets, "report": p.report}))
            } else {
                emit(serde_json::to_value(&p)?)
            }
        }
    }
}
