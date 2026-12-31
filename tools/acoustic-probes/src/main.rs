//! acoustic-probes: small BEM searches on objectives other than beamwidth.
//!
//! Each probe asks whether an objective is worth a real search: can the
//! solver compute it, does it move across the design space, and does a
//! cheap search find something a designer would not have guessed. Results
//! go to `runs/probes/<probe>/` as one JSON object per solved design
//! (`rows.jsonl`) and a `summary.json`.

use std::path::PathBuf;

use anyhow::Result;
use clap::{Parser, Subcommand};

mod bem;
mod entry;
mod hd;
mod mid;
mod num;
mod realgeo;
mod rings;
mod wg;

#[derive(Parser)]
#[command(name = "acoustic-probes", about = "Small BEM searches on objectives other than beamwidth")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Probes 1 and 2: where a dome waveguide's sound comes from (time) and how much louder it gets (level)
    Wg {
        #[arg(long, default_value = "runs/probes/wg")]
        out: PathBuf,
        /// Designs in the Latin hypercube sample
        #[arg(long, default_value_t = 60)]
        samples: usize,
        /// Solves for each of the two local searches
        #[arg(long, default_value_t = 20)]
        local: usize,
        #[arg(long, default_value_t = 20261228)]
        seed: u64,
        /// Where the on-axis delay should sit, behind the mouth plane (mm, negative)
        #[arg(long, default_value_t = -30.0, allow_hyphen_values = true)]
        target_mm: f64,
    },
    /// Re-solve rows of the waveguide probe on a finer mesh
    WgCheck {
        #[arg(long, default_value = "runs/probes/wg")]
        out: PathBuf,
        /// Row ids, comma separated
        #[arg(long, value_delimiter = ',')]
        ids: Vec<String>,
        /// Element size multiplier (smaller is finer)
        #[arg(long, default_value_t = 0.7)]
        scale: f64,
    },
    /// Probe 3: quarter-wave trenches in the baffle against edge ripple
    Rings {
        #[arg(long, default_value = "runs/probes/rings")]
        out: PathBuf,
        #[arg(long, default_value_t = 50)]
        samples: usize,
        /// Solves for the two local searches together
        #[arg(long, default_value_t = 36)]
        local: usize,
        #[arg(long, default_value_t = 20261228)]
        seed: u64,
        /// Trenches per design
        #[arg(long, default_value_t = 2)]
        rings: usize,
        /// Element size on the baffle front (mm)
        #[arg(long, default_value_t = 9.0)]
        h: f64,
    },
    /// Re-solve rows of the rings probe on a finer mesh and a denser frequency grid
    RingsCheck {
        #[arg(long, default_value = "runs/probes/rings")]
        out: PathBuf,
        /// Row ids, comma separated
        #[arg(long, value_delimiter = ',')]
        ids: Vec<String>,
        #[arg(long, default_value_t = 6.0)]
        h: f64,
        #[arg(long, default_value_t = 60)]
        freqs: usize,
    },
    /// Probe 4: midrange ports in the wall of a published horn
    Entry {
        #[arg(long, default_value = "runs/probes/entry")]
        out: PathBuf,
        /// A findings points file holding the horn
        #[arg(long, default_value = "web/public/findings/wgs3/fs-points.json")]
        points: PathBuf,
        #[arg(long, default_value = "fs-EL-La039")]
        design_id: String,
        /// Solves for the two local searches together
        #[arg(long, default_value_t = 24)]
        local: usize,
        #[arg(long, default_value_t = 20261228)]
        seed: u64,
    },
    /// Probe 5: what the shape does to distortion, from the driver's excursion and from the air
    Hd {
        #[arg(long, default_value = "runs/probes/hd-dome")]
        out: PathBuf,
        /// dome (SB26ADC in the 004 baffle) | de250 (free-standing ellipse)
        #[arg(long, default_value = "dome")]
        family: String,
        /// For de250: a findings points file holding the base horn
        #[arg(long, default_value = "web/public/findings/wgs3/fs-points.json")]
        points: PathBuf,
        #[arg(long, default_value = "fs-EL-La039")]
        design_id: String,
        #[arg(long, default_value_t = 60)]
        samples: usize,
        /// Solves for each of the two local searches
        #[arg(long, default_value_t = 16)]
        local: usize,
        #[arg(long, default_value_t = 20261228)]
        seed: u64,
    },
    /// Re-solve rows of the distortion probe on a finer mesh
    HdCheck {
        #[arg(long, default_value = "runs/probes/hd-dome")]
        out: PathBuf,
        #[arg(long, default_value = "dome")]
        family: String,
        /// Row ids, comma separated
        #[arg(long, value_delimiter = ',')]
        ids: Vec<String>,
        /// Element size multiplier (smaller is finer)
        #[arg(long, default_value_t = 0.7)]
        scale: f64,
    },
    /// Mid-entry study: solve a batch of port layouts and export the horn as a two-port network
    Mid {
        /// One job per line: {"id", "origin", "ports": {"x", "length", "width", "angle_deg"}, "chamber": null | {"duct_mm", "depth_mm", "expand", "h_mm"}}.
        /// Without "ports" the job is the unported horn, throat drive only. With a "chamber" the port is cut through the wall (give the model a wall thick enough to hold it: --wall-mm).
        #[arg(long)]
        jobs: PathBuf,
        /// Rows are appended here, one JSON object per solved job
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value = "web/public/findings/wgs3/fs-points.json")]
        points: PathBuf,
        #[arg(long, default_value = "fs-EL-La039")]
        design_id: String,
        /// Element sizes (mm): throat, mouth, outer body, rear
        #[arg(long, value_delimiter = ',', default_value = "4.5,9,22,45")]
        sizing: Vec<f64>,
        /// Horn wall thickness in the model (mm); 0 keeps the design's own
        #[arg(long, default_value_t = 0.0)]
        wall_mm: f64,
        /// Body thickness behind the throat plane in the model (mm); 0 keeps the design's own
        #[arg(long, default_value_t = 0.0)]
        rear_mm: f64,
        #[arg(long, default_value_t = 200.0)]
        fmin: f64,
        #[arg(long, default_value_t = 5000.0)]
        fmax: f64,
        #[arg(long, default_value_t = 30)]
        nf: usize,
        /// Core-seconds this batch may spend (solve seconds × threads); it stops before passing it
        #[arg(long)]
        budget_s: f64,
        /// Name of the study, for the ledger
        #[arg(long)]
        study: String,
        #[arg(long, default_value = "runs/probes/mid/cpu-ledger.jsonl")]
        ledger: PathBuf,
        /// Build every job's mesh and print one JSON object per job on stdout (unknowns, areas, volumes, or why it was rejected) without solving
        #[arg(long)]
        dry_run: bool,
    },
    /// Mid-entry study: write the horn's wall and outer shell profiles
    MidHorn {
        #[arg(long, default_value = "runs/probes/mid/horn.json")]
        out: PathBuf,
        #[arg(long, default_value = "web/public/findings/wgs3/fs-points.json")]
        points: PathBuf,
        #[arg(long, default_value = "fs-EL-La039")]
        design_id: String,
        #[arg(long, value_delimiter = ',', default_value = "4.5,9,22,45")]
        sizing: Vec<f64>,
        #[arg(long, default_value_t = 0.0)]
        wall_mm: f64,
        #[arg(long, default_value_t = 0.0)]
        rear_mm: f64,
    },
    /// Mid-entry study: write one job's mesh (vertices in mm, triangles, tags) for inspection and drawing
    MidMesh {
        /// The job as JSON, as one line of a jobs file
        #[arg(long)]
        job: String,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value = "web/public/findings/wgs3/fs-points.json")]
        points: PathBuf,
        #[arg(long, default_value = "fs-EL-La039")]
        design_id: String,
        #[arg(long, value_delimiter = ',', default_value = "4.5,9,22,45")]
        sizing: Vec<f64>,
        #[arg(long, default_value_t = 0.0)]
        wall_mm: f64,
        #[arg(long, default_value_t = 0.0)]
        rear_mm: f64,
    },
    /// Re-solve rows of the entry probe on the studio's Full mesh
    EntryCheck {
        #[arg(long, default_value = "runs/probes/entry")]
        out: PathBuf,
        #[arg(long, default_value = "web/public/findings/wgs3/fs-points.json")]
        points: PathBuf,
        #[arg(long, default_value = "fs-EL-La039")]
        design_id: String,
        /// Row ids, comma separated
        #[arg(long, value_delimiter = ',')]
        ids: Vec<String>,
    },
}

fn family_of(name: &str) -> Result<hd::Family> {
    match name {
        "dome" => Ok(hd::Family::Dome),
        "de250" => Ok(hd::Family::De250),
        other => anyhow::bail!("unknown family {other}: dome or de250"),
    }
}

fn sizing4(v: &[f64]) -> Result<[f64; 4]> {
    <[f64; 4]>::try_from(v).map_err(|_| anyhow::anyhow!("--sizing takes four element sizes: throat,mouth,outer,rear"))
}

fn main() -> Result<()> {
    match Cli::parse().command {
        Command::Mid { jobs, out, points, design_id, sizing, wall_mm, rear_mm, fmin, fmax, nf, budget_s, study, ledger, dry_run } => {
            mid::run(mid::Args { jobs, out, points, design_id, sizing: sizing4(&sizing)?, wall_mm, rear_mm, fmin, fmax, nf, budget_s, study, ledger, dry_run })
        }
        Command::MidHorn { out, points, design_id, sizing, wall_mm, rear_mm } => mid::horn_profile(&points, &design_id, sizing4(&sizing)?, wall_mm, rear_mm, &out),
        Command::MidMesh { job, out, points, design_id, sizing, wall_mm, rear_mm } => mid::mesh_dump(&points, &design_id, sizing4(&sizing)?, wall_mm, rear_mm, &job, &out),
        Command::Wg { out, samples, local, seed, target_mm } => wg::run(wg::Args { out, samples, local, seed, target_mm }),
        Command::WgCheck { out, ids, scale } => wg::check(&out, &ids, scale),
        Command::EntryCheck { out, points, design_id, ids } => entry::check(&out, &points, &design_id, &ids),
        Command::Hd { out, family, points, design_id, samples, local, seed } => hd::run(hd::Args { out, family: family_of(&family)?, points, design_id, samples, local, seed }),
        Command::HdCheck { out, family, ids, scale } => hd::check(&out, family_of(&family)?, &ids, scale),
        Command::Rings { out, samples, local, seed, rings, h } => rings::run(rings::Args { out, samples, local, seed, rings, h }),
        Command::RingsCheck { out, ids, h, freqs } => rings::check(&out, &ids, h, freqs),
        Command::Entry { out, points, design_id, local, seed } => entry::run(entry::Args { out, points, design_id, local, seed }),
    }
}
