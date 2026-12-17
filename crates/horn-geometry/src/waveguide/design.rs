//! Waveguide design parameters (JSON, millimetres and degrees).
//!
//! Coordinate frame: the throat sits at z = 0 and the mouth rim lies in the
//! baffle plane z = `depth`. +Z points forward (out of the baffle), +X is
//! horizontal and +Y vertical, matching Boundary Lab / BEAT conventions.
//! Azimuth `theta` is measured from +X towards +Y.

use serde::{Deserialize, Serialize};

/// Complete parametric description of a baffle-mounted waveguide.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct WaveguideDesign {
    pub name: String,
    pub throat: Throat,
    /// Mouth outline in the baffle plane. This is a hard constraint: the
    /// horn wall always lands exactly on this rim.
    pub rim: Rim,
    /// Axial depth from throat to the baffle plane (mm).
    pub depth: f64,
    pub profile: Profile,
    /// Coverage-angle modulation layers. These produce the creases/ridges
    /// inside the fixed rim (Tritonia-style).
    pub creases: Vec<CreaseLayer>,
    /// Rotate crease phase from throat to mouth (deg). Spiral creases;
    /// breaks mirror symmetry.
    pub crease_twist_deg: f64,
    pub morph: Morph,
    pub flutes: Flutes,
    /// Optional organic deformation of creases/flutes and botanical wall relief.
    pub organic: super::organic::Organic,
    /// Optional fixed central body in front of the diaphragm (off by
    /// default). Left out of the JSON while it is at its defaults, so
    /// designs without one keep their JSON and cache keys.
    #[serde(skip_serializing_if = "super::phase_plug::PhasePlug::is_default")]
    pub phase_plug: super::phase_plug::PhasePlug,
    pub faceplate: Faceplate,
    pub mount: Mount,
    pub print: Print,
    /// Optional path-length lens in front of the mouth. Omitted from JSON
    /// while untouched, so designs without one serialise as before.
    #[serde(skip_serializing_if = "super::lens::Lens::is_unset")]
    pub lens: super::lens::Lens,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Throat {
    /// Throat (driver exit) diameter (mm).
    pub diameter: f64,
    /// Wall angle at the throat (deg); match the driver exit angle.
    pub angle_deg: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RimShape {
    /// Rounded rectangle (`corner_radius`).
    Rectangle,
    /// Ellipse; a circle when width == height.
    Oval,
    /// Superellipse |x/a|^n + |y/b|^n = 1 (`exponent`).
    Superellipse,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Rim {
    pub shape: RimShape,
    /// Full width of the mouth opening (mm).
    pub width: f64,
    /// Full height of the mouth opening (mm).
    pub height: f64,
    /// Corner radius for `Rectangle` (mm).
    pub corner_radius: f64,
    /// Exponent for `Superellipse` (2 = ellipse, large = rectangle).
    pub exponent: f64,
    /// Mouth centre above the throat axis (mm; negative = below). Off-axis
    /// mouths steer the beam (Keele's defined-coverage horn) and break the
    /// vertical mirror symmetry (half model instead of quarter).
    pub offset_y: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CoverageMode {
    /// Coverage angle per azimuth is solved so the OS-SE profile reaches
    /// `guide_fraction` of the rim radius at the mouth; the morph closes
    /// the rest. Best for a fixed mounting rim.
    Auto,
    /// Coverage angle from `coverage_h_deg` / `coverage_v_deg`.
    Manual,
}

/// OS-SE profile parameters (Ath naming).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Profile {
    pub coverage_mode: CoverageMode,
    /// Full horizontal coverage angle (deg), manual mode.
    pub coverage_h_deg: f64,
    /// Full vertical coverage angle (deg), manual mode.
    pub coverage_v_deg: f64,
    /// Auto mode: fraction of the rim radius reached by OS-SE at the mouth.
    pub guide_fraction: f64,
    /// OS expansion factor k (rounds the throat region).
    pub os_k: f64,
    /// Termination flare s(theta) = term_s + term_s_hv * cos^2(theta).
    pub term_s: f64,
    pub term_s_hv: f64,
    /// Termination curvature exponent n.
    pub term_n: f64,
    /// Termination truncation q (0 < q <= 1).
    pub term_q: f64,
    /// Vertical aim, manual mode (deg): the down half-angle is V/2 + skew/2
    /// and the up half-angle V/2 − skew/2, so positive aims the beam down.
    pub v_skew_deg: f64,
    /// Keele taper, manual mode (deg): horizontal coverage is wider by
    /// taper/2 at the bottom of the pattern and narrower by taper/2 at the top.
    pub h_taper_deg: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CreaseKind {
    /// sign(c)|c|^p with c = cos(m(theta - phase)): m ridges and m valleys.
    Signed,
    /// |cos(m(theta - phase))|^p: 2m sharp creases per revolution.
    Peaks,
}

/// One coverage-angle modulation term, added to alpha(theta) in degrees.
/// Tritonia: alpha = 48.5 - 7 cos^5(2θ) - 16 sin^12(θ) is two layers:
/// {Signed, m=2, p=5, amp=-7} and {Peaks, m=1, p=12, phase=90, amp=-16}.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct CreaseLayer {
    pub kind: CreaseKind,
    /// Harmonic number m.
    pub harmonic: u32,
    /// Amplitude in degrees of coverage angle (negative = inward ridges).
    pub amplitude_deg: f64,
    /// Sharpness exponent p (1 = smooth sinusoid, large = sharp crease).
    pub sharpness: f64,
    pub phase_deg: f64,
}

/// Morph of the OS-SE cross-section onto the rim.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Morph {
    /// Fraction of the depth (from the throat) left un-morphed.
    pub fixed_part: f64,
    /// Morph progression exponent (1 = linear, higher = later/abrupt).
    pub rate: f64,
}

/// Fine radial flutes ("wave ridges") on the horn wall.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Flutes {
    /// Number of flutes around the circumference (0 = off).
    pub count: u32,
    /// Radial depth (mm); negative carves grooves, positive raises ridges.
    pub depth: f64,
    pub sharpness: f64,
    /// Axial window (fractions of depth) where flutes fade in and out.
    pub start: f64,
    pub end: f64,
    pub phase_deg: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FaceplateStyle {
    /// Flat flange around the rim, flush with the baffle, with screw holes.
    #[default]
    Flange,
    /// No faceplate: the wall rolls over the rim in a rounded lip
    /// (`lip_radius`) for parts that stand free instead of in a baffle.
    Roundover,
}

/// Front mounting plate surrounding the rim.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Faceplate {
    /// Flange, or a rolled lip in place of the plate. The flange fields
    /// below are kept but ignored for `Roundover`.
    pub style: FaceplateStyle,
    /// Radius of the rolled lip (mm), `Roundover` only.
    pub lip_radius: f64,
    /// Slope of the taper from the lip's 45° underside down into the body,
    /// in degrees from vertical (45..90), `Roundover` only. 45° prints
    /// support-free but fills the body out to a cone; steeper lets the body
    /// follow `print.max_overhang_deg` (the lip and shell then need
    /// supports), leaving room around the throat for driver nuts.
    pub lip_taper_deg: f64,
    /// Flange width beyond the rim (mm).
    pub margin: f64,
    pub thickness: f64,
    /// Corner radius of the plate outline when the rim is a rectangle.
    pub corner_radius: f64,
    pub hole_count: u32,
    pub hole_diameter: f64,
    /// Hole centre distance from the plate edge (mm).
    pub hole_inset: f64,
    pub countersink: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MountMode {
    /// Waveguide flush in the front baffle of a closed box (simulation).
    Baffle,
    /// The printed part alone, radiating freely.
    Free,
}

/// Acoustic boundary used for simulation.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Mount {
    pub mode: MountMode,
    pub baffle_width: f64,
    pub baffle_height: f64,
    pub box_depth: f64,
    pub edge_radius: f64,
    /// Horn axis height above the baffle centre (mm). Non-zero breaks the
    /// vertical mirror symmetry (half model instead of quarter).
    pub axis_offset_y: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Ledge {
    /// Flat ledge under the faceplate (needs support under the flange only).
    Flat,
    /// 45° chamfer from body to plate: support-free, needs a chamfered cutout.
    Chamfer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DriverKind {
    /// Compression driver bolted to a boss on the flat rear plate.
    #[default]
    Compression,
    /// Dome tweeter nested in a rear pocket and screwed on through its own
    /// faceplate holes (`Print::tweeter`). The BEM source is a recessed dome.
    DomeTweeter,
}

/// How the driver bolt holes take the bolts.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HoleStyle {
    /// Plain holes of `hole_diameter` for heat-set inserts.
    #[default]
    Insert,
    /// An ISO metric thread printed into the hole (`thread_diameter`): the
    /// driver bolts screw straight into the part.
    Thread,
    /// Clearance holes through a flange `hole_depth` thick around the
    /// throat column, for bolts or studs fixed in the driver: each takes a
    /// washer and nut on a flat seat on the horn side, so the horn comes off
    /// without tools inside it. `thread_diameter` is the bolt size.
    Through,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct DriverMount {
    pub kind: DriverKind,
    pub bolt_count: u32,
    pub bolt_circle: f64,
    /// Hole diameter for heat-set inserts (`HoleStyle::Insert`).
    pub hole_diameter: f64,
    pub hole_depth: f64,
    pub angle_deg: f64,
    pub hole_style: HoleStyle,
    /// Nominal metric size (mm) for `HoleStyle::Thread` and
    /// `HoleStyle::Through`: 6 = M6.
    pub thread_diameter: f64,
    /// Thread pitch (mm); 0 = ISO coarse for the size.
    pub thread_pitch: f64,
    /// Diametral clearance added to the printed thread or the through hole (mm).
    pub thread_clearance: f64,
    /// Driver body (magnet) outside diameter (mm): sizes the cradle stand
    /// and the clearance under steel brackets.
    pub body_diameter: f64,
    /// Driver body length behind its mounting face (mm).
    pub body_length: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Print {
    /// Minimum wall thickness around the horn cavity (mm).
    pub wall: f64,
    /// Rear plate thickness carrying the driver (mm).
    pub rear_thickness: f64,
    pub ledge: Ledge,
    pub driver: DriverMount,
    /// Rear pocket, screws and dome for `DriverKind::DomeTweeter`.
    pub tweeter: Tweeter,
    /// Printer build volume (mm).
    pub bed: [f64; 3],
    /// Steepest outer-body overhang when printed mouth-up (deg from
    /// vertical): 45 grows a support-free body from the faceplate to the
    /// bed, 90 is a slim shell that follows the horn (supports on the outer,
    /// non-acoustic surface only, or print quarters on a cut face).
    pub max_overhang_deg: f64,
    /// Registration keys on the seams of split (halves/quarters) exports.
    pub seam: Seam,
    /// Flat bottom or integrated plinth/legs for sitting on a cabinet.
    pub base: Base,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SeamKey {
    /// Blind sockets on both faces for loose dowel pins.
    Dowels,
    /// Pegs printed on one face, matching sockets on the other.
    #[default]
    Pegs,
    /// A tongue along the seam's spine on one face, a groove on the other.
    Rail,
}

/// Seam registration for split exports. Read by the manifold ports
/// (`api/_lib/split.ts`, `python/waveopt_studio/split.py`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Seam {
    pub key: SeamKey,
    /// Peg / dowel diameter (mm).
    pub pin_diameter: f64,
    /// Peg length or socket depth on each side of the seam (mm).
    pub pin_depth: f64,
    /// Keys per side of the axis on each seam.
    pub per_side: u32,
    /// Radial fit allowance added to sockets and grooves (mm).
    pub fit: f64,
    /// Tongue width (mm).
    pub rail_width: f64,
    /// Tongue height on each side of the seam (mm).
    pub rail_depth: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BaseKind {
    /// No base: the part is supported by the baffle cutout only.
    #[default]
    None,
    /// The outer body is filled down to a flat underside on the floor plane.
    Flat,
    /// Like `Flat`, limited to a central band `width` wide (and `length`
    /// long from the bed face).
    Plinth,
    /// Two legs: the `Plinth` fill with a channel cut between them at export.
    Legs,
    /// A separate printed cradle under the driver body, with screw feet and
    /// an arm whose pad catches the horn's underside (`Base::stand`).
    Stand,
    /// The horn carved into a solid rectangular block with a flat bottom:
    /// the mouth is flush with its front face, the driver bolts to the rear.
    Box,
    /// Two bent steel L-brackets between the driver flange and the rear
    /// face, screwed to the cabinet top (a flat-pattern drawing, `Base::bracket`).
    Brackets,
}

impl BaseKind {
    /// Flat, plinth and legs fill the lower half of the lofted body.
    pub fn fills_body(self) -> bool {
        matches!(self, BaseKind::Flat | BaseKind::Plinth | BaseKind::Legs)
    }

    /// Stand and brackets are separate parts; the horn body is unchanged.
    pub fn separate(self) -> bool {
        matches!(self, BaseKind::Stand | BaseKind::Brackets)
    }
}

/// A flat underside or integrated stand so the waveguide sits level on a
/// cabinet top. The floor plane is `y = -(plate half-height) - offset`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Base {
    pub kind: BaseKind,
    /// Floor below the faceplate's bottom edge (mm).
    pub offset: f64,
    /// Plinth or leg width along x (mm, 0 = auto: 60% of the faceplate
    /// width for a plinth, 20 mm per leg).
    pub width: f64,
    /// Plinth/leg length along z from the bed face (mm, 0 = up to the ledge).
    pub length: f64,
    /// Leg centre spacing (mm, 0 = auto).
    pub leg_spacing: f64,
    /// Box height (mm, 0 = auto: from the floor up to the faceplate's top
    /// edge). The box width is `width` (0 = the faceplate width).
    pub height: f64,
    /// Box corner radius, seen from the front (mm).
    pub corner_radius: f64,
    /// Box front step: a flange `step_width` × `step_height` wide and
    /// `step_depth` deep at the front of the block, centred on it, that
    /// drops into a baffle pocket while the block behind it passes through
    /// the cutout (mm, `step_width` 0 = no step, `step_height` 0 = the
    /// side overhang all round).
    pub step_width: f64,
    pub step_height: f64,
    pub step_depth: f64,
    pub step_corner_radius: f64,
    pub stand: Stand,
    pub bracket: Bracket,
}

/// Cradle stand: a saddle under the driver body with screw feet either
/// side, and an arm ending in a pad that follows the horn's underside.
/// Printed separately, floor down.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Stand {
    /// Radial clearance between the saddle and the driver body, and
    /// between the pad and the horn (mm).
    pub fit: f64,
    /// How far up the driver body the saddle wraps, from the bottom (deg).
    pub wrap_deg: f64,
    /// Saddle length along the axis (mm, 0 = auto: 60% of the body length).
    pub cradle_length: f64,
    /// Width of each screw foot beside the saddle (mm).
    pub foot_width: f64,
    /// Foot thickness above the cabinet top (mm).
    pub foot_thickness: f64,
    /// Countersunk screw holes through the feet (0, 2 or 4).
    pub screw_count: u32,
    pub screw_diameter: f64,
    /// Arm and pad under the horn.
    pub arm: bool,
    /// Distance from the rear face to the far end of the pad (mm, 0 = auto:
    /// just behind the faceplate).
    pub pad_reach: f64,
    pub pad_length: f64,
    pub arm_width: f64,
    /// Arm beam height above the cabinet top (mm).
    pub arm_thickness: f64,
}

/// Bent steel L-bracket pair, sandwiched between the driver flange and the
/// rear face with the driver bolts, feet screwed to the cabinet top.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Bracket {
    /// Sheet thickness (mm).
    pub thickness: f64,
    /// Inside bend radius (mm, 0 = the thickness).
    pub bend_radius: f64,
    /// Foot length from the outside of the bend (mm).
    pub foot_length: f64,
    /// Clearance hole for the driver bolts (mm).
    pub bolt_clearance: f64,
    /// Screw holes in each foot.
    pub foot_holes: u32,
    pub foot_hole_diameter: f64,
    /// Hole centre to sheet edge (mm, 0 = 1.5 × the hole diameter).
    pub edge_margin: f64,
}

/// How a dome tweeter seats on the back of the guide.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TweeterSeat {
    /// The round faceplate nests in a pocket and screws on through its holes.
    #[default]
    Pocket,
    /// The faceplate is removed and the bare tweeter is epoxied to the flat
    /// back of the guide (the Soma Sonus method): it bears on a ring round
    /// the throat, a shallow relief outside the ring clears the rest of its
    /// front plate, and pegs in the old faceplate screw holes centre the dome.
    /// The `screw_*` holes are the peg sockets, in the relief floor.
    Pegs,
}

/// Dome tweeter mount: the round tweeter faceplate nests in a pocket in the
/// rear of the waveguide (self-centring) and is screwed on through its own
/// faceplate holes, or (`seat: pegs`) the bare tweeter is pegged and glued to
/// the flat back. The tweeter's front face is the pocket ceiling (or the back
/// face) and the horn throat starts `land` above it; this replaces
/// `Print::rear_thickness`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Tweeter {
    pub seat: TweeterSeat,
    /// Tweeter faceplate diameter (mm); the pocket adds `clearance`.
    pub faceplate_diameter: f64,
    /// Pocket depth = tweeter faceplate thickness (mm).
    pub pocket_depth: f64,
    /// Radial fit allowance on the pocket (mm).
    pub clearance: f64,
    /// Straight bore between the tweeter face and the horn throat (mm).
    pub land: f64,
    /// Blind holes matching the tweeter's faceplate holes.
    pub screw_count: u32,
    /// Pitch circle diameter of the faceplate holes (mm).
    pub screw_circle: f64,
    /// Hole diameter: a pilot for the tweeter's own screws by default (mm).
    pub screw_diameter: f64,
    /// Hole depth above the pocket ceiling (mm).
    pub screw_depth: f64,
    pub screw_angle_deg: f64,
    /// Radiating diameter, dome plus surround (mm).
    pub dome_diameter: f64,
    /// Dome height above its base (mm).
    pub dome_height: f64,
    /// Dome base below the tweeter's front face (mm).
    pub dome_recess: f64,
    /// Pegs: the ring the tweeter bears on, outside diameter (mm).
    pub lip_diameter: f64,
    /// Pegs: relief depth outside the ring (mm).
    pub lip_height: f64,
    /// Pegs: relief outside diameter; clear the tweeter's front plate (mm).
    pub relief_diameter: f64,
    /// Pegs: how far each peg stands proud of the relief floor (mm).
    pub peg_length: f64,
}

impl Default for WaveguideDesign {
    fn default() -> Self {
        crate::waveguide::presets::tritonia_like()
    }
}

impl Default for Throat {
    fn default() -> Self {
        Self { diameter: 25.4, angle_deg: 0.0 }
    }
}

impl Default for Rim {
    fn default() -> Self {
        Self { shape: RimShape::Rectangle, width: 180.0, height: 156.0, corner_radius: 16.0, exponent: 4.0, offset_y: 0.0 }
    }
}

impl Default for Profile {
    fn default() -> Self {
        Self {
            coverage_mode: CoverageMode::Auto,
            coverage_h_deg: 100.0,
            coverage_v_deg: 90.0,
            guide_fraction: 0.82,
            os_k: 1.0,
            term_s: 0.7,
            term_s_hv: 0.2,
            term_n: 3.7,
            term_q: 0.995,
            v_skew_deg: 0.0,
            h_taper_deg: 0.0,
        }
    }
}

impl Default for CreaseLayer {
    fn default() -> Self {
        Self { kind: CreaseKind::Signed, harmonic: 2, amplitude_deg: 0.0, sharpness: 1.0, phase_deg: 0.0 }
    }
}

impl Default for Morph {
    fn default() -> Self {
        Self { fixed_part: 0.0, rate: 3.0 }
    }
}

impl Default for Flutes {
    fn default() -> Self {
        Self { count: 0, depth: 0.0, sharpness: 2.0, start: 0.25, end: 0.95, phase_deg: 0.0 }
    }
}

impl Default for Faceplate {
    fn default() -> Self {
        Self {
            style: FaceplateStyle::Flange,
            lip_radius: 12.0,
            lip_taper_deg: 45.0,
            margin: 14.0,
            thickness: 8.0,
            corner_radius: 10.0,
            hole_count: 8,
            hole_diameter: 4.5,
            hole_inset: 7.0,
            countersink: true,
        }
    }
}

impl Default for Mount {
    fn default() -> Self {
        Self {
            mode: MountMode::Baffle,
            baffle_width: 260.0,
            baffle_height: 320.0,
            box_depth: 240.0,
            edge_radius: 12.0,
            axis_offset_y: 0.0,
        }
    }
}

impl Default for DriverMount {
    fn default() -> Self {
        // The standard 1" pattern: 4 × M6 on a 76.2 mm circle (ES-800 style),
        // here as 8 mm holes for M6 heat-set inserts. At 45° the bolts stay
        // off the quarter seams, and a two-bolt driver uses two of the four.
        Self {
            kind: DriverKind::Compression,
            bolt_count: 4,
            bolt_circle: 76.2,
            hole_diameter: 8.0,
            hole_depth: 12.0,
            angle_deg: 45.0,
            hole_style: HoleStyle::Insert,
            thread_diameter: 6.0,
            thread_pitch: 0.0,
            thread_clearance: 0.3,
            body_diameter: 110.0,
            body_length: 50.0,
        }
    }
}

/// ISO coarse pitch for a nominal metric size (mm).
pub fn iso_coarse_pitch(d: f64) -> f64 {
    const TABLE: [(f64, f64); 9] = [(2.0, 0.4), (2.5, 0.45), (3.0, 0.5), (4.0, 0.7), (5.0, 0.8), (6.0, 1.0), (8.0, 1.25), (10.0, 1.5), (12.0, 1.75)];
    TABLE.iter().find(|&&(n, _)| d <= n + 0.25).map_or(1.75, |&(_, p)| p)
}

impl DriverMount {
    pub fn is_thread(&self) -> bool {
        self.hole_style == HoleStyle::Thread
    }

    /// Thread pitch: `thread_pitch`, or ISO coarse for the size.
    pub fn pitch(&self) -> f64 {
        if self.thread_pitch > 0.0 { self.thread_pitch } else { iso_coarse_pitch(self.thread_diameter) }
    }

    /// Printed thread major (outer) diameter, clearance included.
    pub fn thread_major(&self) -> f64 {
        self.thread_diameter + self.thread_clearance
    }

    /// Printed thread minor (core) diameter: the internal thread's minor
    /// diameter D − 1.0825·P (ISO 68-1), clearance included.
    pub fn thread_minor(&self) -> f64 {
        self.thread_diameter - 1.0825 * self.pitch() + self.thread_clearance
    }

    pub fn is_through(&self) -> bool {
        self.hole_style == HoleStyle::Through
    }

    /// Through-hole diameter: ISO 273 medium clearance (about 1.1 d) plus
    /// `thread_clearance` for FDM shrinkage, 6.9 mm for M6.
    pub fn clearance_diameter(&self) -> f64 {
        1.1 * self.thread_diameter + self.thread_clearance
    }

    /// Flat nut seat diameter on the horn side of a through hole: a washer
    /// (2 d) and room for a socket around the nut, 17 mm for M6.
    pub fn seat_diameter(&self) -> f64 {
        2.0 * self.thread_diameter + 5.0
    }

    /// Widest diameter the hole cuts: the insert hole, the thread's major or
    /// a through hole's nut seat.
    pub fn hole_outer_diameter(&self) -> f64 {
        match self.hole_style {
            HoleStyle::Insert => self.hole_diameter,
            HoleStyle::Thread => self.thread_major(),
            HoleStyle::Through => self.seat_diameter(),
        }
    }

    /// Whether the driver has bolt holes at all.
    pub fn has_holes(&self) -> bool {
        self.bolt_count > 0 && self.hole_outer_diameter() > 0.0
    }
}

impl Default for Tweeter {
    fn default() -> Self {
        // A typical 1" dome with a round 104 mm faceplate and three screws.
        // Measure your tweeter: faceplates and hole circles vary by model.
        Self {
            faceplate_diameter: 104.0,
            pocket_depth: 4.0,
            clearance: 0.3,
            land: 2.0,
            screw_count: 3,
            screw_circle: 92.0,
            screw_diameter: 2.5,
            screw_depth: 8.0,
            screw_angle_deg: 90.0,
            dome_diameter: 30.0,
            dome_height: 6.0,
            dome_recess: 1.5,
            seat: TweeterSeat::Pocket,
            // The Soma Sonus SB26 guide's ring, relief and pegs.
            lip_diameter: 38.1,
            lip_height: 0.5,
            relief_diameter: 76.0,
            peg_length: 2.0,
        }
    }
}

impl Default for Print {
    fn default() -> Self {
        Self {
            wall: 4.0,
            rear_thickness: 14.0,
            ledge: Ledge::Flat,
            driver: DriverMount::default(),
            tweeter: Tweeter::default(),
            bed: [256.0, 256.0, 256.0],
            max_overhang_deg: 90.0,
            seam: Seam::default(),
            base: Base::default(),
        }
    }
}

impl Default for Seam {
    fn default() -> Self {
        Self { key: SeamKey::Pegs, pin_diameter: 4.0, pin_depth: 8.0, per_side: 3, fit: 0.25, rail_width: 6.0, rail_depth: 4.0 }
    }
}

impl Default for Base {
    fn default() -> Self {
        Self {
            kind: BaseKind::None,
            offset: 0.0,
            width: 0.0,
            length: 0.0,
            leg_spacing: 0.0,
            height: 0.0,
            corner_radius: 3.0,
            step_width: 0.0,
            step_height: 0.0,
            step_depth: 0.0,
            step_corner_radius: 3.0,
            stand: Stand::default(),
            bracket: Bracket::default(),
        }
    }
}

impl Default for Stand {
    fn default() -> Self {
        Self {
            fit: 0.5,
            wrap_deg: 50.0,
            cradle_length: 0.0,
            foot_width: 25.0,
            foot_thickness: 8.0,
            screw_count: 2,
            screw_diameter: 4.5,
            arm: true,
            pad_reach: 0.0,
            pad_length: 20.0,
            arm_width: 20.0,
            arm_thickness: 10.0,
        }
    }
}

impl Default for Bracket {
    fn default() -> Self {
        Self { thickness: 2.0, bend_radius: 0.0, foot_length: 40.0, bolt_clearance: 6.5, foot_holes: 2, foot_hole_diameter: 4.5, edge_margin: 0.0 }
    }
}

impl WaveguideDesign {
    pub fn throat_radius(&self) -> f64 {
        0.5 * self.throat.diameter
    }

    pub fn is_dome(&self) -> bool {
        self.print.driver.kind == DriverKind::DomeTweeter
    }

    /// Rolled lip instead of a faceplate flange.
    pub fn is_roundover(&self) -> bool {
        self.faceplate.style == FaceplateStyle::Roundover
    }

    /// Radius of the driven surface: the throat piston, or the dome base.
    pub fn source_radius(&self) -> f64 {
        if self.is_dome() { 0.5 * self.print.tweeter.dome_diameter } else { self.throat_radius() }
    }

    /// The phase plug, when it is enabled.
    pub fn plug(&self) -> Option<&super::phase_plug::PhasePlug> {
        self.phase_plug.enabled.then_some(&self.phase_plug)
    }

    /// Height of the phase plug's base (mm): the throat plane on a flat
    /// piston, the dome surface at the plug radius on a dome tweeter.
    pub fn plug_base_z(&self) -> f64 {
        if !self.is_dome() {
            return 0.0;
        }
        let tw = &self.print.tweeter;
        let (a, h) = (self.source_radius(), tw.dome_height);
        let rs = (a * a + h * h) / (2.0 * h);
        let z_apex = -tw.land - tw.dome_recess + h;
        let rp = self.phase_plug.radius().min(rs);
        z_apex - rs + (rs * rs - rp * rp).sqrt()
    }

    /// Area of the driven surface projected on the throat plane (mm²): the
    /// piston or the dome base, less the plug's footprint.
    pub fn source_area(&self) -> f64 {
        let a = self.source_radius();
        let rp = self.plug().map_or(0.0, |p| p.radius());
        std::f64::consts::PI * (a * a - rp * rp)
    }

    /// Material behind the throat plane (mm): the rear plate, or the tweeter
    /// pocket plus land (just the land for a pegged tweeter).
    pub fn rear_thickness(&self) -> f64 {
        let tw = &self.print.tweeter;
        match (self.is_dome(), tw.seat) {
            (false, _) => self.print.rear_thickness,
            (true, TweeterSeat::Pocket) => tw.pocket_depth + tw.land,
            (true, TweeterSeat::Pegs) => tw.land,
        }
    }

    /// Dome tweeter bare and pegged to the flat back.
    pub fn is_pegged(&self) -> bool {
        self.is_dome() && self.print.tweeter.seat == TweeterSeat::Pegs
    }

    /// Tweeter pocket radius including clearance (mm); the relief radius
    /// for a pegged tweeter.
    pub fn pocket_radius(&self) -> f64 {
        let tw = &self.print.tweeter;
        if self.is_pegged() { 0.5 * tw.relief_diameter } else { 0.5 * tw.faceplate_diameter + tw.clearance }
    }

    /// Validate parameter ranges; returns human-readable problems.
    pub fn validate(&self) -> Result<(), Vec<String>> {
        let mut errs = Vec::new();
        let r0 = self.throat_radius();
        let finite = |name: &str, v: f64, errs: &mut Vec<String>| {
            if !v.is_finite() {
                errs.push(format!("{name} must be finite"));
            }
        };
        for (n, v) in [
            ("throat.diameter", self.throat.diameter),
            ("rim.width", self.rim.width),
            ("rim.height", self.rim.height),
            ("depth", self.depth),
        ] {
            finite(n, v, &mut errs);
            if v <= 0.0 {
                errs.push(format!("{n} must be positive"));
            }
        }
        if self.throat.angle_deg < 0.0 || self.throat.angle_deg > 45.0 {
            errs.push("throat.angle_deg must be within 0..45".into());
        }
        if 0.5 * self.rim.width.min(self.rim.height) <= r0 * 1.05 {
            errs.push("rim must be larger than the throat".into());
        }
        if self.rim.shape == RimShape::Rectangle
            && self.rim.corner_radius > 0.5 * self.rim.width.min(self.rim.height)
        {
            errs.push("rim.corner_radius exceeds half the rim size".into());
        }
        if self.rim.shape == RimShape::Superellipse && !(1.0..=20.0).contains(&self.rim.exponent) {
            errs.push("rim.exponent must be within 1..20".into());
        }
        let p = &self.profile;
        if !(0.05..=1.0).contains(&p.guide_fraction) {
            errs.push("profile.guide_fraction must be within 0.05..1".into());
        }
        if !(0.0 < p.term_q && p.term_q <= 1.0) {
            errs.push("profile.term_q must be within (0, 1]".into());
        }
        if p.term_n < 1.0 {
            errs.push("profile.term_n must be >= 1".into());
        }
        if p.os_k <= 0.0 {
            errs.push("profile.os_k must be positive".into());
        }
        if p.coverage_mode == CoverageMode::Manual
            && ![p.coverage_h_deg, p.coverage_v_deg].iter().all(|a| (4.0..=170.0).contains(a))
        {
            errs.push("coverage angles must be within 4..170 deg".into());
        }
        if p.coverage_mode == CoverageMode::Manual {
            let (h, v, taper, skew) = (p.coverage_h_deg, p.coverage_v_deg, p.h_taper_deg, p.v_skew_deg);
            if !(taper.is_finite() && skew.is_finite()) || ![h + 0.5 * taper, h - 0.5 * taper, v + skew, v - skew].iter().all(|a| (4.0..=170.0).contains(a)) {
                errs.push("with skew and taper, every coverage angle (H ± taper/2, 2 × (V/2 ± skew/2)) must stay within 4..170 deg".into());
            }
        }
        if !self.rim.offset_y.is_finite() || self.rim.offset_y.abs() + r0 >= 0.5 * self.rim.height {
            errs.push("rim.offset_y plus the throat radius must stay inside half the rim height".into());
        }
        for (i, c) in self.creases.iter().enumerate() {
            if c.sharpness <= 0.0 {
                errs.push(format!("creases[{i}].sharpness must be positive"));
            }
            if c.harmonic > 24 {
                errs.push(format!("creases[{i}].harmonic must be <= 24"));
            }
        }
        if !(0.0..1.0).contains(&self.morph.fixed_part) {
            errs.push("morph.fixed_part must be within 0..1".into());
        }
        if self.morph.rate <= 0.0 {
            errs.push("morph.rate must be positive".into());
        }
        let f = &self.flutes;
        errs.extend(self.organic.validation_errors());
        errs.extend(self.lens.validation_errors(self));
        errs.extend(self.phase_plug.validation_errors());
        if let Some(pp) = self.plug() {
            // The source ring and the throat channel each keep at least 1 mm.
            if pp.radius() > r0.min(self.source_radius()) - 1.0 {
                errs.push("phase_plug.diameter must leave at least 1 mm all round in the throat and on the source".into());
            }
            if pp.length >= self.depth {
                errs.push("phase_plug.length must keep the tip inside the horn (less than depth)".into());
            }
            if pp.length < self.plug_base_z() + 1.0 {
                errs.push(format!("phase_plug.length must put the tip at least 1 mm in front of the plug's base (z = {:.1} mm on the dome)", self.plug_base_z()));
            }
        }
        if f.count > 0 && !(0.0 <= f.start && f.start < f.end && f.end <= 1.0) {
            errs.push("flutes window must satisfy 0 <= start < end <= 1".into());
        }
        if self.is_roundover() {
            let rho = self.faceplate.lip_radius;
            if !rho.is_finite() || rho < self.print.wall {
                errs.push("faceplate.lip_radius must be at least print.wall".into());
            }
            if rho > 0.5 * self.depth {
                errs.push("faceplate.lip_radius must be at most half the depth".into());
            }
            if !(45.0..=90.0).contains(&self.faceplate.lip_taper_deg) {
                errs.push("faceplate.lip_taper_deg must be within 45..90".into());
            }
            if self.print.base.kind == BaseKind::Box {
                errs.push("a rolled lip cannot sit in a box mount (the box has its own flat front)".into());
            }
        } else {
            if self.faceplate.thickness <= 0.0 || self.faceplate.thickness >= self.depth {
                errs.push("faceplate.thickness must be within (0, depth)".into());
            }
            if self.faceplate.margin < 0.0 {
                errs.push("faceplate.margin must be >= 0".into());
            }
        }
        if self.print.wall <= 0.4 {
            errs.push("print.wall must be > 0.4 mm".into());
        }
        if self.print.rear_thickness <= 0.0 {
            errs.push("print.rear_thickness must be positive".into());
        }
        if !(45.0..=90.0).contains(&self.print.max_overhang_deg) {
            errs.push("print.max_overhang_deg must be within 45..90".into());
        }
        let drv = &self.print.driver;
        if !self.is_dome() && drv.bolt_count > 0 && (drv.is_thread() || drv.is_through()) {
            for (name, v, lo, hi) in [
                ("print.driver.thread_diameter", drv.thread_diameter, 2.0, 12.0),
                ("print.driver.thread_pitch", drv.thread_pitch, 0.0, 3.0),
                ("print.driver.thread_clearance", drv.thread_clearance, 0.0, 1.0),
            ] {
                if !(lo..=hi).contains(&v) {
                    errs.push(format!("{name} must be within {lo}..{hi}"));
                }
            }
            if drv.is_thread() && drv.thread_minor() <= 0.0 {
                errs.push("print.driver.thread_pitch is too coarse for the thread diameter".into());
            }
        }
        let sm = &self.print.seam;
        for (name, v, lo, hi) in [
            ("print.seam.pin_diameter", sm.pin_diameter, 2.0, 8.0),
            ("print.seam.pin_depth", sm.pin_depth, 4.0, 20.0),
            ("print.seam.fit", sm.fit, 0.0, 1.0),
            ("print.seam.rail_width", sm.rail_width, 3.0, 12.0),
            ("print.seam.rail_depth", sm.rail_depth, 2.0, 8.0),
        ] {
            if !(lo..=hi).contains(&v) {
                errs.push(format!("{name} must be within {lo}..{hi}"));
            }
        }
        if !(1..=8).contains(&sm.per_side) {
            errs.push("print.seam.per_side must be within 1..8".into());
        }
        let b = &self.print.base;
        for (name, v) in [
            ("print.base.offset", b.offset),
            ("print.base.width", b.width),
            ("print.base.length", b.length),
            ("print.base.leg_spacing", b.leg_spacing),
            ("print.base.height", b.height),
            ("print.base.corner_radius", b.corner_radius),
            ("print.base.step_width", b.step_width),
            ("print.base.step_height", b.step_height),
            ("print.base.step_depth", b.step_depth),
            ("print.base.step_corner_radius", b.step_corner_radius),
        ] {
            if !(v.is_finite() && v >= 0.0) {
                errs.push(format!("{name} must be >= 0"));
            }
        }
        if b.kind == BaseKind::Box {
            let o = crate::waveguide::shapes::box_outline(self);
            let (rw, rh) = crate::waveguide::shapes::rim_outline(self).half_extents();
            let crate::waveguide::shapes::Outline::RoundedRect { cy, hw, hh, .. } = o else { unreachable!() };
            if hw < rw + 2.0 || cy + hh < rh + 2.0 || hh - cy < rh + 2.0 {
                errs.push("the box must be at least 2 mm larger than the mouth all round (print.base.width / height)".into());
            }
            if let Some((s, _)) = crate::waveguide::shapes::box_step(self) {
                let crate::waveguide::shapes::Outline::RoundedRect { hw: sw, hh: sh, .. } = s else { unreachable!() };
                if sw < hw + 1.0 || sh < hh + 1.0 {
                    errs.push("the box step must be at least 1 mm larger than the box all round (print.base.step_width / step_height)".into());
                }
                if !(b.step_depth > 0.0 && b.step_depth < self.depth) {
                    errs.push("print.base.step_depth must be within (0, depth)".into());
                }
            }
        }
        if b.kind.separate() {
            let drv = &self.print.driver;
            for (name, v, lo, hi) in [("print.driver.body_diameter", drv.body_diameter, 20.0, 400.0), ("print.driver.body_length", drv.body_length, 5.0, 300.0)] {
                if !(lo..=hi).contains(&v) {
                    errs.push(format!("{name} must be within {lo}..{hi}"));
                }
            }
        }
        if b.kind == BaseKind::Stand {
            let st = &b.stand;
            for (name, v, lo, hi) in [
                ("print.base.stand.fit", st.fit, 0.0, 3.0),
                ("print.base.stand.wrap_deg", st.wrap_deg, 15.0, 85.0),
                ("print.base.stand.cradle_length", st.cradle_length, 0.0, 300.0),
                ("print.base.stand.foot_width", st.foot_width, 0.0, 100.0),
                ("print.base.stand.foot_thickness", st.foot_thickness, 3.0, 40.0),
                ("print.base.stand.screw_diameter", st.screw_diameter, 2.0, 10.0),
                ("print.base.stand.pad_reach", st.pad_reach, 0.0, 1000.0),
                ("print.base.stand.pad_length", st.pad_length, 5.0, 200.0),
                ("print.base.stand.arm_width", st.arm_width, 8.0, 200.0),
                ("print.base.stand.arm_thickness", st.arm_thickness, 4.0, 60.0),
            ] {
                if !(lo..=hi).contains(&v) {
                    errs.push(format!("{name} must be within {lo}..{hi}"));
                }
            }
            if ![0, 2, 4].contains(&st.screw_count) {
                errs.push("print.base.stand.screw_count must be 0, 2 or 4".into());
            }
            if st.screw_count > 0 && st.foot_width < 2.0 * st.screw_diameter + 4.0 {
                errs.push("print.base.stand.foot_width is too narrow for its screw holes".into());
            }
        }
        if b.kind == BaseKind::Brackets {
            let br = &b.bracket;
            for (name, v, lo, hi) in [
                ("print.base.bracket.thickness", br.thickness, 0.5, 10.0),
                ("print.base.bracket.bend_radius", br.bend_radius, 0.0, 20.0),
                ("print.base.bracket.foot_length", br.foot_length, 15.0, 200.0),
                ("print.base.bracket.bolt_clearance", br.bolt_clearance, 2.0, 16.0),
                ("print.base.bracket.foot_hole_diameter", br.foot_hole_diameter, 2.0, 12.0),
                ("print.base.bracket.edge_margin", br.edge_margin, 0.0, 30.0),
            ] {
                if !(lo..=hi).contains(&v) {
                    errs.push(format!("{name} must be within {lo}..{hi}"));
                }
            }
            if br.foot_holes > 4 {
                errs.push("print.base.bracket.foot_holes must be within 0..4".into());
            }
            if self.is_dome() || self.print.driver.bolt_count == 0 {
                errs.push("steel brackets bolt on with the driver: set a driver bolt pattern".into());
            }
        }
        if self.is_pegged() {
            let t = &self.print.tweeter;
            if !(t.lip_diameter >= 2.0 * r0 + 2.0) {
                errs.push("print.tweeter.lip_diameter must be at least 2 mm wider than the throat".into());
            }
            if !(t.relief_diameter >= t.lip_diameter + 4.0) {
                errs.push("print.tweeter.relief_diameter must be at least 4 mm wider than the lip".into());
            }
            if !(t.lip_height > 0.0 && t.lip_height <= t.land) {
                errs.push("print.tweeter.lip_height must be within (0, land]: the relief must not reach past the throat".into());
            }
            if t.screw_count > 0 {
                let (r_in, r_out) = (0.5 * (t.screw_circle - t.screw_diameter), 0.5 * (t.screw_circle + t.screw_diameter));
                if r_in < 0.5 * t.lip_diameter + 0.5 || r_out > 0.5 * t.relief_diameter - 0.5 {
                    errs.push("the tweeter pegs must sit in the relief, between the lip and the relief edge".into());
                }
            }
            if !(t.peg_length >= 0.0) {
                errs.push("print.tweeter.peg_length must be >= 0".into());
            }
        }
        if self.is_dome() {
            let t = &self.print.tweeter;
            if !self.is_pegged() && t.pocket_depth <= 0.0 {
                errs.push("print.tweeter.pocket_depth must be positive".into());
            }
            if t.land < 0.0 {
                errs.push("print.tweeter.land must be >= 0".into());
            }
            if !self.is_pegged() && self.pocket_radius() < r0 + 2.0 {
                errs.push("the tweeter faceplate must be at least 4 mm wider than the throat".into());
            }
            if t.clearance < 0.0 {
                errs.push("print.tweeter.clearance must be >= 0".into());
            }
            let dome_max = if self.is_pegged() { t.lip_diameter } else { t.faceplate_diameter };
            if t.dome_diameter <= 0.0 || t.dome_diameter >= dome_max {
                errs.push(format!("print.tweeter.dome_diameter must be within (0, {} diameter)", if self.is_pegged() { "lip" } else { "faceplate" }));
            }
            if t.dome_height <= 0.0 || t.dome_height > 0.5 * t.dome_diameter {
                errs.push("print.tweeter.dome_height must be within (0, dome radius]".into());
            }
            if t.dome_recess < 0.0 {
                errs.push("print.tweeter.dome_recess must be >= 0".into());
            }
        }
        let m = &self.mount;
        if m.mode == MountMode::Baffle {
            let (pw, ph) = crate::waveguide::shapes::plate_size(self);
            if m.baffle_width < pw + 2.0 * m.edge_radius || m.baffle_height < ph + 2.0 * m.edge_radius + 2.0 * m.axis_offset_y.abs() {
                errs.push("baffle must be larger than the faceplate (plus edge radius and offset)".into());
            }
            if m.box_depth <= self.depth + 2.0 * m.edge_radius {
                errs.push("box_depth must exceed the waveguide depth plus two edge radii".into());
            }
            if m.edge_radius < 0.0 {
                errs.push("mount.edge_radius must be >= 0".into());
            }
        }
        if errs.is_empty() {
            Ok(())
        } else {
            Err(errs)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide::{presets, HornSurface};

    #[test]
    fn phase_plug_stays_out_of_the_json_until_it_is_used() {
        let d = presets::round_os();
        assert!(serde_json::to_value(&d).unwrap().get("phase_plug").is_none());
        let d = presets::dome_tweeter_plug();
        let json = serde_json::to_value(&d).unwrap();
        assert_eq!(json["phase_plug"]["diameter"], 16.0);
        assert_eq!(serde_json::from_value::<WaveguideDesign>(json).unwrap(), d);
        // Switched off with custom sizes, the sizes are kept.
        let mut d = d;
        d.phase_plug.enabled = false;
        assert!(serde_json::to_value(&d).unwrap().get("phase_plug").is_some());
    }

    #[test]
    fn json_without_defined_coverage_fields_is_unchanged() {
        for d in presets::all().into_iter().filter(|d| d.rim.offset_y == 0.0 && d.profile.v_skew_deg == 0.0) {
            let mut json = serde_json::to_value(&d).unwrap();
            json["profile"].as_object_mut().unwrap().remove("v_skew_deg");
            json["profile"].as_object_mut().unwrap().remove("h_taper_deg");
            json["rim"].as_object_mut().unwrap().remove("offset_y");
            let old: WaveguideDesign = serde_json::from_value(json).unwrap();
            assert_eq!(old, d);
            let (a, b) = (HornSurface::new(&old), HornSurface::new(&d));
            for i in 0..=10 {
                for j in 0..36 {
                    let (z, th) = (d.depth * i as f64 / 10.0, j as f64 * std::f64::consts::PI / 18.0);
                    assert_eq!(a.radius(z, th), b.radius(z, th), "{}", d.name);
                }
            }
        }
    }

    #[test]
    fn defined_coverage_limits() {
        let mut d = presets::keele_defined_coverage();
        assert!(d.validate().is_ok(), "{:?}", d.validate());
        d.profile.h_taper_deg = 150.0; // top H coverage below 4°
        assert!(d.validate().is_err());
        let mut d = presets::keele_defined_coverage();
        d.profile.v_skew_deg = 70.0; // up half-angle below 2°
        assert!(d.validate().is_err());
        let mut d = presets::keele_defined_coverage();
        d.rim.offset_y = -0.5 * d.rim.height + d.throat_radius(); // throat on the rim edge
        assert!(d.validate().is_err());
    }
}
