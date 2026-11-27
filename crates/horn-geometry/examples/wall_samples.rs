//! Reference horn-wall radii for CAD fidelity checks (scripts/cad/fidelity.mjs).
//!
//!     cargo run --release -p horn-geometry --example wall_samples -- design.json < queries
//!
//! Each stdin line is `z theta` (mm, radians); each stdout line is the wall radius
//! `HornSurface::radius(z, theta)` in mm. The design is normalized as the studio does.

use std::io::{BufRead, Write};

use horn_geometry::waveguide::design::WaveguideDesign;
use horn_geometry::waveguide::surface::HornSurface;

fn main() {
    let path = std::env::args().nth(1).expect("usage: wall_samples design.json < 'z theta' lines");
    let text = std::fs::read_to_string(&path).expect("read design");
    let design: WaveguideDesign = serde_json::from_str(&text).expect("parse design");
    let s = HornSurface::new(&design);
    let stdin = std::io::stdin();
    let mut out = std::io::BufWriter::new(std::io::stdout());
    for line in stdin.lock().lines() {
        let line = line.expect("stdin");
        let mut it = line.split_whitespace().map(|x| x.parse::<f64>().expect("number"));
        let (Some(z), Some(t)) = (it.next(), it.next()) else { continue };
        writeln!(out, "{:.9}", s.radius(z, t)).unwrap();
    }
}
