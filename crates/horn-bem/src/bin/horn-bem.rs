//! `horn-bem` JSON CLI.
//!
//! ```text
//! horn-bem [INPUT.json | -] [--threads N] [--basis-tags 10,20,...]
//! ```
//!
//! Reads one JSON problem (from the file, or stdin when the path is `-` or
//! omitted) and streams one JSON object per line to stdout per frequency.
//! With --basis-tags, emit one line per tag in argument order for each frequency.
//! See the crate README for the schema. On error a single line
//! `{"error": "..."}` is written to stdout, the message is repeated on
//! stderr and the exit code is 1 (2 for usage errors).

use horn_bem::io::JsonInput;
use horn_bem::{solve_frequency_with_velocities, solve_sweep, PreparedProblem};
use serde::Serialize;
use std::io::{Read, Write};

#[derive(Serialize)]
struct ErrorLine<'a> {
    error: &'a str,
}

const USAGE: &str = "usage: horn-bem [INPUT.json | -] [--threads N] [--basis-tags 10,20,...]\n\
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
    let mut basis = None;
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        match a.as_str() {
            "-h" | "--help" => {
                eprintln!("{USAGE}");
                return;
            }
            "--basis-tags" => {
                let raw = args.next().unwrap_or_else(|| fail(USAGE, 2));
                let tags: Vec<u32> = raw
                    .split(',')
                    .map(|s| s.parse().unwrap_or_else(|_| fail(USAGE, 2)))
                    .collect();
                basis = Some(tags);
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
    let mut input: JsonInput = serde_json::from_str(&text)
        .unwrap_or_else(|e| fail(&format!("invalid JSON input: {e}"), 1));
    drop(text);

    let frequency_velocities = input.element_velocities_by_frequency.take();
    let (problem, frequencies, options) = input.into_parts();
    let frequencies =
        frequencies.unwrap_or_else(|| fail("invalid JSON input: missing field `frequencies`", 1));
    if let Some(rows) = &frequency_velocities {
        if problem.element_velocities.is_some() || rows.len() != frequencies.len() {
            fail(
                "frequency velocities require one row per frequency and no element_velocities",
                1,
            );
        }
        if rows.iter().any(|row| {
            row.len() != problem.mesh.triangles.len()
                || row.iter().any(|v| !v.re.is_finite() || !v.im.is_finite())
        }) {
            fail(
                "frequency velocities must contain one finite complex velocity per triangle",
                1,
            );
        }
    }
    // One assembly and LU per frequency. Empty problem velocities prevent
    // the solver from reporting impedance for inactive tags.
    let columns = basis.as_ref().map(|tags| {
        if options.symmetry != horn_bem::Symmetry::Off
            || !problem.velocities.is_empty()
            || problem.element_velocities.is_some()
            || frequency_velocities.is_some()
        {
            fail(
                "basis needs the full body, symmetry Off and no prescribed drives",
                1,
            );
        }
        tags.iter()
            .enumerate()
            .map(|(i, tag)| {
                if tags[..i].contains(tag) || !problem.mesh.tags.contains(tag) {
                    fail("duplicate or absent basis tag", 1);
                }
                problem
                    .mesh
                    .tags
                    .iter()
                    .map(|t| horn_bem::Complex64::new(if t == tag { 1.0 } else { 0.0 }, 0.0))
                    .collect()
            })
            .collect::<Vec<_>>()
    });
    let prep = PreparedProblem::new(problem, options).unwrap_or_else(|e| fail(&e.to_string(), 1));
    eprintln!(
        "horn-bem: {} unknowns, {} frequencies, setup {:.3} s, {} threads",
        prep.num_unknowns(),
        frequencies.len(),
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
    let res: Result<(), horn_bem::BemError> = if let Some(columns) = columns {
        frequencies.iter().try_for_each(|&f| {
            for r in horn_bem::solve_frequency_multi(&prep, f, &columns)? {
                emit(&r);
            }
            Ok(())
        })
    } else if let Some(rows) = frequency_velocities {
        frequencies.iter().zip(rows).try_for_each(|(&f, v)| {
            let result = solve_frequency_with_velocities(&prep, f, &v)?;
            emit(&result);
            Ok(())
        })
    } else {
        solve_sweep(&prep, &frequencies, &mut emit).map(|_| ())
    };
    if let Err(e) = res {
        fail(&e.to_string(), 1);
    }
}
