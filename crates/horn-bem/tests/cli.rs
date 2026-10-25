//! End-to-end test of the `horn-bem` JSON CLI.

use horn_bem::testing::*;
use std::io::Write;
use std::process::{Command, Stdio};

#[test]
fn cli_streams_one_line_per_frequency() {
    let mesh = restrict_to_symmetry(&octasphere(0.1, 6, 7), horn_bem::Symmetry::XY);
    let input = serde_json::json!({
        "mesh": mesh,
        "velocities": { "7": [1.0, 0.0] },
        "observation_points": [[0.0, 0.0, 2.0], [2.0, 0.0, 0.0]],
        "frequencies": [100.0, 500.0, 1000.0],
        "options": { "symmetry": "XY", "precision": "f64" }
    });
    let mut child = Command::new(env!("CARGO_BIN_EXE_horn-bem"))
        .arg("-")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.to_string().as_bytes())
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(
        out.status.success(),
        "stderr: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    let stdout = String::from_utf8(out.stdout).unwrap();
    let lines: Vec<&str> = stdout.lines().collect();
    assert_eq!(lines.len(), 3);
    for (line, f) in lines.iter().zip([100.0, 500.0, 1000.0]) {
        let v: serde_json::Value = serde_json::from_str(line).unwrap();
        assert_eq!(v["frequency_hz"].as_f64().unwrap(), f);
        let p = v["pressure_at_points"].as_array().unwrap();
        assert_eq!(p.len(), 2);
        assert_eq!(p[0].as_array().unwrap().len(), 2); // [re, im]
        let z = &v["impedance_by_tag"]["7"];
        assert!(z[0].as_f64().unwrap() > 0.0);
        let r: horn_bem::FrequencyResult = serde_json::from_str(line).unwrap();
        // Compare with the analytic pulsating sphere at r = 2 m.
        let exact = pulsating_sphere_pressure(
            0.1,
            2.0,
            r.wavenumber,
            1.21,
            343.0,
            horn_bem::Complex64::new(1.0, 0.0),
        );
        assert!(db_ratio(r.pressure_at_points[0], exact).abs() < 0.3);
        assert!(v["timings"]["lu_s"].as_f64().is_some());
    }
}

#[test]
fn cli_reports_mesh_errors_as_json() {
    // Inverted sphere (normals into the solid) must be rejected.
    let mut mesh = icosphere(0.1, 2, 1);
    for t in mesh.triangles.iter_mut() {
        t.swap(1, 2);
    }
    let input = serde_json::json!({ "mesh": mesh, "frequencies": [100.0] });
    let mut child = Command::new(env!("CARGO_BIN_EXE_horn-bem"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.to_string().as_bytes())
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert_eq!(out.status.code(), Some(1));
    let v: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert!(v["error"]
        .as_str()
        .unwrap()
        .contains("normals point into the solid"));
}

#[test]
fn cli_frequency_velocities_preserve_complex_phase_and_validate_shape() {
    let mesh = octasphere(0.1, 2, 7);
    let n = mesh.triangles.len();
    let mut input = serde_json::json!({
        "mesh": mesh,
        "observation_points": [[0.0, 0.0, 2.0]],
        "frequencies": [500.0, 500.0, 500.0],
        "element_velocities_by_frequency": [vec![[1.0, 0.0]; n], vec![[0.0, 2.0]; n], vec![[0.0, 0.0]; n]],
        "options": { "precision": "f64" }
    });
    let run = |value: &serde_json::Value| {
        let mut child = Command::new(env!("CARGO_BIN_EXE_horn-bem"))
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
            .spawn().unwrap();
        child.stdin.take().unwrap().write_all(value.to_string().as_bytes()).unwrap();
        child.wait_with_output().unwrap()
    };
    let out = run(&input);
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    let results: Vec<horn_bem::FrequencyResult> = String::from_utf8(out.stdout).unwrap()
        .lines().map(|line| serde_json::from_str(line).unwrap()).collect();
    assert_eq!(results.len(), 3);
    let p = results[0].pressure_at_points[0];
    assert!(p.norm() > 0.0);
    assert!((results[1].pressure_at_points[0] / p - horn_bem::Complex64::new(0.0, 2.0)).norm() < 1e-10);
    assert!(results[2].pressure_at_points[0].norm() < 1e-20);

    input["element_velocities_by_frequency"] = serde_json::json!([[[1.0, 0.0]]]);
    let bad = run(&input);
    assert!(!bad.status.success());
    let message: serde_json::Value = serde_json::from_slice(&bad.stdout).unwrap();
    assert!(message["error"].as_str().unwrap().contains("one row per frequency"));

    input["element_velocities_by_frequency"] = serde_json::json!([[[1.0, 0.0]], [[1.0, 0.0]], [[1.0, 0.0]]]);
    let bad = run(&input);
    assert!(!bad.status.success());
    let message: serde_json::Value = serde_json::from_slice(&bad.stdout).unwrap();
    assert!(message["error"].as_str().unwrap().contains("per triangle"));
}
