//! `horn-bem` JSON CLI.
//!
//! ```text
//! horn-bem [INPUT.json | -] [--threads N]
//! ```
//!
//! Reads one JSON problem (from the file, or stdin when the path is `-` or
//! omitted) and streams one JSON object per line to stdout per frequency.
//! See the crate README for the schema. On error a single line
//! `{"error": "..."}` is written to stdout, the message is repeated on
//! stderr and the exit code is 1 (2 for usage errors).

use horn_bem::{
    solve_frequency_external, solve_sweep, BemError, BemMesh, Complex32, Complex64,
    PreparedProblem, Problem, SolveOptions,
};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::io::{BufRead, BufWriter, Read, Write};
use std::path::Path;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CliInput {
    mesh: BemMesh,
    #[serde(default)]
    velocities: HashMap<u32, Complex64>,
    #[serde(default)]
    element_velocities: Option<Vec<Complex64>>,
    #[serde(default)]
    observation_points: Vec<[f64; 3]>,
    frequencies: Vec<f64>,
    #[serde(default)]
    options: SolveOptions,
}

#[derive(Serialize)]
struct ErrorLine<'a> {
    error: &'a str,
}

const USAGE: &str = "usage: horn-bem [INPUT.json | -] [--threads N] [--tensor-worker DIR]\n\
reads a JSON problem (stdin if no file or '-') and prints one JSON line per frequency";

fn fail(msg: &str, code: i32) -> ! {
    let line = serde_json::to_string(&ErrorLine { error: msg }).unwrap();
    println!("{line}");
    eprintln!("horn-bem: {msg}");
    std::process::exit(code);
}

fn main() {
    let mut path: Option<String> = None;
    let mut threads: Option<usize> = None;
    let mut worker_dir: Option<String> = None;
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        match a.as_str() {
            "-h" | "--help" => {
                eprintln!("{USAGE}");
                return;
            }
            "--threads" | "-j" => {
                let v = args
                    .next()
                    .unwrap_or_else(|| fail("--threads needs a value", 2));
                threads = Some(
                    v.parse()
                        .unwrap_or_else(|_| fail("invalid --threads value", 2)),
                );
            }
            "--tensor-worker" => {
                if worker_dir.is_some() {
                    fail("--tensor-worker may only be specified once", 2);
                }
                worker_dir = Some(
                    args.next()
                        .unwrap_or_else(|| fail("--tensor-worker needs a directory", 2)),
                );
            }
            _ if path.is_none() => path = Some(a),
            _ => fail(&format!("unexpected argument '{a}'\n{USAGE}"), 2),
        }
    }
    if worker_dir.is_some() && path.as_deref().is_some_and(|p| p != "-") {
        fail("--tensor-worker requires stdin input", 2);
    }
    if let Some(n) = threads {
        if let Err(e) = rayon::ThreadPoolBuilder::new()
            .num_threads(n)
            .build_global()
        {
            fail(&format!("cannot configure thread pool: {e}"), 1);
        }
    }

    let mut text = String::new();
    let stdin = std::io::stdin();
    let mut stdin = stdin.lock();
    let read = match path.as_deref() {
        None | Some("-") if worker_dir.is_some() => stdin.read_line(&mut text).map(|_| ()),
        None | Some("-") => stdin.read_to_string(&mut text).map(|_| ()),
        Some(p) => std::fs::read_to_string(p).map(|s| text = s),
    };
    if let Err(e) = read {
        fail(&format!("cannot read input: {e}"), 1);
    }
    let input: CliInput = serde_json::from_str(&text)
        .unwrap_or_else(|e| fail(&format!("invalid JSON input: {e}"), 1));
    drop(text);

    let problem = Problem {
        mesh: input.mesh,
        velocities: input.velocities,
        element_velocities: input.element_velocities,
        observation_points: input.observation_points,
    };
    let prep =
        PreparedProblem::new(problem, input.options).unwrap_or_else(|e| fail(&e.to_string(), 1));
    eprintln!(
        "horn-bem: {} unknowns, {} frequencies, setup {:.3} s, {} threads",
        prep.num_unknowns(),
        input.frequencies.len(),
        prep.setup_seconds(),
        rayon::current_num_threads()
    );

    let stdout = std::io::stdout();
    if let Some(dir) = worker_dir {
        if let Err(e) = tensor_worker(
            &prep,
            &input.frequencies,
            Path::new(&dir),
            &mut stdin,
            &mut stdout.lock(),
        ) {
            fail(&e.to_string(), 1);
        }
        return;
    }
    let res = solve_sweep(&prep, &input.frequencies, |r| {
        let mut out = stdout.lock();
        let line = serde_json::to_string(r).expect("serialise result");
        // A closed pipe means the consumer went away: stop quietly.
        if writeln!(out, "{line}").and_then(|_| out.flush()).is_err() {
            std::process::exit(0);
        }
    });
    if let Err(e) = res {
        fail(&e.to_string(), 1);
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SolveReply {
    solve_s: f64,
}

fn clear_file(path: &Path) -> std::io::Result<()> {
    match std::fs::symlink_metadata(path) {
        Ok(meta) if meta.file_type().is_file() => std::fs::remove_file(path),
        Ok(_) => Err(std::io::Error::other(format!(
            "not a regular file: {}",
            path.display()
        ))),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e),
    }
}

fn write_complex(path: &Path, values: &[Complex32]) -> std::io::Result<()> {
    clear_file(path)?;
    let file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)?;
    let mut out = BufWriter::new(file);
    for z in values {
        out.write_all(&z.re.to_le_bytes())?;
        out.write_all(&z.im.to_le_bytes())?;
    }
    out.flush()
}

fn tensor_worker(
    prep: &PreparedProblem,
    frequencies: &[f64],
    dir: &Path,
    input: &mut impl BufRead,
    output: &mut impl Write,
) -> Result<(), Box<dyn std::error::Error>> {
    std::fs::create_dir_all(dir)?;
    let dir = std::fs::canonicalize(dir)?;
    let matrix_path = dir.join("matrix.bin");
    let rhs_path = dir.join("rhs.bin");
    let pressure_path = dir.join("pressure.bin");
    for &frequency_hz in frequencies {
        let result = solve_frequency_external(prep, frequency_hz, |a, b| {
            let mut exchange = || -> Result<_, Box<dyn std::error::Error>> {
                clear_file(&pressure_path)?;
                write_complex(&matrix_path, a)?;
                write_complex(&rhs_path, b)?;
                serde_json::to_writer(
                    &mut *output,
                    &serde_json::json!({
                        "type": "system", "frequency_hz": frequency_hz, "n": b.len(),
                        "matrix_path": matrix_path, "rhs_path": rhs_path,
                    }),
                )?;
                writeln!(output)?;
                output.flush()?;
                let mut line = String::new();
                if input.read_line(&mut line)? == 0 {
                    return Err("unexpected EOF waiting for solver reply".into());
                }
                let reply: SolveReply = serde_json::from_str(&line)?;
                if !reply.solve_s.is_finite() || reply.solve_s < 0.0 {
                    return Err("solve_s must be finite and nonnegative".into());
                }
                let expected = b
                    .len()
                    .checked_mul(8)
                    .ok_or("pressure byte count overflow")?;
                let meta = std::fs::symlink_metadata(&pressure_path)?;
                if !meta.file_type().is_file() || meta.len() != expected as u64 {
                    return Err(format!(
                        "pressure.bin must be a regular file of exactly {expected} bytes"
                    )
                    .into());
                }
                let mut bytes = Vec::with_capacity(expected);
                std::fs::File::open(&pressure_path)?
                    .take(expected as u64 + 1)
                    .read_to_end(&mut bytes)?;
                if bytes.len() != expected {
                    return Err("pressure.bin length changed while reading".into());
                }
                let p = bytes
                    .chunks_exact(8)
                    .map(|z| {
                        Complex32::new(
                            f32::from_le_bytes(z[..4].try_into().unwrap()),
                            f32::from_le_bytes(z[4..].try_into().unwrap()),
                        )
                    })
                    .collect();
                Ok((p, reply.solve_s))
            };
            exchange().map_err(|e| BemError::InvalidInput(format!("tensor worker: {e}")))
        })?;
        serde_json::to_writer(&mut *output, &result)?;
        writeln!(output)?;
        output.flush()?;
    }
    Ok(())
}
