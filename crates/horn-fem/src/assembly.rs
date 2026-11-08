//! Global stiffness and mass of the panels plus tie braces, shelf
//! junctions and point masses. Port of `plate_fem.Assembly`, with the
//! stiffness and mass kept as triplets tagged by loss / energy group so
//! per-panel energies and modal loss factors can be formed afterwards.

use crate::element::element;
use crate::panel::{cross, dot, Panel};
use crate::settings::Support;

/// A sparse symmetric matrix as (row, col, value) triplets (duplicates add).
#[derive(Debug, Clone, Default)]
pub struct Triplets {
    pub rows: Vec<usize>,
    pub cols: Vec<usize>,
    pub vals: Vec<f64>,
    /// Group (panel index, or a brace / shelf group) of each entry.
    pub groups: Vec<usize>,
}

impl Triplets {
    pub fn push(&mut self, r: usize, c: usize, v: f64, g: usize) {
        self.rows.push(r);
        self.cols.push(c);
        self.vals.push(v);
        self.groups.push(g);
    }

    /// `scale · x xᵀ` for a sparse vector `x`.
    pub fn outer(&mut self, x: &[(usize, f64)], y: &[(usize, f64)], scale: f64, g: usize) {
        for &(i, a) in x {
            for &(j, b) in y {
                self.push(i, j, scale * a * b, g);
            }
        }
    }

    pub fn len(&self) -> usize {
        self.vals.len()
    }

    pub fn is_empty(&self) -> bool {
        self.vals.is_empty()
    }
}

/// Compressed sparse rows restricted to the free DOFs, for products.
#[derive(Debug, Clone)]
pub struct Csr {
    pub n: usize,
    pub ptr: Vec<usize>,
    pub idx: Vec<usize>,
    pub val: Vec<f64>,
}

impl Csr {
    /// Rows/cols mapped through `map` (None drops the entry); duplicates summed.
    pub fn from_triplets(t: &Triplets, n: usize, map: &[Option<usize>], keep: impl Fn(usize) -> bool) -> Csr {
        let mut entries: Vec<(usize, usize, f64)> = Vec::with_capacity(t.len());
        for k in 0..t.len() {
            if !keep(t.groups[k]) {
                continue;
            }
            if let (Some(r), Some(c)) = (map[t.rows[k]], map[t.cols[k]]) {
                entries.push((r, c, t.vals[k]));
            }
        }
        entries.sort_unstable_by_key(|e| (e.0, e.1));
        let mut ptr = vec![0; n + 1];
        let mut idx = Vec::with_capacity(entries.len());
        let mut val: Vec<f64> = Vec::with_capacity(entries.len());
        let mut last = (usize::MAX, usize::MAX);
        for (r, c, v) in entries {
            if (r, c) == last {
                *val.last_mut().unwrap() += v;
            } else {
                idx.push(c);
                val.push(v);
                ptr[r + 1] += 1;
                last = (r, c);
            }
        }
        for r in 0..n {
            ptr[r + 1] += ptr[r];
        }
        Csr { n, ptr, idx, val }
    }

    pub fn mul(&self, x: &[f64], y: &mut [f64]) {
        for r in 0..self.n {
            let mut s = 0.0;
            for k in self.ptr[r]..self.ptr[r + 1] {
                s += self.val[k] * x[self.idx[k]];
            }
            y[r] = s;
        }
    }

    pub fn quad(&self, x: &[f64], y: &[f64]) -> f64 {
        let mut s = 0.0;
        for r in 0..self.n {
            let mut row = 0.0;
            for k in self.ptr[r]..self.ptr[r + 1] {
                row += self.val[k] * y[self.idx[k]];
            }
            s += x[r] * row;
        }
        s
    }

    pub fn to_dense(&self) -> Vec<f64> {
        let mut d = vec![0.0; self.n * self.n];
        for r in 0..self.n {
            for k in self.ptr[r]..self.ptr[r + 1] {
                d[self.idx[k] * self.n + r] += self.val[k];
            }
        }
        d
    }
}

/// Loss / energy groups beyond the panels (braces, shelf joints) start here.
pub const FIRST_EXTRA_GROUP: usize = 1000;

pub struct Assembly {
    pub panels: Vec<Panel>,
    /// The first `walls` panels are cabinet walls; the rest are shelves.
    pub walls: usize,
    pub ndof: usize,
    pub k: Triplets,
    pub m: Triplets,
    /// Loss factor per group (panels first, then extra groups by id).
    pub group_loss: Vec<(usize, f64)>,
    /// Unit-pressure load on the walls' `w` DOFs (nodal areas).
    pub pressure: Vec<f64>,
    /// Mounting weights of each driver slot's basket, in slot order.
    pub mounts: Vec<Vec<f64>>,
    /// Extra excitation mounting weights.
    pub ex_mount: Vec<Vec<f64>>,
    pub fixed: Vec<bool>,
    pub brace_mass: f64,
    pub brace_volume: f64,
    next_group: usize,
}

impl Assembly {
    /// Assemble walls and shelves (`walls` = number of wall panels). Shelf
    /// edges are pinned; wall edges follow `support`.
    pub fn new(mut panels: Vec<Panel>, walls: usize, support: Support, joint_stiffness: f64) -> Self {
        let ndof: usize = panels.iter().map(|p| 3 * p.nodes()).sum();
        let mut k = Triplets::default();
        let mut m = Triplets::default();
        let mut pressure = vec![0.0; ndof];
        let mut fixed = vec![false; ndof];
        let mut group_loss = Vec::new();
        let mut off = 0;
        for (pi, panel) in panels.iter_mut().enumerate() {
            panel.offset = off;
            group_loss.push((pi, panel.section.loss_factor));
            let n = panel.n as f64;
            let (ke, me, fe) = element(panel.a / n, panel.b / n, &panel.section);
            let mut used = vec![false; panel.nodes()];
            for (q, quad) in panel.quads.iter().enumerate() {
                if !panel.active[q] {
                    continue;
                }
                let ids: Vec<usize> = quad.iter().flat_map(|&node| (0..3).map(move |d| off + 3 * node + d)).collect();
                for &node in quad {
                    used[node] = true;
                }
                for i in 0..12 {
                    for j in 0..12 {
                        k.push(ids[i], ids[j], ke[i][j], pi);
                        m.push(ids[i], ids[j], me[i][j], pi);
                    }
                    if pi < walls {
                        pressure[ids[i]] += fe[i];
                    }
                }
            }
            let shelf = pi >= walls;
            for node in 0..panel.nodes() {
                let d = off + 3 * node;
                if !used[node] || (panel.edge[node] && !shelf && support == Support::Clamped) {
                    fixed[d] = true;
                    fixed[d + 1] = true;
                    fixed[d + 2] = true;
                } else if panel.edge[node] {
                    fixed[d] = true;
                    if shelf || support != Support::Elastic {
                        continue;
                    }
                    // Rotation springs along the perimeter, N m / rad / m.
                    let [x, y] = panel.xy[node];
                    let on_x = x == 0.0 || x == panel.a;
                    let on_y = y == 0.0 || y == panel.b;
                    let mut length = if on_x { panel.b / n } else { 0.0 };
                    length += if on_y { panel.a / n } else { 0.0 };
                    if on_x && on_y {
                        length *= 0.5;
                    }
                    for r in [d + 1, d + 2] {
                        k.push(r, r, joint_stiffness * length, pi);
                    }
                }
            }
            off += 3 * panel.nodes();
        }
        Self {
            panels,
            walls,
            ndof,
            k,
            m,
            group_loss,
            pressure,
            mounts: vec![],
            ex_mount: vec![],
            fixed,
            brace_mass: 0.0,
            brace_volume: 0.0,
            next_group: FIRST_EXTRA_GROUP,
        }
    }

    /// A new loss group for brace-like members (returns its id).
    pub fn group(&mut self, loss: f64) -> usize {
        let g = self.next_group;
        self.next_group += 1;
        self.group_loss.push((g, loss));
        g
    }

    /// Mounting weights (on `w`) plus a lumped mass spread over them.
    pub fn mount_vector(&mut self, panel: usize, tag: u32, mass: f64) -> Result<Vec<f64>, String> {
        let p = &self.panels[panel];
        let rim = p.mount_weights(tag)?;
        let mut v = vec![0.0; self.ndof];
        for &(node, w) in &rim {
            let d = p.offset + 3 * node;
            v[d] = w;
            self.m.push(d, d, mass * w, panel);
        }
        Ok(v)
    }

    /// Sparse `w` interpolation vector at a panel point.
    pub fn w_vector(&self, panel: usize, x: f64, y: f64) -> Result<Vec<(usize, f64)>, String> {
        let p = &self.panels[panel];
        let (nodes, w) = p.weights(x, y)?;
        Ok(nodes.iter().zip(w).map(|(&k, w)| (p.offset + 3 * k, w)).collect())
    }

    /// Rotation of the panel about the global direction `e` at a panel
    /// point, as a sparse functional of the slope DOFs: ω·e = g·(n × e)
    /// with the slope vector g = θu u + θv v.
    pub fn rotation_vector(&self, panel: usize, x: f64, y: f64, e: [f64; 3]) -> Result<Vec<(usize, f64)>, String> {
        let p = &self.panels[panel];
        let (nodes, w) = p.weights(x, y)?;
        let ne = cross(p.normal, e);
        let (cu, cv) = (dot(p.u, ne), dot(p.v, ne));
        let mut out = Vec::with_capacity(8);
        for (&k, w) in nodes.iter().zip(w) {
            out.push((p.offset + 3 * k + 1, w * cu));
            out.push((p.offset + 3 * k + 2, w * cv));
        }
        Ok(out)
    }

    /// Axial tie between opposing walls: extension = w_a + w_b (outward
    /// normals face away from each other). Consistent bar mass.
    pub fn add_tie(&mut self, a: &[(usize, f64)], b: &[(usize, f64)], stiffness: f64, mass: f64, group: usize) {
        let ext: Vec<(usize, f64)> = a.iter().chain(b).copied().collect();
        self.k.outer(&ext, &ext, stiffness, group);
        self.m.outer(a, a, mass / 3.0, group);
        self.m.outer(b, b, mass / 3.0, group);
        self.m.outer(a, b, -mass / 6.0, group);
        self.m.outer(b, a, -mass / 6.0, group);
    }

    /// Port of `Assembly.add_brace`.
    #[allow(clippy::too_many_arguments)]
    pub fn add_brace(&mut self, p1: usize, p2: usize, x: f64, y: f64, area: f64, length: f64, young: f64, density: f64, group: usize) -> Result<(), String> {
        let a = self.w_vector(p1, x, y)?;
        let b = self.w_vector(p2, x, y)?;
        let mass = density * area * length;
        self.add_tie(&a, &b, young * area / length, mass, group);
        self.brace_mass += mass;
        self.brace_volume += area * length;
        Ok(())
    }

    /// Penalty `k (x − y)(x − y)ᵀ` tying two linear functionals.
    pub fn add_penalty(&mut self, x: &[(usize, f64)], y: &[(usize, f64)], k: f64, group: usize) {
        let d: Vec<(usize, f64)> = x.iter().copied().chain(y.iter().map(|&(i, v)| (i, -v))).collect();
        self.k.outer(&d, &d, k, group);
    }

    /// Free DOF numbering: map[full] = Some(free index).
    pub fn free_map(&self) -> (Vec<usize>, Vec<Option<usize>>) {
        let free: Vec<usize> = (0..self.ndof).filter(|&d| !self.fixed[d]).collect();
        let mut map = vec![None; self.ndof];
        for (i, &d) in free.iter().enumerate() {
            map[d] = Some(i);
        }
        (free, map)
    }

    pub fn loss_of(&self, group: usize) -> f64 {
        self.group_loss.iter().find(|g| g.0 == group).map(|g| g.1).unwrap_or(0.0)
    }
}
