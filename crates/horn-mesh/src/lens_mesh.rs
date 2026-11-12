//! Lens plates as closed thin slabs (see `horn_geometry::waveguide::lens`).
//!
//! The BEM needs closed surfaces, so every plate is its own closed shell:
//! top and bottom faces at ±t/2 along the centreline normal, joined by
//! bands along the rear edge, the curved front edge and the end(s). On a
//! half model the shell stays open on the x = 0 symmetry plane. Plates
//! touch nothing (no cheeks, a standoff to the mouth), so there are no
//! T-junctions.
//!
//! All plates share one grid in (x, w): columns spaced by arc length along
//! the 3D front edge (dense where the depth changes fast near the ends),
//! depth rows by arc length along the centreline with nodes forced through
//! the serpentine fillet junctions. Each column keeps the rows short of its
//! own depth T(x) and ends exactly on the front edge; neighbouring columns
//! are stitched by merging in w, like [`LoftMesh::stitch`].

use std::collections::HashMap;

use horn_geometry::waveguide::lens::LensGeom;
use horn_geometry::waveguide::WaveguideDesign;

use crate::loft::LoftMesh;
use crate::waveguide_mesh::SolidMesh;

/// Plate grid in (x, w): node coordinates and triangles (clockwise in x-w).
struct PlateGrid {
    nodes: Vec<(f64, f64)>,
    triangles: Vec<[u32; 3]>,
    /// The grid stops at x = 0 (half model) and that edge stays open.
    cut: bool,
}

/// Arc length along the centreline from w = a to w = b.
fn arc(g: &LensGeom, a: f64, b: f64) -> f64 {
    let n = (((b - a) / 0.05).ceil() as usize).clamp(8, 4000);
    let dw = (b - a) / n as f64;
    (0..n)
        .map(|i| {
            let s = g.slope(a + (i as f64 + 0.5) * dw);
            (1.0 + s * s).sqrt() * dw
        })
        .sum()
}

/// `nseg` pieces of equal centreline arc length over [a, b] (interior points).
fn split(g: &LensGeom, a: f64, b: f64, nseg: usize) -> Vec<f64> {
    if nseg <= 1 {
        return vec![];
    }
    let n = 256;
    let dw = (b - a) / n as f64;
    let mut cum = vec![0.0];
    for i in 0..n {
        let s = g.slope(a + (i as f64 + 0.5) * dw);
        cum.push(cum[i] + (1.0 + s * s).sqrt() * dw);
    }
    let ws: Vec<f64> = (0..=n).map(|i| a + i as f64 * dw).collect();
    let total = cum[n];
    (1..nseg)
        .map(|k| horn_geometry::waveguide::surface::interp(&cum, &ws, total * k as f64 / nseg as f64))
        .collect()
}

/// Depth rows from 0 to `w_max` at about `h`, with nodes on every fillet
/// junction so the straight runs stay exactly straight (a fillet shorter
/// than `h` becomes one chord between its tangent points).
fn rows(g: &LensGeom, w_max: f64, h: f64) -> Vec<f64> {
    let mut breaks = vec![0.0];
    breaks.extend(g.junctions(w_max));
    breaks.push(w_max);
    let mut out = vec![0.0];
    for win in breaks.windows(2) {
        let (a, b) = (win[0], win[1]);
        let len = arc(g, a, b);
        let nseg = ((len / h).round() as usize).max(1);
        out.extend(split(g, a, b, nseg));
        out.push(b);
    }
    out
}

/// Column positions over [0, W/2] by arc length along the front edge
/// (x, Z(T(x)), T(x)), at most `h` apart.
fn columns(g: &LensGeom, h: f64) -> Vec<f64> {
    let n = 1024;
    let xs: Vec<f64> = (0..=n).map(|i| g.half_width * i as f64 / n as f64).collect();
    let pt = |x: f64| {
        let t = g.depth_at(x);
        [x, g.offset(t), t]
    };
    let mut cum = vec![0.0];
    let mut prev = pt(0.0);
    for &x in &xs[1..] {
        let p = pt(x);
        cum.push(cum.last().unwrap() + crate::loft::norm(crate::loft::sub(p, prev)));
        prev = p;
    }
    let total = *cum.last().unwrap();
    let nseg = ((total / h).round() as usize).max(3);
    let mut out: Vec<f64> = (0..=nseg)
        .map(|k| horn_geometry::waveguide::surface::interp(&cum, &xs, total * k as f64 / nseg as f64))
        .collect();
    out[0] = 0.0;
    out[nseg] = g.half_width;
    out
}

fn plate_grid(g: &LensGeom, h: f64, cut: bool) -> PlateGrid {
    let half = columns(g, h);
    let xs: Vec<f64> = if cut {
        half
    } else {
        half.iter().skip(1).rev().map(|&x| -x).chain(half.iter().copied()).collect()
    };
    let depths: Vec<f64> = xs.iter().map(|&x| g.depth_at(x)).collect();
    let w_max = depths.iter().copied().fold(0.0, f64::max);
    let rw = rows(g, w_max, h);
    let mut nodes = Vec::new();
    let mut cols: Vec<Vec<u32>> = Vec::new();
    let mut col_w: Vec<Vec<f64>> = Vec::new();
    for (&x, &t) in xs.iter().zip(&depths) {
        let mut ws: Vec<f64> = Vec::new();
        for (j, &w) in rw.iter().enumerate() {
            let step = rw.get(j + 1).map_or(h, |&n| n - w);
            if w < t - 0.35 * step {
                ws.push(w);
            }
        }
        ws.push(t);
        let ids = ws.iter().map(|&w| {
            nodes.push((x, w));
            (nodes.len() - 1) as u32
        });
        cols.push(ids.collect());
        col_w.push(ws);
    }
    let mut triangles = Vec::new();
    for c in 0..cols.len() - 1 {
        let (ia, ib) = (&cols[c], &cols[c + 1]);
        let (ta, tb) = (&col_w[c], &col_w[c + 1]);
        let (na, nb) = (ia.len(), ib.len());
        let (mut i, mut j) = (0usize, 0usize);
        while i < na - 1 || j < nb - 1 {
            let advance_a = if i == na - 1 {
                false
            } else if j == nb - 1 {
                true
            } else {
                0.5 * (ta[i] + ta[i + 1]) <= 0.5 * (tb[j] + tb[j + 1])
            };
            if advance_a {
                triangles.push([ia[i], ia[i + 1], ib[j]]);
                i += 1;
            } else {
                triangles.push([ia[i], ib[j + 1], ib[j]]);
                j += 1;
            }
        }
    }
    PlateGrid { nodes, triangles, cut }
}

/// One closed plate shell, oriented outward, in a fresh mesh.
fn plate_shell(g: &LensGeom, grid: &PlateGrid, k: usize, tag: u32) -> LoftMesh {
    let mut m = LoftMesh::new();
    let ht = 0.5 * g.thickness;
    let face = |m: &mut LoftMesh, side: f64| -> Vec<u32> {
        grid.nodes
            .iter()
            .map(|&(x, w)| {
                let (y, z) = g.centreline(k, w);
                let (ny, nz) = g.normal(w);
                // Exactly on the symmetry plane for the cut column.
                m.add_vertex([x, y + side * ht * ny, z + side * ht * nz])
            })
            .collect()
    };
    let top = face(&mut m, 1.0);
    let bot = face(&mut m, -1.0);
    let mut edges: HashMap<(u32, u32), u32> = HashMap::new();
    for t in &grid.triangles {
        m.triangles.push([top[t[0] as usize], top[t[1] as usize], top[t[2] as usize]]);
        m.triangles.push([bot[t[0] as usize], bot[t[2] as usize], bot[t[1] as usize]]);
        for e in [(t[0], t[1]), (t[1], t[2]), (t[2], t[0])] {
            *edges.entry(e).or_default() += 1;
        }
    }
    // Boundary edges (no reverse twin) get a band between the faces,
    // except along the open symmetry cut.
    let mut boundary: Vec<(u32, u32)> = edges.keys().copied().filter(|&(a, b)| !edges.contains_key(&(b, a))).collect();
    boundary.sort_unstable();
    for (a, b) in boundary {
        let (pa, pb) = (grid.nodes[a as usize], grid.nodes[b as usize]);
        if grid.cut && pa.0 == 0.0 && pb.0 == 0.0 {
            continue;
        }
        let (ta, tb, ba, bb) = (top[a as usize], top[b as usize], bot[a as usize], bot[b as usize]);
        m.triangles.push([tb, ta, ba]);
        m.triangles.push([tb, ba, bb]);
    }
    m.tags = vec![tag; m.triangles.len()];
    m.orient_outward();
    m
}

fn append(dst: &mut LoftMesh, src: LoftMesh) {
    let base = dst.vertices.len() as u32;
    dst.vertices.extend(src.vertices);
    dst.triangles.extend(src.triangles.iter().map(|t| [t[0] + base, t[1] + base, t[2] + base]));
    dst.tags.extend(src.tags);
}

/// Add the lens plates of `d` (if any) to a BEM body. `cut` keeps x >= 0
/// only, for the X and XY symmetry models.
pub fn append_lens(m: &mut LoftMesh, d: &WaveguideDesign, h: f64, cut: bool, tag: u32) {
    if !d.lens.enabled {
        return;
    }
    let g = LensGeom::new(d);
    let grid = plate_grid(&g, h, cut);
    for k in 0..g.plate_y.len() {
        append(m, plate_shell(&g, &grid, k, tag));
    }
}

/// Full lens plates as separate closed solids, for the preview.
pub fn lens_solids(d: &WaveguideDesign, h: f64) -> Vec<SolidMesh> {
    if !d.lens.enabled || d.validate().is_err() {
        return vec![];
    }
    let g = LensGeom::new(d);
    let grid = plate_grid(&g, h, false);
    (0..g.plate_y.len())
        .map(|k| {
            let s = plate_shell(&g, &grid, k, 0);
            SolidMesh { vertices: s.vertices, triangles: s.triangles }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::quality::{edge_report, size_stats};
    use horn_geometry::waveguide::lens::LensKind;
    use horn_geometry::waveguide::presets;
    use horn_geometry::waveguide::Symmetry;

    fn lens_designs() -> Vec<WaveguideDesign> {
        let mut out = vec![presets::jbl_hl91_slant(), presets::jbl_hl89_serpentine(), presets::lens_demo()];
        let mut serp = presets::lens_demo();
        serp.lens.kind = LensKind::Serpentine;
        serp.lens.zigzag_period = 30.0;
        serp.lens.corner_radius = 4.0;
        serp.lens.thickness = 1.0;
        out.push(serp);
        out
    }

    /// Connected components of a triangle soup (by shared vertices).
    fn components(tris: &[[u32; 3]], nv: usize) -> Vec<Vec<usize>> {
        let mut parent: Vec<usize> = (0..nv).collect();
        fn find(p: &mut Vec<usize>, i: usize) -> usize {
            let mut r = i;
            while p[r] != r {
                r = p[r];
            }
            p[i] = r;
            r
        }
        for t in tris {
            let a = find(&mut parent, t[0] as usize);
            for &v in &t[1..] {
                let b = find(&mut parent, v as usize);
                parent[b] = a;
            }
        }
        let mut groups: HashMap<usize, Vec<usize>> = HashMap::new();
        for (i, t) in tris.iter().enumerate() {
            let r = find(&mut parent, t[0] as usize);
            groups.entry(r).or_default().push(i);
        }
        groups.into_values().collect()
    }

    #[test]
    fn plates_are_closed_outward_slabs() {
        for d in lens_designs() {
            d.validate().unwrap_or_else(|e| panic!("{}: {e:?}", d.name));
            let g = LensGeom::new(&d);
            for (cut, h) in [(false, 8.0), (true, 8.0), (true, 3.0), (true, 11.0)] {
                let mut m = LoftMesh::new();
                append_lens(&mut m, &d, h, cut, 31);
                let sym = if cut { Symmetry::X } else { Symmetry::Off };
                let rep = edge_report(&m.vertices, &m.triangles, Some(sym));
                assert!(rep.is_closed(), "{} cut {cut} h {h}: {rep:?}", d.name);
                let st = size_stats(&m.vertices, &m.triangles);
                assert_eq!(st.slivers, 0, "{} cut {cut} h {h}: min ratio {}", d.name, st.min_shape_ratio);
                let parts = components(&m.triangles, m.vertices.len());
                assert_eq!(parts.len(), g.plate_y.len(), "{}", d.name);
                let mut total = 0.0;
                for p in parts {
                    let sub = LoftMesh { vertices: m.vertices.clone(), triangles: p.iter().map(|&i| m.triangles[i]).collect(), tags: vec![] };
                    let v = sub.signed_volume();
                    assert!(v > 0.0, "{}: inward plate", d.name);
                    total += v;
                }
                // Slab volume: centreline arc length × thickness, over x.
                let n = 200;
                let sheet: f64 = (0..n).map(|i| arc(&g, 0.0, g.depth_at(g.half_width * (i as f64 + 0.5) / n as f64))).sum::<f64>() * g.half_width / n as f64;
                let expect = sheet * g.thickness * g.plate_y.len() as f64 * if cut { 1.0 } else { 2.0 };
                // Chords of the front edge cut or add a little area: O(h).
                // A fillet meshed as one chord is shorter than the arc and
                // its slab thins towards t·cos β there.
                let tol = 0.02 + 0.004 * h + if g.kind == LensKind::Serpentine { 0.06 } else { 0.0 };
                assert!((total - expect).abs() / expect < tol, "{} cut {cut} h {h}: volume {total} vs {expect}", d.name);
                for v in &m.vertices {
                    if cut {
                        assert!(v[0] >= 0.0);
                    }
                    assert!(v[2] > d.depth + 0.5 * d.lens.standoff, "{}: plate reaches the mouth", d.name);
                }
            }
        }
    }

    #[test]
    fn cut_plates_end_exactly_on_the_symmetry_plane() {
        let d = presets::lens_demo();
        let mut m = LoftMesh::new();
        append_lens(&mut m, &d, 8.0, true, 31);
        assert!(m.vertices.iter().any(|v| v[0] == 0.0));
        for t in &m.triangles {
            assert!(t.iter().any(|&i| m.vertices[i as usize][0] > 0.0), "triangle lies in the cut plane");
        }
    }

    #[test]
    fn preview_solids_are_full_plates() {
        let d = presets::jbl_hl91_slant();
        let solids = lens_solids(&d, 3.0);
        assert_eq!(solids.len(), 10);
        for s in &solids {
            assert!(edge_report(&s.vertices, &s.triangles, None).is_closed());
            assert!(s.vertices.iter().any(|v| v[0] < -100.0) && s.vertices.iter().any(|v| v[0] > 100.0));
        }
        let mut off = d.clone();
        off.lens.enabled = false;
        assert!(lens_solids(&off, 3.0).is_empty());
    }
}
