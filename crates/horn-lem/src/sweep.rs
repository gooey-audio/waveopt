//! Frequency sweep, derived figures and warnings.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{BoxType, EnclosureDesign, Space};
use num_complex::Complex64;
use serde::Serialize;

use crate::circuit::{BoxModel, Network, Point};
use crate::load::Load;
use crate::ts::{spl_1w, DriverSi};
use crate::{C, P_REF};

/// Derived single-number results (catalogue units).
#[derive(Debug, Clone, Default, Serialize)]
pub struct Derived {
    pub fs: f64,
    pub qts: f64,
    pub qes: f64,
    pub qms: f64,
    /// L
    pub vas: f64,
    pub bl: f64,
    /// g
    pub mms: f64,
    pub mmd: f64,
    /// mm/N
    pub cms: f64,
    pub rms: f64,
    pub ebp: f64,
    /// Effective box volume after filling (L).
    pub vb_eff: f64,
    pub alpha: f64,
    pub fc: Option<f64>,
    pub qtc: Option<f64>,
    pub fb: Option<f64>,
    pub fp: Option<f64>,
    /// Physical port length (mm).
    pub port_length: Option<f64>,
    /// Total port / radiator area (cm²).
    pub sp: Option<f64>,
    pub f3: Option<f64>,
    pub f6: Option<f64>,
    pub f10: Option<f64>,
    /// Reference efficiency (%).
    pub eta0_pct: f64,
    /// Catalogue sensitivity (half space, 1 m).
    pub sensitivity_1w_db: f64,
    pub sensitivity_2v83_db: f64,
    /// η0-based SPL at the simulated voltage, distance and space.
    pub sensitivity_db: f64,
    /// SPL of the simulated curve in the passband (same conditions).
    pub spl_passband_db: f64,
    /// Peak cone excursion and port velocity over the sweep.
    pub excursion_peak_mm: f64,
    pub port_velocity_peak_ms: Option<f64>,
    /// Lowest impedance magnitude above resonance (Ω).
    pub z_min: f64,
    pub z_min_freq: f64,
    /// Max SPL across the passband (dB) and the limiting factor below it.
    pub max_spl_passband_db: f64,
    pub alignment_hint: String,
}

/// Full response, one value per frequency.
#[derive(Debug, Clone, Default, Serialize)]
pub struct LemResponse {
    pub freqs: Vec<f64>,
    pub spl: Vec<f64>,
    pub spl_cone: Vec<f64>,
    pub spl_port: Vec<f64>,
    pub phase_deg: Vec<f64>,
    pub group_delay_ms: Vec<f64>,
    pub z_mag: Vec<f64>,
    pub z_phase_deg: Vec<f64>,
    pub excursion_mm: Vec<f64>,
    pub pr_excursion_mm: Option<Vec<f64>>,
    pub port_velocity_ms: Option<Vec<f64>>,
    pub current_a: Vec<f64>,
    pub power_w: Vec<f64>,
    pub max_spl: Vec<f64>,
    /// Which limit sets max SPL per frequency: "xmax", "thermal" or "pr_xmax".
    pub max_spl_limit: Vec<String>,
    /// BEM on-axis SPL (null outside the table range).
    pub spl_bem: Option<Vec<Option<f64>>>,
    pub baffle_step_db: Option<Vec<Option<f64>>>,
    /// Complex rms volume velocities (m³/s, [re, im]) of the cone and of
    /// the port / radiator plus leakage, for superposing BEM transfers.
    pub ud: Vec<[f64; 2]>,
    pub up: Vec<[f64; 2]>,
    /// Complex RMS box pressure (Pa) and current (A), exp(+jωt).
    pub box_pressure_pa: Vec<[f64; 2]>,
    pub current_complex_a: Vec<[f64; 2]>,
    /// Circuit coefficients for coupled structural/acoustic analysis.
    pub coupling: Option<Coupling>,
    pub radiation: String,
    pub derived: Derived,
    pub driver_si: DriverSi,
    pub warnings: Vec<String>,
    pub notes: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Coupling {
    pub box_model: BoxModel,
    pub moving_mass_kg: f64,
    /// Electrical impedance including series resistance, at each sweep frequency.
    pub ze: Vec<[f64; 2]>,
}

pub fn spl_db(p: Complex64) -> f64 {
    20.0 * (p.norm().max(1e-30) / P_REF).log10()
}

pub fn geomspace(lo: f64, hi: f64, n: usize) -> Vec<f64> {
    let n = n.max(2);
    (0..n).map(|i| lo * (hi / lo).powf(i as f64 / (n - 1) as f64)).collect()
}

fn unwrap_deg(ph: &mut [f64]) {
    for i in 1..ph.len() {
        let mut d = ph[i] - ph[i - 1];
        while d > 180.0 {
            ph[i] -= 360.0;
            d -= 360.0;
        }
        while d < -180.0 {
            ph[i] += 360.0;
            d += 360.0;
        }
    }
}

/// Frequency (log-interpolated) where `y` first falls to `level` walking
/// down from index `from`.
fn crossing_below(freqs: &[f64], y: &[f64], from: usize, level: f64) -> Option<f64> {
    let mut i = from;
    while i > 0 {
        if y[i - 1] <= level && y[i] > level {
            let t = (y[i] - level) / (y[i] - y[i - 1]);
            return Some((freqs[i].ln() + t * (freqs[i - 1].ln() - freqs[i].ln())).exp());
        }
        i -= 1;
    }
    None
}

/// Solve a design over its sweep. `load` selects the front radiation model.
pub fn solve(design: &EnclosureDesign, load: Load) -> Result<LemResponse, String> {
    if let Err(e) = design.validate() {
        return Err(e.join("; "));
    }
    let radiation = match load {
        Load::Lumped => "lumped",
        Load::Piston2pi => "piston",
        Load::Tabulated(_) => "tabulated",
    }
    .to_string();
    let (net, notes) = Network::new(design, load)?;
    let s = &design.sim;
    let freqs = geomspace(s.f_lo, s.f_hi, s.n);
    let pts: Vec<Point> = freqs.iter().map(|&f| net.solve_at(f)).collect();
    let d = net.drv;
    let bx = &net.bx;
    let mut out = LemResponse { freqs: freqs.clone(), radiation, driver_si: d, notes, ..Default::default() };
    out.coupling = Some(Coupling {
        box_model: bx.clone(),
        moving_mass_kg: net.moving_mass(),
        ze: freqs.iter().map(|f| { let z = net.ze(2.0 * PI * f); [z.re, z.im] }).collect(),
    });
    let undelayed = |p: &Point| p.p * Complex64::from_polar(1.0, 2.0 * PI * p.freq / C * net.distance);
    for p in &pts {
        let w = 2.0 * PI * p.freq;
        out.spl.push(spl_db(p.p));
        out.spl_cone.push(spl_db(p.p_cone));
        out.spl_port.push(spl_db(p.p_port));
        out.phase_deg.push(undelayed(p).arg().to_degrees());
        // Group delay from a centred difference of the phase.
        let h = 1e-4;
        let (a, b) = (net.solve_at(p.freq * (1.0 - h)), net.solve_at(p.freq * (1.0 + h)));
        let dphi = (undelayed(&b) / undelayed(&a)).arg();
        out.group_delay_ms.push(-dphi / (2.0 * h * w) * 1e3);
        out.z_mag.push(p.z_in.norm());
        out.z_phase_deg.push(p.z_in.arg().to_degrees());
        out.excursion_mm.push(2f64.sqrt() * p.u.norm() / w * 1e3);
        out.current_a.push(p.i.norm());
        out.power_w.push(p.power);
        out.ud.push([p.ud.re, p.ud.im]);
        out.box_pressure_pa.push([p.pb.re, p.pb.im]);
        out.current_complex_a.push([p.i.re, p.i.im]);
        let q = p.up + p.ul;
        out.up.push([q.re, q.im]);
    }
    unwrap_deg(&mut out.phase_deg);
    if let Some(port) = bx.port {
        let v: Vec<f64> = pts.iter().map(|p| 2f64.sqrt() * p.up.norm() / port.sp).collect();
        if bx.box_type == BoxType::PassiveRadiator {
            out.pr_excursion_mm = Some(pts.iter().zip(&freqs).map(|(p, f)| 2f64.sqrt() * p.up.norm() / (2.0 * PI * f * port.sp) * 1e3).collect());
        } else {
            out.port_velocity_ms = Some(v);
        }
    }
    // Max SPL: excursion, thermal and passive-radiator excursion limits.
    let v_thermal = (d.pe * d.re).sqrt() * (d.re + net.rg) / d.re;
    let pr_xmax = design.box_.pr.xmax;
    for (k, &spl) in out.spl.iter().enumerate() {
        let mut lim = (f64::INFINITY, "thermal");
        if d.xmax > 0.0 && out.excursion_mm[k] > 0.0 {
            lim = (d.xmax * 1e3 / out.excursion_mm[k], "xmax");
        }
        if d.pe > 0.0 {
            let r = v_thermal / net.voltage;
            if r < lim.0 {
                lim = (r, "thermal");
            }
        }
        if let Some(x) = &out.pr_excursion_mm {
            if pr_xmax > 0.0 && x[k] > 0.0 && pr_xmax / x[k] < lim.0 {
                lim = (pr_xmax / x[k], "pr_xmax");
            }
        }
        out.max_spl.push(if lim.0.is_finite() { spl + 20.0 * lim.0.log10() } else { f64::NAN });
        out.max_spl_limit.push(lim.1.into());
    }
    if let Load::Tabulated(_) = &net.load {
        let bem: Vec<Option<f64>> = pts.iter().map(|p| p.p_bem.map(spl_db)).collect();
        out.baffle_step_db = Some(bem.iter().zip(&out.spl).map(|(b, s)| b.map(|b| b - s)).collect());
        out.spl_bem = Some(bem);
    }
    out.derived = derived(design, &net, &out);
    out.warnings = warnings(design, &net, &out);
    Ok(out)
}

fn derived(design: &EnclosureDesign, net: &Network, r: &LemResponse) -> Derived {
    let d = net.drv;
    let bx = &net.bx;
    let s = &design.sim;
    let space_db = if s.space == Space::Full { -20.0 * 2f64.log10() } else { 0.0 };
    let s1w = spl_1w(d.eta0);
    let v_drv = s.voltage * d.re / (d.re + net.rg);
    let sens = s1w + 10.0 * (v_drv * v_drv / d.re).log10() - 20.0 * s.distance.log10() + space_db;
    // Passband: 4–10× the highest system resonance, inside the sweep.
    let f_res = [Some(d.fs), bx.fc, bx.fb].into_iter().flatten().fold(0.0, f64::max);
    let (pb_lo, pb_hi) = ((4.0 * f_res).min(0.5 * s.f_hi), (10.0 * f_res).min(s.f_hi));
    let idx: Vec<usize> = (0..r.freqs.len()).filter(|&i| r.freqs[i] >= pb_lo && r.freqs[i] <= pb_hi).collect();
    let mean = |v: &[f64]| -> f64 {
        let vals: Vec<f64> = idx.iter().map(|&i| v[i]).filter(|x| x.is_finite()).collect();
        if vals.is_empty() { f64::NAN } else { vals.iter().sum::<f64>() / vals.len() as f64 }
    };
    let passband = mean(&r.spl);
    let from = idx.first().copied().unwrap_or(r.freqs.len() - 1);
    let res_idx = r.freqs.iter().position(|&f| f >= f_res).unwrap_or(0);
    let (z_min, z_min_freq) = (res_idx..r.freqs.len())
        .filter(|&i| bx.box_type != BoxType::Vented || r.freqs[i] > 1.5 * bx.fb.unwrap_or(0.0))
        .map(|i| (r.z_mag[i], r.freqs[i]))
        .fold((f64::INFINITY, 0.0), |a, b| if b.0 < a.0 { b } else { a });
    let hint = alignment_hint(design, net);
    Derived {
        fs: d.fs,
        qts: d.qts,
        qes: d.qes,
        qms: d.qms,
        vas: d.vas * 1e3,
        bl: d.bl,
        mms: d.mms * 1e3,
        mmd: d.mmd * 1e3,
        cms: d.cms * 1e3,
        rms: d.rms,
        ebp: d.ebp,
        vb_eff: bx.vb_eff * 1e3,
        alpha: bx.alpha,
        fc: bx.fc,
        qtc: bx.qtc,
        fb: bx.fb,
        fp: bx.fp,
        port_length: bx.port_length.map(|l| l * 1e3),
        sp: bx.port.map(|p| p.sp * 1e4),
        f3: crossing_below(&r.freqs, &r.spl, from, passband - 3.0),
        f6: crossing_below(&r.freqs, &r.spl, from, passband - 6.0),
        f10: crossing_below(&r.freqs, &r.spl, from, passband - 10.0),
        eta0_pct: d.eta0 * 100.0,
        sensitivity_1w_db: s1w,
        sensitivity_2v83_db: s1w + 10.0 * (8.0 / d.re).log10(),
        sensitivity_db: sens,
        spl_passband_db: passband,
        excursion_peak_mm: r.excursion_mm.iter().cloned().fold(0.0, f64::max),
        port_velocity_peak_ms: r.port_velocity_ms.as_ref().map(|v| v.iter().cloned().fold(0.0, f64::max)),
        z_min: if z_min.is_finite() { z_min } else { f64::NAN },
        z_min_freq,
        max_spl_passband_db: mean(&r.max_spl),
        alignment_hint: hint,
    }
}

fn alignment_hint(design: &EnclosureDesign, net: &Network) -> String {
    let d = net.drv;
    let bx = &net.bx;
    match design.box_.box_type {
        BoxType::InfiniteBaffle => format!("Infinite baffle: Qts {:.2} sets the roll-off (0.5–0.7 suits IB)", d.qts),
        BoxType::Closed => {
            let q = bx.qtc.unwrap_or(0.0);
            let kind = if q < 0.55 {
                "overdamped (best transients, early roll-off)"
            } else if q < 0.66 {
                "Bessel-like (smooth, well damped)"
            } else if q < 0.76 {
                "Butterworth (maximally flat)"
            } else if q < 1.0 {
                "Chebyshev-like (slight bump, more bass)"
            } else {
                "underdamped (boomy peak)"
            };
            // Vb for Qtc = 0.707.
            let vb_bw = if d.qts < 0.707 { d.vas / ((0.707 / d.qts).powi(2) - 1.0) * 1e3 } else { f64::NAN };
            let tip = if vb_bw.is_finite() { format!("; Qtc 0.707 needs ≈ {vb_bw:.1} L") } else { "; Qts ≥ 0.707: no closed box gives Butterworth".into() };
            format!("Qtc {q:.2}: {kind}{tip}")
        }
        BoxType::Vented | BoxType::PassiveRadiator => {
            let h = bx.fb.unwrap_or(0.0) / d.fs;
            // Keele's approximations for a flat vented alignment.
            let vb_k = 15.0 * d.vas * 1e3 * d.qts.powf(2.87);
            let fb_k = 0.42 * d.fs * d.qts.powf(-0.9);
            let mut s = format!("α {:.2}, h = Fb/Fs {h:.2}; a flat vented alignment for Qts {:.2} is around Vb ≈ {vb_k:.0} L, Fb ≈ {fb_k:.0} Hz (Keele)", bx.alpha, d.qts);
            if d.qts > 0.5 {
                s.push_str(" (Qts > 0.5 is high for a vented box: expect a peaky response)");
            }
            s
        }
    }
}

fn warnings(design: &EnclosureDesign, net: &Network, r: &LemResponse) -> Vec<String> {
    let mut w = Vec::new();
    let d = net.drv;
    let s = &design.sim;
    let fmax = |v: &[f64]| v.iter().cloned().zip(r.freqs.iter().cloned()).fold((0.0f64, 0.0f64), |a, b| if b.0 > a.0 { b } else { a });
    let (x, fx) = fmax(&r.excursion_mm);
    if d.xmax > 0.0 && x > d.xmax * 1e3 {
        w.push(format!("cone excursion {x:.1} mm at {fx:.0} Hz exceeds Xmax {:.1} mm at {:.2} V", d.xmax * 1e3, s.voltage));
    }
    if let Some(v) = &r.port_velocity_ms {
        let (vm, fv) = fmax(v);
        if vm > 17.0 {
            w.push(format!("port air velocity {vm:.1} m/s at {fv:.0} Hz: audible chuffing likely (> 17 m/s); use a larger port"));
        } else if vm > 10.0 {
            w.push(format!("port air velocity {vm:.1} m/s at {fv:.0} Hz: above 10 m/s, flare the port ends"));
        }
    }
    if let Some(xp) = &r.pr_excursion_mm {
        let (xm, fp) = fmax(xp);
        let lim = design.box_.pr.xmax;
        if lim > 0.0 && xm > lim {
            w.push(format!("passive radiator excursion {xm:.1} mm at {fp:.0} Hz exceeds its {lim:.1} mm limit"));
        }
    }
    let p_max = r.power_w.iter().cloned().fold(0.0, f64::max);
    if d.pe > 0.0 && p_max > d.pe {
        w.push(format!("input power {p_max:.0} W exceeds Pe {:.0} W", d.pe));
    }
    if design.box_.box_type == BoxType::Vented && net.bx.fb.map(|fb| fb < 0.5 * d.fs).unwrap_or(false) {
        w.push("Fb is far below Fs: weak port output, large excursion just above Fb".into());
    }
    w
}
