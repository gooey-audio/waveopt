//! The target response (`enclosure_score.Target`).

use serde::{Deserialize, Serialize};
use serde_json::Value;

/// Default −6 and −10 dB points relative to the −3 dB point: those of a
/// 4th-order Butterworth highpass, |H|² = x⁸/(1 + x⁸) (`B4_F6`, `B4_F10`).
pub fn b4_f6() -> f64 {
    3f64.powf(-1.0 / 8.0)
}
pub fn b4_f10() -> f64 {
    9f64.powf(-1.0 / 8.0)
}

/// Target band when none is given (`DEFAULT_BAND`).
pub const DEFAULT_BAND: [f64; 2] = [20.0, 3000.0];

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TargetKind {
    #[default]
    Flat,
    Tilt,
    Table,
}

/// `SMOOTHINGS`: 1/N octave or ERB (floored at 1/6 oct).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum Smoothing {
    #[serde(rename = "1/3")]
    Third,
    #[default]
    #[serde(rename = "1/6")]
    Sixth,
    #[serde(rename = "1/12")]
    Twelfth,
    #[serde(rename = "1/20")]
    Twentieth,
    #[serde(rename = "erb")]
    Erb,
}

impl Smoothing {
    pub const ALL: [Smoothing; 5] = [Smoothing::Third, Smoothing::Sixth, Smoothing::Twelfth, Smoothing::Twentieth, Smoothing::Erb];

    /// N of 1/N octave (None for ERB).
    pub fn fraction(self) -> Option<f64> {
        match self {
            Smoothing::Third => Some(3.0),
            Smoothing::Sixth => Some(6.0),
            Smoothing::Twelfth => Some(12.0),
            Smoothing::Twentieth => Some(20.0),
            Smoothing::Erb => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Smoothing::Third => "1/3",
            Smoothing::Sixth => "1/6",
            Smoothing::Twelfth => "1/12",
            Smoothing::Twentieth => "1/20",
            Smoothing::Erb => "erb",
        }
    }
}

/// What the response should look like (`enclosure_score.Target`).
///
/// `kind`: `flat`, `tilt` (`tilt_db_oct` dB/oct about 1 kHz) or `table`
/// (`points` = [[f, dB], …], interpolated in log f, held at the ends).
/// `band_hz`: the scoring band. `weights`: [[f_lo, f_hi, w], …] multiply the
/// residual weight (1 elsewhere). `smoothing` is used for the residual.
/// `f3_hz`/`f6_hz`/`f10_hz`: extension targets (f6, f10 default to the B4
/// ratios of f3). `max_spl_db`: the wanted passband max SPL. `highpass_hz`:
/// a protective 2nd-order Butterworth highpass in the drive.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Target {
    pub kind: TargetKind,
    pub tilt_db_oct: f64,
    pub points: Vec<[f64; 2]>,
    pub band_hz: [f64; 2],
    pub weights: Vec<[f64; 3]>,
    pub smoothing: Smoothing,
    pub f3_hz: f64,
    pub f6_hz: Option<f64>,
    pub f10_hz: Option<f64>,
    pub max_spl_db: Option<f64>,
    pub highpass_hz: Option<f64>,
}

impl Default for Target {
    fn default() -> Self {
        Self {
            kind: TargetKind::Flat,
            tilt_db_oct: 0.0,
            points: vec![],
            band_hz: DEFAULT_BAND,
            weights: vec![],
            smoothing: Smoothing::Sixth,
            f3_hz: 40.0,
            f6_hz: None,
            f10_hz: None,
            max_spl_db: None,
            highpass_hz: None,
        }
    }
}

const FIELDS: [&str; 11] = ["kind", "tilt_db_oct", "points", "band_hz", "weights", "smoothing", "f3_hz", "f6_hz", "f10_hz", "max_spl_db", "highpass_hz"];

fn finite_num(v: &Value) -> Option<f64> {
    v.as_f64().filter(|x| x.is_finite())
}

/// `_num`: a finite number (`None` for a missing or null optional field).
fn num(d: &serde_json::Map<String, Value>, key: &str, positive: bool, required: bool) -> Result<Option<f64>, String> {
    let v = match d.get(key) {
        None | Some(Value::Null) if required => return Err(format!("target.{key} is required")),
        None | Some(Value::Null) => return Ok(None),
        Some(v) => v,
    };
    let x = finite_num(v).ok_or_else(|| format!("target.{key} must be a finite number"))?;
    if positive && x <= 0.0 {
        return Err(format!("target.{key} must be positive"));
    }
    Ok(Some(x))
}

/// `_pairs`: rows of `width` finite numbers.
fn rows<const W: usize>(v: Option<&Value>, key: &str) -> Result<Vec<[f64; W]>, String> {
    let Some(v) = v else { return Ok(vec![]) };
    let Some(list) = v.as_array() else {
        return Err(format!("target.{key} must be a list of [{}] rows", vec!["…"; W].join(", ")));
    };
    list.iter()
        .map(|row| {
            let r = row.as_array().filter(|r| r.len() == W).ok_or_else(|| format!("target.{key} rows must have {W} numbers"))?;
            let mut out = [0.0; W];
            for (o, x) in out.iter_mut().zip(r) {
                *o = finite_num(x).ok_or_else(|| format!("target.{key} rows must be finite numbers"))?;
            }
            Ok(out)
        })
        .collect()
}

impl Target {
    /// `Target.from_dict`: a validated target from user JSON, with the
    /// Python error messages. `null` gives the default target.
    pub fn from_value(v: &Value) -> Result<Target, String> {
        if v.is_null() {
            return Ok(Target::default());
        }
        let d = v.as_object().ok_or("target must be an object")?;
        let mut unknown: Vec<&str> = d.keys().map(String::as_str).filter(|k| !FIELDS.contains(k)).collect();
        unknown.sort_unstable();
        if !unknown.is_empty() {
            return Err(format!("unknown target field(s): {}", unknown.join(", ")));
        }
        let kind = match d.get("kind") {
            None => TargetKind::Flat,
            Some(k) => serde_json::from_value(k.clone()).map_err(|_| "target.kind must be one of flat, tilt, table".to_string())?,
        };
        let smoothing = match d.get("smoothing") {
            None => Smoothing::Sixth,
            Some(s) => serde_json::from_value(s.clone()).map_err(|_| "target.smoothing must be one of 1/3, 1/6, 1/12, 1/20, erb".to_string())?,
        };
        let band_v = Value::Array(vec![d.get("band_hz").cloned().unwrap_or(serde_json::json!(DEFAULT_BAND))]);
        let band = rows::<2>(Some(&band_v), "band_hz")?[0];
        let t = Target {
            kind,
            tilt_db_oct: match d.get("tilt_db_oct") {
                None => 0.0,
                Some(_) => num(d, "tilt_db_oct", false, true)?.unwrap_or(0.0),
            },
            points: rows::<2>(d.get("points"), "points")?,
            band_hz: band,
            weights: rows::<3>(d.get("weights"), "weights")?,
            smoothing,
            f3_hz: match d.get("f3_hz") {
                None => 40.0,
                Some(_) => num(d, "f3_hz", true, true)?.unwrap_or(40.0),
            },
            f6_hz: num(d, "f6_hz", true, false)?,
            f10_hz: num(d, "f10_hz", true, false)?,
            max_spl_db: num(d, "max_spl_db", false, false)?,
            highpass_hz: num(d, "highpass_hz", true, false)?,
        };
        t.validate()?;
        Ok(t)
    }

    /// The semantic checks of `Target.from_dict` on a typed target (e.g.
    /// one from serde), with the Python messages.
    pub fn validate(&self) -> Result<(), String> {
        let [lo, hi] = self.band_hz;
        if !(lo.is_finite() && hi.is_finite()) {
            return Err("target.band_hz rows must be finite numbers".into());
        }
        if !(0.0 < lo && lo < hi) {
            return Err("target.band_hz must be [lo, hi] with 0 < lo < hi".into());
        }
        if self.points.iter().flatten().any(|x| !x.is_finite()) {
            return Err("target.points rows must be finite numbers".into());
        }
        if self.kind == TargetKind::Table {
            if self.points.len() < 2 {
                return Err("a table target needs at least two points".into());
            }
            if self.points[0][0] <= 0.0 || self.points.windows(2).any(|w| w[1][0] <= w[0][0]) {
                return Err("target.points frequencies must be positive and increasing".into());
            }
        }
        if self.weights.iter().flatten().any(|x| !x.is_finite()) {
            return Err("target.weights rows must be finite numbers".into());
        }
        if self.weights.iter().any(|&[lo, hi, w]| !(0.0 < lo && lo < hi) || w < 0.0) {
            return Err("target.weights rows are [f_lo, f_hi, w] with 0 < f_lo < f_hi and w ≥ 0".into());
        }
        let check = |key: &str, v: Option<f64>, positive: bool| -> Result<(), String> {
            match v {
                Some(x) if !x.is_finite() => Err(format!("target.{key} must be a finite number")),
                Some(x) if positive && x <= 0.0 => Err(format!("target.{key} must be positive")),
                _ => Ok(()),
            }
        };
        check("tilt_db_oct", Some(self.tilt_db_oct), false)?;
        check("f3_hz", Some(self.f3_hz), true)?;
        check("f6_hz", self.f6_hz, true)?;
        check("f10_hz", self.f10_hz, true)?;
        check("max_spl_db", self.max_spl_db, false)?;
        check("highpass_hz", self.highpass_hz, true)
    }

    /// F6 target (`Target.t6`).
    pub fn t6(&self) -> f64 {
        self.f6_hz.unwrap_or(b4_f6() * self.f3_hz)
    }

    /// F10 target (`Target.t10`).
    pub fn t10(&self) -> f64 {
        self.f10_hz.unwrap_or(b4_f10() * self.f3_hz)
    }

    /// `Target.curve`: the target shape (dB, before the level fit).
    pub fn curve(&self, f: f64) -> f64 {
        match self.kind {
            TargetKind::Flat => 0.0,
            TargetKind::Tilt => self.tilt_db_oct * (f / 1000.0).log2(),
            TargetKind::Table => {
                let (lx, py): (Vec<f64>, Vec<f64>) = self.points.iter().map(|p| (p[0].ln(), p[1])).unzip();
                crate::dsp::interp(f.ln(), &lx, &py)
            }
        }
    }

    /// `Target.weight`: the residual weight at `f`.
    pub fn weight(&self, f: f64) -> f64 {
        self.weights.iter().filter(|w| f >= w[0] && f <= w[1]).fold(1.0, |acc, w| acc * w[2])
    }

    /// `Target.on_axis_tilt`.
    pub fn on_axis_tilt(&self) -> f64 {
        if self.kind == TargetKind::Tilt {
            self.tilt_db_oct
        } else {
            0.0
        }
    }
}
