//! Parity against the Python reference (`enclosure_score.score_lem`): the
//! fixtures are written by tests/fixtures/make_parity.py.

use std::path::Path;

use horn_geometry::enclosure::design::EnclosureDesign;
use horn_score::{score, Complex64, Context, Polars, Scorer, Target};
use serde_json::Value;

fn cplx_matrix(v: &Value) -> Vec<Vec<Complex64>> {
    v.as_array()
        .expect("rows")
        .iter()
        .map(|r| r.as_array().expect("row").iter().map(|z| Complex64::new(z[0].as_f64().expect("re"), z[1].as_f64().expect("im"))).collect())
        .collect()
}

fn floats(v: &Value) -> Vec<f64> {
    v.as_array().expect("list").iter().map(|x| x.as_f64().expect("number")).collect()
}

fn polars(v: &Value) -> Option<Polars> {
    (!v.is_null()).then(|| Polars { freqs: floats(&v["freqs"]), angles: floats(&v["angles"]), h: cplx_matrix(&v["h"]), v: cplx_matrix(&v["v"]) })
}

/// Tolerance for a JSON path: (relative, absolute).
fn tol(path: &str) -> (f64, f64) {
    if path.contains(".subscores.") {
        (0.0, 0.01)
    } else if path.ends_with(".score") || path == "score" {
        (0.0, 0.1)
    } else if path.starts_with("curves.") {
        // Rounded to 2–4 decimals: allow a few flips of the last digit (they
        // match exactly here, except the inverted pair's noise-level P).
        (0.0, 1e-3)
    } else {
        (1e-6, 1e-6)
    }
}

fn compare(path: &str, py: &Value, rs: &Value, errs: &mut Vec<String>, skip: &[&str]) {
    if skip.iter().any(|s| path.starts_with(s)) {
        return;
    }
    match (py, rs) {
        (Value::Object(a), Value::Object(b)) => {
            let (ka, kb): (Vec<_>, Vec<_>) = (a.keys().collect(), b.keys().collect());
            if ka != kb {
                errs.push(format!("{path}: keys {ka:?} vs {kb:?}"));
            }
            for (k, v) in a {
                if let Some(w) = b.get(k) {
                    compare(&if path.is_empty() { k.clone() } else { format!("{path}.{k}") }, v, w, errs, skip);
                }
            }
        }
        (Value::Array(a), Value::Array(b)) => {
            if a.len() != b.len() {
                errs.push(format!("{path}: length {} vs {}", a.len(), b.len()));
                return;
            }
            for (i, (v, w)) in a.iter().zip(b).enumerate() {
                compare(&format!("{path}[{i}]"), v, w, errs, skip);
            }
        }
        (Value::Number(a), Value::Number(b)) => {
            let (a, b) = (a.as_f64().unwrap_or(f64::NAN), b.as_f64().unwrap_or(f64::NAN));
            let (rel, abs) = tol(path.split('[').next().unwrap_or(path));
            if (a - b).abs() > abs.max(rel * a.abs()) {
                errs.push(format!("{path}: python {a} vs rust {b}"));
            }
        }
        _ if py != rs => errs.push(format!("{path}: python {py} vs rust {rs}")),
        _ => {}
    }
}

/// `skip`: JSON path prefixes left out of the comparison.
fn parity(name: &str, skip: &[&str]) {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures").join(format!("parity_{name}.json"));
    let fx: Value = serde_json::from_str(&std::fs::read_to_string(path).expect("fixture")).expect("fixture JSON");
    let design: EnclosureDesign = serde_json::from_value(fx["design"].clone()).expect("design");
    let target = Target::from_value(&fx["target"]).expect("target");
    let ctx = Context::from_lem_json(&fx["lem"], &design, polars(&fx["polars"]), target).expect("context");
    let mut errs = vec![];
    for scorer in [Scorer::Flat, Scorer::Preference] {
        let rs = score(&ctx, scorer).expect("score");
        let py = &fx["python_scores"][scorer.as_str()];
        compare("", py, &rs, &mut errs, skip);
        if scorer == Scorer::Flat {
            let s = |v: &Value, k: &str| v["scores"][k]["score"].as_f64().unwrap_or(f64::NAN);
            let f = |v: &Value, k: &str| v["figures"][k].as_f64().unwrap_or(f64::NAN);
            eprintln!(
                "{name}: flat {} / {} preference {} / {} (python / rust); target_error_db {:.6} / {:.6}, gd_excess {:.6} / {:.6}, decay_cycles {:.6} / {:.6}",
                s(py, "flat"),
                s(&rs, "flat"),
                s(py, "preference"),
                s(&rs, "preference"),
                f(py, "target_error_db"),
                f(&rs, "target_error_db"),
                f(py, "gd_excess"),
                f(&rs, "gd_excess"),
                f(py, "decay_cycles"),
                f(&rs, "decay_cycles"),
            );
        }
    }
    assert!(errs.is_empty(), "{name}: {} mismatches:\n{}", errs.len(), errs.iter().take(40).cloned().collect::<Vec<_>>().join("\n"));
}

#[test]
fn parity_vented_20l() {
    parity("vented_20l", &[]);
}

#[test]
fn parity_closed_10l() {
    parity("closed_10l", &[]);
}

#[test]
fn parity_rs180_pair() {
    parity("rs180_pair", &[]);
}

#[test]
fn parity_rs180_inverted() {
    // The two identical slots cancel to |P| ≈ 1e-17 Pa over most of the
    // band: its phase is rounding noise (numpy's and libm's sin/cos differ
    // by an ulp in the undelay factor), so the plotted group delay there is
    // noise in both and is not compared. Every score and figure is.
    parity("rs180_inverted", &["curves.gd_ms"]);
}

#[test]
fn parity_vented_bem_orbits() {
    parity("vented_bem_orbits", &[]);
}

#[test]
fn parity_closed_table() {
    parity("closed_table", &[]);
}
