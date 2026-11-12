//! Built-in starting enclosures.

use super::design::*;
use super::drivers;

/// All presets, in UI order.
pub fn all() -> Vec<EnclosureDesign> {
    vec![vented_20l(), closed_10l(), pr_sub(), infinite_baffle(), two_woofer_vented(), two_way_vented()]
}

/// Look up a preset by name.
pub fn by_name(name: &str) -> Option<EnclosureDesign> {
    all().into_iter().find(|d| d.name == name)
}

fn driver(name: &str) -> Driver {
    drivers::by_name(name).expect("built-in driver").driver
}

/// A preset with its net volume and port length derived from the cabinet.
fn base(name: &str, drv: &str, box_: BoxSpec, cabinet: Cabinet) -> EnclosureDesign {
    let driver = driver(drv);
    let slot = DriverSlot { driver: driver.clone(), x: cabinet.driver_x, y: cabinet.driver_y, ..DriverSlot::default() };
    let mut d = EnclosureDesign { kind: "enclosure".into(), name: name.into(), driver, drivers: vec![slot], wiring: Wiring::Parallel, box_, cabinet, sim: SimSpec::default(), style: None };
    d.sync();
    d
}

/// 7" woofer, about 20 L net tuned to 40 Hz with one front 50 mm port.
pub fn vented_20l() -> EnclosureDesign {
    base(
        "Vented 20 L",
        "Dayton Audio RS180-8",
        BoxSpec { box_type: BoxType::Vented, vb: 20.0, ql: 7.0, fb: Some(40.0), ..BoxSpec::default() },
        Cabinet { width: 220.0, height: 380.0, depth: 360.0, driver_y: 70.0, port_y: -120.0, ..Cabinet::default() },
    )
}

/// 6.5" woofer, 10 L sealed (Qtc ≈ 0.8).
pub fn closed_10l() -> EnclosureDesign {
    base(
        "Closed 10 L",
        "SB Acoustics SB17NRX2C35-8",
        BoxSpec { box_type: BoxType::Closed, vb: 10.0, fill: Fill::Light, qa: 20.0, ..BoxSpec::default() },
        Cabinet { width: 200.0, height: 320.0, depth: 250.0, driver_y: 30.0, ..Cabinet::default() },
    )
}

/// 10" subwoofer with a 10" passive radiator in 40 L.
pub fn pr_sub() -> EnclosureDesign {
    let pr = drivers::radiators().into_iter().next().expect("built-in radiator").pr;
    let mut d = base(
        "PR sub",
        "Dayton Audio RSS265HF-4",
        BoxSpec { box_type: BoxType::PassiveRadiator, vb: 40.0, fill: Fill::Light, qa: 30.0, pr, ..BoxSpec::default() },
        Cabinet { width: 380.0, height: 420.0, depth: 340.0, edge_radius: 15.0, driver_y: 0.0, port_y: 0.0, ..Cabinet::default() },
    );
    d.box_.port.position = PortPosition::Rear;
    d.sim.f_hi = 1000.0;
    d.sync();
    d
}

/// 7" Revelator on a large baffle with no box loading (free-air Q).
pub fn infinite_baffle() -> EnclosureDesign {
    base(
        "Infinite baffle",
        "Scan-Speak 18W/8531G00",
        BoxSpec { box_type: BoxType::InfiniteBaffle, vb: 0.0, ..BoxSpec::default() },
        Cabinet { width: 600.0, height: 900.0, depth: 300.0, edge_radius: 20.0, driver_y: 100.0, ..Cabinet::default() },
    )
}

/// Two 7" woofers in parallel (4 Ω), about 40 L net tuned to 38 Hz with
/// two front ports below them: the multi-driver starting point.
pub fn two_woofer_vented() -> EnclosureDesign {
    let mut d = base(
        "2 × RS180 vented",
        "Dayton Audio RS180-8",
        BoxSpec { box_type: BoxType::Vented, vb: 40.0, ql: 7.0, fb: Some(38.0), ..BoxSpec::default() },
        Cabinet { width: 240.0, height: 640.0, depth: 365.0, driver_y: 175.0, port_y: -235.0, ..Cabinet::default() },
    );
    // Re-derive the port length for two ports and the second slot.
    d.box_.port.count = 2;
    d.box_.port.length = None;
    d.box_.fb = Some(38.0);
    let second = DriverSlot { y: -5.0, ..d.drivers[0].clone() };
    d.drivers.push(second);
    d.sync();
    d
}

/// 2-way stand-mount: a 7" woofer in about 18 L tuned to 42 Hz with a rear
/// port, and a 1" dome tweeter (own sealed chamber) above it. Active
/// Linkwitz–Riley 4th-order crossover at 2.5 kHz, the tweeter padded down
/// 3 dB to the woofer's sensitivity.
pub fn two_way_vented() -> EnclosureDesign {
    let mut d = base(
        "2-way: RS180 + ND25FA vented",
        "Dayton Audio RS180-8",
        BoxSpec { box_type: BoxType::Vented, vb: 18.0, ql: 7.0, fb: Some(42.0), ..BoxSpec::default() },
        Cabinet { width: 220.0, height: 400.0, depth: 320.0, edge_radius: 12.0, driver_y: -40.0, port_y: -100.0, ..Cabinet::default() },
    );
    let xo = FilterSection { fc: 2500.0, order: 4, alignment: Alignment::LinkwitzRiley };
    d.drivers[0].filter = DriverFilter::Active { hp: None, lp: Some(xo), gain_db: 0.0, delay_ms: 0.0 };
    d.drivers.push(DriverSlot {
        driver: driver("Dayton Audio ND25FA-4"),
        x: 0.0,
        y: 85.0,
        filter: DriverFilter::Active { hp: Some(xo), lp: None, gain_db: -3.0, delay_ms: 0.0 },
        chamber: Chamber::Sealed,
        ..DriverSlot::default()
    });
    d.box_.port.position = PortPosition::Rear;
    d.cabinet.port_y = 0.0;
    d.sim.f_hi = 20000.0;
    d.sim.n = 300;
    d.sync();
    d
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn presets_validate_and_round_trip() {
        for p in all() {
            p.validate().unwrap_or_else(|e| panic!("{}: {e:?}", p.name));
            let s = serde_json::to_string(&p).unwrap();
            assert!(s.contains("\"box\":{\"type\""), "{s}");
            let q: EnclosureDesign = serde_json::from_str(&s).unwrap();
            assert_eq!(p, q);
        }
    }

    #[test]
    fn presets_are_synced_near_their_nominal_volume() {
        for (p, want) in [(vented_20l(), 20.0), (closed_10l(), 10.0), (pr_sub(), 40.0)] {
            let mut q = p.clone();
            q.sync();
            assert_eq!(p, q, "{}", p.name);
            assert!((p.box_.vb / want - 1.0).abs() < 0.03, "{}: {} L", p.name, p.box_.vb);
        }
        let v = vented_20l();
        assert!(v.box_.fb.is_none() && v.box_.port.length.is_some());
        assert!((v.vented_fb().unwrap() - 40.0).abs() < 1e-9);
    }

    #[test]
    fn partial_json_uses_defaults() {
        let d: EnclosureDesign = serde_json::from_str(r#"{"kind":"enclosure","box":{"type":"vented","vb":25,"fb":35}}"#).unwrap();
        assert_eq!(d.box_.box_type, BoxType::Vented);
        assert!(d.validate().is_ok(), "{:?}", d.validate());
    }
}
