//! Front radiation load on the cone (and port).
//!
//! - `Lumped`: no explicit load; the air mass is already in Mms
//!   (VituixCAD / WinISD convention).
//! - `Piston2pi`: baffled piston impedance on the cone, with Mmd plus the
//!   back-side air mass as moving mass.
//! - `Tabulated`: BEM radiation impedances and on-axis transfer functions
//!   of the real cabinet (Phase 2), interpolated in log frequency.

use std::f64::consts::PI;

use num_complex::Complex64;
use serde::{Deserialize, Serialize};

use crate::C;

#[derive(Debug, Clone, Default)]
pub enum Load {
    #[default]
    Lumped,
    Piston2pi,
    Tabulated(RadiationTable),
}

/// Acoustic impedances (Pa·s/m³) per radiator pair.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ZaTable {
    pub cone: Vec<[f64; 2]>,
    #[serde(default)]
    pub port: Option<Vec<[f64; 2]>>,
    #[serde(default)]
    pub cone_port: Option<Vec<[f64; 2]>>,
}

/// On-axis pressure per unit volume velocity (Pa per m³/s).
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct HTable {
    pub cone: Vec<[f64; 2]>,
    #[serde(default)]
    pub port: Option<Vec<[f64; 2]>>,
}

/// BEM radiation load of a cabinet, as written by the studio job runner.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct RadiationTable {
    pub frequencies: Vec<f64>,
    pub za: ZaTable,
    pub h_axis: HTable,
    /// Distance of the on-axis point from the baffle (m).
    #[serde(default = "one")]
    pub distance_m: f64,
}

fn one() -> f64 {
    1.0
}

fn c(v: [f64; 2]) -> Complex64 {
    Complex64::new(v[0], v[1])
}

impl RadiationTable {
    pub fn validate(&self) -> Result<(), String> {
        let n = self.frequencies.len();
        if n == 0 {
            return Err("radiation load has no frequencies".into());
        }
        if self.frequencies.windows(2).any(|w| !(w[1] > w[0])) || self.frequencies[0] <= 0.0 {
            return Err("radiation load frequencies must be positive and increasing".into());
        }
        let check = |name: &str, v: Option<&Vec<[f64; 2]>>| match v {
            Some(v) if v.len() != n => Err(format!("radiation load {name} has {} values, expected {n}", v.len())),
            _ => Ok(()),
        };
        check("za.cone", Some(&self.za.cone))?;
        check("za.port", self.za.port.as_ref())?;
        check("za.cone_port", self.za.cone_port.as_ref())?;
        check("h_axis.cone", Some(&self.h_axis.cone))?;
        check("h_axis.port", self.h_axis.port.as_ref())?;
        Ok(())
    }

    pub fn in_range(&self, f: f64) -> bool {
        let (lo, hi) = (self.frequencies[0], *self.frequencies.last().unwrap());
        f >= lo * (1.0 - 1e-9) && f <= hi * (1.0 + 1e-9)
    }

    /// Bracketing index and weight in log frequency (clamped).
    fn locate(&self, f: f64) -> (usize, f64) {
        let fs = &self.frequencies;
        if fs.len() == 1 || f <= fs[0] {
            return (0, 0.0);
        }
        let last = fs.len() - 1;
        if f >= fs[last] {
            return (last - 1, 1.0);
        }
        let i = fs.partition_point(|&x| x <= f).saturating_sub(1).min(last - 1);
        let t = (f.ln() - fs[i].ln()) / (fs[i + 1].ln() - fs[i].ln());
        (i, t)
    }

    /// Impedance interpolation: Re/f² and Im/f vary slowly at low ka.
    fn interp_z(&self, v: &[[f64; 2]], f: f64) -> Complex64 {
        let (i, t) = self.locate(f);
        if self.frequencies.len() == 1 {
            let f0 = self.frequencies[0];
            return Complex64::new(v[0][0] * (f / f0).powi(2), v[0][1] * f / f0);
        }
        let (f0, f1) = (self.frequencies[i], self.frequencies[i + 1]);
        let re = (1.0 - t) * v[i][0] / (f0 * f0) + t * v[i + 1][0] / (f1 * f1);
        let im = (1.0 - t) * v[i][1] / f0 + t * v[i + 1][1] / f1;
        Complex64::new(re * f * f, im * f)
    }

    /// Transfer interpolation with the propagation delay removed.
    fn interp_h(&self, v: &[[f64; 2]], f: f64) -> Complex64 {
        let r = self.distance_m;
        let undelay = |k: usize| c(v[k]) * Complex64::from_polar(1.0, 2.0 * PI * self.frequencies[k] / C * r);
        let (i, t) = self.locate(f);
        let h = if self.frequencies.len() == 1 { undelay(0) } else { undelay(i) * (1.0 - t) + undelay(i + 1) * t };
        h * Complex64::from_polar(1.0, -2.0 * PI * f / C * r)
    }

    pub fn za_cone(&self, f: f64) -> Complex64 {
        self.interp_z(&self.za.cone, f)
    }

    pub fn za_port(&self, f: f64) -> Option<Complex64> {
        self.za.port.as_ref().map(|v| self.interp_z(v, f))
    }

    pub fn za_cone_port(&self, f: f64) -> Option<Complex64> {
        self.za.cone_port.as_ref().map(|v| self.interp_z(v, f))
    }

    pub fn h_cone(&self, f: f64) -> Complex64 {
        self.interp_h(&self.h_axis.cone, f)
    }

    pub fn h_port(&self, f: f64) -> Option<Complex64> {
        self.h_axis.port.as_ref().map(|v| self.interp_h(v, f))
    }
}
