//! What the scorers read (`enclosure_score.Context`).

use std::f64::consts::PI;

use horn_geometry::enclosure::design::{BoxType, EnclosureDesign};
use horn_lem::LemResponse;
use num_complex::Complex64;
use serde::Deserialize;
use serde_json::Value;

use crate::{Polars, Target, C};

/// Everything the scorers read (`enclosure_score.Context`). `p` is the
/// on-axis pressure (Pa) without the propagation delay; per-slot vectors
/// have one entry per driver slot, each on `f`. `None`/NaN entries in the
/// optional curves are skipped where Python uses `nanmax`/`nanmean`.
#[derive(Clone, Debug)]
pub struct Context {
    pub f: Vec<f64>,
    pub p: Vec<Complex64>,
    pub target: Target,
    /// "lumped", "bem" or "analytic".
    pub source: String,
    pub voltage: f64,
    pub drive_v: Option<f64>,
    pub f_res: Option<f64>,
    pub excursion_mm: Vec<Vec<f64>>,
    pub xmax_mm: Vec<f64>,
    pub power_w: Vec<Vec<f64>>,
    pub pe_w: Vec<f64>,
    pub port_velocity_ms: Option<Vec<f64>>,
    pub pr_excursion_mm: Option<Vec<f64>>,
    pub pr_xmax_mm: Option<f64>,
    pub max_spl_db: Option<Vec<f64>>,
    /// |Σ p_k| relative to Σ|p_k| (lumped), dB.
    pub summation_db: Option<Vec<f64>>,
    pub polars: Option<Polars>,
}

impl Context {
    /// An analytic context (the Python dataclass defaults): `P` alone,
    /// source "analytic", 2.83 V, no headroom inputs.
    pub fn new(f: Vec<f64>, p: Vec<Complex64>) -> Context {
        Context {
            f,
            p,
            target: Target::default(),
            source: "analytic".into(),
            voltage: 2.83,
            drive_v: None,
            f_res: None,
            excursion_mm: vec![],
            xmax_mm: vec![],
            power_w: vec![],
            pe_w: vec![],
            port_velocity_ms: None,
            pr_excursion_mm: None,
            pr_xmax_mm: None,
            max_spl_db: None,
            summation_db: None,
            polars: None,
        }
    }

    /// Port of `Context.from_lem`. `P` is `lem.p_bem` where present; outside
    /// the BEM band it is `lem.p_complex` times the complex BEM/lumped ratio
    /// at the nearest BEM band edge; the propagation delay to
    /// `design.sim.distance` is removed. Excursion and power per slot from
    /// `lem.drivers`, Xmax (m → mm) and Pe from `lem.drivers_si`; PR Xmax
    /// (mm) from the design; port velocity only for a vented box without a
    /// PR; `max_spl` moved to the scored `P`; `summation_db` for ≥ 2 slots.
    pub fn from_lem(lem: &LemResponse, design: &EnclosureDesign, polars: Option<Polars>, target: Target) -> Context {
        let lem_in = LemIn {
            freqs: lem.freqs.clone(),
            spl: some(&lem.spl),
            p_complex: lem.p_complex.clone(),
            p_bem: lem.p_bem.clone(),
            drivers: lem.drivers.iter().map(|d| DriverIn { spl: some(&d.spl), excursion_mm: some(&d.excursion_mm), power_w: some(&d.power_w) }).collect(),
            drivers_si: lem.drivers_si.iter().map(|s| SiIn { xmax: Some(s.xmax), pe: Some(s.pe) }).collect(),
            driver_si: Some(SiIn { xmax: Some(lem.driver_si.xmax), pe: Some(lem.driver_si.pe) }),
            derived: DerivedIn { fs: Some(lem.derived.fs), fc: lem.derived.fc, fb: lem.derived.fb },
            pr_excursion_mm: lem.pr_excursion_mm.as_deref().map(some),
            port_velocity_ms: lem.port_velocity_ms.as_deref().map(some),
            max_spl: Some(some(&lem.max_spl)),
            excursion_mm: some(&lem.excursion_mm),
            power_w: some(&lem.power_w),
        };
        // A solved LemResponse always has consistent lengths; fall back to an
        // empty (unscorable) context rather than panicking if it does not.
        lem_in.into_context(design, polars, target).unwrap_or_else(|_| Context::new(vec![], vec![]))
    }

    /// [`Context::from_lem`] from the horn-lem response JSON (as printed by
    /// `horn-cli box solve`), e.g. one saved by the Python studio.
    pub fn from_lem_json(lem: &Value, design: &EnclosureDesign, polars: Option<Polars>, target: Target) -> Result<Context, String> {
        let lem_in = LemIn::deserialize(lem).map_err(|e| format!("lem response: {e}"))?;
        lem_in.into_context(design, polars, target)
    }
}

fn some(v: &[f64]) -> Vec<Option<f64>> {
    v.iter().map(|&x| Some(x)).collect()
}

/// `_arr`: nulls become NaN.
fn nan(v: &[Option<f64>]) -> Vec<f64> {
    v.iter().map(|x| x.unwrap_or(f64::NAN)).collect()
}

fn cplx(v: [f64; 2]) -> Complex64 {
    Complex64::new(v[0], v[1])
}

/// The fields of a horn-lem response that the scorer reads.
#[derive(Deserialize)]
struct LemIn {
    freqs: Vec<f64>,
    #[serde(default)]
    spl: Vec<Option<f64>>,
    p_complex: Vec<[f64; 2]>,
    #[serde(default)]
    p_bem: Option<Vec<Option<[f64; 2]>>>,
    #[serde(default)]
    drivers: Vec<DriverIn>,
    #[serde(default)]
    drivers_si: Vec<SiIn>,
    #[serde(default)]
    driver_si: Option<SiIn>,
    #[serde(default)]
    derived: DerivedIn,
    #[serde(default)]
    pr_excursion_mm: Option<Vec<Option<f64>>>,
    #[serde(default)]
    port_velocity_ms: Option<Vec<Option<f64>>>,
    #[serde(default)]
    max_spl: Option<Vec<Option<f64>>>,
    #[serde(default)]
    excursion_mm: Vec<Option<f64>>,
    #[serde(default)]
    power_w: Vec<Option<f64>>,
}

#[derive(Deserialize)]
struct DriverIn {
    spl: Vec<Option<f64>>,
    excursion_mm: Vec<Option<f64>>,
    power_w: Vec<Option<f64>>,
}

#[derive(Deserialize, Default)]
#[serde(default)]
struct SiIn {
    xmax: Option<f64>,
    pe: Option<f64>,
}

#[derive(Deserialize, Default)]
#[serde(default)]
struct DerivedIn {
    fs: Option<f64>,
    fc: Option<f64>,
    fb: Option<f64>,
}

impl LemIn {
    fn into_context(self, design: &EnclosureDesign, polars: Option<Polars>, target: Target) -> Result<Context, String> {
        let n = self.freqs.len();
        let check = |name: &str, len: usize| if len == n { Ok(()) } else { Err(format!("lem response: {name} has {len} values for {n} frequencies")) };
        check("p_complex", self.p_complex.len())?;
        let f = self.freqs;
        let pl: Vec<Complex64> = self.p_complex.into_iter().map(cplx).collect();
        let mut p = pl.clone();
        let mut source = "lumped";
        if let Some(pb) = self.p_bem.as_ref().filter(|pb| !pb.is_empty()) {
            check("p_bem", pb.len())?;
            let idx: Vec<usize> = (0..n).filter(|&i| pb[i].is_some()).collect();
            if let (Some(&i0), Some(&i1)) = (idx.first(), idx.last()) {
                source = "bem";
                for &i in &idx {
                    p[i] = pb[i].map(cplx).unwrap_or(p[i]);
                }
                let (r0, r1) = (p[i0] / pl[i0], p[i1] / pl[i1]);
                for i in 0..i0 {
                    p[i] = pl[i] * r0;
                }
                for i in i1 + 1..n {
                    p[i] = pl[i] * r1;
                }
            }
        }
        let sim = &design.sim;
        let d = &self.derived;
        let res = [d.fs, d.fc, d.fb].into_iter().flatten().filter(|&x| x != 0.0).fold(None, |m: Option<f64>, x| Some(m.map_or(x, |m| m.max(x))));
        let (mut exc, mut xmax, mut pw, mut pe) = (vec![], vec![], vec![], vec![]);
        for (i, r) in self.drivers.iter().enumerate() {
            check(&format!("drivers[{i}].excursion_mm"), r.excursion_mm.len())?;
            check(&format!("drivers[{i}].power_w"), r.power_w.len())?;
            exc.push(nan(&r.excursion_mm));
            pw.push(nan(&r.power_w));
        }
        for s in &self.drivers_si {
            xmax.push(s.xmax.unwrap_or(0.0) * 1e3);
            pe.push(s.pe.unwrap_or(0.0));
        }
        if self.drivers.is_empty() {
            check("excursion_mm", self.excursion_mm.len())?;
            check("power_w", self.power_w.len())?;
            let si = self.driver_si.unwrap_or_default();
            exc = vec![nan(&self.excursion_mm)];
            xmax = vec![si.xmax.unwrap_or(0.0) * 1e3];
            pw = vec![nan(&self.power_w)];
            pe = vec![si.pe.unwrap_or(0.0)];
        }
        let pr_x = self.pr_excursion_mm.as_deref().map(nan);
        let pr_xmax = pr_x.as_ref().and_then(|_| Some(design.box_.pr.xmax).filter(|&x| x != 0.0));
        let port_v = if pr_x.is_none() && design.box_.box_type == BoxType::Vented { self.port_velocity_ms.as_deref().map(nan) } else { None };
        for (name, v) in [("pr_excursion_mm", &pr_x), ("port_velocity_ms", &port_v)] {
            if let Some(v) = v {
                check(name, v.len())?;
            }
        }
        // The Xmax/thermal limit of the lumped model moved to the scored P.
        let ms = self.max_spl.as_deref().map(nan).filter(|m| m.len() == n).map(|m| {
            m.iter().zip(p.iter().zip(&pl)).map(|(m, (a, b))| m + 20.0 * (a.norm().max(1e-30) / b.norm().max(1e-30)).log10()).collect()
        });
        let summ = if self.drivers.len() >= 2 {
            check("spl", self.spl.len())?;
            let mut inphase = vec![0.0; n];
            for (i, r) in self.drivers.iter().enumerate() {
                check(&format!("drivers[{i}].spl"), r.spl.len())?;
                for (acc, s) in inphase.iter_mut().zip(nan(&r.spl)) {
                    *acc += 10f64.powf(s / 20.0);
                }
            }
            Some(nan(&self.spl).iter().zip(&inphase).map(|(s, a)| s - 20.0 * a.max(1e-300).log10()).collect())
        } else {
            None
        };
        let p = p.iter().zip(&f).map(|(z, &fi)| z * Complex64::from_polar(1.0, 2.0 * PI * fi * sim.distance / C)).collect();
        Ok(Context {
            f,
            p,
            target,
            source: source.into(),
            voltage: sim.voltage,
            drive_v: None,
            f_res: res,
            excursion_mm: exc,
            xmax_mm: xmax,
            power_w: pw,
            pe_w: pe,
            port_velocity_ms: port_v,
            pr_excursion_mm: pr_x,
            pr_xmax_mm: pr_xmax,
            max_spl_db: ms,
            summation_db: summ,
            polars,
        })
    }
}
