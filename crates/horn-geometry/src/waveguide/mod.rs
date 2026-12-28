//! Baffle-mounted waveguide family: OS-SE profile with coverage-angle
//! crease layers, morphed onto a fixed rim (rectangle, oval, superellipse),
//! with optional flutes. Units: millimetres and degrees.

pub mod checks;
pub mod design;
pub mod lens;
pub mod lip;
pub mod presets;
pub mod organic;
pub mod pinch;
pub mod sculpt;
pub mod shapes;
pub mod surface;
pub mod symmetry;

pub use design::WaveguideDesign;
pub use surface::HornSurface;
pub use symmetry::Symmetry;
