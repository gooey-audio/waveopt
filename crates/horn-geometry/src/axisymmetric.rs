//! Axisymmetric horn generator.
//!
//! Generates a surface mesh by revolving a 2D radius profile around the X axis.

use nalgebra::Point3;

use crate::error::Result;
use crate::params::HornParams;
use crate::profile::generate_flare_profile;
use crate::types::{HornMesh, ProfilePoint, Triangle, Vertex};

/// Generate an axisymmetric horn mesh from parameters.
///
/// Revolves the flare profile around the X axis, creating a triangle mesh.
/// The throat is at x=0 and the mouth at x=horn_length.
pub fn generate_axisymmetric(params: &HornParams) -> Result<HornMesh> {
    params.validate()?;

    let profile = generate_flare_profile(
        params.flare_profile,
        params.throat_radius,
        params.mouth_radius,
        params.horn_length,
        params.flare_t,
        params.axial_divisions,
    );

    revolve_profile(
        &profile,
        params.circumferential_divisions,
        params.mouth_roundover,
    )
}

/// Revolve a 2D profile curve around the X axis to create a 3D surface mesh.
///
/// # Arguments
/// * `profile` - The 2D radius profile (x, radius) points
/// * `circumferential_divisions` - Number of divisions around the circle
/// * `mouth_roundover` - Radius of the mouth roundover fillet (0 = none)
pub fn revolve_profile(
    profile: &[ProfilePoint],
    circumferential_divisions: usize,
    mouth_roundover: f64,
) -> Result<HornMesh> {
    let n_axial = profile.len();
    let n_circ = circumferential_divisions;

    // Total vertices: n_axial rings × n_circ points per ring
    let total_vertices = n_axial * n_circ;
    let mut vertices: Vec<Vertex> = Vec::with_capacity(total_vertices);
    let mut faces: Vec<Triangle> = Vec::with_capacity((n_axial - 1) * n_circ * 2);

    // Generate vertices
    for (_i, pt) in profile.iter().enumerate() {
        let x = pt.x;
        let r = pt.radius;

        for j in 0..n_circ {
            let angle = 2.0 * std::f64::consts::PI * (j as f64) / (n_circ as f64);
            let y = r * angle.cos();
            let z = r * angle.sin();
            vertices.push(Point3::new(x, y, z));
        }
    }

    // Generate faces (quad strips → two triangles each)
    for i in 0..(n_axial - 1) {
        for j in 0..n_circ {
            let j_next = (j + 1) % n_circ;

            let v00 = i * n_circ + j;
            let v01 = i * n_circ + j_next;
            let v10 = (i + 1) * n_circ + j;
            let v11 = (i + 1) * n_circ + j_next;

            // Two triangles per quad
            faces.push(Triangle { a: v00, b: v10, c: v11 });
            faces.push(Triangle { a: v00, b: v11, c: v01 });
        }
    }

    // Add mouth roundover if specified
    if mouth_roundover > 0.0 && n_axial > 1 {
        add_mouth_roundover(
            &mut vertices,
            &mut faces,
            profile,
            n_axial,
            n_circ,
            mouth_roundover,
        );
    }

    let mut mesh = HornMesh {
        vertices,
        faces,
        normals: Vec::new(),
        vertex_normals: None,
    };

    mesh.compute_face_normals();
    Ok(mesh)
}

/// Add a rounded mouth termination (fillet/roundover).
fn add_mouth_roundover(
    vertices: &mut Vec<Vertex>,
    faces: &mut Vec<Triangle>,
    profile: &[ProfilePoint],
    n_axial: usize,
    n_circ: usize,
    roundover_radius: f64,
) {
    // For simplicity: displace the last ring outward and add a rounded lip.
    // A more sophisticated approach would add extra rings for the fillet.
    let last_idx = n_axial - 1;
    let prev_idx = last_idx.saturating_sub(1);

    let mouth_r = profile[last_idx].radius;
    let _prev_r = profile[prev_idx].radius;

    // Scale the last ring to create a slight flare
    let flare_scale = 1.0 + roundover_radius / mouth_r;

    for j in 0..n_circ {
        let vi = last_idx * n_circ + j;
        let v = &mut vertices[vi];
        // Scale outward radially
        let new_y = v.y * flare_scale;
        let new_z = v.z * flare_scale;
        v.y = new_y;
        v.z = new_z;
    }

    // Add a second outer ring for the roundover lip
    let base_offset = vertices.len();
    let lip_x = profile[last_idx].x + roundover_radius * 0.5;
    let lip_r = (mouth_r * flare_scale) + roundover_radius;

    for j in 0..n_circ {
        let angle = 2.0 * std::f64::consts::PI * (j as f64) / (n_circ as f64);
        vertices.push(Point3::new(lip_x, lip_r * angle.cos(), lip_r * angle.sin()));
    }

    // Connect lip ring to mouth ring
    for j in 0..n_circ {
        let j_next = (j + 1) % n_circ;
        let m0 = last_idx * n_circ + j;
        let m1 = last_idx * n_circ + j_next;
        let l0 = base_offset + j;
        let l1 = base_offset + j_next;
        faces.push(Triangle { a: m0, b: l0, c: l1 });
        faces.push(Triangle { a: m0, b: l1, c: m1 });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_revolve_basic() {
        let profile = vec![
            ProfilePoint { x: 0.0, radius: 0.01 },
            ProfilePoint { x: 0.1, radius: 0.05 },
            ProfilePoint { x: 0.2, radius: 0.1 },
        ];

        let mesh = revolve_profile(&profile, 16, 0.0).unwrap();
        assert_eq!(mesh.vertex_count(), 3 * 16);
        assert_eq!(mesh.face_count(), 2 * 16 * 2);
    }

    #[test]
    fn test_generate_axisymmetric_horn() {
        let params = HornParams::default();
        let mesh = generate_axisymmetric(&params).unwrap();
        assert!(mesh.vertex_count() > 0);
        assert!(mesh.face_count() > 0);
        assert_eq!(mesh.normals.len(), mesh.face_count());
    }
}
