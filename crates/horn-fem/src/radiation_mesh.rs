//! Closed exterior mesh of the cabinet walls, welded so horn-bem sees a
//! watertight body, with the structural node triplet of every triangle
//! (for viewer colouring and the wall-velocity mapping). Port of
//! `vibroacoustics.radiation_mesh`, with a per-axis affine inner → outer
//! map (the uniform scale of the original when all walls are equal).

use std::collections::HashMap;

use serde::Serialize;

use crate::assembly::Assembly;
use crate::cabinet::Geometry;
use crate::panel::{cross, dot, TAG_SOLID};

#[derive(Debug, Clone, Serialize)]
pub struct WallMesh {
    pub vertices_mm: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
    pub tags: Vec<u32>,
    /// Global structural node of each triangle corner.
    pub nodes: Vec<[u32; 3]>,
}

impl WallMesh {
    /// Normal velocity per triangle (mean of its nodes; zero on openings).
    pub fn triangle_values<T: Copy + Default + std::ops::Add<Output = T> + std::ops::Mul<f64, Output = T>>(&self, nodal: &[T]) -> Vec<T> {
        self.nodes
            .iter()
            .zip(&self.tags)
            .map(|(n, &tag)| if tag == TAG_SOLID { (nodal[n[0] as usize] + nodal[n[1] as usize] + nodal[n[2] as usize]) * (1.0 / 3.0) } else { T::default() })
            .collect()
    }
}

pub fn wall_mesh(asm: &Assembly, g: &Geometry) -> WallMesh {
    let outer_min = [-g.outer[0] / 2.0, -g.outer[1] / 2.0, -g.outer[2]];
    let map = |p: [f64; 3]| -> [f64; 3] { std::array::from_fn(|k| outer_min[k] + (p[k] - g.inner_min[k]) * g.outer[k] / g.dims[k]) };
    let mut out = WallMesh { vertices_mm: vec![], triangles: vec![], tags: vec![], nodes: vec![] };
    let mut lookup: HashMap<[i64; 3], u32> = HashMap::new();
    let mut verts: Vec<[f64; 3]> = vec![];
    for panel in asm.panels.iter().take(asm.walls) {
        let ids: Vec<u32> = (0..panel.nodes())
            .map(|node| {
                let p = map(panel.xyz(node));
                let key = p.map(|x| (x * 1e10).round() as i64);
                *lookup.entry(key).or_insert_with(|| {
                    verts.push(p);
                    (verts.len() - 1) as u32
                })
            })
            .collect();
        let base = (panel.offset / 3) as u32;
        for (quad, &tag) in panel.quads.iter().zip(&panel.tags) {
            for local in [[0, 1, 2], [0, 2, 3]] {
                let mut nodes = local.map(|i| quad[i]);
                let [p0, p1, p2] = nodes.map(|k| verts[ids[k] as usize]);
                let e1 = [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]];
                let e2 = [p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]];
                if dot(cross(e1, e2), panel.normal) < 0.0 {
                    nodes.reverse();
                }
                out.triangles.push(nodes.map(|k| ids[k]));
                out.nodes.push(nodes.map(|k| base + k as u32));
                out.tags.push(tag);
            }
        }
    }
    out.vertices_mm = verts.into_iter().map(|p| p.map(|x| x * 1000.0)).collect();
    out
}

/// On-axis wall-only SPL (free space) from per-frequency nodal velocities.
#[cfg(feature = "radiation")]
pub fn wall_spl(mesh: &WallMesh, freqs: &[f64], nodal: &[Vec<num_complex::Complex64>], distance: f64, mut progress: impl FnMut(usize, f64) -> Result<(), String>) -> Result<Vec<f64>, String> {
    use horn_bem::{solve_frequency_with_velocities, BemMesh, PreparedProblem, Problem, SolveOptions};
    let problem = Problem {
        mesh: BemMesh { vertices: mesh.vertices_mm.iter().map(|p| p.map(|x| x * 1e-3)).collect(), triangles: mesh.triangles.clone(), tags: mesh.tags.clone() },
        velocities: Default::default(),
        element_velocities: None,
        observation_points: vec![[0.0, 0.0, distance]],
    };
    let options = SolveOptions { precision: horn_bem::Precision::F32, ..Default::default() };
    let prep = PreparedProblem::new(problem, options).map_err(|e| e.to_string())?;
    let mut spl = Vec::with_capacity(freqs.len());
    for (i, &f) in freqs.iter().enumerate() {
        let v = mesh.triangle_values(&nodal[i]);
        let r = solve_frequency_with_velocities(&prep, f, &v).map_err(|e| e.to_string())?;
        spl.push(20.0 * (r.pressure_at_points[0].norm().max(1e-20) / 2e-5).log10());
        progress(i + 1, f)?;
    }
    Ok(spl)
}
