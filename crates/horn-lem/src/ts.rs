//! Thiele/Small ↔ lumped electro-mechanical conversions (SI).

use std::f64::consts::PI;

use horn_geometry::enclosure::design::Driver;
use serde::Serialize;

use crate::{C, RHO};

/// Driver in SI units with both parameter sets filled in.
#[derive(Debug, Clone, Copy, Default, PartialEq, Serialize)]
pub struct DriverSi {
    /// Ω
    pub re: f64,
    /// H
    pub le: f64,
    /// Semi-inductance K (Ω·s^n) and exponent n.
    pub semi_k: f64,
    pub semi_n: f64,
    /// Hz
    pub fs: f64,
    pub qms: f64,
    pub qes: f64,
    pub qts: f64,
    /// m³
    pub vas: f64,
    /// T·m
    pub bl: f64,
    /// Moving mass including the air load on both sides (kg).
    pub mms: f64,
    /// Moving mass without air load (kg).
    pub mmd: f64,
    /// m/N
    pub cms: f64,
    /// kg/s
    pub rms: f64,
    /// m²
    pub sd: f64,
    /// Piston radius (m).
    pub a: f64,
    /// m (peak)
    pub xmax: f64,
    /// W
    pub pe: f64,
    /// Fs/Qes (Hz).
    pub ebp: f64,
    /// Reference efficiency (half space).
    pub eta0: f64,
}

/// Air mass loading one side of a baffled piston of radius `a` (kg).
pub fn air_mass_one_side(a: f64) -> f64 {
    8.0 / 3.0 * RHO * a.powi(3)
}

/// Set A → set B: (Cms, Mms, Rms, Bl).
pub fn ts_to_lumped(fs: f64, qms: f64, qes: f64, vas: f64, re: f64, sd: f64) -> (f64, f64, f64, f64) {
    let ws = 2.0 * PI * fs;
    let cms = vas / (RHO * C * C * sd * sd);
    let mms = 1.0 / (ws * ws * cms);
    let rms = ws * mms / qms;
    let bl = (ws * mms * re / qes).sqrt();
    (cms, mms, rms, bl)
}

/// Set B → set A: (Fs, Qms, Qes, Vas).
pub fn lumped_to_ts(bl: f64, mms: f64, cms: f64, rms: f64, re: f64, sd: f64) -> (f64, f64, f64, f64) {
    let ws = 1.0 / (mms * cms).sqrt();
    let qms = ws * mms / rms;
    let qes = ws * mms * re / (bl * bl);
    let vas = RHO * C * C * sd * sd * cms;
    (ws / (2.0 * PI), qms, qes, vas)
}

/// Half-space reference efficiency η0 = 4π²Fs³Vas / (c³Qes).
pub fn eta0(fs: f64, vas: f64, qes: f64) -> f64 {
    4.0 * PI * PI * fs.powi(3) * vas / (C.powi(3) * qes)
}

/// SPL (dB, half space, 1 m) for 1 W into Re at efficiency η0.
pub fn spl_1w(eta0: f64) -> f64 {
    10.0 * (eta0 * RHO * C / (2.0 * PI) / (crate::P_REF * crate::P_REF)).log10()
}

impl DriverSi {
    /// Convert a catalogue driver. Set B wins when both sets are given;
    /// the second return value lists discrepancies between the two sets.
    pub fn from_driver(d: &Driver) -> Result<(Self, Vec<String>), String> {
        let re = d.re;
        let sd = d.sd * 1e-4;
        if !(re > 0.0 && sd > 0.0) {
            return Err("driver needs Re and Sd".into());
        }
        let a = (sd / PI).sqrt();
        let air = 2.0 * air_mass_one_side(a);
        let mut notes = Vec::new();
        let (fs, qms, qes, vas, bl, mms, cms, rms);
        if d.has_set_b() {
            bl = d.bl.unwrap();
            cms = d.cms.unwrap() * 1e-3;
            rms = d.rms.unwrap();
            mms = match (d.mms, d.mmd) {
                (Some(m), _) => m * 1e-3,
                (None, Some(m)) => m * 1e-3 + air,
                _ => unreachable!(),
            };
            if !(bl > 0.0 && cms > 0.0 && mms > 0.0 && rms > 0.0) {
                return Err("driver Bl, Mms, Cms and Rms must be positive".into());
            }
            (fs, qms, qes, vas) = lumped_to_ts(bl, mms, cms, rms, re, sd);
            if d.has_set_a() {
                for (name, given, derived) in [("Fs", d.fs.unwrap(), fs), ("Qms", d.qms.unwrap(), qms), ("Qes", d.qes.unwrap(), qes), ("Vas", d.vas.unwrap() * 1e-3, vas)] {
                    let rel = (derived - given) / given;
                    if rel.abs() > 0.05 {
                        let shown = if name == "Vas" { (given * 1e3, derived * 1e3) } else { (given, derived) };
                        notes.push(format!("{name} from Bl/Mms/Cms/Rms is {:.3} vs {:.3} given ({:+.0}%); using the lumped set", shown.1, shown.0, rel * 100.0));
                    }
                }
            }
        } else if d.has_set_a() {
            fs = d.fs.unwrap();
            qms = d.qms.unwrap();
            qes = d.qes.unwrap();
            vas = d.vas.unwrap() * 1e-3;
            if !(fs > 0.0 && qms > 0.0 && qes > 0.0 && vas > 0.0) {
                return Err("driver Fs, Qms, Qes and Vas must be positive".into());
            }
            (cms, mms, rms, bl) = ts_to_lumped(fs, qms, qes, vas, re, sd);
        } else {
            return Err("driver needs Fs, Qms, Qes, Vas or Bl, Mms, Cms, Rms".into());
        }
        let mmd = mms - air;
        if mmd <= 0.0 {
            notes.push("Mms is smaller than the air load of a piston of this Sd; check Sd and Mms".into());
        }
        let (semi_k, semi_n) = d.semi_inductance.map(|s| (s.k, s.n)).unwrap_or((0.0, 0.0));
        let e0 = eta0(fs, vas, qes);
        Ok((
            Self {
                re,
                le: d.le * 1e-3,
                semi_k,
                semi_n,
                fs,
                qms,
                qes,
                qts: qes * qms / (qes + qms),
                vas,
                bl,
                mms,
                mmd: mmd.max(0.0),
                cms,
                rms,
                sd,
                a,
                xmax: d.xmax * 1e-3,
                pe: d.pe,
                ebp: fs / qes,
                eta0: e0,
            },
            notes,
        ))
    }
}
