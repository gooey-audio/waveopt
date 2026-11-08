//! Nonlinearity proxy: generic large-signal driver curves and the port's
//! nonlinear orifice loss (enclosure search M5).
//!
//! **Driver.** Each slot's Bl, Kms and Le follow the generic Klippel-style
//! curves of [`DriverNonlinear`], scaled to Xmax (ξ = x/Xmax), see
//! [`Curves`]. A single tone is integrated with classical RK4 on the lumped
//! network of [`crate::circuit`] (lumped radiation load, Mms), with the
//! state `[x_k, v_k, i_k]` per slot, the Butterworth states of any
//! low-pass, the box compliance pressure and the port volume velocity (and
//! the passive radiator's volume displacement). The equations, with `s_k`
//! the polarity and `y_k` the slot's (filtered) drive voltage:
//!
//! - `(Le_k(x) + Ls_k)·di_k/dt = y_k − (Re_k + Rs_k)·i_k − s_k·Bl_k(x)·v_k − i_k·dLe_k/dx·v_k`
//! - `Mms_k·dv_k/dt = s_k·Bl_k(x)·i_k + ½·i_k²·dLe_k/dx − Rms_k·v_k − Kms_k(x)·x_k + Sd_k·p_b`
//! - box: `Cab·dp_c/dt = q_c`, `p_b = Rab·q_c + p_c`, `q_c + p_b/Ral = −(Σ Sd_k v_k + U_p)`
//! - port: `Map·dU_p/dt = p_b − Rap·U_p − (3π/8)·k_e·ρ·|v_p|·v_p` with
//!   `v_p = U_p/S_p`; a passive radiator adds `− X_p/Cap` instead of the
//!   orifice term
//! - parallel wiring: `V = e − Rg·Σ i_k`; series: one loop current.
//!
//! The `i·dLe/dx·v` back-EMF and the `½i²dLe/dx` reluctance force are the
//! two halves of the magnetic energy `½Le(x)i²`, so the model conserves
//! energy. The state starts at the linear steady state (the frequency-
//! domain solution of the same network), so a linear driver has no start-up
//! transient; 20 periods settle and 4 are analysed.
//!
//! **Stiffness.** The electrical eigenvalue is about `−(Re + Rs + N·Rg)/Le`
//! and a low-pass adds poles at `|p| = 2π·fc`. RK4 is stable for
//! `|λ·dt| < 2.785`, so `dt = min(1/(200 f), τ_e/2, 1/(2·2π·fc_max))`, where
//! `τ_e` is the smallest electrical time constant (with the smallest
//! `Le(x)` over `|ξ| ≤ 2`) of the branches that keep `i_k` in the state. A
//! branch whose time constant at rest (with Le0) is under 20 µs (including
//! `Le = 0`) drops `i_k` and uses the quasi-static current
//! `(y_k − s_k·Bl_k(x)·v_k)/(Re_k + Rs_k)`, solved with `V = e − Rg·Σ i` at
//! each stage. Deciding on Le0 keeps the Le curve from switching a coil to
//! the quasi-static model; validation keeps `|le_xmax_asym| ≤ 0.4`, so
//! `Le_min ≥ 0.2·Le0` and the step stays bounded.
//!
//! **Output.** The DFT of the radiated volume velocity `Σ Sd_k v_k + U_p +
//! U_leak` over the analysed periods gives the harmonics; far-field pressure
//! scales with frequency, so harmonic n is weighted by n. Compression is the
//! fundamental against the linear network at the same drive.
//!
//! **Port.** Ingard & Ising's nonlinear orifice resistance
//! `Rap,nl = Rap + k_e·ρ·|v_p,peak|/S_p` is solved for the peak port velocity
//! by bisection at each frequency, giving `port_compression_db` and the
//! updated velocity. The instantaneous `(3π/8)·k_e·ρ|v|v` term in the RK4 has
//! that resistance as its describing function. Strouhal `St = d/(2π·x_port)`
//! with `x_port` the peak air displacement; `St < 0.3` is a chuffing risk
//! (Roozen 1998, Vanderkooy 1998, Salvatti/Devantier/Button 2002).
//!
//! This is a **proxy**: the curve shapes are generic, the semi-inductance and
//! any BEM radiation load are left out, and there is no thermal compression
//! and no port turbulence noise.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{BoxType, DriverFilter, DriverNonlinear, EnclosureDesign, PortFlare, Wiring, MAX_DRIVERS};
use num_complex::Complex64;
use serde::{Deserialize, Serialize};

use crate::circuit::{Network, Point};
use crate::load::Load;
use crate::sweep::{geomspace, spl_db};
use crate::ts::DriverSi;
use crate::RHO;

/// Electrical time constant at rest, `(Le0 + Ls)/(Re + Rs + N·Rg)`, below
/// which a branch's current is quasi-static (ωτ ≤ 0.025 at 200 Hz).
pub const TAU_QUASI_STATIC: f64 = 20e-6;
/// Periods integrated before the analysis window, and analysed.
pub const SETTLE_PERIODS: usize = 20;
pub const ANALYSE_PERIODS: usize = 4;
/// Least steps per period.
pub const MIN_STEPS_PER_PERIOD: usize = 200;
/// Highest harmonic in THD.
pub const MAX_HARMONIC: usize = 10;
/// Strouhal number below which the port is a chuffing risk.
pub const STROUHAL_CHUFF: f64 = 0.3;
/// Default number of analysis frequencies, and the default top frequency.
pub const DEFAULT_N_FREQS: usize = 8;
pub const DEFAULT_F_HI: f64 = 200.0;
/// Limits on user frequencies.
pub const MAX_FREQS: usize = 32;
pub const FREQ_RANGE: (f64, f64) = (5.0, 1000.0);
/// Radiated fundamental below this fraction of the in-phase sum of the
/// sources (−40 dB) counts as cancelled.
pub const CANCEL_RATIO: f64 = 0.01;
/// Label carried by every result.
pub const LABEL: &str = "nonlinearity proxy";

/// Options of the nonlinear analysis.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct NonlinearOptions {
    /// Source voltage (V rms); the design's `sim.voltage` when unset.
    pub drive_v: Option<f64>,
    /// Analysis frequencies (Hz); 8 log-spaced from 0.7·f_res to 200 Hz
    /// when unset.
    pub freqs: Option<Vec<f64>>,
}

/// Nonlinear analysis at a list of frequencies (catalogue units).
/// Per-frequency values are `null` where the integration diverged.
#[derive(Debug, Clone, Default, Serialize)]
pub struct NonlinearResponse {
    /// Always "nonlinearity proxy".
    pub label: String,
    /// Source voltage (V rms).
    pub drive_v: f64,
    pub freqs: Vec<f64>,
    /// Second and third harmonic and THD (harmonics 2–10) of the radiated
    /// pressure, % of the fundamental.
    pub h2_pct: Vec<Option<f64>>,
    pub h3_pct: Vec<Option<f64>>,
    pub thd_pct: Vec<Option<f64>>,
    /// Loss of the fundamental against the linear model (dB, positive =
    /// quieter).
    pub compression_db: Vec<Option<f64>>,
    /// SPL of the fundamental and of the linear model (lumped monopole,
    /// the design's distance and space).
    pub spl_db: Vec<Option<f64>>,
    pub spl_linear_db: Vec<f64>,
    /// Peak cone excursion (mm, largest over the drivers) and the DC offset
    /// of the slot with the largest one (mm, signed, + outwards).
    pub excursion_mm: Vec<Option<f64>>,
    pub dc_offset_mm: Vec<Option<f64>>,
    /// Vented boxes: the port's loss coefficient k_e (with any flare),
    /// diameter (hydraulic for slots, mm), linear and updated peak air
    /// velocity (m/s), compression of the total output from the orifice
    /// loss alone (dB), Strouhal number and chuffing risk (St < 0.3).
    pub port_k_e: Option<f64>,
    pub port_diameter_mm: Option<f64>,
    pub port_velocity_linear_ms: Option<Vec<f64>>,
    pub port_velocity_ms: Option<Vec<f64>>,
    pub port_compression_db: Option<Vec<f64>>,
    pub strouhal: Option<Vec<Option<f64>>>,
    pub chuffing_risk: Option<Vec<bool>>,
    /// The curves used for each slot (the generic defaults where the
    /// driver has none).
    pub curves: Vec<DriverNonlinear>,
    /// Per slot: true when `i_k` is quasi-static (τ at Le0 under 20 µs).
    pub quasi_static: Vec<bool>,
    /// RK4 steps and step (µs) at each frequency.
    pub steps: Vec<usize>,
    pub dt_us: Vec<f64>,
    pub notes: Vec<String>,
}

/// Large-signal curves of one driver in SI units (x in m).
#[derive(Debug, Clone, Copy)]
pub struct Curves {
    pub bl0: f64,
    pub kms0: f64,
    pub le0: f64,
    /// Xmax (m); 0 makes every curve flat.
    pub xmax: f64,
    /// Bl: `1 − a1ξ − a2ξ²`.
    pub a1: f64,
    pub a2: f64,
    /// Kms: `1 + β(ξ² + ξ⁴)/2`.
    pub beta: f64,
    /// Le: `1 − c1ξ`.
    pub c1: f64,
}

/// ξ range over which Bl and Le follow their polynomials; beyond it they
/// are held (Kms keeps stiffening).
pub const XI_HOLD: f64 = 2.0;

impl Curves {
    pub fn new(d: &DriverSi, nl: &DriverNonlinear) -> Self {
        Self {
            bl0: d.bl,
            kms0: 1.0 / d.cms,
            le0: d.le,
            xmax: d.xmax,
            a1: nl.bl_asym,
            a2: 1.0 - nl.bl_xmax_ratio,
            beta: 1.0 / nl.cms_xmax_ratio - 1.0,
            c1: nl.le_xmax_asym,
        }
    }

    pub fn xi(&self, x: f64) -> f64 {
        if self.xmax > 0.0 {
            x / self.xmax
        } else {
            0.0
        }
    }

    /// Bl(x) (T·m), held beyond |ξ| = 2 and floored at 0.
    pub fn bl(&self, x: f64) -> f64 {
        let xi = self.xi(x).clamp(-XI_HOLD, XI_HOLD);
        (self.bl0 * (1.0 - self.a1 * xi - self.a2 * xi * xi)).max(0.0)
    }

    /// Kms(x) (N/m); the restoring force is `Kms(x)·x`.
    pub fn kms(&self, x: f64) -> f64 {
        let xi2 = self.xi(x).powi(2);
        self.kms0 * (1.0 + 0.5 * self.beta * (xi2 + xi2 * xi2))
    }

    /// Le(x) (H) and dLe/dx (H/m), held beyond |ξ| = 2 and floored at 0.
    pub fn le(&self, x: f64) -> (f64, f64) {
        let xi = self.xi(x);
        let held = xi.abs() > XI_HOLD;
        let le = self.le0 * (1.0 - self.c1 * xi.clamp(-XI_HOLD, XI_HOLD));
        if le <= 0.0 {
            (0.0, 0.0)
        } else if held || self.xmax <= 0.0 {
            (le, 0.0)
        } else {
            (le, -self.le0 * self.c1 / self.xmax)
        }
    }

    /// Smallest Le(x) over |ξ| ≤ 2 (H).
    pub fn le_min(&self) -> f64 {
        if self.xmax > 0.0 {
            (self.le0 * (1.0 - XI_HOLD * self.c1.abs())).max(0.0)
        } else {
            self.le0
        }
    }
}

/// Strouhal number of a port: `d/(2π·x)` with `x = v_peak/(2πf)` the peak
/// air displacement, i.e. `d·f/v_peak` (`None` without flow).
pub fn strouhal(d_m: f64, freq: f64, v_peak: f64) -> Option<f64> {
    (v_peak > 0.0 && v_peak.is_finite()).then(|| d_m * freq / v_peak)
}

/// One Butterworth section: first order `y' = ωc(u − y)` or second order
/// `y'' + (ωc/Q)y' + ωc²y = ωc²u`.
#[derive(Debug, Clone, Copy)]
enum Section {
    First { wc: f64 },
    Second { wc: f64, q: f64 },
}

impl Section {
    fn states(&self) -> usize {
        match self {
            Section::First { .. } => 1,
            Section::Second { .. } => 2,
        }
    }
}

/// Sections of an order-n Butterworth low-pass at `fc`, whose product is
/// [`crate::circuit::butterworth_lowpass`].
fn butterworth_sections(fc: f64, order: u32) -> Vec<Section> {
    let wc = 2.0 * PI * fc;
    let n = order as f64;
    let mut out = Vec::new();
    // Poles e^{jθ_k}, θ_k = π(2k + n − 1)/(2n); pair k with n + 1 − k.
    for k in 1..=order / 2 {
        let th = PI * (2.0 * k as f64 + n - 1.0) / (2.0 * n);
        out.push(Section::Second { wc, q: -1.0 / (2.0 * th.cos()) });
    }
    if order % 2 == 1 {
        out.push(Section::First { wc });
    }
    out
}

#[derive(Debug, Clone)]
struct SlotSim {
    c: Curves,
    sign: f64,
    mms: f64,
    rms: f64,
    sd: f64,
    /// Branch resistance Re + Rs and series inductance Ls.
    r: f64,
    ls: f64,
    ix: usize,
    iv: usize,
    /// Current state (parallel wiring, dynamic branch).
    ii: Option<usize>,
    /// Low-pass sections, their first state and the state holding the
    /// output (the last section's `y`).
    filt: Vec<Section>,
    if0: usize,
    iy: Option<usize>,
    /// A low-pass whose output is exact (`H·e` without source resistance),
    /// so it needs no states.
    exact_lp: bool,
}

/// The time-domain model of one design at one drive.
#[derive(Debug, Clone)]
struct Model {
    slots: Vec<SlotSim>,
    series: bool,
    /// Series-wiring loop current state.
    i_loop: Option<usize>,
    rg: f64,
    /// Box: None for an infinite baffle; (Rab, Cab, 1/Ral).
    bx: Option<(f64, f64, f64)>,
    ipc: usize,
    /// Port: (Map, Rap, nonlinear coefficient (3π/8)k_eρ/S_p², S_p, Cap) and its states.
    port: Option<PortSim>,
    n_states: usize,
    /// Peak source voltage (V).
    e_peak: f64,
    /// Smallest dt bound other than the frequency (s).
    dt_bound: f64,
}

#[derive(Debug, Clone, Copy)]
struct PortSim {
    map: f64,
    rap: f64,
    /// Orifice coefficient (3π/8)·k_e·ρ (kg/m³).
    knl: f64,
    sp: f64,
    cap: Option<f64>,
    iu: usize,
    ix: Option<usize>,
}

impl Model {
    /// Time derivative `ds` of the state `s` at time `t`; returns the
    /// radiated volume velocity. `hs[k]` is slot k's low-pass transfer at
    /// `w` when its output is exact (no source resistance, no filter states).
    fn deriv(&self, w: f64, hs: &[Option<Complex64>], t: f64, s: &[f64], ds: &mut [f64]) -> f64 {
        let (sn, cs) = (w * t).sin_cos();
        let e = self.e_peak * cs;
        let n = self.slots.len();
        // Curves at the current excursion, once per evaluation.
        let mut bl = [0.0f64; MAX_DRIVERS];
        let mut le = [(0.0f64, 0.0f64); MAX_DRIVERS];
        let mut emf = [0.0f64; MAX_DRIVERS];
        let mut ud = 0.0;
        for (j, k) in self.slots.iter().enumerate() {
            let (x, v) = (s[k.ix], s[k.iv]);
            bl[j] = k.c.bl(x);
            le[j] = k.c.le(x);
            emf[j] = k.sign * bl[j] * v;
            ud += k.sd * v;
        }
        // Box pressure from the inflow Q = −(Σ Sd v + U_p).
        let up = self.port.map(|p| s[p.iu]).unwrap_or(0.0);
        let q = -(ud + up);
        let (pb, ul) = match self.bx {
            Some((rab, cab, gl)) => {
                let pb = (rab * q + s[self.ipc]) / (1.0 + rab * gl);
                let ul = pb * gl;
                ds[self.ipc] = (q - ul) / cab;
                (pb, ul)
            }
            None => (0.0, 0.0),
        };
        if let Some(p) = self.port {
            let mut f = pb - p.rap * up;
            match (p.cap, p.ix) {
                (Some(cap), Some(ix)) => {
                    f -= s[ix] / cap;
                    ds[ix] = up;
                }
                _ => {
                    let v = up / p.sp;
                    f -= p.knl * v.abs() * v;
                }
            }
            ds[p.iu] = f / p.map;
        }
        // Electrical side: drive y_k of each branch and its current.
        let exact = |j: usize| hs[j].map(|h| self.e_peak * (h.re * cs - h.im * sn));
        let mut cur = [0.0f64; MAX_DRIVERS];
        let v_node;
        if self.series {
            let r: f64 = self.rg + self.slots.iter().map(|k| k.r).sum::<f64>();
            let emf_sum: f64 = emf[..n].iter().sum();
            let i = match self.i_loop {
                Some(ii) => {
                    let i = s[ii];
                    let mut l = 0.0;
                    let mut f = e - r * i - emf_sum;
                    for (j, k) in self.slots.iter().enumerate() {
                        l += le[j].0 + k.ls;
                        f -= i * le[j].1 * s[k.iv];
                    }
                    ds[ii] = f / l;
                    i
                }
                None => (e - emf_sum) / r,
            };
            cur[..n].fill(i);
            v_node = e - self.rg * i;
        } else {
            // V = e − Rg Σ i, with quasi-static branches solved together.
            let y_of = |j: usize, k: &SlotSim| exact(j).or_else(|| k.iy.map(|m| s[m]));
            let mut a = 1.0;
            let mut b = e;
            if self.rg > 0.0 {
                for (j, k) in self.slots.iter().enumerate() {
                    match (k.ii, y_of(j, k)) {
                        (Some(ii), _) => b -= self.rg * s[ii],
                        (None, Some(y)) => b -= self.rg * (y - emf[j]) / k.r,
                        (None, None) => {
                            a += self.rg / k.r;
                            b += self.rg * emf[j] / k.r;
                        }
                    }
                }
            }
            v_node = b / a;
            for (j, k) in self.slots.iter().enumerate() {
                let y = y_of(j, k).unwrap_or(v_node);
                cur[j] = match k.ii {
                    Some(ii) => {
                        let i = s[ii];
                        ds[ii] = (y - k.r * i - emf[j] - i * le[j].1 * s[k.iv]) / (le[j].0 + k.ls);
                        i
                    }
                    None => (y - emf[j]) / k.r,
                };
            }
        }
        // Mechanics and filter states.
        for (j, k) in self.slots.iter().enumerate() {
            let (x, v, i) = (s[k.ix], s[k.iv], cur[j]);
            ds[k.ix] = v;
            ds[k.iv] = (k.sign * bl[j] * i + 0.5 * i * i * le[j].1 - k.rms * v - k.c.kms(x) * x + k.sd * pb) / k.mms;
            let mut u = v_node;
            let mut m = k.if0;
            for sec in &k.filt {
                match *sec {
                    Section::First { wc } => {
                        ds[m] = wc * (u - s[m]);
                        u = s[m];
                        m += 1;
                    }
                    Section::Second { wc, q } => {
                        ds[m] = s[m + 1];
                        ds[m + 1] = wc * wc * (u - s[m]) - wc / q * s[m + 1];
                        u = s[m];
                        m += 2;
                    }
                }
            }
        }
        ud + up + ul
    }

    /// Initial state from a linear phasor solution `pt` at `w` (e = E·cos ωt).
    fn init(&self, net: &Network, pt: &Point, w: f64) -> Vec<f64> {
        let r2 = 2f64.sqrt();
        let jw = Complex64::new(0.0, w);
        let mut s = vec![0.0; self.n_states];
        let v_node = Complex64::new(net.voltage, 0.0) - net.rg * pt.i;
        for (k, sp) in self.slots.iter().zip(&pt.slots) {
            s[k.ix] = (r2 * sp.u / jw).re;
            s[k.iv] = (r2 * sp.u).re;
            if let Some(ii) = k.ii {
                s[ii] = (r2 * sp.i).re;
            }
            let mut u = v_node;
            let mut j = k.if0;
            for sec in &k.filt {
                match *sec {
                    Section::First { wc } => {
                        let y = u / (1.0 + jw / wc);
                        s[j] = (r2 * y).re;
                        u = y;
                        j += 1;
                    }
                    Section::Second { wc, q } => {
                        let y = u * wc * wc / (wc * wc - w * w + jw * wc / q);
                        s[j] = (r2 * y).re;
                        s[j + 1] = (r2 * jw * y).re;
                        u = y;
                        j += 2;
                    }
                }
            }
        }
        if let Some(ii) = self.i_loop {
            s[ii] = (r2 * pt.i).re;
        }
        if let Some((rab, _, gl)) = self.bx {
            // q_c = Q − p_b/Ral and p_c = p_b − Rab·q_c.
            let qc = -(pt.ud + pt.up) - pt.pb * gl;
            s[self.ipc] = (r2 * (pt.pb - rab * qc)).re;
        }
        if let Some(p) = self.port {
            s[p.iu] = (r2 * pt.up).re;
            if let Some(ix) = p.ix {
                s[ix] = (r2 * pt.up / jw).re;
            }
        }
        s
    }
}

/// Result at one frequency.
#[derive(Debug, Clone, Copy, Default)]
struct Tone {
    h2: f64,
    h3: f64,
    thd: f64,
    /// Peak fundamental of the radiated volume velocity (m³/s).
    q1: f64,
    x_peak: f64,
    x_dc: f64,
    x_ratio: f64,
    steps: usize,
    dt: f64,
    ok: bool,
}

fn run_tone(m: &Model, net: &Network, pt: &Point, f: f64) -> Tone {
    let w = 2.0 * PI * f;
    let dt_max = (1.0 / (MIN_STEPS_PER_PERIOD as f64 * f)).min(m.dt_bound);
    // Whole steps per period (the factor keeps 200.000…01 from becoming 201).
    let spp = ((1.0 / (f * dt_max) * (1.0 - 1e-12)).ceil() as usize).max(MIN_STEPS_PER_PERIOD);
    let dt = 1.0 / (f * spp as f64);
    let n_settle = SETTLE_PERIODS * spp;
    let n_an = ANALYSE_PERIODS * spp;
    let ns = m.n_states;
    let mut s = m.init(net, pt, w);
    let hs: Vec<Option<Complex64>> = m.slots.iter().zip(&net.slots).map(|(k, sl)| k.exact_lp.then(|| sl.transfer(w))).collect();
    let (mut k1, mut k2, mut k3, mut k4, mut tmp) = (vec![0.0; ns], vec![0.0; ns], vec![0.0; ns], vec![0.0; ns], vec![0.0; ns]);
    let nh = MAX_HARMONIC + 1;
    let mut acc = vec![Complex64::new(0.0, 0.0); nh];
    let n_slots = m.slots.len();
    let mut x_peak = vec![0.0f64; n_slots];
    let mut x_sum = vec![0.0f64; n_slots];
    // Rotating phasors for the DFT: e^{−j n ω t_m} for n = 0..10.
    let step_rot: Vec<Complex64> = (0..nh).map(|n| Complex64::from_polar(1.0, -(n as f64) * 2.0 * PI / spp as f64)).collect();
    let mut rot = vec![Complex64::new(1.0, 0.0); nh];
    let x_lim: f64 = m.slots.iter().map(|k| if k.c.xmax > 0.0 { 50.0 * k.c.xmax } else { 1.0 }).fold(f64::INFINITY, f64::min).min(1.0);
    let mut t = 0.0;
    for step in 0..(n_settle + n_an) {
        let an = step >= n_settle;
        let q_out = m.deriv(w, &hs, t, &s, &mut k1);
        if an {
            // Sample at the start of the step: the window is m = 0..n_an−1.
            for n in 0..nh {
                acc[n] += q_out * rot[n];
                rot[n] *= step_rot[n];
            }
            for (j, k) in m.slots.iter().enumerate() {
                x_peak[j] = x_peak[j].max(s[k.ix].abs());
                x_sum[j] += s[k.ix];
            }
        }
        for j in 0..ns {
            tmp[j] = s[j] + 0.5 * dt * k1[j];
        }
        m.deriv(w, &hs, t + 0.5 * dt, &tmp, &mut k2);
        for j in 0..ns {
            tmp[j] = s[j] + 0.5 * dt * k2[j];
        }
        m.deriv(w, &hs, t + 0.5 * dt, &tmp, &mut k3);
        for j in 0..ns {
            tmp[j] = s[j] + dt * k3[j];
        }
        m.deriv(w, &hs, t + dt, &tmp, &mut k4);
        for j in 0..ns {
            s[j] += dt / 6.0 * (k1[j] + 2.0 * k2[j] + 2.0 * k3[j] + k4[j]);
        }
        // Integer step count keeps the phase exact over many periods.
        t = (step + 1) as f64 * dt;
        if step % 64 == 63 && (!s.iter().all(|v| v.is_finite()) || m.slots.iter().any(|k| s[k.ix].abs() > x_lim)) {
            return Tone { steps: step + 1, dt, ok: false, ..Tone::default() };
        }
    }
    if !s.iter().all(|v| v.is_finite()) {
        return Tone { steps: n_settle + n_an, dt, ok: false, ..Tone::default() };
    }
    let amp: Vec<f64> = acc.iter().map(|a| 2.0 * a.norm() / n_an as f64).collect();
    let q1 = amp[1];
    let h = |n: usize| n as f64 * amp[n] / q1 * 100.0;
    let thd = (2..nh).map(|n| h(n).powi(2)).sum::<f64>().sqrt();
    let (mut x_dc, mut x_ratio, mut xp) = (0.0f64, 0.0f64, 0.0f64);
    for (j, k) in m.slots.iter().enumerate() {
        let dc = x_sum[j] / n_an as f64;
        if dc.abs() > x_dc.abs() {
            x_dc = dc;
        }
        xp = xp.max(x_peak[j]);
        if k.c.xmax > 0.0 {
            x_ratio = x_ratio.max(x_peak[j] / k.c.xmax);
        }
    }
    Tone { h2: h(2), h3: h(3), thd, q1, x_peak: xp, x_dc, x_ratio, steps: n_settle + n_an, dt, ok: q1.is_finite() && q1 > 0.0 }
}

/// Default analysis frequencies: 8 log-spaced from 0.7·f_res to 200 Hz
/// (to 2 × 0.7·f_res when f_res is high), f_res = max(Fs_k, Fc, Fb),
/// inside [`FREQ_RANGE`].
pub fn default_freqs(net: &Network) -> Vec<f64> {
    let f_res = net.slots.iter().map(|s| Some(s.drv.fs)).chain([net.bx.fc, net.bx.fb]).flatten().fold(0.0, f64::max);
    let lo = (0.7 * f_res).clamp(FREQ_RANGE.0, 0.5 * FREQ_RANGE.1);
    geomspace(lo, DEFAULT_F_HI.max(2.0 * lo).min(FREQ_RANGE.1), DEFAULT_N_FREQS)
}

fn check_options(o: &NonlinearOptions) -> Result<(), String> {
    if let Some(v) = o.drive_v {
        if !(v.is_finite() && v > 0.0 && v <= 1000.0) {
            return Err("nonlinear drive must be within (0, 1000] V".into());
        }
    }
    if let Some(f) = &o.freqs {
        if f.is_empty() || f.len() > MAX_FREQS {
            return Err(format!("nonlinear freqs needs 1 to {MAX_FREQS} frequencies"));
        }
        if f.iter().any(|&x| !(x.is_finite() && (FREQ_RANGE.0..=FREQ_RANGE.1).contains(&x))) {
            return Err(format!("nonlinear freqs must be within {}..{} Hz", FREQ_RANGE.0, FREQ_RANGE.1));
        }
    }
    Ok(())
}

/// Run the nonlinearity proxy for a design.
pub fn analyze(design: &EnclosureDesign, opts: &NonlinearOptions) -> Result<NonlinearResponse, String> {
    if let Err(e) = design.validate() {
        return Err(e.join("; "));
    }
    check_options(opts)?;
    let drive = opts.drive_v.unwrap_or(design.sim.voltage);
    let (mut net, _) = Network::new(design, Load::Lumped)?;
    net.voltage = drive;
    let mut notes = Vec::new();
    // `net` is the linear model (`spl_linear_db`). The semi-inductance
    // K(jω)ⁿ has no lumped ODE, so the time model and its linear reference
    // `net_ref` (start state, compression, port loss) leave it out.
    if net.slots.iter().any(|s| s.drv.semi_k > 0.0) {
        notes.push("the semi-inductance is left out of the nonlinearity proxy".into());
    }
    let mut net_ref = net.clone();
    for s in net_ref.slots.iter_mut() {
        s.drv.semi_k = 0.0;
    }
    net_ref.drv.semi_k = 0.0;
    let n = net.slots.len();
    let multi = n > 1;
    let who = |k: usize| if multi { format!("drivers.{k}: ") } else { String::new() };
    let curves_used: Vec<DriverNonlinear> = design.drivers.iter().map(|s| s.driver.nonlinear.unwrap_or_default()).collect();

    // State layout and the step bound.
    let series = design.wiring == Wiring::Series;
    let mut idx = 0usize;
    let mut take = |k: usize| {
        let i = idx;
        idx += k;
        i
    };
    let mut slots = Vec::with_capacity(n);
    let mut quasi = vec![false; n];
    let mut tau_e = f64::INFINITY;
    let mut wf_max = 0.0f64;
    for (k, sl) in net.slots.iter().enumerate() {
        let c = Curves::new(&sl.drv, &curves_used[k]);
        if sl.drv.xmax <= 0.0 && curves_used[k] != DriverNonlinear::LINEAR {
            notes.push(format!("{}no Xmax: the large-signal curves are flat", who(k)));
        }
        let (r, ls) = match sl.filter {
            DriverFilter::SeriesInductor { l_mh, r_ohm } => (sl.drv.re + r_ohm, l_mh * 1e-3),
            _ => (sl.drv.re, 0.0),
        };
        // With Rg = 0 the low-pass input is the source itself, so its
        // output is exactly H·e; otherwise its states are integrated and
        // its poles bound the step.
        let (filt, exact_lp) = match sl.filter {
            DriverFilter::Lowpass { fc, order } if net.rg > 0.0 => {
                wf_max = wf_max.max(2.0 * PI * fc);
                (butterworth_sections(fc, order), false)
            }
            DriverFilter::Lowpass { .. } => (Vec::new(), true),
            _ => (Vec::new(), false),
        };
        let ix = take(1);
        let iv = take(1);
        let mut ii = None;
        if !series {
            // Quasi-static from Le0, so the Le curve never decides it; the
            // step from Le_min (≥ 0.2·Le0, see `LE_XMAX_ASYM_MAX`).
            let g = r + n as f64 * net.rg;
            if (c.le0 + ls) / g >= TAU_QUASI_STATIC {
                ii = Some(take(1));
                tau_e = tau_e.min((c.le_min() + ls) / g);
            } else {
                quasi[k] = true;
            }
        }
        let n_f: usize = filt.iter().map(|s| s.states()).sum();
        let if0 = take(n_f);
        let iy = filt.last().map(|l| if0 + n_f - l.states());
        slots.push(SlotSim { c, sign: sl.sign, mms: net.moving_mass_of(k), rms: sl.drv.rms, sd: sl.drv.sd, r, ls, ix, iv, ii, filt, if0, iy, exact_lp });
    }
    let mut i_loop = None;
    if series {
        let g = net.rg + slots.iter().map(|s| s.r).sum::<f64>();
        if slots.iter().map(|s| s.c.le0 + s.ls).sum::<f64>() / g >= TAU_QUASI_STATIC {
            i_loop = Some(take(1));
            tau_e = slots.iter().map(|s| s.c.le_min() + s.ls).sum::<f64>() / g;
        } else {
            quasi = vec![true; n];
        }
    }
    // A quasi-static branch has no coil inductance; its reference drops it
    // too, so that compression is the nonlinearity alone.
    for (k, q) in quasi.iter().enumerate() {
        if *q {
            notes.push(format!("{}electrical time constant (at Le0) under {:.0} µs: the coil current is quasi-static (Le left out)", who(k), TAU_QUASI_STATIC * 1e6));
            net_ref.slots[k].drv.le = 0.0;
        }
    }
    net_ref.drv = net_ref.slots[0].drv;
    let bx = (net.bx.box_type != BoxType::InfiniteBaffle).then(|| (net.bx.rab, net.bx.cab, net.bx.ral.map(|r| 1.0 / r).unwrap_or(0.0)));
    let ipc = if bx.is_some() { take(1) } else { usize::MAX };
    let b = &design.box_;
    let vented = net.bx.box_type == BoxType::Vented;
    let k_e = vented.then(|| b.port.ends.loss_coefficient() * if b.port.flare == PortFlare::Radiused { 0.5 } else { 1.0 });
    let port = net.bx.port.filter(|_| net.bx.box_type != BoxType::InfiniteBaffle).map(|p| {
        let iu = take(1);
        let ix = p.cap.map(|_| take(1));
        PortSim { map: p.map, rap: p.rap, knl: 3.0 * PI / 8.0 * k_e.unwrap_or(0.0) * RHO, sp: p.sp, cap: p.cap, iu, ix }
    });
    let mut dt_bound = f64::INFINITY;
    if tau_e.is_finite() {
        dt_bound = dt_bound.min(0.5 * tau_e);
    }
    if wf_max > 0.0 {
        dt_bound = dt_bound.min(0.5 / wf_max);
    }
    let model = Model { slots, series, i_loop, rg: net.rg, bx, ipc, port, n_states: idx, e_peak: 2f64.sqrt() * drive, dt_bound };

    let freqs = opts.freqs.clone().unwrap_or_else(|| default_freqs(&net));
    let mut out = NonlinearResponse { label: LABEL.into(), drive_v: drive, freqs: freqs.clone(), curves: curves_used, quasi_static: quasi, ..Default::default() };
    let d_port = b.port.hydraulic_diameter_mm();
    let sp_total = net.bx.port.map(|p| p.sp).unwrap_or(0.0);
    let (mut pv_lin, mut pv_nl, mut pcomp, mut st, mut chuff) = (Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new());
    let mut over = 0.0f64;
    let (mut diverged, mut cancelled) = (Vec::new(), Vec::new());
    for &f in &freqs {
        let w = 2.0 * PI * f;
        let lin = net_ref.solve_at(f);
        // Port: peak velocity v with Rap + k_e·ρ·v/S_p, by bisection on
        // g(v) − v (g, the velocity the network gives, falls as v rises).
        let mut init_pt = lin.clone();
        if let Some(ke) = k_e {
            let vel = |p: &Point| 2f64.sqrt() * p.up.norm() / sp_total;
            let r_of = |v: f64| ke * RHO * v / sp_total;
            let v0 = vel(&lin);
            let (mut lo, mut hi) = (0.0, v0);
            for _ in 0..100 {
                let mid = 0.5 * (lo + hi);
                if vel(&net_ref.solve_at_with(f, r_of(mid))) > mid {
                    lo = mid;
                } else {
                    hi = mid;
                }
                if hi - lo <= 1e-10 * v0.max(1e-12) {
                    break;
                }
            }
            let pt = net_ref.solve_at_with(f, r_of(0.5 * (lo + hi)));
            pv_lin.push(v0);
            pv_nl.push(vel(&pt));
            pcomp.push(20.0 * (lin.p.norm() / pt.p.norm()).log10());
            let s = strouhal(d_port * 1e-3, f, vel(&pt));
            chuff.push(s.map(|s| s < STROUHAL_CHUFF).unwrap_or(false));
            st.push(s);
            init_pt = pt;
        }
        let tone = run_tone(&model, &net_ref, &init_pt, f);
        let q_lin = 2f64.sqrt() * (lin.ud + lin.up + lin.ul).norm();
        out.spl_linear_db.push(spl_db(net.solve_at(f).p));
        out.steps.push(tone.steps);
        out.dt_us.push(tone.dt * 1e6);
        // Slots that cancel (an inverted pair) leave a fundamental made of
        // rounding: no ratios there.
        let in_phase = lin.slots.iter().map(|p| p.ud.norm()).sum::<f64>() + lin.up.norm() + lin.ul.norm();
        let cancels = q_lin < 2f64.sqrt() * in_phase * CANCEL_RATIO;
        if cancels {
            cancelled.push(f);
        }
        if !tone.ok {
            diverged.push(f);
        } else {
            over = over.max(tone.x_ratio);
        }
        let ok = tone.ok && !cancels;
        out.h2_pct.push(ok.then_some(tone.h2));
        out.h3_pct.push(ok.then_some(tone.h3));
        out.thd_pct.push(ok.then_some(tone.thd));
        out.compression_db.push(ok.then(|| 20.0 * (q_lin / tone.q1).log10()));
        out.spl_db.push(ok.then(|| spl_db(net.monopole(w, Complex64::new(tone.q1 / 2f64.sqrt(), 0.0)))));
        out.excursion_mm.push(tone.ok.then_some(tone.x_peak * 1e3));
        out.dc_offset_mm.push(tone.ok.then_some(tone.x_dc * 1e3));
    }
    if vented {
        out.port_k_e = k_e;
        out.port_diameter_mm = Some(d_port);
        out.port_velocity_linear_ms = Some(pv_lin);
        out.port_velocity_ms = Some(pv_nl);
        out.port_compression_db = Some(pcomp);
        out.strouhal = Some(st);
        out.chuffing_risk = Some(chuff);
    }
    if over > XI_HOLD {
        notes.push(format!("the cone reaches {over:.1}× Xmax at {drive:.2} V, beyond the ±2·Xmax range of the generic curves"));
    }
    if !diverged.is_empty() {
        let list: Vec<String> = diverged.iter().map(|f| format!("{f:.0}")).collect();
        notes.push(format!("the integration diverged at {} Hz (the cone left ±50·Xmax): no figures there", list.join(", ")));
    }
    if !cancelled.is_empty() {
        let list: Vec<String> = cancelled.iter().map(|f| format!("{f:.0}")).collect();
        notes.push(format!("the driver slots cancel at {} Hz (over 40 dB below their in-phase sum): no harmonic ratios there", list.join(", ")));
    }
    out.notes = notes;
    Ok(out)
}
