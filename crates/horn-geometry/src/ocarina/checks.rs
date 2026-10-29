//! Printability and playability checks, cheap enough for every slider move.

use serde::Serialize;

use super::derived::OcarinaGeometry;
use super::design::*;
use super::outline;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Level {
    Ok,
    Warn,
    Error,
}

#[derive(Debug, Clone, Serialize)]
pub struct Check {
    pub level: Level,
    pub code: &'static str,
    pub message: String,
}

/// Minimum web between holes and clearance to the side wall (mm).
pub const MIN_WEB: f64 = 3.0;
/// Smallest hole a 0.4 mm nozzle prints round enough to tune (mm).
pub const MIN_HOLE: f64 = 2.5;
/// Longest roof bridge across the cavity before it sags (mm).
pub const MAX_BRIDGE: f64 = 25.0;

fn check(out: &mut Vec<Check>, level: Level, code: &'static str, message: String) {
    out.push(Check { level, code, message });
}

/// All checks for a design and its resolved geometry.
pub fn report(d: &OcarinaDesign, g: &OcarinaGeometry) -> Vec<Check> {
    use Level::*;
    let mut out = Vec::new();
    let b = &d.body;
    let v = &d.voicing;
    if !outline::is_simple(&g.inner) || outline::signed_area(&g.inner) <= 0.0 {
        check(&mut out, Error, "inner_outline", "the wall offset folds the outline over; use fewer sharp corners or a thinner wall".into());
    }
    if b.wall < 1.6 {
        check(&mut out, Warn, "wall", format!("{:.1} mm wall: print at least 4 wall loops so it stays airtight", b.wall));
    }
    for (i, h) in g.holes.iter().enumerate() {
        let name = d.holes.get(i).map_or(String::new(), |h| h.finger.clone());
        if !outline::contains(&g.inner, h.centre) || h.margin < MIN_WEB {
            check(&mut out, Error, "hole_margin", format!("hole {} ({name}) is {:.1} mm from the side wall (min {MIN_WEB})", i + 1, h.margin.max(0.0)));
        }
        if h.web < MIN_WEB {
            check(&mut out, Error, "hole_web", format!("hole {} ({name}) leaves a {:.1} mm web to its neighbour (min {MIN_WEB})", i + 1, h.web.max(0.0)));
        }
        if h.printed_diameter < MIN_HOLE {
            check(&mut out, Warn, "hole_small", format!("hole {} prints at {:.1} mm; below {MIN_HOLE} mm it is hard to tune", i + 1, h.printed_diameter));
        }
    }
    let vg = &g.voicing;
    if !vg.y_exit.is_finite() || vg.y_lab < outline::bbox(&g.inner).0[1] + 5.0 {
        check(&mut out, Error, "window", "the window does not fit under the top wall at the mouthpiece".into());
    }
    if v.windway_height < 1.0 {
        check(&mut out, Warn, "windway", format!("{:.1} mm windway may clog or print shut (≥ 1.0 mm)", v.windway_height));
    }
    if v.edge_thickness < 0.4 {
        check(&mut out, Warn, "labium", format!("{:.2} mm labium flat is thinner than a 0.4 mm nozzle line", v.edge_thickness));
    }
    if 0.5 * b.thickness - b.wall - vg.z_jet.abs() + 0.5 * v.windway_height < 0.0 {
        check(&mut out, Error, "windway_roof", "the windway breaks through the face; thicken the wall".into());
    }
    let roof_bridge = (b.thickness - 2.0 * b.wall).max(0.0);
    let n = g.inner.len();
    let flat_roof = (0..n).any(|i| {
        let (a, c) = (g.inner[i], g.inner[(i + 1) % n]);
        // Downward-facing edge of a counter-clockwise outline runs right to left.
        c[0] < a[0] && outline::slope_deg(a, c) < 45.0 && (a[0] - c[0]) > 2.0
    });
    if d.print.orientation == Orientation::Edge && flat_roof && roof_bridge > MAX_BRIDGE {
        check(&mut out, Warn, "bridge", format!("the cavity roof bridges {roof_bridge:.0} mm when printed on edge (≤ {MAX_BRIDGE:.0} mm sags less)"));
    }
    let bed = d.print.bed;
    let [w, h, t] = g.size;
    let (sx, sy, sz) = match d.print.orientation {
        Orientation::Edge => (w, t, h),
        Orientation::Flat => (w, h, t),
    };
    if sx > bed[0] || sy > bed[1] || sz > bed[2] {
        check(&mut out, Error, "bed", format!("{sx:.0} × {sy:.0} × {sz:.0} mm does not fit the {:.0} × {:.0} × {:.0} mm bed", bed[0], bed[1], bed[2]));
    }
    if out.iter().all(|c| c.level == Ok) {
        check(&mut out, Ok, "ok", "prints on edge without supports".into());
    }
    out
}

impl OcarinaDesign {
    /// Hard errors that stop meshing (JSON-level sanity, not printability).
    pub fn validate(&self) -> Result<(), Vec<String>> {
        let mut e = Vec::new();
        let b = &self.body;
        if b.outline.len() < 3 {
            e.push("outline needs at least 3 corners".into());
        }
        if !(b.scale > 0.05 && b.scale < 20.0) {
            e.push("body scale must be between 0.05 and 20".into());
        }
        if !(b.wall >= 0.4 && b.thickness > 2.0 * b.wall + 2.0) {
            e.push("thickness must leave at least 2 mm of cavity inside the walls".into());
        }
        if b.corner_radius < 0.0 {
            e.push("corner radius must be ≥ 0".into());
        }
        if self.holes.len() > 16 {
            e.push("at most 16 holes".into());
        }
        if self.holes.iter().any(|h| !(h.diameter > 0.0 && h.diameter < 40.0) || !h.x.is_finite() || !h.y.is_finite()) {
            e.push("hole diameters must be between 0 and 40 mm".into());
        }
        let v = &self.voicing;
        for (name, val) in [("windway width", v.windway_width), ("windway height", v.windway_height), ("window length", v.window_length), ("mouthpiece length", v.mouthpiece_length)] {
            if !(val > 0.0 && val < 100.0) {
                e.push(format!("{name} must be positive"));
            }
        }
        if !(v.labium_angle_deg > 5.0 && v.labium_angle_deg < 80.0) {
            e.push("labium angle must be between 5° and 80°".into());
        }
        if b.outline.len() >= 3 {
            let c = self.corners();
            if !outline::is_simple(&c) {
                e.push("outline crosses itself".into());
            }
        }
        if self.tuning.d_min <= 0.0 || self.tuning.d_max <= self.tuning.d_min {
            e.push("hole size range must have d_min < d_max".into());
        }
        if e.is_empty() {
            Ok(())
        } else {
            Err(e)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::super::presets;
    use super::*;

    #[test]
    fn presets_are_valid_and_printable() {
        for d in presets::all() {
            d.validate().unwrap_or_else(|e| panic!("{}: {e:?}", d.name));
            let g = d.geometry();
            let errors: Vec<_> = report(&d, &g).into_iter().filter(|c| c.level == Level::Error).collect();
            assert!(errors.is_empty(), "{}: {errors:?}", d.name);
            assert!(g.volume > 10_000.0, "{}: {}", d.name, g.volume);
            let json = serde_json::to_string(&d).unwrap();
            let back: OcarinaDesign = serde_json::from_str(&json).unwrap();
            assert_eq!((back.name, back.holes.len(), back.tuning.chart), (d.name.clone(), d.holes.len(), d.tuning.chart));
        }
    }

    #[test]
    fn crowded_holes_are_flagged() {
        let mut d = presets::pendant4();
        d.holes[1].x = d.holes[0].x + 1.0;
        d.holes[1].y = d.holes[0].y;
        let r = report(&d, &d.geometry());
        assert!(r.iter().any(|c| c.code == "hole_web"));
    }

    #[test]
    fn box_cavity_volume() {
        let mut d = presets::pendant4();
        d.body.outline = vec![[-30.0, -30.0], [30.0, -30.0], [30.0, 30.0], [-30.0, 30.0]];
        d.body.corner_radius = 0.0;
        let g = d.geometry();


        // Block sits flush under a flat roof: nothing inside the cavity.

        let (w, t) = (d.body.wall, d.body.thickness);
        assert!((g.volume - (60.0 - 2.0 * w).powi(2) * (t - 2.0 * w)).abs() < 1e-6, "{}", g.volume);
    }
}
