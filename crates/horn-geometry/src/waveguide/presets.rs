//! Built-in starting designs: proven acoustic shapes plus sculptural ones.

use super::design::*;

/// All presets, in UI order.
pub fn all() -> Vec<WaveguideDesign> {
    vec![
        tritonia_tuned(),
        tritonia_like(),
        round_os(),
        rect_90x60(),
        crease_rect(),
        flower_oval(),
        fluted_superellipse(),
        vortex(),
        petal(),
        current(),
        shell(),
        compact_xs(),
        dome_tweeter_round(),
        es800_approx(),
        cross_ribs(),
        cross_ribs_mini(),
    ]
}

/// Look up a preset by name.
pub fn by_name(name: &str) -> Option<WaveguideDesign> {
    all().into_iter().find(|d| d.name == name)
}

/// Grow the simulation baffle around the faceplate.
pub fn fit_baffle(d: &mut WaveguideDesign, side: f64, top_bottom: f64) {
    let (w, h) = super::shapes::plate_size(d);
    d.mount.baffle_width = (w + 2.0 * side).round();
    d.mount.baffle_height = (h + 2.0 * top_bottom + 2.0 * d.mount.axis_offset_y.abs()).round();
    d.mount.box_depth = d.mount.box_depth.max(d.depth + 2.0 * d.mount.edge_radius + 60.0);
}

fn with_baffle(mut d: WaveguideDesign) -> WaveguideDesign {
    fit_baffle(&mut d, 30.0, 60.0);
    d
}

/// Ath Tritonia formula (reference): OS-SE with alpha(θ) = 48.5 − 7cos⁵(2θ) − 16sin¹²(θ),
/// s(θ) = 0.7 + 0.2cos²(θ), k = 1, n = 3.7, q = 0.995, morphed onto a
/// rounded-rectangle rim. Diagonal creases emerge from the cos⁵(2θ) term.
pub fn tritonia_like() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Tritonia formula (Ath) 180×156".into(),
        throat: Throat { diameter: 25.4, angle_deg: 0.0 },
        rim: Rim { shape: RimShape::Rectangle, width: 180.0, height: 156.0, corner_radius: 16.0, exponent: 4.0 },
        depth: 62.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 97.0,
            coverage_v_deg: 97.0,
            guide_fraction: 0.82,
            os_k: 1.0,
            term_s: 0.7,
            term_s_hv: 0.2,
            term_n: 3.7,
            term_q: 0.995,
        },
        creases: vec![
            CreaseLayer { kind: CreaseKind::Signed, harmonic: 2, amplitude_deg: -7.0, sharpness: 5.0, phase_deg: 0.0 },
            CreaseLayer { kind: CreaseKind::Peaks, harmonic: 1, amplitude_deg: -16.0, sharpness: 12.0, phase_deg: 90.0 },
        ],
        crease_twist_deg: 0.0,
        morph: Morph { fixed_part: 0.0, rate: 3.0 },
        flutes: Flutes::default(),
        organic: super::organic::Organic::default(),
        faceplate: Faceplate::default(),
        mount: Mount::default(),
        print: Print::default(),
    })
}

/// Tritonia-like geometry with the profile tuned by the studio's BEM-driven
/// "Suggest tweaks" search (rim, creases and throat unchanged). Score went
/// from 59 to 66 on the Full tier (BEAT, box baffle).
pub fn tritonia_tuned() -> WaveguideDesign {
    let mut d = tritonia_like();
    d.name = "Tritonia-like · tuned".into();
    d.profile.term_s = 0.55;
    d.profile.os_k = 0.6;
    d.profile.coverage_h_deg = 103.0;
    d
}

/// Classic round OS waveguide (BEM-tuned profile).
pub fn round_os() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Round OS".into(),
        rim: Rim { shape: RimShape::Oval, width: 170.0, height: 170.0, corner_radius: 0.0, exponent: 2.0 },
        depth: 62.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            os_k: 0.6,
            term_s: 0.2,
            term_s_hv: 0.0,
            term_n: 5.0,
            term_q: 0.996,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 4.0 },
        ..base()
    })
}

/// Rectangular constant-directivity waveguide (BEM-tuned to ~100°×66°).
pub fn rect_90x60() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Rectangle 240×150".into(),
        rim: Rim { shape: RimShape::Rectangle, width: 240.0, height: 150.0, corner_radius: 12.0, exponent: 4.0 },
        depth: 85.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 102.0,
            coverage_v_deg: 66.0,
            term_s: 0.6,
            term_s_hv: 0.0,
            term_n: 4.0,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.2, rate: 3.0 },
        ..base()
    })
}

/// Auto-fit to a rectangular rim with four sharp diagonal creases.
pub fn crease_rect() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Auto rectangle · 4 creases".into(),
        rim: Rim { shape: RimShape::Rectangle, width: 200.0, height: 160.0, corner_radius: 14.0, exponent: 4.0 },
        depth: 70.0,
        profile: Profile { coverage_mode: CoverageMode::Auto, guide_fraction: 0.92, os_k: 0.3, term_s: 0.55, term_n: 4.7, ..Profile::default() },
        creases: vec![CreaseLayer { kind: CreaseKind::Peaks, harmonic: 2, amplitude_deg: 6.0, sharpness: 8.0, phase_deg: 45.0 }],
        morph: Morph { fixed_part: 0.0, rate: 1.0 },
        ..base()
    })
}

/// Circular rim with six soft petals.
pub fn flower_oval() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Six-petal flower".into(),
        rim: Rim { shape: RimShape::Oval, width: 190.0, height: 190.0, corner_radius: 0.0, exponent: 2.0 },
        depth: 68.0,
        profile: Profile { coverage_mode: CoverageMode::Auto, guide_fraction: 0.84, os_k: 0.3, term_s: 0.55, term_n: 4.7, term_s_hv: 0.0, ..Profile::default() },
        creases: vec![CreaseLayer { kind: CreaseKind::Signed, harmonic: 6, amplitude_deg: -3.5, sharpness: 1.5, phase_deg: 0.0 }],
        morph: Morph { fixed_part: 0.0, rate: 1.5 },
        ..base()
    })
}

/// Superellipse rim with fine radial flutes.
pub fn fluted_superellipse() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Fluted superellipse".into(),
        rim: Rim { shape: RimShape::Superellipse, width: 200.0, height: 170.0, corner_radius: 0.0, exponent: 3.5 },
        depth: 70.0,
        profile: Profile { coverage_mode: CoverageMode::Auto, guide_fraction: 0.92, os_k: 0.3, term_s: 0.4, term_n: 4.7, ..Profile::default() },
        creases: vec![],
        flutes: Flutes { count: 24, depth: -1.6, sharpness: 2.0, start: 0.2, end: 0.92, phase_deg: 0.0 },
        morph: Morph { fixed_part: 0.0, rate: 2.0 },
        ..base()
    })
}

/// Spiral creases (twisted phase). Sculptural; breaks mirror symmetry, so
/// it simulates about 4× more unknowns than the symmetric presets.
pub fn vortex() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Vortex (twisted creases)".into(),
        rim: Rim { shape: RimShape::Oval, width: 190.0, height: 190.0, corner_radius: 0.0, exponent: 2.0 },
        depth: 70.0,
        profile: Profile { coverage_mode: CoverageMode::Auto, guide_fraction: 0.86, os_k: 0.3, term_s: 0.55, term_n: 4.7, term_s_hv: 0.0, ..Profile::default() },
        creases: vec![CreaseLayer { kind: CreaseKind::Peaks, harmonic: 3, amplitude_deg: -7.8, sharpness: 6.0, phase_deg: 0.0 }],
        crease_twist_deg: 50.0,
        morph: Morph { fixed_part: 0.0, rate: 2.0 },
        ..base()
    })
}

/// Small rectangular waveguide for compact monitors.
pub fn compact_xs() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Compact XS 128×110".into(),
        rim: Rim { shape: RimShape::Rectangle, width: 128.0, height: 110.0, corner_radius: 12.0, exponent: 4.0 },
        depth: 42.0,
        faceplate: Faceplate { margin: 10.0, thickness: 6.0, hole_count: 4, hole_diameter: 3.5, hole_inset: 5.0, ..Faceplate::default() },
        profile: Profile { os_k: 0.6, coverage_h_deg: 103.0, ..tritonia_like().profile },
        creases: vec![
            CreaseLayer { kind: CreaseKind::Signed, harmonic: 2, amplitude_deg: -4.9, sharpness: 5.0, phase_deg: 0.0 },
            CreaseLayer { kind: CreaseKind::Peaks, harmonic: 1, amplitude_deg: -20.8, sharpness: 12.0, phase_deg: 90.0 },
        ],
        ..tritonia_like()
    })
}

/// Round guide for a 1" dome tweeter next to a 6.5" woofer, in the style
/// of the SB Acoustics / Soma Sonus guides: the tweeter faceplate nests in a
/// rear pocket and is screwed on through its own holes.
pub fn dome_tweeter_round() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Dome tweeter round 150".into(),
        throat: Throat { diameter: 32.0, angle_deg: 0.0 },
        rim: Rim { shape: RimShape::Oval, width: 150.0, height: 150.0, corner_radius: 0.0, exponent: 2.0 },
        depth: 30.0,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            guide_fraction: 0.85,
            os_k: 1.0,
            term_s: 0.5,
            term_s_hv: 0.0,
            term_n: 4.0,
            term_q: 0.996,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 3.0 },
        faceplate: Faceplate { margin: 10.0, thickness: 6.0, hole_count: 4, hole_diameter: 3.5, hole_inset: 5.0, ..Faceplate::default() },
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, ..Print::default() },
        ..base()
    })
}

/// Parametric stand-in for the Joseph Crowe ES-800 bi-radial wood horn:
/// published 300 W × 152 H mm outline, 1" throat, 4 × M6 on a 76 mm bolt
/// circle, free-standing. The real horn (a slot between two rolled lips) is
/// outside this family. For an exact comparison use the "ES-800 (real
/// geometry)" reference, built from the STL. These settings are the closest
/// fit of this family to that reference's simulated beamwidth.
pub fn es800_approx() -> WaveguideDesign {
    WaveguideDesign {
        name: "ES-800-like (parametric)".into(),
        throat: Throat { diameter: 25.4, angle_deg: 0.0 },
        rim: Rim { shape: RimShape::Superellipse, width: 264.0, height: 116.0, corner_radius: 0.0, exponent: 3.0 },
        depth: 120.0,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            guide_fraction: 0.75,
            term_s: 0.7,
            term_s_hv: 0.0,
            term_n: 3.0,
            ..Profile::default()
        },
        creases: vec![],
        crease_twist_deg: 0.0,
        morph: Morph { fixed_part: 0.0, rate: 3.0 },
        flutes: Flutes::default(),
        organic: super::organic::Organic::default(),
        faceplate: Faceplate { margin: 18.0, thickness: 18.0, corner_radius: 30.0, hole_count: 0, ..Faceplate::default() },
        mount: Mount { mode: MountMode::Free, ..Mount::default() },
        print: Print {
            rear_thickness: 25.0,
            driver: DriverMount { bolt_count: 4, bolt_circle: 76.0, hole_diameter: 8.0, hole_depth: 12.0, angle_deg: 45.0, ..DriverMount::default() },
            bed: [320.0, 320.0, 320.0],
            ..Print::default()
        },
    }
}

/// Sculptural starting points, not acoustically optimized designs.
pub fn petal() -> WaveguideDesign {
    let mut d = round_os();
    d.name = "Petal · botanical swell".into();
    d.organic.enabled = true;
    d.organic.petal_depth = 7.0;
    d.organic.petal_roundness = 0.65;
    d.organic.swell_position = 0.6;
    d
}

pub fn current() -> WaveguideDesign {
    let mut d = round_os();
    d.name = "Current · mirrored flow".into();
    d.organic.enabled = true;
    d.organic.flow = 0.9;
    d.organic.curve = super::organic::FlowCurve::SCurve;
    d.organic.width_taper = 0.5;
    d.creases = vec![CreaseLayer { kind: CreaseKind::Peaks, harmonic: 4, amplitude_deg: -5.0, sharpness: 3.0, phase_deg: 22.5 }];
    d
}

pub fn shell() -> WaveguideDesign {
    let mut d = current();
    d.name = "Shell · spiral growth".into();
    d.organic.symmetry = super::organic::FlowSymmetry::Spiral;
    d.organic.curve = super::organic::FlowCurve::Sweep;
    d.organic.flow = 0.65;
    d.organic.progression = 1.6;
    d.organic.swell_position = 0.65;
    d.organic.width_taper = -0.6;
    d.creases[0].amplitude_deg = -4.0;
    d
}

/// C4 Cross Ribs, the first printed and measured design (quartered to fit a
/// 256 mm bed). The JSON in examples/designs is the source of truth.
pub fn cross_ribs() -> WaveguideDesign {
    example(include_str!("../../../../examples/designs/c4-cross-ribs.json"))
}

/// Cross Ribs scaled 0.75× around the same 1" throat and baffle box: a
/// one-piece print (209 mm plate) to check the BEM against a second size.
pub fn cross_ribs_mini() -> WaveguideDesign {
    example(include_str!("../../../../examples/designs/c4-cross-ribs-mini.json"))
}

fn example(json: &str) -> WaveguideDesign {
    serde_json::from_str(json).expect("examples/designs JSON parses")
}

fn base() -> WaveguideDesign {
    let mut d = tritonia_like();
    d.creases.clear();
    d
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn presets_validate_and_roundtrip() {
        for d in all() {
            d.validate().unwrap_or_else(|e| panic!("{}: {:?}", d.name, e));
            let json = serde_json::to_string(&d).unwrap();
            let back: WaveguideDesign = serde_json::from_str(&json).unwrap();
            assert_eq!(back, d);
        }
    }

    #[test]
    fn partial_json_uses_defaults() {
        let d: WaveguideDesign = serde_json::from_str(r#"{"depth": 80.0, "rim": {"width": 200}}"#).unwrap();
        assert_eq!(d.depth, 80.0);
        assert_eq!(d.rim.width, 200.0);
        assert_eq!(d.rim.height, Rim::default().height);
        // Designs saved before the dome mount stay compression-driver designs.
        let d: WaveguideDesign = serde_json::from_str(r#"{"print": {"driver": {"bolt_count": 4}}}"#).unwrap();
        assert_eq!(d.print.driver.kind, DriverKind::Compression);
        assert_eq!(d.print.driver.bolt_count, 4);
        assert_eq!(d.print.tweeter, Tweeter::default());
    }
}
