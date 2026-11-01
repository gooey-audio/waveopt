//! Rigid-walled rectangular cavity modes and their coupling to the wall
//! FE basis and to the radiators (port of `vibroacoustics.cavity` and
//! `coupled_response`), for an interior box at `inner_min` of size `dims`.

use faer::linalg::solvers::Solve;
use faer::{c64, Mat};
use num_complex::Complex64;

use crate::assembly::Assembly;
use crate::element::shape;
use crate::panel::{Hole, TAG_DRIVER};
use horn_lem::{C, RHO};

pub type Mode = [usize; 3];

pub fn acoustic_basis(p: [f64; 3], inner_min: [f64; 3], dims: [f64; 3], indices: &[Mode]) -> Vec<f64> {
    let xyz = [(p[0] - inner_min[0]) / dims[0], (p[1] - inner_min[1]) / dims[1], (p[2] - inner_min[2]) / dims[2]];
    indices
        .iter()
        .map(|idx| {
            (0..3)
                .map(|k| if idx[k] == 0 { 1.0 } else { 2f64.sqrt() * (std::f64::consts::PI * xyz[k] * idx[k] as f64).cos() })
                .product()
        })
        .collect()
}

pub struct Cavity {
    pub indices: Vec<Mode>,
    /// Angular frequencies of the cavity modes.
    pub omega: Vec<f64>,
    /// Pressure-mode × structural-DOF coupling (row-major n_ac × ndof).
    pub coupling: Vec<Vec<f64>>,
    /// Source distributions: columns cone, port, leak, then extra cavity sources.
    pub sources: Vec<Vec<f64>>,
}

fn hole_points(h: &Hole) -> Vec<[f64; 2]> {
    let mut xy = Vec::new();
    if h.round {
        for r in 0..8 {
            let radius = ((r as f64 + 0.5) / 8.0).sqrt();
            for a in 0..24 {
                let angle = 2.0 * std::f64::consts::PI * (a as f64 + 0.5) / 24.0;
                xy.push([h.cx + h.rx * radius * angle.cos(), h.cy + h.ry * radius * angle.sin()]);
            }
        }
    } else {
        for i in 0..10 {
            for j in 0..10 {
                let x = -0.9 + 1.8 * i as f64 / 9.0;
                let y = -0.9 + 1.8 * j as f64 / 9.0;
                xy.push([h.cx + h.rx * x, h.cy + h.ry * y]);
            }
        }
    }
    xy
}

/// `extra[i]` = (wall panel, cutout) of an extra cavity source.
pub fn cavity(asm: &Assembly, inner_min: [f64; 3], dims: [f64; 3], order: usize, extra: &[(usize, Hole)]) -> Cavity {
    let mut indices: Vec<Mode> = Vec::new();
    for i in 0..=order {
        for j in 0..=order {
            for k in 0..=order {
                indices.push([i, j, k]);
            }
        }
    }
    let om = |idx: &Mode| C * std::f64::consts::PI * (0..3).map(|k| (idx[k] as f64 / dims[k]).powi(2)).sum::<f64>().sqrt();
    // Stable sort by frequency (numpy argsort kind="stable").
    indices.sort_by(|a, b| om(a).partial_cmp(&om(b)).unwrap());
    let omega: Vec<f64> = indices.iter().map(om).collect();
    let na = indices.len();
    let mut coupling = vec![vec![0.0; asm.ndof]; na];
    let mut sources = vec![vec![0.0; 3 + extra.len()]; na];
    sources[0][2] = 1.0; // leakage is the spatially uniform lumped branch
    let g = 1.0 / 3f64.sqrt();
    for panel in asm.panels.iter().take(asm.walls) {
        let n = panel.n as f64;
        let (ca, cb) = (panel.a / n, panel.b / n);
        for (q, quad) in panel.quads.iter().enumerate() {
            if !panel.active[q] {
                continue;
            }
            for x in [-g, g] {
                for y in [-g, g] {
                    let sh = shape(x, y, ca, cb).0;
                    let mut p = [0.0; 3];
                    for (i, &node) in quad.iter().enumerate() {
                        let xyz = panel.xyz(node);
                        for k in 0..3 {
                            p[k] += sh[i] * xyz[k];
                        }
                    }
                    let psi = acoustic_basis(p, inner_min, dims, &indices);
                    let wgt = panel.a * panel.b / (4.0 * n * n);
                    for (r, ps) in psi.iter().enumerate() {
                        for (i, &node) in quad.iter().enumerate() {
                            coupling[r][panel.offset + 3 * node] += ps * sh[i] * wgt;
                        }
                    }
                }
            }
        }
        // Average cavity modes over the actual circular/rectangular apertures.
        for h in &panel.holes {
            let col = match h.tag {
                TAG_DRIVER => 0,
                crate::panel::TAG_PORT => 1,
                _ => continue,
            };
            let pts = hole_points(h);
            let mut mean = vec![0.0; na];
            for xy in &pts {
                let psi = acoustic_basis(panel.point(xy[0], xy[1]), inner_min, dims, &indices);
                for r in 0..na {
                    mean[r] += psi[r] / pts.len() as f64;
                }
            }
            for r in 0..na {
                sources[r][col] = mean[r];
            }
        }
    }
    for (e, (pi, h)) in extra.iter().enumerate() {
        let panel = &asm.panels[*pi];
        let pts = hole_points(h);
        for xy in &pts {
            let psi = acoustic_basis(panel.point(xy[0], xy[1]), inner_min, dims, &indices);
            for r in 0..na {
                sources[r][3 + e] += psi[r] / pts.len() as f64;
            }
        }
    }
    Cavity { indices, omega, coupling, sources }
}

/// Circuit coefficients at one frequency (see [`crate::circuit`]).
#[derive(Debug, Clone, Copy)]
pub struct Coefficients {
    pub zc: Complex64,
    pub admittance: [Complex64; 3],
    pub free_flow: Complex64,
    pub f0: Complex64,
    pub reaction: Complex64,
}

/// Solve wall modes and cavity coefficients together; Q includes cone/port/leak.
///
/// p = T (A Q + jω B q), Q = Qfree + Y Aᵀ p,
/// Ds q = Bᵀ p + mount (F0 + R Qdriver) + f_extra.
/// Extra cavity sources `q_extra` are prescribed (not reloaded by the box).
#[allow(clippy::too_many_arguments)]
pub fn coupled_response(
    w: f64,
    structural_diagonal: &[Complex64],
    b: &[Vec<f64>],
    mount: &[f64],
    acoustic_omega: &[f64],
    sources: &[Vec<f64>],
    c: &Coefficients,
    loss: f64,
    volume: f64,
    f_extra: &[Complex64],
    q_extra: &[Complex64],
) -> (Vec<Complex64>, Vec<Complex64>, [Complex64; 3]) {
    let nm = structural_diagonal.len();
    let na = acoustic_omega.len();
    let j = Complex64::new(0.0, 1.0);
    let mut transfer: Vec<Complex64> = acoustic_omega
        .iter()
        .map(|&wa| {
            let denom = Complex64::new(wa * wa - w * w, loss * w * wa);
            -j * w * RHO * C * C / (volume * denom)
        })
        .collect();
    transfer[0] = -c.zc;
    let y = c.admittance;
    let q0 = [c.free_flow, Complex64::new(0.0, 0.0), Complex64::new(0.0, 0.0)];
    let size = nm + na;
    let mut lhs = Mat::<c64>::zeros(size, size);
    let mut rhs = Mat::<c64>::zeros(size, 1);
    let cc = |z: Complex64| c64::new(z.re, z.im);
    for r in 0..nm {
        lhs[(r, r)] = cc(structural_diagonal[r]);
        for a in 0..na {
            let dpf = mount[r] * c.reaction * y[0] * sources[a][0];
            lhs[(r, nm + a)] = cc(-b[a][r] - dpf);
        }
        rhs[(r, 0)] = cc(mount[r] * (c.f0 + c.reaction * c.free_flow) + f_extra.get(r).copied().unwrap_or_default());
    }
    for a in 0..na {
        for r in 0..nm {
            lhs[(nm + a, r)] = cc(-transfer[a] * j * w * b[a][r]);
        }
        for a2 in 0..na {
            let mut s = Complex64::new(0.0, 0.0);
            for k in 0..3 {
                s += sources[a][k] * y[k] * sources[a2][k];
            }
            lhs[(nm + a, nm + a2)] = cc(if a == a2 { Complex64::new(1.0, 0.0) } else { Complex64::new(0.0, 0.0) } - transfer[a] * s);
        }
        let mut src: Complex64 = (0..3).map(|k| sources[a][k] * q0[k]).sum();
        for (e, q) in q_extra.iter().enumerate() {
            src += sources[a][3 + e] * q;
        }
        rhs[(nm + a, 0)] = cc(transfer[a] * src);
    }
    let x = lhs.partial_piv_lu().solve(&rhs);
    let q: Vec<Complex64> = (0..nm).map(|r| Complex64::new(x[(r, 0)].re, x[(r, 0)].im)).collect();
    let p: Vec<Complex64> = (0..na).map(|a| Complex64::new(x[(nm + a, 0)].re, x[(nm + a, 0)].im)).collect();
    let mut flow = q0;
    for k in 0..3 {
        let s: Complex64 = (0..na).map(|a| sources[a][k] * p[a]).sum();
        flow[k] += y[k] * s;
    }
    (q, p, flow)
}
