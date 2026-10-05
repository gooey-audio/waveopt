//! Mesh validation errors and exact discrete identities of the operators.

use horn_bem::testing::*;
use horn_bem::*;

fn prepare(mesh: BemMesh, symmetry: Symmetry) -> Result<PreparedProblem, BemError> {
    PreparedProblem::new(
        Problem {
            mesh,
            ..Default::default()
        },
        SolveOptions {
            symmetry,
            ..Default::default()
        },
    )
}

#[test]
fn accepts_valid_meshes() {
    let full = octasphere(0.1, 4, 1);
    for sym in [Symmetry::Off, Symmetry::X, Symmetry::XY] {
        prepare(restrict_to_symmetry(&full, sym), sym).unwrap();
    }
    prepare(
        recessed_cylinder(0.1, 0.2, 0.05, 0.03, 16, 0.03),
        Symmetry::Off,
    )
    .unwrap();
}

#[test]
fn rejects_inverted_orientation() {
    let mut m = icosphere(0.1, 2, 1);
    for t in m.triangles.iter_mut() {
        t.swap(1, 2);
    }
    assert!(matches!(
        prepare(m, Symmetry::Off),
        Err(BemError::InvertedOrientation { .. })
    ));
    // Also with an open symmetry cut (x·n_x volume works there too).
    let mut m = restrict_to_symmetry(&octasphere(0.1, 4, 1), Symmetry::XY);
    for t in m.triangles.iter_mut() {
        t.swap(1, 2);
    }
    assert!(matches!(
        prepare(m, Symmetry::XY),
        Err(BemError::InvertedOrientation { .. })
    ));
}

#[test]
fn rejects_inconsistent_orientation() {
    let mut m = icosphere(0.1, 2, 1);
    m.triangles[5].swap(1, 2);
    assert!(matches!(
        prepare(m, Symmetry::Off),
        Err(BemError::InconsistentOrientation { .. })
    ));
}

#[test]
fn rejects_degenerate_triangle() {
    let mut m = icosphere(0.1, 2, 1);
    let t = m.triangles[0];
    m.triangles[0] = [t[0], t[1], t[1]];
    assert!(matches!(
        prepare(m, Symmetry::Off),
        Err(BemError::DegenerateTriangle { tri: 0, .. })
    ));
}

#[test]
fn rejects_open_mesh_without_symmetry() {
    let m = restrict_to_symmetry(&octasphere(0.1, 4, 1), Symmetry::X);
    assert!(matches!(
        prepare(m.clone(), Symmetry::Off),
        Err(BemError::OpenEdge { .. })
    ));
    // X-cut mesh claimed as XY: vertices with y < 0 exist.
    assert!(matches!(
        prepare(m, Symmetry::XY),
        Err(BemError::WrongSideOfSymmetryPlane { plane: "y = 0", .. })
    ));
}

#[test]
fn snaps_vertices_near_symmetry_plane() {
    let mut m = restrict_to_symmetry(&octasphere(0.1, 4, 1), Symmetry::X);
    for v in m.vertices.iter_mut() {
        if v[0] == 0.0 {
            v[0] = -1e-9; // within 1e-6 × bbox diagonal
        }
    }
    let p = prepare(m, Symmetry::X).unwrap();
    assert!(p.mesh().vertices.iter().all(|v| v[0] >= 0.0));
}

#[test]
fn rejects_bad_indices_and_tags() {
    let mut m = icosphere(0.1, 1, 1);
    m.triangles[0][2] = 999;
    assert!(matches!(
        prepare(m, Symmetry::Off),
        Err(BemError::VertexIndexOutOfRange { .. })
    ));
    let mut m = icosphere(0.1, 1, 1);
    m.tags.pop();
    assert!(matches!(
        prepare(m, Symmetry::Off),
        Err(BemError::TagCountMismatch { .. })
    ));
}

/// Exact identities of the Laplace operators on any closed polyhedron, at
/// centroids: Σ_j K_ij = −½ (Gauss) and Σ_j W_ij = 0 (W annihilates
/// constants). They test the near-singular and singular quadrature of the
/// double layer and of the hypersingular operator, including image
/// contributions and sharp edges.
#[test]
fn discrete_laplace_identities() {
    let k = 1e-4;
    let cases: Vec<(&str, BemMesh, Symmetry)> = vec![
        ("icosphere", icosphere(0.1, 6, 1), Symmetry::Off),
        (
            "octasphere/XY",
            restrict_to_symmetry(&octasphere(0.1, 10, 1), Symmetry::XY),
            Symmetry::XY,
        ),
        (
            "recessed cylinder/X",
            restrict_to_symmetry(
                &recessed_cylinder(0.1, 0.2, 0.05, 0.03, 16, 0.025),
                Symmetry::X,
            ),
            Symmetry::X,
        ),
    ];
    for (name, mesh, sym) in cases {
        let prep = prepare(mesh, sym).unwrap();
        let n = prep.num_unknowns();
        let [_, kk, _, w] = debug_operators(&prep, k);
        let mut max_k: f64 = 0.0;
        let mut max_w: f64 = 0.0;
        let mut mean_wii = 0.0;
        for i in 0..n {
            let sk: Complex64 = (0..n).map(|j| kk[i * n + j]).sum();
            let sw: Complex64 = (0..n).map(|j| w[i * n + j]).sum();
            max_k = max_k.max((sk.re + 0.5).abs());
            max_w = max_w.max(sw.re.abs());
            mean_wii += w[i * n + i].norm() / n as f64;
        }
        eprintln!(
            "{name:22} N={n:5}: max |ΣK + ½| = {max_k:.2e}, max |ΣW| / mean |W_ii| = {:.2e}",
            max_w / mean_wii
        );
        assert!(max_k < 1e-4, "{name}: double-layer identity {max_k}");
        assert!(
            max_w / mean_wii < 1e-3,
            "{name}: hypersingular identity {}",
            max_w / mean_wii
        );
    }
}
