//! Driver slots (enclosure search M1): the legacy single-driver JSON
//! upgrades to one slot, slot 0 is mirrored into the legacy fields, and
//! validation, fitting and clamping cover every slot.

use horn_geometry::enclosure::design::*;
use horn_geometry::enclosure::presets;
use serde_json::Value;

/// `horn-cli box presets` from before driver slots (ebs/m00-plan).
const LEGACY_PRESETS: &str = include_str!("fixtures/legacy_enclosure_presets.json");

fn legacy() -> Vec<Value> {
    serde_json::from_str(LEGACY_PRESETS).unwrap()
}

fn two_woofers() -> EnclosureDesign {
    let mut d = presets::vented_20l();
    let drv = d.drivers[0].driver.clone();
    d.cabinet.height = 520.0;
    d.cabinet.port_y = -200.0;
    d.drivers = vec![
        DriverSlot { driver: drv.clone(), x: 0.0, y: 100.0, ..DriverSlot::default() },
        DriverSlot { driver: drv, x: 0.0, y: -45.0, ..DriverSlot::default() },
    ];
    d.sync();
    d
}

#[test]
fn legacy_json_becomes_one_slot_with_mirrored_fields() {
    for v in legacy() {
        let d: EnclosureDesign = serde_json::from_value(v.clone()).unwrap();
        assert_eq!(d.drivers.len(), 1, "{}", d.name);
        let s = &d.drivers[0];
        let drv: Driver = serde_json::from_value(v["driver"].clone()).unwrap();
        assert_eq!(s.driver, drv);
        assert_eq!(d.driver, drv);
        assert_eq!(s.x, v["cabinet"]["driver_x"].as_f64().unwrap());
        assert_eq!(s.y, v["cabinet"]["driver_y"].as_f64().unwrap());
        assert_eq!((s.polarity, s.filter, s.displacement_l), (Polarity::Normal, DriverFilter::None, None));
        assert_eq!(d.wiring, Wiring::Parallel);
        assert!(d.validate().is_ok(), "{}: {:?}", d.name, d.validate());
    }
}

#[test]
fn presets_are_unchanged_apart_from_the_new_keys() {
    let old = legacy();
    // Presets added since (the multi-driver ones) come after the legacy four.
    let new = presets::all();
    assert!(new.len() >= old.len());
    assert!(new[old.len()..].iter().all(|p| p.drivers.len() > 1), "new single-driver presets belong in the fixture");
    for (o, n) in old.iter().zip(&new) {
        let mut v = serde_json::to_value(n).unwrap();
        let obj = v.as_object_mut().unwrap();
        let drivers = obj.remove("drivers").expect("drivers key");
        assert_eq!(obj.remove("wiring"), Some(Value::from("parallel")));
        assert_eq!(&v, o, "{}", n.name);
        // The one slot carries the legacy driver and position.
        assert_eq!(drivers[0]["driver"], o["driver"]);
        assert_eq!(drivers[0]["x"], o["cabinet"]["driver_x"]);
        assert_eq!(drivers[0]["y"], o["cabinet"]["driver_y"]);
        assert_eq!(drivers[0]["filter"], serde_json::json!({"kind": "none"}));
        assert_eq!(drivers[0]["polarity"], "normal");
        assert!(drivers[0]["displacement_l"].is_null());
    }
}

#[test]
fn multi_slot_design_round_trips() {
    let mut d = two_woofers();
    d.drivers[1].polarity = Polarity::Inverted;
    d.drivers[1].filter = DriverFilter::Lowpass { fc: 300.0, order: 2 };
    d.drivers[0].filter = DriverFilter::SeriesInductor { l_mh: 1.5, r_ohm: 0.3 };
    d.drivers[0].displacement_l = Some(0.8);
    assert!(d.validate().is_ok(), "{:?}", d.validate());
    let s = serde_json::to_string(&d).unwrap();
    assert!(s.contains(r#""filter":{"kind":"lowpass","fc":300.0,"order":2}"#), "{s}");
    assert!(s.contains(r#""filter":{"kind":"series_inductor","l_mh":1.5,"r_ohm":0.3}"#), "{s}");
    assert!(s.contains(r#""polarity":"inverted""#) && s.contains(r#""wiring":"parallel""#), "{s}");
    let back: EnclosureDesign = serde_json::from_str(&s).unwrap();
    assert_eq!(back, d);
    // Serialisation writes the legacy mirror of slot 0 too.
    let v: Value = serde_json::from_str(&s).unwrap();
    assert_eq!(v["driver"], v["drivers"][0]["driver"]);
    assert_eq!(v["cabinet"]["driver_y"], v["drivers"][0]["y"]);
}

#[test]
fn slots_win_over_a_stale_mirror() {
    // A client that edits `drivers` sends the old mirror along; slot 0 wins.
    let mut v = serde_json::to_value(presets::closed_10l()).unwrap();
    v["drivers"][0]["y"] = Value::from(-20.0);
    v["drivers"][0]["driver"]["re"] = Value::from(5.5);
    let d: EnclosureDesign = serde_json::from_value(v.clone()).unwrap();
    assert_eq!((d.cabinet.driver_y, d.driver.re), (-20.0, 5.5));
    // An empty slot list is treated like a design saved before slots.
    v["drivers"] = Value::Array(vec![]);
    let d: EnclosureDesign = serde_json::from_value(v).unwrap();
    assert_eq!(d.drivers.len(), 1);
    assert_eq!(d.drivers[0].y, d.cabinet.driver_y);
}

#[test]
fn partial_slot_json_uses_defaults() {
    let d: EnclosureDesign = serde_json::from_str(r#"{"kind":"enclosure","drivers":[{"y":50},{"y":-120,"filter":{"kind":"series_inductor","l_mh":2}}]}"#).unwrap();
    assert_eq!(d.drivers.len(), 2);
    assert_eq!(d.drivers[1].filter, DriverFilter::SeriesInductor { l_mh: 2.0, r_ohm: 0.0 });
    assert_eq!(d.drivers[0].driver, Driver::default());
    assert_eq!(d.cabinet.driver_y, 50.0);
    for (bad, want) in [(r#"{"kind":"bandpass"}"#, "unknown filter kind"), (r#"{"kind":"lowpass","fc":300}"#, "order"), (r#"{"kind":"lowpass","order":2}"#, "fc"), (r#"{"kind":"series_inductor"}"#, "l_mh"), (r#"{"fc":300}"#, "kind")] {
        let e = serde_json::from_str::<DriverFilter>(bad).unwrap_err().to_string();
        assert!(e.contains(want), "{bad}: {e}");
        let json = format!(r#"{{"drivers":[{{"filter":{bad}}}]}}"#);
        assert!(serde_json::from_str::<EnclosureDesign>(&json).is_err(), "{json}");
    }
    let f: DriverFilter = serde_json::from_str(r#"{"kind":"lowpass","fc":300,"order":2,"extra":1}"#).unwrap();
    assert_eq!(f, DriverFilter::Lowpass { fc: 300.0, order: 2 });
}

#[test]
fn slot_count_filter_ranges_and_series_filters_are_checked() {
    let errs = |d: &EnclosureDesign| d.validate().err().unwrap_or_default();
    let mut d = two_woofers();
    assert!(errs(&d).is_empty(), "{:?}", errs(&d));

    d.wiring = Wiring::Series;
    assert!(errs(&d).is_empty(), "{:?}", errs(&d));
    d.drivers[1].filter = DriverFilter::Lowpass { fc: 300.0, order: 2 };
    assert!(errs(&d).iter().any(|e| e.contains("series wiring")), "{:?}", errs(&d));
    d.wiring = Wiring::Parallel;
    assert!(errs(&d).is_empty(), "{:?}", errs(&d));

    for (f, want) in [
        (DriverFilter::Lowpass { fc: 10.0, order: 2 }, "drivers.1.filter.fc"),
        (DriverFilter::Lowpass { fc: 6000.0, order: 2 }, "drivers.1.filter.fc"),
        (DriverFilter::Lowpass { fc: 300.0, order: 0 }, "drivers.1.filter.order"),
        (DriverFilter::Lowpass { fc: 300.0, order: 5 }, "drivers.1.filter.order"),
        (DriverFilter::SeriesInductor { l_mh: 0.01, r_ohm: 0.0 }, "drivers.1.filter.l_mh"),
        (DriverFilter::SeriesInductor { l_mh: 60.0, r_ohm: 0.0 }, "drivers.1.filter.l_mh"),
        (DriverFilter::SeriesInductor { l_mh: 1.0, r_ohm: -0.1 }, "drivers.1.filter.r_ohm"),
    ] {
        d.drivers[1].filter = f;
        assert!(errs(&d).iter().any(|e| e.contains(want)), "{f:?}: {:?}", errs(&d));
    }
    for f in [DriverFilter::Lowpass { fc: 20.0, order: 1 }, DriverFilter::Lowpass { fc: 5000.0, order: 4 }, DriverFilter::SeriesInductor { l_mh: 0.05, r_ohm: 0.0 }, DriverFilter::SeriesInductor { l_mh: 50.0, r_ohm: 1.0 }] {
        d.drivers[1].filter = f;
        assert!(errs(&d).is_empty(), "{f:?}: {:?}", errs(&d));
    }
    d.drivers[1].filter = DriverFilter::None;

    d.drivers[1].driver.re = -1.0;
    d.drivers[1].displacement_l = Some(-0.5);
    let e = errs(&d);
    assert!(e.iter().any(|e| e.contains("drivers.1.driver.re")) && e.iter().any(|e| e.contains("drivers.1.displacement_l")), "{e:?}");
    // One slot keeps the single-driver messages.
    let mut one = presets::closed_10l();
    one.drivers[0].driver.re = -1.0;
    assert!(errs(&one).contains(&"driver.re must be positive".to_string()), "{:?}", errs(&one));

    let mut many = presets::pr_sub();
    many.drivers = vec![DriverSlot::default(); MAX_DRIVERS + 1];
    assert!(errs(&many).iter().any(|e| e.contains("1 to 4 drivers")), "{:?}", errs(&many));
    many.drivers.clear();
    assert!(errs(&many).iter().any(|e| e.contains("1 to 4 drivers")), "{:?}", errs(&many));
}

#[test]
fn overlapping_and_off_baffle_slots_are_reported_and_clamped() {
    let mut d = two_woofers();
    assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
    let r = d.drivers[0].driver.radius_mm();

    // Cones closer than the sum of their radii overlap.
    d.drivers[1].y = d.drivers[0].y - 2.0 * r + 1.0;
    assert!(d.fit_problems().iter().any(|e| e == "drivers 1 and 2 overlap; move them apart on the baffle"), "{:?}", d.fit_problems());
    d.drivers[1].y = d.drivers[0].y - 2.0 * r;
    assert!(!d.fit_problems().iter().any(|e| e.contains("overlap")), "{:?}", d.fit_problems());

    // A front port against the second cone.
    let mut d = two_woofers();
    d.cabinet.port_y = d.drivers[1].y - r;
    assert!(d.fit_problems().iter().any(|e| e.contains("port overlaps driver 2")), "{:?}", d.fit_problems());
    d.box_.port.position = PortPosition::Rear;
    assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());

    // Off the baffle: reported, then clamped back inside the walls by sync,
    // which also re-mirrors slot 0.
    let mut d = two_woofers();
    d.box_.port.position = PortPosition::Rear;
    d.drivers[1].y = -400.0;
    d.drivers[0].x = 300.0;
    let p = d.fit_problems();
    assert!(p.iter().any(|e| e.starts_with("driver 1 (Ø")) && p.iter().any(|e| e.starts_with("driver 2 (Ø")), "{p:?}");
    d.sync();
    assert!(d.fit_problems().is_empty(), "{:?}", d.fit_problems());
    let (hx, hy) = d.inner_half_extents();
    assert!((d.drivers[1].y - -(hy - r)).abs() < 1e-9, "{}", d.drivers[1].y);
    assert!((d.drivers[0].x - (hx - r)).abs() < 1e-9, "{}", d.drivers[0].x);
    assert_eq!((d.cabinet.driver_x, d.cabinet.driver_y), (d.drivers[0].x, d.drivers[0].y));

    // The single-driver messages are unchanged.
    let mut one = presets::vented_20l();
    one.drivers[0].y = 400.0;
    assert!(one.fit_problems().iter().any(|e| e.starts_with("driver (Ø")), "{:?}", one.fit_problems());
    let mut one = presets::vented_20l();
    one.cabinet.port_y = one.drivers[0].y - 40.0;
    assert!(one.fit_problems().iter().any(|e| e == "port overlaps the driver; move them apart on the baffle"), "{:?}", one.fit_problems());
}

#[test]
fn single_driver_guard() {
    assert!(presets::closed_10l().single_driver("x").is_ok());
    let e = two_woofers().single_driver("the lumped model").unwrap_err();
    assert!(e.contains("supports one driver"), "{e}");
}
