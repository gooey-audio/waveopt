//! horn-mesh: Mesh export and manipulation.
//!
//! Handles STL and OBJ export of horn meshes, plus mesh quality analysis
//! and format conversion utilities.

pub mod bracket;
pub mod cabinet_bem;
pub mod cabinet_mesh;
pub mod export;
pub mod lens_mesh;
pub mod loft;
pub mod ocarina_mesh;
pub mod quality;
pub mod stand;
pub mod waveguide_mesh;

use horn_geometry::types::HornMesh;

pub use export::{export_stl, export_obj, write_stl_file, write_obj_file};
pub use quality::MeshQuality;

/// Export a horn mesh to the specified format.
pub fn export_mesh(mesh: &HornMesh, path: &str) -> Result<(), Box<dyn std::error::Error>> {
    let ext = std::path::Path::new(path)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("");

    match ext.to_lowercase().as_str() {
        "stl" => write_stl_file(mesh, path)?,
        "obj" => write_obj_file(mesh, path)?,
        _ => return Err(format!("Unsupported export format: {}", ext).into()),
    }

    Ok(())
}
