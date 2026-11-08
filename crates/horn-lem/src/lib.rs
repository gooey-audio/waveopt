//! horn-lem: lumped-element model of a loudspeaker driver in a box.
//!
//! Electrical (Re, Le, semi-inductance), mechanical (Mms, Cms, Rms) and
//! acoustic (box compliance with absorption and leakage losses, port mass
//! or passive radiator) elements are solved per frequency as a small
//! circuit. Outputs follow VituixCAD's Enclosure tool and Boundary Lab's
//! transducer model: SPL, impedance, excursion, port velocity, current,
//! group delay and maximum SPL.
//!
//! Conventions: `exp(+jωt)` phasors (`Im Z > 0` is mass, matching
//! horn-bem), rms source voltage, ρ = 1.21 kg/m³, c = 343 m/s,
//! p_ref = 20 µPa. Designs are in catalogue units and converted to SI here.

pub mod circuit;
pub mod linalg;
pub mod load;
pub mod nonlinear;
pub mod radiation;
pub mod sweep;
pub mod ts;

pub use load::{Load, RadiationTable};
pub use nonlinear::{NonlinearOptions, NonlinearResponse};
pub use sweep::{solve, solve_nonlinear, DriverResponse, LemResponse};
pub use ts::DriverSi;

/// Air density (kg/m³).
pub const RHO: f64 = 1.21;
/// Speed of sound (m/s).
pub const C: f64 = 343.0;
/// Reference pressure (Pa).
pub const P_REF: f64 = 20e-6;
