//! Relative angular variation, interference and output are separate
//! diagnostics. A quiet driver or a narrow beam need not imply cancellation.

use super::{field::Field, MixResponse, Spec, Study, C};
use serde::Serialize;
use std::io::Write;

#[derive(Serialize)]
pub struct Ranking {
    pub geometry: usize,
    pub mix: usize,
    pub spread_db: Option<f64>,
    pub worst_drop_db: Option<f64>,
    pub cancellation_db: Option<f64>,
    pub mid_level_db: Option<f64>,
    pub side_mid_db: Option<f64>,
}

struct Response {
    mid: C,
    side: C,
    /// Magnitude if all the driven Mid contributions arrived in phase.
    aligned: f64,
    /// Phase of the right contribution relative to the left.
    phase_deg: Option<f64>,
}

fn response(p: &[C], weights: &[[C; 2]]) -> Response {
    let mut mid = C::default();
    let mut side = C::default();
    let mut aligned = 0.0;
    for (h, [m, s]) in p.iter().zip(weights) {
        mid += h * m;
        side += h * s;
        aligned += (h * m).norm();
    }
    let cross = (p[1] * weights[1][0]) * (p[0] * weights[0][0]).conj();
    let phase_deg = (cross != C::default()).then(|| cross.arg().to_degrees());
    Response {
        mid,
        side,
        aligned,
        phase_deg,
    }
}

/// Positive loss. Limit the display range at 120 dB even for an exact zero.
fn loss(reference: f64, actual: f64) -> f64 {
    -20.0 * (actual / reference).clamp(1e-6, 1.0).log10()
}

pub fn rank(
    spec: &Spec,
    angles: &[f64],
    field: &Field,
    mix: &MixResponse,
    geometry: usize,
    mix_index: usize,
) -> Ranking {
    let (mut m2, mut s2, mut samples) = (0.0, 0.0, 0usize);
    let (mut spread, mut worst, mut cancellation) = (0.0, 0.0_f64, 0.0_f64);
    let mut silent = false;
    for distance in &field.pressure {
        for (arc, weights) in distance.iter().zip(&mix.weights) {
            let mut levels = Vec::new();
            for (p, &angle) in arc.iter().zip(angles) {
                if angle.abs() > spec.sector_deg + 1e-9 {
                    continue;
                }
                let r = response(p, weights);
                m2 += r.mid.norm_sqr();
                s2 += r.side.norm_sqr();
                samples += 1;
                levels.push(r.mid.norm());
                if r.aligned > 0.0 {
                    cancellation = cancellation.max(loss(r.aligned, r.mid.norm()));
                }
            }
            levels.sort_unstable_by(f64::total_cmp);
            let peak = *levels.last().unwrap();
            if peak == 0.0 {
                silent = true;
                continue;
            }
            // Nearest-rank 10th percentile of sampled levels. Each cut
            // counts equally, independent of signal level and distance.
            spread += loss(peak, levels[(levels.len() - 1) / 10]);
            worst = worst.max(loss(peak, levels[0]));
        }
    }
    let cuts = (spec.distances_m.len() * spec.frequencies_hz.len()) as f64;
    Ranking {
        geometry,
        mix: mix_index,
        spread_db: (!silent).then_some(spread / cuts),
        worst_drop_db: (!silent).then_some(worst),
        cancellation_db: (m2 > 0.0).then_some(cancellation),
        mid_level_db: (m2 > 0.0)
            .then(|| 10.0 * (m2 / (samples as f64 * horn_lem::P_REF.powi(2))).log10()),
        side_mid_db: (m2 > 0.0 && s2 > 0.0).then(|| 10.0 * (s2 / m2).log10()),
    }
}

pub fn export_csv(study: &Study, path: &std::path::Path) -> std::io::Result<()> {
    let mut file = std::io::BufWriter::new(std::fs::File::create(path)?);
    writeln!(file, "geometry,mix,distance_m,frequency_hz,angle_deg,mid_re_pa,mid_im_pa,side_re_pa,side_im_pa,independent_rms_pa,mid_right_minus_left_deg,mid_cancellation_db")?;
    for (g, geo) in study.geometries.iter().enumerate() {
        for (m, mix) in study.mixes.iter().enumerate() {
            for (distance, &r) in geo.field.pressure.iter().zip(&study.spec.distances_m) {
                for ((arc, &f), weights) in distance
                    .iter()
                    .zip(&study.spec.frequencies_hz)
                    .zip(&mix.weights)
                {
                    for (p, &a) in arc.iter().zip(&study.angles_deg) {
                        let response = response(p, weights);
                        let Response {
                            mid,
                            side,
                            aligned,
                            phase_deg,
                        } = response;
                        // For uncorrelated unit-RMS L and R, M and S each have variance 1/2.
                        let independent = ((mid.norm_sqr() + side.norm_sqr()) * 0.5).sqrt();
                        let phase = phase_deg.map(|v| v.to_string()).unwrap_or_default();
                        let cancel = if aligned > 0.0 {
                            loss(aligned, mid.norm()).to_string()
                        } else {
                            String::new()
                        };
                        writeln!(
                            file,
                            "{g},{m},{r},{f},{a},{},{},{},{},{independent},{phase},{cancel}",
                            mid.re, mid.im, side.re, side.im
                        )?;
                    }
                }
            }
        }
    }
    file.flush()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::stereo::{field, first_null_deg};

    fn pair() -> Spec {
        let mut spec: Spec =
            toml::from_str(include_str!("../../../../specs/stereo-pair.toml")).unwrap();
        spec.spacings_mm = vec![245.0];
        spec.frequencies_hz = vec![1400.0];
        spec.distances_m = vec![1.0, 100.0];
        spec
    }

    #[test]
    fn geometric_null_depth_depends_on_coherence_and_range() {
        // At 1400 Hz 245 mm = one wavelength, so the first null is at ±30°.
        let spec = pair();
        spec.validate().unwrap();
        assert!(first_null_deg(245.0, 699.0).is_none());
        assert_eq!(first_null_deg(245.0, 700.0), Some(90.0));
        assert!((first_null_deg(245.0, 1400.0).unwrap() - 30.0).abs() < 1e-10);
        let angles = spec.angles();
        let field = field::points(
            &spec,
            &spec.layouts().0[0],
            &field::observers(&spec, &angles),
        );
        let weights = spec.mixes[0].weights(1400.0, 2);
        let sample = |r: usize, a: usize| response(&field.pressure[r][0][a], &weights);
        let axis = sample(1usize, 90usize);
        assert_eq!(axis.side, C::default());
        let near = sample(0, 120);
        assert!((22.0..26.0).contains(&loss(near.aligned, near.mid.norm())));
        for a in [60, 120] {
            let notch = sample(1, a);
            assert!(loss(notch.aligned, notch.mid.norm()) > 60.0);
            assert!(notch.phase_deg.unwrap().abs() > 179.9);
            assert!((notch.side.norm() / axis.mid.norm() - 1.0).abs() < 1e-5);
            let independent = |r: &Response| r.mid.norm_sqr() + r.side.norm_sqr();
            assert!((independent(&notch) / independent(&axis) - 1.0).abs() < 1e-5);
        }
    }

    #[test]
    fn right_delay_steers_towards_positive_angles() {
        let spec = pair();
        let field = field::points(
            &spec,
            &spec.layouts().0[0],
            &field::observers(&spec, &spec.angles()),
        );
        let weights = spec.mixes[1].weights(1400.0, 2);
        let relative_phase = |a: usize| {
            response(&field.pressure[1][0][a], &weights)
                .phase_deg
                .unwrap()
        };
        // Δphase = 360° (sin θ - f·delay) for one wavelength spacing.
        assert!((relative_phase(90) + 75.6).abs() < 1e-6);
        assert!(relative_phase(102).abs() < 1.0);
        assert!(relative_phase(78).abs() > 140.0);
    }

    #[test]
    fn side_only_cannot_win_mid_coverage_by_being_silent() {
        let mut spec = pair();
        for route in &mut spec.mixes[0].routes {
            route.mid = 0.0;
        }
        let angles = spec.angles();
        let field = field::points(
            &spec,
            &spec.layouts().0[0],
            &field::observers(&spec, &angles),
        );
        let mix = MixResponse {
            name: "Side only".into(),
            weights: vec![spec.mixes[0].weights(1400.0, 2)],
        };
        let r = rank(&spec, &angles, &field, &mix, 0, 0);
        assert!(r.mid_level_db.is_none() && r.spread_db.is_none() && r.side_mid_db.is_none());
    }
}
