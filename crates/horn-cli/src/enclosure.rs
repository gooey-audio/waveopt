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
        /// Add the nonlinearity proxy (`nonlinear`: H2/H3/THD, compression,
        /// port compression and Strouhal), always on the lumped load
        #[arg(long)]
        nonlinear: bool,
        /// Source voltage of the nonlinear analysis (V rms; default
        /// `sim.voltage`). Implies `--nonlinear`.
        #[arg(long)]
        drive: Option<f64>,
        /// Frequencies of the nonlinear analysis (Hz, comma-separated;
        /// default 8 from 0.7·f_res to 200 Hz). Implies `--nonlinear`.
        #[arg(long, value_delimiter = ',', num_args = 1..)]
        nl_freqs: Option<Vec<f64>>,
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
    },
}

fn read_text(path: &str) -> Result<String> {
    let mut text = String::new();
    if path == "-" {
        std::io::stdin().read_to_string(&mut text)?;
    } else {
        text = std::fs::read_to_string(path).with_context(|| format!("reading {path}"))?;
    }
    Ok(text)
}

fn read_design(path: &str) -> Result<EnclosureDesign> {
    if let Some(name) = path.strip_prefix("preset:") {
        return presets::by_name(name).with_context(|| format!("unknown preset {name}"));
    }
    let text = read_text(path)?;
    let d: EnclosureDesign = serde_json::from_str(&text).context("parsing enclosure JSON")?;
    Ok(d)
}

fn emit(v: serde_json::Value) -> Result<()> {
    let out = std::io::stdout();
    let mut lock = out.lock();
    serde_json::to_writer(&mut lock, &v)?;
    lock.write_all(b"\n")?;
    Ok(())
}

pub fn run(cmd: BoxCommand) -> Result<()> {
    match cmd {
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
        BoxCommand::Solve { design, radiation_load, piston, nonlinear, drive, nl_freqs } => {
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
            let r = if nonlinear || drive.is_some() || nl_freqs.is_some() {
                let opts = horn_lem::NonlinearOptions { drive_v: drive, freqs: nl_freqs };
                horn_lem::solve_nonlinear(&d, load, &opts)
            } else {
                horn_lem::solve(&d, load)
            }
            .map_err(|e| anyhow::anyhow!("{e}"))?;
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
        BoxCommand::Preview { design, detail, stl } => {
            let d = read_design(&design)?;
            if let Err(e) = d.validate() {
                anyhow::bail!("invalid design: {}", e.join("; "));
            }
            let p = horn_mesh::cabinet_mesh::cabinet_preview(&d, detail);
            if let Some(path) = stl {
                horn_mesh::write_stl_file(&p.mesh.to_horn_mesh(), &path).map_err(|e| anyhow::anyhow!("{e}"))?;
            }
            emit(json!({ "units": "mm", "mesh": p.mesh, "radiators": p.radiators }))
        }
    }
}
