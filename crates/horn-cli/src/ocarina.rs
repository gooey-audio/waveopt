//! `ocarina` subcommands: JSON interface to the vessel-flute family (pitch
//! model, tuner, BEM bodies, print recipe). Designs are read from a file
//! path, `preset:<name>` or `-` (stdin).

use std::io::Read;

use anyhow::{bail, Context, Result};
use clap::Subcommand;
use horn_geometry::ocarina::OcarinaDesign;
use horn_mesh::ocarina_mesh::{self, OcarinaSizing};

#[derive(Subcommand)]
pub enum OcarinaCommand {
    /// Print all built-in (tuned) presets as a JSON array
    Presets,
    /// Predicted pitch per fingering (JSON)
    Predict { design: String },
    /// Auto-tune hole sizes and body size: `{design, report}` (JSON)
    Tune { design: String },
    /// horn-bem problem for one fingering: `{problem, ...}` (SI units)
    Bem {
        design: String,
        /// Open hole indices, comma separated (empty = all closed)
        #[arg(long, default_value = "")]
        open: String,
        #[arg(long, default_value = "quick")]
        tier: String,
        /// Print only the bare horn-bem problem, with these frequencies (Hz, comma separated)
        #[arg(long)]
        frequencies: Option<String>,
    },
    /// Boolean recipe for the printable solid (JSON)
    Recipe { design: String },
}

fn read_design(path: &str) -> Result<OcarinaDesign> {
    if let Some(name) = path.strip_prefix("preset:") {
        return horn_ocarina::presets().into_iter().find(|d| d.name == name).with_context(|| format!("unknown preset {name}"));
    }
    let mut text = String::new();
    if path == "-" {
        std::io::stdin().read_to_string(&mut text)?;
    } else {
        text = std::fs::read_to_string(path).with_context(|| format!("reading {path}"))?;
    }
    let d: OcarinaDesign = serde_json::from_str(&text).context("ocarina JSON")?;
    if let Err(e) = d.validate() {
        bail!("invalid design: {}", e.join("; "));
    }
    Ok(d)
}

fn list<T: std::str::FromStr>(s: &str) -> Result<Vec<T>> {
    s.split(',').filter(|p| !p.trim().is_empty()).map(|p| p.trim().parse::<T>().map_err(|_| anyhow::anyhow!("bad list item {p:?}"))).collect()
}

pub fn run(cmd: OcarinaCommand) -> Result<()> {
    let out = match cmd {
        OcarinaCommand::Presets => serde_json::to_value(horn_ocarina::presets())?,
        OcarinaCommand::Predict { design } => serde_json::to_value(horn_ocarina::predict(&read_design(&design)?))?,
        OcarinaCommand::Tune { design } => {
            let (design, report) = horn_ocarina::tune(&read_design(&design)?).map_err(anyhow::Error::msg)?;
            serde_json::json!({ "design": design, "report": report })
        }
        OcarinaCommand::Bem { design, open, tier, frequencies } => {
            let d = read_design(&design)?;
            let sizing = OcarinaSizing::by_name(&tier).with_context(|| format!("unknown tier {tier}"))?;
            let mut p = ocarina_mesh::bem_problem(&d, &list::<usize>(&open)?, sizing);
            match frequencies {
                Some(f) => {
                    let mut problem = p["problem"].take();
                    problem["frequencies"] = serde_json::to_value(list::<f64>(&f)?)?;
                    problem
                }
                None => p,
            }
        }
        OcarinaCommand::Recipe { design } => ocarina_mesh::print_recipe(&read_design(&design)?),
    };
    println!("{}", serde_json::to_string(&out)?);
    Ok(())
}
