use horn_geometry::ocarina::presets;
fn main() {
    for d in presets::all() {
        let p = horn_ocarina::predict(&d);
        println!("{} V={:.1}cm3 Gw={:.2} g={:?}", d.name, p.volume_cm3, p.window_conductance, p.hole_conductance.iter().map(|g| (g*100.0).round()/100.0).collect::<Vec<_>>());
        for s in [0.4, 0.6, 0.8, 1.0, 1.5, 2.5] { let mut e = d.clone(); e.body.scale = s; println!("  scale {s}: V {:.1}", e.geometry().volume/1000.0); }
        for n in &p.notes { print!("{} {:.0}({:+.0}) ", n.note, n.hz, n.cents); } println!();
        let (t, r) = horn_ocarina::tune(&d).unwrap();
        println!("  tuned scale {:.3} d={:?} max {:.1}", t.body.scale, t.holes.iter().map(|h| h.diameter).collect::<Vec<_>>(), r.max_error);
    }
}
