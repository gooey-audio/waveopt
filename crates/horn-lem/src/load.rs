//! Front radiation load on the cone (and port).
//!
//! - `Lumped`: no explicit load; the air mass is already in Mms
//!   (VituixCAD / WinISD convention).
//! - `Piston2pi`: baffled piston impedance on the cone, with Mmd plus the
//!   back-side air mass as moving mass.
//! - `Tabulated`: BEM radiation impedances and on-axis transfer functions
//!   of the real cabinet (Phase 2), interpolated in log frequency. A table
//!   holds either the grouped cone/port terms (`za`, `h_axis`) or, for
//!   several drivers, the full radiator matrix (`matrix`).

use std::f64::consts::PI;

use num_complex::Complex64;
use serde::{Deserialize, Serialize};

use crate::C;

// A table is far larger than the other variants, but one `Load` exists
// per solve, so boxing it would only complicate every caller.
#[allow(clippy::large_enum_variant)]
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

/// Every radiator of the cabinet coupled to every other (enclosure
/// search M2). Radiators are named `cone<k>` for driver slot k and `port`
/// for the port / passive-radiator group.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct RadiationMatrix {
    pub names: Vec<String>,
    /// `za[i][j][f]`: pressure on radiator i per unit volume velocity of
    /// radiator j (Pa·s/m³). Reciprocity makes it symmetric; the solver
    /// uses the average of `za[i][j]` and `za[j][i]`.
    pub za: Vec<Vec<Vec<[f64; 2]>>>,
    /// `h_axis[i][f]`: on-axis pressure per unit volume velocity of radiator i.
    pub h_axis: Vec<Vec<[f64; 2]>>,
}

/// BEM radiation load of a cabinet, as written by the studio job runner.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct RadiationTable {
    pub frequencies: Vec<f64>,
    /// Grouped cone / port terms (one cone group). Optional when `matrix`
    /// is given.
    #[serde(default)]
    pub za: ZaTable,
    #[serde(default)]
    pub h_axis: HTable,
    /// Distance of the on-axis point from the baffle (m).
    #[serde(default = "one")]
    pub distance_m: f64,
    /// Full radiator matrix; when present it replaces `za` and `h_axis`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub matrix: Option<RadiationMatrix>,
}

/// Index of a radiator in a [`RadiationMatrix`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Radiator {
    Cone(usize),
    Port,
}

impl Radiator {
    /// Parse `cone<k>` or `port`.
    pub fn parse(name: &str) -> Option<Self> {
        if name == "port" {
            return Some(Radiator::Port);
        }
        let k = name.strip_prefix("cone")?;
        if k.is_empty() || !k.bytes().all(|b| b.is_ascii_digit()) || (k.len() > 1 && k.starts_with('0')) {
            return None;
        }
        k.parse().ok().map(Radiator::Cone)
    }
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
        // The grouped terms are required unless a matrix replaces them.
        let need_grouped = self.matrix.is_none();
        check("za.cone", (need_grouped || !self.za.cone.is_empty()).then_some(&self.za.cone))?;
        check("za.port", self.za.port.as_ref())?;
        check("za.cone_port", self.za.cone_port.as_ref())?;
        check("h_axis.cone", (need_grouped || !self.h_axis.cone.is_empty()).then_some(&self.h_axis.cone))?;
        check("h_axis.port", self.h_axis.port.as_ref())?;
        if let Some(m) = &self.matrix {
            let r = m.names.len();
            if r == 0 {
                return Err("radiation load matrix has no radiators".into());
            }
            for (i, name) in m.names.iter().enumerate() {
                if Radiator::parse(name).is_none() {
                    return Err(format!("radiation load matrix radiator `{name}` must be `cone<k>` or `port`"));
                }
                if m.names[..i].contains(name) {
                    return Err(format!("radiation load matrix lists `{name}` twice"));
                }
            }
            if m.za.len() != r || m.za.iter().any(|row| row.len() != r) {
                return Err(format!("radiation load matrix za must be {r} × {r} (one row and column per name)"));
            }
            if m.h_axis.len() != r {
                return Err(format!("radiation load matrix h_axis has {} rows, expected {r}", m.h_axis.len()));
            }
            for (i, a) in m.names.iter().enumerate() {
                for (j, b) in m.names.iter().enumerate() {
                    check(&format!("matrix.za[{a}][{b}]"), Some(&m.za[i][j]))?;
                }
                check(&format!("matrix.h_axis[{a}]"), Some(&m.h_axis[i]))?;
            }
        }
        Ok(())
    }

    /// Row of radiator `r` in the matrix, if the table has one and lists it.
    pub fn matrix_index(&self, r: Radiator) -> Option<usize> {
        self.matrix.as_ref()?.names.iter().position(|n| Radiator::parse(n) == Some(r))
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

    /// Mutual-impedance interpolation: plain complex, linear in log f,
    /// because mutual terms oscillate like sin(kd)/kd. Below the table
    /// the low-ka scaling of `interp_z` (Re ∝ f², Im ∝ f) extends the
    /// first point; above it the term is zero (the isolated pistons used
    /// for the self terms there).
    fn interp_mutual(&self, v: &[[f64; 2]], f: f64) -> Complex64 {
        let fs = &self.frequencies;
        if f < fs[0] * (1.0 - 1e-9) {
            let r = f / fs[0];
            return Complex64::new(v[0][0] * r * r, v[0][1] * r);
        }
        if !self.in_range(f) {
            return Complex64::new(0.0, 0.0);
        }
        if fs.len() == 1 {
            return c(v[0]);
        }
        let (i, t) = self.locate(f);
        c(v[i]) * (1.0 - t) + c(v[i + 1]) * t
    }

    /// Matrix impedance between rows `i` and `j`: `interp_z` on the
    /// diagonal, the reciprocal average of the two mutual terms elsewhere.
    pub fn matrix_za(&self, i: usize, j: usize, f: f64) -> Complex64 {
        let m = self.matrix.as_ref().expect("matrix_za needs a matrix table");
        if i == j {
            return self.interp_z(&m.za[i][i], f);
        }
        (self.interp_mutual(&m.za[i][j], f) + self.interp_mutual(&m.za[j][i], f)) * 0.5
    }

    /// Largest relative asymmetry |Za_ij − Za_ji| / max(|Za_ij|, |Za_ji|)
    /// of the matrix over its frequencies, with the radiator pair. The
    /// denominator is floored at 1 % of √(|Za_ii|·|Za_jj|) so that a
    /// mutual term passing through zero does not count as asymmetric.
    pub fn matrix_asymmetry(&self) -> Option<(f64, String, String)> {
        let m = self.matrix.as_ref()?;
        let mut worst: Option<(f64, String, String)> = None;
        for i in 0..m.names.len() {
            for j in i + 1..m.names.len() {
                for (f, (a, b)) in m.za[i][j].iter().zip(&m.za[j][i]).enumerate() {
                    let (a, b) = (c(*a), c(*b));
                    let own = (c(m.za[i][i][f]).norm() * c(m.za[j][j][f]).norm()).sqrt();
                    let scale = a.norm().max(b.norm()).max(0.01 * own);
                    let rel = if scale > 0.0 { (a - b).norm() / scale } else { 0.0 };
                    if worst.as_ref().is_none_or(|w| rel > w.0) {
                        worst = Some((rel, m.names[i].clone(), m.names[j].clone()));
                    }
                }
            }
        }
        worst
    }

    /// On-axis transfer of matrix row `i`.
    pub fn matrix_h(&self, i: usize, f: f64) -> Complex64 {
        let m = self.matrix.as_ref().expect("matrix_h needs a matrix table");
        self.interp_h(&m.h_axis[i], f)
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
