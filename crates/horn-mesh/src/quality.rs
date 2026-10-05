//! Mesh quality analysis utilities.
//!
//! Analyzes generated meshes for common quality issues that could
//! cause problems in BEM/FEM solvers.

use horn_geometry::types::HornMesh;

/// Mesh quality metrics.
#[derive(Debug, Clone)]
pub struct MeshQuality {
    /// Total vertex count.
    pub vertex_count: usize,
    /// Total face count.
    pub face_count: usize,
    /// Minimum edge length.
    pub min_edge_length: f64,
    /// Maximum edge length.
    pub max_edge_length: f64,
    /// Average edge length.
    pub avg_edge_length: f64,
    /// Minimum face area.
    pub min_face_area: f64,
    /// Maximum face area.
    pub max_face_area: f64,
    /// Average face area.
    pub avg_face_area: f64,
    /// Number of degenerate faces (area < epsilon).
    pub degenerate_faces: usize,
    /// Number of faces with inverted normals.
    pub inverted_faces: usize,
    /// Overall quality score (0-1, higher is better).
    pub quality_score: f64,
    /// Warnings about mesh issues.
    pub warnings: Vec<String>,
}

impl MeshQuality {
    /// Analyze a horn mesh and compute quality metrics.
    pub fn analyze(mesh: &HornMesh) -> Self {
        let vertex_count = mesh.vertex_count();
        let face_count = mesh.face_count();
        let mut warnings = Vec::new();

        if vertex_count == 0 {
            return Self {
                vertex_count: 0,
                face_count: 0,
                min_edge_length: 0.0,
                max_edge_length: 0.0,
                avg_edge_length: 0.0,
                min_face_area: 0.0,
                max_face_area: 0.0,
                avg_face_area: 0.0,
                degenerate_faces: 0,
                inverted_faces: 0,
                quality_score: 0.0,
                warnings: vec!["Empty mesh - no vertices".into()],
            };
        }

        // Compute edge lengths and face areas
        let mut edge_lengths = Vec::with_capacity(face_count * 3);
        let mut face_areas = Vec::with_capacity(face_count);
        let mut degenerate_faces = 0usize;
        let mut inverted_faces = 0usize;

        for (fi, face) in mesh.faces.iter().enumerate() {
            let a = &mesh.vertices[face.a];
            let b = &mesh.vertices[face.b];
            let c = &mesh.vertices[face.c];

            let ab = b - a;
            let ac = c - a;
            let bc = c - b;

            edge_lengths.push(ab.norm());
            edge_lengths.push(ac.norm());
            edge_lengths.push(bc.norm());

            // Face area = 0.5 * |AB × AC|
            let cross = ab.cross(&ac);
            let area = 0.5 * cross.norm();
            face_areas.push(area);

            if area < 1e-12 {
                degenerate_faces += 1;
            }

            // Check normal orientation consistency
            if !mesh.normals.is_empty() {
                let normal = mesh.normals[fi];
                let dot = cross.dot(&normal);
                if dot < 0.0 {
                    inverted_faces += 1;
                }
            }
        }

        edge_lengths.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        face_areas.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));

        let min_edge = edge_lengths.first().copied().unwrap_or(0.0);
        let max_edge = edge_lengths.last().copied().unwrap_or(0.0);
        let avg_edge = edge_lengths.iter().sum::<f64>() / edge_lengths.len() as f64;

        let min_area = face_areas.first().copied().unwrap_or(0.0);
        let max_area = face_areas.last().copied().unwrap_or(0.0);
        let avg_area = face_areas.iter().sum::<f64>() / face_areas.len() as f64;

        // Score: penalize degenerate faces, large area variations, and inverted normals
        let degenerate_ratio = degenerate_faces as f64 / face_count.max(1) as f64;
        let inverted_ratio = inverted_faces as f64 / face_count.max(1) as f64;
        let edge_ratio = if max_edge > 1e-10 {
            (min_edge / max_edge).min(1.0)
        } else {
            0.0
        };

        let quality_score = (1.0 - degenerate_ratio * 2.0 - inverted_ratio * 1.5 - (1.0 - edge_ratio) * 0.5)
            .max(0.0);

        if degenerate_faces > 0 {
            warnings.push(format!(
                "{} degenerate faces detected (zero area)",
                degenerate_faces
            ));
        }

        if inverted_faces > face_count / 4 {
            warnings.push(format!(
                "{} faces may have inverted normals",
                inverted_faces
            ));
        }

        if max_edge / avg_edge > 5.0 {
            warnings.push(format!(
                "High edge length variation (max/avg = {:.2})",
                max_edge / avg_edge
            ));
        }

        Self {
            vertex_count,
            face_count,
            min_edge_length: min_edge,
            max_edge_length: max_edge,
            avg_edge_length: avg_edge,
            min_face_area: min_area,
            max_face_area: max_area,
            avg_face_area: avg_area,
            degenerate_faces,
            inverted_faces,
            quality_score,
            warnings,
        }
    }

    /// Returns true if the mesh quality is acceptable for simulation.
    pub fn is_acceptable(&self) -> bool {
        self.quality_score > 0.5 && self.degenerate_faces == 0
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use horn_geometry::axisymmetric::generate_axisymmetric;
    use horn_geometry::params::HornParams;

    #[test]
    fn test_quality_analysis() {
        let params = HornParams::default();
        let mesh = generate_axisymmetric(&params).unwrap();
        let quality = MeshQuality::analyze(&mesh);
        assert!(quality.vertex_count > 0);
        assert!(quality.face_count > 0);
        assert!(quality.quality_score > 0.5, "Quality score: {}", quality.quality_score);
    }
}

/// Topology report for a raw indexed triangle mesh.
#[derive(Debug, Clone, Default, serde::Serialize)]
pub struct EdgeReport {
    pub edges: usize,
    /// Edges used by one triangle that lie on an active symmetry plane.
    pub symmetry_boundary_edges: usize,
    /// Edges used by one triangle elsewhere (holes in the surface).
    pub open_edges: usize,
    /// Edges used by more than two triangles.
    pub nonmanifold_edges: usize,
    /// Directed edges repeated in the same direction (flipped neighbours).
    pub misoriented_edges: usize,
}

impl EdgeReport {
    pub fn is_closed(&self) -> bool {
        self.open_edges == 0 && self.nonmanifold_edges == 0 && self.misoriented_edges == 0
    }
}

/// Edge-manifold and orientation check. With `symmetry`, open edges are
/// allowed when both vertices lie on an active mirror plane.
pub fn edge_report(
    vertices: &[[f64; 3]],
    triangles: &[[u32; 3]],
    symmetry: Option<horn_geometry::waveguide::Symmetry>,
) -> EdgeReport {
    use horn_geometry::waveguide::Symmetry;
    use std::collections::HashMap;
    let mut extent: f64 = 0.0;
    for v in vertices {
        extent = extent.max(v[0].abs()).max(v[1].abs()).max(v[2].abs());
    }
    let tol = 1e-6 * extent.max(1e-12);
    let on_plane = |i: u32| {
        let v = vertices[i as usize];
        match symmetry {
            Some(Symmetry::X) => v[0].abs() <= tol,
            Some(Symmetry::Xy) => v[0].abs() <= tol || v[1].abs() <= tol,
            _ => false,
        }
    };
    let same_plane = |a: u32, b: u32| {
        let (va, vb) = (vertices[a as usize], vertices[b as usize]);
        match symmetry {
            Some(Symmetry::X) => va[0].abs() <= tol && vb[0].abs() <= tol,
            Some(Symmetry::Xy) => {
                (va[0].abs() <= tol && vb[0].abs() <= tol) || (va[1].abs() <= tol && vb[1].abs() <= tol)
            }
            _ => false,
        }
    };
    let mut directed: HashMap<(u32, u32), u32> = HashMap::new();
    let mut undirected: HashMap<(u32, u32), u32> = HashMap::new();
    for t in triangles {
        for k in 0..3 {
            let (a, b) = (t[k], t[(k + 1) % 3]);
            *directed.entry((a, b)).or_default() += 1;
            *undirected.entry((a.min(b), a.max(b))).or_default() += 1;
        }
    }
    let mut rep = EdgeReport { edges: undirected.len(), ..Default::default() };
    for (&(a, b), &n) in &undirected {
        match n {
            1 => {
                if on_plane(a) && on_plane(b) && same_plane(a, b) {
                    rep.symmetry_boundary_edges += 1;
                } else {
                    rep.open_edges += 1;
                }
            }
            2 => {}
            _ => rep.nonmanifold_edges += 1,
        }
    }
    rep.misoriented_edges = directed.values().filter(|&&n| n > 1).count();
    rep
}

/// Element size statistics for raw meshes.
#[derive(Debug, Clone, Default, serde::Serialize)]
pub struct SizeStats {
    pub triangles: usize,
    pub vertices: usize,
    pub min_edge: f64,
    pub max_edge: f64,
    pub mean_edge: f64,
    pub area: f64,
    /// Worst altitude / longest-edge ratio (equilateral = 0.866).
    pub min_shape_ratio: f64,
    /// Triangles with altitude/edge below 2e-3 (BEM-hostile slivers).
    pub slivers: usize,
}

pub fn size_stats(vertices: &[[f64; 3]], triangles: &[[u32; 3]]) -> SizeStats {
    let mut s = SizeStats {
        triangles: triangles.len(),
        vertices: vertices.len(),
        min_edge: f64::INFINITY,
        min_shape_ratio: f64::INFINITY,
        ..Default::default()
    };
    let mut edge_sum = 0.0;
    for t in triangles {
        let p = [vertices[t[0] as usize], vertices[t[1] as usize], vertices[t[2] as usize]];
        let e = [dist(p[0], p[1]), dist(p[1], p[2]), dist(p[2], p[0])];
        let area = 0.5 * crate::loft::norm(crate::loft::cross(crate::loft::sub(p[1], p[0]), crate::loft::sub(p[2], p[0])));
        let emax = e[0].max(e[1]).max(e[2]);
        let ratio = if emax > 0.0 { 2.0 * area / (emax * emax) } else { 0.0 };
        s.min_shape_ratio = s.min_shape_ratio.min(ratio);
        if ratio < 2e-3 {
            s.slivers += 1;
        }
        s.min_edge = s.min_edge.min(e[0].min(e[1]).min(e[2]));
        s.max_edge = s.max_edge.max(emax);
        edge_sum += e[0] + e[1] + e[2];
        s.area += area;
    }
    s.mean_edge = edge_sum / (3.0 * triangles.len().max(1) as f64);
    s
}

fn dist(a: [f64; 3], b: [f64; 3]) -> f64 {
    crate::loft::norm(crate::loft::sub(a, b))
}
