//! The driver/box network, solved per frequency.
//!
//! One to [`MAX_DRIVERS`] driver slots share the box. At each frequency
//! the unknowns are the cone velocities `u_k`, the amplifier currents
//! `i_k` of the slots, the port (or passive radiator) volume velocity
//! `U_p` and the voltage `V` after the source resistance Rg, solved as one
//! small complex system ([`crate::linalg`]):
//!
//! - cone k: `Zm_k u_k − s_k Bl_k i_k + Sd_k p_f,k − Sd_k p_b = 0`, with
//!   `p_f,k = Σ_l Za_kl Sd_l u_l + Za_kp U_p` the front radiation pressure;
//! - parallel wiring: `V = e − Rg Σ i_k` and, per slot,
//!   `H_k V = (Ze_k + Zf_k) i_k + s_k Bl_k u_k`, where `H_k` is the
//!   Butterworth low-pass voltage transfer of the slot's filter (1
//!   without) and `Zf_k = jωL + R` a series inductor;
//! - series wiring: every `i_k` equals `i`, `V = e − Rg i` and
//!   `V = Σ (Ze_k i + s_k Bl_k u_k)`;
//! - box: `p_b = −(Σ Sd_l u_l + U_p)/Y`, `Y = 1/(Rab + 1/(jωCab)) + 1/Ral`,
//!   summed over the slots whose back loads the box: a slot with a sealed
//!   chamber of its own (a tweeter) neither sees `p_b` nor adds to it;
//! - port: `p_b = (Zp + Za_pp) U_p + Σ Za_pl Sd_l u_l`.
//!
//! `s_k = ±1` is the polarity: it reverses the coil–cone coupling, so it
//! multiplies Bl in both the back-EMF and the force. Every current is the
//! one drawn from the amplifier, so the input impedance is `V / Σ i_k`.
//! A low-pass is an ideal voltage transfer; counting the driver current
//! as its branch's amplifier current is a convention (a passive filter
//! would draw a different current). An active filter (high-pass, low-pass,
//! gain, delay) is the same: an ideal DSP channel ahead of the amplifier. Positive volume velocities point out
//! of the cabinet.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{Alignment, BoxType, Chamber, DriverFilter, EnclosureDesign, FilterSection, Polarity, PortShape, Space, Wiring, MAX_DRIVERS};
use num_complex::Complex64;
use serde::Serialize;

use crate::load::{Load, Radiator};
use crate::ts::{air_mass_one_side, DriverSi};
use crate::{C, RHO};

/// Port or passive-radiator branch: Zp = Rap + jωMap [+ 1/(jωCap)].
#[derive(Debug, Clone, Copy, Serialize)]
pub struct PortBranch {
    /// Acoustic mass (kg/m⁴).
    pub map: f64,
    /// Acoustic resistance (Pa·s/m³).
    pub rap: f64,
    /// Acoustic compliance (m⁵/N), passive radiators only.
    pub cap: Option<f64>,
    /// Total radiating area (m²).
    pub sp: f64,
    /// Acoustic mass of the outer radiation load already included in
    /// `map` (removed when a tabulated port impedance is used).
    pub map_outer: f64,
}

/// Lumped values of the box, derived from the design.
#[derive(Debug, Clone, Serialize)]
pub struct BoxModel {
    pub box_type: BoxType,
    /// Effective volume after filling (m³).
    pub vb_eff: f64,
    /// Acoustic compliance (m⁵/N).
    pub cab: f64,
    /// Σ Vas / Vb_eff over every driver.
    pub alpha: f64,
    pub rab: f64,
    pub ral: Option<f64>,
    pub port: Option<PortBranch>,
    /// Box resonance with the driver (closed) in Hz: slot 0's Fs·√(1+α),
    /// exact for identical drivers.
    pub fc: Option<f64>,
    pub qtc: Option<f64>,
    /// Box/port (or radiator) tuning (Hz).
    pub fb: Option<f64>,
    /// Passive radiator free resonance (Hz), the response notch.
    pub fp: Option<f64>,
    /// Physical port length (m).
    pub port_length: Option<f64>,
}

/// One driver slot in SI units.
#[derive(Debug, Clone, Copy)]
pub struct Slot {
    pub drv: DriverSi,
    /// Polarity sign `s_k` (+1 normal, −1 inverted).
    pub sign: f64,
    pub filter: DriverFilter,
    /// The back of the diaphragm loads the box (false: a sealed chamber of its own).
    pub in_box: bool,
}

impl Slot {
    /// Voltage transfer H(jω) of the slot's filter (1 without one).
    pub fn transfer(&self, w: f64) -> Complex64 {
        filter_transfer(&self.filter, w)
    }

    /// Series filter impedance jωL + R (0 without a series inductor).
    pub fn zf(&self, w: f64) -> Complex64 {
        match self.filter {
            DriverFilter::SeriesInductor { l_mh, r_ohm } => Complex64::new(r_ohm, w * l_mh * 1e-3),
            _ => Complex64::new(0.0, 0.0),
        }
    }

    /// Voice-coil impedance Re + jωLe + K(jω)ⁿ (no source resistance).
    pub fn coil(&self, w: f64) -> Complex64 {
        let d = &self.drv;
        let mut z = Complex64::new(d.re, w * d.le);
        if d.semi_k > 0.0 {
            z += Complex64::new(0.0, w).powf(d.semi_n) * d.semi_k;
        }
        z
    }

    /// DC resistance of the branch (coil plus series-inductor resistance).
    pub fn r_dc(&self) -> f64 {
        self.drv.re + if let DriverFilter::SeriesInductor { r_ohm, .. } = self.filter { r_ohm } else { 0.0 }
    }
}

/// Voltage transfer of a slot filter at ω (1 for none or a series inductor).
pub fn filter_transfer(f: &DriverFilter, w: f64) -> Complex64 {
    match *f {
        DriverFilter::Lowpass { fc, order } => butterworth_lowpass(w / (2.0 * PI * fc), order),
        DriverFilter::Active { hp, lp, gain_db, delay_ms } => {
            let sec = |s: Option<FilterSection>, high: bool| s.map_or(Complex64::new(1.0, 0.0), |s| section(w / (2.0 * PI * s.fc), s.order, s.alignment, high));
            sec(hp, true) * sec(lp, false) * 10f64.powf(gain_db / 20.0) * Complex64::from_polar(1.0, -w * delay_ms * 1e-3)
        }
        _ => Complex64::new(1.0, 0.0),
    }
}

/// One active section at `x = ω/ωc`: Butterworth of the order, or
/// Linkwitz–Riley (the Butterworth of half the order, squared).
pub fn section(x: f64, order: u32, alignment: Alignment, high: bool) -> Complex64 {
    let bw = |n: u32| if high { butterworth_highpass(x, n) } else { butterworth_lowpass(x, n) };
    match alignment {
        Alignment::Butterworth => bw(order),
        Alignment::LinkwitzRiley => {
            let h = bw((order / 2).max(1));
            h * h
        }
    }
}

/// Butterworth high-pass of order `n` at `x = ω/ωc`: the low-pass with
/// s → 1/s, `1 / Π (1/(jx) − p_k)`.
pub fn butterworth_highpass(x: f64, n: u32) -> Complex64 {
    let s_inv = 1.0 / Complex64::new(0.0, x);
    let nf = n as f64;
    let den = (1..=n).fold(Complex64::new(1.0, 0.0), |acc, k| acc * (s_inv - Complex64::from_polar(1.0, PI * (2.0 * k as f64 + nf - 1.0) / (2.0 * nf))));
    1.0 / den
}

/// Butterworth low-pass of order `n` at normalised frequency `x = ω/ωc`:
/// `1 / Π (jx − p_k)` over the left-half-plane poles on the unit circle.
pub fn butterworth_lowpass(x: f64, n: u32) -> Complex64 {
    let s = Complex64::new(0.0, x);
    let nf = n as f64;
    let den = (1..=n).fold(Complex64::new(1.0, 0.0), |acc, k| acc * (s - Complex64::from_polar(1.0, PI * (2.0 * k as f64 + nf - 1.0) / (2.0 * nf))));
    1.0 / den
}

#[derive(Debug, Clone)]
pub struct Network {
    /// Slot 0's driver (the single-driver readers use it).
    pub drv: DriverSi,
    pub slots: Vec<Slot>,
    pub wiring: Wiring,
    pub bx: BoxModel,
    pub rg: f64,
    pub voltage: f64,
    pub distance: f64,
    pub space: Space,
    pub load: Load,
    /// Matrix rows of each cone and of the port when the load is a
    /// radiation matrix.
    rows: Option<(Vec<usize>, Option<usize>)>,
}

/// Per-slot solution at one frequency (rms phasors, SI).
#[derive(Debug, Clone, Copy)]
pub struct SlotPoint {
    /// Cone velocity (m/s) and volume velocity (m³/s).
    pub u: Complex64,
    pub ud: Complex64,
    /// Amplifier current of the slot (A).
    pub i: Complex64,
    /// Voltage across the driver terminals (V).
    pub v: Complex64,
    /// Electrical power into the driver (W).
    pub power: f64,
    /// Far-field pressure of this cone alone (Pa, lumped monopole).
    pub p: Complex64,
}

/// Solution at one frequency (rms phasors, SI).
#[derive(Debug, Clone)]
pub struct Point {
    pub freq: f64,
    /// Cone velocity of slot 0 (m/s).
    pub u: Complex64,
    /// Total cone, port and leak volume velocities (m³/s).
    pub ud: Complex64,
    pub up: Complex64,
    pub ul: Complex64,
    /// Total amplifier current (A).
    pub i: Complex64,
    /// Terminal impedance (Ω), excluding the series resistance.
    pub z_in: Complex64,
    /// Box pressure (Pa).
    pub pb: Complex64,
    /// Far-field pressures at the listening distance (Pa): total, cones, port.
    pub p: Complex64,
    pub p_cone: Complex64,
    pub p_port: Complex64,
    /// BEM on-axis pressure when a tabulated load covers this frequency.
    pub p_bem: Option<Complex64>,
    /// Electrical power delivered after the series resistance (W).
    pub power: f64,
    pub slots: Vec<SlotPoint>,
}

impl Network {
    pub fn new(d: &EnclosureDesign, load: Load) -> Result<(Self, Vec<String>), String> {
        let n = d.drivers.len();
        if !(1..=MAX_DRIVERS).contains(&n) {
            return Err(format!("the lumped model needs 1 to {MAX_DRIVERS} drivers (has {n})"));
        }
        let mut notes = Vec::new();
        let mut slots = Vec::with_capacity(n);
        for (k, s) in d.drivers.iter().enumerate() {
            let (drv, slot_notes) = DriverSi::from_driver(&s.driver).map_err(|e| if n > 1 { format!("drivers.{k}: {e}") } else { e })?;
            notes.extend(slot_notes.into_iter().map(|m| if n > 1 { format!("drivers.{k}: {m}") } else { m }));
            let sign = if s.polarity == Polarity::Inverted { -1.0 } else { 1.0 };
            slots.push(Slot { drv, sign, filter: s.filter, in_box: s.chamber == Chamber::Box });
        }
        if d.wiring == Wiring::Series && slots.iter().any(|s| s.filter != DriverFilter::None) {
            return Err("series wiring does not take per-driver filters".into());
        }
        let drv = slots[0].drv;
        if !slots.iter().any(|s| s.in_box) && d.box_.box_type != BoxType::InfiniteBaffle {
            notes.push("every driver has a sealed chamber of its own: the box and port do nothing".into());
        }
        let vas_total: f64 = slots.iter().filter(|s| s.in_box).map(|s| s.drv.vas).sum();
        let b = &d.box_;
        let ws = 2.0 * PI * drv.fs;
        let vb_eff = (b.vb * 1e-3 * b.fill.factor()).max(0.0);
        let cab = vb_eff / (RHO * C * C);
        let alpha = if vb_eff > 0.0 { vas_total / vb_eff } else { 0.0 };
        let ral_at = |w: f64| if b.ql > 0.0 { Some(b.ql / (w * cab)) } else { None };
        let mut bx = BoxModel {
            box_type: b.box_type,
            vb_eff,
            cab,
            alpha,
            rab: 0.0,
            ral: None,
            port: None,
            fc: None,
            qtc: None,
            fb: None,
            fp: None,
            port_length: None,
        };
        match b.box_type {
            BoxType::InfiniteBaffle => {}
            BoxType::Closed => {
                let wc = ws * (1.0 + alpha).sqrt();
                bx.fc = Some(wc / (2.0 * PI));
                bx.qtc = Some(drv.qts * (1.0 + alpha).sqrt());
                bx.rab = 1.0 / (wc * cab * b.qa);
                bx.ral = ral_at(wc);
            }
            BoxType::Vented => {
                let sp_one = b.port.area_mm2() * 1e-6;
                let sp = b.port.count as f64 * sp_one;
                let r_one = (sp_one / PI).sqrt();
                let dl = b.port.ends.end_correction() * r_one;
                let (lp, fb) = match (b.fb, b.port.length) {
                    (Some(fb), _) => {
                        let l_eff = C * C * sp / (4.0 * PI * PI * fb * fb * vb_eff);
                        let lp = l_eff - dl;
                        if lp <= 0.0 {
                            return Err(format!(
                                "port too short for Fb = {fb:.1} Hz: needs {:.0} mm including end correction, but the end correction alone is {:.0} mm; use a smaller or fewer ports",
                                l_eff * 1e3,
                                dl * 1e3
                            ));
                        }
                        (lp, fb)
                    }
                    (None, Some(l)) => {
                        let lp = l * 1e-3;
                        (lp, C / (2.0 * PI) * (sp / (vb_eff * (lp + dl))).sqrt())
                    }
                    (None, None) => return Err("vented box needs box.fb or box.port.length".into()),
                };
                let wb = 2.0 * PI * fb;
                let map = RHO * (lp + dl) / sp;
                // Outer end is flush with the baffle: flanged, 0.85 r.
                let map_outer = RHO * 0.85 * r_one / sp;
                bx.port = Some(PortBranch { map, rap: wb * map / b.qp, cap: None, sp, map_outer });
                bx.fb = Some(fb);
                bx.port_length = Some(lp);
                bx.rab = 1.0 / (wb * cab * b.qa);
                bx.ral = ral_at(wb);
                let port_depth_m = d.cabinet.depth * 1e-3 - 2.0 * d.cabinet.wall * 1e-3;
                if d.cabinet.source != "upload" && lp > port_depth_m && port_depth_m > 0.0 {
                    notes.push(format!("port length {:.0} mm exceeds the inside depth of the cabinet ({:.0} mm); fold it or use a slot", lp * 1e3, port_depth_m * 1e3));
                }
                if let PortShape::Round { diameter } = b.port.shape {
                    let displacement: f64 = slots.iter().filter(|s| s.in_box).map(|s| s.drv.sd * s.drv.xmax).sum();
                    let min_d = displacement.sqrt() * 1e3 * 2.0;
                    if diameter < 0.5 * min_d {
                        let whose = if n > 1 { "the drivers'" } else { "this driver's" };
                        notes.push(format!("port Ø{diameter:.0} mm is small for {whose} displacement; expect chuffing near Fb"));
                    }
                }
            }
            BoxType::PassiveRadiator => {
                let pr = &b.pr;
                let n = pr.count.max(1) as f64;
                let sp_one = pr.sp * 1e-4;
                let sp = n * sp_one;
                let (map, cap, rap_given) = match (pr.mmp, pr.cmp) {
                    (Some(m), Some(c)) => {
                        let map = m * 1e-3 / (n * sp_one * sp_one);
                        let cap = n * c * 1e-3 * sp_one * sp_one;
                        (map, cap, pr.rmp.map(|r| r / (n * sp_one * sp_one)))
                    }
                    _ => {
                        let (fp, vap) = (pr.fp.unwrap_or(20.0), pr.vap.unwrap_or(50.0));
                        let cap = n * vap * 1e-3 / (RHO * C * C);
                        let wp = 2.0 * PI * fp;
                        (1.0 / (wp * wp * cap), cap, None)
                    }
                };
                let wp = 1.0 / (map * cap).sqrt();
                let rap = rap_given.unwrap_or(wp * map / pr.qmp);
                let c_series = cab * cap / (cab + cap);
                let wb = 1.0 / (map * c_series).sqrt();
                let map_outer = air_mass_one_side((sp_one / PI).sqrt()) / (n * sp_one * sp_one);
                bx.port = Some(PortBranch { map, rap, cap: Some(cap), sp, map_outer });
                bx.fb = Some(wb / (2.0 * PI));
                bx.fp = Some(wp / (2.0 * PI));
                bx.rab = 1.0 / (wb * cab * b.qa);
                bx.ral = ral_at(wb);
            }
        }
        let mut rows = None;
        if let Load::Tabulated(t) = &load {
            t.validate()?;
            if t.matrix.is_some() {
                let cones = (0..n)
                    .map(|k| t.matrix_index(Radiator::Cone(k)).ok_or_else(|| format!("radiation load matrix has no `cone{k}` for drivers.{k}")))
                    .collect::<Result<Vec<_>, _>>()?;
                rows = Some((cones, t.matrix_index(Radiator::Port)));
                if let Some((rel, a, b)) = t.matrix_asymmetry() {
                    if rel > 0.1 {
                        notes.push(format!("radiation matrix {a}–{b} is not reciprocal (up to {:.0} % apart); using the average of both directions", rel * 100.0));
                    }
                }
            } else if n > 1 {
                notes.push("the radiation load has one grouped cone: every cone sees the group's impedance and on-axis transfer, which assumes the cones move together (re-run the BEM for a radiation matrix)".into());
            }
        }
        let s = &d.sim;
        Ok((Self { drv, slots, wiring: d.wiring, bx, rg: s.rg, voltage: s.voltage, distance: s.distance, space: s.space, load, rows }, notes))
    }

    /// Moving mass of slot `k` used in Zm: Mms with the lumped load,
    /// otherwise the diaphragm mass plus the back-side air load (the front
    /// comes from Za).
    pub fn moving_mass_of(&self, k: usize) -> f64 {
        let d = &self.slots[k].drv;
        match self.load {
            Load::Lumped => d.mms,
            _ => d.mmd + air_mass_one_side(d.a),
        }
    }

    /// Moving mass of slot 0.
    pub fn moving_mass(&self) -> f64 {
        self.moving_mass_of(0)
    }

    /// Electrical impedance of slot 0's voice coil plus series resistance.
    pub fn ze(&self, w: f64) -> Complex64 {
        self.slots[0].coil(w) + self.rg
    }

    /// Source impedance seen by slot `k`'s coil when it is the only
    /// driver: coil, series inductor and the low-pass-scaled source
    /// resistance, `Ze_k + Zf_k + H_k·Rg` (the single-driver `ze` without
    /// a filter).
    pub fn ze_of(&self, k: usize, w: f64) -> Complex64 {
        let s = &self.slots[k];
        s.coil(w) + s.zf(w) + s.transfer(w) * self.rg
    }

    /// Radiated far-field pressure of a monopole volume velocity `q`.
    pub fn monopole(&self, w: f64, q: Complex64) -> Complex64 {
        let omega = match self.space {
            Space::Half => 2.0 * PI,
            Space::Full => 4.0 * PI,
        };
        let k = w / C;
        let r = self.distance;
        Complex64::new(0.0, w * RHO) * q * Complex64::from_polar(1.0, -k * r) / (omega * r)
    }

    /// Front radiation impedances at `freq`: `za[k][l]` between cones,
    /// `za[k][n]` / `za[n][k]` cone–port and `za[n][n]` port self, the
    /// on-axis transfers (cones then port) when the table covers `freq`,
    /// and whether the tabulated port impedance replaces the outer end
    /// correction.
    fn radiation(&self, freq: f64) -> (Vec<Vec<Complex64>>, Option<Vec<Complex64>>, bool) {
        let n = self.slots.len();
        let zero = Complex64::new(0.0, 0.0);
        let mut za = vec![vec![zero; n + 1]; n + 1];
        let has_port = self.bx.port.is_some();
        match &self.load {
            Load::Lumped => (za, None, false),
            Load::Piston2pi => {
                for (k, s) in self.slots.iter().enumerate() {
                    za[k][k] = crate::radiation::piston_za(freq, s.drv.a);
                }
                (za, None, false)
            }
            Load::Tabulated(t) => {
                let own = t.in_range(freq) || freq < t.frequencies[0];
                match &self.rows {
                    None => {
                        let zcp = if has_port { t.za_cone_port(freq).unwrap_or(zero) } else { zero };
                        // `za.cone` is the grouped load F/A² with every cone
                        // moving together, i.e. the front pressure per unit
                        // total cone volume velocity. Each cone sees it for
                        // every cone pair, so that `p_f,k = za.cone · Σ Sd u`:
                        // for N identical in-phase cones with self Zs and
                        // mutual Zm, za.cone = (Zs + (N−1)·Zm)/N and this is
                        // exact. Above the table the cones fall back to
                        // isolated pistons, as with a matrix.
                        let zc = t.za_cone(freq);
                        for (k, s) in self.slots.iter().enumerate() {
                            for l in 0..n {
                                za[k][l] = if !own {
                                    if k == l { crate::radiation::piston_za(freq, s.drv.a) } else { zero }
                                } else {
                                    zc
                                };
                            }
                            za[k][n] = zcp;
                            za[n][k] = zcp;
                        }
                        let tab_port = has_port && t.za.port.is_some();
                        if tab_port {
                            za[n][n] = t.za_port(freq).unwrap_or(zero);
                        }
                        let h = t.in_range(freq).then(|| {
                            let hc = t.h_cone(freq);
                            let mut h = vec![hc; n + 1];
                            h[n] = t.h_port(freq).unwrap_or(hc);
                            h
                        });
                        (za, h, tab_port)
                    }
                    Some((cones, port)) => {
                        let mut idx = cones.clone();
                        idx.push(port.unwrap_or(usize::MAX));
                        for k in 0..=n {
                            for l in 0..=n {
                                let (i, j) = (idx[k], idx[l]);
                                if i == usize::MAX || j == usize::MAX || ((k == n || l == n) && !has_port) {
                                    continue;
                                }
                                za[k][l] = if k == l && k < n && !own { crate::radiation::piston_za(freq, self.slots[k].drv.a) } else { t.matrix_za(i, j, freq) };
                            }
                        }
                        let h = t.in_range(freq).then(|| {
                            let mut h: Vec<Complex64> = cones.iter().map(|&i| t.matrix_h(i, freq)).collect();
                            h.push(port.map(|i| t.matrix_h(i, freq)).unwrap_or(h[0]));
                            h
                        });
                        (za, h, has_port && port.is_some())
                    }
                }
            }
        }
    }

    pub fn solve_at(&self, freq: f64) -> Point {
        let w = 2.0 * PI * freq;
        let jw = Complex64::new(0.0, w);
        let n = self.slots.len();
        let zero = Complex64::new(0.0, 0.0);
        let e = Complex64::new(self.voltage, 0.0);
        let (za, h, tab_port) = self.radiation(freq);
        // Box impedance 1/Y (zero for an infinite baffle) and port branch.
        let (zb, ral) = if self.bx.box_type == BoxType::InfiniteBaffle {
            (zero, None)
        } else {
            let zc = Complex64::new(self.bx.rab, 0.0) + 1.0 / (jw * self.bx.cab);
            let y = 1.0 / zc + self.bx.ral.map(|r| Complex64::new(1.0 / r, 0.0)).unwrap_or(zero);
            (1.0 / y, self.bx.ral)
        };
        let zp = self.bx.port.map(|p| {
            let map = if tab_port { p.map - p.map_outer } else { p.map };
            let mut zp = Complex64::new(p.rap, 0.0) + jw * map;
            if let Some(cap) = p.cap {
                zp += 1.0 / (jw * cap);
            }
            zp + za[n][n]
        });
        // Unknowns: u_0..u_{n-1}, i_0..i_{n-1}, U_p, V.
        let (iu, ii, ip, iv) = (0, n, 2 * n, 2 * n + 1);
        let m = 2 * n + 2;
        let mut a = vec![vec![zero; m]; m];
        let mut rhs = vec![zero; m];
        for (k, s) in self.slots.iter().enumerate() {
            let d = &s.drv;
            let row = &mut a[iu + k];
            row[iu + k] += Complex64::new(d.rms, 0.0) + jw * self.moving_mass_of(k) + 1.0 / (jw * d.cms);
            row[ii + k] = Complex64::new(-s.sign * d.bl, 0.0);
            // The box pressure acts on, and comes from, the box slots only.
            let zb_k = if s.in_box { zb } else { zero };
            for (l, t) in self.slots.iter().enumerate() {
                let zb_kl = if t.in_box { zb_k } else { zero };
                row[iu + l] += d.sd * (za[k][l] + zb_kl) * t.drv.sd;
            }
            row[ip] = d.sd * (za[k][n] + zb_k);
        }
        match self.wiring {
            Wiring::Parallel => {
                for (k, s) in self.slots.iter().enumerate() {
                    let row = &mut a[ii + k];
                    row[iv] = s.transfer(w);
                    row[ii + k] = -(s.coil(w) + s.zf(w));
                    row[iu + k] = Complex64::new(-s.sign * s.drv.bl, 0.0);
                }
                for k in 0..n {
                    a[iv][ii + k] = Complex64::new(self.rg, 0.0);
                }
            }
            Wiring::Series => {
                // Loop: Σ (Ze_k i + s_k Bl_k u_k) − V = 0; currents equal.
                for (k, s) in self.slots.iter().enumerate() {
                    a[ii][ii + k] = s.coil(w) + s.zf(w);
                    a[ii][iu + k] = Complex64::new(s.sign * s.drv.bl, 0.0);
                    if k > 0 {
                        a[ii + k][ii + k] = Complex64::new(1.0, 0.0);
                        a[ii + k][ii] = Complex64::new(-1.0, 0.0);
                    }
                }
                a[ii][iv] = Complex64::new(-1.0, 0.0);
                a[iv][ii] = Complex64::new(self.rg, 0.0);
            }
        }
        a[iv][iv] = Complex64::new(1.0, 0.0);
        rhs[iv] = e;
        match zp {
            // Port: (Σ Ud + U_p)/Y + (Zp + Za_pp) U_p + Σ Za_pl Ud_l = 0.
            Some(zpt) if self.bx.box_type != BoxType::InfiniteBaffle => {
                for (l, t) in self.slots.iter().enumerate() {
                    a[ip][iu + l] = (if t.in_box { zb } else { zero } + za[n][l]) * t.drv.sd;
                }
                a[ip][ip] = zb + zpt;
            }
            _ => a[ip][ip] = Complex64::new(1.0, 0.0),
        }
        let x = crate::linalg::solve(&mut a, &mut rhs).unwrap_or_else(|| vec![Complex64::new(f64::NAN, f64::NAN); m]);
        let up = x[ip];
        let v = x[iv];
        let mut slots = Vec::with_capacity(n);
        let mut ud = zero;
        let mut ud_box = zero;
        for (k, s) in self.slots.iter().enumerate() {
            let (u, i) = (x[iu + k], x[ii + k]);
            let udk = u * s.drv.sd;
            let vk = s.coil(w) * i + s.sign * s.drv.bl * u;
            ud += udk;
            if s.in_box {
                ud_box += udk;
            }
            slots.push(SlotPoint { u, ud: udk, i, v: vk, power: (vk * i.conj()).re, p: self.monopole(w, udk) });
        }
        let i = match self.wiring {
            Wiring::Parallel => slots.iter().map(|s| s.i).sum(),
            Wiring::Series => slots[0].i,
        };
        let pb = -(ud_box + up) * zb;
        let ul = ral.map(|r| pb / r).unwrap_or(zero);
        let p_cone = self.monopole(w, ud);
        let p_port = self.monopole(w, up + ul);
        let p_bem = h.map(|h| slots.iter().zip(&h).map(|(s, h)| s.ud * h).sum::<Complex64>() + (up + ul) * h[n]);
        Point {
            freq,
            u: slots[0].u,
            ud,
            up,
            ul,
            i,
            z_in: v / i,
            pb,
            p: p_cone + p_port,
            p_cone,
            p_port,
            p_bem,
            power: (v * i.conj()).re,
            slots,
        }
    }
}
