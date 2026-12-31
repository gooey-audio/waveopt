//! Built-in starting designs: proven acoustic shapes plus sculptural ones.

use super::design::*;
use super::lens::{Lens, LensKind};

/// All presets, in UI order.
pub fn all() -> Vec<WaveguideDesign> {
    vec![
        tritonia_tuned(),
        tritonia_like(),
        round_os(),
        rect_90x60(),
        keele_defined_coverage(),
        crease_rect(),
        flower_oval(),
        fluted_superellipse(),
        vortex(),
        petal(),
        current(),
        shell(),
        folded_star(),
        throat_lobes(),
        compact_xs(),
        dome_tweeter_round(),
        dome_rounded_square(),
        dome_superellipse(),
        dome_round(),
        sb26adc_rounded_square(),
        sb26adc_round(),
        sb26adc_1in_superellipse(),
        sb26adc_1in_round(),
        sb26adc_soma_like(),
        es800_approx(),
        biradial_flat(),
        biradial_box(),
        round_on_stand(),
        round_deep(),
        free_round_lip(),
        elliptical_shallow(),
        narrow_pa(),
        square_twister_c4(),
        cross_ribs_c4(),
        cross_ribs_mini(),
        de250_validation(),
        jbl_hl91_slant(),
        jbl_hl89_serpentine(),
        lens_demo(),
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
    d.mount.baffle_height = (h + 2.0 * top_bottom + 2.0 * d.mount.axis_offset_y.abs() + 2.0 * d.rim.offset_y.abs()).round();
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
        rim: Rim { shape: RimShape::Rectangle, width: 180.0, height: 156.0, corner_radius: 16.0, exponent: 4.0, offset_y: 0.0 },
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
            ..Profile::default()
        },
        creases: vec![
            CreaseLayer { kind: CreaseKind::Signed, harmonic: 2, amplitude_deg: -7.0, sharpness: 5.0, phase_deg: 0.0 },
            CreaseLayer { kind: CreaseKind::Peaks, harmonic: 1, amplitude_deg: -16.0, sharpness: 12.0, phase_deg: 90.0 },
        ],
        crease_twist_deg: 0.0,
        morph: Morph { fixed_part: 0.0, rate: 3.0 },
        flutes: Flutes::default(),
        organic: super::organic::Organic::default(),
        pinch: Default::default(),
        sculpt: vec![],
        faceplate: Faceplate::default(),
        mount: Mount::default(),
        print: Print::default(),
        lens: Default::default(),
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
        rim: Rim { shape: RimShape::Oval, width: 170.0, height: 170.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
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
        rim: Rim { shape: RimShape::Rectangle, width: 240.0, height: 150.0, corner_radius: 12.0, exponent: 4.0, offset_y: 0.0 },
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

/// D. B. Keele's defined-coverage horn (AES preprint 2052, 1983; US 4,580,655;
/// JBL 4660): aimed down at a rectangular audience from above, so the
/// vertical pattern is skewed (20° up, 50° down) and the horizontal coverage
/// narrows from 110° at the bottom (near rows) to 38° at the top (far rows).
/// The mouth sits below the throat axis. Half model (left/right mirror only).
pub fn keele_defined_coverage() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Defined coverage · Keele-like 110°→38°".into(),
        rim: Rim { shape: RimShape::Rectangle, width: 260.0, height: 160.0, corner_radius: 14.0, exponent: 4.0, offset_y: -20.0 },
        depth: 100.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 74.0,
            coverage_v_deg: 70.0,
            v_skew_deg: 30.0,
            h_taper_deg: 72.0,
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
        rim: Rim { shape: RimShape::Rectangle, width: 200.0, height: 160.0, corner_radius: 14.0, exponent: 4.0, offset_y: 0.0 },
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
        rim: Rim { shape: RimShape::Oval, width: 190.0, height: 190.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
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
        rim: Rim { shape: RimShape::Superellipse, width: 200.0, height: 170.0, corner_radius: 0.0, exponent: 3.5, offset_y: 0.0 },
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
        rim: Rim { shape: RimShape::Oval, width: 190.0, height: 190.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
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
        rim: Rim { shape: RimShape::Rectangle, width: 128.0, height: 110.0, corner_radius: 12.0, exponent: 4.0, offset_y: 0.0 },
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
        rim: Rim { shape: RimShape::Oval, width: 150.0, height: 150.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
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

/// The bare SB Acoustics SB26ADC-C000-4 (faceplate removed) pegged and glued to
/// the guide like the Soma Sonus guides: ring, relief and four pegs in the old
/// faceplate screw holes. The dome (33 mm with surround, 6 mm high, 1.5 mm
/// below the front plate) is assumed, not measured.
fn sb26adc_pegged() -> Tweeter {
    Tweeter {
        seat: TweeterSeat::Pegs,
        faceplate_diameter: 70.0,
        land: 0.5,
        screw_count: 4,
        screw_circle: 52.7,
        screw_diameter: 4.3,
        screw_depth: 5.0,
        screw_angle_deg: 0.0,
        dome_diameter: 33.0,
        dome_height: 6.0,
        dome_recess: 1.5,
        ..Tweeter::default()
    }
}

/// An 8 × 13 in two-way baffle (the gooey-audio 004 cabinet), guide centred.
fn box_004() -> Mount {
    Mount { mode: MountMode::Baffle, baffle_width: 203.2, baffle_height: 330.2, box_depth: 254.0, edge_radius: 3.0, axis_offset_y: 0.0 }
}

/// Rounded square for a 1" dome (default 30 mm dome, faceplate pocket), found by a BEM search over simple
/// shapes: a 36 mm throat flared at 30° so the guide starts at the dome. About 100° × 105°.
pub fn dome_rounded_square() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Dome · Rounded square 230".into(),
        throat: Throat { diameter: 36.0, angle_deg: 30.0 },
        rim: Rim { shape: RimShape::Rectangle, width: 230.0, height: 230.0, corner_radius: 17.9, exponent: 4.0, offset_y: 0.0 },
        depth: 79.0,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.953,
            os_k: 0.2,
            term_s: 0.391,
            term_s_hv: 0.12,
            term_n: 4.68,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 4.0 },
        faceplate: Faceplate { margin: 12.0, thickness: 8.0, hole_count: 4, hole_diameter: 4.5, hole_inset: 6.0, ..Faceplate::default() },
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, ..Print::default() },
        ..base()
    })
}

/// Superellipse guide for a 1" dome from the same search: deeper termination, about 90° × 90°.
pub fn dome_superellipse() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Dome · Superellipse 220".into(),
        throat: Throat { diameter: 35.8, angle_deg: 30.0 },
        rim: Rim { shape: RimShape::Superellipse, width: 220.5, height: 220.5, corner_radius: 0.0, exponent: 4.62, offset_y: 0.0 },
        depth: 74.0,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.912,
            os_k: 0.31,
            term_s: 0.2,
            term_s_hv: 0.13,
            term_n: 6.32,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 3.89 },
        faceplate: Faceplate { margin: 12.0, thickness: 8.0, hole_count: 4, hole_diameter: 4.5, hole_inset: 6.0, ..Faceplate::default() },
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, ..Print::default() },
        ..base()
    })
}

/// Round guide for a 1" dome from the same search: shallow (46 mm), about 105° × 105°.
pub fn dome_round() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Dome · Round 216".into(),
        throat: Throat { diameter: 36.0, angle_deg: 30.0 },
        rim: Rim { shape: RimShape::Oval, width: 216.0, height: 216.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
        depth: 46.4,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.899,
            os_k: 0.243,
            term_s: 0.489,
            term_s_hv: 0.0,
            term_n: 7.0,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 3.38 },
        faceplate: Faceplate { margin: 12.0, thickness: 8.0, hole_count: 4, hole_diameter: 4.5, hole_inset: 6.0, ..Faceplate::default() },
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, ..Print::default() },
        ..base()
    })
}

/// Bare SB Acoustics SB26ADC pegged to the guide (Soma Sonus method) in an 8 × 13 in baffle, from a BEM search
/// with the flange limited to 180 mm. About 80° × 80°.
pub fn sb26adc_rounded_square() -> WaveguideDesign {
    WaveguideDesign {
        name: "SB26ADC · Rounded square 160".into(),
        throat: Throat { diameter: 35.8, angle_deg: 25.7 },
        rim: Rim { shape: RimShape::Rectangle, width: 160.0, height: 160.0, corner_radius: 30.0, exponent: 4.0, offset_y: 0.0 },
        depth: 47.7,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.899,
            os_k: 0.2,
            term_s: 0.2,
            term_s_hv: 0.075,
            term_n: 4.65,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 4.0 },
        faceplate: Faceplate { margin: 10.0, thickness: 6.35, corner_radius: 0.0, hole_count: 0, ..Faceplate::default() },
        mount: box_004(),
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, tweeter: sb26adc_pegged(), ..Print::default() },
        ..base()
    }
}

/// Round SB26ADC guide from the same search: a 45° throat flare into a 36 mm deep bowl, about 87° × 86°.
pub fn sb26adc_round() -> WaveguideDesign {
    WaveguideDesign {
        name: "SB26ADC · Round 160".into(),
        throat: Throat { diameter: 36.1, angle_deg: 45.0 },
        rim: Rim { shape: RimShape::Oval, width: 160.0, height: 160.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
        depth: 36.0,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.835,
            os_k: 0.2,
            term_s: 0.2,
            term_s_hv: 0.0,
            term_n: 7.0,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 3.49 },
        faceplate: Faceplate { margin: 10.0, thickness: 6.35, corner_radius: 0.0, hole_count: 0, ..Faceplate::default() },
        mount: box_004(),
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, tweeter: sb26adc_pegged(), ..Print::default() },
        ..base()
    }
}

/// The 004 baffle with the tweeter at its real height, 80 mm above the centre (a half BEM model).
fn box_004_tweeter() -> Mount {
    Mount { axis_offset_y: 80.0, ..box_004() }
}

/// SB26ADC pegged as above, with the radiating dome at the datasheet's Sd (6.2 cm², a 28.1 mm piston).
fn sb26adc_1in_pegged() -> Tweeter {
    Tweeter { dome_diameter: 28.1, ..sb26adc_pegged() }
}

/// wgs4 winner (Waveguide search 4, /findings): a shallow superellipse for the bare SB26ADC at the real
/// tweeter height in the 004 baffle, tuned for the worse of Dome Ø 25.4 and 28.1 mm (the radiating diameter
/// is not measured yet). Full tier: 86.0 at Dome Ø 25.4 mm and 86.2 at 28.1 (86.8 / 86.0 on a ×0.75 finer
/// mesh). Wide: median beamwidth about 125° × 120°. At the 33 mm dome of the older SB26ADC presets it drops to 66.
pub fn sb26adc_1in_superellipse() -> WaveguideDesign {
    WaveguideDesign {
        name: "SB26ADC 1in · Superellipse 167".into(),
        throat: Throat { diameter: 34.59, angle_deg: 38.92 },
        rim: Rim { shape: RimShape::Superellipse, width: 166.67, height: 139.07, corner_radius: 30.0, exponent: 3.816, offset_y: 0.0 },
        depth: 27.44,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.868,
            os_k: 0.808,
            term_s: 0.605,
            term_s_hv: 0.095,
            term_n: 3.77,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 1.442 },
        faceplate: Faceplate { margin: 10.0, thickness: 6.35, corner_radius: 0.0, hole_count: 0, ..Faceplate::default() },
        mount: box_004_tweeter(),
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, tweeter: sb26adc_1in_pegged(), ..Print::default() },
        ..base()
    }
}

/// Round wgs4 finalist for the same driver and baffle: a 21 mm deep bowl with a nearly straight 9° throat
/// entry. Full tier: 86.6 at Dome Ø 25.4 mm and 86.7 at 28.1, but 85.1 / 84.3 on a ×0.75 finer mesh, so
/// prefer the superellipse until it is measured. Median beamwidth 105–135° (wider at the smaller dome); 65.5 at 33 mm.
pub fn sb26adc_1in_round() -> WaveguideDesign {
    WaveguideDesign {
        name: "SB26ADC 1in · Round 135".into(),
        throat: Throat { diameter: 35.0, angle_deg: 9.30 },
        rim: Rim { shape: RimShape::Oval, width: 135.49, height: 135.49, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
        depth: 20.59,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.98,
            os_k: 0.718,
            term_s: 0.590,
            term_s_hv: 0.0,
            term_n: 6.132,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 2.454 },
        faceplate: Faceplate { margin: 10.0, thickness: 6.35, corner_radius: 0.0, hole_count: 0, ..Faceplate::default() },
        mount: box_004_tweeter(),
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, tweeter: sb26adc_1in_pegged(), ..Print::default() },
        ..base()
    }
}

/// Profile fitted to the Soma Sonus 5" SB26 guide (published STL, 0.3 mm RMS on both axes; the phase
/// shield is not modelled): 19 mm deep, a 33.4 mm throat, 124 × 80 mm mouth on a 147 × 98 mm flange. A shallow
/// guide, so it scores Fair: coverage narrows from about 160° at 2 kHz to 55° at 16 kHz.
pub fn sb26adc_soma_like() -> WaveguideDesign {
    WaveguideDesign {
        name: "SB26ADC · Soma Sonus 5\"-like".into(),
        throat: Throat { diameter: 33.4, angle_deg: 14.3 },
        rim: Rim { shape: RimShape::Superellipse, width: 124.0, height: 80.0, corner_radius: 0.0, exponent: 2.23, offset_y: 0.0 },
        depth: 18.6,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 84.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.856,
            os_k: 0.003,
            term_s: 0.755,
            term_s_hv: 0.531,
            term_n: 4.33,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 3.0 },
        faceplate: Faceplate { margin: 11.5, thickness: 6.35, corner_radius: 0.0, hole_count: 0, ..Faceplate::default() },
        mount: box_004(),
        print: Print { driver: DriverMount { kind: DriverKind::DomeTweeter, ..DriverMount::default() }, tweeter: sb26adc_pegged(), ..Print::default() },
        ..base()
    }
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
        rim: Rim { shape: RimShape::Superellipse, width: 264.0, height: 116.0, corner_radius: 0.0, exponent: 3.0, offset_y: 0.0 },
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
        pinch: Default::default(),
        sculpt: vec![],
        faceplate: Faceplate { margin: 18.0, thickness: 18.0, corner_radius: 30.0, hole_count: 0, ..Faceplate::default() },
        mount: Mount { mode: MountMode::Free, ..Mount::default() },
        print: Print {
            rear_thickness: 25.0,
            driver: DriverMount { bolt_count: 4, bolt_circle: 76.0, hole_diameter: 8.0, hole_depth: 12.0, angle_deg: 45.0, ..DriverMount::default() },
            bed: [320.0, 320.0, 320.0],
            ..Print::default()
        },
        lens: Default::default(),
    }
}

/// The ES-800 stand-in with a flat underside in line with the faceplate's
/// bottom edge, to sit on top of a cabinet. The slim shell body keeps the
/// rear down to the driver boss.
pub fn biradial_flat() -> WaveguideDesign {
    let mut d = es800_approx();
    d.name = "Biradial · flat bottom".into();
    d.faceplate.margin = 6.0;
    d.faceplate.corner_radius = 12.0;
    d.print.max_overhang_deg = 90.0;
    d.print.driver = DriverMount { bolt_count: 4, bolt_circle: 76.2, hole_diameter: 8.0, hole_depth: 12.0, angle_deg: 45.0, ..DriverMount::default() };
    d.print.base = Base { kind: BaseKind::Flat, ..Base::default() };
    d
}

/// The ES-800 stand-in carved into a solid block that sits on the
/// cabinet: mouth flush with the front face, driver on the flat back.
/// Prints split, or casts in concrete with the TPU mould.
pub fn biradial_box() -> WaveguideDesign {
    let mut d = es800_approx();
    d.name = "Biradial · box".into();
    d.faceplate.margin = 20.0;
    d.print.driver = DriverMount { bolt_count: 4, bolt_circle: 76.2, hole_diameter: 8.0, hole_depth: 12.0, angle_deg: 45.0, ..DriverMount::default() };
    d.print.base = Base { kind: BaseKind::Box, offset: 10.0, corner_radius: 4.0, ..Base::default() };
    d
}

/// The deep round horn resting on a printed cradle stand: a saddle under
/// the driver, screw feet, and a pad under the horn behind the flange.
pub fn round_on_stand() -> WaveguideDesign {
    let mut d = round_deep();
    d.name = "Round deep · cradle stand".into();
    d.print.base = Base { kind: BaseKind::Stand, offset: 5.0, ..Base::default() };
    d
}

/// Deep round horn with a rolled-back mouth, in the spirit of the JMLC /
/// Le Cléac'h profiles (not that formula). Starting point only: the
/// termination was eased from s = 1.3, n = 2.5 (Quick score 47) to
/// s = 0.8, n = 4 (55).
pub fn round_deep() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Round deep · JMLC-like".into(),
        rim: Rim { shape: RimShape::Oval, width: 220.0, height: 220.0, corner_radius: 0.0, exponent: 2.0, offset_y: 0.0 },
        depth: 110.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 80.0,
            coverage_v_deg: 80.0,
            os_k: 1.2,
            term_s: 0.8,
            term_s_hv: 0.0,
            term_n: 4.0,
            term_q: 0.996,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 2.0 },
        ..base()
    })
}

/// Round OS standing free: no faceplate, the wall rolls over into a
/// rounded lip with a 45° underside, and a 45° body, so the whole part
/// prints mouth-up without supports.
pub fn free_round_lip() -> WaveguideDesign {
    let mut d = round_os();
    d.name = "Free-standing round · rolled lip".into();
    d.faceplate = Faceplate { style: FaceplateStyle::Roundover, lip_radius: 15.0, hole_count: 0, ..Faceplate::default() };
    d.mount.mode = MountMode::Free;
    d.print.max_overhang_deg = 45.0;
    d
}

/// Wide, shallow elliptical guide in the spirit of the SEOS family.
pub fn elliptical_shallow() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Elliptical shallow · SEOS-like".into(),
        rim: Rim { shape: RimShape::Superellipse, width: 300.0, height: 230.0, corner_radius: 0.0, exponent: 2.4, offset_y: 0.0 },
        depth: 70.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 100.0,
            coverage_v_deg: 80.0,
            os_k: 1.5,
            term_s: 0.6,
            term_s_hv: 0.0,
            term_n: 4.0,
            ..Profile::default()
        },
        creases: vec![],
        ..base()
    })
}

/// Narrow-pattern rectangular horn for PA-style 60° × 40° coverage.
pub fn narrow_pa() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "Narrow PA 60°×40°".into(),
        rim: Rim { shape: RimShape::Rectangle, width: 200.0, height: 130.0, corner_radius: 10.0, exponent: 4.0, offset_y: 0.0 },
        depth: 120.0,
        profile: Profile {
            coverage_mode: CoverageMode::Manual,
            coverage_h_deg: 60.0,
            coverage_v_deg: 40.0,
            os_k: 0.8,
            term_s: 0.5,
            term_s_hv: 0.1,
            term_n: 4.0,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.3, rate: 3.0 },
        ..base()
    })
}

fn c4_print(wall: f64) -> Print {
    Print {
        wall,
        rear_thickness: 20.0,
        driver: DriverMount { bolt_count: 4, bolt_circle: 76.0, hole_diameter: 8.0, hole_depth: 14.0, angle_deg: 45.0, ..DriverMount::default() },
        ..Print::default()
    }
}

/// Square superellipse with twisted creases and flutes: four identical
/// quarters (C4), so one print file serves every quadrant
/// (`examples/designs/c4-square-twister.json`).
pub fn square_twister_c4() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "C4 · Square Twister".into(),
        rim: Rim { shape: RimShape::Superellipse, width: 211.01, height: 211.01, corner_radius: 0.0, exponent: 12.0, offset_y: 0.0 },
        depth: 66.637,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 100.0,
            coverage_v_deg: 100.0,
            guide_fraction: 0.862,
            os_k: 0.209,
            term_s: 0.746,
            term_s_hv: 0.0,
            term_n: 5.994,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![CreaseLayer { kind: CreaseKind::Signed, harmonic: 4, amplitude_deg: -3.01, sharpness: 8.032, phase_deg: 21.0 }],
        crease_twist_deg: 47.98,
        morph: Morph { fixed_part: 0.0, rate: 2.049 },
        flutes: Flutes { count: 16, depth: 3.011, sharpness: 2.0, start: 0.0, end: 0.92, phase_deg: 0.0 },
        faceplate: Faceplate { margin: 18.0, thickness: 12.0, corner_radius: 12.0, hole_count: 8, hole_diameter: 5.5, hole_inset: 9.0, countersink: true, ..Faceplate::default() },
        print: c4_print(12.0),
        ..base()
    })
}

/// Square rim with four sharp cross ribs and flutes, C4 like the Square
/// Twister (`examples/designs/c4-cross-ribs.json`).
pub fn cross_ribs_c4() -> WaveguideDesign {
    with_baffle(WaveguideDesign {
        name: "C4 · Cross Ribs".into(),
        rim: Rim { shape: RimShape::Rectangle, width: 230.629, height: 230.629, corner_radius: 9.684, exponent: 12.0, offset_y: 0.0 },
        depth: 91.267,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 100.0,
            coverage_v_deg: 100.0,
            guide_fraction: 0.953,
            os_k: 0.2,
            term_s: 0.353,
            term_s_hv: 0.0,
            term_n: 2.936,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![CreaseLayer { kind: CreaseKind::Peaks, harmonic: 4, amplitude_deg: -5.468, sharpness: 6.337, phase_deg: 0.0 }],
        crease_twist_deg: 0.0,
        morph: Morph { fixed_part: 0.0, rate: 3.345 },
        flutes: Flutes { count: 8, depth: 4.331, sharpness: 1.5, start: 0.0, end: 0.92, phase_deg: 22.5 },
        faceplate: Faceplate { margin: 18.0, thickness: 12.0, corner_radius: 12.0, hole_count: 12, hole_diameter: 5.5, hole_inset: 9.0, countersink: true, ..Faceplate::default() },
        print: c4_print(12.0),
        ..base()
    })
}

/// Cross Ribs scaled 0.75× around the same 1" throat, driver plate and
/// baffle box: a 209 mm one-piece print on a 256 mm bed, to check the BEM
/// against a second size (`examples/designs/c4-cross-ribs-mini.json`).
pub fn cross_ribs_mini() -> WaveguideDesign {
    let mut d = cross_ribs_c4();
    d.name = "C4 · Cross Ribs Mini".into();
    d.rim.width = 173.0;
    d.rim.height = 173.0;
    d.rim.corner_radius = 7.3;
    d.depth = 68.5;
    d.flutes.depth = 3.25;
    d
}

/// Smallest one-plate bench check of the BEM with a B&C DE250: an
/// axisymmetric 90° OS guide, free-standing, with a support-free puck body
/// and M4 insert holes on Ø140 for the adapter ring (`scripts/dev/de250_ring.py`,
/// `docs/validation.md`, `examples/designs/de250-validation-round130.json`).
pub fn de250_validation() -> WaveguideDesign {
    let mut d = round_os();
    d.name = "DE250 validation · Round 130".into();
    d.rim.width = 130.0;
    d.rim.height = 130.0;
    d.depth = 46.0;
    d.profile.coverage_h_deg = 90.0;
    d.profile.coverage_v_deg = 90.0;
    d.faceplate.margin = 15.0;
    d.faceplate.hole_count = 0;
    d.mount.mode = MountMode::Free;
    d.print.rear_thickness = 8.0;
    d.print.max_overhang_deg = 45.0;
    d.print.ledge = Ledge::Chamfer;
    d.print.driver = DriverMount {
        bolt_count: 4,
        bolt_circle: 140.0,
        hole_diameter: 5.6,
        hole_depth: 9.0,
        angle_deg: 45.0,
        body_diameter: 120.0,
        body_length: 62.0,
        ..DriverMount::default()
    };
    d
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

/// The best horn with real throat folds from the pinch study (`pinch-1`, docs/research/throat-pinch.md).
/// It ties the study's smooth 90 x 90 horns; the folds are a look, not an improvement. The flange and baffle are
/// wider here than in the study so the part prints.
pub fn folded_star() -> WaveguideDesign {
    let mut d = WaveguideDesign {
        name: "Folded star · pinched throat 90×90".into(),
        throat: Throat { diameter: 25.4, angle_deg: 0.0 },
        rim: Rim { shape: RimShape::Rectangle, width: 300.0, height: 300.0, corner_radius: 20.0, exponent: 4.0, offset_y: 0.0 },
        depth: 111.35,
        profile: Profile {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 90.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.8333,
            os_k: 0.2,
            term_s: 0.9221,
            term_s_hv: 0.0834,
            term_n: 6.7541,
            term_q: 0.995,
            ..Profile::default()
        },
        creases: vec![],
        morph: Morph { fixed_part: 0.0031, rate: 2.6066 },
        pinch: super::pinch::Pinch {
            enabled: true,
            side: 0.1698,
            top: 0.1617,
            diagonal: 0.0899,
            position: 0.3858,
            release: 0.9699,
            sharpness: 4.8709,
            relief: 1.0,
        },
        ..base()
    };
    d.mount.mode = MountMode::Baffle;
    d.mount.baffle_width = 360.0;
    d.mount.baffle_height = 360.0;
    d.mount.box_depth = 260.0;
    d.mount.edge_radius = 12.0;
    d.faceplate = Faceplate { margin: 15.0, thickness: 6.0, corner_radius: 14.0, hole_count: 0, ..Faceplate::default() };
    d
}

/// Winner of the wall-sculpting search (docs/research/wall-sculpting.md): 59 small bumps, most of them lobes in the
/// first third, that widen the octave where a 1.4 in exit beams by itself. The flange and baffle are wider than in the study.
pub fn throat_lobes() -> WaveguideDesign {
    serde_json::from_str(include_str!("designs/throat_lobes_90x60.json")).expect("built-in design")
}

/// Narrow horn feeding a lens: the lens, not the horn, sets the horizontal
/// spread. Baffle sized to the lens with `side` / `top_bottom` margins.
fn lens_horn(name: &str, throat: f64, rim: (f64, f64), depth: f64, lens: Lens, side: f64, top_bottom: f64) -> WaveguideDesign {
    let mut d = WaveguideDesign {
        name: name.into(),
        throat: Throat { diameter: throat, angle_deg: 0.0 },
        rim: Rim { shape: RimShape::Rectangle, width: rim.0, height: rim.1, corner_radius: (0.12 * rim.0.min(rim.1)).round(), exponent: 4.0, offset_y: 0.0 },
        depth,
        // Coverage solved to the rim: a long, narrow horn like the
        // exponential horns these lenses sat on.
        profile: Profile { coverage_mode: CoverageMode::Auto, guide_fraction: 0.8, os_k: 1.0, term_s: 0.2, term_s_hv: 0.0, term_n: 4.0, ..Profile::default() },
        creases: vec![],
        morph: Morph { fixed_part: 0.0, rate: 1.0 },
        lens,
        ..base()
    };
    d.mount.baffle_width = (d.lens.width + 2.0 * side).round();
    d.mount.baffle_height = (d.lens.height + 2.0 * top_bottom).round();
    d.mount.box_depth = (d.depth + 2.0 * d.mount.edge_radius + 120.0).round();
    d
}

/// JBL HL91-style: a 1" horn behind a slant-plate lens of ten plates at
/// 45°, 250 × 150 × ~60 mm, for 90° horizontal.
pub fn jbl_hl91_slant() -> WaveguideDesign {
    let lens = Lens {
        enabled: true,
        kind: LensKind::SlantPlate,
        width: 250.0,
        height: 150.0,
        plate_count: 10,
        thickness: 2.0,
        center_depth: 6.0,
        spread_deg: 90.0,
        wavefront_radius: 260.0,
        slant_deg: 45.0,
        standoff: 3.0,
        ..Lens::default()
    };
    lens_horn("JBL HL91-style · slant-plate lens", 25.4, (150.0, 150.0), 216.0, lens, 45.0, 135.0)
}

/// JBL HL89-style "Gold Wing": a 2" horn behind serpentine plates bent
/// into a 45° waveform, 505 × 178 × ~118 mm, for 100° horizontal.
pub fn jbl_hl89_serpentine() -> WaveguideDesign {
    let lens = Lens {
        enabled: true,
        kind: LensKind::Serpentine,
        width: 505.0,
        height: 178.0,
        plate_count: 10,
        thickness: 2.0,
        center_depth: 4.0,
        spread_deg: 100.0,
        wavefront_radius: 375.0,
        zigzag_deg: 45.0,
        zigzag_period: 40.0,
        corner_radius: 3.0,
        standoff: 3.0,
        ..Lens::default()
    };
    lens_horn("JBL HL89-style · serpentine lens", 50.8, (178.0, 178.0), 305.0, lens, 45.0, 120.0)
}

/// Small slant-plate lens on a short horn: quick to solve.
pub fn lens_demo() -> WaveguideDesign {
    let lens = Lens {
        enabled: true,
        kind: LensKind::SlantPlate,
        width: 180.0,
        height: 96.0,
        plate_count: 6,
        thickness: 2.0,
        center_depth: 5.0,
        spread_deg: 100.0,
        wavefront_radius: 150.0,
        slant_deg: 45.0,
        standoff: 3.0,
        ..Lens::default()
    };
    lens_horn("Lens demo · compact slant", 25.4, (140.0, 90.0), 90.0, lens, 30.0, 70.0)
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
    fn lens_presets_match_the_published_depths() {
        use crate::waveguide::lens::LensGeom;
        for (d, depth) in [(jbl_hl91_slant(), 60.0), (jbl_hl89_serpentine(), 118.0)] {
            let g = LensGeom::new(&d);
            assert!((g.edge_depth - depth).abs() < 5.0, "{}: {:.1} mm deep at the ends", d.name, g.edge_depth);
            assert!(g.gap_cutoff_hz > 14_000.0, "{}", d.name);
        }
    }

    #[test]
    fn thread_pitch_is_iso_coarse_unless_set() {
        use crate::waveguide::design::{iso_coarse_pitch, DriverMount};
        for (d, p) in [(3.0, 0.5), (4.0, 0.7), (5.0, 0.8), (6.0, 1.0), (8.0, 1.25)] {
            assert_eq!(iso_coarse_pitch(d), p);
        }
        let mut m = DriverMount { thread_diameter: 4.0, ..DriverMount::default() };
        assert_eq!(m.pitch(), 0.7);
        m.thread_pitch = 0.5;
        assert_eq!(m.pitch(), 0.5);
        assert!((m.thread_minor() - (4.0 - 1.0825 * 0.5 + 0.3)).abs() < 1e-12);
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
        assert_eq!(d.print.driver.hole_style, crate::waveguide::design::HoleStyle::Insert);
        assert_eq!(d.print.driver.hole_outer_diameter(), d.print.driver.hole_diameter);
        assert_eq!(d.print.tweeter, Tweeter::default());
        // Designs saved before the rolled lip keep their faceplate.
        let d: WaveguideDesign = serde_json::from_str(r#"{"faceplate": {"margin": 20}}"#).unwrap();
        assert_eq!(d.faceplate.style, FaceplateStyle::Flange);
        assert_eq!(d.faceplate.margin, 20.0);
    }

    #[test]
    fn lip_radius_is_validated() {
        let mut d = free_round_lip();
        d.faceplate.lip_radius = 0.5 * d.print.wall;
        assert!(d.validate().unwrap_err().iter().any(|e| e.contains("lip_radius must be at least")));
        d.faceplate.lip_radius = 0.6 * d.depth;
        assert!(d.validate().unwrap_err().iter().any(|e| e.contains("at most half the depth")));
        // The flange fields are ignored for a lip.
        d.faceplate.lip_radius = 10.0;
        d.faceplate.thickness = 0.0;
        d.faceplate.margin = -1.0;
        d.validate().unwrap();
        d.print.base.kind = BaseKind::Box;
        assert!(d.validate().unwrap_err().iter().any(|e| e.contains("box mount")));
    }
}
