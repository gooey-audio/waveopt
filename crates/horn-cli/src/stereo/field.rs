//! Independent complex source transfers. No input routing or angular
//! normalisation enters the acoustic solve or its on-disk cache.

use super::{Layout, Spec, C};
use anyhow::{ensure, Context, Result};
use horn_bem::{BemMesh, Precision, PreparedProblem, Problem, SolveOptions, SweepPlan};
use horn_mesh::cabinet_bem::{stereo_bem_mesh_with_centre, TAG_CONE_BASE};
use serde::Serialize;
use std::f64::consts::{PI, TAU};
use std::hash::{DefaultHasher, Hash, Hasher};
use std::path::Path;

pub const FLOW: f64 = 1e-3; // m³/s RMS
type Cut = Vec<Vec<C>>; // [angle][piston]

#[derive(Serialize)]
pub struct Field {
    /// [distance][frequency][angle][piston], each in Pa for FLOW.
    pub pressure: Vec<Vec<Cut>>,
    /// [frequency][probe][piston] in spec.probes order.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub probe_pressure: Vec<Cut>,
    pub mesh: Option<horn_mesh::cabinet_bem::BemMeshStats>,
    pub warnings: Vec<String>,
}

pub fn observers(spec: &Spec, angles: &[f64]) -> Vec<[f64; 3]> {
    spec.distances_m
        .iter()
        .flat_map(|&r| {
            angles.iter().map(move |a| {
                let (s, c) = a.to_radians().sin_cos();
                [r * s, spec.listener_y_mm * 1e-3, r * c]
            })
        })
        .chain(spec.probes.iter().map(|p| p.xyz_m))
        .collect()
}

/// Exact free-space outgoing monopoles, exp(+iωt). Preserve spherical
/// spreading: even when phase differs by π the two amplitudes may differ.
pub fn points(spec: &Spec, layout: &Layout, observers: &[[f64; 3]]) -> Field {
    let source = |[x, y, z]: [f64; 3], f: f64| {
        layout
            .pistons
            .iter()
            .map(|p| {
                let r = (x - p.x_mm * 1e-3).hypot(y - p.y_mm * 1e-3).hypot(z);
                let w = TAU * f;
                C::new(0.0, w * horn_lem::RHO * FLOW / (4.0 * PI * r))
                    * C::from_polar(1.0, -w * r / horn_lem::C)
            })
            .collect()
    };
    let (grid, extra) = observers.split_at(observers.len() - spec.probes.len());
    let probe_pressure = if extra.is_empty() {
        vec![]
    } else {
        spec.frequencies_hz
            .iter()
            .map(|&f| extra.iter().map(|&x| source(x, f)).collect())
            .collect()
    };
    let pressure = grid
        .chunks_exact(grid.len() / spec.distances_m.len())
        .map(|arc| {
            spec.frequencies_hz
                .iter()
                .map(|&f| arc.iter().map(|&x| source(x, f)).collect())
                .collect()
        })
        .collect();
    Field {
        pressure,
        probe_pressure,
        mesh: None,
        warnings: vec![],
    }
}

/// Embed the resolved source, so a new solver build cannot silently reuse
/// transfers computed with an older revision of the same package version.
pub fn solver_revision() -> Option<&'static str> {
    include_str!("../../../../Cargo.lock")
        .split("[[package]]")
        .find(|block| {
            block
                .trim_start()
                .starts_with(r#"name = "boundary-element-solver""#)
        })?
        .lines()
        .find_map(|line| line.strip_prefix("source = "))?
        .trim_matches('"')
        .rsplit_once('#')
        .map(|(_, revision)| revision)
}

/// Cache one frequency at a time so adding samples or interrupting a sweep
/// does not invalidate completed work. Hash the actual tagged mesh, probes,
/// normalisation, solver options and upstream commit.
fn cache_id(problem: &Problem, options: SolveOptions) -> Result<String> {
    let mut hash = DefaultHasher::new();
    serde_json::to_vec(&(1, solver_revision(), FLOW, problem, options))?.hash(&mut hash);
    Ok(format!("{:016x}", hash.finish()))
}

pub fn bem(
    spec: &Spec,
    layout: &Layout,
    observers: &[[f64; 3]],
    cache: &Path,
    stl: Option<&Path>,
    parity: bool,
    precision: Precision,
) -> Result<Field> {
    let cab = stereo_bem_mesh_with_centre(
        spec.size_mm,
        &layout.pistons,
        layout.guide,
        layout.centre_guide,
        spec.edge_mm,
    )
    .map_err(anyhow::Error::msg)?;
    let mut warnings = cab.stats.warnings.clone();
    let upper = horn_lem::C * 1000.0 / (6.0 * cab.stats.max_edge_mm);
    if spec.frequencies_hz.last().unwrap() > &upper {
        warnings.push(format!(
            "Fewer than six longest edges per wavelength above {upper:.0} Hz. Check those results with a finer mesh."
        ));
    }
    if let Some(path) = stl {
        let surface = horn_mesh::waveguide_mesh::TaggedMesh {
            vertices: cab.vertices.clone(),
            triangles: cab.triangles.clone(),
            tags: cab.tags.clone(),
            symmetry: horn_geometry::waveguide::Symmetry::Off,
        };
        horn_mesh::write_stl_file(
            &surface.to_horn_mesh(),
            path.to_str().context("STL path must be UTF-8")?,
        )
        .map_err(|e| anyhow::anyhow!("{e}"))?;
    }
    let mesh = BemMesh {
        vertices: cab
            .vertices
            .into_iter()
            .map(|v| v.map(|u| u * 1e-3))
            .collect(),
        triangles: cab.triangles,
        tags: cab.tags,
    };
    let problem = Problem {
        mesh,
        observation_points: observers.to_vec(),
        ..Problem::default()
    };
    let options = SolveOptions {
        precision,
        density: horn_lem::RHO,
        sound_speed: horn_lem::C,
        ..SolveOptions::default() // no X images, even for a mirrored pair
    };
    let id = cache_id(&problem, options)?;
    let dir = cache.join(if parity { format!("{id}-parity") } else { id });
    std::fs::create_dir_all(&dir)?;
    let path = |f: f64| dir.join(format!("{:016x}.json", f.to_bits()));
    let nf = spec.frequencies_hz.len();
    let nr = spec.distances_m.len();
    let np = spec.probes.len();
    let na = (observers.len() - np) / nr;
    // Reuse the arc cache format. Append one extra, variable-length cut
    // after the regular angular arcs when custom probes are present.
    let mut lengths = vec![na; nr];
    if np > 0 {
        lengths.push(np);
    }
    let nd = spec.n_drivers();
    let mut pressure = vec![vec![Cut::new(); nf]; lengths.len()];
    let mut todo = Vec::new();
    for (k, &f) in spec.frequencies_hz.iter().enumerate() {
        let cached = match std::fs::read(path(f)) {
            Ok(bytes) => serde_json::from_slice::<Vec<Cut>>(&bytes).ok(),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
            Err(e) => return Err(e.into()),
        };
        if let Some(arcs) = cached.filter(|arcs| {
            arcs.len() == lengths.len()
                && arcs.iter().zip(&lengths).all(|(arc, &len)| {
                    arc.len() == len
                        && arc
                            .iter()
                            .all(|p| p.len() == nd && p.iter().all(|z| z.is_finite()))
                })
        }) {
            for (r, arc) in arcs.into_iter().enumerate() {
                pressure[r][k] = arc;
            }
        } else {
            todo.push((k, f));
        }
    }
    let n = cab.stats.triangles;
    eprintln!(
        "  {n} elements, {}/{} frequencies cached",
        nf - todo.len(),
        nf
    );
    if !todo.is_empty() {
        // Check before the O(n²) setup. Allow scratch and room for the OS.
        let budget = crate::cabinet_bem::physical_memory_bytes() * 3 / 5;
        let bytes = SweepPlan::matrix_bytes_for(n, precision, parity) as f64 * 1.15;
        ensure!(bytes <= budget as f64,
            "one {precision:?} system with scratch needs {:.2} GB, over the {:.2} GB budget. Increase edge_mm or use a larger machine",
            bytes / 1e9, budget as f64 / 1e9);
        let prep =
            PreparedProblem::new(problem, options).context("checking and preparing cabinet")?;
        let prep = if parity { prep.with_x_parity()? } else { prep };
        let drives: Vec<_> = (0..nd)
            .map(|i| prep.volume_velocity_excitation(TAG_CONE_BASE + i as u32, C::new(FLOW, 0.0)))
            .collect::<Result<_, _>>()?;
        let plan = SweepPlan::auto(&prep, todo.len(), budget);
        let freqs: Vec<_> = todo.iter().map(|&(_, f)| f).collect();
        let mut order = todo.iter();
        let mut write_result = Ok(());
        horn_bem::solve_sweep_multi_planned(&prep, &freqs, &drives, plan, |results| {
            let &(k, f) = order.next().unwrap();
            for (r, cuts) in pressure.iter_mut().enumerate() {
                cuts[k] = (0..lengths[r])
                    .map(|a| {
                        results
                            .iter()
                            .map(|v| v.pressure_at_points[r * na + a])
                            .collect()
                    })
                    .collect();
            }
            let arcs: Vec<_> = pressure.iter().map(|cuts| &cuts[k]).collect();
            if write_result.is_ok() {
                write_result = save(&path(f), &arcs);
            }
            eprintln!("  {f:7.1} Hz  {:.2} s", results[0].timings.total_s);
        })
        .context("multi-source BEM sweep")?;
        write_result.context("caching BEM fields")?;
    }
    let probe_pressure = if np > 0 {
        pressure.pop().unwrap()
    } else {
        vec![]
    };
    Ok(Field {
        pressure,
        probe_pressure,
        mesh: Some(cab.stats),
        warnings,
    })
}

fn save(path: &Path, arcs: &[&Cut]) -> Result<()> {
    ensure!(
        arcs.iter()
            .flat_map(|a| a.iter().flatten())
            .all(|p| p.is_finite()),
        "non-finite BEM pressure"
    );
    let tmp = path.with_extension(format!("{}.tmp", std::process::id()));
    std::fs::write(&tmp, serde_json::to_vec(arcs)?)?;
    std::fs::rename(tmp, path)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn solver_revision_is_a_full_git_commit() {
        let revision = solver_revision().unwrap();
        assert_eq!(revision.len(), 40);
        assert!(revision.bytes().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn cabinet_dip_is_a_phase_cancellation_and_guide_changes_the_field() {
        let mut spec: Spec =
            toml::from_str(include_str!("../../../../specs/stereo-pair.toml")).unwrap();
        spec.spacings_mm = vec![245.0];
        spec.edge_mm = 32.0;
        spec.step_deg = 2.0;
        spec.distances_m = vec![4.0];
        spec.frequencies_hz = vec![1400.0];
        spec.probes = vec![super::super::Probe {
            name: "axis".into(),
            xyz_m: [0.0, 0.0, 4.0],
        }];
        let layouts = spec.layouts().0;
        let angles = spec.angles();
        let probes = observers(&spec, &angles);
        let cache = std::env::temp_dir().join(format!("horn-cli-stereo-{}", std::process::id()));
        let solve = |i: usize| {
            bem(
                &spec,
                &layouts[i],
                &probes,
                &cache,
                None,
                false,
                Precision::F32,
            )
            .unwrap()
        };
        let flat = solve(0);
        let arc = &flat.pressure[0][0];
        for (a, b) in arc.iter().zip(arc.iter().rev()) {
            assert!((a[0] - b[1]).norm() < 1e-4 * a[0].norm());
        }
        let relative = |p: &[C]| (p[0] + p[1]).norm() / (p[0].norm() + p[1].norm());
        let (i, dip) = arc
            .iter()
            .enumerate()
            .skip(angles.len() / 2)
            .min_by(|a, b| relative(a.1).total_cmp(&relative(b.1)))
            .unwrap();
        let ideal = super::super::first_null_deg(245.0, 1400.0).unwrap();
        assert!((angles[i] - ideal).abs() < 6.0);
        assert!(relative(dip) < 0.3 && (dip[1] / dip[0]).arg().abs().to_degrees() > 160.0);
        assert!(relative(&arc[angles.len() / 2]) > 0.9999);
        assert_eq!(flat.probe_pressure[0][0], arc[angles.len() / 2]);
        let pt = points(&spec, &layouts[0], &probes);
        assert_eq!(pt.probe_pressure[0][0], pt.pressure[0][0][angles.len() / 2]);
        let guided = solve(2);
        assert!((guided.pressure[0][0][i][0] - dip[0]).norm() > dip[0].norm() * 0.01);
        assert_eq!(solve(0).pressure, flat.pressure);
        assert_eq!(solve(0).probe_pressure, flat.probe_pressure);
        let fast = bem(
            &spec,
            &layouts[2],
            &probes,
            &cache,
            None,
            true,
            Precision::F32,
        )
        .unwrap();
        for (a, b) in guided.pressure[0][0]
            .iter()
            .flatten()
            .zip(fast.pressure[0][0].iter().flatten())
        {
            assert!((a - b).norm() < 5e-5 * a.norm());
        }
        assert_eq!(std::fs::read_dir(&cache).unwrap().count(), 3);
        std::fs::remove_dir_all(cache).unwrap();
    }
}
