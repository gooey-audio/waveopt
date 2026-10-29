//! Built-in starting ocarinas. Hole sizes and body scale here are rough;
//! `horn-ocarina` tunes every preset before it reaches the UI.

use super::design::*;

/// All presets, in UI order.
pub fn all() -> Vec<OcarinaDesign> {
    vec![pendant4(), pendant6(), inline7()]
}

/// Look up a preset by name.
pub fn by_name(name: &str) -> Option<OcarinaDesign> {
    all().into_iter().find(|d| d.name == name)
}

fn base(name: &str, outline: Vec<[f64; 2]>, thickness: f64, x: f64, holes: usize, thumbs: usize, chart: Chart) -> OcarinaDesign {
    let mut d = OcarinaDesign {
        kind: "ocarina".into(),
        name: name.into(),
        body: Body { style: BodyStyle::Polygon, outline, scale: 1.0, corner_radius: 5.0, thickness, wall: 3.0 },
        voicing: Voicing { x, ..Voicing::default() },
        holes: vec![],
        tuning: Tuning { chart, ..Tuning::default() },
        model: Model::default(),
        calibration: Calibration::default(),
        print: PrintSpec::default(),
    };
    d.layout_holes(holes, thumbs);
    d
}

/// Small shield-shaped pendant on the English 4-hole system, C5 to C6.
/// A smaller window keeps the biggest hole within reach of a fingertip.
pub fn pendant4() -> OcarinaDesign {
    let mut d = base(
        "Pendant 4-hole",
        vec![[-26.0, -30.0], [26.0, -30.0], [33.0, -8.0], [30.0, 10.0], [7.0, 34.0], [-7.0, 34.0], [-30.0, 10.0], [-33.0, -8.0]],
        22.0,
        0.0,
        4,
        0,
        Chart::English4,
    );
    d.voicing.windway_width = 9.0;
    d.voicing.window_length = 5.5;
    d.tuning.d_max = 12.0;
    d
}

/// Pendant with four front holes and two thumb holes, one hole at a time.
pub fn pendant6() -> OcarinaDesign {
    let mut d = base(
        "Pendant 6-hole",
        vec![[-30.0, -34.0], [30.0, -34.0], [38.0, -8.0], [34.0, 12.0], [8.0, 38.0], [-8.0, 38.0], [-34.0, 12.0], [-38.0, -8.0]],
        24.0,
        0.0,
        6,
        2,
        Chart::Linear,
    );
    d.tuning.tonic = "A4".into();
    d.voicing.windway_width = 11.0;
    d.voicing.window_length = 6.5;
    d
}

/// Inline 7-hole in C like the faceted reference: long body, mouthpiece up
/// at the left end, two rows of front holes.
pub fn inline7() -> OcarinaDesign {
    let mut d = base(
        "Inline 7-hole",
        vec![[-58.0, -20.0], [52.0, -20.0], [64.0, -8.0], [64.0, 4.0], [-22.0, 18.0], [-36.0, 34.0], [-50.0, 34.0], [-64.0, 16.0], [-64.0, -12.0]],
        24.0,
        -43.0,
        7,
        0,
        Chart::Linear,
    );
    d.voicing.windway_width = 11.0;
    d.voicing.window_length = 6.5;
    d
}
