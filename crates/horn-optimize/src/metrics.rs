//! Acoustic metrics computation from simulation output.

use serde::{Deserialize, Serialize};

/// Computed acoustic metrics from a simulation.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AcousticMetrics {
    /// Mean on-axis SPL across frequencies (dB).
    pub mean_on_axis_spl: f64,

    /// SPL flatness: std dev of on-axis response (lower is flatter).
    pub spl_flatness: f64,

    /// Beamwidth at -6 dB for each frequency.
    pub beamwidths: Vec<BeamwidthAtFrequency>,

    /// Average beamwidth across frequencies.
    pub avg_beamwidth: f64,

    /// Directivity index estimate at each frequency.
    pub directivity_indices: Vec<(f64, f64)>,

    /// Average directivity index.
    pub avg_directivity_index: f64,

    /// Smoothness penalty: average variation in polar response.
    pub smoothness_penalty: f64,

    /// Overall composite score (higher is better, 0-1).
    pub composite_score: f64,
}

/// Beamwidth at a specific frequency.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BeamwidthAtFrequency {
    pub frequency: f64,
    pub beamwidth_deg: f64,
}

/// Compute acoustic metrics from simulation output.
pub fn compute_metrics(
    output: &crate::types::SimulationOutput,
    target_beamwidth: Option<(f64, f64)>,
) -> AcousticMetrics {
    let n_freqs = output.frequencies.len();

    // Mean on-axis SPL
    let mean_spl: f64 = output.on_axis_spl.iter().sum::<f64>() / n_freqs.max(1) as f64;

    // SPL flatness (standard deviation)
    let variance: f64 = output
        .on_axis_spl
        .iter()
        .map(|&s| (s - mean_spl).powi(2))
        .sum::<f64>()
        / n_freqs.max(1) as f64;
    let spl_flatness = variance.sqrt();

    // Beamwidth computation
    let beamwidths: Vec<BeamwidthAtFrequency> = output
        .polar_response
        .iter()
        .map(|slice| {
            let bw = compute_beamwidth(&slice.angles_deg, &slice.spl_db, -6.0);
            BeamwidthAtFrequency {
                frequency: slice.frequency,
                beamwidth_deg: bw,
            }
        })
        .collect();

    let avg_beamwidth: f64 = beamwidths
        .iter()
        .map(|bw| bw.beamwidth_deg)
        .sum::<f64>()
        / beamwidths.len().max(1) as f64;

    // Directivity index estimate
    let directivity_indices: Vec<(f64, f64)> = output
        .polar_response
        .iter()
        .map(|slice| {
            let di = estimate_directivity_index(&slice.angles_deg, &slice.spl_db);
            (slice.frequency, di)
        })
        .collect();

    let avg_di: f64 = directivity_indices
        .iter()
        .map(|&(_, di)| di)
        .sum::<f64>()
        / directivity_indices.len().max(1) as f64;

    // Smoothness penalty
    let smoothness = compute_smoothness(&output.polar_response);

    // Composite score
    let flatness_score = 1.0 / (1.0 + spl_flatness / 3.0); // Normalize: 3dB std → 0.5
    let smoothness_score = 1.0 / (1.0 + smoothness);
    let bw_score = if let Some((target_h, _target_v)) = target_beamwidth {
        1.0 / (1.0 + (avg_beamwidth - target_h).abs() / 30.0)
    } else {
        0.5
    };

    let composite_score = 0.4 * flatness_score + 0.3 * smoothness_score + 0.3 * bw_score;

    AcousticMetrics {
        mean_on_axis_spl: mean_spl,
        spl_flatness,
        beamwidths,
        avg_beamwidth,
        directivity_indices,
        avg_directivity_index: avg_di,
        smoothness_penalty: smoothness,
        composite_score,
    }
}

/// Compute -6 dB beamwidth from polar data.
fn compute_beamwidth(angles: &[f64], spl: &[f64], threshold_db: f64) -> f64 {
    if angles.is_empty() || spl.is_empty() {
        return 0.0;
    }

    let max_spl = spl.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
    let target_spl = max_spl + threshold_db;

    // Find angles where SPL drops below target
    let mut left_angle = angles[0];
    let mut right_angle = angles[angles.len() - 1];

    for (i, &angle) in angles.iter().enumerate() {
        if spl[i] >= target_spl {
            left_angle = angle;
            break;
        }
    }

    for (i, &angle) in angles.iter().enumerate().rev() {
        if spl[i] >= target_spl {
            right_angle = angle;
            break;
        }
    }

    (right_angle - left_angle).abs().max(0.0)
}

/// Estimate directivity index from polar SPL data.
fn estimate_directivity_index(angles: &[f64], spl: &[f64]) -> f64 {
    if angles.len() < 2 || spl.is_empty() {
        return 0.0;
    }

    // DI = on-axis SPL - 10*log10(average intensity over sphere)
    let on_axis = spl[0];
    let n = angles.len() as f64;

    // Simple average over angles (approximation of spherical integration)
    let sum_intensity: f64 = spl
        .iter()
        .map(|&spl_db| 10.0_f64.powf(spl_db / 10.0))
        .sum();

    let avg_intensity_db = 10.0 * (sum_intensity / n).log10();
    on_axis - avg_intensity_db
}

/// Compute smoothness penalty from polar data.
fn compute_smoothness(polar: &[crate::types::PolarSlice]) -> f64 {
    if polar.is_empty() || polar[0].angles_deg.len() < 2 {
        return 0.0;
    }

    let mut total_variation = 0.0;
    let mut count = 0;

    for slice in polar {
        for w in slice.spl_db.windows(2) {
            total_variation += (w[1] - w[0]).abs();
            count += 1;
        }
    }

    if count == 0 {
        0.0
    } else {
        total_variation / count as f64
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_beamwidth_computation() {
        let angles: Vec<f64> = (-90..=90).step_by(5).map(|a| a as f64).collect();
        let spl: Vec<f64> = angles
            .iter()
            .map(|&a| {
                if a.abs() < 45.0 { 100.0 } else { 100.0 - 0.3 * (a.abs() - 45.0) }
            })
            .collect();

        let bw = compute_beamwidth(&angles, &spl, -6.0);
        assert!(bw > 50.0 && bw < 150.0, "Beamwidth: {}", bw);
    }
}
