//! Mesh generators and analytic reference solutions used by the validation
//! tests and benchmarks. Public so that downstream crates can reuse them.
//!
//! All analytic solutions use the crate convention `exp(+iωt)`.

use crate::geom::*;
use crate::types::{BemMesh, Symmetry};
use num_complex::Complex64 as C;
use std::collections::HashMap;

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum Key {
    Corner(usize),
    Edge(usize, usize, usize), // (lo, hi, index from lo)
    Face(usize, usize, usize),
}

/// Subdivide every face of a polyhedron inscribed in the unit sphere into
/// `n²` triangles, project onto a sphere of `radius`, and orient outward.
#[allow(clippy::needless_range_loop)]
fn geodesic(base_v: &[V3], base_f: &[[usize; 3]], radius: f64, n: usize, tag: u32) -> BemMesh {
    assert!(n >= 1);
    let mut index: HashMap<Key, u32> = HashMap::new();
    let mut vertices: Vec<V3> = Vec::new();
    let mut triangles = Vec::new();
    let mut vid = |key: Key, pos: V3, vertices: &mut Vec<V3>| -> u32 {
        *index.entry(key).or_insert_with(|| {
            let mut p = scale(pos, radius / norm(pos));
            for c in p.iter_mut() {
                if c.abs() < 1e-15 * radius {
                    *c = 0.0;
                }
            }
            vertices.push(p);
            (vertices.len() - 1) as u32
        })
    };
    for (fi, f) in base_f.iter().enumerate() {
        let [a, b, c] = *f;
        // Grid point (i, j): A + (B-A) i/n + (C-A) j/n, i + j <= n.
        let mut grid = vec![vec![0u32; n + 1]; n + 1];
        for i in 0..=n {
            for j in 0..=(n - i) {
                let l = n - i - j;
                // Weights: A l/n, B i/n, C j/n.
                let (key, pos) = if i == n {
                    (Key::Corner(b), base_v[b])
                } else if j == n {
                    (Key::Corner(c), base_v[c])
                } else if l == n {
                    (Key::Corner(a), base_v[a])
                } else if j == 0 {
                    edge_point(base_v, a, b, i, n)
                } else if i == 0 {
                    edge_point(base_v, a, c, j, n)
                } else if l == 0 {
                    edge_point(base_v, b, c, j, n)
                } else {
                    let p = add(
                        add(scale(base_v[a], l as f64), scale(base_v[b], i as f64)),
                        scale(base_v[c], j as f64),
                    );
                    (Key::Face(fi, i, j), scale(p, 1.0 / n as f64))
                };
                grid[i][j] = vid(key, pos, &mut vertices);
            }
        }
        for i in 0..n {
            for j in 0..(n - i) {
                triangles.push([grid[i][j], grid[i + 1][j], grid[i][j + 1]]);
                if i + j + 1 < n {
                    triangles.push([grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]);
                }
            }
        }
    }
    // Orient outward (convex body centred at the origin).
    for t in triangles.iter_mut() {
        let [p, q, r] = t.map(|i| vertices[i as usize]);
        let nrm = cross(sub(q, p), sub(r, p));
        if dot(nrm, tri_centroid(&[p, q, r])) < 0.0 {
            t.swap(1, 2);
        }
    }
    let nt = triangles.len();
    BemMesh {
        vertices,
        triangles,
        tags: vec![tag; nt],
    }
}

/// Point `t/n` along the base edge (u, v), computed canonically from the
/// lower index so that neighbouring faces produce bit-identical vertices.
fn edge_point(base_v: &[V3], u: usize, v: usize, t: usize, n: usize) -> (Key, V3) {
    let (lo, hi, tt) = if u < v { (u, v, t) } else { (v, u, n - t) };
    let s = tt as f64 / n as f64;
    let p = add(scale(base_v[lo], 1.0 - s), scale(base_v[hi], s));
    (Key::Edge(lo, hi, tt), p)
}

/// Geodesic icosphere with `20 n²` triangles (all tagged `tag`).
pub fn icosphere(radius: f64, n: usize, tag: u32) -> BemMesh {
    let p = (1.0 + 5f64.sqrt()) / 2.0;
    let v: Vec<V3> = [
        [-1.0, p, 0.0],
        [1.0, p, 0.0],
        [-1.0, -p, 0.0],
        [1.0, -p, 0.0],
        [0.0, -1.0, p],
        [0.0, 1.0, p],
        [0.0, -1.0, -p],
        [0.0, 1.0, -p],
        [p, 0.0, -1.0],
        [p, 0.0, 1.0],
        [-p, 0.0, -1.0],
        [-p, 0.0, 1.0],
    ]
    .iter()
    .map(|&x| scale(x, 1.0 / norm(x)))
    .collect();
    let f = [
        [0, 11, 5],
        [0, 5, 1],
        [0, 1, 7],
        [0, 7, 10],
        [0, 10, 11],
        [1, 5, 9],
        [5, 11, 4],
        [11, 10, 2],
        [10, 7, 6],
        [7, 1, 8],
        [3, 9, 4],
        [3, 4, 2],
        [3, 2, 6],
        [3, 6, 8],
        [3, 8, 9],
        [4, 9, 5],
        [2, 4, 11],
        [6, 2, 10],
        [8, 6, 7],
        [9, 8, 1],
    ];
    geodesic(&v, &f, radius, n, tag)
}

/// Octahedron-based geodesic sphere with `8 n²` triangles. Its edges lie in
/// the coordinate planes, so it can be cut exactly for `Symmetry::X`/`XY`.
pub fn octasphere(radius: f64, n: usize, tag: u32) -> BemMesh {
    let v: Vec<V3> = vec![
        [1.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, -1.0, 0.0],
        [0.0, 0.0, 1.0],
        [0.0, 0.0, -1.0],
    ];
    let mut f = Vec::new();
    for &x in &[0usize, 1] {
        for &y in &[2usize, 3] {
            for &z in &[4usize, 5] {
                f.push([x, y, z]);
            }
        }
    }
    geodesic(&v, &f, radius, n, tag)
}

/// Closed thin box (a plate): `size` = [x, y, z] extents centred on
/// `centre`, structured triangles about `h` on a side (at least one cell
/// across each extent, an even count along x so x = 0 is a mesh line when
/// the box is centred there). Normals point outward.
pub fn thin_slab(centre: V3, size: V3, h: f64, tag: u32) -> BemMesh {
    let n = [0, 1, 2].map(|d| {
        let k = ((size[d] / h).round() as usize).max(1);
        if d == 0 { k + k % 2 } else { k }
    });
    let mut index: std::collections::HashMap<[usize; 3], u32> = std::collections::HashMap::new();
    let mut mesh = BemMesh::default();
    let mut vid = |mesh: &mut BemMesh, ijk: [usize; 3]| -> u32 {
        *index.entry(ijk).or_insert_with(|| {
            let p = [0, 1, 2].map(|d| centre[d] + size[d] * (ijk[d] as f64 / n[d] as f64 - 0.5));
            mesh.vertices.push(p);
            (mesh.vertices.len() - 1) as u32
        })
    };
    // Each face: fixed axis `a` at side 0 or n[a]; (u, v) the other two axes
    // ordered so u × v points outward.
    for a in 0..3 {
        for side in [0usize, 1] {
            let (mut u, mut v) = ((a + 1) % 3, (a + 2) % 3);
            if side == 0 {
                std::mem::swap(&mut u, &mut v);
            }
            for i in 0..n[u] {
                for j in 0..n[v] {
                    let corner = |di: usize, dj: usize| {
                        let mut ijk = [0usize; 3];
                        ijk[a] = side * n[a];
                        ijk[u] = i + di;
                        ijk[v] = j + dj;
                        ijk
                    };
                    let q = [corner(0, 0), corner(1, 0), corner(1, 1), corner(0, 1)].map(|c| vid(&mut mesh, c));
                    mesh.triangles.push([q[0], q[1], q[2]]);
                    mesh.triangles.push([q[0], q[2], q[3]]);
                    mesh.tags.extend([tag, tag]);
                }
            }
        }
    }
    mesh
}

/// Union of meshes (vertices appended, indices shifted).
pub fn merge(a: &BemMesh, b: &BemMesh) -> BemMesh {
    let mut out = a.clone();
    let base = out.vertices.len() as u32;
    out.vertices.extend(&b.vertices);
    out.triangles.extend(b.triangles.iter().map(|t| t.map(|i| i + base)));
    out.tags.extend(&b.tags);
    out
}

/// Keep only the triangles in the half/quarter space of the symmetry mode
/// (by centroid: `x > 0`, and `y > 0` for XY) and compact the vertices.
/// The mesh must already have edges along the symmetry planes.
pub fn restrict_to_symmetry(mesh: &BemMesh, sym: Symmetry) -> BemMesh {
    let keep = |c: V3| match sym {
        Symmetry::Off => true,
        Symmetry::X => c[0] > 0.0,
        Symmetry::XY => c[0] > 0.0 && c[1] > 0.0,
    };
    let mut map = vec![u32::MAX; mesh.vertices.len()];
    let mut out = BemMesh::default();
    for (t, tri) in mesh.triangles.iter().enumerate() {
        let c = tri_centroid(&tri.map(|i| mesh.vertices[i as usize]));
        if !keep(c) {
            continue;
        }
        let nt = tri.map(|i| {
            if map[i as usize] == u32::MAX {
                map[i as usize] = out.vertices.len() as u32;
                out.vertices.push(mesh.vertices[i as usize]);
            }
            map[i as usize]
        });
        out.triangles.push(nt);
        out.tags.push(mesh.tags[t]);
    }
    out
}

/// Surface of revolution about the z axis.
///
/// `profile` is a polyline of `(r, z)` points that starts and ends on the
/// axis (`r = 0`) for a closed body; it must be traversed so that the fluid
/// lies to the right when walking along it in the (r, z) half-plane
/// (e.g. from the back pole outwards, then forwards, then back to the front
/// pole). Segment `s` (from point `s` to `s+1`) gets tag `seg_tags[s]` and is
/// split into pieces no longer than `h`. `n_theta` must be a multiple of 4 so
/// that the planes x = 0 and y = 0 are mesh lines.
pub fn revolve_profile(
    profile: &[(f64, f64)],
    seg_tags: &[u32],
    n_theta: usize,
    h: f64,
) -> BemMesh {
    assert!(profile.len() >= 2 && seg_tags.len() == profile.len() - 1);
    assert!(n_theta >= 4 && n_theta.is_multiple_of(4));
    // Refined profile nodes and their segment tags.
    let mut nodes: Vec<(f64, f64)> = vec![profile[0]];
    let mut piece_tags = Vec::new();
    for s in 0..profile.len() - 1 {
        let (r0, z0) = profile[s];
        let (r1, z1) = profile[s + 1];
        let len = ((r1 - r0).powi(2) + (z1 - z0).powi(2)).sqrt();
        let m = ((len / h).ceil() as usize).max(1);
        for i in 1..=m {
            let t = i as f64 / m as f64;
            nodes.push((r0 + (r1 - r0) * t, z0 + (z1 - z0) * t));
            piece_tags.push(seg_tags[s]);
        }
    }
    let mut vertices: Vec<V3> = Vec::new();
    let mut ring: Vec<Vec<u32>> = Vec::new();
    let trig: Vec<(f64, f64)> = (0..n_theta)
        .map(|j| {
            let q = 4 * j / n_theta;
            if (4 * j) % n_theta == 0 {
                [(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)][q]
            } else {
                let th = 2.0 * std::f64::consts::PI * j as f64 / n_theta as f64;
                (th.cos(), th.sin())
            }
        })
        .collect();
    for &(r, z) in &nodes {
        if r.abs() < 1e-14 {
            vertices.push([0.0, 0.0, z]);
            ring.push(vec![(vertices.len() - 1) as u32; n_theta]);
        } else {
            let ids = (0..n_theta)
                .map(|j| {
                    vertices.push([r * trig[j].0, r * trig[j].1, z]);
                    (vertices.len() - 1) as u32
                })
                .collect();
            ring.push(ids);
        }
    }
    let mut triangles = Vec::new();
    let mut tags = Vec::new();
    for i in 0..nodes.len() - 1 {
        let axis_a = nodes[i].0.abs() < 1e-14;
        let axis_b = nodes[i + 1].0.abs() < 1e-14;
        for j in 0..n_theta {
            let j1 = (j + 1) % n_theta;
            let a = ring[i][j];
            let d = ring[i][j1];
            let b = ring[i + 1][j];
            let c = ring[i + 1][j1];
            // Outward normal = e_θ × t. The quad diagonal alternates by
            // quadrant so the mesh is exactly mirror-symmetric about x = 0
            // and y = 0.
            let diag_ac = (4 * j / n_theta).is_multiple_of(2);
            if axis_a {
                triangles.push([a, c, b]);
            } else if axis_b {
                triangles.push([a, d, b]);
            } else if diag_ac {
                triangles.push([a, d, c]);
                triangles.push([a, c, b]);
            } else {
                triangles.push([a, d, b]);
                triangles.push([d, c, b]);
            }
            let added = if axis_a || axis_b { 1 } else { 2 };
            for _ in 0..added {
                tags.push(piece_tags[i]);
            }
        }
    }
    // Drop triangles that collapsed (axis on both ends is not supported).
    let mut out = BemMesh {
        vertices,
        triangles: Vec::new(),
        tags: Vec::new(),
    };
    for (t, tag) in triangles.into_iter().zip(tags) {
        if t[0] != t[1] && t[1] != t[2] && t[0] != t[2] {
            out.triangles.push(t);
            out.tags.push(tag);
        }
    }
    out
}

/// Closed cylinder (radius `radius`, occupying `-length <= z <= 0`) whose
/// front face has a recessed cavity of radius `recess_radius` and depth
/// `recess_depth`; the cavity bottom disc is tagged 2 (driven), the rest 1.
pub fn recessed_cylinder(
    radius: f64,
    length: f64,
    recess_radius: f64,
    recess_depth: f64,
    n_theta: usize,
    h: f64,
) -> BemMesh {
    let profile = [
        (0.0, -length),
        (radius, -length),
        (radius, 0.0),
        (recess_radius, 0.0),
        (recess_radius, -recess_depth),
        (0.0, -recess_depth),
    ];
    revolve_profile(&profile, &[1, 1, 1, 1, 2], n_theta, h)
}

// ---------------------------------------------------------------------------
// Analytic solutions (exp(+iωt), outgoing waves ∝ e^{-ikr})
// ---------------------------------------------------------------------------

/// Pulsating sphere of radius `a`, uniform normal velocity `v`:
/// `p(r) = iωρ a² v e^{-ik(r-a)} / (r (1 + ika))`.
pub fn pulsating_sphere_pressure(a: f64, r: f64, k: f64, rho: f64, c: f64, v: C) -> C {
    let omega = k * c;
    let i = C::new(0.0, 1.0);
    i * omega * rho * a * a * v * (-i * k * (r - a)).exp() / (r * (1.0 + i * k * a))
}

/// Radiation impedance of the pulsating sphere: `Z = 4πa²ρc · ika/(1+ika)`.
pub fn pulsating_sphere_impedance(a: f64, k: f64, rho: f64, c: f64) -> C {
    let i = C::new(0.0, 1.0);
    4.0 * std::f64::consts::PI * a * a * rho * c * (i * k * a) / (1.0 + i * k * a)
}

/// Rigid sphere oscillating along z with velocity `u` (`v_n = u cos θ`):
/// `p = iωρ u a³ cos θ (1 + ikr) e^{-ik(r-a)} / (r² (2 + 2ika − k²a²))`.
pub fn oscillating_sphere_pressure(
    a: f64,
    r: f64,
    cos_theta: f64,
    k: f64,
    rho: f64,
    c: f64,
    u: C,
) -> C {
    let omega = k * c;
    let i = C::new(0.0, 1.0);
    i * omega * rho * u * a.powi(3) * cos_theta * (1.0 + i * k * r) * (-i * k * (r - a)).exp()
        / (r * r * (2.0 + 2.0 * i * k * a - k * k * a * a))
}

/// Mechanical radiation impedance `F_z / u` of the oscillating sphere,
/// `F_z = ∫ p n_z dS`: `Z = (4πa³ρ/3) iω (1+ika)/(2+2ika−k²a²)`.
pub fn oscillating_sphere_impedance(a: f64, k: f64, rho: f64, c: f64) -> C {
    let omega = k * c;
    let i = C::new(0.0, 1.0);
    4.0 * std::f64::consts::PI * a.powi(3) * rho / 3.0 * i * omega * (1.0 + i * k * a)
        / (2.0 + 2.0 * i * k * a - k * k * a * a)
}

/// Free-space monopole `G(x, x0) = e^{-ik|x-x0|}/(4π|x-x0|)`.
pub fn monopole(x: [f64; 3], x0: [f64; 3], k: f64) -> C {
    let r = dist(x, x0);
    C::new(0.0, -k * r).exp() / (4.0 * std::f64::consts::PI * r)
}

/// Normal derivative `n·∇_x G(x, x0)` of the monopole.
pub fn monopole_normal_derivative(x: [f64; 3], n: [f64; 3], x0: [f64; 3], k: f64) -> C {
    let d = sub(x, x0);
    let r = norm(d);
    -monopole(x, x0, k) * C::new(1.0 / r, k) * (dot(d, n) / r)
}

/// Level in dB of `|a|/|b|`.
pub fn db_ratio(a: C, b: C) -> f64 {
    20.0 * (a.norm() / b.norm()).log10()
}

/// Phase difference `arg(a/b)` in degrees, wrapped to (-180, 180].
pub fn phase_diff_deg(a: C, b: C) -> f64 {
    (a / b).arg().to_degrees()
}
