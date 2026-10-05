use horn_geometry::waveguide::presets;
use horn_mesh::waveguide_mesh::*;
use std::time::Instant;
fn main() {
    for d in presets::all() {
        let t = Instant::now();
        let p = print_body(&d, &MeshSizing::preview());
        let t1 = t.elapsed().as_secs_f64() * 1e3;
        let t = Instant::now();
        let p2 = print_body(&d, &MeshSizing::preview().scaled(2.4));
        let t2 = t.elapsed().as_secs_f64() * 1e3;
        let t = Instant::now();
        let b = bem_body(&d, &MeshSizing::quick());
        let t3 = t.elapsed().as_secs_f64() * 1e3;
        println!("{:32} fine {:6.1} ms ({} tris) | drag {:5.1} ms ({} tris) | bem quick {:5.1} ms ({} tris)", d.name, t1, p.mesh.triangles.len(), t2, p2.mesh.triangles.len(), t3, b.triangles.len());
    }
}
