use horn_bem::*;
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};

#[test]
fn tensor_worker_round_trip_and_rejects_bad_pressure() {
    let problem = Problem {
        mesh: testing::icosphere(0.1, 1, 1),
        velocities: HashMap::from([(1, Complex64::new(1.0, 0.0))]),
        observation_points: vec![[0.0, 0.0, 2.0]],
        ..Problem::default()
    };
    let options = SolveOptions {
        precision: Precision::F32,
        compute_surface_pressure: true,
        coupling_ramp: [0.0, 0.0],
        ..SolveOptions::default()
    };
    let prep = PreparedProblem::new(problem.clone(), options).unwrap();
    let dir = std::env::temp_dir().join(format!(
        "horn-bem-worker-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    for invalid in [false, true] {
        let mut child = Command::new(env!("CARGO_BIN_EXE_horn-bem"))
            .args(["--tensor-worker", dir.to_str().unwrap(), "--threads", "1"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut input = child.stdin.take().unwrap();
        let mut output = BufReader::new(child.stdout.take().unwrap());
        let frequencies = if invalid {
            vec![500.0]
        } else {
            vec![500.0, 800.0]
        };
        writeln!(
            input,
            "{}",
            serde_json::json!({
                "mesh": problem.mesh, "velocities": problem.velocities,
                "observation_points": problem.observation_points,
                "frequencies": frequencies, "options": options,
            })
        )
        .unwrap();
        input.flush().unwrap();
        for frequency in frequencies {
            let mut line = String::new();
            output.read_line(&mut line).unwrap();
            let system: serde_json::Value = serde_json::from_str(&line).unwrap();
            assert_eq!(system["type"], "system");
            assert_eq!(system["frequency_hz"], frequency);
            assert_eq!(system["n"], prep.num_unknowns());
            let expected = solve_frequency(&prep, frequency).unwrap();
            solve_frequency_external(&prep, frequency, |a, b| {
                for (key, values) in [("matrix_path", a), ("rhs_path", b)] {
                    let path = std::path::Path::new(system[key].as_str().unwrap());
                    assert!(path.is_absolute());
                    let bytes: Vec<u8> = values
                        .iter()
                        .flat_map(|z| z.re.to_le_bytes().into_iter().chain(z.im.to_le_bytes()))
                        .collect();
                    assert_eq!(std::fs::read(path).unwrap(), bytes);
                }
                Ok((
                    expected
                        .surface_pressure
                        .as_ref()
                        .unwrap()
                        .iter()
                        .map(|z| Complex32::new(z.re as f32, z.im as f32))
                        .collect(),
                    0.1,
                ))
            })
            .unwrap();
            let bytes: Vec<u8> = if invalid {
                vec![0; 1]
            } else {
                expected
                    .surface_pressure
                    .as_ref()
                    .unwrap()
                    .iter()
                    .flat_map(|z| {
                        (z.re as f32)
                            .to_le_bytes()
                            .into_iter()
                            .chain((z.im as f32).to_le_bytes())
                    })
                    .collect()
            };
            std::fs::write(dir.join("pressure.bin"), bytes).unwrap();
            writeln!(input, "{{\"solve_s\":0.1}}").unwrap();
            input.flush().unwrap();
            line.clear();
            output.read_line(&mut line).unwrap();
            if invalid {
                assert!(
                    serde_json::from_str::<serde_json::Value>(&line).unwrap()["error"]
                        .as_str()
                        .unwrap()
                        .contains("exactly")
                );
            } else {
                let actual: FrequencyResult = serde_json::from_str(&line).unwrap();
                for (a, b) in actual
                    .surface_pressure
                    .as_ref()
                    .unwrap()
                    .iter()
                    .zip(expected.surface_pressure.as_ref().unwrap())
                {
                    assert!((*a - *b).norm() < 1e-10);
                }
                assert!((actual.force_by_tag[&1] - expected.force_by_tag[&1]).norm() < 1e-10);
                assert!(
                    (actual.pressure_at_points[0] - expected.pressure_at_points[0]).norm() < 1e-10
                );
                assert_eq!(actual.timings.solve_s, 0.1);
                assert_eq!(actual.timings.lu_s, 0.0);
            }
        }
        drop(input);
        assert_eq!(child.wait().unwrap().success(), !invalid);
    }
    std::fs::remove_dir_all(dir).unwrap();
}
