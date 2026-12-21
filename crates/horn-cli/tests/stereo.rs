//! End-to-end check of the study format and the analytic control.
use serde_json::Value;
use std::fs;
use std::process::Command;

fn run(args: &[&str]) -> Vec<u8> {
    let output = Command::new(env!("CARGO_BIN_EXE_horn-cli"))
        .args(["box", "stereo", "../../specs/stereo-pair.toml"])
        .args(args)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    output.stdout
}

#[test]
fn exported_study_matches_route_bank_and_point_source_control() {
    let dir = std::env::temp_dir().join(format!("horn-stereo-cli-{}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let probes = dir.join("probes.json");
    fs::write(&probes, r#"[{"name":"front","xyz_m":[0,0,4]}]"#).unwrap();
    run(&[
        "--points",
        "--csv",
        "--spacing-mm",
        "245",
        "--freqs",
        "1400",
        "--probes",
        probes.to_str().unwrap(),
        "--out",
        dir.to_str().unwrap(),
    ]);
    let json = fs::read_to_string(dir.join("study.json")).unwrap();
    let study: Value = serde_json::from_str(&json).unwrap();
    let bank: Value = serde_json::from_slice(&run(&["--weights-only", "--freqs", "1400"])).unwrap();
    assert_eq!(study["mixes"], bank);
    assert_eq!(study["model"], "points");
    assert_eq!(study["geometries"].as_array().unwrap().len(), 1);
    let geometry = &study["geometries"][0];
    assert_eq!(
        geometry["probe_pressure"][0][0],
        geometry["pressure"][1][0][90]
    );
    assert!((geometry["first_null_deg"][0].as_f64().unwrap() - 30.0).abs() < 1e-9);
    assert!(fs::read_to_string(dir.join("index.html"))
        .unwrap()
        .contains(&json));

    // At 4 m the finite source distances give unequal amplitudes at 30°.
    let csv = fs::read_to_string(dir.join("responses.csv")).unwrap();
    assert_eq!(csv.lines().count(), 1 + 2 * 2 * 181);
    let row = csv
        .lines()
        .find(|s| s.starts_with("0,0,4,1400,30,"))
        .unwrap();
    let values: Vec<f64> = row.split(',').map(|s| s.parse().unwrap()).collect();
    assert!(values[10].abs() > 179.0);
    assert!((35.0..38.0).contains(&values[11]));
    let mid = values[5].hypot(values[6]);
    let side = values[7].hypot(values[8]);
    assert!((values[9] - mid.hypot(side) / 2.0_f64.sqrt()).abs() < 1e-12);
    fs::remove_dir_all(dir).unwrap();
}
