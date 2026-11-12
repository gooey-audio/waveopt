//! Search spec (TOML): the build, families, knobs, rules, budgets and
//! tiers, and the design builder that turns knob values into a synced
//! enclosure design with its rejection reasons.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use anyhow::{bail, Context as _, Result};
use horn_geometry::enclosure::design::{BoxType, PortPosition, PortShape};
use horn_geometry::enclosure::EnclosureDesign;
use serde::Deserialize;
use serde_json::Value;

/// Knobs computed by the builder rather than written to a design path.
pub const DERIVED: [&str; 4] = ["@driver_top", "@driver_gap", "@port_d", "@port_y_u"];

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Spec {
    pub id: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub question: String,
    pub seed: u64,
    /// Headline scorer (`flat` or `preference`); both are always stored.
    #[serde(default = "default_scorer")]
    pub scorer: String,
    /// Units of the max objective worth one unit of the min objective.
    #[serde(default = "one")]
    pub trade: f64,
    /// Two objectives: `[key, "min"]` and `[key, "max"]`. Keys are `score`
    /// or any field of the score's `figures` or `subscores`.
    pub objectives: Vec<[String; 2]>,
    pub build: Build,
    pub budget: Budget,
    pub tiers: Tiers,
    #[serde(default)]
    pub rules: Rules,
    #[serde(default)]
    pub local: LocalCfg,
    /// Knobs of every family.
    #[serde(default)]
    pub knobs: Vec<Knob>,
    pub families: Vec<Family>,
    /// Directory of the spec file (for a relative `build.base`).
    #[serde(skip)]
    pub dir: PathBuf,
}

fn default_scorer() -> String {
    "flat".into()
}
fn one() -> f64 {
    1.0
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Build {
    /// Base design: a JSON path (relative to the spec), `preset:<name>` or `blob:<name>`.
    pub base: String,
    /// Design paths set on every family, e.g. `"sim.voltage" = 2.83`.
    #[serde(default)]
    pub set: BTreeMap<String, toml::Value>,
    #[serde(default)]
    pub target: horn_score::Target,
    #[serde(default)]
    pub assumptions: Vec<String>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Budget {
    /// Valid sampled designs per family.
    pub n_valid: usize,
    /// Designs per family sent to the BEM at the screen tier.
    pub n_bem: usize,
    /// BEM solves per local-search run (two runs per family).
    pub local_budget: usize,
    /// Designs in the final shortlist.
    pub n_select: usize,
    pub max_per_family: usize,
    /// LHS batches of `n_valid` draws before a family gives up.
    #[serde(default = "forty")]
    pub max_batches: usize,
}

fn forty() -> usize {
    40
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tiers {
    /// BEM tier of the `bem` and `local` stages.
    pub screen: String,
    /// BEM tier of the finalists.
    pub rescore: String,
}

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rules {
    pub min_vb_l: Option<f64>,
    /// Height / width of the cabinet.
    pub min_aspect: Option<f64>,
    pub max_aspect: Option<f64>,
    /// A port must end at least this far (mm) from the opposite inner wall.
    pub inner_depth_margin: Option<f64>,
    /// Clearance (mm) between a front port and the lowest cone (`@port_y_u`).
    #[serde(default = "ten")]
    pub port_clear: f64,
}

fn ten() -> f64 {
    10.0
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LocalCfg {
    /// First step, as a fraction of each knob's range.
    #[serde(default = "step0")]
    pub step: f64,
    #[serde(default = "min_step0")]
    pub min_step: f64,
}

fn step0() -> f64 {
    0.12
}
fn min_step0() -> f64 {
    0.02
}

impl Default for LocalCfg {
    fn default() -> Self {
        Self { step: step0(), min_step: min_step0() }
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Family {
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub blurb: String,
    #[serde(default)]
    pub set: BTreeMap<String, toml::Value>,
    #[serde(default)]
    pub knobs: Vec<Knob>,
}

/// A continuous knob `{path, lo, hi, log?}` or a categorical one
/// `{path, values}`. The unit value u ∈ [0, 1] maps linearly (or
/// geometrically with `log`) onto [lo, hi], or picks `values[⌊u·n⌋]`.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Knob {
    pub path: String,
    pub lo: Option<f64>,
    pub hi: Option<f64>,
    #[serde(default)]
    pub log: bool,
    pub values: Option<Vec<toml::Value>>,
}

impl Knob {
    pub fn value(&self, u: f64) -> Value {
        let u = u.clamp(0.0, 1.0);
        if let Some(vals) = &self.values {
            let k = ((u * vals.len() as f64) as usize).min(vals.len() - 1);
            return toml_to_json(&vals[k]);
        }
        let (lo, hi) = (self.lo.unwrap_or(0.0), self.hi.unwrap_or(1.0));
        let x = if self.log { lo * (hi / lo).powf(u) } else { lo + u * (hi - lo) };
        serde_json::json!(round(x, 4))
    }

    fn check(&self) -> Result<()> {
        let p = &self.path;
        if p.starts_with('@') && !DERIVED.contains(&p.as_str()) {
            bail!("knob {p}: unknown derived knob (one of {})", DERIVED.join(", "));
        }
        match (&self.values, self.lo, self.hi) {
            (Some(v), None, None) if !v.is_empty() => Ok(()),
            (None, Some(lo), Some(hi)) if lo.is_finite() && hi.is_finite() && hi > lo && (!self.log || lo > 0.0) => Ok(()),
            _ => bail!("knob {p}: give lo < hi (lo > 0 with log) or a non-empty values list"),
        }
    }
}

pub fn round(x: f64, d: i32) -> f64 {
    let k = 10f64.powi(d);
    (x * k).round() / k
}

pub fn toml_to_json(v: &toml::Value) -> Value {
    serde_json::to_value(v).unwrap_or(Value::Null)
}

impl Spec {
    pub fn load(path: &str) -> Result<(Spec, String)> {
        let text = std::fs::read_to_string(path).with_context(|| format!("reading the spec {path}"))?;
        let mut spec: Spec = toml::from_str(&text).with_context(|| format!("parsing the spec {path}"))?;
        spec.dir = Path::new(path).parent().map(Path::to_path_buf).unwrap_or_default();
        spec.check()?;
        Ok((spec, text))
    }

    fn check(&self) -> Result<()> {
        if self.families.is_empty() {
            bail!("the spec has no families");
        }
        let mut seen = std::collections::BTreeSet::new();
        for f in &self.families {
            if f.id.is_empty() || !f.id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') || !seen.insert(&f.id) {
                bail!("family id {:?} must be unique and alphanumeric", f.id);
            }
        }
        for k in self.knobs.iter().chain(self.families.iter().flat_map(|f| &f.knobs)) {
            k.check()?;
        }
        self.keys()?;
        self.scorer.parse::<horn_score::Scorer>().map_err(|e| anyhow::anyhow!(e))?;
        self.build.target.validate().map_err(|e| anyhow::anyhow!("build.target: {e}"))?;
        for t in [&self.tiers.screen, &self.tiers.rescore] {
            crate::cabinet_bem::tier(t)?;
        }
        if !(self.trade.is_finite() && self.trade > 0.0) {
            bail!("trade must be positive");
        }
        Ok(())
    }

    /// (key to minimise, key to maximise).
    pub fn keys(&self) -> Result<(String, String)> {
        let find = |dir: &str| self.objectives.iter().find(|o| o[1] == dir).map(|o| o[0].clone());
        match (self.objectives.len(), find("min"), find("max")) {
            (2, Some(a), Some(b)) => Ok((a, b)),
            _ => bail!("objectives must be two: [key, \"min\"] and [key, \"max\"]"),
        }
    }

    pub fn family(&self, id: &str) -> Result<&Family> {
        self.families.iter().find(|f| f.id == id).with_context(|| format!("no family {id}"))
    }

    /// Knobs of a family: the common ones then its own.
    pub fn knobs_for(&self, fam: &Family) -> Vec<Knob> {
        self.knobs.iter().chain(&fam.knobs).cloned().collect()
    }

    /// The base design JSON.
    pub fn base_json(&self) -> Result<Value> {
        let b = &self.build.base;
        let src = if b.starts_with("preset:") || b.starts_with("blob:") || Path::new(b).is_absolute() { b.clone() } else { self.dir.join(b).to_string_lossy().into_owned() };
        let d = crate::enclosure::read_design(&src).with_context(|| format!("build.base {b}"))?;
        Ok(serde_json::to_value(d)?)
    }
}

/// Set `path` (dotted, numeric segments index arrays) in a JSON object,
/// creating objects on the way.
pub fn put(v: &mut Value, path: &str, x: Value) -> Result<()> {
    let segs: Vec<&str> = path.split('.').collect();
    let mut cur = v;
    for (i, s) in segs.iter().enumerate() {
        let last = i + 1 == segs.len();
        cur = match cur {
            Value::Array(a) => {
                let k: usize = s.parse().with_context(|| format!("{path}: {s} is not an index"))?;
                let n = a.len();
                a.get_mut(k).with_context(|| format!("{path}: index {k} out of range ({n} items)"))?
            }
            Value::Object(m) => {
                if last {
                    m.insert((*s).to_string(), x);
                    return Ok(());
                }
                m.entry((*s).to_string()).or_insert_with(|| Value::Object(Default::default()))
            }
            _ => bail!("{path}: {s} is inside a value that is not an object"),
        };
        if last {
            *cur = x;
            return Ok(());
        }
    }
    Ok(())
}

/// Knob values of a family at unit point `u` (knob order).
pub fn unit_values(knobs: &[Knob], u: &[f64]) -> Vec<(String, Value)> {
    knobs.iter().zip(u).map(|(k, &x)| (k.path.clone(), k.value(x))).collect()
}

/// Lowest and highest port-row centre (mm) that keeps the ports on their
/// panel and, on the baffle, `clear` mm below the lowest cone. lo > hi
/// when there is no room.
pub fn port_y_span(d: &EnclosureDesign, clear: f64) -> (f64, f64) {
    let (_, hy) = d.inner_half_extents();
    let ry = 0.5 * d.box_.port.size_mm().1;
    let (lo, mut hi) = (-hy + ry, hy - ry);
    if d.box_.port.position == PortPosition::Front {
        if let Some(low) = d.drivers.iter().min_by(|a, b| a.y.total_cmp(&b.y)) {
            hi = hi.min(low.y - low.driver.radius_mm() - clear - ry);
        }
    }
    (lo, hi)
}

/// Build the synced design `id` of family `fam` from knob values, and its
/// rejection reasons (empty: valid). Reasons read `category: detail`.
pub fn build_design(spec: &Spec, base: &Value, fam: &Family, values: &[(String, Value)], id: &str) -> Result<(EnclosureDesign, Vec<String>)> {
    let mut v = base.clone();
    for (k, x) in spec.build.set.iter().chain(&fam.set) {
        put(&mut v, k, toml_to_json(x)).with_context(|| format!("set {k}"))?;
    }
    let get = |k: &str| values.iter().find(|(p, _)| p == k).and_then(|(_, x)| x.as_f64());
    for (k, x) in values {
        if !k.starts_with('@') {
            put(&mut v, k, x.clone()).with_context(|| format!("knob {k}"))?;
        }
    }
    let mut d: EnclosureDesign = serde_json::from_value(v).context("the knob values do not make a valid design JSON")?;
    d.name = id.to_string();
    let mut reasons = Vec::new();

    // Vertical driver stack at x = 0.
    let mut intended: Option<Vec<f64>> = None;
    if let Some(top) = get("@driver_top") {
        let gap = get("@driver_gap").unwrap_or(0.0);
        let y0 = 0.5 * d.cabinet.height - top;
        let ys: Vec<f64> = (0..d.drivers.len()).map(|k| round(y0 - k as f64 * gap, 3)).collect();
        for (s, &y) in d.drivers.iter_mut().zip(&ys) {
            s.x = 0.0;
            s.y = y;
        }
        intended = Some(ys);
    }
    if d.box_.box_type != BoxType::Vented {
        d.box_.fb = None;
    }
    if d.box_.box_type == BoxType::Vented {
        if let Some(dia) = get("@port_d") {
            d.box_.port.shape = PortShape::Round { diameter: dia };
            if d.box_.fb.is_some() {
                d.box_.port.length = None;
            }
        }
        if let Some(u) = get("@port_y_u") {
            let (lo, hi) = port_y_span(&d, spec.rules.port_clear);
            d.cabinet.port_x = 0.0;
            if hi >= lo {
                d.cabinet.port_y = round(lo + u * (hi - lo), 3);
            } else {
                d.cabinet.port_y = round(lo, 3);
                reasons.push("port: no room for the port below the woofers".to_string());
            }
        }
    }
    d.mirror_slot0();
    d.sync();

    if let Some(ys) = intended {
        for (k, (s, y)) in d.drivers.iter().zip(&ys).enumerate() {
            if (s.y - y).abs() > 0.5 {
                reasons.push(format!("driver: woofer {} does not fit on the baffle (moved {:+.0} mm)", k + 1, s.y - y));
            }
        }
    }
    let fit = d.fit_problems();
    for e in &fit {
        reasons.push(format!("fit: {e}"));
    }
    if let Err(errs) = d.validate() {
        for e in errs.into_iter().filter(|e| !fit.contains(e)) {
            reasons.push(format!("check: {e}"));
        }
    }
    let c = &d.cabinet;
    if d.box_.box_type == BoxType::Vented {
        match (d.box_.fb, d.box_.port.length) {
            (Some(fb), _) => reasons.push(format!("port: Fb {fb:.1} Hz cannot be reached in this box")),
            (None, None) => reasons.push("port: no port length".into()),
            (None, Some(len)) => {
                if let Some(m) = spec.rules.inner_depth_margin {
                    let inner = c.depth - 2.0 * c.wall;
                    if len > inner - m {
                        reasons.push(format!("port: {len:.0} mm long, more than the inner depth {inner:.0} mm - {m:.0} mm"));
                    }
                }
            }
        }
    }
    if let Some(m) = spec.rules.min_vb_l {
        if d.box_.vb < m {
            reasons.push(format!("volume: Vb {:.1} L < {m} L", d.box_.vb));
        }
    }
    let aspect = c.height / c.width;
    if let Some(m) = spec.rules.min_aspect {
        if aspect < m {
            reasons.push(format!("shape: height/width {aspect:.2} < {m}"));
        }
    }
    if let Some(m) = spec.rules.max_aspect {
        if aspect > m {
            reasons.push(format!("shape: height/width {aspect:.2} > {m}"));
        }
    }
    Ok((d, reasons))
}

/// The counting key of a rejection reason: the text before the first `:`.
pub fn reason_key(r: &str) -> String {
    r.split(':').next().unwrap_or(r).trim().to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    pub fn ehr1() -> Spec {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../specs/ehr1.toml");
        Spec::load(path).unwrap().0
    }

    #[test]
    fn put_sets_nested_paths() {
        let mut v = serde_json::json!({"a": {"b": 1}, "l": [{"x": 1}, {"x": 2}]});
        put(&mut v, "a.b", 2.into()).unwrap();
        put(&mut v, "a.c.d", 3.into()).unwrap();
        put(&mut v, "l.1.x", 5.into()).unwrap();
        assert_eq!(v, serde_json::json!({"a": {"b": 2, "c": {"d": 3}}, "l": [{"x": 1}, {"x": 5}]}));
        assert!(put(&mut v, "l.7.x", 1.into()).is_err());
    }

    #[test]
    fn knob_values() {
        let k = Knob { path: "x".into(), lo: Some(150.0), hi: Some(600.0), log: true, values: None };
        assert_eq!(k.value(0.0), serde_json::json!(150.0));
        assert_eq!(k.value(0.5), serde_json::json!(300.0));
        let c = Knob { path: "y".into(), lo: None, hi: None, log: false, values: Some(vec![1.into(), 2.into()]) };
        assert_eq!(c.value(0.49), serde_json::json!(1));
        assert_eq!(c.value(1.0), serde_json::json!(2));
    }

    #[test]
    fn ehr1_mid_point_is_valid_in_every_family() {
        let spec = ehr1();
        let base = spec.base_json().unwrap();
        for fam in &spec.families {
            let knobs = spec.knobs_for(fam);
            let vals = unit_values(&knobs, &vec![0.5; knobs.len()]);
            let (d, reasons) = build_design(&spec, &base, fam, &vals, "mid").unwrap();
            assert!(reasons.is_empty(), "{}: {reasons:?}", fam.id);
            assert_eq!(d.drivers.len(), 2);
            assert!(d.drivers.iter().all(|s| s.x == 0.0));
            if fam.id == "C2" {
                assert_eq!(d.box_.box_type, BoxType::Closed);
            } else {
                assert!(d.box_.port.length.is_some() && d.box_.fb.is_none(), "{}", fam.id);
            }
        }
    }

    #[test]
    fn rules_reject() {
        let spec = ehr1();
        let base = spec.base_json().unwrap();
        let fam = spec.family("V2P").unwrap();
        let knobs = spec.knobs_for(fam);
        let mut vals = unit_values(&knobs, &vec![0.5; knobs.len()]);
        for (k, v) in vals.iter_mut() {
            match k.as_str() {
                "cabinet.width" => *v = 320.0.into(),
                "cabinet.height" => *v = 600.0.into(),
                _ => {}
            }
        }
        let (_, reasons) = build_design(&spec, &base, fam, &vals, "x").unwrap();
        assert!(reasons.iter().any(|r| r.starts_with("shape:")), "{reasons:?}");
    }
}
