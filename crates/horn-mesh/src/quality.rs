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
