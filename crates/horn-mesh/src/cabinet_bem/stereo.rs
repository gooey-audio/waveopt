//! Independently driven flush or recessed pistons on a rigid cabinet.

use super::{
    clip_x, mesh_box, outline, BemCabinet, Clipped, Model, Rad, Shape, Welder, CLEARANCE_MM,
    MAX_ADDITIONAL_VERTICES, TAG_CONE_BASE, TAG_RIGID,
};
use serde::{Deserialize, Serialize};
use std::f64::consts::PI;

/// Fixed centre of a circular piston, in mm from the baffle centre. Radius
/// refers to the active area (sqrt(Sd / π)), excluding the mounting flange.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Piston {
    pub x_mm: f64,
    pub y_mm: f64,
    pub radius_mm: f64,
}

/// A circular recess. For stereo pairs, positive offset and tilt point outward. Depth is
/// measured at the piston centre, including when the piston is splayed.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Guide {
    pub depth_mm: f64,
    pub mouth_radius_mm: f64,
    /// Mouth displacement from the throat along the horizontal axis.
    #[serde(default)]
    pub offset_mm: f64,
    /// Rotation of the piston normal from +z (up to 60 degrees).
    #[serde(default)]
    pub splay_deg: f64,
    /// Horizontal interpolation from throat to mouth at axial fraction u
    /// is u * (1 − flare + flare * u). 0 is linear, 1 is quadratic.
    #[serde(default)]
    pub flare: f64,
}

#[derive(Clone, Copy, Debug)]
pub(super) struct Recess {
    centre: [f64; 3],
    scale: f64,
    pub(super) normal: [f64; 3],
    flare: f64,
}

/// A free-layout driver. Offset and tilt are signed toward +x (right).
#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BaffleDriver {
    pub piston: Piston,
    pub guide: Option<Guide>,
}

fn reflect(mut guide: Guide) -> Guide {
    guide.offset_mm *= -1.0;
    guide.splay_deg *= -1.0;
    guide
}

fn stereo_drivers(
    pistons: &[Piston],
    guide: Option<Guide>,
    centre_guide: Option<Guide>,
) -> Result<Vec<BaffleDriver>, String> {
    if guide.is_some_and(|g| g.splay_deg < 0.0) {
        return Err("stereo pair splay must point outward".into());
    }
    if !(2..=3).contains(&pistons.len()) || pistons[0].x_mm >= pistons[1].x_mm {
        return Err(
            "expected left and right pistons in increasing x order, then an optional centre piston"
                .into(),
        );
    }
    if let Some(g) = centre_guide {
        if pistons.len() != 3 {
            return Err("centre guide requires a third piston".into());
        }
        if g.offset_mm != 0.0 || g.splay_deg != 0.0 {
            return Err("centre guide requires zero offset and splay".into());
        }
    }
    Ok(pistons
        .iter()
        .enumerate()
        .map(|(i, &piston)| BaffleDriver {
            piston,
            guide: match i {
                0 => guide.map(reflect),
                1 => guide,
                _ => centre_guide,
            },
        })
        .collect())
}

fn apertures([w, h, d]: [f64; 3], drivers: &[BaffleDriver]) -> Result<Vec<Rad>, String> {
    if ![w, h, d].iter().all(|x| x.is_finite() && *x > 0.0) {
        return Err("cabinet width, height and depth must be finite and positive".into());
    }
    // Reserve tag 20 for the enclosure mesher's port.
    if drivers.is_empty() || drivers.len() > (super::TAG_PORT - TAG_CONE_BASE) as usize {
        return Err("expected 1 to 10 independent drivers".into());
    }
    let mut rads: Vec<Rad> = Vec::with_capacity(drivers.len());
    for (i, driver) in drivers.iter().enumerate() {
        let p = driver.piston;
        if !(p.x_mm.is_finite()
            && p.y_mm.is_finite()
            && p.radius_mm.is_finite()
            && p.radius_mm > 0.0)
        {
            return Err(format!(
                "piston {i} needs finite coordinates and a finite positive radius"
            ));
        }
        let (x, radius, recess) = if let Some(g) = driver.guide {
            if !g.mouth_radius_mm.is_finite() || !g.offset_mm.is_finite() {
                return Err(format!("guide {i} radius and offset must be finite"));
            }
            if !(-60.0..=60.0).contains(&g.splay_deg) || !(0.0..=1.0).contains(&g.flare) {
                return Err(format!(
                    "guide {i} needs splay_deg in −60 to 60 and flare in 0–1"
                ));
            }
            let (sin, cos) = g.splay_deg.to_radians().sin_cos();
            let rise = p.radius_mm * sin.abs();
            if !(g.depth_mm > rise && g.depth_mm + rise < d) {
                return Err(format!("guide {i} depth must keep the entire piston behind the baffle and clear of the rear (rim excursion ±{rise:.2} mm)"));
            }
            // The circular mouth must contain the throat in projection. All
            // intermediate sections are then inside it too, so checking the
            // mouth alone suffices for both panel and pairwise clearance.
            if g.mouth_radius_mm <= p.radius_mm
                || g.offset_mm.abs() > g.mouth_radius_mm - p.radius_mm
            {
                return Err(format!("guide {i} must flare and its mouth must contain the piston (reduce offset or increase radius)"));
            }
            let x = p.x_mm + g.offset_mm;
            let throat = Recess {
                centre: [p.x_mm, p.y_mm, -g.depth_mm],
                scale: p.radius_mm / g.mouth_radius_mm,
                normal: [sin, 0.0, cos],
                flare: g.flare,
            };
            (x, g.mouth_radius_mm, Some(throat))
        } else {
            (p.x_mm, p.radius_mm, None)
        };
        if x.abs() + radius + CLEARANCE_MM >= 0.5 * w
            || p.y_mm.abs() + radius + CLEARANCE_MM >= 0.5 * h
        {
            return Err(format!(
                "aperture {i} needs more than {CLEARANCE_MM} mm clearance to baffle edges"
            ));
        }
        for q in &rads {
            if (x - q.centre[0]).hypot(p.y_mm - q.centre[1]) <= radius + q.reach() + CLEARANCE_MM {
                return Err(format!(
                    "aperture {i} overlaps {} or leaves at most {CLEARANCE_MM} mm clearance",
                    q.group()
                ));
            }
        }
        rads.push(Rad {
            role: "cone",
            slot: Some(i),
            tag: TAG_CONE_BASE + i as u32,
            centre: [x, p.y_mm, 0.0],
            front: true,
            shape: Shape::Circle(radius),
            area_mm2: PI * p.radius_mm.powi(2),
            recess,
        });
    }
    Ok(rads)
}

/// Check stereo fit without triangulating. This checks acoustic apertures,
/// excluding mechanical frames, hardware and internal driver clearances.
pub fn validate_stereo(
    size_mm: [f64; 3],
    pistons: &[Piston],
    guide: Option<Guide>,
) -> Result<(), String> {
    validate_stereo_with_centre(size_mm, pistons, guide, None)
}

/// Validate the pair and an independent, unsplayed third guide.
pub fn validate_stereo_with_centre(
    size_mm: [f64; 3],
    pistons: &[Piston],
    guide: Option<Guide>,
    centre_guide: Option<Guide>,
) -> Result<(), String> {
    apertures(size_mm, &stereo_drivers(pistons, guide, centre_guide)?).map(|_| ())
}

/// Mesh a cabinet of external [width, height, depth] in mm. Tags 10 and 11
/// are the left and right pistons, 12 an optional flush centre piston. Only
/// the first two receive guides. Rigid flare walls and cabinet panels use
/// tag 3. Sources keep their original area, including when splayed.
pub fn stereo_bem_mesh(
    size_mm: [f64; 3],
    pistons: &[Piston],
    guide: Option<Guide>,
    edge_mm: f64,
) -> Result<BemCabinet, String> {
    stereo_bem_mesh_with_centre(size_mm, pistons, guide, None, edge_mm)
}

/// Like [`stereo_bem_mesh`], with an optional independent guide on piston 2.
pub fn stereo_bem_mesh_with_centre(
    size_mm: [f64; 3],
    pistons: &[Piston],
    guide: Option<Guide>,
    centre_guide: Option<Guide>,
    edge_mm: f64,
) -> Result<BemCabinet, String> {
    baffle_bem_mesh(
        size_mm,
        &stereo_drivers(pistons, guide, centre_guide)?,
        edge_mm,
    )
}

/// Full cabinet with arbitrary driver positions, independent sizes and guides.
/// The driver at index i has its own velocity tag 10 + i, even on mirrored meshes.
pub fn baffle_bem_mesh(
    size_mm: [f64; 3],
    drivers: &[BaffleDriver],
    edge_mm: f64,
) -> Result<BemCabinet, String> {
    let rads = apertures(size_mm, drivers)?;
    if !(edge_mm.is_finite() && edge_mm > 0.5) {
        return Err("edge_mm must be finite and > 0.5".into());
    }
    // Guard the panel grids and aperture outlines before allocating. Each
    // panel already limits the number of refinement vertices. `fine` is at
    // least min(3, edge_mm) in the panel mesher.
    let [x, y, z] = size_mm.map(|s| (s / edge_mm).ceil());
    let budget = MAX_ADDITIONAL_VERTICES as f64;
    if x * y + y * z + x * z > budget
        || rads
            .iter()
            .any(|r| 2.0 * PI * r.size() / edge_mm.min(3.0) > budget)
    {
        return Err("stereo mesh too large, check dimensions in mm or increase edge_mm".into());
    }
    // Preserve exact mirror symmetry of the discretisation (in particular
    // the on-axis Side null), without imposing symmetry on the solution.
    let mirrored = matches!(drivers.len(), 2 | 3)
        && drivers[0].piston.x_mm < 0.0
        && drivers[0].piston
            == Piston {
                x_mm: -drivers[1].piston.x_mm,
                ..drivers[1].piston
            }
        && drivers[0].guide == drivers[1].guide.map(reflect)
        && drivers
            .get(2)
            .is_none_or(|d| d.piston.x_mm == 0.0 && d.guide == d.guide.map(reflect));
    let model = if mirrored {
        Model::MirroredPair
    } else {
        Model::Full
    };
    let mesh = mesh_box(size_mm, 0.0, edge_mm, rads, model)?;
    if mesh.radiators.iter().any(|r| !r.conforming) {
        return Err("stereo piston outlines must conform to the mesh".into());
    }
    Ok(mesh)
}

/// Expand the right half mesh. Reflected triangles reverse winding, share
/// vertices at x=0, and retain all tags except the right piston becomes left.
pub(super) fn mirror_pair(
    vertices: &mut Vec<[f64; 3]>,
    triangles: &mut Vec<[u32; 3]>,
    tags: &mut Vec<u32>,
) {
    let reflected: Vec<_> = (0..vertices.len())
        .map(|i| {
            let [x, y, z] = vertices[i];
            if x == 0.0 {
                i as u32
            } else {
                vertices.push([-x, y, z]);
                (vertices.len() - 1) as u32
            }
        })
        .collect();
    for i in 0..triangles.len() {
        let [a, b, c] = triangles[i].map(|j| reflected[j as usize]);
        triangles.push([a, c, b]);
        tags.push(if tags[i] == TAG_CONE_BASE + 1 {
            TAG_CONE_BASE
        } else {
            tags[i]
        });
    }
}

impl Rad {
    /// Reuse the panel's triangulation of the aperture, moving only the
    /// driven triangles onto the smaller, recessed piston.
    pub(super) fn project_to_piston(&self, xyz: [f64; 3]) -> [f64; 3] {
        match self.recess {
            None => xyz,
            // Rotate the circular piston about its local y axis. The tangent
            // (cos θ, 0, −sin θ) crossed with +y gives (sin θ, 0, cos θ).
            Some(r) if r.normal[0] != 0.0 => {
                let u = (xyz[0] - self.centre[0]) * r.scale;
                [
                    r.centre[0] + u * r.normal[2],
                    r.centre[1] + (xyz[1] - self.centre[1]) * r.scale,
                    r.centre[2] - u * r.normal[0],
                ]
            }
            Some(r) => [0, 1, 2].map(|i| r.centre[i] + (xyz[i] - self.centre[i]) * r.scale),
        }
    }

    /// Bridge the aperture to its projected boundary. Constrained edges are
    /// kept by the panel CDT. At both ends we use the exact same coordinates
    /// as on those triangles so the watertight seam needs no snap tolerance.
    pub(super) fn mesh_wall(
        &self,
        fine: f64,
        half_aperture: bool,
        welder: &mut Welder,
        triangles: &mut Vec<[u32; 3]>,
        tags: &mut Vec<u32>,
    ) -> Result<(), String> {
        let recess = self.recess.expect("wall requires a recessed piston");
        let mut mouth = outline(self, fine);
        if half_aperture {
            // A centred guide is cut on the same symmetry vertices as the
            // baffle. Do not close its half-rings with faces on x=0.
            let Clipped::Open(open) = clip_x(&mouth) else {
                return Err("could not bisect centre guide".into());
            };
            mouth = open;
        }
        let segments = mouth.len() - usize::from(half_aperture);
        let throat: Vec<_> = mouth.iter().map(|&p| self.project_to_piston(p)).collect();
        // Limit spacing using the maximum slope (at the mouth), and sample
        // curved flares with at least four strips even on a coarse screen.
        let slant = mouth
            .iter()
            .zip(&throat)
            .map(|(a, b)| {
                let run = (a[0] - b[0]).hypot(a[1] - b[1]) * (1.0 + recess.flare);
                run.hypot(a[2] - b[2])
            })
            .fold(0.0, f64::max);
        let min_steps = if recess.flare > 0.0 { 4.0 } else { 1.0 };
        let steps = (slant / fine).ceil().max(min_steps) as usize;
        if steps > MAX_ADDITIONAL_VERTICES / mouth.len() {
            return Err("guide mesh too large, check depth and radius in mm".into());
        }
        let mut outer: Vec<_> = mouth.iter().map(|&p| welder.id(p)).collect();
        for layer in 1..=steps {
            let t = layer as f64 / steps as f64;
            let xy = t + recess.flare * t * (1.0 - t);
            let inner: Vec<_> = mouth
                .iter()
                .zip(&throat)
                .map(|(&a, &b)| {
                    welder.id(if layer == steps {
                        b
                    } else {
                        [0, 1, 2].map(|j| a[j] + [xy, xy, t][j] * (b[j] - a[j]))
                    })
                })
                .collect();
            for i in 0..segments {
                let j = (i + 1) % outer.len();
                // Mouth edge CCW seen from +z. Wall normals point into the duct.
                for tri in [
                    [outer[i], outer[j], inner[j]],
                    [outer[i], inner[j], inner[i]],
                ] {
                    // In projection the piston and the annular wall tile the
                    // convex mouth exactly if every facet is non-inverted.
                    // This also rules out intersections with the splayed disk.
                    let [a, b, c] = tri.map(|k| welder.points[k as usize]);
                    let nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
                    if !nz.is_finite() || nz < -1e-12 * self.size().powi(2) {
                        return Err(format!(
                            "{} wall folds in projection, reduce guide offset or splay",
                            self.group()
                        ));
                    }
                    triangles.push(tri);
                    tags.push(TAG_RIGID);
                }
            }
            outer = inner;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cabinet_bem::tests::bem_check;

    const SIZE: [f64; 3] = [408.0, 320.0, 180.0];
    const PAIR: [Piston; 2] = [
        Piston {
            x_mm: -108.0,
            y_mm: -40.0,
            radius_mm: 41.0,
        },
        Piston {
            x_mm: 108.0,
            y_mm: -40.0,
            radius_mm: 41.0,
        },
    ];
    const GUIDE: Guide = Guide {
        depth_mm: 33.0,
        mouth_radius_mm: 72.0,
        offset_mm: 16.0,
        splay_deg: 0.0,
        flare: 0.0,
    };

    #[test]
    fn free_layout_keeps_independent_tags_and_signed_guide_geometry() {
        let mut drivers = Vec::new();
        for (x, y, radius) in [
            (0., 84., 28.),
            (0., -84., 42.),
            (-112., 10., 30.),
            (110., 8., 34.),
        ] {
            drivers.push(BaffleDriver {
                piston: Piston {
                    x_mm: x,
                    y_mm: y,
                    radius_mm: radius,
                },
                guide: (x < 0.).then_some(Guide {
                    splay_deg: -15.,
                    offset_mm: -8.,
                    ..GUIDE
                }),
            });
            let mesh = baffle_bem_mesh(SIZE, &drivers, 40.).unwrap();
            bem_check(&mesh);
            for (i, r) in mesh.radiators.iter().enumerate() {
                assert_eq!(r.tag, TAG_CONE_BASE + i as u32);
                assert!(r.conforming && (r.area_mesh_m2 / r.area_design_m2 - 1.).abs() < 0.01);
                assert_eq!(r.normal[0] < 0., i == 2);
            }
        }
        assert!(baffle_bem_mesh(SIZE, &[], 40.).is_err());
        drivers.push(drivers[0]);
        assert!(baffle_bem_mesh(SIZE, &drivers, 40.).is_err());
    }

    #[test]
    fn asymmetric_flush_pair_agrees_with_standard_cabinet() {
        let mut pair = PAIR;
        pair[1].x_mm += 5.0;
        let mut d = horn_geometry::enclosure::presets::two_woofer_vented();
        d.box_.box_type = horn_geometry::enclosure::design::BoxType::Closed;
        d.cabinet.edge_radius = 0.0;
        [d.cabinet.width, d.cabinet.height, d.cabinet.depth] = SIZE;
        for (s, p) in d.drivers.iter_mut().zip(pair) {
            s.x = p.x_mm;
            s.y = p.y_mm;
            s.driver.sd = PI * p.radius_mm.powi(2) / 100.0;
        }
        let baseline = crate::cabinet_bem::cabinet_bem_mesh(&d, 28.0).unwrap();
        let m = stereo_bem_mesh(SIZE, &pair, None, 28.0).unwrap();
        bem_check(&m);
        assert_eq!(m.symmetry, "off");
        assert_eq!(m.vertices, baseline.vertices);
        assert_eq!(m.triangles, baseline.triangles);
        assert_eq!(m.tags, baseline.tags);
    }

    #[test]
    fn mirrored_pairs_have_identical_discretisation_and_distinct_tags() {
        for guide in [None, Some(GUIDE)] {
            let m = stereo_bem_mesh(SIZE, &PAIR, guide, 38.0).unwrap();
            bem_check(&m);
            assert_eq!(m.symmetry, "off");
            let half = m.triangles.len() / 2;
            assert_eq!(m.radiators[0].area_mesh_m2, m.radiators[1].area_mesh_m2);
            for i in 0..half {
                let [a, b, c] = m.triangles[i].map(|j| {
                    let [x, y, z] = m.vertices[j as usize];
                    assert!(x >= 0.0);
                    [-x, y, z]
                });
                assert_eq!(
                    m.triangles[half + i].map(|j| m.vertices[j as usize]),
                    [a, c, b]
                );
                assert_eq!(
                    m.tags[half + i],
                    if m.tags[i] == 11 { 10 } else { TAG_RIGID }
                );
            }
        }
    }

    #[test]
    fn recessed_pair_is_closed_and_keeps_the_pistons_fixed() {
        let centre = Piston {
            x_mm: 0.0,
            y_mm: 80.0,
            radius_mm: 53.0,
        };
        let pistons = [PAIR[0], PAIR[1], centre];
        for (offset_mm, edge) in [(16.0, 28.0), (-12.0, 18.0), (0.0, 55.0)] {
            let g = Guide { offset_mm, ..GUIDE };
            let m = stereo_bem_mesh(SIZE, &pistons, Some(g), edge).unwrap();
            bem_check(&m);
            assert_eq!(m.symmetry, "off");
            assert_eq!(m.radiators.len(), 3);
            assert!(m.stats.warnings.is_empty());
            let mut expected_volume = SIZE.iter().product::<f64>();
            for (i, r) in m.radiators.iter().enumerate() {
                let p = pistons[i];
                assert_eq!(r.tag, 10 + i as u32);
                assert!(r.conforming);
                assert!((r.area_design_m2 / (PI * p.radius_mm.powi(2) * 1e-6) - 1.0).abs() < 1e-12);
                assert!((r.area_mesh_m2 / r.area_design_m2 - 1.0).abs() < 0.01);
                let z = if i < 2 { -g.depth_mm } else { 0.0 };
                assert_eq!(r.centre_m, [p.x_mm, p.y_mm, z].map(|v| v * 1e-3));
                for (tri, &tag) in m.triangles.iter().zip(&m.tags) {
                    if tag == r.tag {
                        for &idx in tri {
                            let [x, y, z_mesh] = m.vertices[idx as usize];
                            assert_eq!(z_mesh, z);
                            assert!((x - p.x_mm).hypot(y - p.y_mm) <= p.radius_mm + 1e-10);
                        }
                    }
                }
                if i < 2 {
                    let cx = p.x_mm + if i == 0 { -offset_mm } else { offset_mm };
                    assert!(m.vertices.contains(&[cx + g.mouth_radius_mm, p.y_mm, 0.0]));
                    // Polygonal frustum bounded by corresponding linear rings.
                    let ratio = g.mouth_radius_mm / p.radius_mm;
                    expected_volume -=
                        r.area_mesh_m2 * 1e6 * g.depth_mm * (1.0 + ratio + ratio * ratio) / 3.0;
                }
            }
            // Divergence theorem, integral of z n_z. This also checks that
            // the aperture was removed and both wall normals point inwards.
            let volume: f64 = m
                .triangles
                .iter()
                .map(|tri| {
                    let [a, b, c] = tri.map(|idx| m.vertices[idx as usize]);
                    let double_area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
                    double_area * (a[2] + b[2] + c[2]) / 6.0
                })
                .sum();
            assert!((volume / expected_volume - 1.0).abs() < 1e-10);
        }
    }

    #[test]
    fn splayed_pistons_point_outwards_and_keep_their_circular_area() {
        for splay_deg in [18.0, 60.0] {
            for offset_mm in [-22.0, 0.0, 22.0] {
                for flare in [0.0, 0.5, 1.0] {
                    let g = Guide {
                        depth_mm: 48.0,
                        mouth_radius_mm: 64.0,
                        splay_deg,
                        offset_mm,
                        flare,
                    };
                    let m = stereo_bem_mesh(SIZE, &PAIR, Some(g), 38.0).unwrap();
                    bem_check(&m);
                    let (sin, cos) = splay_deg.to_radians().sin_cos();
                    for (i, p) in PAIR.iter().enumerate() {
                        let r = &m.radiators[i];
                        let sign = if i == 0 { -1.0 } else { 1.0 };
                        let n = [sign * sin, 0.0, cos];
                        assert_eq!(r.normal, n);
                        assert!((r.area_mesh_m2 / r.area_design_m2 - 1.0).abs() < 0.01);
                        for (t, &tag) in m.triangles.iter().zip(&m.tags) {
                            if tag != r.tag {
                                continue;
                            }
                            let [a, b, c] = t.map(|k| m.vertices[k as usize]);
                            for [x, y, z] in [a, b, c] {
                                let (dx, dy, dz) = (x - p.x_mm, y - p.y_mm, z + g.depth_mm);
                                assert!((n[0] * dx + n[2] * dz).abs() < 1e-10);
                                assert!(dx.hypot(dy).hypot(dz) <= p.radius_mm + 1e-10);
                            }
                            // Check actual tag winding, independently of metadata.
                            let nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]);
                            let nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
                            assert!(sign * nx > 0.0 && nz > 0.0);
                            assert!((nx / nz - n[0] / n[2]).abs() < 1e-10);
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn centre_guide_is_independent_and_curved_even_on_coarse_meshes() {
        let centre = Piston {
            x_mm: 0.0,
            y_mm: 82.0,
            radius_mm: 38.0,
        };
        let pistons = [PAIR[0], PAIR[1], centre];
        let mid: Guide =
            serde_json::from_str(r#"{"depth_mm":22.0,"mouth_radius_mm":62.0,"flare":1.0}"#)
                .unwrap();
        let splayed = Guide {
            splay_deg: 25.0,
            ..GUIDE
        };
        for pair in [None, Some(splayed)] {
            let m = stereo_bem_mesh_with_centre(SIZE, &pistons, pair, Some(mid), 45.0).unwrap();
            bem_check(&m);
            let r = &m.radiators[2];
            assert_eq!(r.tag, 12);
            assert_eq!(r.normal, [0.0, 0.0, 1.0]);
            assert_eq!(r.centre_m, [0.0, 0.082, -0.022]);
            assert!((r.area_mesh_m2 / r.area_design_m2 - 1.0).abs() < 0.01);
            // At half the depth the quadratic has traversed only a quarter
            // of the 24 mm radial growth, including on the x=0 seam.
            assert!(m.vertices.iter().any(|&[x, y, z]| x == 0.0
                && (y - 126.0).abs() < 1e-10
                && (z + 11.0).abs() < 1e-10));
            assert!(!m
                .triangles
                .iter()
                .any(|tri| tri.iter().all(|&k| m.vertices[k as usize][0] == 0.0)));
        }
    }

    #[test]
    fn validates_tilted_disk_clearance_and_centre_apertures() {
        let mid = Guide {
            offset_mm: 0.0,
            ..GUIDE
        };
        let centre = Piston {
            x_mm: 0.0,
            y_mm: 0.0,
            radius_mm: 22.0,
        };
        let three = [PAIR[0], PAIR[1], centre];
        assert!(validate_stereo_with_centre(SIZE, &PAIR, None, Some(mid)).is_err());
        assert!(validate_stereo_with_centre(SIZE, &three, None, Some(mid)).is_ok());
        assert!(validate_stereo_with_centre(SIZE, &three, Some(GUIDE), Some(mid)).is_err());
        for bad in [
            GUIDE,
            Guide {
                splay_deg: 1.0,
                ..mid
            },
        ] {
            assert!(validate_stereo_with_centre(SIZE, &three, None, Some(bad)).is_err());
        }
        let tilted = Guide {
            splay_deg: 30.0,
            ..GUIDE
        };
        for bad in [
            Guide {
                depth_mm: 20.0,
                ..tilted
            },
            Guide {
                depth_mm: 190.0,
                ..tilted
            },
            Guide {
                splay_deg: -1.0,
                ..tilted
            },
            Guide {
                splay_deg: 60.001,
                ..tilted
            },
            Guide {
                flare: f64::NAN,
                ..tilted
            },
            Guide {
                flare: -0.5,
                ..tilted
            },
            Guide {
                flare: 1.01,
                ..tilted
            },
        ] {
            assert!(validate_stereo(SIZE, &PAIR, Some(bad)).is_err());
        }
    }

    #[test]
    fn rejects_invalid_and_overlapping_geometry_before_meshing() {
        assert!(validate_stereo(SIZE, &PAIR[..1], None).is_err());
        assert!(validate_stereo(SIZE, &[PAIR[1], PAIR[0]], None).is_err());
        assert!(validate_stereo([SIZE[0], 0.0, SIZE[2]], &PAIR, None).is_err());
        for g in [
            Guide {
                depth_mm: 0.0,
                ..GUIDE
            },
            Guide {
                depth_mm: SIZE[2],
                ..GUIDE
            },
            Guide {
                offset_mm: -32.0,
                ..GUIDE
            },
            Guide {
                offset_mm: f64::NAN,
                ..GUIDE
            },
            Guide {
                mouth_radius_mm: 35.0,
                ..GUIDE
            },
            Guide {
                mouth_radius_mm: 85.0,
                ..GUIDE
            }, // edge
            Guide {
                mouth_radius_mm: 90.0,
                offset_mm: -20.0,
                ..GUIDE
            }, // touching
        ] {
            assert!(validate_stereo(SIZE, &PAIR, Some(g)).is_err(), "{g:?}");
        }
        let mut pair = PAIR;
        pair[1].radius_mm = f64::INFINITY;
        assert!(validate_stereo(SIZE, &pair, None).is_err());
        let mut three = PAIR.to_vec();
        three.push(Piston {
            x_mm: 0.0,
            y_mm: -40.0,
            radius_mm: 60.0,
        });
        assert!(validate_stereo(SIZE, &three, None).is_ok());
        assert!(validate_stereo(SIZE, &three, Some(GUIDE)).is_err());
        assert!(stereo_bem_mesh(SIZE, &PAIR, None, f64::NAN).is_err());
        assert!(stereo_bem_mesh([1e12; 3], &PAIR, None, 28.0).is_err());
    }
}
