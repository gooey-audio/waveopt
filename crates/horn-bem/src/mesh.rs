//! Mesh validation and per-element geometry.
// `!(x > 0.0)` is used deliberately so that NaN is rejected as well.
#![allow(clippy::neg_cmp_op_on_partial_ord)]

use crate::geom::*;
use crate::quadrature::{tri_rule_3, tri_rule_7};
use crate::types::{BemError, BemMesh, Symmetry};
use std::collections::HashMap;

/// Frequency-independent data of one flat triangular element.
#[derive(Clone, Debug)]
pub(crate) struct Element {
    pub v: [[f64; 3]; 3],
    pub c: [f64; 3],
    pub n: [f64; 3],
    pub area: f64,
    /// Diameter (longest edge).
    pub h: f64,
    /// 3-point rule: (position, weight·area).
    pub q3: [([f64; 3], f64); 3],
    /// 7-point rule: (position, weight·area).
    pub q7: [([f64; 3], f64); 7],
}

impl Element {
    pub fn new(v: [[f64; 3]; 3]) -> Self {
        let cr = cross(sub(v[1], v[0]), sub(v[2], v[0]));
        let a2 = norm(cr);
        let n = scale(cr, 1.0 / a2);
        let area = 0.5 * a2;
        let c = tri_centroid(&v);
        let h = tri_diameter(&v);
        let r3 = tri_rule_3();
        let r7 = tri_rule_7();
        let mut q3 = [([0.0; 3], 0.0); 3];
        for (k, q) in q3.iter_mut().enumerate() {
            *q = (bary_point(&v, r3.bary[k]), r3.w[k] * area);
        }
        let mut q7 = [([0.0; 3], 0.0); 7];
        for (k, q) in q7.iter_mut().enumerate() {
            *q = (bary_point(&v, r7.bary[k]), r7.w[k] * area);
        }
        Self {
            v,
            c,
            n,
            area,
            h,
            q3,
            q7,
        }
    }
}

/// Validate (and snap) a mesh for the given symmetry. Returns the cleaned mesh.
pub(crate) fn validate_mesh(
    mesh: &BemMesh,
    symmetry: Symmetry,
    snap_tolerance: f64,
    allow_open_edges: bool,
) -> Result<BemMesh, BemError> {
    let nt = mesh.triangles.len();
    let nv = mesh.vertices.len();
    if nt == 0 {
        return Err(BemError::EmptyMesh);
    }
    if mesh.tags.len() != nt {
        return Err(BemError::TagCountMismatch {
            tags: mesh.tags.len(),
            triangles: nt,
        });
    }
    for (i, v) in mesh.vertices.iter().enumerate() {
        if !v.iter().all(|c| c.is_finite()) {
            return Err(BemError::NonFiniteVertex { index: i });
        }
    }
    for (t, tri) in mesh.triangles.iter().enumerate() {
        for &vi in tri {
            if vi as usize >= nv {
                return Err(BemError::VertexIndexOutOfRange {
                    tri: t,
                    vertex: vi,
                    num_vertices: nv,
                });
            }
        }
    }

    // Bounding box diagonal.
    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for &tri in &mesh.triangles {
        for &vi in &tri {
            let p = mesh.vertices[vi as usize];
            for d in 0..3 {
                lo[d] = lo[d].min(p[d]);
                hi[d] = hi[d].max(p[d]);
            }
        }
    }
    let diag = norm(sub(hi, lo));
    if !(diag > 0.0) {
        return Err(BemError::InvalidInput("mesh has zero extent".into()));
    }

    // Snap to symmetry planes and check sides.
    let mut out = mesh.clone();
    let tol = snap_tolerance * diag;
    let planes: &[(usize, &'static str)] = match symmetry {
        Symmetry::Off => &[],
        Symmetry::X => &[(0, "x = 0")],
        Symmetry::XY => &[(0, "x = 0"), (1, "y = 0")],
    };
    let mut used = vec![false; nv];
    for tri in &mesh.triangles {
        for &vi in tri {
            used[vi as usize] = true;
        }
    }
    for (i, v) in out.vertices.iter_mut().enumerate() {
        if !used[i] {
            continue;
        }
        for &(d, name) in planes {
            if v[d].abs() <= tol {
                v[d] = 0.0;
            } else if v[d] < 0.0 {
                return Err(BemError::WrongSideOfSymmetryPlane {
                    index: i,
                    position: mesh.vertices[i],
                    plane: name,
                });
            }
        }
    }

    // Degenerate triangles and triangles lying in a symmetry plane.
    let area_tol = 1e-14 * diag * diag;
    for (t, tri) in out.triangles.iter().enumerate() {
        let [a, b, c] = tri.map(|i| out.vertices[i as usize]);
        let area = 0.5 * norm(cross(sub(b, a), sub(c, a)));
        if tri[0] == tri[1] || tri[1] == tri[2] || tri[0] == tri[2] || !(area > area_tol) {
            return Err(BemError::DegenerateTriangle { tri: t, area });
        }
        for &(d, name) in planes {
            if a[d] == 0.0 && b[d] == 0.0 && c[d] == 0.0 {
                return Err(BemError::TriangleInSymmetryPlane {
                    tri: t,
                    plane: name,
                });
            }
        }
    }

    // Edge topology: manifoldness, orientation consistency, closedness.
    let mut undirected: HashMap<(u32, u32), usize> = HashMap::with_capacity(3 * nt / 2 + 1);
    for tri in &out.triangles {
        for e in 0..3 {
            let (a, b) = (tri[e], tri[(e + 1) % 3]);
            *undirected.entry((a.min(b), a.max(b))).or_insert(0) += 1;
        }
    }
    for (&(a, b), &count) in &undirected {
        if count > 2 {
            return Err(BemError::NonManifoldEdge { a, b, count });
        }
    }
    let mut directed: HashMap<(u32, u32), usize> = HashMap::with_capacity(3 * nt);
    for (t, tri) in out.triangles.iter().enumerate() {
        for e in 0..3 {
            let (a, b) = (tri[e], tri[(e + 1) % 3]);
            if let Some(&t0) = directed.get(&(a, b)) {
                return Err(BemError::InconsistentOrientation {
                    a,
                    b,
                    tri: t0.min(t),
                });
            }
            directed.insert((a, b), t);
        }
    }
    for (&(a, b), &t) in &directed {
        if directed.contains_key(&(b, a)) {
            continue;
        }
        let pa = out.vertices[a as usize];
        let pb = out.vertices[b as usize];
        let on_plane = planes.iter().any(|&(d, _)| pa[d] == 0.0 && pb[d] == 0.0);
        if !on_plane && !allow_open_edges {
            return Err(BemError::OpenEdge { a, b, tri: t });
        }
    }

    // Signed volume using only x n_x (valid with open cuts on x=0 and y=0).
    let mut vol = 0.0;
    for tri in &out.triangles {
        let [a, b, c] = tri.map(|i| out.vertices[i as usize]);
        let cr = cross(sub(b, a), sub(c, a)); // = 2 A n
        let xc = (a[0] + b[0] + c[0]) / 3.0;
        vol += 0.5 * cr[0] * xc;
    }
    if !(vol > 0.0) {
        return Err(BemError::InvertedOrientation { volume: vol });
    }
    Ok(out)
}
