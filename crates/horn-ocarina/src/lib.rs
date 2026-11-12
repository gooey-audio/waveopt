//! horn-ocarina: pitch model, auto-tuner and calibration for vessel
//! flutes designed with `horn_geometry::ocarina`.

pub mod calibrate;
mod lm;
pub mod model;
pub mod resonance;
pub mod tune;

pub use calibrate::{calibrate, ream_advice, Source};
pub use model::{predict, Prediction};
pub use tune::{tune, TuneReport};

use horn_geometry::ocarina::{presets as raw, OcarinaDesign};

/// Built-in presets, each tuned to its chart.
pub fn presets() -> Vec<OcarinaDesign> {
    raw::all().into_iter().map(|d| tune(&d).map(|(t, _)| t).unwrap_or(d)).collect()
}
