//! `design.structure`: the structural analysis settings (SI units unless a
//! field name says otherwise). Unknown keys are rejected; missing keys take
//! the defaults below. [`Settings::validate`] reports every range problem.

use serde::{Deserialize, Deserializer, Serialize};

use crate::materials;

pub const MAX_BRACES: usize = 12;
pub const MAX_EXCITATIONS: usize = 6;
pub const MAX_SHELVES: usize = 4;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Axis {
    X,
    Y,
    Z,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Support {
    Clamped,
    SimplySupported,
    Elastic,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Pressure {
    Uniform,
    Coupled,
}

/// Cabinet walls, in the order of the assembly.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Wall {
    Front,
    Rear,
    Left,
    Right,
    Bottom,
    Top,
}

impl Wall {
    pub const ALL: [Wall; 6] = [Wall::Front, Wall::Rear, Wall::Left, Wall::Right, Wall::Bottom, Wall::Top];

    pub fn name(self) -> &'static str {
        match self {
            Wall::Front => "front",
            Wall::Rear => "rear",
            Wall::Left => "left",
            Wall::Right => "right",
            Wall::Bottom => "bottom",
            Wall::Top => "top",
        }
    }

    pub fn index(self) -> usize {
        Wall::ALL.iter().position(|&w| w == self).unwrap()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Orthotropic {
    pub e2_pa: f64,
    pub g12_pa: f64,
    #[serde(default)]
    pub g13_pa: Option<f64>,
    #[serde(default)]
    pub g23_pa: Option<f64>,
}

/// Panel material. A known `preset` fills the fields that are not given;
/// editing a value in the UI clears the preset (it is only a label).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "MaterialIn")]
pub struct Material {
    pub preset: Option<String>,
    pub young_pa: f64,
    pub poisson: f64,
    pub density_kg_m3: f64,
    pub loss_factor: f64,
    pub orthotropic: Option<Orthotropic>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MaterialIn {
    #[serde(default)]
    preset: Option<String>,
    young_pa: Option<f64>,
    poisson: Option<f64>,
    density_kg_m3: Option<f64>,
    loss_factor: Option<f64>,
    /// Missing: from the preset; `null`: isotropic.
    #[serde(default, deserialize_with = "present")]
    orthotropic: Option<Option<Orthotropic>>,
}

fn present<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<Option<T>>, D::Error> {
    Option::<T>::deserialize(d).map(Some)
}

impl TryFrom<MaterialIn> for Material {
    type Error = String;
    fn try_from(m: MaterialIn) -> Result<Self, String> {
        let base = match m.preset.as_deref() {
            Some(id) => *materials::by_id(id).ok_or_else(|| format!("unknown material preset {id}"))?,
            None => *materials::by_id("mdf").unwrap(),
        };
        let from_preset = m.preset.is_some();
        let orthotropic = match m.orthotropic {
            Some(o) => o,
            None if from_preset => base.orthotropic.map(|o| Orthotropic { e2_pa: o.e2_pa, g12_pa: o.g12_pa, g13_pa: o.g13_pa, g23_pa: o.g23_pa }),
            None => None,
        };
        Ok(Material {
            preset: m.preset,
            young_pa: m.young_pa.unwrap_or(base.young_pa),
            poisson: m.poisson.unwrap_or(base.poisson),
            density_kg_m3: m.density_kg_m3.unwrap_or(base.density_kg_m3),
            loss_factor: m.loss_factor.unwrap_or(base.loss_factor),
            orthotropic,
        })
    }
}

impl Default for Material {
    fn default() -> Self {
        Material::try_from(MaterialIn { preset: None, young_pa: None, poisson: None, density_kg_m3: None, loss_factor: None, orthotropic: None }).unwrap()
    }
}

impl Material {
    pub fn preset(id: &str) -> Option<Material> {
        Material::try_from(MaterialIn { preset: Some(id.into()), young_pa: None, poisson: None, density_kg_m3: None, loss_factor: None, orthotropic: None }).ok()
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Brace {
    pub axis: Axis,
    /// Fractions of the two perpendicular interior spans, measured from minima.
    pub u: f64,
    pub v: f64,
    pub width_mm: f64,
    pub depth_mm: f64,
    pub joint_stiffness_n_m: f64,
}

impl Default for Brace {
    fn default() -> Self {
        Self { axis: Axis::X, u: 0.5, v: 0.5, width_mm: 25.0, depth_mm: 25.0, joint_stiffness_n_m: 1e8 }
    }
}

/// Per-wall overrides of `cabinet.wall` and the cabinet material.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct PanelOverride {
    pub thickness_mm: Option<f64>,
    pub material: Option<Material>,
    /// Face grain along the panel's `u` axis (0) or `v` axis (90).
    pub grain: u32,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Panels {
    pub front: Option<PanelOverride>,
    pub rear: Option<PanelOverride>,
    pub left: Option<PanelOverride>,
    pub right: Option<PanelOverride>,
    pub bottom: Option<PanelOverride>,
    pub top: Option<PanelOverride>,
}

impl Panels {
    pub fn get(&self, w: Wall) -> Option<&PanelOverride> {
        match w {
            Wall::Front => self.front.as_ref(),
            Wall::Rear => self.rear.as_ref(),
            Wall::Left => self.left.as_ref(),
            Wall::Right => self.right.as_ref(),
            Wall::Bottom => self.bottom.as_ref(),
            Wall::Top => self.top.as_ref(),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ExcitationKind {
    /// Prescribed RMS point force spread over the mounting rim (e.g. a tweeter).
    Force,
    /// A second driver in free air: its motor/suspension reaction loads the panel.
    Motor,
}

/// Lumped motor of an extra driver (catalogue units).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Motor {
    pub bl: f64,
    pub re: f64,
    pub le_mh: f64,
    pub mms_g: f64,
    pub cms_mm_n: f64,
    pub rms: f64,
    /// RMS drive voltage; defaults to `sim.voltage`.
    pub voltage: Option<f64>,
}

impl Default for Motor {
    fn default() -> Self {
        Self { bl: 5.5, re: 5.6, le_mh: 0.3, mms_g: 8.0, cms_mm_n: 0.8, rms: 0.8, voltage: None }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Excitation {
    pub panel: Wall,
    /// Centre along the panel's u / v axes, from the outer face centre (mm).
    pub x_mm: f64,
    pub y_mm: f64,
    /// Mass mounted on the cutout rim (kg).
    pub mass_kg: f64,
    /// Effective cone area (cm²); defaults to the cutout area.
    pub sd_cm2: Option<f64>,
    /// Cutout radius (mm).
    pub radius_mm: f64,
    pub kind: ExcitationKind,
    /// RMS force and phase for `kind: "force"`.
    pub force_n: f64,
    pub phase_deg: f64,
    pub motor: Option<Motor>,
    /// Feed the back of a motor's cone into the cavity as a volume velocity.
    pub cavity_source: bool,
}

impl Default for Excitation {
    fn default() -> Self {
        Self {
            panel: Wall::Front,
            x_mm: 0.0,
            y_mm: 120.0,
            mass_kg: 0.4,
            sd_cm2: None,
            radius_mm: 40.0,
            kind: ExcitationKind::Force,
            force_n: 0.5,
            phase_deg: 0.0,
            motor: None,
            cavity_source: false,
        }
    }
}

/// Window (opening) in a shelf brace, as fractions of the shelf spans.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Window {
    pub width: f64,
    pub height: f64,
    pub u: f64,
    pub v: f64,
}

impl Default for Window {
    fn default() -> Self {
        Self { width: 0.6, height: 0.6, u: 0.5, v: 0.5 }
    }
}

/// A full-section (shelf / window) brace across the cabinet.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Shelf {
    /// Normal of the shelf plane.
    pub axis: Axis,
    /// Fraction of the interior span along `axis`, from its minimum.
    pub position: f64,
    pub thickness_mm: f64,
    pub window: Option<Window>,
    pub material: Option<Material>,
    /// Glue-line stiffness per metre of joint (N/m per m).
    pub joint_stiffness_n_m: f64,
}

impl Default for Shelf {
    fn default() -> Self {
        Self { axis: Axis::Z, position: 0.5, thickness_mm: 18.0, window: Some(Window::default()), material: None, joint_stiffness_n_m: 1e8 }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Settings {
    pub material: Material,
    pub support: Support,
    pub edge_rotation_stiffness: f64,
    pub driver_mass_kg: f64,
    pub braces: Vec<Brace>,
    pub divisions: u32,
    pub modes: u32,
    pub pressure: Pressure,
    pub cavity_order: u32,
    pub cavity_loss_factor: f64,
    pub f_min: f64,
    pub f_max: f64,
    pub n_freqs: u32,
    pub radiation: bool,
    pub compare_unbraced: bool,
    pub panels: Panels,
    pub excitations: Vec<Excitation>,
    pub shelves: Vec<Shelf>,
    /// Export the per-node velocity field and the display mesh.
    pub field: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            material: Material::default(),
            support: Support::Clamped,
            edge_rotation_stiffness: 1000.0,
            driver_mass_kg: 1.5,
            braces: vec![],
            divisions: 10,
            modes: 64,
            pressure: Pressure::Uniform,
            cavity_order: 3,
            cavity_loss_factor: 0.04,
            f_min: 20.0,
            f_max: 1000.0,
            n_freqs: 64,
            radiation: false,
            compare_unbraced: true,
            panels: Panels::default(),
            excitations: vec![],
            shelves: vec![],
            field: true,
        }
    }
}

fn range(errs: &mut Vec<String>, name: &str, v: f64, lo: f64, hi: f64) {
    if !(v.is_finite() && v >= lo && v <= hi) {
        errs.push(format!("{name} must be within {lo}..{hi}"));
    }
}

fn check_material(errs: &mut Vec<String>, at: &str, m: &Material) {
    range(errs, &format!("{at}.young_pa"), m.young_pa, 1e8, 3e11);
    range(errs, &format!("{at}.poisson"), m.poisson, 0.05, 0.45);
    range(errs, &format!("{at}.density_kg_m3"), m.density_kg_m3, 100.0, 20000.0);
    range(errs, &format!("{at}.loss_factor"), m.loss_factor, 0.001, 0.5);
    if let Some(o) = m.orthotropic {
        range(errs, &format!("{at}.orthotropic.e2_pa"), o.e2_pa, 1e8, 3e11);
        range(errs, &format!("{at}.orthotropic.g12_pa"), o.g12_pa, 1e7, 1.5e11);
        for (k, g) in [("g13_pa", o.g13_pa), ("g23_pa", o.g23_pa)] {
            if let Some(g) = g {
                range(errs, &format!("{at}.orthotropic.{k}"), g, 1e7, 1.5e11);
            }
        }
        if o.e2_pa > 0.0 && m.poisson * m.poisson >= m.young_pa / o.e2_pa {
            errs.push(format!("{at}: Poisson ratio too large for the modulus ratio (needs ν12² < E1/E2)"));
        }
    }
}

impl Settings {
    /// Parse `design.structure` (absent or `null` → defaults).
    pub fn from_value(v: Option<&serde_json::Value>) -> Result<Settings, String> {
        match v {
            None | Some(serde_json::Value::Null) => Ok(Settings::default()),
            Some(v) => serde_json::from_value(v.clone()).map_err(|e| format!("structure: {e}")),
        }
    }

    /// Settings without internal braces (the comparison variant).
    pub fn unbraced(&self) -> Settings {
        Settings { braces: vec![], shelves: vec![], ..self.clone() }
    }

    pub fn has_braces(&self) -> bool {
        !self.braces.is_empty() || !self.shelves.is_empty()
    }

    pub fn validate(&self) -> Vec<String> {
        let mut e = Vec::new();
        check_material(&mut e, "structure.material", &self.material);
        range(&mut e, "structure.edge_rotation_stiffness", self.edge_rotation_stiffness, 0.0, 1e8);
        range(&mut e, "structure.driver_mass_kg", self.driver_mass_kg, 0.0, 50.0);
        if self.braces.len() > MAX_BRACES {
            e.push(format!("structure.braces allows at most {MAX_BRACES} braces"));
        }
        for (i, b) in self.braces.iter().enumerate() {
            let at = format!("structure.braces[{i}]");
            range(&mut e, &format!("{at}.u"), b.u, 0.05, 0.95);
            range(&mut e, &format!("{at}.v"), b.v, 0.05, 0.95);
            range(&mut e, &format!("{at}.width_mm"), b.width_mm, 5.0, 100.0);
            range(&mut e, &format!("{at}.depth_mm"), b.depth_mm, 5.0, 100.0);
            range(&mut e, &format!("{at}.joint_stiffness_n_m"), b.joint_stiffness_n_m, 1e3, 1e12);
        }
        range(&mut e, "structure.divisions", self.divisions as f64, 6.0, 18.0);
        range(&mut e, "structure.modes", self.modes as f64, 12.0, 160.0);
        range(&mut e, "structure.cavity_order", self.cavity_order as f64, 0.0, 4.0);
        range(&mut e, "structure.cavity_loss_factor", self.cavity_loss_factor, 0.005, 0.5);
        range(&mut e, "structure.f_min", self.f_min, 5.0, 2000.0);
        range(&mut e, "structure.f_max", self.f_max, 10.0, 3000.0);
        range(&mut e, "structure.n_freqs", self.n_freqs as f64, 8.0, 256.0);
        if self.f_max <= self.f_min {
            e.push("f_max must exceed f_min".into());
        }
        for w in Wall::ALL {
            if let Some(p) = self.panels.get(w) {
                let at = format!("structure.panels.{}", w.name());
                if let Some(t) = p.thickness_mm {
                    range(&mut e, &format!("{at}.thickness_mm"), t, 3.0, 100.0);
                }
                if let Some(m) = &p.material {
                    check_material(&mut e, &format!("{at}.material"), m);
                }
                if p.grain != 0 && p.grain != 90 {
                    e.push(format!("{at}.grain must be 0 or 90"));
                }
            }
        }
        if self.excitations.len() > MAX_EXCITATIONS {
            e.push(format!("structure.excitations allows at most {MAX_EXCITATIONS} entries"));
        }
        for (i, x) in self.excitations.iter().enumerate() {
            let at = format!("structure.excitations[{i}]");
            range(&mut e, &format!("{at}.x_mm"), x.x_mm, -3000.0, 3000.0);
            range(&mut e, &format!("{at}.y_mm"), x.y_mm, -3000.0, 3000.0);
            range(&mut e, &format!("{at}.mass_kg"), x.mass_kg, 0.0, 50.0);
            range(&mut e, &format!("{at}.radius_mm"), x.radius_mm, 5.0, 300.0);
            if let Some(sd) = x.sd_cm2 {
                range(&mut e, &format!("{at}.sd_cm2"), sd, 0.5, 3000.0);
            }
            range(&mut e, &format!("{at}.force_n"), x.force_n, 0.0, 1000.0);
            range(&mut e, &format!("{at}.phase_deg"), x.phase_deg, -360.0, 360.0);
            if x.kind == ExcitationKind::Motor {
                let m = x.motor.clone().unwrap_or_default();
                range(&mut e, &format!("{at}.motor.bl"), m.bl, 0.1, 100.0);
                range(&mut e, &format!("{at}.motor.re"), m.re, 0.1, 100.0);
                range(&mut e, &format!("{at}.motor.le_mh"), m.le_mh, 0.0, 50.0);
                range(&mut e, &format!("{at}.motor.mms_g"), m.mms_g, 0.1, 2000.0);
                range(&mut e, &format!("{at}.motor.cms_mm_n"), m.cms_mm_n, 0.001, 50.0);
                range(&mut e, &format!("{at}.motor.rms"), m.rms, 0.0, 100.0);
                if let Some(v) = m.voltage {
                    range(&mut e, &format!("{at}.motor.voltage"), v, 0.0, 1000.0);
                }
            } else if x.cavity_source {
                e.push(format!("{at}.cavity_source needs kind \"motor\""));
            }
        }
        if self.shelves.len() > MAX_SHELVES {
            e.push(format!("structure.shelves allows at most {MAX_SHELVES} shelves"));
        }
        for (i, s) in self.shelves.iter().enumerate() {
            let at = format!("structure.shelves[{i}]");
            range(&mut e, &format!("{at}.position"), s.position, 0.05, 0.95);
            range(&mut e, &format!("{at}.thickness_mm"), s.thickness_mm, 3.0, 60.0);
            range(&mut e, &format!("{at}.joint_stiffness_n_m"), s.joint_stiffness_n_m, 1e3, 1e12);
            if let Some(w) = s.window {
                range(&mut e, &format!("{at}.window.width"), w.width, 0.05, 0.9);
                range(&mut e, &format!("{at}.window.height"), w.height, 0.05, 0.9);
                range(&mut e, &format!("{at}.window.u"), w.u, 0.05, 0.95);
                range(&mut e, &format!("{at}.window.v"), w.v, 0.05, 0.95);
                if w.u - w.width / 2.0 < 0.04 || w.u + w.width / 2.0 > 0.96 || w.v - w.height / 2.0 < 0.04 || w.v + w.height / 2.0 > 0.96 {
                    e.push(format!("{at}.window must leave a solid frame around its edge"));
                }
            }
            if let Some(m) = &s.material {
                check_material(&mut e, &format!("{at}.material"), m);
            }
        }
        e
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn defaults_and_presets() {
        let s = Settings::from_value(None).unwrap();
        assert_eq!(s.material.young_pa, 3e9);
        assert!(s.validate().is_empty());
        let s = Settings::from_value(Some(&json!({"material": {"preset": "baltic_birch", "young_pa": 1e10}}))).unwrap();
        assert_eq!(s.material.young_pa, 1e10);
        assert_eq!(s.material.density_kg_m3, 680.0);
        assert!(s.material.orthotropic.is_some());
        let s = Settings::from_value(Some(&json!({"material": {"preset": "baltic_birch", "orthotropic": null}}))).unwrap();
        assert!(s.material.orthotropic.is_none());
    }

    #[test]
    fn rejects_unknown_and_out_of_range() {
        assert!(Settings::from_value(Some(&json!({"unknown": true}))).is_err());
        assert!(Settings::from_value(Some(&json!({"pressure": "fake"}))).is_err());
        assert!(Settings::from_value(Some(&json!({"material": {"preset": "unobtainium"}}))).is_err());
        for patch in [json!({"divisions": 100}), json!({"material": {"loss_factor": 0}}), json!({"f_min": 1000, "f_max": 20}), json!({"braces": [{"u": 2}]})] {
            let s = Settings::from_value(Some(&patch)).unwrap();
            assert!(!s.validate().is_empty(), "{patch}");
        }
    }
}
