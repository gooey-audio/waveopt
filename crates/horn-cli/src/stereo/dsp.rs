//! Frequency-domain routing of Mid = (L + R)/2 and Side = (L - R)/2.
//! The returned complex drives multiply the unit-source BEM fields before
//! summation. Changing the mix therefore needs no new acoustic solve.

use std::f64::consts::TAU;

use anyhow::{ensure, Result};
use horn_bem::Complex64 as C;
use horn_geometry::enclosure::Alignment;
use horn_lem::circuit::section;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Mix {
    pub name: String,
    pub routes: Vec<Route>,
}

/// A filtered contribution to one driver. Multiple routes sum coherently.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Route {
    /// 0 = left, 1 = right, 2 = optional centre.
    pub driver: usize,
    /// Signed linear gains. (1, 1) drives L, (1, -1) drives R.
    #[serde(default)]
    pub mid: f64,
    #[serde(default)]
    pub side: f64,
    #[serde(default)]
    pub delay_ms: f64,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    filters: Vec<Filter>,
}

/// Cascade of analogue LR4 sections. The all-pass is the sum of a
/// complementary pair, useful for phase matching nested crossovers.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Filter {
    HighpassHz(f64),
    LowpassHz(f64),
    AllpassHz(f64),
}

impl Filter {
    fn cutoff(self) -> f64 {
        match self {
            Self::HighpassHz(fc) | Self::LowpassHz(fc) | Self::AllpassHz(fc) => fc,
        }
    }

    fn transfer(self, f: f64) -> C {
        let lr = |high| section(f / self.cutoff(), 4, Alignment::LinkwitzRiley, high);
        match self {
            Self::HighpassHz(_) => lr(true),
            Self::LowpassHz(_) => lr(false),
            Self::AllpassHz(_) => lr(true) + lr(false),
        }
    }
}

impl Mix {
    pub fn validate(&self, n_drivers: usize) -> Result<()> {
        ensure!(!self.name.trim().is_empty(), "mix name must be nonempty");
        ensure!(!self.routes.is_empty(), "mix {:?} has no routes", self.name);
        for (i, route) in self.routes.iter().enumerate() {
            let label = format!("mix {:?} route {i}", self.name);
            ensure!(
                route.driver < n_drivers,
                "{label} references driver {} with only {n_drivers} drivers",
                route.driver
            );
            ensure!(
                route.mid.is_finite() && route.side.is_finite(),
                "{label} needs finite mid and side gains"
            );
            // Match the enclosure active filter's range checks.
            ensure!(
                (0.0..=20.0).contains(&route.delay_ms),
                "{label} delay_ms must be within 0..20"
            );
            let mut high = 0.0_f64;
            let mut low = f64::INFINITY;
            for &filter in &route.filters {
                let fc = filter.cutoff();
                ensure!(
                    (10.0..=40000.0).contains(&fc),
                    "{label} filter must be within 10..40000 Hz"
                );
                match filter {
                    Filter::HighpassHz(_) => high = high.max(fc),
                    Filter::LowpassHz(_) => low = low.min(fc),
                    Filter::AllpassHz(_) => (),
                }
            }
            ensure!(high < low, "{label} highpass_hz must be below lowpass_hz");
        }
        ensure!(
            self.routes.iter().any(|r| r.mid != 0.0 || r.side != 0.0),
            "mix {:?} has only zero gains",
            self.name
        );
        Ok(())
    }

    /// Complex [Mid, Side] coefficients per driver, at positive frequency
    /// after validation. In horn-bem's exp(+iωt) convention a delay rotates
    /// by −ωt. All LR4 sections include the crossover's phase rotation.
    pub fn weights(&self, freq_hz: f64, n_drivers: usize) -> Vec<[C; 2]> {
        let mut out = vec![[C::default(); 2]; n_drivers];
        for r in &self.routes {
            let delay = C::from_polar(1.0, -TAU * freq_hz * r.delay_ms * 1e-3);
            let h = r
                .filters
                .iter()
                .fold(delay, |h, filter| h * filter.transfer(freq_hz));
            out[r.driver][0] += h * r.mid;
            out[r.driver][1] += h * r.side;
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    fn mix(routes: Value) -> Mix {
        serde_json::from_value(json!({"name": "test", "routes": routes})).unwrap()
    }

    fn close(a: C, b: C) {
        assert!((a - b).norm() < 1e-12, "{a} vs {b}");
    }

    #[test]
    fn plain_lr_recovers_the_original_channels_with_a_right_delay() {
        let m = mix(json!([
            {"driver": 0, "mid": 1, "side": 1},
            {"driver": 1, "mid": 0.5, "side": -0.5, "delay_ms": 0.25}
        ]));
        m.validate(3).unwrap();
        let w = m.weights(1000.0, 3);
        let (left, right) = (C::new(2.0, -1.0), C::new(3.0, 4.0));
        let drive = |[mid, side]: [C; 2]| mid * (left + right) / 2.0 + side * (left - right) / 2.0;
        close(drive(w[0]), left);
        close(drive(w[1]), C::new(0.0, -0.5) * right);
        close(drive(w[2]), C::default());
    }

    #[test]
    fn lr4_routes_sum_flat_with_phase_and_side_stays_band_limited() {
        let m = mix(json!([
            {"driver": 0, "mid": 1, "filters": [{"lowpass_hz": 700}]},
            {"driver": 0, "mid": 1, "filters": [{"highpass_hz": 700}]},
            {"driver": 0, "side": -1, "filters": [{"highpass_hz": 160}, {"lowpass_hz": 3200}]}
        ]));
        m.validate(2).unwrap();
        for f in [20.0, 160.0, 700.0, 3200.0, 20000.0] {
            let [mid, side] = m.weights(f, 2)[0];
            assert!((mid.norm() - 1.0).abs() < 1e-12);
            let band = 1.0 / ((1.0 + (160.0 / f).powi(4)) * (1.0 + (f / 3200.0).powi(4)));
            assert!((side.norm() - band).abs() < 1e-12);
        }
        // Each half is down 6 dB and inverted at the crossover.
        close(m.weights(700.0, 2)[0][0], C::new(-1.0, 0.0));
    }

    #[test]
    fn bad_routes_fail_before_the_solve() {
        let mut m = mix(json!([{"driver": 2, "mid": 1}]));
        assert!(m.validate(2).is_err());
        m.validate(3).unwrap();
        m.routes[0].mid = f64::NAN;
        assert!(m.validate(3).is_err());
        for routes in [
            json!([]),
            json!([{"driver": 0}]),
            json!([{"driver": 0, "mid": 1, "delay_ms": -1}]),
            json!([{"driver": 1, "mid": 1, "filters": [{"lowpass_hz": 0}]}]),
            json!([{"driver": 0, "side": 1, "filters": [{"highpass_hz": 800}, {"lowpass_hz": 700}]}]),
        ] {
            assert!(mix(routes).validate(2).is_err());
        }
        assert!(serde_json::from_value::<Route>(json!({"driver": 0, "delay": 5})).is_err());
    }
}
