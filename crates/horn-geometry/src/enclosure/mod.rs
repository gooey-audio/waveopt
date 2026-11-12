//! Loudspeaker enclosure family: a driver (Thiele/Small or lumped
//! electro-mechanical parameters) in a closed, vented or passive-radiator
//! box, plus the cabinet outline used for the BEM radiation model.
//! Units follow driver catalogues: Ω, mH, Hz, L, cm², mm, g.

pub mod derived;
pub mod design;
pub mod drivers;
pub mod presets;

pub use derived::PortSpot;
pub use design::{Alignment, Chamber, DriverFilter, DriverSlot, EnclosureDesign, FilterSection, Polarity, Wiring, MAX_DRIVERS};
