//! Contour lofting: builds conforming triangle meshes from a sequence of
//! rings, where each ring is a curve parametrised by azimuth theta.
//!
//! Every ring is sampled at roughly equal arc length for its own target
//! element size, so neighbouring rings can have different point counts.
//! Adjacent rings are stitched by merging their samples in theta order,
//! which is conforming by construction. On reduced (symmetric) models the
//! ring end points sit exactly on the symmetry planes.

use std::f64::consts::PI;

/// Azimuth range covered by every ring of a loft.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ThetaRange {
    pub start: f64,
    pub end: f64,
    /// Full revolution: the last sample connects back to the first.
    pub closed: bool,
}

impl ThetaRange {
    pub fn full() -> Self {
        Self { start: 0.0, end: 2.0 * PI, closed: true }
    }

    pub fn open(start: f64, end: f64) -> Self {
        Self { start, end, closed: false }
    }

    pub fn span(&self) -> f64 {
        self.end - self.start
    }
}

/// A sampled ring: vertex indices and their azimuths.
#[derive(Debug, Clone)]
pub struct Ring {
    pub thetas: Vec<f64>,
    pub indices: Vec<u32>,
}

/// Either a ring of points or a single pole vertex (on the axis).
#[derive(Debug, Clone)]
pub enum Station {
    Ring(Ring),
    Pole(u32),
}

/// Incrementally built tagged triangle mesh.
#[derive(Debug, Clone, Default)]
pub struct LoftMesh {
    pub vertices: Vec<[f64; 3]>,
    pub triangles: Vec<[u32; 3]>,
    pub tags: Vec<u32>,
}

impl LoftMesh {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn add_vertex(&mut self, p: [f64; 3]) -> u32 {
        self.vertices.push(p);
        (self.vertices.len() - 1) as u32
    }

    pub fn pole(&mut self, p: [f64; 3]) -> Station {
        Station::Pole(self.add_vertex(p))
    }

    /// Sample a ring curve `f(theta)` at about `h` spacing.
    pub fn ring<F: Fn(f64) -> [f64; 3]>(&mut self, range: ThetaRange, h: f64, min_segments: usize, f: F) -> Station {
        let thetas = sample_thetas(range, h, min_segments, &f);
        let indices = thetas.iter().map(|&t| self.add_vertex(f(t))).collect();
        Station::Ring(Ring { thetas, indices })
    }

    /// A ring at the given azimuths (sorted, within the loft's range).
    pub fn ring_at<F: Fn(f64) -> [f64; 3]>(&mut self, thetas: Vec<f64>, f: F) -> Station {
        let indices = thetas.iter().map(|&t| self.add_vertex(f(t))).collect();
        Station::Ring(Ring { thetas, indices })
    }

    /// A ring sampled at the same azimuths as an existing station (pairs
    /// with it as a clean quad strip; use for very narrow bands).
    pub fn ring_like<F: Fn(f64) -> [f64; 3]>(&mut self, like: &Station, range: ThetaRange, h: f64, min_segments: usize, f: F) -> Station {
        match like {
            Station::Ring(r) => {
                let thetas = r.thetas.clone();
                let indices = thetas.iter().map(|&t| self.add_vertex(f(t))).collect();
                Station::Ring(Ring { thetas, indices })
            }
            Station::Pole(_) => self.ring(range, h, min_segments, f),
        }
    }

    /// Stitch two consecutive stations with triangles of the given tag.
    /// Winding is consistent in (theta, station order) parameter space;
    /// call [`LoftMesh::orient_outward`] afterwards to fix the global sign.
    pub fn stitch(&mut self, a: &Station, b: &Station, range: ThetaRange, tag: u32) {
        match (a, b) {
            (Station::Pole(_), Station::Pole(_)) => {}
            (Station::Pole(p), Station::Ring(rb)) => {
                let (ib, _) = unrolled(rb, range);
                for j in 0..ib.len() - 1 {
                    self.tri([*p, ib[j + 1], ib[j]], tag);
                }
            }
            (Station::Ring(ra), Station::Pole(p)) => {
                let (ia, _) = unrolled(ra, range);
                for i in 0..ia.len() - 1 {
                    self.tri([ia[i], ia[i + 1], *p], tag);
                }
            }
            (Station::Ring(ra), Station::Ring(rb)) => {
                let (ia, ta) = unrolled(ra, range);
                let (ib, tb) = unrolled(rb, range);
                let (na, nb) = (ia.len(), ib.len());
                let (mut i, mut j) = (0usize, 0usize);
                while i < na - 1 || j < nb - 1 {
                    let advance_a = if i == na - 1 {
                        false
                    } else if j == nb - 1 {
                        true
                    } else {
                        // Advance whichever ring's next edge midpoint comes first:
                        // keeps triangles close to equilateral.
                        0.5 * (ta[i] + ta[i + 1]) <= 0.5 * (tb[j] + tb[j + 1])
                    };
                    if advance_a {
                        self.tri([ia[i], ia[i + 1], ib[j]], tag);
                        i += 1;
                    } else {
                        self.tri([ia[i], ib[j + 1], ib[j]], tag);
                        j += 1;
                    }
                }
            }
        }
    }

    fn tri(&mut self, t: [u32; 3], tag: u32) {
        if t[0] != t[1] && t[1] != t[2] && t[0] != t[2] {
            self.triangles.push(t);
            self.tags.push(tag);
        }
    }

    /// Signed volume ∮ x·n_x dA. Zero contribution from symmetry cuts on
    /// x = 0 or y = 0 planes, so it is valid for reduced models too.
    pub fn signed_volume(&self) -> f64 {
        let mut v = 0.0;
        for t in &self.triangles {
            let a = self.vertices[t[0] as usize];
            let b = self.vertices[t[1] as usize];
            let c = self.vertices[t[2] as usize];
            let n = cross(sub(b, a), sub(c, a)); // 2 * area * normal
            let xc = (a[0] + b[0] + c[0]) / 3.0;
            v += 0.5 * xc * n[0];
        }
        v
    }

    /// Flip all triangles if needed so normals point out of the solid.
    pub fn orient_outward(&mut self) {
        if self.signed_volume() < 0.0 {
            for t in &mut self.triangles {
                t.swap(1, 2);
            }
        }
    }

    pub fn scale(&mut self, s: f64) {
        for v in &mut self.vertices {
            for c in v.iter_mut() {
                *c *= s;
            }
        }
    }

    pub fn translate(&mut self, d: [f64; 3]) {
        for v in &mut self.vertices {
            for k in 0..3 {
                v[k] += d[k];
            }
        }
    }
}

/// Ring samples with the closing duplicate appended for full revolutions.
fn unrolled(r: &Ring, range: ThetaRange) -> (Vec<u32>, Vec<f64>) {
    let mut idx = r.indices.clone();
    let mut th = r.thetas.clone();
    if range.closed {
        idx.push(r.indices[0]);
        th.push(r.thetas[0] + 2.0 * PI);
    }
    (idx, th)
}

/// Theta samples at approximately equal arc length.
pub fn sample_thetas<F: Fn(f64) -> [f64; 3]>(range: ThetaRange, h: f64, min_segments: usize, f: &F) -> Vec<f64> {
    let dense = 256;
    let mut cum = Vec::with_capacity(dense + 1);
    let mut ts = Vec::with_capacity(dense + 1);
    let mut prev = f(range.start);
    let mut acc = 0.0;
    for i in 0..=dense {
        let t = range.start + range.span() * i as f64 / dense as f64;
        let p = f(t);
        acc += norm(sub(p, prev));
        prev = p;
        cum.push(acc);
        ts.push(t);
    }
    let len = acc;
    let segments = ((len / h.max(1e-9)).round() as usize).max(min_segments).max(1);
    let n = if range.closed { segments } else { segments + 1 };
    (0..n)
        .map(|k| {
            if !range.closed && k == n - 1 {
                return range.end;
            }
            if k == 0 {
                return range.start;
            }
            let target = len * k as f64 / segments as f64;
            horn_geometry::waveguide::surface::interp(&cum, &ts, target)
        })
        .collect()
}

pub fn sub(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

pub fn cross(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

pub fn norm(a: [f64; 3]) -> f64 {
    (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cylinder(range: ThetaRange) -> LoftMesh {
        let mut m = LoftMesh::new();
        let circle = |r: f64, z: f64| move |t: f64| [r * t.cos(), r * t.sin(), z];
        let p0 = m.pole([0.0, 0.0, 0.0]);
        let a = m.ring(range, 0.3, 2, circle(1.0, 0.0));
        let b = m.ring(range, 0.15, 2, circle(1.0, 1.0));
        let p1 = m.pole([0.0, 0.0, 1.0]);
        m.stitch(&p0, &a, range, 1);
        m.stitch(&a, &b, range, 1);
        m.stitch(&b, &p1, range, 1);
        m.orient_outward();
        m
    }

    #[test]
    fn closed_cylinder_volume() {
        let m = cylinder(ThetaRange::full());
        let v = m.signed_volume();
        assert!((v - PI).abs() / PI < 0.02, "volume {v}");
        assert!(crate::quality::edge_report(&m.vertices, &m.triangles, None).is_closed());
    }

    #[test]
    fn quarter_cylinder_volume_and_open_edges_on_planes() {
        let m = cylinder(ThetaRange::open(0.0, 0.5 * PI));
        let v = m.signed_volume();
        assert!((v - PI / 4.0).abs() / (PI / 4.0) < 0.02, "volume {v}");
        let rep = crate::quality::edge_report(&m.vertices, &m.triangles, Some(horn_geometry::waveguide::Symmetry::Xy));
        assert!(rep.is_closed(), "{rep:?}");
    }
}
