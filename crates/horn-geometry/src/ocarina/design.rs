//! Ocarina design parameters (JSON, mm).
//!
//! Body frame: the outline lies in the x–y plane with +y towards the
//! mouthpiece (printed upwards), the body is extruded through z, the front
//! face is z = +thickness/2 and the back face z = −thickness/2. Outline and
//! hole positions are given at `body.scale = 1` and scale with the body;
//! hole diameters, walls and voicing dimensions are absolute.

use serde::{Deserialize, Serialize};

/// Complete description of a vessel flute.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct OcarinaDesign {
    /// Always "ocarina"; distinguishes the family in saved designs.
    pub kind: String,
    pub name: String,
    pub body: Body,
    pub voicing: Voicing,
    /// Finger holes in opening order for the `linear` chart.
    pub holes: Vec<Hole>,
    pub tuning: Tuning,
    pub model: Model,
    pub calibration: Calibration,
    pub print: PrintSpec,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BodyStyle {
    /// Rounded polygon extruded through the thickness.
    Polygon,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Body {
    pub style: BodyStyle,
    /// Outer outline at scale 1 (mm, counter-clockwise, simple). The
    /// lowest edge sits on the print bed.
    pub outline: Vec<[f64; 2]>,
    /// Uniform scale of the outline and hole positions (the tuner can
    /// solve it for the cavity volume).
    pub scale: f64,
    /// Fillet radius of the outline corners (mm, outer).
    pub corner_radius: f64,
    /// Outside thickness through z (mm).
    pub thickness: f64,
    /// Shell wall (mm).
    pub wall: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Face {
    Front,
    Back,
}

impl Face {
    /// +1 for the front face (z > 0), −1 for the back.
    pub fn sign(self) -> f64 {
        match self {
            Face::Front => 1.0,
            Face::Back => -1.0,
        }
    }
}

/// Mouthpiece, windway and window. The mouthpiece sticks up from the top
/// of the body at `x`; the windway runs down its axis (−y) through the top
/// wall and blows across the window, a rectangle cut in `window_face` just
/// inside the top wall, onto the labium at the window's lower edge.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Voicing {
    /// Mouthpiece centre line (mm, scale-1 outline coordinates).
    pub x: f64,
    pub mouthpiece_length: f64,
    pub mouthpiece_width: f64,
    /// Mouthpiece thickness through z, measured in from the window face (mm).
    pub mouthpiece_height: f64,
    pub windway_width: f64,
    pub windway_height: f64,
    /// Jet length: windway exit to labium edge (mm).
    pub window_length: f64,
    pub window_face: Face,
    /// Bevel of the labium ramp from the window face (degrees).
    pub labium_angle_deg: f64,
    /// Flat at the labium tip (mm); keep ≥ one nozzle width.
    pub edge_thickness: f64,
    /// Jet centre above (+) or below the labium tip, towards the outside (mm).
    pub edge_offset: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Hole {
    /// Centre (mm, scale-1 outline coordinates).
    pub x: f64,
    pub y: f64,
    /// Acoustic (as-played) diameter (mm). The printed diameter adds the
    /// print compensation and fitted bias.
    pub diameter: f64,
    pub face: Face,
    /// Finger label for diagrams ("L1", "R2", "LT" ...).
    pub finger: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Scale {
    /// Ionian.
    Major,
    /// Aeolian.
    NaturalMinor,
    Dorian,
    Phrygian,
    Lydian,
    Mixolydian,
    Locrian,
    MajorPentatonic,
    MinorPentatonic,
    Chromatic,
    /// Notes listed in `tuning.notes`.
    Custom,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Chart {
    /// Holes open one more at a time in list order: N holes, N + 1 notes.
    Linear,
    /// English 4-hole pendant system: 4 holes, one octave.
    English4,
    /// Open-hole sets in `tuning.fingerings`.
    Custom,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Tuning {
    /// Lowest note, all holes closed ("C5", "A4", "F#5", "Bb4").
    pub tonic: String,
    pub scale: Scale,
    /// Note names for `Scale::Custom`, lowest first.
    pub notes: Vec<String>,
    /// Reference pitch (Hz).
    pub a4: f64,
    pub chart: Chart,
    /// Open hole indices per note for `Chart::Custom`.
    pub fingerings: Vec<Vec<usize>>,
    /// Number of notes to tune (0 = as many as the chart offers).
    pub note_count: usize,
    /// Air temperature inside the played instrument (°C); breath is warm.
    pub temperature_c: f64,
    /// Smallest and largest acoustic hole diameter the tuner may use (mm).
    pub d_min: f64,
    pub d_max: f64,
    /// Round tuned diameters to this step (mm, 0 = off).
    pub quantize: f64,
    /// What the tuner varies to set the lowest note.
    pub vary: TuneVary,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TuneVary {
    /// Outline scale (keeps the thickness).
    Scale,
    /// Body thickness (keeps the outline).
    Thickness,
}

/// Lumped-model coefficients. Defaults are textbook flanged end
/// corrections; BEM verification and played-pitch calibration refine them.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Model {
    /// End correction of a finger hole, inside and outside (× radius).
    pub alpha_in: f64,
    pub alpha_out: f64,
    /// Window end correction (× √area).
    pub beta_window: f64,
    /// Overall end-correction scale (calibrated).
    pub kappa: f64,
    /// Effective volume scale (calibrated).
    pub volume_scale: f64,
    /// Hole diameter bias of the print, acoustic − nominal printed (mm).
    pub d_bias: f64,
    /// Played-pitch offset from the passive resonance (cents).
    pub cents_offset: f64,
}

/// One played (or BEM-solved) pitch for calibration.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Measurement {
    /// Index into the predicted fingering list.
    pub fingering: usize,
    pub hz: f64,
    /// Open hole set it was measured with (guards against chart edits).
    pub open: Vec<usize>,
}

impl Default for Measurement {
    fn default() -> Self {
        Self { fingering: 0, hz: 0.0, open: vec![] }
    }
}

#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Calibration {
    /// Played pitches of the last print.
    pub measurements: Vec<Measurement>,
    /// BEM passive resonances of this geometry.
    pub bem: Vec<Measurement>,
    /// Per-fingering residual of the lumped model against BEM (cents),
    /// applied on top of the model when `use_bem_offsets` is on.
    pub bem_offsets_cents: Vec<f64>,
    pub use_bem_offsets: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Orientation {
    /// Standing on the bottom edge, mouthpiece up: vertical windway, crisp
    /// labium edge, no supports for a self-supporting roof.
    Edge,
    /// Lying on the back face.
    Flat,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PrintSpec {
    pub orientation: Orientation,
    /// Extra diameter for printed holes (FDM holes come out small) (mm).
    pub hole_compensation: f64,
    /// Outer chamfer on finger holes (mm).
    pub chamfer: f64,
    /// Lanyard loop through the bottom corner.
    pub lanyard: bool,
    /// Printer bed (mm), Bambu A1 by default.
    pub bed: [f64; 3],
}

impl Default for OcarinaDesign {
    fn default() -> Self {
        crate::ocarina::presets::pendant4()
    }
}

impl Default for Body {
    fn default() -> Self {
        Self {
            style: BodyStyle::Polygon,
            outline: vec![[-30.0, -25.0], [30.0, -25.0], [30.0, 20.0], [0.0, 35.0], [-30.0, 20.0]],
            scale: 1.0,
            corner_radius: 4.0,
            thickness: 22.0,
            wall: 2.0,
        }
    }
}

impl Default for Voicing {
    fn default() -> Self {
        Self {
            x: 0.0,
            mouthpiece_length: 18.0,
            mouthpiece_width: 16.0,
            mouthpiece_height: 8.0,
            windway_width: 10.0,
            windway_height: 1.2,
            window_length: 6.0,
            window_face: Face::Front,
            labium_angle_deg: 20.0,
            edge_thickness: 0.4,
            edge_offset: 0.0,
        }
    }
}

impl Default for Hole {
    fn default() -> Self {
        Self { x: 0.0, y: 0.0, diameter: 5.0, face: Face::Front, finger: String::new() }
    }
}

impl Default for Tuning {
    fn default() -> Self {
        Self {
            tonic: "C5".into(),
            scale: Scale::Major,
            notes: vec![],
            a4: 440.0,
            chart: Chart::Linear,
            fingerings: vec![],
            note_count: 0,
            temperature_c: 28.0,
            d_min: 2.5,
            d_max: 11.0,
            quantize: 0.1,
            vary: TuneVary::Scale,
        }
    }
}

impl Default for Model {
    fn default() -> Self {
        Self { alpha_in: 0.9, alpha_out: 0.9, beta_window: 1.35, kappa: 1.0, volume_scale: 1.0, d_bias: 0.0, cents_offset: 0.0 }
    }
}

impl Default for PrintSpec {
    fn default() -> Self {
        Self { orientation: Orientation::Edge, hole_compensation: 0.2, chamfer: 0.6, lanyard: true, bed: [256.0, 256.0, 256.0] }
    }
}
