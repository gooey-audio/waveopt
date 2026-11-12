//! Quantities derived from the cabinet: internal and net volume, the
//! layout of the ports (or passive radiators) on their panel and whether
//! they fit, and the port length ↔ tuning relation that keeps the port
//! size and Fb linked.

use std::f64::consts::PI;

use super::design::*;

/// Speed of sound (m/s); matches `horn_lem::C`.
pub const C: f64 = 343.0;

/// One port or passive-radiator opening on its panel (mm, panel centre).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PortSpot {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
    pub round: bool,
}

impl EnclosureDesign {
    fn parametric(&self) -> bool {
        self.cabinet.source != "upload"
    }

    /// Half extents of the panel inside the walls (mm), parametric cabinet.
    pub fn inner_half_extents(&self) -> (f64, f64) {
        let c = &self.cabinet;
        ((0.5 * c.width - c.wall).max(0.0), (0.5 * c.height - c.wall).max(0.0))
    }

    /// Internal volume before any displacement (L): the outside size less
    /// the walls, or the measured volume of an uploaded cabinet.
    pub fn gross_volume_l(&self) -> Option<f64> {
        let c = &self.cabinet;
        if !self.parametric() {
            return c.inner_volume;
        }
        let t = 2.0 * c.wall;
        Some((c.width - t).max(0.0) * (c.height - t).max(0.0) * (c.depth - t).max(0.0) * 1e-6)
    }

    /// Air displaced by the port tubes of a vented box (L).
    pub fn port_volume_l(&self, length_mm: f64) -> f64 {
        if self.box_.box_type != BoxType::Vented {
            return 0.0;
        }
        let p = &self.box_.port;
        p.count as f64 * p.area_mm2() * length_mm.max(0.0) * 1e-6
    }

    /// Net volume (L) with a port of `length_mm`: the internal volume less
    /// the ports and `box.displacement`. `None` when the cabinet has no
    /// known internal volume (an upload that was never measured).
    pub fn net_volume_l(&self, length_mm: f64) -> Option<f64> {
        Some((self.gross_volume_l()? - self.box_.displacement - self.port_volume_l(length_mm)).max(0.0))
    }

    /// Ports (vented) or passive radiators, in a row centred on
    /// (`port_x`, `port_y`) with a pitch of 1.25 × their width.
    pub fn port_spots(&self) -> Vec<PortSpot> {
        let c = &self.cabinet;
        let (count, w, h, round) = match self.box_.box_type {
            BoxType::Vented => {
                let p = &self.box_.port;
                let (w, h) = p.size_mm();
                (p.count, w, h, matches!(p.shape, PortShape::Round { .. }))
            }
            BoxType::PassiveRadiator => {
                let dia = 2.0 * (self.box_.pr.sp * 100.0 / PI).sqrt();
                (self.box_.pr.count, dia, dia, true)
            }
            _ => return vec![],
        };
        let pitch = 1.25 * w;
        (0..count)
            .map(|k| PortSpot { x: c.port_x + (k as f64 - 0.5 * (count as f64 - 1.0)) * pitch, y: c.port_y, w, h, round })
            .collect()
    }

    /// Half extents of the whole port row about (`port_x`, `port_y`).
    fn port_row_half(&self) -> Option<(f64, f64)> {
        let s = self.port_spots();
        let (a, b) = (s.first()?, s.last()?);
        Some((0.5 * (b.x - a.x) + 0.5 * a.w, 0.5 * a.h))
    }

    /// Keep every driver and the port row inside the walls of a parametric
    /// cabinet (centred when they are too big to fit at all), then mirror
    /// slot 0 into the legacy fields.
    pub fn clamp_positions(&mut self) {
        if self.parametric() {
            let (hx, hy) = self.inner_half_extents();
            let fit = |v: f64, half: f64, lim: f64| if half <= lim { v.clamp(half - lim, lim - half) } else { 0.0 };
            for s in &mut self.drivers {
                let r = s.driver.radius_mm();
                s.x = fit(s.x, r, hx);
                s.y = fit(s.y, r, hy);
            }
            if let Some((rx, ry)) = self.port_row_half() {
                let c = &mut self.cabinet;
                c.port_x = fit(c.port_x, rx, hx);
                c.port_y = fit(c.port_y, ry, hy);
            }
        }
        self.mirror_slot0();
    }

    /// Drivers and ports that do not fit on their panel of a parametric
    /// cabinet, drivers that overlap each other, or front ports that
    /// overlap a driver.
    pub fn fit_problems(&self) -> Vec<String> {
        let mut errs = Vec::new();
        if !self.parametric() {
            return errs;
        }
        const EPS: f64 = 1e-6;
        let c = &self.cabinet;
        let (hx, hy) = self.inner_half_extents();
        let n = self.drivers.len();
        // "driver" for a single-driver design, "driver 2" otherwise.
        let label = |i: usize| if n == 1 { "driver".to_string() } else { format!("driver {}", i + 1) };
        for (i, s) in self.drivers.iter().enumerate() {
            let r = s.driver.radius_mm();
            if s.x.abs() + r > hx + EPS || s.y.abs() + r > hy + EPS {
                errs.push(format!("{} (Ø{:.0} mm) does not fit on the baffle ({:.0} × {:.0} mm inside the walls)", label(i), 2.0 * r, 2.0 * hx, 2.0 * hy));
            }
        }
        for (i, a) in self.drivers.iter().enumerate() {
            for (j, b) in self.drivers.iter().enumerate().skip(i + 1) {
                if (a.x - b.x).hypot(a.y - b.y) < a.driver.radius_mm() + b.driver.radius_mm() - EPS {
                    errs.push(format!("drivers {} and {} overlap; move them apart on the baffle", i + 1, j + 1));
                }
            }
        }
        let Some((rx, ry)) = self.port_row_half() else { return errs };
        let spots = self.port_spots();
        let rear = self.box_.port.position == PortPosition::Rear;
        let panel = if rear { "rear panel" } else { "baffle" };
        // Subject and verb ending: "port needs" / "2 ports need".
        let (what, v) = match (self.box_.box_type, spots.len()) {
            (BoxType::Vented, 1) => ("port".to_string(), "s"),
            (BoxType::Vented, n) => (format!("{n} ports"), ""),
            (_, 1) => ("passive radiator".to_string(), "s"),
            (_, n) => (format!("{n} passive radiators"), ""),
        };
        if rx > hx + EPS {
            errs.push(format!("{what} need{v} {:.0} mm across but the {panel} is {:.0} mm wide inside the walls; use fewer or smaller ones, or a wider cabinet", 2.0 * rx, 2.0 * hx));
        } else if ry > hy + EPS {
            errs.push(format!("{what} need{v} {:.0} mm but the {panel} is {:.0} mm tall inside the walls", 2.0 * ry, 2.0 * hy));
        } else if c.port_x.abs() + rx > hx + EPS || c.port_y.abs() + ry > hy + EPS {
            errs.push(format!("{what} hang{v} off the {panel}, outside the walls"));
        }
        if !rear {
            for (i, slot) in self.drivers.iter().enumerate() {
                let r = slot.driver.radius_mm();
                let hits = |s: &PortSpot| {
                    let (dx, dy) = (s.x - slot.x, s.y - slot.y);
                    if s.round {
                        dx.hypot(dy) < r + 0.5 * s.w - EPS
                    } else {
                        let (qx, qy) = ((dx.abs() - 0.5 * s.w).max(0.0), (dy.abs() - 0.5 * s.h).max(0.0));
                        qx.hypot(qy) < r - EPS
                    }
                };
                if spots.iter().any(hits) {
                    let whom = if n == 1 { "the driver".to_string() } else { format!("driver {}", i + 1) };
                    errs.push(format!("{what} overlap{v} {whom}; move them apart on the baffle"));
                }
            }
        }
        errs
    }

    /// Total port area (m²) and end correction ΔL (m) of a vented box.
    fn port_acoustics(&self) -> (f64, f64) {
        let p = &self.box_.port;
        let sp_one = p.area_mm2() * 1e-6;
        (p.count as f64 * sp_one, p.ends.end_correction() * (sp_one / PI).sqrt())
    }

    /// Helmholtz tuning of a vented box (Hz): `box.fb` when given,
    /// otherwise from `box.vb` and the port length.
    pub fn vented_fb(&self) -> Option<f64> {
        if self.box_.box_type != BoxType::Vented {
            return None;
        }
        if self.box_.fb.is_some() {
            return self.box_.fb;
        }
        let lp = self.box_.port.length? * 1e-3;
        let (sp, dl) = self.port_acoustics();
        let vb = self.box_.vb * 1e-3 * self.box_.fill.factor();
        (vb > 0.0 && lp + dl > 0.0).then(|| C / (2.0 * PI) * (sp / (vb * (lp + dl))).sqrt())
    }

    /// Port length (mm) that tunes a vented box to `fb`. When the net
    /// volume comes from the cabinet it shrinks as the port grows, so solve
    /// (Lp + ΔL)(V0 − k·Lp) = c²Sp / (2π fb)² for the shorter root.
    pub fn port_length_for_fb(&self, fb: f64) -> Result<f64, String> {
        if !(fb.is_finite() && fb > 0.0) {
            return Err("Fb must be positive".into());
        }
        let (sp, dl) = self.port_acoustics();
        let fill = self.box_.fill.factor();
        let a = C * C * sp / (4.0 * PI * PI * fb * fb);
        let (v0, k) = match self.gross_volume_l() {
            Some(g) => ((g - self.box_.displacement).max(0.0) * 1e-3 * fill, sp * fill),
            None => (self.box_.vb * 1e-3 * fill, 0.0),
        };
        let b = v0 - k * dl;
        let disc = b * b - 4.0 * k * (a - v0 * dl);
        if v0 <= 0.0 || b <= 0.0 || disc < 0.0 {
            return Err(format!("Fb = {fb:.1} Hz is too low for this box: the port would fill it; use a smaller or fewer ports, or a bigger box"));
        }
        // Shorter root, written to stay accurate when k → 0 (Lp = a/V0 − ΔL).
        let lp = 2.0 * (a - v0 * dl) / (b + disc.sqrt());
        if lp <= 0.0 {
            return Err(format!(
                "port too short for Fb = {fb:.1} Hz: the end correction alone is {:.0} mm; use a smaller or fewer ports",
                dl * 1e3
            ));
        }
        Ok(lp * 1e3)
    }

    /// Bring the derived values in line with the cabinet: a vented `box.fb`
    /// becomes a stored port length, every driver slot and the ports are
    /// kept on their panels, slot 0 is mirrored into the legacy `driver`
    /// and `cabinet.driver_x/y`, and `box.vb` is set to the net volume.
    pub fn sync(&mut self) {
        if self.box_.box_type == BoxType::Vented {
            if let Some(fb) = self.box_.fb {
                if let Ok(l) = self.port_length_for_fb(fb) {
                    self.box_.port.length = Some(l);
                    self.box_.fb = None;
                }
            }
        }
        self.clamp_positions();
        if self.box_.box_type != BoxType::InfiniteBaffle {
            if let Some(v) = self.net_volume_l(self.box_.port.length.unwrap_or(0.0)) {
                self.box_.vb = v;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::enclosure::presets;

    #[test]
    fn style_survives_load_sync_and_save() {
        let mut v = serde_json::to_value(presets::vented_20l()).unwrap();
        assert!(v.get("style").is_none(), "unstyled designs serialise without `style`");
        let style = serde_json::json!({"v": 1, "form": {"archetype": "lute"}, "materials": {"body": "walnut"}});
        v["style"] = style.clone();
        let mut d: EnclosureDesign = serde_json::from_value(v).unwrap();
        d.sync();
        let back = serde_json::to_value(&d).unwrap();
        assert_eq!(back["style"], style);
    }

    #[test]
    fn net_volume_is_inside_less_port_and_displacement() {
        let mut d = presets::vented_20l();
        d.cabinet = Cabinet { width: 200.0, height: 300.0, depth: 250.0, wall: 20.0, ..d.cabinet };
        d.box_.displacement = 1.5;
        d.box_.port.shape = PortShape::Round { diameter: 50.0 };
        d.box_.port.count = 2;
        let inside = 160.0 * 260.0 * 210.0 * 1e-6;
        let port = 2.0 * 0.25 * PI * 50.0 * 50.0 * 100.0 * 1e-6;
        assert!((d.net_volume_l(100.0).unwrap() - (inside - 1.5 - port)).abs() < 1e-9);
        d.box_.box_type = BoxType::Closed;
        assert!((d.net_volume_l(100.0).unwrap() - (inside - 1.5)).abs() < 1e-9);
    }

    #[test]
    fn port_length_for_fb_round_trips_with_the_shrinking_volume() {
        let mut d = presets::vented_20l();
        for fill in [Fill::None, Fill::Heavy] {
            d.box_.fill = fill;
            for fb in [30.0, 45.0, 70.0] {
                d.box_.fb = Some(fb);
                d.sync();
                assert!(d.box_.fb.is_none());
                assert!((d.vented_fb().unwrap() - fb).abs() < 1e-9, "{fill:?} {fb}: {:?}", d.vented_fb());
            }
        }
        // A fixed volume (no cabinet volume) reduces to Lp = c²Sp/(ω²Vb) − ΔL.
        d.cabinet.source = "upload".into();
        d.box_.fill = Fill::None;
        d.box_.vb = 20.0;
        let l = d.port_length_for_fb(40.0).unwrap();
        let (sp, dl) = d.port_acoustics();
        let want = C * C * sp / ((2.0 * PI * 40.0).powi(2) * 0.020) - dl;
        assert!((l - want * 1e3).abs() < 1e-9);
    }

    #[test]
    fn longer_ports_lower_the_tuning() {
        let mut d = presets::vented_20l();
        let fb = d.vented_fb().unwrap();
        d.box_.port.length = Some(d.box_.port.length.unwrap() * 1.5);
        d.sync();
        assert!(d.vented_fb().unwrap() < fb);
        d.box_.port.shape = PortShape::Round { diameter: 70.0 };
        d.sync();
        assert!(d.vented_fb().unwrap() > fb);
    }

    #[test]
    fn ports_must_fit_on_the_panel() {
        let mut d = presets::vented_20l();
        assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
        d.box_.port.count = 6;
        d.box_.port.shape = PortShape::Round { diameter: 100.0 };
        assert!(d.fit_problems().iter().any(|e| e.contains("across")), "{:?}", d.fit_problems());
        assert!(d.validate().is_err());

        let mut d = presets::vented_20l();
        d.cabinet.port_y = -400.0;
        assert!(d.fit_problems().iter().any(|e| e.contains("off the baffle")), "{:?}", d.fit_problems());
        d.clamp_positions();
        assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
        assert!((d.cabinet.port_y - -(0.5 * d.cabinet.height - d.cabinet.wall - 25.0)).abs() < 1e-9);

        let mut d = presets::vented_20l();
        d.cabinet.port_y = d.cabinet.driver_y - 40.0;
        assert!(d.fit_problems().iter().any(|e| e.contains("overlap")), "{:?}", d.fit_problems());
        d.box_.port.position = PortPosition::Rear;
        assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
    }

    #[test]
    fn shrinking_the_cabinet_carries_the_port_along() {
        let mut d = presets::vented_20l();
        d.cabinet.port_x = 60.0;
        d.cabinet.width = 190.0;
        d.sync();
        assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
        assert!((d.cabinet.port_x - (95.0 - 18.0 - 25.0)).abs() < 1e-9);
    }
}
