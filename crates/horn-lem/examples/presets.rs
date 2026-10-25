//! Print derived figures for the built-in presets.
fn main() {
    for d in horn_geometry::enclosure::presets::all() {
        let r = horn_lem::solve(&d, horn_lem::Load::Lumped).unwrap();
        let x = &r.derived;
        println!("{}: sens2.83 {:.1} dB, passband {:.1}, fc {:?} qtc {:?} fb {:?} fp {:?} Lp {:?} f3 {:?} xpk {:.1} vport {:?} zmin {:.2}@{:.0}\n  {}\n  warnings {:?}\n  notes {:?}", d.name, x.sensitivity_2v83_db, x.spl_passband_db, x.fc, x.qtc, x.fb, x.fp, x.port_length, x.f3, x.excursion_peak_mm, x.port_velocity_peak_ms, x.z_min, x.z_min_freq, x.alignment_hint, r.warnings, r.notes);
    }
}
