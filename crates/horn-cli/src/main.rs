//! horn-cli: Command-line interface for the horn optimizer.
//!
//! Provides subcommands for:
//! - generate: Generate a horn mesh from parameters
//! - simulate: Run an acoustic simulation
//! - optimize: Run an optimization loop
//! - info: Display solver/hardware info

use clap::{Parser, Subcommand};

mod cabinet_bem;
mod enclosure;
mod ocarina;
mod search;
mod wg;

#[derive(Parser)]
#[command(name = "horn-optimizer")]
#[command(version = "0.1.0")]
#[command(about = "Parametric horn/waveguide geometry optimization with BEM++")]
struct Cli {
    #[command(subcommand)]
    command: Commands,

    /// Verbose output (-v, -vv)
    #[arg(short, long, action = clap::ArgAction::Count)]
    verbose: u8,
}

#[derive(Subcommand)]
enum Commands {
    /// Generate a horn mesh from a TOML config file
    Generate {
        /// Path to TOML config file
        config: String,

        /// Output path for the mesh file
        #[arg(short, long, default_value = "outputs/meshes/horn.stl")]
        output: String,

        /// Output format (stl or obj)
        #[arg(short, long, default_value = "stl")]
        format: String,
    },

    /// Run an acoustic simulation on a generated mesh
    Simulate {
        /// Path to TOML config file
        config: String,

        /// Path to the mesh file (if different from default)
        #[arg(short, long)]
        mesh: Option<String>,

        /// Output directory for results
        #[arg(short, long, default_value = "outputs/simulations")]
        output_dir: String,
    },

    /// Run an optimization loop
    Optimize {
        /// Path to TOML optimization config file
        config: String,

        /// Output directory for results
        #[arg(short, long, default_value = "outputs")]
        output_dir: String,
    },

    /// Display system and solver information
    Info,

    /// Baffle-mounted waveguide designs (JSON in mm/deg)
    #[command(subcommand)]
    Wg(wg::WgCommand),

    /// Loudspeaker enclosures: driver + box lumped model (JSON, catalogue units)
    #[command(subcommand, name = "box")]
    Box(enclosure::BoxCommand),

    /// Vessel flutes: pitch model, tuner, BEM bodies, print recipe (JSON, mm)
    #[command(subcommand)]
    Ocarina(ocarina::OcarinaCommand),
}

fn main() -> anyhow::Result<()> {
    let cli = Cli::parse();

    // Set up logging
    let log_level = match cli.verbose {
        0 => "warn",
        1 => "info",
        _ => "debug",
    };
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or(log_level)).init();

    match cli.command {
        Commands::Generate { config, output, format } => {
            cmd_generate(&config, &output, &format)?;
        }
        Commands::Simulate { config, mesh, output_dir } => {
            cmd_simulate(&config, mesh.as_deref(), &output_dir)?;
        }
        Commands::Optimize { config, output_dir } => {
            cmd_optimize(&config, &output_dir)?;
        }
        Commands::Info => {
            cmd_info()?;
        }
        Commands::Wg(cmd) => {
            wg::run(cmd)?;
        }
        Commands::Box(cmd) => {
            enclosure::run(cmd)?;
        }
        Commands::Ocarina(cmd) => {
            ocarina::run(cmd)?;
        }
    }

    Ok(())
}

fn cmd_generate(config_path: &str, output: &str, format: &str) -> anyhow::Result<()> {
    // Load TOML config directly into HornParams
    let config_str = std::fs::read_to_string(config_path)?;

    // Try to parse as full HornParams
    let params: horn_geometry::params::HornParams = toml::from_str(&config_str)
        .map_err(|e| anyhow::anyhow!("Failed to parse config: {}", e))?;

    params.validate()?;

    let mesh = match params.horn_type {
        horn_geometry::types::HornType::Axisymmetric => {
            horn_geometry::axisymmetric::generate_axisymmetric(&params)?
        }
        horn_geometry::types::HornType::Rectangular => {
            horn_geometry::rectangular::generate_rectangular(&params)?
        }
        _ => {
            anyhow::bail!("Unsupported horn type for direct generation");
        }
    };

    // Export
    match format {
        "stl" => horn_mesh::export::write_stl_file(&mesh, output)
            .map_err(|e| anyhow::anyhow!("STL export failed: {}", e))?,
        "obj" => horn_mesh::export::write_obj_file(&mesh, output)
            .map_err(|e| anyhow::anyhow!("OBJ export failed: {}", e))?,
        _ => anyhow::bail!("Unsupported format: {}", format),
    }

    // Print quality metrics
    let quality = horn_mesh::quality::MeshQuality::analyze(&mesh);
    println!("Mesh generated: {}", output);
    println!("  Vertices: {}", quality.vertex_count);
    println!("  Faces:    {}", quality.face_count);
    println!("  Quality:  {:.2}%", quality.quality_score * 100.0);

    if !quality.warnings.is_empty() {
        println!("  Warnings:");
        for w in &quality.warnings {
            println!("    - {}", w);
        }
    }

    Ok(())
}

fn cmd_simulate(config_path: &str, mesh_path: Option<&str>, output_dir: &str) -> anyhow::Result<()> {
    std::fs::create_dir_all(output_dir)?;

    // Load config
    let config_str = std::fs::read_to_string(config_path)?;
    let params: horn_geometry::params::HornParams = toml::from_str(&config_str)?;
    params.validate()?;

    // Generate mesh if not provided
    let mesh_path = match mesh_path {
        Some(p) => p.to_string(),
        None => {
            let p = format!("{}/horn.stl", output_dir);
            let mesh = horn_geometry::axisymmetric::generate_axisymmetric(&params)?;
            horn_mesh::export::write_stl_file(&mesh, &p)
                .map_err(|e| anyhow::anyhow!("STL export failed: {}", e))?;
            p
        }
    };

    // Run solver
    let solver = horn_optimize::PythonSolver::new("python/bem_solver/solve.py")?;

    if !solver.check_available() {
        println!("Python3 not available. Cannot run simulation.");
        println!("Mesh generated at: {}", mesh_path);
        return Ok(());
    }

    println!("Running simulation...");
    let output = solver.solve(&mesh_path, &params.frequencies, params.speed_of_sound)?;

    // Save results
    let results_path = format!("{}/results.json", output_dir);
    std::fs::write(&results_path, serde_json::to_string_pretty(&output)?)?;

    println!("Simulation complete!");
    println!("  Results: {}", results_path);
    println!("  On-axis SPL:");
    for (f, spl) in output.frequencies.iter().zip(output.on_axis_spl.iter()) {
        println!("    {} Hz: {:.1} dB", f, spl);
    }

    Ok(())
}

fn cmd_optimize(config_path: &str, output_dir: &str) -> anyhow::Result<()> {
    println!("Starting optimization...");
    println!("  Config: {}", config_path);
    println!("  Output: {}", output_dir);

    let result = horn_optimize::run_optimization(config_path, output_dir)?;

    println!("\nOptimization complete!");
    println!("  Best objective: {:.6}", result.best_objective);
    println!("  Best parameters:");

    let mut keys: Vec<&String> = result.best_params.keys().collect();
    keys.sort();
    for key in keys {
        println!("    {} = {:.6}", key, result.best_params[key]);
    }

    if let Some(ref mesh) = result.best_mesh_path {
        println!("  Best mesh: {}", mesh);
    }

    // Save results
    let results_path = format!("{}/optimization_results.json", output_dir);
    std::fs::write(&results_path, serde_json::to_string_pretty(&result)?)?;
    println!("  Results saved: {}", results_path);

    Ok(())
}

fn cmd_info() -> anyhow::Result<()> {
    println!("Horn Optimizer v0.1.0");
    println!("======================");
    println!();

    // Rust info
    println!("Rust version: {}", rustc_version());

    // Python info
    match std::process::Command::new("python3")
        .arg("--version")
        .output()
    {
        Ok(output) => {
            println!(
                "Python: {}",
                String::from_utf8_lossy(&output.stdout).trim()
            );
        }
        Err(_) => {
            println!("Python: Not available");
        }
    }

    // GPU info (attempt)
    check_gpu();

    // Check solver
    if let Ok(solver) = horn_optimize::PythonSolver::new("python/bem_solver/solve.py") {
    if solver.check_available() {
        match solver.version() {
            Ok(version) => println!("Solver: {}", version),
            Err(_) => println!("Solver: Available (version unknown)"),
        }
    } else {
        println!("Solver: Python not available");
    }
    }

    println!();
    println!("Supported horn types:");
    println!("  - Axisymmetric (revolved profile)");
    println!("  - Rectangular waveguide");
    println!("  - (Spline-defined - coming soon)");
    println!();
    println!("Flare profiles:");
    println!("  - Conical, Exponential, Hyperbolic");
    println!("  - Tractrix, Le Cléac'h, OS Waveguide");
    println!();
    println!("Optimization methods:");
    println!("  - Nelder-Mead, Random Search, Particle Swarm");
    println!("  - (Bayesian Optimization - coming soon)");

    Ok(())
}

fn rustc_version() -> String {
    std::process::Command::new("rustc")
        .arg("--version")
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|_| "unknown".to_string())
}

fn check_gpu() {
    // Try to detect CUDA
    if let Ok(_output) = std::process::Command::new("nvidia-smi").output() {
        println!("GPU: NVIDIA (CUDA available)");
        return;
    }

    // Try OpenCL
    if let Ok(_output) = std::process::Command::new("clinfo").arg("-l").output() {
        println!("GPU: OpenCL available");
        return;
    }

    println!("GPU: Not detected (CPU-only mode)");
    println!("  (Install CUDA or OpenCL for GPU acceleration)");
}
