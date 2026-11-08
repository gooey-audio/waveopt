//! The driver/box network, solved per frequency.
//!
//! Unknowns are the cone velocity `u` and the port (or passive radiator)
//! volume velocity `U_p`. The cone sees the electrical drive
//! `Bl·e/Ze`, its mechanical impedance plus the motional term `Bl²/Ze`,
//! the front pressure and the box pressure `p_b`. The box node joins the
//! compliance (with absorption loss Rab in series), leakage Ral and the
//! port branch. Positive volume velocities point out of the cabinet.

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{BoxType, DriverFilter, EnclosureDesign, Polarity, PortShape, Space};
use num_complex::Complex64;
use serde::Serialize;

use crate::load::Load;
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
    pub alpha: f64,
    pub rab: f64,
    pub ral: Option<f64>,
    pub port: Option<PortBranch>,
    /// Box resonance with the driver (closed) in Hz.
    pub fc: Option<f64>,
    pub qtc: Option<f64>,
    /// Box/port (or radiator) tuning (Hz).
    pub fb: Option<f64>,
    /// Passive radiator free resonance (Hz), the response notch.
    pub fp: Option<f64>,
    /// Physical port length (m).
    pub port_length: Option<f64>,
}

#[derive(Debug, Clone)]
pub struct Network {
    pub drv: DriverSi,
    pub bx: BoxModel,
    pub rg: f64,
    pub voltage: f64,
    pub distance: f64,
    pub space: Space,
    pub load: Load,
}

/// Solution at one frequency (rms phasors, SI).
#[derive(Debug, Clone, Copy)]
pub struct Point {
    pub freq: f64,
    /// Cone velocity (m/s).
    pub u: Complex64,
    /// Cone, port and leak volume velocities (m³/s).
    pub ud: Complex64,
    pub up: Complex64,
    pub ul: Complex64,
    /// Voice-coil current (A).
    pub i: Complex64,
    /// Driver terminal impedance (Ω), excluding the series resistance.
    pub z_in: Complex64,
    /// Box pressure (Pa).
    pub pb: Complex64,
    /// Far-field pressures at the listening distance (Pa): total, cone, port.
    pub p: Complex64,
    pub p_cone: Complex64,
    pub p_port: Complex64,
    /// BEM on-axis pressure when a tabulated load covers this frequency.
    pub p_bem: Option<Complex64>,
    /// Electrical power into the driver (W).
    pub power: f64,
}

impl Network {
    pub fn new(d: &EnclosureDesign, load: Load) -> Result<(Self, Vec<String>), String> {
        // One driver until the N-driver network lands (enclosure search M2).
        let slot = d.single_driver("the lumped model")?;
        if slot.filter != DriverFilter::None {
            return Err("the lumped model does not apply per-driver filters yet; set the filter to none".into());
        }
        let (drv, mut notes) = DriverSi::from_driver(&slot.driver)?;
        if slot.polarity == Polarity::Inverted {
            notes.push("inverted polarity on the only driver flips the absolute phase only; it is not applied".into());
        }
        let b = &d.box_;
        let ws = 2.0 * PI * drv.fs;
        let vb_eff = (b.vb * 1e-3 * b.fill.factor()).max(0.0);
        let cab = vb_eff / (RHO * C * C);
        let alpha = if vb_eff > 0.0 { drv.vas / vb_eff } else { 0.0 };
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
                    let min_d = (drv.sd * drv.xmax).sqrt() * 1e3 * 2.0;
                    if diameter < 0.5 * min_d {
                        notes.push(format!("port Ø{diameter:.0} mm is small for this driver's displacement; expect chuffing near Fb"));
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
        if let Load::Tabulated(t) = &load {
            t.validate()?;
        }
        let s = &d.sim;
        Ok((Self { drv, bx, rg: s.rg, voltage: s.voltage, distance: s.distance, space: s.space, load }, notes))
    }

    /// Moving mass used in Zm: Mms with the lumped load, otherwise the
    /// diaphragm mass plus the back-side air load (the front comes from Za).
    pub fn moving_mass(&self) -> f64 {
        match self.load {
            Load::Lumped => self.drv.mms,
            _ => self.drv.mmd + air_mass_one_side(self.drv.a),
        }
    }

    /// Electrical impedance of the voice coil plus series resistance.
    pub fn ze(&self, w: f64) -> Complex64 {
        let jw = Complex64::new(0.0, w);
        let mut z = Complex64::new(self.drv.re + self.rg, w * self.drv.le);
        if self.drv.semi_k > 0.0 {
            z += jw.powf(self.drv.semi_n) * self.drv.semi_k;
        }
        z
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

    pub fn solve_at(&self, freq: f64) -> Point {
        let w = 2.0 * PI * freq;
        let jw = Complex64::new(0.0, w);
        let d = &self.drv;
        let sd = d.sd;
        let e = Complex64::new(self.voltage, 0.0);
        let ze = self.ze(w);
        let zm = Complex64::new(d.rms, 0.0) + jw * self.moving_mass() + 1.0 / (jw * d.cms);
        let zero = Complex64::new(0.0, 0.0);
        let (za_cc, za_cp, za_pp, tab_port) = match &self.load {
            Load::Lumped => (zero, zero, zero, false),
            Load::Piston2pi => (crate::radiation::piston_za(freq, d.a), zero, zero, false),
            Load::Tabulated(t) => {
                let zcc = if t.in_range(freq) || freq < t.frequencies[0] { t.za_cone(freq) } else { crate::radiation::piston_za(freq, d.a) };
                let have_port = self.bx.port.is_some() && t.za.port.is_some();
                let zcp = if self.bx.port.is_some() { t.za_cone_port(freq).unwrap_or(zero) } else { zero };
                let zpp = if have_port { t.za_port(freq).unwrap_or(zero) } else { zero };
                (zcc, zcp, zpp, have_port)
            }
        };
        let (g, pb_per_u, ral) = if self.bx.box_type == BoxType::InfiniteBaffle {
            (zero, zero, None)
        } else {
            let zc = Complex64::new(self.bx.rab, 0.0) + 1.0 / (jw * self.bx.cab);
            let ral = self.bx.ral;
            let y = 1.0 / zc + ral.map(|r| Complex64::new(1.0 / r, 0.0)).unwrap_or(zero);
            match self.bx.port {
                Some(p) => {
                    let map = if tab_port { p.map - p.map_outer } else { p.map };
                    let mut zp = Complex64::new(p.rap, 0.0) + jw * map;
                    if let Some(cap) = p.cap {
                        zp += 1.0 / (jw * cap);
                    }
                    let zpt = zp + za_pp;
                    let g = -(1.0 + y * za_cp) * sd / (1.0 + y * zpt);
                    (g, zpt * g + za_cp * sd, ral)
                }
                None => (zero, -sd / y, ral),
            }
        };
        let bl = d.bl;
        let z_tot = zm + bl * bl / ze + za_cc * sd * sd + za_cp * g * sd - pb_per_u * sd;
        let u = (e * bl / ze) / z_tot;
        let ud = u * sd;
        let up = g * u;
        let pb = pb_per_u * u;
        let ul = ral.map(|r| pb / r).unwrap_or(zero);
        let i = (e - u * bl) / ze;
        let v_drv = e - i * self.rg;
        let z_in = v_drv / i;
        let p_cone = self.monopole(w, ud);
        let p_port = self.monopole(w, up + ul);
        let p_bem = match &self.load {
            Load::Tabulated(t) if t.in_range(freq) => {
                let hc = t.h_cone(freq);
                let hp = t.h_port(freq).unwrap_or(hc);
                Some(ud * hc + (up + ul) * hp)
            }
            _ => None,
        };
        Point {
            freq,
            u,
            ud,
            up,
            ul,
            i,
            z_in,
            pb,
            p: p_cone + p_port,
            p_cone,
            p_port,
            p_bem,
            power: (v_drv * i.conj()).re,
        }
    }
}
