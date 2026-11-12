//! Enclosure design parameters (JSON, catalogue units).
//!
//! Coordinate frame for the cabinet: the baffle is the +Z face, X is
//! horizontal and Y vertical; driver and port positions are measured from
//! the baffle centre (mm). Conversions to SI happen in `horn-lem`.

use serde::{Deserialize, Serialize};

/// Most drivers one design may hold.
pub const MAX_DRIVERS: usize = 4;

/// Complete description of one or more drivers in a box.
///
/// `drivers` is the source of truth. The legacy `driver`,
/// `cabinet.driver_x` and `cabinet.driver_y` fields mirror slot 0 so that
/// single-driver readers and old clients keep working: deserialising
/// re-mirrors them from slot 0 (or, for a design saved before driver
/// slots, builds slot 0 from them), [`EnclosureDesign::sync`] re-mirrors
/// after clamping, and serialisation writes both.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(from = "RawEnclosureDesign")]
pub struct EnclosureDesign {
    /// Always "enclosure"; distinguishes the family in saved designs.
    pub kind: String,
    pub name: String,
    /// Mirror of `drivers[0].driver` (read-only for new code).
    pub driver: Driver,
    /// Driver slots, 1..=[`MAX_DRIVERS`]. The lumped model (`horn-lem`)
    /// solves every slot; the vibration analysis takes one.
    pub drivers: Vec<DriverSlot>,
    /// How the slots are wired to the amplifier.
    pub wiring: Wiring,
    #[serde(rename = "box")]
    pub box_: BoxSpec,
    pub cabinet: Cabinet,
    pub sim: SimSpec,
    /// Look of the speaker from the `/design` page (form, materials, feet,
    /// waveguide …). Opaque here: kept through load, `sync` and save so a
    /// styled design survives a trip through the studio.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub style: Option<serde_json::Value>,
}

/// Wire form of [`EnclosureDesign`]: `drivers` may be missing (a design
/// saved before driver slots), in which case slot 0 is built from the
/// legacy `driver` and `cabinet.driver_x/y`.
#[derive(Deserialize)]
#[serde(default)]
struct RawEnclosureDesign {
    kind: String,
    name: String,
    driver: Driver,
    drivers: Option<Vec<DriverSlot>>,
    wiring: Wiring,
    #[serde(rename = "box")]
    box_: BoxSpec,
    cabinet: Cabinet,
    sim: SimSpec,
    style: Option<serde_json::Value>,
}

impl Default for RawEnclosureDesign {
    fn default() -> Self {
        let d = EnclosureDesign::default();
        Self { kind: d.kind, name: d.name, driver: d.driver, drivers: None, wiring: d.wiring, box_: d.box_, cabinet: d.cabinet, sim: d.sim, style: d.style }
    }
}

impl From<RawEnclosureDesign> for EnclosureDesign {
    fn from(r: RawEnclosureDesign) -> Self {
        let drivers = match r.drivers {
            Some(v) if !v.is_empty() => v,
            _ => vec![DriverSlot { driver: r.driver.clone(), x: r.cabinet.driver_x, y: r.cabinet.driver_y, ..DriverSlot::default() }],
        };
        let mut d = EnclosureDesign { kind: r.kind, name: r.name, driver: r.driver, drivers, wiring: r.wiring, box_: r.box_, cabinet: r.cabinet, sim: r.sim, style: r.style };
        d.mirror_slot0();
        d
    }
}

/// Electrical polarity of a driver slot.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Polarity {
    #[default]
    Normal,
    Inverted,
}

/// Passive filter in series with one driver slot (parallel wiring only).
///
/// JSON is internally tagged by `kind`. It is read through the flat
/// [`FilterRepr`] rather than serde's tagged-enum buffering, which costs
/// about 15 kB of wasm for the same format.
#[derive(Debug, Clone, Copy, PartialEq, Default, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", try_from = "FilterRepr")]
pub enum DriverFilter {
    #[default]
    None,
    /// Butterworth low-pass voltage transfer, cut-off `fc` (Hz), order 1..=4.
    Lowpass { fc: f64, order: u32 },
    /// Series inductor (mH) with its DC resistance (Ω).
    SeriesInductor { l_mh: f64, r_ohm: f64 },
    /// An ideal active (DSP) crossover channel: optional high-pass and
    /// low-pass sections (both: a band-pass), a gain and a delay. The
    /// amplifier drives the driver directly, so the filter draws no current.
    Active {
        #[serde(skip_serializing_if = "Option::is_none")]
        hp: Option<FilterSection>,
        #[serde(skip_serializing_if = "Option::is_none")]
        lp: Option<FilterSection>,
        gain_db: f64,
        delay_ms: f64,
    },
}

/// Alignment of an active filter section.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Alignment {
    /// Butterworth, order 1..=4 (−3 dB at fc).
    #[default]
    Butterworth,
    /// Linkwitz–Riley (a squared Butterworth), order 2, 4 or 8 (−6 dB at fc).
    LinkwitzRiley,
}

/// One high-pass or low-pass section of an active filter.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct FilterSection {
    /// Cut-off (Hz).
    pub fc: f64,
    pub order: u32,
    #[serde(default)]
    pub alignment: Alignment,
}

/// Wire form of [`DriverFilter`]: the tag plus every variant's fields.
#[derive(Deserialize)]
struct FilterRepr {
    kind: String,
    fc: Option<f64>,
    order: Option<u32>,
    l_mh: Option<f64>,
    r_ohm: Option<f64>,
    hp: Option<FilterSection>,
    lp: Option<FilterSection>,
    gain_db: Option<f64>,
    delay_ms: Option<f64>,
}

impl TryFrom<FilterRepr> for DriverFilter {
    type Error = String;

    fn try_from(r: FilterRepr) -> Result<Self, String> {
        let need = |v: Option<f64>, what: &str| v.ok_or_else(|| format!("{} filter needs `{what}`", r.kind));
        match r.kind.as_str() {
            "none" => Ok(DriverFilter::None),
            "lowpass" => Ok(DriverFilter::Lowpass { fc: need(r.fc, "fc")?, order: r.order.ok_or("lowpass filter needs `order`")? }),
            "series_inductor" => Ok(DriverFilter::SeriesInductor { l_mh: need(r.l_mh, "l_mh")?, r_ohm: r.r_ohm.unwrap_or(0.0) }),
            "active" => Ok(DriverFilter::Active { hp: r.hp, lp: r.lp, gain_db: r.gain_db.unwrap_or(0.0), delay_ms: r.delay_ms.unwrap_or(0.0) }),
            k => Err(format!("unknown filter kind `{k}`; expected none, lowpass, series_inductor or active")),
        }
    }
}

/// How the driver slots are connected to the amplifier.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Wiring {
    #[default]
    Parallel,
    Series,
}

/// One driver on the baffle: its parameters, centre (mm from the baffle
/// centre), polarity, filter and the volume it displaces in the box.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct DriverSlot {
    pub driver: Driver,
    pub x: f64,
    pub y: f64,
    pub polarity: Polarity,
    pub filter: DriverFilter,
    /// Volume the driver displaces inside the box (L); informational for
    /// now (`box.displacement` is what the net volume uses).
    pub displacement_l: Option<f64>,
    /// What the back of the diaphragm sees: the cabinet (`box`) or a
    /// sealed chamber of the driver's own (`sealed`: a tweeter, or a
    /// midrange with a closed basket; its T/S parameters are as mounted).
    #[serde(skip_serializing_if = "Chamber::is_box")]
    pub chamber: Chamber,
}

/// The back load of a driver slot.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Chamber {
    /// The diaphragm's back loads the cabinet (woofers).
    #[default]
    Box,
    /// The driver has its own sealed back chamber and does not see the box.
    Sealed,
}

impl Chamber {
    pub fn is_box(&self) -> bool {
        *self == Chamber::Box
    }
}

impl Default for DriverSlot {
    fn default() -> Self {
        Self { driver: Driver::default(), x: 0.0, y: 0.0, polarity: Polarity::Normal, filter: DriverFilter::None, displacement_l: None, chamber: Chamber::Box }
    }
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

/// Push a problem when `v` is not a positive finite number.
fn pos(name: &str, v: f64, errs: &mut Vec<String>) {
    if !(v.is_finite() && v > 0.0) {
        errs.push(format!("{name} must be positive"));
    }
}

/// Range checks of one driver; messages start with `prefix`
/// (`driver` for a single-driver design, `drivers.<i>.driver` otherwise).
pub fn validate_driver(prefix: &str, d: &Driver, errs: &mut Vec<String>) {
    // Format the field name only for a problem: validate runs on every edit.
    let pos = |n: &str, v: f64, errs: &mut Vec<String>| {
        if !(v.is_finite() && v > 0.0) {
            errs.push(format!("{prefix}.{n} must be positive"));
        }
    };
    pos("re", d.re, errs);
    pos("sd", d.sd, errs);
    if !(d.le.is_finite() && d.le >= 0.0) {
        errs.push(format!("{prefix}.le must be >= 0"));
    }
    if !d.has_set_a() && !d.has_set_b() {
        errs.push(format!("{prefix} needs Fs, Qms, Qes, Vas or Bl, Mms (or Mmd), Cms, Rms"));
    }
    for (n, v) in [("fs", d.fs), ("qms", d.qms), ("qes", d.qes), ("vas", d.vas), ("bl", d.bl), ("mms", d.mms), ("mmd", d.mmd), ("cms", d.cms)] {
        if let Some(v) = v {
            pos(n, v, errs);
        }
    }
    if let Some(r) = d.rms {
        if !(r.is_finite() && r >= 0.0) {
            errs.push(format!("{prefix}.rms must be >= 0"));
        }
    }
    if let Some(s) = d.semi_inductance {
        if !(0.0..=1.0).contains(&s.n) || s.k < 0.0 {
            errs.push(format!("{prefix}.semi_inductance needs k >= 0 and 0 <= n <= 1"));
        }
    }
}

/// Range checks of the filter of slot `i`.
fn validate_filter(i: usize, f: &DriverFilter, errs: &mut Vec<String>) {
    let prefix = format_args!("drivers.{i}.filter");
    match *f {
        DriverFilter::None => {}
        DriverFilter::Lowpass { fc, order } => {
            if !(fc.is_finite() && (20.0..=5000.0).contains(&fc)) {
                errs.push(format!("{prefix}.fc must be within 20..5000 Hz"));
            }
            if !(1..=4).contains(&order) {
                errs.push(format!("{prefix}.order must be within 1..4"));
            }
        }
        DriverFilter::SeriesInductor { l_mh, r_ohm } => {
            if !(l_mh.is_finite() && (0.05..=50.0).contains(&l_mh)) {
                errs.push(format!("{prefix}.l_mh must be within 0.05..50 mH"));
            }
            if !(r_ohm.is_finite() && r_ohm >= 0.0) {
                errs.push(format!("{prefix}.r_ohm must be >= 0"));
            }
        }
        DriverFilter::Active { hp, lp, gain_db, delay_ms } => {
            for (name, sec) in [("hp", hp), ("lp", lp)] {
                let Some(sec) = sec else { continue };
                if !(sec.fc.is_finite() && (10.0..=40000.0).contains(&sec.fc)) {
                    errs.push(format!("{prefix}.{name}.fc must be within 10..40000 Hz"));
                }
                let ok = match sec.alignment {
                    Alignment::Butterworth => (1..=4).contains(&sec.order),
                    Alignment::LinkwitzRiley => matches!(sec.order, 2 | 4 | 8),
                };
                if !ok {
                    errs.push(format!("{prefix}.{name}.order must be 1..4 (Butterworth) or 2, 4, 8 (Linkwitz-Riley)"));
                }
            }
            if let (Some(h), Some(l)) = (hp, lp) {
                if h.fc >= l.fc {
                    errs.push(format!("{prefix}: the high-pass ({:.0} Hz) must be below the low-pass ({:.0} Hz)", h.fc, l.fc));
                }
            }
            if !(gain_db.is_finite() && (-40.0..=20.0).contains(&gain_db)) {
                errs.push(format!("{prefix}.gain_db must be within -40..20 dB"));
            }
            if !(delay_ms.is_finite() && (0.0..=20.0).contains(&delay_ms)) {
                errs.push(format!("{prefix}.delay_ms must be within 0..20 ms"));
            }
        }
    }
}

impl EnclosureDesign {
    /// Copy slot 0 into the legacy mirror (`driver`, `cabinet.driver_x/y`).
    pub fn mirror_slot0(&mut self) {
        if let Some(s) = self.drivers.first() {
            self.driver = s.driver.clone();
            self.cabinet.driver_x = s.x;
            self.cabinet.driver_y = s.y;
        }
    }

    /// Slot 0, which the single-driver solvers use.
    pub fn slot0(&self) -> Result<&DriverSlot, String> {
        self.drivers.first().ok_or_else(|| "the design has no driver".to_string())
    }

    /// Error unless the design has exactly one driver slot (solvers that
    /// do not handle N drivers yet).
    pub fn single_driver(&self, what: &str) -> Result<&DriverSlot, String> {
        if self.drivers.len() > 1 {
            return Err(format!("{what} supports one driver; this design has {}", self.drivers.len()));
        }
        self.slot0()
    }

    /// Validate parameter ranges; returns human-readable problems.
    pub fn validate(&self) -> Result<(), Vec<String>> {
        let mut errs = Vec::new();
        let n = self.drivers.len();
        if !(1..=MAX_DRIVERS).contains(&n) {
            errs.push(format!("a design needs 1 to {MAX_DRIVERS} drivers (has {n})"));
        }
        for (i, s) in self.drivers.iter().enumerate() {
            if n == 1 {
                validate_driver("driver", &s.driver, &mut errs);
            } else {
                validate_driver(&format!("drivers.{i}.driver"), &s.driver, &mut errs);
            }
            for (k, v) in [("x", s.x), ("y", s.y)] {
                if !v.is_finite() {
                    errs.push(format!("drivers.{i}.{k} must be finite"));
                }
            }
            validate_filter(i, &s.filter, &mut errs);
            if let Some(v) = s.displacement_l {
                if !(v.is_finite() && v >= 0.0) {
                    errs.push(format!("drivers.{i}.displacement_l must be >= 0"));
                }
            }
        }
        if self.wiring == Wiring::Series && self.drivers.iter().any(|s| s.filter != DriverFilter::None) {
            errs.push("series wiring does not take per-driver filters; use parallel wiring or remove the filters".into());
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
