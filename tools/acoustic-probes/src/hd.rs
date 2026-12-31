//! Probe 5: what a waveguide's shape does to distortion.
//!
//! The solver is linear, but two distortion mechanisms depend on the shape
//! through linear quantities it does compute.
//!
//! **Excursion.** A driver's own distortion grows with how far it moves: to
//! first order the n-th harmonic it generates, relative to the fundamental,
//! goes as excursion^(n−1). A shape that gives `G(f)` dB of gain at the
//! fundamental needs that much less excursion for the same level, and it
//! passes the harmonic with its own gain at n·f. So, against the bare
//! source on a flat baffle at equal level,
//!
//! ```text
//! ΔHDn(f) = G(n·f) − n·G(f)      dB
//! ```
//!
//! **Air.** Sound at high pressure distorts as it travels: the second
//! harmonic grows with the pressure amplitude integrated along the path
//! (Fubini's solution for weak distortion),
//!
//! ```text
//! HD2 = β k / (2 ρ c²) · ∫ P(z) dz,      β = 1.2
//! ```
//!
//! The pressure is highest between the diaphragm and the mouth, so the
//! integral is mostly a property of the shape: for a level `P` at the
//! listener it is `P · Λ`, with `Λ` (metres) the on-axis pressure relative
//! to the listener's, integrated from the diaphragm out to the listener.
//! The BEM gives the pressure inside the guide directly.

use std::io::Write as _;

use anyhow::{bail, Result};
use horn_bem::{Complex64 as C, Symmetry};
use horn_geometry::waveguide::{symmetry::Symmetry as WgSymmetry, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, MeshSizing, TAG_SOURCE};
use horn_score::waveguide::{analyze, F_TOP};
use horn_score::Polars;
use serde::Serialize;
use serde_json::json;

use crate::bem::{arc, half_space_reference, sweep, Model, C0, RHO};
use crate::num::{band_mean, compass_search, db, geomspace, latin_hypercube, spearman, Rng};

const RADIUS_M: f64 = 2.0;
/// Coefficient of nonlinearity of air, (γ + 1) / 2.
const BETA: f64 = 1.2;
/// Fundamentals near the crossover, where excursion is largest.
const XO_BAND: (f64, f64) = (1500.0, 3000.0);
/// Where air distortion is quoted: it grows with frequency.
const AIR_BAND: (f64, f64) = (4000.0, 12000.0);

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Family {
    /// SB26ADC 1 in dome, superellipse mouth, centred in the 004 baffle (the wgs4 family).
    Dome,
    /// B&C DE250 on a free-standing smooth ellipse (the wgs3 `EL` family).
    De250,
}

/// (name, low, high) of each knob.
pub fn knobs(family: Family) -> Vec<(&'static str, f64, f64)> {
    match family {
        Family::Dome => crate::wg::KNOBS.to_vec(),
        Family::De250 => vec![
            ("rim.width", 180.0, 400.0),
            ("aspect", 0.5, 1.0),
            ("depth", 50.0, 200.0),
            ("profile.guide_fraction", 0.80, 0.98),
            ("profile.os_k", 0.2, 1.6),
            ("profile.term_s", 0.15, 0.85),
            ("profile.term_s_hv", -0.15, 0.4),
            ("profile.term_n", 2.5, 8.0),
            ("morph.rate", 1.0, 4.0),
        ],
    }
}

pub fn build(family: Family, base: &WaveguideDesign, x: &[f64]) -> WaveguideDesign {
    match family {
        Family::Dome => crate::wg::build(x),
        Family::De250 => {
            let v: Vec<f64> = knobs(family).iter().zip(x).map(|((_, lo, hi), u)| lo + (hi - lo) * u).collect();
            let mut d = base.clone();
            d.name = "probe".into();
            d.rim.width = v[0];
            d.rim.height = v[1] * v[0];
            d.depth = v[2];
            d.profile.guide_fraction = v[3];
            d.profile.os_k = v[4];
            d.profile.term_s = v[5];
            d.profile.term_s_hv = v[6];
            d.profile.term_n = v[7];
            d.morph.rate = v[8];
            d
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct Row {
    pub id: String,
    pub origin: String,
    pub knobs: Vec<f64>,
    pub unknowns: usize,
    pub seconds: f64,
    pub score: f64,
    pub beamwidth: [f64; 2],
    /// Listening-window gain through the crossover band re the bare source on an infinite baffle (dB).
    pub gain_xo_db: f64,
    /// Change in the driver's own 2nd and 3rd harmonic, fundamentals 1.5–3 kHz, re the bare source at equal level (dB).
    pub hd2_excursion_db: f64,
    pub hd3_excursion_db: f64,
    /// 2nd harmonic generated in the air at 1 Pa (94 dB) at 2 m, mean over 4–12 kHz (%).
    pub hd2_air_pct: f64,
    /// The same for the bare source on an infinite baffle (%).
    pub hd2_air_bare_pct: f64,
    /// Share of the pressure integral that lies between the diaphragm and the mouth plane, 4–12 kHz (0..1).
    pub air_inside_share: f64,
    pub curves: Curves,
    pub design: WaveguideDesign,
}

#[derive(Clone, Debug, Serialize)]
pub struct Curves {
    pub freqs: Vec<f64>,
    pub gain_lw_db: Vec<f64>,
    /// ΔHD2 and ΔHD3 per fundamental (NaN where n·f is above the solved band).
    pub hd2_excursion_db: Vec<f64>,
    pub hd3_excursion_db: Vec<f64>,
    /// Pressure integral Λ (m) and the air's 2nd harmonic at 1 Pa at 2 m (%).
    pub lambda_m: Vec<f64>,
    pub hd2_air_pct: Vec<f64>,
    pub hd2_air_bare_pct: Vec<f64>,
    /// On-axis positions (m, mouth plane = 0) and the pressure there re the listener's, at the frequency nearest 8 kHz.
    pub axis_z_m: Vec<f64>,
    pub axis_rel_8k: Vec<f64>,
}

/// `y` at `f`, interpolated in log frequency; NaN outside the grid.
fn at_frequency(freqs: &[f64], y: &[f64], f: f64) -> f64 {
    if f < freqs[0] || f > freqs[freqs.len() - 1] {
        return f64::NAN;
    }
    let i = freqs.partition_point(|x| *x <= f).clamp(1, freqs.len() - 1);
    let t = (f / freqs[i - 1]).ln() / (freqs[i] / freqs[i - 1]).ln();
    y[i - 1] + t * (y[i] - y[i - 1])
}

/// 2nd harmonic (%) the air adds for a peak pressure of √2 Pa at the listener and a pressure integral `lambda`.
fn air_hd2_pct(f: f64, lambda: f64) -> f64 {
    let k = 2.0 * std::f64::consts::PI * f / C0;
    100.0 * BETA * k / (2.0 * RHO * C0 * C0) * 2f64.sqrt() * lambda
}

/// Pressure integral of a flat piston of radius `a` in an infinite baffle, from its face to `r` on the axis (m).
fn piston_lambda(f: f64, a: f64, r: f64) -> f64 {
    let k = 2.0 * std::f64::consts::PI * f / C0;
    let p = |z: f64| (0.5 * k * ((z * z + a * a).sqrt() - z)).sin().abs();
    // Log-spaced steps: the integrand varies fastest near the face.
    let n = 4000;
    let (z0, ratio) = (1e-5, (r / 1e-5f64).powf(1.0 / n as f64));
    let mut sum = p(0.0) * z0;
    let mut z = z0;
    for _ in 0..n {
        let z1 = z * ratio;
        sum += 0.5 * (p(z) + p(z1)) * (z1 - z);
        z = z1;
    }
    sum / p(r)
}

/// Solve one design. `scale` multiplies every element size (1 = the search mesh, smaller is finer).
pub fn evaluate(family: Family, d: &WaveguideDesign, id: &str, origin: &str, knobs: &[f64], freqs: &[f64], scale: f64) -> Result<Row> {
    if let Some(why) = crate::wg::invalid(d) {
        bail!("invalid design: {why}");
    }
    let sizing = match family {
        Family::Dome => MeshSizing { throat: 4.5, mouth: 9.0, baffle: 22.0, rear: 45.0, lens: 8.0 },
        Family::De250 => MeshSizing::quick(),
    }
    .scaled(scale);
    let m = bem_body(d, &sizing);
    let symmetry = match m.symmetry {
        WgSymmetry::Off => Symmetry::Off,
        WgSymmetry::X => Symmetry::X,
        WgSymmetry::Xy => Symmetry::XY,
    };
    let model = Model::from_mm(&m.vertices, m.triangles.clone(), m.tags.clone(), symmetry, [0.0, 0.0, -d.depth]);

    // The axis from the diaphragm to the listener: every 4 mm inside the guide, then widening steps.
    let z_source = (0..model.triangles.len()).filter(|&i| model.tags[i] == TAG_SOURCE).flat_map(|i| model.triangles[i]).map(|v| model.vertices[v as usize][2]).fold(f64::NEG_INFINITY, f64::max);
    let mut axis: Vec<f64> = Vec::new();
    let mut z = z_source + 0.006;
    while z < 0.0 {
        axis.push(z);
        z += 0.004;
    }
    let mut step = 0.004;
    while z < RADIUS_M {
        axis.push(z);
        step *= 1.2;
        z += step;
    }
    axis.push(RADIUS_M);

    let angles: Vec<f64> = (0..=72).map(|i| -180.0 + 5.0 * i as f64).collect();
    let na = angles.len();
    let mut points = arc(false, RADIUS_M, &angles);
    points.extend(arc(true, RADIUS_M, &angles));
    points.extend(axis.iter().map(|z| [0.0, 0.0, *z]));
    let sw = sweep(&model, &[TAG_SOURCE], points, freqs)?;

    let polars = Polars { freqs: freqs.to_vec(), angles: angles.clone(), h: sw.span(0, 0, na), v: sw.span(0, na, na) };
    let zt: Vec<C> = sw.results.iter().map(|r| r[0].force_by_tag.get(&TAG_SOURCE).copied().unwrap_or(C::new(f64::NAN, 0.0))).collect();
    let area = model.tag_area(TAG_SOURCE);
    let a = analyze(&polars, Some(&zt), Some(area), F_TOP);

    // Listening-window gain re the same volume velocity on an infinite baffle.
    let at = |deg: f64| angles.iter().position(|x| (x - deg).abs() < 1e-9).unwrap();
    let lw_h: Vec<usize> = [-30.0, -20.0, -10.0, 0.0, 10.0, 20.0, 30.0].iter().map(|&x| at(x)).collect();
    let lw_v: Vec<usize> = [-10.0, 10.0].iter().map(|&x| at(x)).collect();
    let gain: Vec<f64> = freqs
        .iter()
        .enumerate()
        .map(|(i, f)| {
            let e: f64 = lw_h.iter().map(|&j| polars.h[i][j].norm_sqr()).chain(lw_v.iter().map(|&j| polars.v[i][j].norm_sqr())).sum::<f64>() / (lw_h.len() + lw_v.len()) as f64;
            db(e.sqrt() / half_space_reference(*f, area, RADIUS_M))
        })
        .collect();
    let harmonic = |n: f64| -> Vec<f64> { freqs.iter().zip(&gain).map(|(f, g)| at_frequency(freqs, &gain, n * f) - n * g).collect() };
    let (hd2e, hd3e) = (harmonic(2.0), harmonic(3.0));

    // Air: integrate |p| along the axis, relative to |p| at the listener.
    let nz = axis.len();
    let radius_source = d.source_radius() * 1e-3;
    let (mut lambda, mut inside_share, mut hd2a, mut hd2b) = (vec![], vec![], vec![], vec![]);
    let mut rel_8k = vec![];
    let i8k = (0..freqs.len()).min_by(|&a, &b| (freqs[a] / 8000.0).ln().abs().total_cmp(&(freqs[b] / 8000.0).ln().abs())).unwrap();
    for (i, f) in freqs.iter().enumerate() {
        let p: Vec<f64> = (0..nz).map(|j| sw.results[i][0].pressure_at_points[2 * na + j].norm()).collect();
        let far = p[nz - 1];
        // The first 6 mm in front of the diaphragm at the first sample's pressure.
        let mut sum = p[0] * (axis[0] - z_source);
        let mut inside = sum;
        for j in 1..nz {
            let piece = 0.5 * (p[j] + p[j - 1]) * (axis[j] - axis[j - 1]);
            sum += piece;
            if axis[j] <= 0.0 {
                inside += piece;
            }
        }
        lambda.push(sum / far);
        inside_share.push(inside / sum);
        hd2a.push(air_hd2_pct(*f, sum / far));
        hd2b.push(air_hd2_pct(*f, piston_lambda(*f, radius_source, RADIUS_M)));
        if i == i8k {
            rel_8k = p.iter().map(|x| x / far).collect();
        }
    }

    Ok(Row {
        id: id.into(),
        origin: origin.into(),
        knobs: knobs.to_vec(),
        unknowns: sw.unknowns,
        seconds: sw.seconds,
        score: a.score,
        beamwidth: a.median_beamwidth,
        gain_xo_db: band_mean(freqs, &gain, XO_BAND.0, XO_BAND.1),
        hd2_excursion_db: band_mean(freqs, &hd2e, XO_BAND.0, XO_BAND.1),
        hd3_excursion_db: band_mean(freqs, &hd3e, XO_BAND.0, XO_BAND.1),
        hd2_air_pct: band_mean(freqs, &hd2a, AIR_BAND.0, AIR_BAND.1),
        hd2_air_bare_pct: band_mean(freqs, &hd2b, AIR_BAND.0, AIR_BAND.1),
        air_inside_share: band_mean(freqs, &inside_share, AIR_BAND.0, AIR_BAND.1),
        curves: Curves { freqs: freqs.to_vec(), gain_lw_db: gain, hd2_excursion_db: hd2e, hd3_excursion_db: hd3e, lambda_m: lambda, hd2_air_pct: hd2a, hd2_air_bare_pct: hd2b, axis_z_m: axis, axis_rel_8k: rel_8k },
        design: d.clone(),
    })
}

/// Lower is better. Keeps the directivity score and a usable beam.
fn guard(r: &Row, family: Family) -> f64 {
    let beam = if family == Family::Dome { 100.0 } else { 80.0 };
    (80.0 - r.score).max(0.0) / 2.0 + (beam - r.beamwidth[0]).max(0.0) / 5.0
}

/// Driver distortion: the mean change of the 2nd and 3rd harmonic (dB).
pub fn excursion_objective(r: &Row, family: Family) -> f64 {
    0.5 * (r.hd2_excursion_db + r.hd3_excursion_db) + guard(r, family)
}

/// Air distortion, in dB re 1 %.
pub fn air_objective(r: &Row, family: Family) -> f64 {
    db(r.hd2_air_pct) + guard(r, family)
}

pub struct Args {
    pub out: std::path::PathBuf,
    pub family: Family,
    pub points: std::path::PathBuf,
    pub design_id: String,
    pub samples: usize,
    pub local: usize,
    pub seed: u64,
}

pub fn run(args: Args) -> Result<()> {
    std::fs::create_dir_all(&args.out)?;
    let family = args.family;
    let base = match family {
        Family::Dome => horn_geometry::waveguide::presets::by_name("SB26ADC 1in · Superellipse 167").expect("preset"),
        Family::De250 => crate::entry::load_design(&args.points, &args.design_id)?,
    };
    let kn = knobs(family);
    let freqs = geomspace(1000.0, 16000.0, 17);
    let mut rng = Rng::new(args.seed);
    let mut log = std::fs::File::create(args.out.join("rows.jsonl"))?;
    let mut rows: Vec<Row> = Vec::new();
    let mut solve = |id: &str, origin: &str, d: &WaveguideDesign, x: &[f64], rows: &mut Vec<Row>| -> Option<usize> {
        match evaluate(family, d, id, origin, x, &freqs, 1.0) {
            Ok(r) => {
                eprintln!(
                    "{id:>10} {origin:<9} N {:>4} {:>5.1}s score {:>5.1} bw {:>3.0}×{:<3.0} depth {:>5.1}  gain {:>5.1} dB  driver HD2 {:>6.1} HD3 {:>6.1} dB  air HD2 {:.3} % (bare {:.3} %, {:.0} % inside)",
                    r.unknowns,
                    r.seconds,
                    r.score,
                    r.beamwidth[0],
                    r.beamwidth[1],
                    d.depth,
                    r.gain_xo_db,
                    r.hd2_excursion_db,
                    r.hd3_excursion_db,
                    r.hd2_air_pct,
                    r.hd2_air_bare_pct,
                    100.0 * r.air_inside_share
                );
                writeln!(log, "{}", serde_json::to_string(&r).unwrap()).ok();
                rows.push(r);
                Some(rows.len() - 1)
            }
            Err(e) => {
                eprintln!("{id:>10} {origin:<9} rejected: {e:#}");
                None
            }
        }
    };

    // Reference: the published design the family is built round.
    let reference = match family {
        Family::Dome => {
            let mut d = base.clone();
            d.mount.axis_offset_y = 0.0;
            d
        }
        Family::De250 => base.clone(),
    };
    solve("reference", "reference", &reference, &[], &mut rows);

    let mut n = 0;
    'draw: for round in 0..20 {
        for x in latin_hypercube(args.samples, kn.len(), &mut rng) {
            let d = build(family, &base, &x);
            if crate::wg::invalid(&d).is_some() {
                continue;
            }
            n += 1;
            solve(&format!("s{round}-{n:03}"), "sample", &d, &x, &mut rows);
            if n >= args.samples {
                break 'draw;
            }
        }
    }

    for (name, which) in [("excursion", 0usize), ("air", 1usize)] {
        let objective = |r: &Row| if which == 0 { excursion_objective(r, family) } else { air_objective(r, family) };
        let Some(start) = (0..rows.len()).filter(|&i| rows[i].origin == "sample").min_by(|&a, &b| objective(&rows[a]).total_cmp(&objective(&rows[b]))) else { continue };
        let (x0, f0) = (rows[start].knobs.clone(), objective(&rows[start]));
        eprintln!("local search '{name}' from {} (objective {f0:.2})", rows[start].id);
        let mut count = 0;
        let (_, best, used) = compass_search(&x0, f0, 0.15, args.local, &mut rng, |x| {
            count += 1;
            let d = build(family, &base, x);
            solve(&format!("{name}-{count:03}"), name, &d, x, &mut rows).map(|i| objective(&rows[i]))
        });
        eprintln!("local search '{name}': {f0:.2} → {best:.2} in {used} solves");
    }

    let sample: Vec<&Row> = rows.iter().filter(|r| r.origin == "sample").collect();
    let metrics: [(&str, fn(&Row) -> f64); 5] = [("score", |r| r.score), ("gain_xo_db", |r| r.gain_xo_db), ("hd2_excursion_db", |r| r.hd2_excursion_db), ("hd3_excursion_db", |r| r.hd3_excursion_db), ("hd2_air_pct", |r| r.hd2_air_pct)];
    let mut corr = serde_json::Map::new();
    for (mname, get) in metrics {
        let y: Vec<f64> = sample.iter().map(|r| get(r)).collect();
        let mut per = serde_json::Map::new();
        for (ki, (kname, _, _)) in kn.iter().enumerate() {
            let x: Vec<f64> = sample.iter().map(|r| r.knobs[ki]).collect();
            per.insert((*kname).into(), json!((spearman(&x, &y) * 100.0).round() / 100.0));
        }
        corr.insert(mname.into(), serde_json::Value::Object(per));
    }
    let summary = json!({
        "probe": "hd",
        "family": format!("{family:?}"),
        "freqs": freqs,
        "knobs": kn.iter().map(|(n, lo, hi)| json!({"name": n, "lo": lo, "hi": hi})).collect::<Vec<_>>(),
        "designs": rows.len(),
        "solve_seconds": rows.iter().map(|r| r.seconds).sum::<f64>(),
        "correlation": corr,
    });
    std::fs::write(args.out.join("summary.json"), serde_json::to_string_pretty(&summary)?)?;
    eprintln!("wrote {}", args.out.display());
    Ok(())
}

/// Re-solve named rows on a finer mesh and print what moved.
pub fn check(out: &std::path::Path, family: Family, ids: &[String], scale: f64) -> Result<()> {
    let text = std::fs::read_to_string(out.join("rows.jsonl"))?;
    let freqs = geomspace(1000.0, 16000.0, 17);
    let mut log = std::fs::File::create(out.join("check.jsonl"))?;
    for line in text.lines() {
        let v: serde_json::Value = serde_json::from_str(line)?;
        let id = v["id"].as_str().unwrap_or_default().to_string();
        if !ids.contains(&id) {
            continue;
        }
        let d: WaveguideDesign = serde_json::from_value(v["design"].clone())?;
        let knobs: Vec<f64> = serde_json::from_value(v["knobs"].clone())?;
        let r = evaluate(family, &d, &id, "check", &knobs, &freqs, scale)?;
        let was = |k: &str| v[k].as_f64().unwrap_or(f64::NAN);
        eprintln!(
            "{id:>14} mesh ×{scale} N {:>4} {:>5.1}s  score {:.1} (was {:.1})  gain {:.2} dB (was {:.2})  driver HD2 {:.2} (was {:.2})  HD3 {:.2} (was {:.2})  air {:.3} % (was {:.3})",
            r.unknowns,
            r.seconds,
            r.score,
            was("score"),
            r.gain_xo_db,
            was("gain_xo_db"),
            r.hd2_excursion_db,
            was("hd2_excursion_db"),
            r.hd3_excursion_db,
            was("hd3_excursion_db"),
            r.hd2_air_pct,
            was("hd2_air_pct")
        );
        writeln!(log, "{}", serde_json::to_string(&r)?)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_plane_wave_at_140_db_and_1_khz_shocks_at_about_23_m() {
        // Shock formation distance 1 / (β ε k): σ = 1 where HD2 = σ / 2 = 50 %.
        let peak = 200.0 * 2f64.sqrt();
        let hd2_per_metre = air_hd2_pct(1000.0, 1.0) / 2f64.sqrt() * peak; // % per metre at this level
        let shock = 50.0 / hd2_per_metre;
        assert!((shock - 22.9).abs() < 0.5, "{shock}");
    }

    #[test]
    fn the_piston_integral_grows_as_the_logarithm_of_distance() {
        // Far from a small piston the pressure falls as 1/r, so Λ(2r) − Λ(r)·2 … in closed form Λ ≈ r·ln(r/r0).
        let (f, a) = (2000.0, 0.014);
        let (l1, l2) = (piston_lambda(f, a, 1.0), piston_lambda(f, a, 2.0));
        // Λ(r)/r = ln(r/r0): doubling r adds ln 2.
        assert!(((l2 / 2.0 - l1 / 1.0) - 2f64.ln()).abs() < 0.01, "{l1} {l2}");
    }

    #[test]
    fn harmonics_outside_the_grid_are_not_extrapolated() {
        let f = [1000.0, 2000.0, 4000.0];
        let y = [0.0, 6.0, 12.0];
        assert!((at_frequency(&f, &y, 2828.4271) - 9.0).abs() < 1e-3);
        assert!(at_frequency(&f, &y, 5000.0).is_nan());
    }
}
