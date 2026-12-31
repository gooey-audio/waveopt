//! Probes 1 and 2: what the waveguide family does in time and in level,
//! measured from the same solves the directivity score uses.
//!
//! One sample of the wgs4 family (SB26ADC 1 in dome, superellipse mouth,
//! centred in the 004 baffle so the model is a quarter) is solved once.
//! Every design then gets, besides the studio score:
//!
//! - **where the sound appears to come from**: the on-axis delay as a
//!   distance behind the mouth plane, and the point the wavefront diverges
//!   from in the horizontal and in the vertical plane (their difference is
//!   the astigmatism);
//! - **how much louder the dome is** than on a flat baffle at the same
//!   diaphragm velocity, on axis, in the listening window and in total
//!   radiated power.
//!
//! Two short local searches then optimise one objective of each kind.

use std::io::Write as _;

use anyhow::{bail, Result};
use horn_bem::{Complex64 as C, Symmetry};
use horn_geometry::waveguide::checks::{instant_report, Level};
use horn_geometry::waveguide::{presets, symmetry::Symmetry as WgSymmetry, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, MeshSizing, TAG_SOURCE};
use horn_score::waveguide::{analyze, F_TOP};
use horn_score::Polars;
use serde::Serialize;
use serde_json::json;

use crate::bem::{arc, half_space_reference, sweep, Model, C0, RHO};
use crate::num::{band_mean, band_range, bessel_j1, compass_search, db, geomspace, latin_hypercube, mean, spearman, unwrapped_phase, Rng};

/// The wgs4 knobs for the superellipse family, with the depth range opened
/// up to the 006 cabinet's 90 mm cap so the delay has room to move.
pub const KNOBS: [(&str, f64, f64); 12] = [
    ("throat.diameter", 28.5, 36.0),
    ("throat.angle_deg", 0.0, 45.0),
    ("rim.width", 110.0, 178.0),
    ("aspect", 0.6, 1.0),
    ("rim.exponent", 2.2, 6.0),
    ("depth", 15.0, 90.0),
    ("profile.guide_fraction", 0.8, 0.98),
    ("profile.os_k", 0.2, 1.5),
    ("profile.term_s", 0.2, 0.85),
    ("profile.term_s_hv", -0.1, 0.3),
    ("profile.term_n", 2.5, 7.0),
    ("morph.rate", 1.0, 4.0),
];

const RADIUS_M: f64 = 2.0;
/// Half-width of the arc used to locate the wavefront's centre.
const FOCUS_WINDOW_DEG: f64 = 40.0;
/// Where a crossover to a woofer would sit for this dome.
const XO_BAND: (f64, f64) = (1500.0, 3000.0);
const HF_BAND: (f64, f64) = (2000.0, 10000.0);

pub fn values(x: &[f64]) -> Vec<f64> {
    KNOBS.iter().zip(x).map(|((_, lo, hi), u)| lo + (hi - lo) * u).collect()
}

pub fn build(x: &[f64]) -> WaveguideDesign {
    let v = values(x);
    let mut d = presets::by_name("SB26ADC 1in · Superellipse 167").expect("preset");
    d.mount.axis_offset_y = 0.0; // centred in the baffle: a quarter model
    d.name = "probe".into();
    d.throat.diameter = v[0];
    d.throat.angle_deg = v[1];
    d.rim.width = v[2];
    d.rim.height = v[3] * v[2];
    d.rim.exponent = v[4];
    d.depth = v[5];
    d.profile.guide_fraction = v[6];
    d.profile.os_k = v[7];
    d.profile.term_s = v[8];
    d.profile.term_s_hv = v[9];
    d.profile.term_n = v[10];
    d.morph.rate = v[11];
    d
}

pub fn invalid(d: &WaveguideDesign) -> Option<String> {
    if let Err(e) = d.validate() {
        return Some(e.join("; "));
    }
    instant_report(d).findings.iter().find(|f| f.level == Level::Error).map(|f| format!("{}: {}", f.code, f.message))
}

#[derive(Clone, Debug, Serialize)]
pub struct Row {
    pub id: String,
    pub origin: String,
    pub knobs: Vec<f64>,
    pub unknowns: usize,
    pub seconds: f64,
    // Directivity, as the studio reports it.
    pub score: f64,
    pub beamwidth: [f64; 2],
    // Time.
    /// On-axis delay through the crossover band as a distance behind the mouth plane (mm, negative = behind).
    pub delay_xo_mm: f64,
    /// How far that position moves between 1.5 and 10 kHz (mm).
    pub delay_travel_mm: f64,
    /// Centre of the wavefront, 2–10 kHz mean, per plane (mm, negative = behind the mouth plane).
    pub apex_h_mm: f64,
    pub apex_v_mm: f64,
    /// Mean |horizontal − vertical| centre, 2–10 kHz (mm).
    pub astigmatism_mm: f64,
    /// How well one point explains the wavefront inside ±40°, 2–10 kHz (1 = a perfect sphere).
    pub sphericity: f64,
    // Level.
    /// Listening-window level through the crossover band re the dome on an infinite baffle (dB).
    pub gain_lw_xo_db: f64,
    pub gain_on_xo_db: f64,
    /// Radiated power through the crossover band re the dome on an infinite baffle (dB).
    pub gain_power_xo_db: f64,
    /// Listening-window gain 6–12 kHz (dB): what the crossover-band gain costs at the top.
    pub gain_lw_hf_db: f64,
    pub curves: Curves,
    pub design: WaveguideDesign,
}

#[derive(Clone, Debug, Serialize)]
pub struct Curves {
    pub freqs: Vec<f64>,
    pub beamwidth_h: Vec<f64>,
    pub beamwidth_v: Vec<f64>,
    pub delay_mm: Vec<f64>,
    pub apex_h_mm: Vec<f64>,
    pub apex_v_mm: Vec<f64>,
    pub sphericity_h: Vec<f64>,
    pub sphericity_v: Vec<f64>,
    pub gain_on_db: Vec<f64>,
    pub gain_lw_db: Vec<f64>,
    pub gain_power_db: Vec<f64>,
}

/// The point on the axis that best explains the phase across an arc: the
/// `z` whose spherical wave, removed from the samples, leaves them most in
/// phase. Returns (z in metres, how in phase they are, 0..1).
pub fn wavefront_centre(p: &[C], angles_deg: &[f64], k: f64, radius: f64, window_deg: f64) -> (f64, f64) {
    let idx: Vec<usize> = (0..angles_deg.len()).filter(|&i| angles_deg[i].abs() <= window_deg + 1e-9).collect();
    let total: f64 = idx.iter().map(|&i| p[i].norm()).sum();
    let coherent = |z: f64| -> f64 {
        let mut s = C::new(0.0, 0.0);
        for &i in &idx {
            let c = angles_deg[i].to_radians().cos();
            let d = (radius * radius - 2.0 * radius * z * c + z * z).sqrt();
            s += p[i] * C::from_polar(1.0, k * d);
        }
        s.norm() / total.max(1e-300)
    };
    let (lo, n) = (-0.35, 550usize);
    let scan: Vec<f64> = (0..=n).map(|i| coherent(lo + 0.001 * i as f64)).collect();
    let best = (0..=n).max_by(|&a, &b| scan[a].total_cmp(&scan[b])).unwrap();
    // Parabola through the peak and its neighbours.
    let z = if best > 0 && best < n {
        let (a, b, c) = (scan[best - 1], scan[best], scan[best + 1]);
        let den = a - 2.0 * b + c;
        lo + 0.001 * (best as f64 + if den.abs() > 1e-12 { 0.5 * (a - c) / den } else { 0.0 })
    } else {
        lo + 0.001 * best as f64
    };
    (z, scan[best])
}

/// On-axis delay as a source position: the `z` (metres) a point source
/// would need for the measured phase slope. `z_ref` only has to be near the
/// answer so the phase unwraps.
pub fn delay_position(p_axis: &[C], freqs: &[f64], radius: f64, z_ref: f64) -> Vec<f64> {
    let k: Vec<f64> = freqs.iter().map(|f| 2.0 * std::f64::consts::PI * f / C0).collect();
    let residual: Vec<C> = p_axis.iter().zip(&k).map(|(p, k)| p * C::from_polar(1.0, k * (radius - z_ref))).collect();
    let ph = unwrapped_phase(&residual);
    let n = freqs.len();
    (0..n)
        .map(|i| {
            let (a, b) = (i.saturating_sub(1), (i + 1).min(n - 1));
            z_ref + (ph[b] - ph[a]) / (k[b] - k[a])
        })
        .collect()
}

/// Radiated power of a piston of radius `a` and volume velocity `u` in an infinite baffle (W).
fn baffled_piston_power(f: f64, a: f64, u: f64) -> f64 {
    let ka = 2.0 * std::f64::consts::PI * f * a / C0;
    let r1 = 1.0 - bessel_j1(2.0 * ka) / ka;
    let s = std::f64::consts::PI * a * a;
    0.5 * RHO * C0 * s * r1 * (u / s).powi(2)
}

/// Solve one design. `scale` multiplies every element size (1 = the search mesh, smaller is finer).
pub fn evaluate(d: &WaveguideDesign, id: &str, origin: &str, knobs: &[f64], freqs: &[f64], scale: f64) -> Result<Row> {
    if let Some(why) = invalid(d) {
        bail!("invalid design: {why}");
    }
    let sizing = MeshSizing { throat: 4.5, mouth: 9.0, baffle: 22.0, rear: 45.0, lens: 8.0 }.scaled(scale);
    let m = bem_body(d, &sizing);
    let symmetry = match m.symmetry {
        WgSymmetry::Off => Symmetry::Off,
        WgSymmetry::X => Symmetry::X,
        WgSymmetry::Xy => Symmetry::XY,
    };
    // Mouth plane at z = 0, as the studio solves it.
    let model = Model::from_mm(&m.vertices, m.triangles.clone(), m.tags.clone(), symmetry, [0.0, 0.0, -d.depth]);
    let angles: Vec<f64> = (0..=72).map(|i| -180.0 + 5.0 * i as f64).collect();
    let na = angles.len();
    let mut points = arc(false, RADIUS_M, &angles);
    points.extend(arc(true, RADIUS_M, &angles));
    let sw = sweep(&model, &[TAG_SOURCE], points, freqs)?;

    let polars = Polars { freqs: freqs.to_vec(), angles: angles.clone(), h: sw.span(0, 0, na), v: sw.span(0, na, na) };
    let z: Vec<C> = sw.results.iter().map(|r| r[0].force_by_tag.get(&TAG_SOURCE).copied().unwrap_or(C::new(f64::NAN, 0.0))).collect();
    let area = model.tag_area(TAG_SOURCE);
    let a = analyze(&polars, Some(&z), Some(area), F_TOP);

    // Time.
    let i0 = na / 2;
    let axis: Vec<C> = polars.h.iter().map(|r| r[i0]).collect();
    let delay_mm: Vec<f64> = delay_position(&axis, freqs, RADIUS_M, -0.5 * d.depth * 1e-3).iter().map(|z| z * 1e3).collect();
    let (mut ah, mut av, mut sh, mut sv) = (vec![], vec![], vec![], vec![]);
    for (i, f) in freqs.iter().enumerate() {
        let k = 2.0 * std::f64::consts::PI * f / C0;
        let (zh, ch) = wavefront_centre(&polars.h[i], &angles, k, RADIUS_M, FOCUS_WINDOW_DEG);
        let (zv, cv) = wavefront_centre(&polars.v[i], &angles, k, RADIUS_M, FOCUS_WINDOW_DEG);
        ah.push(zh * 1e3);
        av.push(zv * 1e3);
        sh.push(ch);
        sv.push(cv);
    }
    let astig: Vec<f64> = ah.iter().zip(&av).map(|(h, v)| (h - v).abs()).collect();
    let sph: Vec<f64> = sh.iter().zip(&sv).map(|(h, v)| h.min(*v)).collect();

    // Level, re the same volume velocity on an infinite baffle.
    let u = area; // 1 m/s on the source
    let at = |deg: f64| angles.iter().position(|x| (x - deg).abs() < 1e-9).unwrap();
    let lw_h: Vec<usize> = [-30.0, -20.0, -10.0, 0.0, 10.0, 20.0, 30.0].iter().map(|&x| at(x)).collect();
    let lw_v: Vec<usize> = [-10.0, 10.0].iter().map(|&x| at(x)).collect();
    let (mut g_on, mut g_lw, mut g_pow) = (vec![], vec![], vec![]);
    for (i, f) in freqs.iter().enumerate() {
        let reference = half_space_reference(*f, u, RADIUS_M);
        g_on.push(db(axis[i].norm() / reference));
        let e: f64 = lw_h.iter().map(|&j| polars.h[i][j].norm_sqr()).chain(lw_v.iter().map(|&j| polars.v[i][j].norm_sqr())).sum::<f64>() / (lw_h.len() + lw_v.len()) as f64;
        g_lw.push(db(e.sqrt() / reference));
        g_pow.push(0.5 * db(sw.results[i][0].radiated_power / baffled_piston_power(*f, d.source_radius() * 1e-3, u)));
    }

    Ok(Row {
        id: id.into(),
        origin: origin.into(),
        knobs: knobs.to_vec(),
        unknowns: sw.unknowns,
        seconds: sw.seconds,
        score: a.score,
        beamwidth: a.median_beamwidth,
        delay_xo_mm: band_mean(freqs, &delay_mm, XO_BAND.0, XO_BAND.1),
        delay_travel_mm: band_range(freqs, &delay_mm, XO_BAND.0, 10000.0),
        apex_h_mm: band_mean(freqs, &ah, HF_BAND.0, HF_BAND.1),
        apex_v_mm: band_mean(freqs, &av, HF_BAND.0, HF_BAND.1),
        astigmatism_mm: band_mean(freqs, &astig, HF_BAND.0, HF_BAND.1),
        sphericity: band_mean(freqs, &sph, HF_BAND.0, HF_BAND.1),
        gain_lw_xo_db: band_mean(freqs, &g_lw, XO_BAND.0, XO_BAND.1),
        gain_on_xo_db: band_mean(freqs, &g_on, XO_BAND.0, XO_BAND.1),
        gain_power_xo_db: band_mean(freqs, &g_pow, XO_BAND.0, XO_BAND.1),
        gain_lw_hf_db: band_mean(freqs, &g_lw, 6000.0, 12000.0),
        curves: Curves {
            freqs: freqs.to_vec(),
            beamwidth_h: a.beamwidth_h,
            beamwidth_v: a.beamwidth_v,
            delay_mm,
            apex_h_mm: ah,
            apex_v_mm: av,
            sphericity_h: sh,
            sphericity_v: sv,
            gain_on_db: g_on,
            gain_lw_db: g_lw,
            gain_power_db: g_pow,
        },
        design: d.clone(),
    })
}

/// Time objective (lower is better): put the on-axis delay at `target_mm`
/// behind the mouth plane, keep it there over frequency, keep the two
/// planes' centres together, and do not give up the directivity score.
pub fn time_objective(r: &Row, target_mm: f64) -> f64 {
    (r.delay_xo_mm - target_mm).abs() / 5.0 + r.delay_travel_mm / 10.0 + r.astigmatism_mm / 10.0 + (80.0 - r.score).max(0.0) / 2.0
}

/// Level objective (lower is better): listening-window gain through the
/// crossover band, without giving up the directivity score and without
/// buying the gain by narrowing the beam below 100° horizontally.
pub fn level_objective(r: &Row) -> f64 {
    -r.gain_lw_xo_db + (80.0 - r.score).max(0.0) / 2.0 + (100.0 - r.beamwidth[0]).max(0.0) / 5.0
}

pub struct Args {
    pub out: std::path::PathBuf,
    pub samples: usize,
    pub local: usize,
    pub seed: u64,
    pub target_mm: f64,
}

pub fn run(args: Args) -> Result<()> {
    std::fs::create_dir_all(&args.out)?;
    let freqs = geomspace(700.0, 16000.0, 24);
    let mut rng = Rng::new(args.seed);
    let mut log = std::fs::File::create(args.out.join("rows.jsonl"))?;
    let mut rows: Vec<Row> = Vec::new();
    let mut solve = |id: &str, origin: &str, x: &[f64], rows: &mut Vec<Row>| -> Option<usize> {
        let d = build(x);
        match evaluate(&d, id, origin, x, &freqs, 1.0) {
            Ok(r) => {
                eprintln!(
                    "{id:>10} {origin:<8} N {:>4} {:>5.1}s score {:>5.1} bw {:>3.0}×{:<3.0} delay {:>6.1} mm travel {:>5.1} astig {:>5.1} lw gain {:>5.1} dB",
                    r.unknowns, r.seconds, r.score, r.beamwidth[0], r.beamwidth[1], r.delay_xo_mm, r.delay_travel_mm, r.astigmatism_mm, r.gain_lw_xo_db
                );
                writeln!(log, "{}", serde_json::to_string(&r).unwrap()).ok();
                rows.push(r);
                Some(rows.len() - 1)
            }
            Err(e) => {
                eprintln!("{id:>10} {origin:<8} rejected: {e:#}");
                None
            }
        }
    };

    // Reference: the wgs4 winner as shipped (27 mm deep), centred.
    let reference = presets::by_name("SB26ADC 1in · Superellipse 167").expect("preset");
    let ref_x: Vec<f64> = {
        let v = [
            reference.throat.diameter,
            reference.throat.angle_deg,
            reference.rim.width,
            reference.rim.height / reference.rim.width,
            reference.rim.exponent,
            reference.depth,
            reference.profile.guide_fraction,
            reference.profile.os_k,
            reference.profile.term_s,
            reference.profile.term_s_hv,
            reference.profile.term_n,
            reference.morph.rate,
        ];
        KNOBS.iter().zip(v).map(|((_, lo, hi), v)| ((v - lo) / (hi - lo)).clamp(0.0, 1.0)).collect()
    };
    solve("wgs4-win", "reference", &ref_x, &mut rows);

    // Sample: draw until `samples` designs pass the instant checks.
    let mut n = 0;
    'draw: for round in 0..20 {
        for x in latin_hypercube(args.samples, KNOBS.len(), &mut rng) {
            if invalid(&build(&x)).is_some() {
                continue;
            }
            n += 1;
            solve(&format!("s{round}-{n:03}"), "sample", &x, &mut rows);
            if n >= args.samples {
                break 'draw;
            }
        }
    }

    // Two local searches from the best sampled design of each objective.
    for (name, which) in [("time", 0usize), ("level", 1usize)] {
        let objective = |r: &Row| if which == 0 { time_objective(r, args.target_mm) } else { level_objective(r) };
        let start = (0..rows.len()).filter(|&i| rows[i].origin == "sample").min_by(|&a, &b| objective(&rows[a]).total_cmp(&objective(&rows[b]))).expect("no valid samples");
        let (x0, f0) = (rows[start].knobs.clone(), objective(&rows[start]));
        eprintln!("local search '{name}' from {} (objective {f0:.2})", rows[start].id);
        let mut count = 0;
        let (_, best, used) = compass_search(&x0, f0, 0.15, args.local, &mut rng, |x| {
            count += 1;
            solve(&format!("{name}-{count:03}"), name, x, &mut rows).map(|i| objective(&rows[i]))
        });
        eprintln!("local search '{name}': {f0:.2} → {best:.2} in {used} solves");
    }

    // What drives what: rank correlation of every knob with every metric over the sample.
    let sample: Vec<&Row> = rows.iter().filter(|r| r.origin == "sample").collect();
    let metrics: [(&str, fn(&Row) -> f64); 8] = [
        ("score", |r| r.score),
        ("delay_xo_mm", |r| r.delay_xo_mm),
        ("delay_travel_mm", |r| r.delay_travel_mm),
        ("astigmatism_mm", |r| r.astigmatism_mm),
        ("sphericity", |r| r.sphericity),
        ("gain_lw_xo_db", |r| r.gain_lw_xo_db),
        ("gain_power_xo_db", |r| r.gain_power_xo_db),
        ("gain_lw_hf_db", |r| r.gain_lw_hf_db),
    ];
    let mut corr = serde_json::Map::new();
    for (mname, get) in metrics {
        let y: Vec<f64> = sample.iter().map(|r| get(r)).collect();
        let mut per = serde_json::Map::new();
        for (ki, (kname, _, _)) in KNOBS.iter().enumerate() {
            let x: Vec<f64> = sample.iter().map(|r| r.knobs[ki]).collect();
            per.insert((*kname).into(), json!((spearman(&x, &y) * 100.0).round() / 100.0));
        }
        corr.insert(mname.into(), serde_json::Value::Object(per));
    }
    let best_of = |f: &dyn Fn(&Row) -> f64, origin: Option<&str>| rows.iter().filter(|r| origin.is_none_or(|o| r.origin == o)).min_by(|a, b| f(a).total_cmp(&f(b))).map(|r| r.id.clone());
    let summary = json!({
        "probe": "wg",
        "freqs": freqs,
        "knobs": KNOBS.iter().map(|(n, lo, hi)| json!({"name": n, "lo": lo, "hi": hi})).collect::<Vec<_>>(),
        "target_mm": args.target_mm,
        "designs": rows.len(),
        "solve_seconds": rows.iter().map(|r| r.seconds).sum::<f64>(),
        "mean_unknowns": mean(&rows.iter().map(|r| r.unknowns as f64).collect::<Vec<_>>()),
        "correlation": corr,
        "best": {
            "time_sample": best_of(&|r| time_objective(r, args.target_mm), Some("sample")),
            "time": best_of(&|r| time_objective(r, args.target_mm), None),
            "level_sample": best_of(&level_objective, Some("sample")),
            "level": best_of(&level_objective, None),
            "score": best_of(&|r| -r.score, None),
        },
    });
    std::fs::write(args.out.join("summary.json"), serde_json::to_string_pretty(&summary)?)?;
    eprintln!("wrote {}", args.out.display());
    Ok(())
}

/// Re-solve named rows on a finer mesh and print what moved.
pub fn check(out: &std::path::Path, ids: &[String], scale: f64) -> Result<()> {
    let text = std::fs::read_to_string(out.join("rows.jsonl"))?;
    let freqs = geomspace(700.0, 16000.0, 24);
    let mut log = std::fs::File::create(out.join("check.jsonl"))?;
    for line in text.lines() {
        let v: serde_json::Value = serde_json::from_str(line)?;
        let id = v["id"].as_str().unwrap_or_default().to_string();
        if !ids.contains(&id) {
            continue;
        }
        let d: WaveguideDesign = serde_json::from_value(v["design"].clone())?;
        let knobs: Vec<f64> = serde_json::from_value(v["knobs"].clone())?;
        let r = evaluate(&d, &id, "check", &knobs, &freqs, scale)?;
        let was = |k: &str| v[k].as_f64().unwrap_or(f64::NAN);
        eprintln!(
            "{id:>10} mesh ×{scale} N {:>4} {:>5.1}s  score {:.1} (was {:.1})  delay {:.1} mm (was {:.1})  travel {:.1} (was {:.1})  astig {:.1} (was {:.1})  lw gain {:.2} dB (was {:.2})  power {:.2} (was {:.2})",
            r.unknowns,
            r.seconds,
            r.score,
            was("score"),
            r.delay_xo_mm,
            was("delay_xo_mm"),
            r.delay_travel_mm,
            was("delay_travel_mm"),
            r.astigmatism_mm,
            was("astigmatism_mm"),
            r.gain_lw_xo_db,
            was("gain_lw_xo_db"),
            r.gain_power_xo_db,
            was("gain_power_xo_db")
        );
        writeln!(log, "{}", serde_json::to_string(&r)?)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A point source 60 mm behind the origin, sampled on the arc.
    fn point_source(z: f64, f: f64, angles: &[f64]) -> Vec<C> {
        let k = 2.0 * std::f64::consts::PI * f / C0;
        angles
            .iter()
            .map(|a| {
                let c = a.to_radians().cos();
                let d = (RADIUS_M * RADIUS_M - 2.0 * RADIUS_M * z * c + z * z).sqrt();
                C::from_polar(1.0 / d, -k * d)
            })
            .collect()
    }

    #[test]
    fn wavefront_centre_finds_a_point_source() {
        let angles: Vec<f64> = (0..=72).map(|i| -180.0 + 5.0 * i as f64).collect();
        for f in [2000.0, 8000.0] {
            let p = point_source(-0.060, f, &angles);
            let k = 2.0 * std::f64::consts::PI * f / C0;
            let (z, c) = wavefront_centre(&p, &angles, k, RADIUS_M, 40.0);
            assert!((z + 0.060).abs() < 0.002, "{f} Hz: {z}");
            assert!(c > 0.999, "{c}");
        }
    }

    #[test]
    fn delay_position_finds_a_point_source() {
        let freqs = geomspace(700.0, 16000.0, 24);
        let axis: Vec<C> = freqs.iter().map(|&f| point_source(-0.045, f, &[0.0])[0]).collect();
        for z in delay_position(&axis, &freqs, RADIUS_M, -0.02) {
            assert!((z + 0.045).abs() < 1e-6, "{z}");
        }
    }
}
