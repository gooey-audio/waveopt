//! Rectangular MITC4 Mindlin plate element with consistent mass (SI).
//!
//! Each node carries the transverse displacement `w` and the two slopes
//! (`θu = ∂w/∂u`, `θv = ∂w/∂v` in the Kirchhoff limit). Bending uses 2×2
//! Gauss quadrature; the transverse shear strains are tied at the edge
//! midpoints to avoid locking. Port of `plate_fem.element`.

pub type Mat12 = [[f64; 12]; 12];

/// Plate section: bending stiffness `D` (N·m, Voigt [κu, κv, 2κuv]),
/// transverse shear stiffness per axis (N/m) and mass per area / rotary inertia.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Section {
    pub d: [[f64; 3]; 3],
    pub shear: [f64; 2],
    pub thickness: f64,
    pub density: f64,
    pub loss_factor: f64,
}

impl Section {
    pub fn isotropic(t: f64, young: f64, poisson: f64, density: f64, loss_factor: f64) -> Self {
        let c = young * t.powi(3) / (12.0 * (1.0 - poisson * poisson));
        let g = young / (2.0 * (1.0 + poisson));
        Self {
            d: [[c, poisson * c, 0.0], [poisson * c, c, 0.0], [0.0, 0.0, c * (1.0 - poisson) / 2.0]],
            shear: [5.0 / 6.0 * g * t; 2],
            thickness: t,
            density,
            loss_factor,
        }
    }

    /// Orthotropic plate with `e1` along the panel `u` axis (swap for 90° grain).
    #[allow(clippy::too_many_arguments)]
    pub fn orthotropic(t: f64, e1: f64, e2: f64, nu12: f64, g12: f64, g13: f64, g23: f64, density: f64, loss_factor: f64, grain_90: bool) -> Self {
        let nu21 = nu12 * e2 / e1;
        let den = 1.0 - nu12 * nu21;
        let k = t.powi(3) / 12.0 / den;
        let (d11, d22) = (k * e1, k * e2);
        let d12 = k * nu12 * e2;
        let d33 = k * g12 * den;
        let (s1, s2) = (5.0 / 6.0 * g13 * t, 5.0 / 6.0 * g23 * t);
        let (d, shear) = if grain_90 {
            ([[d22, d12, 0.0], [d12, d11, 0.0], [0.0, 0.0, d33]], [s2, s1])
        } else {
            ([[d11, d12, 0.0], [d12, d22, 0.0], [0.0, 0.0, d33]], [s1, s2])
        };
        Self { d, shear, thickness: t, density, loss_factor }
    }
}

const SIGNS: [[f64; 2]; 4] = [[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]];

/// Bilinear shape functions and their physical derivatives on an `a × b` cell.
pub fn shape(x: f64, y: f64, a: f64, b: f64) -> ([f64; 4], [f64; 4], [f64; 4]) {
    let mut n = [0.0; 4];
    let mut dx = [0.0; 4];
    let mut dy = [0.0; 4];
    for (i, [sx, sy]) in SIGNS.iter().enumerate() {
        n[i] = (1.0 + sx * x) * (1.0 + sy * y) / 4.0;
        dx[i] = sx * (1.0 + sy * y) / (2.0 * a);
        dy[i] = sy * (1.0 + sx * x) / (2.0 * b);
    }
    (n, dx, dy)
}

fn shear_row(x: f64, y: f64, a: f64, b: f64, axis: usize) -> [f64; 12] {
    let (n, dx, dy) = shape(x, y, a, b);
    let mut row = [0.0; 12];
    for i in 0..4 {
        row[3 * i] = if axis == 0 { dx[i] } else { dy[i] };
        row[3 * i + 1 + axis] = -n[i];
    }
    row
}

/// 12×12 stiffness, mass and unit-pressure nodal force for an `a × b` element.
pub fn element(a: f64, b: f64, s: &Section) -> (Mat12, Mat12, [f64; 12]) {
    let mut k = [[0.0; 12]; 12];
    let mut m = [[0.0; 12]; 12];
    let mut force = [0.0; 12];
    let g = 1.0 / 3f64.sqrt();
    let t = s.thickness;
    let inertia = [s.density * t, s.density * t.powi(3) / 12.0, s.density * t.powi(3) / 12.0];
    let weight = a * b / 4.0;
    for x in [-g, g] {
        for y in [-g, g] {
            let (n, dx, dy) = shape(x, y, a, b);
            let mut bend = [[0.0; 12]; 3];
            for i in 0..4 {
                bend[0][3 * i + 1] = dx[i];
                bend[1][3 * i + 2] = dy[i];
                bend[2][3 * i + 1] = dy[i];
                bend[2][3 * i + 2] = dx[i];
            }
            let mut bs = [[0.0; 12]; 2];
            let (r0, r1) = (shear_row(0.0, -1.0, a, b, 0), shear_row(0.0, 1.0, a, b, 0));
            let (r2, r3) = (shear_row(-1.0, 0.0, a, b, 1), shear_row(1.0, 0.0, a, b, 1));
            for j in 0..12 {
                bs[0][j] = (1.0 - y) / 2.0 * r0[j] + (1.0 + y) / 2.0 * r1[j];
                bs[1][j] = (1.0 - x) / 2.0 * r2[j] + (1.0 + x) / 2.0 * r3[j];
            }
            // D · bend
            let mut db = [[0.0; 12]; 3];
            for r in 0..3 {
                for j in 0..12 {
                    db[r][j] = (0..3).map(|c| s.d[r][c] * bend[c][j]).sum();
                }
            }
            for i in 0..12 {
                for j in 0..12 {
                    let mut v = 0.0;
                    for r in 0..3 {
                        v += bend[r][i] * db[r][j];
                    }
                    v += s.shear[0] * bs[0][i] * bs[0][j] + s.shear[1] * bs[1][i] * bs[1][j];
                    k[i][j] += v * weight;
                }
            }
            for (off, rho) in inertia.iter().enumerate() {
                for p in 0..4 {
                    for q in 0..4 {
                        m[3 * p + off][3 * q + off] += n[p] * n[q] * rho * weight;
                    }
                }
            }
            for p in 0..4 {
                force[3 * p] += n[p] * weight;
            }
        }
    }
    (k, m, force)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn quad(v: &[f64; 12], a: &Mat12, w: &[f64; 12]) -> f64 {
        (0..12).map(|i| (0..12).map(|j| v[i] * a[i][j] * w[j]).sum::<f64>()).sum()
    }

    #[test]
    fn element_energy_mass_and_pressure() {
        let s = Section::isotropic(0.01, 3e9, 0.3, 750.0, 0.04);
        let (k, m, f) = element(0.1, 0.2, &s);
        for i in 0..12 {
            for j in 0..12 {
                assert!((k[i][j] - k[j][i]).abs() < 1e-8);
                assert!((m[i][j] - m[j][i]).abs() < 1e-15);
            }
        }
        let mut rigid = [0.0; 12];
        for i in 0..4 {
            rigid[3 * i] = 1.0;
        }
        assert!(quad(&rigid, &k, &rigid).abs() < 1e-7);
        assert!((quad(&rigid, &m, &rigid) - 0.1 * 0.2 * 0.01 * 750.0).abs() < 1e-12);
        let fr: f64 = (0..12).map(|i| rigid[i] * f[i]).sum();
        assert!((fr - 0.02).abs() < 1e-14);
    }

    #[test]
    fn orthotropic_reduces_to_isotropic() {
        let (e, nu) = (3e9, 0.3);
        let g = e / (2.0 * (1.0 + nu));
        let iso = Section::isotropic(0.018, e, nu, 750.0, 0.04);
        let ort = Section::orthotropic(0.018, e, e, nu, g, g, g, 750.0, 0.04, false);
        for r in 0..3 {
            for c in 0..3 {
                assert!((iso.d[r][c] - ort.d[r][c]).abs() <= 1e-9 * iso.d[0][0]);
            }
        }
        assert!((iso.shear[0] - ort.shear[0]).abs() < 1e-6);
    }
}
