//! Rectangular waveguide generator.
//!
//! Generates a rectangular horn/waveguide with separate horizontal and vertical
//! flare profiles. The cross-section transitions from a rectangular throat
//! to a rectangular mouth with rounded corners.

use nalgebra::Point3;

use crate::error::Result;
use crate::params::HornParams;
use crate::profile::generate_flare_profile;
use crate::types::{HornMesh, ProfilePoint, Triangle};

/// Generate a rectangular waveguide mesh from parameters.
pub fn generate_rectangular(params: &HornParams) -> Result<HornMesh> {
    params.validate()?;

    let throat_h = params.throat_height.unwrap_or(params.throat_radius);
    let mouth_h = params.mouth_height.unwrap_or(params.mouth_radius);

    // Generate horizontal and vertical profiles
    let h_profile = generate_flare_profile(
        params.flare_profile,
        params.throat_radius,
        params.mouth_radius,
        params.horn_length,
        params.flare_t,
        params.axial_divisions,
    );

    let v_profile = generate_flare_profile(
        params.flare_profile,
        throat_h,
        mouth_h,
        params.horn_length,
        params.flare_t,
        params.axial_divisions,
    );

    build_rectangular_mesh(
        &h_profile,
        &v_profile,
        params.circumferential_divisions,
        params.mouth_roundover,
    )
}

/// Build a 3D rectangular horn mesh from separate horizontal and vertical profiles.
///
/// The mesh consists of 4 quad-strip walls (top, bottom, left, right).
fn build_rectangular_mesh(
    h_profile: &[ProfilePoint],
    v_profile: &[ProfilePoint],
    circ_divs: usize,
    _mouth_roundover: f64,
) -> Result<HornMesh> {
    let n_axial = h_profile.len().min(v_profile.len());
    // Divisions per edge (each wall uses circ_divs/4)
    let divs_per_edge = (circ_divs / 4).max(2);

    let mut vertices: Vec<Point3<f64>> = Vec::new();
    let mut faces: Vec<Triangle> = Vec::new();

    // Build vertices ring by ring
    for i in 0..n_axial {
        let hw = h_profile[i].radius; // half-width
        let hh = v_profile[i].radius; // half-height
        let x = h_profile[i].x;

        // Top edge: from (-hw, +hh) to (+hw, +hh)
        for j in 0..=divs_per_edge {
            let t = j as f64 / divs_per_edge as f64;
            let y = -hw + 2.0 * hw * t;
            vertices.push(Point3::new(x, y, hh));
        }

        // Right edge: from (+hw, +hh) to (+hw, -hh)
        for j in 1..=divs_per_edge {
            let t = j as f64 / divs_per_edge as f64;
            let z = hh - 2.0 * hh * t;
            vertices.push(Point3::new(x, hw, z));
        }

        // Bottom edge: from (+hw, -hh) to (-hw, -hh)
        for j in 1..=divs_per_edge {
            let t = j as f64 / divs_per_edge as f64;
            let y = hw - 2.0 * hw * t;
            vertices.push(Point3::new(x, y, -hh));
        }

        // Left edge: from (-hw, -hh) to (-hw, +hh)
        for j in 1..divs_per_edge {
            let t = j as f64 / divs_per_edge as f64;
            let z = -hh + 2.0 * hh * t;
            vertices.push(Point3::new(x, -hw, z));
        }
    }

    let verts_per_ring = 4 * divs_per_edge;

    // Generate faces
    for i in 0..(n_axial - 1) {
        for j in 0..verts_per_ring {
            let j_next = (j + 1) % verts_per_ring;

            let v00 = i * verts_per_ring + j;
            let v01 = i * verts_per_ring + j_next;
            let v10 = (i + 1) * verts_per_ring + j;
            let v11 = (i + 1) * verts_per_ring + j_next;

            faces.push(Triangle { a: v00, b: v10, c: v11 });
            faces.push(Triangle { a: v00, b: v11, c: v01 });
        }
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_rectangular_mesh() {
        let params = HornParams::default_rectangular_waveguide();
        let mesh = generate_rectangular(&params).unwrap();
        assert!(mesh.vertex_count() > 0);
        assert!(mesh.face_count() > 0);
    }
}
