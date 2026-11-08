//! A rectangular plate meshed with `n × n` MITC4 elements, with stepped
//! round or rectangular openings. Port of `plate_fem.Panel`.
//!
//! Element tags: 3 solid, 10 driver slot 0 cutout (30+k for slot k ≥ 1),
//! 11+i extra excitation cutouts, 20+j port / passive radiator j, 40+i
//! shelf windows.

use crate::element::{shape, Section};

pub const TAG_SOLID: u32 = 3;
pub const TAG_DRIVER: u32 = 10;
pub const TAG_PORT: u32 = 20;
pub const TAG_WINDOW: u32 = 40;

pub fn excitation_tag(i: usize) -> u32 {
    11 + i as u32
}

/// Cutout tag of driver slot `k` (slot 0 keeps the single-driver tag 10).
pub fn driver_tag(k: usize) -> u32 {
    if k == 0 {
        TAG_DRIVER
    } else {
        30 + k as u32
    }
}

/// Slot of a driver cutout tag.
pub fn driver_of(tag: u32) -> Option<usize> {
    match tag {
        TAG_DRIVER => Some(0),
        31..=39 => Some((tag - 30) as usize),
        _ => None,
    }
}

/// Cutout tag of port (or passive radiator) `j`.
pub fn port_tag(j: usize) -> u32 {
    TAG_PORT + j as u32
}

/// Port of a port cutout tag.
pub fn port_of(tag: u32) -> Option<usize> {
    (TAG_PORT..TAG_PORT + 10).contains(&tag).then(|| (tag - TAG_PORT) as usize)
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Hole {
    pub cx: f64,
    pub cy: f64,
    pub rx: f64,
    pub ry: f64,
    pub tag: u32,
    pub round: bool,
}

#[derive(Debug, Clone)]
pub struct Panel {
    pub name: String,
    pub origin: [f64; 3],
    pub u: [f64; 3],
    pub v: [f64; 3],
    pub normal: [f64; 3],
    pub a: f64,
    pub b: f64,
    pub n: usize,
    pub xy: Vec<[f64; 2]>,
    pub quads: Vec<[usize; 4]>,
    pub tags: Vec<u32>,
    pub active: Vec<bool>,
    pub edge: Vec<bool>,
    pub holes: Vec<Hole>,
    pub section: Section,
    /// First DOF of this panel in the assembly.
    pub offset: usize,
}

pub fn add(p: [f64; 3], q: [f64; 3]) -> [f64; 3] {
    [p[0] + q[0], p[1] + q[1], p[2] + q[2]]
}

pub fn scale(p: [f64; 3], s: f64) -> [f64; 3] {
    [p[0] * s, p[1] * s, p[2] * s]
}

pub fn cross(p: [f64; 3], q: [f64; 3]) -> [f64; 3] {
    [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]
}

pub fn dot(p: [f64; 3], q: [f64; 3]) -> f64 {
    p[0] * q[0] + p[1] * q[1] + p[2] * q[2]
}

impl Panel {
    #[allow(clippy::too_many_arguments)]
    pub fn new(name: &str, origin: [f64; 3], u: [f64; 3], v: [f64; 3], normal: [f64; 3], a: f64, b: f64, n: usize, holes: Vec<Hole>, section: Section) -> Self {
        let coord = |i: usize, len: f64| if i == n { len } else { i as f64 * len / n as f64 };
        let mut xy = Vec::with_capacity((n + 1) * (n + 1));
        let mut edge = Vec::with_capacity((n + 1) * (n + 1));
        for j in 0..=n {
            for i in 0..=n {
                xy.push([coord(i, a), coord(j, b)]);
                edge.push(i == 0 || i == n || j == 0 || j == n);
            }
        }
        let mut quads = Vec::with_capacity(n * n);
        for j in 0..n {
            for i in 0..n {
                quads.push([j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i]);
            }
        }
        let mut tags = vec![TAG_SOLID; quads.len()];
        for (q, quad) in quads.iter().enumerate() {
            let c = quad.iter().fold([0.0, 0.0], |s, &k| [s[0] + xy[k][0] / 4.0, s[1] + xy[k][1] / 4.0]);
            for h in &holes {
                let (ox, oy) = ((c[0] - h.cx) / h.rx, (c[1] - h.cy) / h.ry);
                let inside = if h.round { ox * ox + oy * oy < 1.0 } else { ox.abs().max(oy.abs()) < 1.0 };
                if inside {
                    tags[q] = h.tag;
                }
            }
        }
        let active = tags.iter().map(|&t| t == TAG_SOLID).collect();
        Self { name: name.into(), origin, u, v, normal, a, b, n, xy, quads, tags, active, edge, holes, section, offset: 0 }
    }

    pub fn nodes(&self) -> usize {
        self.xy.len()
    }

    pub fn point(&self, x: f64, y: f64) -> [f64; 3] {
        add(self.origin, add(scale(self.u, x), scale(self.v, y)))
    }

    pub fn xyz(&self, node: usize) -> [f64; 3] {
        self.point(self.xy[node][0], self.xy[node][1])
    }

    /// Cell containing a panel point.
    fn cell(&self, x: f64, y: f64) -> (usize, f64, f64) {
        let n = self.n;
        let fx = x / self.a * n as f64;
        let fy = y / self.b * n as f64;
        let i = (fx.max(0.0) as usize).min(n - 1);
        let j = (fy.max(0.0) as usize).min(n - 1);
        (j * n + i, 2.0 * (fx - i as f64) - 1.0, 2.0 * (fy - j as f64) - 1.0)
    }

    /// Bilinear interpolation at a panel point; no nearest-node snapping.
    pub fn weights(&self, x: f64, y: f64) -> Result<([usize; 4], [f64; 4]), String> {
        let (q, xi, eta) = self.cell(x, y);
        if !self.active[q] {
            return Err(format!("brace endpoint intersects an opening in {}", self.name));
        }
        let n = self.n as f64;
        Ok((self.quads[q], shape(xi, eta, self.a / n, self.b / n).0))
    }

    pub fn is_solid_at(&self, x: f64, y: f64) -> bool {
        self.active[self.cell(x, y).0]
    }

    /// Distribute a mounted mass/load evenly over the cutout's structural rim.
    pub fn mount_weights(&self, tag: u32) -> Result<Vec<(usize, f64)>, String> {
        let mut solid = vec![false; self.nodes()];
        let mut cut = vec![false; self.nodes()];
        for (q, quad) in self.quads.iter().enumerate() {
            for &k in quad {
                if self.active[q] {
                    solid[k] = true;
                }
                if self.tags[q] == tag {
                    cut[k] = true;
                }
            }
        }
        let rim: Vec<usize> = (0..self.nodes()).filter(|&k| solid[k] && cut[k]).collect();
        if rim.is_empty() {
            let what = if driver_of(tag).is_some() { "radiator" } else { "excitation" };
            return Err(format!("{} {what} opening is unresolved; increase mesh divisions", self.name));
        }
        let w = 1.0 / rim.len() as f64;
        Ok(rim.into_iter().map(|k| (k, w)).collect())
    }

    /// Nodal areas (the unit-pressure load on `w`), zero in openings.
    pub fn nodal_area(&self) -> Vec<f64> {
        let cell = self.a * self.b / (self.n * self.n) as f64;
        let mut area = vec![0.0; self.nodes()];
        for (q, quad) in self.quads.iter().enumerate() {
            if self.active[q] {
                for &k in quad {
                    area[k] += cell / 4.0;
                }
            }
        }
        area
    }
}
