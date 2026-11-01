//! Lowest modes of `K φ = λ M φ` (K, M symmetric positive definite).
//!
//! Shift-invert (σ = 0) band Lanczos with full M-reorthogonalisation: the
//! operator `K⁻¹M` is applied with a sparse Cholesky factor of K (faer),
//! starting from a block of pseudo-random vectors so that repeated
//! eigenvalues (mirror-symmetric walls, square panels) are all found — a
//! single start vector only ever sees one vector of each eigenspace. The
//! Krylov space grows until every requested Ritz pair has converged.
//! Small problems use a dense generalised eigensolver instead.

use faer::linalg::solvers::Solve;
use faer::sparse::{SparseColMat, Triplet};
use faer::{Mat, MatMut, Par, Side};

use crate::assembly::Csr;

/// Below this many free DOFs the dense solver is used.
pub const DENSE_LIMIT: usize = 400;
const BLOCK: usize = 8;
const TOL: f64 = 1e-10;
/// Eigenvalues this close (relative) belong to one cluster.
pub const CLUSTER: f64 = 1e-6;

#[derive(Debug, Clone, serde::Serialize)]
pub struct EigenInfo {
    /// "lanczos" or "dense".
    pub method: &'static str,
    pub requested: usize,
    pub converged: usize,
    /// Krylov dimension used (0 for dense).
    pub krylov: usize,
    /// Largest relative residual ‖Kφ − λMφ‖ / ‖Kφ‖ of the returned modes.
    pub max_residual: f64,
}

pub struct Modes {
    /// Eigenvalues λ = ω², ascending.
    pub values: Vec<f64>,
    /// Column-major `n × values.len()`, M-orthonormal.
    pub vectors: Vec<f64>,
    pub info: EigenInfo,
}

const MECHANISM: &str = "structural mesh has an unconstrained mechanism";

struct Rng(u64);

impl Rng {
    fn next(&mut self) -> f64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as f64 / (1u64 << 53) as f64 - 0.5
    }
}

fn dotv(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

/// Make the largest-magnitude component of each vector positive.
fn normalise_signs(vectors: &mut [f64], n: usize) {
    for col in vectors.chunks_mut(n) {
        let big = col.iter().copied().fold(0.0f64, |a, b| if b.abs() > a.abs() { b } else { a });
        if big < 0.0 {
            col.iter_mut().for_each(|x| *x = -*x);
        }
    }
}

fn residual(k: &Csr, m: &Csr, x: &[f64], lambda: f64) -> f64 {
    let mut kx = vec![0.0; k.n];
    let mut mx = vec![0.0; k.n];
    k.mul(x, &mut kx);
    m.mul(x, &mut mx);
    let r: f64 = kx.iter().zip(&mx).map(|(a, b)| (a - lambda * b).powi(2)).sum::<f64>().sqrt();
    r / dotv(&kx, &kx).sqrt().max(1e-300)
}

/// The `count` lowest modes (capped at `n - 2` like scipy's eigsh), plus
/// the rest of a repeated eigenvalue cut by the truncation: a modal sum
/// holding only part of a degenerate pair depends on which vectors of the
/// eigenspace the solver happened to return.
pub fn lowest_modes(k: &Csr, m: &Csr, count: usize) -> Result<Modes, String> {
    let n = k.n;
    if n < 3 {
        return Err(MECHANISM.into());
    }
    let count = count.min(n - 2);
    let want = (count + BLOCK).min(n - 2);
    let mut out = if n < DENSE_LIMIT { dense(k, m, want)? } else { lanczos(k, m, want)? };
    let mut keep = count.min(out.values.len());
    while keep > 0 && keep < out.values.len() && out.values[keep] - out.values[keep - 1] <= CLUSTER * out.values[keep] {
        keep += 1;
    }
    out.values.truncate(keep);
    out.vectors.truncate(keep * n);
    out.info.requested = count;
    out.info.converged = out.info.converged.min(keep);
    normalise_signs(&mut out.vectors, n);
    out.info.max_residual = (0..out.values.len()).map(|j| residual(k, m, &out.vectors[j * n..(j + 1) * n], out.values[j])).fold(0.0, f64::max);
    Ok(out)
}

/// Dense reference: M = LLᵀ, eig(L⁻¹ K L⁻ᵀ).
pub fn dense(k: &Csr, m: &Csr, count: usize) -> Result<Modes, String> {
    use faer::linalg::triangular_solve::{solve_lower_triangular_in_place, solve_upper_triangular_in_place};
    let n = k.n;
    let kd = k.to_dense();
    let md = m.to_dense();
    let km = Mat::from_fn(n, n, |i, j| kd[j * n + i]);
    let mm = Mat::from_fn(n, n, |i, j| md[j * n + i]);
    let llt = mm.llt(Side::Lower).map_err(|_| "structural mass matrix is not positive definite".to_string())?;
    let l = llt.L();
    // X = L⁻¹ K; C = L⁻¹ Xᵀ (K symmetric).
    let mut x = km.clone();
    solve_lower_triangular_in_place(l, x.as_mut(), Par::Seq);
    let mut c = x.transpose().to_owned();
    solve_lower_triangular_in_place(l, c.as_mut(), Par::Seq);
    let c = Mat::from_fn(n, n, |i, j| 0.5 * (c[(i, j)] + c[(j, i)]));
    let evd = c.self_adjoint_eigen(Side::Lower).map_err(|_| "dense eigensolver failed".to_string())?;
    let s = evd.S().column_vector();
    let mut y = evd.U().subcols(0, count).to_owned();
    solve_upper_triangular_in_place(l.transpose(), y.as_mut(), Par::Seq);
    let values: Vec<f64> = (0..count).map(|j| s[j]).collect();
    if values.iter().any(|&v| v <= 0.0) {
        return Err(MECHANISM.into());
    }
    let mut vectors = Vec::with_capacity(n * count);
    for j in 0..count {
        for i in 0..n {
            vectors.push(y[(i, j)]);
        }
    }
    Ok(Modes { values, vectors, info: EigenInfo { method: "dense", requested: count, converged: count, krylov: 0, max_residual: 0.0 } })
}

pub struct Factor {
    llt: faer::sparse::linalg::solvers::Llt<usize, f64>,
}

impl Factor {
    pub fn new(k: &Csr) -> Result<Factor, String> {
        let mut t = Vec::with_capacity(k.val.len());
        for r in 0..k.n {
            for p in k.ptr[r]..k.ptr[r + 1] {
                // Rows of a symmetric CSR are its columns; keep the lower half.
                if k.idx[p] <= r {
                    t.push(Triplet::new(r, k.idx[p], k.val[p]));
                }
            }
        }
        let a = SparseColMat::<usize, f64>::try_new_from_triplets(k.n, k.n, &t).map_err(|e| format!("sparse stiffness: {e:?}"))?;
        let llt = a.sp_cholesky(Side::Lower).map_err(|_| MECHANISM.to_string())?;
        Ok(Factor { llt })
    }

    pub fn solve(&self, x: &mut [f64]) {
        let n = x.len();
        self.llt.solve_in_place(MatMut::from_column_major_slice_mut(x, n, 1));
    }
}

pub fn lanczos(k: &Csr, m: &Csr, count: usize) -> Result<Modes, String> {
    let n = k.n;
    let factor = Factor::new(k)?;
    let bs = BLOCK.min(n);
    let round = |x: usize| x.div_ceil(bs) * bs;
    let first_check = round(2 * count + 20).min(n);
    let max_dim = round(4 * count + 80).max(first_check).min(n);
    let mut rng = Rng(0x9E37_79B9_7F4A_7C15);
    // Basis V, M·V and the band-Arnoldi coefficients H (column j: OP v_j).
    let mut v: Vec<Vec<f64>> = Vec::with_capacity(max_dim + bs);
    let mut mv: Vec<Vec<f64>> = Vec::with_capacity(max_dim + bs);
    let mut h: Vec<Vec<f64>> = Vec::with_capacity(max_dim);
    let mut scratch = vec![0.0; n];

    // Orthogonalise `w` against the basis (two classical Gram–Schmidt
    // passes in the M inner product), returning the coefficients and the
    // M-norm of what is left.
    let orth = |w: &mut Vec<f64>, v: &[Vec<f64>], mv: &[Vec<f64>], scratch: &mut Vec<f64>| -> (Vec<f64>, f64) {
        let mut coef = vec![0.0; v.len()];
        for _ in 0..2 {
            for (i, mvi) in mv.iter().enumerate() {
                let c = dotv(mvi, w);
                coef[i] += c;
                for (wk, vk) in w.iter_mut().zip(&v[i]) {
                    *wk -= c * vk;
                }
            }
        }
        m.mul(w, scratch);
        (coef, dotv(w, scratch).max(0.0).sqrt())
    };
    let push = |w: Vec<f64>, norm: f64, v: &mut Vec<Vec<f64>>, mv: &mut Vec<Vec<f64>>| {
        let w: Vec<f64> = w.into_iter().map(|x| x / norm).collect();
        let mut mw = vec![0.0; n];
        m.mul(&w, &mut mw);
        v.push(w);
        mv.push(mw);
    };
    let random_direction = |rng: &mut Rng, v: &[Vec<f64>], mv: &[Vec<f64>], scratch: &mut Vec<f64>| -> Result<(Vec<f64>, f64), String> {
        for _ in 0..8 {
            let mut w: Vec<f64> = (0..n).map(|_| rng.next()).collect();
            m.mul(&w, scratch);
            let before = dotv(&w, scratch).sqrt();
            let (_, norm) = orth(&mut w, v, mv, scratch);
            if norm > 1e-6 * before {
                return Ok((w, norm));
            }
        }
        Err("eigensolver could not extend the Krylov basis".into())
    };
    for _ in 0..bs {
        let (w, norm) = random_direction(&mut rng, &v, &mv, &mut scratch)?;
        push(w, norm, &mut v, &mut mv);
    }

    let mut j = 0;
    loop {
        // OP v_j = K⁻¹ M v_j, orthogonalised against everything so far.
        let mut w = mv[j].clone();
        factor.solve(&mut w);
        let size = dotv(&w, &mv[j]).abs().sqrt();
        let (mut coef, norm) = orth(&mut w, &v, &mv, &mut scratch);
        if v.len() < n {
            if norm > 1e-10 * size.max(1e-300) {
                coef.push(norm);
                push(w, norm, &mut v, &mut mv);
            } else {
                // Invariant subspace: continue with a fresh direction.
                coef.push(0.0);
                let (w, norm) = random_direction(&mut rng, &v, &mv, &mut scratch)?;
                push(w, norm, &mut v, &mut mv);
            }
        }
        h.push(coef);
        j += 1;
        let dim = j;
        let full = dim >= n;
        if dim < first_check && !full {
            continue;
        }
        if dim % bs != 0 && !full && dim < max_dim {
            continue;
        }
        // Rayleigh–Ritz on the leading dim × dim block.
        let t = Mat::from_fn(dim, dim, |r, c| 0.5 * (h[c].get(r).copied().unwrap_or(0.0) + h[r].get(c).copied().unwrap_or(0.0)));
        let evd = t.self_adjoint_eigen(Side::Lower).map_err(|_| "Lanczos tridiagonal eigensolver failed".to_string())?;
        let s = evd.S().column_vector();
        let u = evd.U();
        // Largest θ ↔ smallest λ; faer sorts ascending.
        let wanted: Vec<usize> = (0..dim).rev().take(count).collect();
        let mut converged = 0;
        for &q in &wanted {
            let theta = s[q];
            // ‖OP x − θx‖_M = ‖H[dim.., 0..dim] s‖.
            let mut r2 = 0.0;
            for row in dim..v.len().min(dim + bs) {
                let mut acc = 0.0;
                for (c, col) in h.iter().enumerate().take(dim) {
                    acc += col.get(row).copied().unwrap_or(0.0) * u[(c, q)];
                }
                r2 += acc * acc;
            }
            if theta > 0.0 && r2.sqrt() <= TOL * theta {
                converged += 1;
            } else {
                break;
            }
        }
        if converged == count || dim >= max_dim || full {
            if s[wanted[0]] <= 0.0 {
                return Err(MECHANISM.into());
            }
            // Report only converged modes (contiguous from the lowest).
            let keep = converged;
            if keep == 0 {
                return Err("structural eigensolver did not converge; reduce the mesh divisions or mode count".into());
            }
            let mut values = Vec::with_capacity(keep);
            let mut vectors = vec![0.0; n * keep];
            for (col, &q) in wanted.iter().take(keep).enumerate() {
                values.push(1.0 / s[q]);
                let x = &mut vectors[col * n..(col + 1) * n];
                for (c, vc) in v.iter().enumerate().take(dim) {
                    let coef = u[(c, q)];
                    for (xi, vi) in x.iter_mut().zip(vc) {
                        *xi += coef * vi;
                    }
                }
            }
            return Ok(Modes { values, vectors, info: EigenInfo { method: "lanczos", requested: count, converged, krylov: dim, max_residual: 0.0 } });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::assembly::Triplets;

    /// A 1-D chain with doubled (mirror) copies: every eigenvalue repeats.
    fn twin_chain(len: usize) -> (Csr, Csr) {
        let mut k = Triplets::default();
        let mut m = Triplets::default();
        for copy in 0..2 {
            let o = copy * len;
            for i in 0..len {
                k.push(o + i, o + i, 2.0, 0);
                m.push(o + i, o + i, 1.0 + 0.1 * (i % 3) as f64, 0);
                if i + 1 < len {
                    k.push(o + i, o + i + 1, -1.0, 0);
                    k.push(o + i + 1, o + i, -1.0, 0);
                }
            }
        }
        let n = 2 * len;
        let map: Vec<Option<usize>> = (0..n).map(Some).collect();
        (Csr::from_triplets(&k, n, &map, |_| true), Csr::from_triplets(&m, n, &map, |_| true))
    }

    #[test]
    fn lanczos_matches_dense_with_repeated_eigenvalues() {
        let (k, m) = twin_chain(300);
        let a = lanczos(&k, &m, 20).unwrap();
        let b = dense(&k, &m, 20).unwrap();
        assert_eq!(a.info.converged, 20);
        for (x, y) in a.values.iter().zip(&b.values) {
            assert!((x / y - 1.0).abs() < 1e-9, "{x} vs {y}");
        }
        // Pairs really are pairs.
        assert!((a.values[0] / a.values[1] - 1.0).abs() < 1e-9);
        // M-orthonormal.
        let n = k.n;
        for i in 0..20 {
            for j in 0..20 {
                let g = m.quad(&a.vectors[i * n..(i + 1) * n], &a.vectors[j * n..(j + 1) * n]);
                assert!((g - if i == j { 1.0 } else { 0.0 }).abs() < 1e-8);
            }
        }
    }
}
