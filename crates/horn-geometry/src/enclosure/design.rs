//! Enclosure design parameters (JSON, catalogue units).
//!
//! Coordinate frame for the cabinet: the baffle is the +Z face, X is
//! horizontal and Y vertical; driver and port positions are measured from
//! the baffle centre (mm). Conversions to SI happen in `horn-lem`.

use serde::{Deserialize, Serialize};

/// Complete description of a driver in a box.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct EnclosureDesign {
    /// Always "enclosure"; distinguishes the family in saved designs.
    pub kind: String,
    pub name: String,
    pub driver: Driver,
    #[serde(rename = "box")]
    pub box_: BoxSpec,
    pub cabinet: Cabinet,
    pub sim: SimSpec,
}

/// Semi-inductance (Leach): Z = K (jω)^n, with K in Ω·s^n.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SemiInductance {
    pub k: f64,
    pub n: f64,
}

impl Default for SemiInductance {
    fn default() -> Self {
        Self { k: 0.0, n: 0.7 }
    }
}

/// Driver parameters. Give either set A (Fs, Qms, Qes, Vas) or set B
/// (Bl, Mms or Mmd, Cms, Rms); set B wins when both are present.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Driver {
    /// Name of the built-in driver this was loaded from (informational).
    pub preset: Option<String>,
    /// DC voice-coil resistance (Ω).
    pub re: f64,
    /// Voice-coil inductance (mH).
    pub le: f64,
    pub semi_inductance: Option<SemiInductance>,
    /// Use the lumped electro-mechanical parameters (set B) in the UI.
    pub use_lumped: bool,
    // Set A: small-signal Thiele/Small.
    pub fs: Option<f64>,
    pub qms: Option<f64>,
    pub qes: Option<f64>,
    /// Equivalent compliance volume (L).
    pub vas: Option<f64>,
    // Set B: lumped electro-mechanical.
    /// Force factor (T·m).
    pub bl: Option<f64>,
    /// Moving mass including the air load (g).
    pub mms: Option<f64>,
    /// Moving mass without the air load (g).
    pub mmd: Option<f64>,
    /// Suspension compliance (mm/N).
    pub cms: Option<f64>,
    /// Mechanical resistance (kg/s).
    pub rms: Option<f64>,
    /// Effective piston area (cm²).
    pub sd: f64,
    /// Linear excursion, one-way peak (mm).
    pub xmax: f64,
    /// Thermal power rating (W).
    pub pe: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BoxType {
    InfiniteBaffle,
    Closed,
    Vented,
    PassiveRadiator,
}

/// Damping material in the box: raises the effective volume.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Fill {
    None,
    Light,
    Heavy,
}

impl Fill {
    /// Effective volume factor (isothermal gain from fibrous filling).
    pub fn factor(self) -> f64 {
        match self {
            Fill::None => 1.0,
            Fill::Light => 1.08,
            Fill::Heavy => 1.18,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct BoxSpec {
    #[serde(rename = "type")]
    pub box_type: BoxType,
    /// Net internal volume (L). Derived from the cabinet by
    /// [`EnclosureDesign::sync`]; only set by hand for CLI designs.
    pub vb: f64,
    /// Driver, bracing and other displacement taken off the cabinet's
    /// internal volume (L).
    pub displacement: f64,
    pub fill: Fill,
    /// Absorption loss Q (box filling).
    pub qa: f64,
    /// Leakage loss Q (0 = no leakage).
    pub ql: f64,
    /// Port loss Q.
    pub qp: f64,
    /// Target tuning frequency (Hz); vented boxes give Fb or `port.length`.
    pub fb: Option<f64>,
    pub port: Port,
    pub pr: PassiveRadiator,
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum PortShape {
    /// Round port, inner diameter (mm).
    Round { diameter: f64 },
    /// Rectangular slot (mm).
    Rect { width: f64, height: f64 },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PortEnds {
    BothFlanged,
    OneFlanged,
    BothFree,
}

impl PortEnds {
    /// End correction ΔL = k · r_port (both ends together).
    pub fn end_correction(self) -> f64 {
        match self {
            PortEnds::BothFlanged => 1.70,
            PortEnds::OneFlanged => 1.46,
            PortEnds::BothFree => 1.22,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PortPosition {
    Front,
    Rear,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Port {
    pub count: u32,
    pub shape: PortShape,
    /// Physical port length (mm). When `box.fb` is set the length is derived
    /// (and [`EnclosureDesign::sync`] stores it here).
    pub length: Option<f64>,
    pub ends: PortEnds,
    pub position: PortPosition,
}

/// Passive radiator. Give either the mechanical set (`mmp`, `cmp`, `rmp`)
/// or the acoustic set (`fp`, `vap`, `qmp`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PassiveRadiator {
    /// Number of identical radiators.
    pub count: u32,
    /// Effective area of one radiator (cm²).
    pub sp: f64,
    /// Free-air resonance (Hz), including any added mass.
    pub fp: Option<f64>,
    /// Compliance volume (L).
    pub vap: Option<f64>,
    /// Moving mass (g).
    pub mmp: Option<f64>,
    /// Compliance (mm/N).
    pub cmp: Option<f64>,
    /// Mechanical resistance (kg/s).
    pub rmp: Option<f64>,
    pub qmp: f64,
    /// Linear excursion (mm).
    pub xmax: f64,
}

/// Placed radiator on an uploaded cabinet (Phase 3).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Radiator {
    /// "cone" or "port".
    pub role: String,
    pub centre_mm: [f64; 3],
    pub normal: [f64; 3],
    pub diameter_mm: Option<f64>,
    pub width_mm: Option<f64>,
    pub height_mm: Option<f64>,
    pub driver_index: u32,
}

impl Default for Radiator {
    fn default() -> Self {
        Self { role: "cone".into(), centre_mm: [0.0; 3], normal: [0.0, 0.0, 1.0], diameter_mm: None, width_mm: None, height_mm: None, driver_index: 0 }
    }
}

/// Cabinet outline for the radiation model and the 3D preview.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Cabinet {
    /// "parametric" (rounded box) or "upload".
    pub source: String,
    /// External dimensions (mm).
    pub width: f64,
    pub height: f64,
    pub depth: f64,
    pub edge_radius: f64,
    /// Wall thickness (mm); sets the internal volume.
    pub wall: f64,
    /// Driver and port centres above the baffle centre (mm).
    pub driver_y: f64,
    pub port_y: f64,
    /// Horizontal offsets from the baffle centre (mm); non-zero breaks the
    /// mirror symmetry of the BEM model.
    pub driver_x: f64,
    pub port_x: f64,
    /// Uploaded cabinet id (Phase 3).
    pub upload: Option<String>,
    /// Internal volume of an uploaded cabinet (L), measured or estimated.
    pub inner_volume: Option<f64>,
    pub radiators: Vec<Radiator>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Space {
    /// 2π: the box in an infinite baffle (wall).
    Half,
    /// 4π: free field, no baffle step.
    Full,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SimSpec {
    /// Source voltage (V rms).
    pub voltage: f64,
    pub space: Space,
    /// Listening distance (m).
    pub distance: f64,
    pub f_lo: f64,
    pub f_hi: f64,
    pub n: usize,
    /// Series resistance of cables / crossover (Ω).
    pub rg: f64,
}

impl Default for EnclosureDesign {
    fn default() -> Self {
        crate::enclosure::presets::vented_20l()
    }
}

impl Default for Driver {
    fn default() -> Self {
        crate::enclosure::drivers::all().into_iter().next().expect("driver presets").driver
    }
}

impl Default for BoxSpec {
    fn default() -> Self {
        Self {
            box_type: BoxType::Closed,
            vb: 10.0,
            fill: Fill::None,
            qa: 100.0,
            ql: 0.0,
            qp: 100.0,
            fb: None,
            displacement: 0.0,
            port: Port::default(),
            pr: PassiveRadiator::default(),
        }
    }
}

impl Default for Port {
    fn default() -> Self {
        Self { count: 1, shape: PortShape::Round { diameter: 50.0 }, length: None, ends: PortEnds::OneFlanged, position: PortPosition::Front }
    }
}

impl Default for PassiveRadiator {
    fn default() -> Self {
        Self { count: 1, sp: 330.0, fp: None, vap: None, mmp: Some(150.0), cmp: Some(0.35), rmp: None, qmp: 6.0, xmax: 15.0 }
    }
}

impl Default for Cabinet {
    fn default() -> Self {
        Self {
            source: "parametric".into(),
            width: 220.0,
            height: 360.0,
            depth: 280.0,
            edge_radius: 12.0,
            wall: 18.0,
            driver_y: 40.0,
            port_y: -110.0,
            driver_x: 0.0,
            port_x: 0.0,
            upload: None,
            inner_volume: None,
            radiators: vec![],
        }
    }
}

impl Default for SimSpec {
    fn default() -> Self {
        Self { voltage: 2.83, space: Space::Half, distance: 1.0, f_lo: 10.0, f_hi: 2000.0, n: 200, rg: 0.0 }
    }
}

impl Port {
    /// Cross-section of one port (mm²).
    pub fn area_mm2(&self) -> f64 {
        match self.shape {
            PortShape::Round { diameter } => 0.25 * std::f64::consts::PI * diameter * diameter,
            PortShape::Rect { width, height } => width * height,
        }
    }

    /// Outer size of one port on the baffle (w, h) in mm.
    pub fn size_mm(&self) -> (f64, f64) {
        match self.shape {
            PortShape::Round { diameter } => (diameter, diameter),
            PortShape::Rect { width, height } => (width, height),
        }
    }
}

impl Driver {
    pub fn has_set_a(&self) -> bool {
        self.fs.is_some() && self.qms.is_some() && self.qes.is_some() && self.vas.is_some()
    }

    pub fn has_set_b(&self) -> bool {
        self.bl.is_some() && (self.mms.is_some() || self.mmd.is_some()) && self.cms.is_some() && self.rms.is_some()
    }

    /// Piston radius (mm).
    pub fn radius_mm(&self) -> f64 {
        (self.sd * 100.0 / std::f64::consts::PI).sqrt()
    }
}

impl EnclosureDesign {
    /// Validate parameter ranges; returns human-readable problems.
    pub fn validate(&self) -> Result<(), Vec<String>> {
        let mut errs = Vec::new();
        let d = &self.driver;
        let pos = |name: &str, v: f64, errs: &mut Vec<String>| {
            if !(v.is_finite() && v > 0.0) {
                errs.push(format!("{name} must be positive"));
            }
        };
        pos("driver.re", d.re, &mut errs);
        pos("driver.sd", d.sd, &mut errs);
        if !(d.le.is_finite() && d.le >= 0.0) {
            errs.push("driver.le must be >= 0".into());
        }
        if !d.has_set_a() && !d.has_set_b() {
            errs.push("driver needs Fs, Qms, Qes, Vas or Bl, Mms (or Mmd), Cms, Rms".into());
        }
        for (n, v) in [("driver.fs", d.fs), ("driver.qms", d.qms), ("driver.qes", d.qes), ("driver.vas", d.vas), ("driver.bl", d.bl), ("driver.mms", d.mms), ("driver.mmd", d.mmd), ("driver.cms", d.cms)] {
            if let Some(v) = v {
                pos(n, v, &mut errs);
            }
        }
        if let Some(r) = d.rms {
            if !(r.is_finite() && r >= 0.0) {
                errs.push("driver.rms must be >= 0".into());
            }
        }
        if let Some(s) = d.semi_inductance {
            if !(0.0..=1.0).contains(&s.n) || s.k < 0.0 {
                errs.push("driver.semi_inductance needs k >= 0 and 0 <= n <= 1".into());
            }
        }
        let b = &self.box_;
        if b.box_type != BoxType::InfiniteBaffle {
            pos("box.vb", b.vb, &mut errs);
            pos("box.qa", b.qa, &mut errs);
            if !(b.displacement.is_finite() && b.displacement >= 0.0) {
                errs.push("box.displacement must be >= 0".into());
            }
        }
        if b.ql < 0.0 {
            errs.push("box.ql must be >= 0 (0 = no leakage)".into());
        }
        match b.box_type {
            BoxType::Vented => {
                pos("box.qp", b.qp, &mut errs);
                if b.port.count == 0 {
                    errs.push("box.port.count must be at least 1".into());
                }
                match b.port.shape {
                    PortShape::Round { diameter } => pos("box.port.shape.diameter", diameter, &mut errs),
                    PortShape::Rect { width, height } => {
                        pos("box.port.shape.width", width, &mut errs);
                        pos("box.port.shape.height", height, &mut errs);
                    }
                }
                match (b.fb, b.port.length) {
                    (Some(fb), _) => pos("box.fb", fb, &mut errs),
                    (None, Some(l)) => pos("box.port.length", l, &mut errs),
                    (None, None) => errs.push("vented box needs box.fb or box.port.length".into()),
                }
            }
            BoxType::PassiveRadiator => {
                let p = &b.pr;
                pos("box.pr.sp", p.sp, &mut errs);
                pos("box.pr.qmp", p.qmp, &mut errs);
                if p.count == 0 {
                    errs.push("box.pr.count must be at least 1".into());
                }
                let mech = p.mmp.is_some() && p.cmp.is_some();
                let acou = p.fp.is_some() && p.vap.is_some();
                if !mech && !acou {
                    errs.push("passive radiator needs Mmp and Cmp, or Fp and Vap".into());
                }
            }
            _ => {}
        }
        let c = &self.cabinet;
        if c.source != "upload" {
            pos("cabinet.width", c.width, &mut errs);
            pos("cabinet.height", c.height, &mut errs);
            pos("cabinet.depth", c.depth, &mut errs);
            if c.edge_radius < 0.0 || c.edge_radius > 0.45 * c.width.min(c.height).min(c.depth) {
                errs.push("cabinet.edge_radius must be within 0..0.45 × the smallest side".into());
            }
            errs.extend(self.fit_problems());
        }
        let s = &self.sim;
        pos("sim.voltage", s.voltage, &mut errs);
        pos("sim.distance", s.distance, &mut errs);
        if !(s.f_lo > 0.0 && s.f_hi > s.f_lo) {
            errs.push("sim needs 0 < f_lo < f_hi".into());
        }
        if !(8..=4000).contains(&s.n) {
            errs.push("sim.n must be within 8..4000".into());
        }
        if s.rg < 0.0 {
            errs.push("sim.rg must be >= 0".into());
        }
        if errs.is_empty() {
            Ok(())
        } else {
            Err(errs)
        }
    }
}
