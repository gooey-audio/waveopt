//! A thin layer over horn-bem: a model in metres, one excitation per driven
//! tag, and observation arcs.
//!
//! Conventions follow the solver: time dependence exp(+iωt), outgoing waves
//! ∝ e^{−ikr}/r, normals out of the solid into the air.

use std::time::Instant;

use anyhow::{Context, Result};
use horn_bem::{BemMesh, Complex64 as C, FrequencyResult, Precision, PreparedProblem, Problem, SolveOptions, SweepPlan, Symmetry};

pub const RHO: f64 = 1.21;
pub const C0: f64 = 343.0;

/// A closed body in metres, reduced by its mirror symmetry.
#[derive(Clone)]
pub struct Model {
    pub vertices: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
    pub tags: Vec<u32>,
    pub symmetry: Symmetry,
}

impl Model {
    /// From a mesh in millimetres, moved by `shift_mm` first.
    pub fn from_mm(vertices_mm: &[[f64; 3]], triangles: Vec<[u32; 3]>, tags: Vec<u32>, symmetry: Symmetry, shift_mm: [f64; 3]) -> Self {
        let vertices = vertices_mm.iter().map(|v| [(v[0] + shift_mm[0]) * 1e-3, (v[1] + shift_mm[1]) * 1e-3, (v[2] + shift_mm[2]) * 1e-3]).collect();
        Self { vertices, triangles, tags, symmetry }
    }

    pub fn centroid(&self, i: usize) -> [f64; 3] {
        let t = self.triangles[i];
        let (a, b, c) = (self.vertices[t[0] as usize], self.vertices[t[1] as usize], self.vertices[t[2] as usize]);
        [(a[0] + b[0] + c[0]) / 3.0, (a[1] + b[1] + c[1]) / 3.0, (a[2] + b[2] + c[2]) / 3.0]
    }

    pub fn area(&self, i: usize) -> f64 {
        let t = self.triangles[i];
        let (a, b, c) = (self.vertices[t[0] as usize], self.vertices[t[1] as usize], self.vertices[t[2] as usize]);
        let u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        let v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
        let n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
        0.5 * (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt()
    }

    /// Area of a tag over the whole body, mirror images included (m²).
    pub fn tag_area(&self, tag: u32) -> f64 {
        let reduced: f64 = (0..self.triangles.len()).filter(|&i| self.tags[i] == tag).map(|i| self.area(i)).sum();
        reduced * self.symmetry.factor()
    }

    /// Give triangles of tag `from` whose centroid passes `keep` the tag `to`. Returns how many changed.
    pub fn retag(&mut self, from: u32, to: u32, keep: impl Fn([f64; 3]) -> bool) -> usize {
        let mut n = 0;
        for i in 0..self.triangles.len() {
            if self.tags[i] == from && keep(self.centroid(i)) {
                self.tags[i] = to;
                n += 1;
            }
        }
        n
    }
}

/// A solved sweep: `results[frequency][drive]`.
pub struct Sweep {
    pub results: Vec<Vec<FrequencyResult>>,
    pub unknowns: usize,
    pub seconds: f64,
}

impl Sweep {
    /// Complex pressure of one drive at one observation point, per frequency.
    pub fn at(&self, drive: usize, point: usize) -> Vec<C> {
        self.results.iter().map(|r| r[drive].pressure_at_points[point]).collect()
    }

    /// Complex pressures of one drive over a run of observation points, per frequency.
    pub fn span(&self, drive: usize, start: usize, len: usize) -> Vec<Vec<C>> {
        self.results.iter().map(|r| r[drive].pressure_at_points[start..start + len].to_vec()).collect()
    }
}

/// Solve every frequency once and each drive from the same factorisation.
/// A drive is a tag moving at 1 m/s along its normal with the rest rigid.
pub fn sweep(model: &Model, drive_tags: &[u32], points: Vec<[f64; 3]>, freqs: &[f64]) -> Result<Sweep> {
    let t = Instant::now();
    let problem = Problem {
        mesh: BemMesh { vertices: model.vertices.clone(), triangles: model.triangles.clone(), tags: model.tags.clone() },
        velocities: drive_tags.iter().map(|&g| (g, C::new(1.0, 0.0))).collect(),
        element_velocities: None,
        observation_points: points,
    };
    let options = SolveOptions { symmetry: model.symmetry, precision: Precision::F32, ..SolveOptions::default() };
    let prep = PreparedProblem::new(problem, options).context("preparing the BEM problem")?;
    let tags = prep.mesh().tags.clone();
    let drives: Vec<Vec<C>> = drive_tags.iter().map(|&g| tags.iter().map(|&t| if t == g { C::new(1.0, 0.0) } else { C::new(0.0, 0.0) }).collect()).collect();
    let plan = SweepPlan::auto(&prep, freqs.len(), 3 << 30);
    let results = horn_bem::solve_sweep_multi_planned(&prep, freqs, &drives, plan, |_| {}).context("BEM sweep")?;
    Ok(Sweep { results, unknowns: prep.num_unknowns(), seconds: t.elapsed().as_secs_f64() })
}

/// Points on an arc of `radius` metres about the origin. `vertical` puts it
/// in the y–z plane, otherwise the x–z plane; 0° is the +z axis.
pub fn arc(vertical: bool, radius: f64, angles_deg: &[f64]) -> Vec<[f64; 3]> {
    angles_deg
        .iter()
        .map(|a| {
            let r = a.to_radians();
            if vertical { [0.0, radius * r.sin(), radius * r.cos()] } else { [radius * r.sin(), 0.0, radius * r.cos()] }
        })
        .collect()
}

/// On-axis far-field pressure of a piston of volume velocity `u` in an
/// infinite baffle: ρ f U / r. Levels quoted "re 2π" are relative to this.
pub fn half_space_reference(f: f64, u: f64, r: f64) -> f64 {
    RHO * f * u / r
}
