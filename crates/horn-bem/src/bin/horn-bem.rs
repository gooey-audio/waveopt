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

use horn_bem::{solve_sweep, solve_frequency_with_velocities, BemMesh, Complex64, PreparedProblem, Problem, SolveOptions};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::io::{Read, Write};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CliInput {
    mesh: BemMesh,
    #[serde(default)]
    velocities: HashMap<u32, Complex64>,
    #[serde(default)]
    element_velocities: Option<Vec<Complex64>>,
    /// One velocity vector per frequency, in original mesh triangle order.
    #[serde(default)]
    element_velocities_by_frequency: Option<Vec<Vec<Complex64>>>,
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

const USAGE: &str = "usage: horn-bem [INPUT.json | -] [--threads N]\n\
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
            _ if path.is_none() => path = Some(a),
            _ => fail(&format!("unexpected argument '{a}'\n{USAGE}"), 2),
        }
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
    let read = match path.as_deref() {
        None | Some("-") => std::io::stdin().read_to_string(&mut text).map(|_| ()),
        Some(p) => std::fs::read_to_string(p).map(|s| text = s),
    };
    if let Err(e) = read {
        fail(&format!("cannot read input: {e}"), 1);
    }
    let input: CliInput = serde_json::from_str(&text)
        .unwrap_or_else(|e| fail(&format!("invalid JSON input: {e}"), 1));
    drop(text);

    if let Some(rows) = &input.element_velocities_by_frequency {
        if input.element_velocities.is_some() || rows.len() != input.frequencies.len() {
            fail("frequency velocities require one row per frequency and no element_velocities", 1);
        }
        if rows.iter().any(|row| row.len() != input.mesh.triangles.len() || row.iter().any(|v| !v.re.is_finite() || !v.im.is_finite())) {
            fail("frequency velocities must contain one finite complex velocity per triangle", 1);
        }
    }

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
    let mut emit = |r: &horn_bem::FrequencyResult| {
        let mut out = stdout.lock();
        let line = serde_json::to_string(r).expect("serialise result");
        // A closed pipe means the consumer went away: stop quietly.
        if writeln!(out, "{line}").and_then(|_| out.flush()).is_err() {
            std::process::exit(0);
        }
    };
    let res: Result<(), horn_bem::BemError> = if let Some(rows) = input.element_velocities_by_frequency {
        input.frequencies.iter().zip(rows).try_for_each(|(&f, v)| {
            let result = solve_frequency_with_velocities(&prep, f, &v)?;
            emit(&result);
            Ok(())
        })
    } else {
        solve_sweep(&prep, &input.frequencies, &mut emit).map(|_| ())
    };
    if let Err(e) = res {
        fail(&e.to_string(), 1);
    }
}
