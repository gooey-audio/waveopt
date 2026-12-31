//! Real midrange ports: a duct cut through the horn wall into a chamber
//! closed by the cone.
//!
//! The port patch that `mid::mark_ports` selects is removed from the wall.
//! Its outline is carried into the solid along one direction `d` (the
//! patch's mean normal, away from the horn air) to a plane: that prism is
//! the duct. The plane sits so that the duct's volume is its cross-section
//! times `duct_mm` whatever the wall's curvature. From there the outline
//! steps out, scaled about the port centre to `expand` times the area, and
//! runs `depth_mm` further to a second plane: the chamber. A flat cone
//! closes it and is the only surface tagged `TAG_MID`.
//!
//! Every new surface is a strip between two rows of vertices, zipped so
//! that it continues the winding of the wall it joins. The result is a
//! conforming, watertight mesh that passes the solver's closed-surface
//! check; nothing relies on `allow_open_edges`.
//!
//! The cavity is checked against the body it is cut into: every new vertex
//! has to lie inside the solid, clear of the outer shell and the rear face,
//! clear of the horn wall beyond the duct, and clear of the mirror planes
//! it does not sit on.

use std::collections::HashMap;

use anyhow::{bail, Result};
use horn_mesh::waveguide_mesh::TAG_ENCLOSURE;

use crate::bem::Model;
use crate::entry::Horn;
use crate::mid::{mark_ports, Built, Chamber, Ports, TAG_MID};

/// Walls of the duct and the chamber (rigid).
pub const TAG_CAVITY: u32 = 9;

/// A vertex this close to a mirror plane is on it (m).
const ON_PLANE: f64 = 1e-9;
/// Least solid between the cavity and the outer shell or the rear face (m).
const SHELL_GAP: f64 = 6e-3;
/// Least solid between a cavity and its mirror image (m).
const MIRROR_GAP: f64 = 6e-3;

type V3 = [f64; 3];

fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn add(a: V3, b: V3) -> V3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}
fn mul(a: V3, s: f64) -> V3 {
    [a[0] * s, a[1] * s, a[2] * s]
}
fn dot(a: V3, b: V3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
fn cross(a: V3, b: V3) -> V3 {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}
fn norm(a: V3) -> f64 {
    dot(a, a).sqrt()
}
fn unit(a: V3) -> V3 {
    mul(a, 1.0 / norm(a))
}

/// A row of vertices along the port outline. `par` runs 0..1 along it. A
/// closed outline repeats its first vertex at the end.
#[derive(Clone)]
struct Strip {
    ids: Vec<u32>,
    par: Vec<f64>,
}

/// Triangles between row `a` and the next row `b`, wound so that `a` is
/// traversed forwards: (a_i, a_i+1, b_j) and (a_i, b_j+1, b_j). The far row
/// is then traversed backwards, so the next strip continues from it the
/// same way.
fn zip(a: &Strip, b: &Strip, tag: u32, tris: &mut Vec<[u32; 3]>, tags: &mut Vec<u32>) {
    let (mut i, mut j) = (0, 0);
    while i + 1 < a.ids.len() || j + 1 < b.ids.len() {
        let forward = if i + 1 >= a.ids.len() {
            false
        } else if j + 1 >= b.ids.len() {
            true
        } else {
            a.par[i + 1] <= b.par[j + 1] + 1e-12
        };
        let t = if forward {
            i += 1;
            [a.ids[i - 1], a.ids[i], b.ids[j]]
        } else {
            j += 1;
            [a.ids[i], b.ids[j], b.ids[j - 1]]
        };
        if t[0] != t[1] && t[1] != t[2] && t[0] != t[2] {
            tris.push(t);
            tags.push(tag);
        }
    }
}

/// Layers along a wall of length `len` at element size `h`: at least two, so
/// a thin gap is never spanned by a single element, unless it is under 4 mm.
fn layers(len: f64, h: f64) -> usize {
    if len < 4e-3 {
        1
    } else {
        ((len / h).ceil() as usize).max(2)
    }
}

/// The local frame of a port: `d` into the solid, `e1` along the horn in the
/// port's plane, `e2` across it, origin at the port centre.
struct Frame {
    origin: V3,
    e1: V3,
    e2: V3,
    d: V3,
}

impl Frame {
    fn local(&self, p: V3) -> V3 {
        let r = sub(p, self.origin);
        [dot(r, self.e1), dot(r, self.e2), dot(r, self.d)]
    }
    fn global(&self, q: [f64; 2], h: f64) -> V3 {
        add(self.origin, add(add(mul(self.e1, q[0]), mul(self.e2, q[1])), mul(self.d, h)))
    }
}

/// What a cut produced, for the fit check and the row.
pub struct Cut {
    pub model: Model,
    /// Index of the first new vertex, and of the first vertex beyond the duct.
    first_new: usize,
    first_chamber: usize,
    /// One port: cross-section square to the duct axis, cone area (m²), duct and chamber volume (m³).
    pub duct_area: f64,
    pub cone_area: f64,
    pub duct_volume: f64,
    pub chamber_volume: f64,
    /// Element size used in the cavity (m).
    pub h: f64,
    /// Which mirror plane the port sits on: x = 0, y = 0.
    on_x: bool,
    on_y: bool,
    duct_len: f64,
}

/// Every directed edge needs its reverse, or lies on a mirror plane.
pub fn check_closed(m: &Model) -> Result<()> {
    let mut edges: HashMap<(u32, u32), usize> = HashMap::new();
    for (i, t) in m.triangles.iter().enumerate() {
        for k in 0..3 {
            let e = (t[k], t[(k + 1) % 3]);
            if edges.insert(e, i).is_some() {
                bail!("edge {e:?} is used twice in the same direction (triangle {i})");
            }
        }
    }
    for (&(a, b), &i) in &edges {
        if edges.contains_key(&(b, a)) {
            continue;
        }
        let (p, q) = (m.vertices[a as usize], m.vertices[b as usize]);
        let on = |k: usize| p[k].abs() < ON_PLANE && q[k].abs() < ON_PLANE;
        if !(on(0) || on(1)) {
            bail!("open edge ({a}, {b}) of triangle {i} at {p:?}");
        }
    }
    Ok(())
}

/// Volume of the solid in the reduced model (m³), by the divergence theorem
/// on z: the open faces lie on the planes x = 0 and y = 0, where n_z = 0.
pub fn reduced_volume(m: &Model) -> f64 {
    let mut v = 0.0;
    for t in &m.triangles {
        let (a, b, c) = (m.vertices[t[0] as usize], m.vertices[t[1] as usize], m.vertices[t[2] as usize]);
        let n = cross(sub(b, a), sub(c, a));
        v += 0.5 * n[2] * (a[2] + b[2] + c[2]) / 3.0;
    }
    v
}

/// Cut the patch tagged `TAG_MID` out of `model` and build the duct, the
/// chamber and the cone behind it.
pub fn cut(model: &Model, ch: &Chamber) -> Result<Cut> {
    let (duct_len, depth) = (ch.duct_mm * 1e-3, ch.depth_mm * 1e-3);
    if !(duct_len >= 2e-3 && depth >= 2e-3) {
        bail!("duct {} mm and chamber {} mm have to be at least 2 mm", ch.duct_mm, ch.depth_mm);
    }
    if !(1.0..=40.0).contains(&ch.expand) {
        bail!("expand {} outside 1..40", ch.expand);
    }
    let patch: Vec<usize> = (0..model.triangles.len()).filter(|&i| model.tags[i] == TAG_MID).collect();
    let vert = |i: u32| model.vertices[i as usize];
    let on = |i: u32, k: usize| vert(i)[k].abs() < ON_PLANE;

    // Outline: edges of the patch with no patch triangle on the other side, mirror planes excepted.
    let mut edges: HashMap<(u32, u32), usize> = HashMap::new();
    for &i in &patch {
        let t = model.triangles[i];
        for k in 0..3 {
            edges.insert((t[k], t[(k + 1) % 3]), i);
        }
    }
    let (mut on_x, mut on_y) = (false, false);
    let mut next: HashMap<u32, u32> = HashMap::new();
    let mut n_outline = 0;
    for &(a, b) in edges.keys() {
        if edges.contains_key(&(b, a)) {
            continue;
        }
        if on(a, 0) && on(b, 0) {
            on_x = true;
        } else if on(a, 1) && on(b, 1) {
            on_y = true;
        } else {
            if next.insert(a, b).is_some() {
                bail!("the port outline pinches at a vertex; change its size slightly");
            }
            n_outline += 1;
        }
    }
    if on_x && on_y {
        bail!("the port reaches both mirror planes");
    }
    let closed = !(on_x || on_y);
    let start = if closed {
        *next.keys().min().ok_or_else(|| anyhow::anyhow!("the port has no outline"))?
    } else {
        let ends: std::collections::HashSet<u32> = next.values().copied().collect();
        let mut starts = next.keys().filter(|a| !ends.contains(a));
        let s = *starts.next().ok_or_else(|| anyhow::anyhow!("the port outline does not start on its mirror plane"))?;
        if starts.next().is_some() {
            bail!("the port outline is in several pieces");
        }
        s
    };
    let mut loop_ids = vec![start];
    while let Some(&b) = next.get(loop_ids.last().unwrap()) {
        loop_ids.push(b);
        if b == start || loop_ids.len() > n_outline + 1 {
            break;
        }
    }
    if loop_ids.len() != n_outline + 1 || (closed && *loop_ids.last().unwrap() != start) {
        bail!("the port outline is in several pieces");
    }
    if !closed {
        let k = if on_x { 0 } else { 1 };
        if !(on(loop_ids[0], k) && on(*loop_ids.last().unwrap(), k)) {
            bail!("the port outline does not end on its mirror plane");
        }
    }

    // Frame. A port on a mirror plane is half in the model: its normal and centre lie in that plane.
    let mut area_vec = [0.0; 3];
    let mut centre = [0.0; 3];
    let mut area = 0.0;
    let tri_area_vec = |i: usize| -> V3 {
        let t = model.triangles[i];
        mul(cross(sub(vert(t[1]), vert(t[0])), sub(vert(t[2]), vert(t[0]))), 0.5)
    };
    for &i in &patch {
        let a = tri_area_vec(i);
        area_vec = add(area_vec, a);
        centre = add(centre, mul(model.centroid(i), norm(a)));
        area += norm(a);
    }
    centre = mul(centre, 1.0 / area);
    for (k, flag) in [(0, on_x), (1, on_y)] {
        if flag {
            area_vec[k] = 0.0;
            centre[k] = 0.0;
        }
    }
    let d = mul(unit(area_vec), -1.0);
    let z = [0.0, 0.0, 1.0];
    let along = sub(z, mul(d, dot(z, d)));
    if norm(along) < 0.2 {
        bail!("the port faces along the horn axis");
    }
    let e1 = unit(along);
    let mut e2 = cross(d, e1);
    for (k, flag) in [(0, on_x), (1, on_y)] {
        // The frame of a port on a mirror plane: d and e1 in the plane, e2 square to it.
        if flag {
            e2 = [0.0; 3];
            e2[k] = if cross(d, e1)[k] >= 0.0 { 1.0 } else { -1.0 };
        }
    }
    let frame = Frame { origin: centre, e1, e2, d };

    // Cross-section square to the duct axis, and the mean depth of the patch below the origin.
    let (mut a_proj, mut h_mean, mut h_max) = (0.0, 0.0, f64::NEG_INFINITY);
    for &i in &patch {
        let a = tri_area_vec(i);
        let facing = -dot(a, d);
        if facing < 0.1 * norm(a) {
            bail!("the port wraps too far round the wall for one straight duct");
        }
        a_proj += facing;
        h_mean += facing * frame.local(model.centroid(i))[2];
        for &v in &model.triangles[i] {
            h_max = h_max.max(frame.local(vert(v))[2]);
        }
    }
    h_mean /= a_proj;
    let copies = if closed { 1.0 } else { 2.0 };
    let duct_area = a_proj * copies;
    let h1 = h_mean + duct_len;
    let h2 = h1 + depth;
    if h1 - h_max < (0.4 * duct_len).max(1.5e-3) {
        bail!("the wall curves {:.1} mm into a {:.1} mm duct; lengthen the duct or narrow the port", (h_max - h_mean) * 1e3, ch.duct_mm);
    }

    // The outline in the port's plane, and how far along it each vertex is.
    let n = loop_ids.len();
    let q: Vec<[f64; 2]> = loop_ids.iter().map(|&i| frame.local(vert(i))).map(|l| [l[0], l[1]]).collect();
    let hk: Vec<f64> = loop_ids.iter().map(|&i| frame.local(vert(i))[2]).collect();
    let seg: Vec<f64> = (1..n).map(|k| (q[k][0] - q[k - 1][0]).hypot(q[k][1] - q[k - 1][1])).collect();
    let total: f64 = seg.iter().sum();
    let mut par = vec![0.0; n];
    for k in 1..n {
        par[k] = par[k - 1] + seg[k - 1] / total;
    }
    par[n - 1] = 1.0;
    // The step and the cone scale the outline about the centre: it has to be seen whole from there.
    let turn: Vec<f64> = (1..n).map(|k| q[k - 1][0] * q[k][1] - q[k - 1][1] * q[k][0]).collect();
    let sign = turn.iter().sum::<f64>().signum();
    if turn.iter().any(|t| t * sign <= 1e-9 * total * total) {
        bail!("the port outline is too ragged to scale about its centre; change its size slightly");
    }

    let h = if ch.h_mm > 0.0 { ch.h_mm * 1e-3 } else { (total / (n - 1) as f64).min(6e-3) };
    let mut vertices = model.vertices.clone();
    let first_new = vertices.len();
    let mut tris: Vec<[u32; 3]> = Vec::new();
    let mut tags: Vec<u32> = Vec::new();
    // A row of new vertices at in-plane points `pts` and depths `hs`.
    let row = |pts: &[[f64; 2]], hs: &dyn Fn(usize) -> f64, par: &[f64], vertices: &mut Vec<V3>| -> Strip {
        let m = pts.len();
        let last = if closed { m - 1 } else { m };
        let mut ids: Vec<u32> = (0..last)
            .map(|k| {
                vertices.push(frame.global(pts[k], hs(k)));
                (vertices.len() - 1) as u32
            })
            .collect();
        if closed {
            ids.push(ids[0]);
        }
        Strip { ids, par: par.to_vec() }
    };

    // Duct: from the wall outline straight along d to the plane h1.
    let mut prev = Strip { ids: loop_ids.clone(), par: par.clone() };
    let n_duct = layers(h1 - hk.iter().sum::<f64>() / n as f64, h);
    for j in 1..=n_duct {
        let f = j as f64 / n_duct as f64;
        let r = row(&q, &|k| hk[k] + (h1 - hk[k]) * f, &par, &mut vertices);
        zip(&prev, &r, TAG_CAVITY, &mut tris, &mut tags);
        prev = r;
    }
    let first_chamber = vertices.len();

    // Step out to the chamber outline, refined where scaling stretched its edges.
    let s = ch.expand.sqrt();
    let (mut cq, mut cpar) = (q.clone(), par.clone());
    if ch.expand > 1.0 + 1e-9 {
        let reach = q.iter().map(|p| p[0].hypot(p[1])).fold(0.0, f64::max);
        let n_step = (((s - 1.0) * reach / h).ceil() as usize).max(1);
        for j in 1..n_step {
            let f = 1.0 + (s - 1.0) * j as f64 / n_step as f64;
            let pts: Vec<[f64; 2]> = q.iter().map(|p| [p[0] * f, p[1] * f]).collect();
            let r = row(&pts, &|_| h1, &par, &mut vertices);
            zip(&prev, &r, TAG_CAVITY, &mut tris, &mut tags);
            prev = r;
        }
        cq.clear();
        cpar.clear();
        for k in 0..n {
            let p = [q[k][0] * s, q[k][1] * s];
            if k > 0 {
                let a = [q[k - 1][0] * s, q[k - 1][1] * s];
                let pieces = ((s * seg[k - 1] / (1.25 * h)).ceil() as usize).max(1);
                for i in 1..pieces {
                    let f = i as f64 / pieces as f64;
                    cq.push([a[0] + (p[0] - a[0]) * f, a[1] + (p[1] - a[1]) * f]);
                    cpar.push(par[k - 1] + (par[k] - par[k - 1]) * f);
                }
            }
            cq.push(p);
            cpar.push(par[k]);
        }
        let r = row(&cq, &|_| h1, &cpar, &mut vertices);
        zip(&prev, &r, TAG_CAVITY, &mut tris, &mut tags);
        prev = r;
    }

    // Chamber walls down to the plane h2.
    let n_chamber = layers(depth, h);
    for j in 1..=n_chamber {
        let hh = h1 + depth * j as f64 / n_chamber as f64;
        let r = row(&cq, &|_| hh, &cpar, &mut vertices);
        zip(&prev, &r, TAG_CAVITY, &mut tris, &mut tags);
        prev = r;
    }

    // Cone: rings shrinking to the centre, each with fewer vertices.
    let m = cq.len();
    let reach = cq.iter().map(|p| p[0].hypot(p[1])).sum::<f64>() / m as f64;
    let rings = ((reach / h).round() as usize).max(1);
    let at = |p: f64| -> [f64; 2] {
        let k = (1..m).find(|&k| cpar[k] >= p).unwrap_or(m - 1);
        let f = if cpar[k] > cpar[k - 1] { (p - cpar[k - 1]) / (cpar[k] - cpar[k - 1]) } else { 0.0 };
        [cq[k - 1][0] + (cq[k][0] - cq[k - 1][0]) * f, cq[k - 1][1] + (cq[k][1] - cq[k - 1][1]) * f]
    };
    let mut count = m - 1;
    for j in 1..rings {
        let f = 1.0 - j as f64 / rings as f64;
        count = (((m - 1) as f64 * f).round() as usize).clamp(if closed { 4 } else { 2 }, count);
        let rpar: Vec<f64> = (0..=count).map(|i| i as f64 / count as f64).collect();
        let pts: Vec<[f64; 2]> = rpar.iter().map(|&p| at(p)).map(|p| [p[0] * f, p[1] * f]).collect();
        let r = row(&pts, &|_| h2, &rpar, &mut vertices);
        zip(&prev, &r, TAG_MID, &mut tris, &mut tags);
        prev = r;
    }
    vertices.push(frame.global([0.0, 0.0], h2));
    let pole = Strip { ids: vec![(vertices.len() - 1) as u32], par: vec![0.0] };
    zip(&prev, &pole, TAG_MID, &mut tris, &mut tags);

    // The wall without the patch, plus the cavity.
    let mut triangles: Vec<[u32; 3]> = Vec::with_capacity(model.triangles.len() + tris.len());
    let mut all_tags: Vec<u32> = Vec::with_capacity(triangles.capacity());
    for i in 0..model.triangles.len() {
        if model.tags[i] != TAG_MID {
            triangles.push(model.triangles[i]);
            all_tags.push(model.tags[i]);
        }
    }
    triangles.extend(tris);
    all_tags.extend(tags);
    let out = Model { vertices, triangles, tags: all_tags, symmetry: model.symmetry };
    check_closed(&out)?;
    let cone_area = duct_area * if ch.expand > 1.0 + 1e-9 { ch.expand } else { 1.0 };
    Ok(Cut { model: out, first_new, first_chamber, duct_area, cone_area, duct_volume: duct_area * duct_len, chamber_volume: cone_area * depth, h, on_x, on_y, duct_len })
}

/// Solid angle of triangle (a, b, c) seen from the origin (van Oosterom and Strackee).
fn solid_angle(a: V3, b: V3, c: V3) -> f64 {
    let (la, lb, lc) = (norm(a), norm(b), norm(c));
    let num = dot(a, cross(b, c));
    let den = la * lb * lc + dot(a, b) * lc + dot(a, c) * lb + dot(b, c) * la;
    2.0 * num.atan2(den)
}

/// How many times the closed body winds round `p`: 1 inside the solid, 0 in the air.
/// The mirror images are folded onto the reduced model by reflecting `p`.
pub fn winding(body: &Model, p: V3) -> f64 {
    let mut w = 0.0;
    for (sx, sy) in [(1.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)] {
        let r = [p[0] * sx, p[1] * sy, p[2]];
        for t in &body.triangles {
            w += solid_angle(sub(body.vertices[t[0] as usize], r), sub(body.vertices[t[1] as usize], r), sub(body.vertices[t[2] as usize], r));
        }
    }
    w / (4.0 * std::f64::consts::PI)
}

/// Distance from `p` to triangle (a, b, c).
fn point_triangle(p: V3, a: V3, b: V3, c: V3) -> f64 {
    let (ab, ac, ap) = (sub(b, a), sub(c, a), sub(p, a));
    let (d1, d2) = (dot(ab, ap), dot(ac, ap));
    if d1 <= 0.0 && d2 <= 0.0 {
        return norm(ap);
    }
    let bp = sub(p, b);
    let (d3, d4) = (dot(ab, bp), dot(ac, bp));
    if d3 >= 0.0 && d4 <= d3 {
        return norm(bp);
    }
    let vc = d1 * d4 - d3 * d2;
    if vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0 {
        return norm(sub(ap, mul(ab, d1 / (d1 - d3))));
    }
    let cp = sub(p, c);
    let (d5, d6) = (dot(ab, cp), dot(ac, cp));
    if d6 >= 0.0 && d5 <= d6 {
        return norm(cp);
    }
    let vb = d5 * d2 - d1 * d6;
    if vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0 {
        return norm(sub(ap, mul(ac, d2 / (d2 - d6))));
    }
    let va = d3 * d6 - d5 * d4;
    if va <= 0.0 && (d4 - d3) >= 0.0 && (d5 - d6) >= 0.0 {
        let w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return norm(sub(p, add(b, mul(sub(c, b), w))));
    }
    let denom = 1.0 / (va + vb + vc);
    let (v, w) = (vb * denom, vc * denom);
    norm(sub(p, add(a, add(mul(ab, v), mul(ac, w)))))
}

/// Least distance from `p` to the triangles of `body` that pass `keep`, mirror images included.
fn clearance(body: &Model, p: V3, keep: impl Fn(usize) -> bool) -> f64 {
    let mut best = f64::INFINITY;
    for (sx, sy) in [(1.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)] {
        let r = [p[0] * sx, p[1] * sy, p[2]];
        for (i, t) in body.triangles.iter().enumerate() {
            if keep(i) {
                best = best.min(point_triangle(r, body.vertices[t[0] as usize], body.vertices[t[1] as usize], body.vertices[t[2] as usize]));
            }
        }
    }
    best
}

/// Does the cavity stay inside the body it was cut from? `body` is the model
/// before the cut, the patch still tagged `TAG_MID`.
pub fn check_fit(body: &Model, cut: &Cut) -> Result<()> {
    let wall_gap = (0.5 * cut.duct_len).max(2.5e-3);
    for (i, &p) in cut.model.vertices.iter().enumerate().skip(cut.first_new) {
        if winding(body, p) < 0.5 {
            bail!("the cavity leaves the solid at ({:.0}, {:.0}, {:.0}) mm; the wall is too thin for it (thicken it with --wall-mm, or --rear-mm behind the throat)", p[0] * 1e3, p[1] * 1e3, p[2] * 1e3);
        }
        let shell = clearance(body, p, |t| body.tags[t] == TAG_ENCLOSURE);
        if shell < SHELL_GAP {
            bail!("the cavity comes within {:.1} mm of the outer shell or the rear face (needs {:.0} mm; thicken the wall with --wall-mm, or --rear-mm behind the throat)", shell * 1e3, SHELL_GAP * 1e3);
        }
        for (k, on) in [(0, cut.on_x), (1, cut.on_y)] {
            if !on && p[k] < 0.5 * MIRROR_GAP {
                bail!("the cavity comes within {:.1} mm of its mirror image", 2.0 * p[k] * 1e3);
            }
        }
        if i >= cut.first_chamber {
            let wall = clearance(body, p, |t| body.tags[t] != TAG_ENCLOSURE && body.tags[t] != TAG_MID);
            if wall < wall_gap {
                bail!("the chamber comes within {:.1} mm of the horn wall (needs {:.1} mm); lengthen the duct or shrink the chamber", wall * 1e3, wall_gap * 1e3);
            }
        }
    }
    Ok(())
}

pub fn build(horn: &Horn, ports: &Ports, chamber: &Chamber) -> Result<Built> {
    let (marked, port_area, wall_fraction, n_ports) = mark_ports(horn, ports)?;
    let c = cut(&marked, chamber)?;
    check_fit(&marked, &c)?;
    let depth = horn.design.depth * 1e-3;
    let new = &c.model.vertices[c.first_new..];
    let z_min = new.iter().map(|p| p[2] + depth).fold(f64::INFINITY, f64::min);
    let r_max = new.iter().map(|p| p[0].hypot(p[1])).fold(0.0, f64::max);
    Ok(Built {
        model: c.model,
        geometry: "real",
        port_area,
        wall_fraction,
        n_ports,
        duct_volume: c.duct_volume,
        chamber_volume: c.chamber_volume,
        duct_area: c.duct_area,
        cone_area: c.cone_area,
        cavity_h: c.h,
        cavity_z_min: z_min,
        cavity_r_max: r_max,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mid::{load_horn, Chamber, Ports};
    use horn_bem::Symmetry;

    fn horn(wall: f64) -> Horn {
        let points = std::path::Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/../../web/public/findings/wgs3/fs-points.json"));
        load_horn(points, "fs-EL-La039", [4.5, 9.0, 22.0, 45.0], wall, 0.0).unwrap()
    }

    #[test]
    fn zip_keeps_the_winding_between_rows_of_different_length() {
        // A square of 4 edges zipped to a square of 2 edges, both closed: every interior edge is shared once each way.
        let a = Strip { ids: vec![0, 1, 2, 3, 0], par: vec![0.0, 0.25, 0.5, 0.75, 1.0] };
        let b = Strip { ids: vec![4, 5, 4], par: vec![0.0, 0.5, 1.0] };
        let (mut tris, mut tags) = (vec![], vec![]);
        zip(&a, &b, 1, &mut tris, &mut tags);
        assert_eq!(tris.len(), 6);
        let mut edges = std::collections::HashSet::new();
        for t in &tris {
            for k in 0..3 {
                assert!(edges.insert((t[k], t[(k + 1) % 3])), "edge used twice in one direction");
            }
        }
        // Row a forwards, row b backwards, everything else paired.
        for (x, y) in [(0, 1), (1, 2), (2, 3), (3, 0), (5, 4), (4, 5)] {
            assert!(edges.contains(&(x, y)));
        }
        let open = edges.iter().filter(|&&(x, y)| !edges.contains(&(y, x))).count();
        assert_eq!(open, 4, "only row a is left open: row b's two edges pair with each other");
    }

    #[test]
    fn winding_tells_solid_from_air() {
        let h = horn(0.0);
        let depth = h.design.depth * 1e-3;
        // On the axis in the horn: air. Just behind the throat plane, off the axis: solid.
        assert!(winding(&h.model, [0.0, 0.0, 0.03 - depth]).abs() < 0.02);
        assert!((winding(&h.model, [0.03, 0.0, -0.008 - depth]) - 1.0).abs() < 0.02);
        assert!(winding(&h.model, [0.3, 0.0, 0.03 - depth]).abs() < 0.02);
    }

    #[test]
    fn point_triangle_distance() {
        let (a, b, c) = ([0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]);
        assert!((point_triangle([0.2, 0.2, 0.5], a, b, c) - 0.5).abs() < 1e-12);
        assert!((point_triangle([-1.0, -1.0, 0.0], a, b, c) - 2f64.sqrt()).abs() < 1e-12);
        assert!((point_triangle([1.0, 1.0, 0.0], a, b, c) - 0.5f64.sqrt()).abs() < 1e-12);
        assert!((point_triangle([0.5, -2.0, 0.0], a, b, c) - 2.0).abs() < 1e-12);
    }

    #[test]
    fn cavities_are_closed_and_hold_the_volume_asked_for() {
        let h = horn(40.0);
        assert_eq!(h.model.symmetry, Symmetry::XY);
        let v0 = reduced_volume(&h.model);
        assert!(v0 > 0.0);
        let cases = [
            (Ports { x: 29.24, length: 24.0, width: 28.0, angle_deg: 90.0 }, Chamber { duct_mm: 10.0, depth_mm: 10.0, expand: 2.5, h_mm: 0.0 }),
            (Ports { x: 29.24, length: 24.0, width: 28.0, angle_deg: 90.0 }, Chamber { duct_mm: 12.0, depth_mm: 8.0, expand: 1.0, h_mm: 0.0 }),
            (Ports { x: 35.0, length: 24.0, width: 28.0, angle_deg: 0.0 }, Chamber { duct_mm: 12.0, depth_mm: 8.0, expand: 2.0, h_mm: 0.0 }),
            (Ports { x: 40.0, length: 20.0, width: 20.0, angle_deg: 45.0 }, Chamber { duct_mm: 10.0, depth_mm: 8.0, expand: 2.0, h_mm: 0.0 }),
        ];
        for (p, ch) in cases {
            let b = build(&h, &p, &ch).unwrap_or_else(|e| panic!("{p:?} {ch:?}: {e:#}"));
            check_closed(&b.model).unwrap();
            // The solid lost exactly the cavities.
            let lost = 4.0 * (v0 - reduced_volume(&b.model));
            let cavities = b.n_ports as f64 * (b.duct_volume + b.chamber_volume);
            assert!((lost / cavities - 1.0).abs() < 1e-6, "{p:?}: solid lost {lost:e} m³, cavities hold {cavities:e} m³");
            // Volumes are length × area, and the cone is the only driven surface.
            assert!((b.duct_volume / (b.duct_area * ch.duct_mm * 1e-3) - 1.0).abs() < 1e-9);
            assert!((b.chamber_volume / (b.cone_area * ch.depth_mm * 1e-3) - 1.0).abs() < 1e-9);
            assert!((b.cone_area / (b.duct_area * ch.expand) - 1.0).abs() < 1e-9);
            let cones = b.model.tag_area(TAG_MID);
            assert!((cones / (b.n_ports as f64 * b.cone_area) - 1.0).abs() < 1e-6, "{p:?}: cones {cones:e} m², expected {:e}", b.n_ports as f64 * b.cone_area);
            // The duct is no wider than the opening it starts from.
            assert!(b.duct_area * b.n_ports as f64 <= b.port_area * (1.0 + 1e-9));
        }
    }

    #[test]
    fn a_cavity_that_does_not_fit_is_rejected() {
        // The design's own 10 mm wall cannot hold a 10 + 10 mm cavity.
        let h = horn(0.0);
        let p = Ports { x: 45.0, length: 24.0, width: 28.0, angle_deg: 90.0 };
        let e = build(&h, &p, &Chamber { duct_mm: 10.0, depth_mm: 10.0, expand: 2.0, h_mm: 0.0 }).err().expect("should not fit");
        assert!(format!("{e:#}").contains("--wall-mm"), "{e:#}");
    }
}
