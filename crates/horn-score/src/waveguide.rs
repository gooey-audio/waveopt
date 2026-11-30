//! Waveguide directivity metrics and the 0–100 "does it sound decent?"
//! score: a port of `waveopt_studio.metrics.analyze` (and
//! `jobs.mesh_resolution`), so a search worker needs no Python. The
//! formulas, thresholds and note texts follow `metrics.py` line by line;
//! `python/tests/test_wg_evaluate.py` checks the two agree on the same
//! polars. The score is documented in docs/studio.md.

use num_complex::Complex64;
use serde::Serialize;

use crate::dsp::{median, ramp, spinorama, spl};
use crate::Polars;

/// Directivity is judged up to this frequency (`metrics.F_TOP`).
pub const F_TOP: f64 = 16500.0;
/// ρc of air (`metrics.RHO_C`).
pub const RHO_C: f64 = 1.21 * 343.0;
/// Speed of sound of the mesh-resolution guideline (`beat.request.C`).
pub const C_MESH: f64 = 343.0;

/// CTA-2034-style curves (dB), as `metrics.spinorama` returns them.
#[derive(Clone, Debug, Serialize)]
pub struct SpinCurves {
    pub on_axis: Vec<f64>,
    pub listening_window: Vec<f64>,
    pub early_reflections: Vec<f64>,
    pub sound_power: Vec<f64>,
    pub pir: Vec<f64>,
    pub spdi: Vec<f64>,
    pub erdi: Vec<f64>,
}

#[derive(Clone, Debug, Serialize)]
pub struct ImpedanceNorm {
    pub re: Vec<f64>,
    pub im: Vec<f64>,
}

#[derive(Clone, Copy, Debug, Serialize)]
pub struct Subscores {
    pub pattern_control: f64,
    pub constant_directivity: f64,
    pub lobing: f64,
    pub di_smoothness: f64,
    pub impedance: f64,
}

#[derive(Clone, Copy, Debug, Serialize)]
pub struct Weights {
    pub pattern_control: f64,
    pub constant_directivity: f64,
    pub lobing: f64,
    pub di_smoothness: f64,
    pub impedance: f64,
}

pub const WEIGHTS: Weights = Weights { pattern_control: 25.0, constant_directivity: 25.0, lobing: 20.0, di_smoothness: 15.0, impedance: 15.0 };

/// `metrics.analyze`'s result, same keys (NaN serialises as `null`).
#[derive(Clone, Debug, Serialize)]
pub struct Analysis {
    pub freqs: Vec<f64>,
    pub angles: Vec<f64>,
    pub spl_h: Vec<Vec<f64>>,
    pub spl_v: Vec<Vec<f64>>,
    pub norm_h: Vec<Vec<f64>>,
    pub norm_v: Vec<Vec<f64>>,
    pub beamwidth_h: Vec<f64>,
    pub beamwidth_v: Vec<f64>,
    pub pattern_control_hz: [f64; 2],
    pub median_beamwidth: [f64; 2],
    pub beam_edges_v: Vec<[f64; 2]>,
    pub median_beam_edges_v: [f64; 2],
    pub lobing_db: f64,
    pub onaxis_dip_db: f64,
    pub spin: SpinCurves,
    pub impedance_norm: Option<ImpedanceNorm>,
    pub subscores: Subscores,
    pub weights: Weights,
    pub score: f64,
    pub verdict: String,
    pub notes_good: Vec<String>,
    pub notes_bad: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub mesh_resolution: Option<MeshResolution>,
}

// ------------------------------------------------------------- helpers
fn argmin_abs(angles: &[f64], a: f64) -> usize {
    angles.iter().enumerate().fold(0, |b, (i, x)| if (x - a).abs() < (angles[b] - a).abs() { i } else { b })
}

/// `metrics.normalized`: each row relative to its on-axis level.
fn normalized(spl_db: &[Vec<f64>], angles: &[f64]) -> Vec<Vec<f64>> {
    let i0 = argmin_abs(angles, 0.0);
    spl_db.iter().map(|r| r.iter().map(|x| x - r[i0]).collect()).collect()
}

/// `metrics._edge`: signed crossing of `level` walking from 0° in `direction`; ±180 when none.
fn edge(row: &[f64], angles: &[f64], level: f64, direction: isize) -> f64 {
    let mut i = argmin_abs(angles, 0.0) as isize;
    let n = angles.len() as isize;
    while 0 <= i + direction && i + direction < n {
        let j = i + direction;
        let (iu, ju) = (i as usize, j as usize);
        if row[ju] <= level {
            let (a0, a1, v0, v1) = (angles[iu], angles[ju], row[iu], row[ju]);
            let t = if v1 == v0 { 0.0 } else { (level - v0) / (v1 - v0) };
            return a0 + t * (a1 - a0);
        }
        i = j;
    }
    direction as f64 * 180.0
}

/// `metrics.beamwidth` (−6 dB).
pub fn beamwidth(row: &[f64], angles: &[f64]) -> f64 {
    edge(row, angles, -6.0, 1).abs() + edge(row, angles, -6.0, -1).abs()
}

/// `metrics.control_band`.
fn control_band(freqs: &[f64], bw: &[f64], tol: f64) -> (f64, f64) {
    let n = freqs.len();
    if n == 0 {
        return (f64::NAN, f64::NAN);
    }
    let mut best_lo = n - 1;
    for lo in (0..n).rev() {
        let band = &bw[lo..];
        let med = median(band);
        if band.iter().all(|b| (b / med - 1.0).abs() <= tol) {
            best_lo = lo;
        } else {
            break;
        }
    }
    (freqs[best_lo], median(&bw[best_lo..]))
}

/// Log-frequency bin widths over the selected frequencies (`np.diff` of the midpoints).
fn log_spans(f: &[f64]) -> Vec<f64> {
    let lf: Vec<f64> = f.iter().map(|x| x.ln()).collect();
    let n = lf.len();
    let mut edges = Vec::with_capacity(n + 1);
    edges.push(lf[0]);
    for k in 1..n {
        edges.push(0.5 * (lf[k] + lf[k - 1]));
    }
    edges.push(lf[n - 1]);
    edges.windows(2).map(|w| w[1] - w[0]).collect()
}

/// `metrics.control_fraction`.
fn control_fraction(freqs: &[f64], bw: &[f64], f_lo: f64, f_hi: f64) -> f64 {
    let m: Vec<usize> = (0..freqs.len()).filter(|&i| freqs[i] >= f_lo && freqs[i] <= f_hi).collect();
    if m.len() < 2 {
        return f64::NAN;
    }
    let refb: Vec<f64> = (0..freqs.len()).filter(|&i| freqs[i] >= 2000.0 && freqs[i] <= f_hi).map(|i| bw[i]).collect();
    let med = if refb.len() >= 2 { median(&refb) } else { median(&m.iter().map(|&i| bw[i]).collect::<Vec<_>>()) };
    let w_in: Vec<f64> = m.iter().map(|&i| (1.0 - ((bw[i] / med - 1.0).abs() - 0.10) / 0.20).clamp(0.0, 1.0)).collect();
    let span = log_spans(&m.iter().map(|&i| freqs[i]).collect::<Vec<_>>());
    w_in.iter().zip(&span).map(|(w, s)| w * s).sum::<f64>() / span.iter().sum::<f64>()
}

/// `metrics.rebound_db`: largest re-rise after a dip inside ±90°.
fn rebound_db(row: &[f64], angles: &[f64], floor: f64) -> f64 {
    let i0 = argmin_abs(angles, 0.0) as isize;
    let n = angles.len() as isize;
    let mut worst: f64 = 0.0;
    for direction in [1isize, -1] {
        let mut running_min: f64 = 0.0;
        let mut i = i0;
        while 0 <= i + direction && i + direction < n && angles[(i + direction) as usize].abs() <= 90.0 {
            i += direction;
            let val = row[i as usize];
            if running_min < floor {
                break;
            }
            worst = worst.max(val - running_min);
            running_min = running_min.min(val);
        }
    }
    worst
}

/// Least-squares quadratic fit (`np.polyfit(x, y, 2)`), returned as fitted values.
/// x is centred and scaled first, which gives the same fit as numpy's with good conditioning.
fn quadratic_fit(x: &[f64], y: &[f64]) -> Vec<f64> {
    let n = x.len() as f64;
    let mx = x.iter().sum::<f64>() / n;
    let sx = (x.iter().map(|v| (v - mx).powi(2)).sum::<f64>() / n).sqrt().max(1e-300);
    let t: Vec<f64> = x.iter().map(|v| (v - mx) / sx).collect();
    // Normal equations for [1, t, t²].
    let mut a = [[0.0f64; 4]; 3];
    for (ti, yi) in t.iter().zip(y) {
        let b = [1.0, *ti, ti * ti];
        for r in 0..3 {
            for c in 0..3 {
                a[r][c] += b[r] * b[c];
            }
            a[r][3] += b[r] * yi;
        }
    }
    // Gaussian elimination with partial pivoting.
    for col in 0..3 {
        let piv = (col..3).max_by(|&i, &j| a[i][col].abs().total_cmp(&a[j][col].abs())).unwrap();
        a.swap(col, piv);
        for r in 0..3 {
            if r != col && a[col][col] != 0.0 {
                let k = a[r][col] / a[col][col];
                for c in col..4 {
                    a[r][c] -= k * a[col][c];
                }
            }
        }
    }
    let coef: Vec<f64> = (0..3).map(|i| a[i][3] / a[i][i]).collect();
    t.iter().map(|ti| coef[0] + coef[1] * ti + coef[2] * ti * ti).collect()
}

/// `metrics._roughness`: RMS deviation from a quadratic in log2(f) over [f_lo, f_hi].
fn roughness(freqs: &[f64], y: &[f64], f_lo: f64, f_hi: f64) -> f64 {
    let m: Vec<usize> = (0..freqs.len()).filter(|&i| freqs[i] >= f_lo && freqs[i] <= f_hi).collect();
    if m.len() < 5 {
        return f64::NAN;
    }
    let x: Vec<f64> = m.iter().map(|&i| freqs[i].log2()).collect();
    let ym: Vec<f64> = m.iter().map(|&i| y[i]).collect();
    if ym.iter().any(|v| !v.is_finite()) {
        return f64::NAN;
    }
    let fit = quadratic_fit(&x, &ym);
    (ym.iter().zip(&fit).map(|(a, b)| (a - b).powi(2)).sum::<f64>() / ym.len() as f64).sqrt()
}

/// `np.std` (population).
fn std(v: &[f64]) -> f64 {
    let n = v.len() as f64;
    let m = v.iter().sum::<f64>() / n;
    (v.iter().map(|x| (x - m).powi(2)).sum::<f64>() / n).sqrt()
}

/// Python's `f"{x:.Nf}"` for the note texts (NaN as `nan`).
fn fmt(x: f64, digits: usize) -> String {
    if x.is_nan() {
        "nan".into()
    } else if x.is_infinite() {
        if x > 0.0 { "inf".into() } else { "-inf".into() }
    } else {
        format!("{x:.digits$}")
    }
}

// ---------------------------------------------------------------- analyze
/// Score a sweep (`metrics.analyze`). `z` is the throat radiation impedance
/// (N·s/m) per frequency and `throat_area_m2` the driven area it is
/// normalised by. `f_top` is the top of the judged band.
pub fn analyze(p: &Polars, z: Option<&[Complex64]>, throat_area_m2: Option<f64>, f_top: f64) -> Analysis {
    // Sort rows (and z with them) by frequency.
    let mut order: Vec<usize> = (0..p.freqs.len()).collect();
    order.sort_by(|&a, &b| p.freqs[a].total_cmp(&p.freqs[b]));
    let z: Option<Vec<Complex64>> = z.map(|z| order.iter().map(|&i| z[i]).collect());
    let p = p.sorted();
    let f = &p.freqs;
    let ang = &p.angles;
    let nf = f.len();
    let to_db = |m: &[Vec<Complex64>]| -> Vec<Vec<f64>> { m.iter().map(|r| r.iter().map(|x| spl(*x)).collect()).collect() };
    let (sh, sv) = (to_db(&p.h), to_db(&p.v));
    let (nh, nv) = (normalized(&sh, ang), normalized(&sv, ang));
    let bw_h: Vec<f64> = nh.iter().map(|r| beamwidth(r, ang)).collect();
    let bw_v: Vec<f64> = nv.iter().map(|r| beamwidth(r, ang)).collect();
    let band: Vec<bool> = f.iter().map(|x| *x <= f_top).collect();
    let band_label = if f_top < F_TOP { format!("1–{} kHz", fmt(f_top / 1000.0, 0)) } else { "1–16 kHz".to_string() };
    let sel = |v: &[f64], m: &[bool]| -> Vec<f64> { v.iter().zip(m).filter(|(_, &k)| k).map(|(x, _)| *x).collect() };
    let fb = sel(f, &band);
    let (fc_h, med_h) = control_band(&fb, &sel(&bw_h, &band), 0.22);
    let (fc_v, med_v) = control_band(&fb, &sel(&bw_v, &band), 0.22);
    let edges_v: Vec<[f64; 2]> = nv.iter().map(|r| [edge(r, ang, -6.0, -1), edge(r, ang, -6.0, 1)]).collect();
    let band_v: Vec<bool> = (0..nf).map(|i| band[i] && f[i] >= 1500.0).collect();
    let med_edges_v = [
        median(&sel(&edges_v.iter().map(|e| e[0]).collect::<Vec<_>>(), &band_v)),
        median(&sel(&edges_v.iter().map(|e| e[1]).collect::<Vec<_>>(), &band_v)),
    ];
    let band_std = |bw: &[f64]| -> f64 {
        let v: Vec<f64> = (0..nf).filter(|&i| f[i] >= 1500.0 && band[i]).map(|i| bw[i].log2()).collect();
        if v.len() >= 3 { std(&v) } else { f64::NAN }
    };
    let (std_h, std_v) = (band_std(&bw_h), band_std(&bw_v));
    let reb_h: Vec<f64> = nh.iter().map(|r| rebound_db(r, ang, -15.0)).collect();
    let reb_v: Vec<f64> = nv.iter().map(|r| rebound_db(r, ang, -15.0)).collect();
    let hf_lo = 1000.0f64.max(fc_h.min(fc_v));
    let hf: Vec<usize> = (0..nf).filter(|&i| f[i] >= hf_lo && band[i]).collect();
    let lobing = if hf.is_empty() { f64::NAN } else { hf.iter().map(|&i| reb_h[i].max(reb_v[i])).sum::<f64>() / hf.len() as f64 };
    let near: Vec<usize> = (0..ang.len()).filter(|&j| ang[j].abs() <= 30.0).collect();
    let onaxis_dip: Vec<f64> = (0..nf)
        .map(|i| {
            let mh = near.iter().map(|&j| nh[i][j]).fold(f64::NEG_INFINITY, f64::max);
            let mv = near.iter().map(|&j| nv[i][j]).fold(f64::NEG_INFINITY, f64::max);
            mh.max(mv)
        })
        .collect();
    let worst_dip = if hf.is_empty() { 0.0 } else { hf.iter().map(|&i| onaxis_dip[i]).fold(f64::NEG_INFINITY, f64::max) };

    let s = spinorama(&p);
    let spdi: Vec<f64> = s.listening_window.iter().zip(&s.sound_power).map(|(a, b)| a - b).collect();
    let erdi: Vec<f64> = s.listening_window.iter().zip(&s.early_reflections).map(|(a, b)| a - b).collect();
    let di_rough = roughness(f, &spdi, 1000.0, 16000.0);

    let mut z_norm = None;
    let mut z_rough = f64::NAN;
    if let (Some(z), Some(area)) = (z.as_ref(), throat_area_m2) {
        if area != 0.0 {
            let zn: Vec<Complex64> = z.iter().map(|x| x / (RHO_C * area)).collect();
            let re: Vec<f64> = zn.iter().map(|x| x.re).collect();
            z_rough = roughness(f, &re, 1000.0, 12000.0);
            z_norm = Some(ImpedanceNorm { re, im: zn.iter().map(|x| x.im).collect() });
        }
    }

    let sub = Subscores {
        pattern_control: 0.5 * (control_fraction(f, &bw_h, 1000.0, f_top) + control_fraction(f, &bw_v, 1000.0, f_top)),
        constant_directivity: 0.5 * (ramp(std_h, 0.05, 0.35) + ramp(std_v, 0.05, 0.35)),
        lobing: ramp(lobing, 0.3, 3.0) * ramp(worst_dip, 0.5, 3.0).powf(0.5),
        di_smoothness: ramp(di_rough, 0.4, 2.5),
        impedance: ramp(z_rough, 0.03, 0.25),
    };
    let w = WEIGHTS;
    let score = w.pattern_control * sub.pattern_control
        + w.constant_directivity * sub.constant_directivity
        + w.lobing * sub.lobing
        + w.di_smoothness * sub.di_smoothness
        + w.impedance * sub.impedance;

    let (mut good, mut bad) = (Vec::new(), Vec::new());
    let pct = 100.0 * sub.pattern_control;
    if sub.pattern_control > 0.75 {
        good.push(format!(
            "Beamwidth stays on target over {}% of {band_label} (strictly constant from H {} Hz / V {} Hz).",
            fmt(pct, 0),
            fmt(fc_h, 0),
            fmt(fc_v, 0)
        ));
    } else {
        bad.push(format!(
            "Beamwidth stays on target over only {}% of {band_label} (strictly constant from H {} Hz / V {} Hz). A larger mouth or wider coverage lowers this.",
            fmt(pct, 0),
            fmt(fc_h, 0),
            fmt(fc_v, 0)
        ));
    }
    if sub.constant_directivity > 0.7 {
        good.push(format!("Beamwidth is steady at about {}° H × {}° V.", fmt(med_h, 0), fmt(med_v, 0)));
    } else {
        bad.push(format!(
            "Beamwidth wanders (σ log2 H {}, V {}): look for narrowing or waistbanding in the beamwidth plot.",
            fmt(std_h, 2),
            fmt(std_v, 2)
        ));
    }
    if sub.lobing < 0.6 {
        let mut msg = format!("Off-axis lobing/fingering averages {} dB", fmt(lobing, 1));
        if worst_dip > 1.0 {
            msg += &format!(", and the response is {} dB louder off-axis than on-axis at some frequencies", fmt(worst_dip, 1));
        }
        bad.push(msg + ". Sharp creases, a short termination or an abrupt morph are typical causes.");
    } else {
        good.push("Polars fall off cleanly with little lobing.".into());
    }
    if di_rough.is_finite() {
        let note = format!("DI ripple {} dB RMS ({band_label}).", fmt(di_rough, 1));
        if sub.di_smoothness > 0.7 { good.push(note) } else { bad.push(note) }
    }
    if z_rough.is_finite() {
        let ok = sub.impedance > 0.7;
        let note = format!(
            "Throat impedance ripple {} (normalized Re, RMS), which indicates {} mouth reflections.",
            fmt(z_rough, 2),
            if ok { "low" } else { "noticeable" }
        );
        if ok { good.push(note) } else { bad.push(note) }
    }
    let above: Vec<usize> = (0..nf).filter(|&i| f[i] > f_top).collect();
    if !above.is_empty() {
        let th = above.iter().map(|&i| bw_h[i]).fold(f64::INFINITY, f64::min);
        let tv = above.iter().map(|&i| bw_v[i]).fold(f64::INFINITY, f64::min);
        if th.min(tv) < 0.7 * med_h.min(med_v) {
            bad.push(format!(
                "Above {} kHz the beam narrows to {}° H / {}° V (throat-limited; often acceptable).",
                fmt(f_top / 1000.0, 1),
                fmt(th, 0),
                fmt(tv, 0)
            ));
        }
    }
    let verdict = if score >= 80.0 {
        "Excellent"
    } else if score >= 65.0 {
        "Good"
    } else if score >= 50.0 {
        "Fair"
    } else {
        "Problematic"
    };
    Analysis {
        freqs: f.clone(),
        angles: ang.clone(),
        spl_h: sh,
        spl_v: sv,
        norm_h: nh,
        norm_v: nv,
        beamwidth_h: bw_h,
        beamwidth_v: bw_v,
        pattern_control_hz: [fc_h, fc_v],
        median_beamwidth: [med_h, med_v],
        beam_edges_v: edges_v,
        median_beam_edges_v: med_edges_v,
        lobing_db: lobing,
        onaxis_dip_db: worst_dip,
        spin: SpinCurves {
            on_axis: s.on_axis,
            listening_window: s.listening_window,
            early_reflections: s.early_reflections,
            sound_power: s.sound_power,
            pir: s.pir,
            spdi,
            erdi,
        },
        impedance_norm: z_norm,
        subscores: sub,
        weights: w,
        score: crate::dsp::py_round(score, 1),
        verdict: verdict.into(),
        notes_good: good,
        notes_bad: bad,
        mesh_resolution: None,
    }
}

// --------------------------------------------------------- mesh resolution
#[derive(Clone, Debug, Serialize)]
pub struct TagResolution {
    pub tag: u32,
    pub name: String,
    pub max_edge_mm: f64,
    pub elements_per_wavelength: f64,
    pub kh: f64,
    pub guideline_frequency_hz: f64,
    pub underresolved: bool,
}

/// `jobs.mesh_resolution`: the conservative 6 elements per wavelength guideline per tag.
#[derive(Clone, Debug, Serialize)]
pub struct MeshResolution {
    pub max_frequency_hz: f64,
    pub sound_speed_m_s: f64,
    pub guideline_elements_per_wavelength: u32,
    pub tags: Vec<TagResolution>,
    pub underresolved: bool,
    pub warning: Option<String>,
}

/// `beat.request.tag_name`.
pub fn tag_name(tag: u32) -> String {
    match tag {
        1 => "horn".into(),
        2 => "source".into(),
        3 => "enclosure".into(),
        4 => "front".into(),
        5 => "outer".into(),
        6 => "cone".into(),
        7 => "port".into(),
        31 => "lens".into(),
        10 => "cone".into(),
        11..=19 => format!("cone{}", tag - 10 + 1),
        20 => "port".into(),
        21..=29 => format!("port{}", tag - 20 + 1),
        t => format!("tag{t}"),
    }
}

/// Python's `f"{x:g}"` for the frequencies in the warning.
fn fmt_g(x: f64) -> String {
    if x == x.trunc() && x.abs() < 1e6 {
        format!("{}", x as i64)
    } else {
        let s = format!("{x:.6}");
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    }
}

pub fn mesh_resolution(max_edge_mm_by_tag: &std::collections::BTreeMap<u32, f64>, max_frequency_hz: f64) -> MeshResolution {
    let tags: Vec<TagResolution> = max_edge_mm_by_tag
        .iter()
        .map(|(&tag, &edge_mm)| {
            let edge_m = edge_mm / 1000.0;
            let guideline = C_MESH / (6.0 * edge_m);
            TagResolution {
                tag,
                name: tag_name(tag),
                max_edge_mm: edge_mm,
                elements_per_wavelength: C_MESH / (max_frequency_hz * edge_m),
                kh: 2.0 * std::f64::consts::PI * max_frequency_hz * edge_m / C_MESH,
                guideline_frequency_hz: guideline,
                underresolved: max_frequency_hz > guideline,
            }
        })
        .collect();
    let coarse: Vec<&str> = tags.iter().filter(|t| t.underresolved).map(|t| t.name.as_str()).collect();
    let warning = (!coarse.is_empty()).then(|| {
        format!(
            "Mesh underresolved at {} Hz on {} relative to the conservative 6 elements/wavelength guideline (actual longest triangle edges). \
             This is a guideline, not a validated accuracy ceiling. \
             Accurate quadrature does not ensure discretization accuracy; plots and scores need \
             mesh-convergence checks. Requested frequencies are unchanged.",
            fmt_g(max_frequency_hz),
            coarse.join(", ")
        )
    });
    MeshResolution {
        max_frequency_hz,
        sound_speed_m_s: C_MESH,
        guideline_elements_per_wavelength: 6,
        underresolved: !coarse.is_empty(),
        tags,
        warning,
    }
}

/// `JobManager._analyze`: the analysis plus the mesh-resolution report, its warning first among the bad notes.
pub fn analyze_with_resolution(p: &Polars, z: Option<&[Complex64]>, throat_area_m2: Option<f64>, f_top: f64, res: MeshResolution) -> Analysis {
    let mut a = analyze(p, z, throat_area_m2, f_top);
    if let Some(w) = &res.warning {
        a.notes_bad.insert(0, w.clone());
    }
    a.mesh_resolution = Some(res);
    a
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn quadratic_fit_is_exact_on_a_parabola() {
        let x: Vec<f64> = (0..8).map(|i| 10.0 + 0.5 * i as f64).collect();
        let y: Vec<f64> = x.iter().map(|v| 3.0 - 2.0 * v + 0.25 * v * v).collect();
        let fit = quadratic_fit(&x, &y);
        for (a, b) in fit.iter().zip(&y) {
            assert!((a - b).abs() < 1e-9);
        }
    }

    #[test]
    fn beamwidth_interpolates_the_minus_6_db_crossings() {
        let angles: Vec<f64> = (-36..=36).map(|i| i as f64 * 5.0).collect();
        // Gaussian-ish lobe: −6 dB at ±40°.
        let row: Vec<f64> = angles.iter().map(|a| -6.0 * (a / 40.0).powi(2)).collect();
        let bw = beamwidth(&row, &angles);
        assert!((bw - 80.0).abs() < 1.0, "{bw}");
    }

    #[test]
    fn tag_names_match_python() {
        assert_eq!(tag_name(2), "source");
        assert_eq!(tag_name(11), "cone2");
        assert_eq!(tag_name(20), "port");
        assert_eq!(tag_name(99), "tag99");
    }
}
