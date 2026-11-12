//! Vessel flutes (ocarinas): a shell of air with finger holes, blown
//! through a windway across a window onto a labium. The pitch is the
//! Helmholtz resonance of the cavity through its open holes. Units: mm.

pub mod checks;
pub mod derived;
pub mod design;
pub mod fingering;
pub mod outline;
pub mod presets;

pub use derived::{speed_of_sound, OcarinaGeometry};
pub use design::OcarinaDesign;
