"""Simplest silicone mould for one quadrant of a C4 waveguide: one printed
frame, one printed fin (print it twice), one silicone pour.

The quadrant's undercuts (bowl narrowing to the throat, waist under the
driver boss) all open sideways: the outer body releases diagonally outwards
(+x+y) and the bowl releases diagonally inwards (-x-y), out through the cut
planes. So the parting surfaces are just the two cut planes (x = 0, y = 0)
extended from the part's outer edge to the frame wall. Two flat fins on those
planes split one pour into two silicone pieces:

  core    fills the bowl and bore and wraps the corner, moulding both cut faces
  jacket  the outer body, the faceplate back (gusset) and the faceplate rim

The frame is open at both ends and stands on any flat, smooth sheet (glass,
acrylic, melamine). Its rear opening is smaller than the faceplate, so it
goes on the sheet before the master:

  1. Silicone: frame on the sheet (seal its edge), fins into the grooves,
     then lower the master in from the top, rear face first, on double-sided
     tape, with its cut faces against the fins. The fins and the master split
     the frame into two cavities: fill the bowl (core) and the 10 mm gap
     round the faceplate (jacket) to the brim (= faceplate front plane).
  2. Epoxy: flip, lift the frame off, slide both pieces off the master, put
     them and the fins back, front plane down, and drop the frame over them.
     Fill the open rear face to the brim; the master is 1 mm proud at the
     rear (ALLOW) so the cast is sanded back to the true, flat driver face.
     The epoxy under the gusset pushes the jacket (and so the frame) up, so
     weight the frame (`epoxy_pour` in `mould.json`).

Both pours share the same ceilings (faces with n_z < 0: the 15 degree gusset
and the outer flare), reported in `mould.json`. docs/mould.md walks through
the steps with diagrams (scripts/dev/mould_diagrams.py).

    python/.venv/bin/python scripts/dev/simple_mould.py design.json -o out/
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import manifold3d as m3d
import numpy as np
from mould_kit import EPOXY_G_CM3, SILICONE_G_CM3, cs, master_quadrant, prism, stl, to_poly
from scipy import ndimage
from shapely import affinity, contains_xy
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from waveopt_studio import split

G = 9.81
T = 10.0  # silicone around the part and behind the cut faces
WALL = 4.0  # frame wall
FIN_T = 1.6  # fin plate thickness
OVERLAP = 0.5  # fins run this far under the cut faces, so they seal on the master
GROOVE = 2.0  # fin depth in the frame groove
FIT = 0.15  # groove clearance per side
ALLOW = 1.0  # extra rear thickness, sanded off the cast


def seam_section(solid: m3d.Manifold, seam: str, at: float = 0.02):
    """Section on the plane `seam` = at (u along the face, v = z); the default
    is just inside the cut face."""
    w = -at if seam == "y" else at  # w = -y on the y seam, w = x on the x seam
    cut = solid.transform(split._affine(split._FRAMES[seam])).translate((0, 0, -w)).slice(0.0)
    return to_poly(cut)


def inboard(sec) -> Polygon:
    """Everything between u = 0 and the section's outer edge."""
    parts = [sec]
    for p in getattr(sec, "geoms", [sec]):
        for ring in [p.exterior, *p.interiors]:
            c = np.asarray(ring.coords)
            for (u0, v0), (u1, v1) in zip(c[:-1], c[1:]):
                if abs(v1 - v0) > 1e-9:
                    parts.append(Polygon([(0, v0), (u0, v0), (u1, v1), (0, v1)]))
    return unary_union(parts).buffer(0)


def fin_profile(sec, wall, v0: float, v1: float) -> Polygon:
    """From OVERLAP under the cut face out to GROOVE into the frame wall
    (`wall`: the frame's inner section on the fin plane)."""
    # Erode the inboard region by OVERLAP outwards and up/down, so the fin
    # also tucks under horizontal edges (the boss shoulder): a fin edge that
    # only meets such an edge leaves a line contact joining the two pieces.
    # Extend it past the end planes first so those are not eroded.
    a = inboard(sec)
    ends = [a.intersection(box(-1e4, v - 0.01, 1e4, v + 0.01)).bounds[2] for v in (v0, v1)]
    a = unary_union([a, box(0, v0 - 1, ends[0], v0 + 0.01), box(0, v1 - 0.01, ends[1], v1 + 1)])
    keep = a.intersection(affinity.translate(a, -OVERLAP, 0)).intersection(affinity.translate(a, 0, OVERLAP)).intersection(affinity.translate(a, 0, -OVERLAP))
    reach = unary_union([wall, affinity.translate(wall, GROOVE, 0)])
    fin = reach.intersection(box(0, v0, 1e4, v1)).difference(keep)
    return max(getattr(fin, "geoms", [fin]), key=lambda p: p.area)


def place_fin(profile, seam: str, grow: float = 0.0) -> m3d.Manifold:
    w0 = 0.0 if seam == "y" else -FIN_T  # both land on the outside of the quarter
    if grow:
        profile = profile.buffer(grow, join_style="mitre")
    return cs(profile).extrude(FIN_T + 2 * grow).translate((0, 0, w0 - grow)).transform(split._affine(split._FRAMES[seam].T))


def sweep(poly, d, length: float = 400.0):
    """Area swept by `poly` translated along unit vector d by 0..length."""
    dx, dy = d[0] * length, d[1] * length
    parts = [poly, affinity.translate(poly, dx, dy)]
    for p in getattr(poly, "geoms", [poly]):
        for ring in [p.exterior, *p.interiors]:
            c = np.asarray(ring.coords)
            for a, b in zip(c[:-1], c[1:]):
                q = Polygon([a, b, b + (dx, dy), a + (dx, dy)])
                if q.area > 1e-9:
                    parts.append(q)
    return unary_union(parts)


def release_check(master, core, jacket, z0: float, z1: float, step: float = 1.0) -> dict:
    """Worst overlap (mm^2) when the part slides out of each piece, per slice."""
    s2 = 1 / np.sqrt(2)
    worst = {"core": (0.0, None), "jacket": (0.0, None)}
    for z in np.arange(z0 + step / 2, z1, step):
        part = to_poly(master.slice(z))
        if part.is_empty:
            continue
        for name, piece, d in (("core", core, (s2, s2)), ("jacket", jacket, (-s2, -s2))):
            hit = sweep(part, d).difference(part).intersection(to_poly(piece.slice(z))).area
            if hit > worst[name][0]:
                worst[name] = (hit, float(z))
    return {k: {"overlap_mm2": round(a, 3), "at_z": z} for k, (a, z) in worst.items()}


def ceilings(master: m3d.Manifold, z_floor: float) -> dict:
    """Area of faces with n_z < 0 (ceilings in both pours) by slope from horizontal."""
    mesh = master.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts)
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    area = 0.5 * np.linalg.norm(n, axis=1)
    nz = n[:, 2] / np.maximum(2 * area, 1e-12)
    zc = v[t].mean(axis=1)[:, 2]
    down = (nz < -1e-3) & (zc > z_floor + 0.01)
    slope = np.degrees(np.arccos(np.clip(-nz[down], -1, 1)))
    bins = [0, 5, 10, 15, 20, 30, 45, 90.01]
    h, _ = np.histogram(slope, bins, weights=area[down])
    return {f"{a:g}-{b:g} deg": round(float(x), 1) for a, b, x in zip(bins[:-1], bins[1:], h)}


def voxels(solid: m3d.Manifold, lo, hi, pitch: float = 0.5):
    """Occupancy of `solid` on a grid of cell centres lo + i * pitch (from slices)."""
    axes = [np.arange(a, b, pitch) for a, b in zip(lo, hi)]
    xx, yy = np.meshgrid(axes[0], axes[1], indexing="ij")
    occ = np.zeros([len(a) for a in axes], bool)
    for k, z in enumerate(axes[2]):
        sec = to_poly(solid.slice(float(z)))
        if not sec.is_empty:
            occ[:, :, k] = contains_xy(sec, xx, yy)
    return occ


def pour_loads(master: m3d.Manifold, jacket: m3d.Manifold, zb: float, z_t: float, pitch: float = 0.5) -> dict:
    """Hydrostatic loads in the two pours and the thickest epoxy section.

    Epoxy pour (front down, free surface at the rear plane): the gusset and the
    outer flare are ceilings, and the epoxy under them pushes the jacket up.
    The jacket can only rise by lifting the frame (it narrows upwards), so the
    frame needs weighting by at least the net uplift."""
    mesh = master.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts)
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    area = 0.5 * np.linalg.norm(n, axis=1)
    n = n / np.maximum(2 * area, 1e-12)[:, None]
    c = v[t].mean(axis=1)
    lo = np.minimum(v.min(axis=0), np.asarray(jacket.bounding_box()[:3])) - 2
    hi = np.maximum(v.max(axis=0), np.asarray(jacket.bounding_box()[3:])) + 2
    occ = voxels(jacket, lo, hi, pitch)
    ijk = np.clip(np.round((c + 0.6 * n - lo) / pitch).astype(int), 0, np.array(occ.shape) - 1)
    on_jacket = occ[ijk[:, 0], ijk[:, 1], ijk[:, 2]]
    p = EPOXY_G_CM3 * 1000 * G * (c[:, 2] - zb) * 1e-3  # Pa, depth below the rear plane
    uplift = float((p * -n[:, 2] * area)[on_jacket].sum() * 1e-6)  # pushes the jacket along +n; up = -z
    weight = jacket.volume() * 1e-9 * SILICONE_G_CM3 * 1000 * G
    dist = ndimage.distance_transform_edt(voxels(master, v.min(axis=0) - 2, v.max(axis=0) + 2, pitch)) * pitch
    return {
        "epoxy_pour": {
            "jacket_uplift_N": round(uplift, 2),
            "jacket_weight_N": round(weight, 2),
            "net_uplift_N": round(uplift - weight, 2),
            "frame_weight_kg_min": round(max(0.0, uplift - weight) / G, 2),
        },
        "silicone_pour": {
            # with the rear face sealed to the sheet the silicone presses the
            # master down; if silicone gets under it, it lifts with this force
            # minus the printed master's own weight
            "master_buoyancy_if_rear_leaks_N": round(master.volume() * 1e-9 * SILICONE_G_CM3 * 1000 * G, 2),
        },
        "thickest_section_mm": round(float(2 * dist.max()), 1),
    }


def build(design: dict, out: Path, tier: str = "print", master_stl: Path | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    mq = master_quadrant(design, tier)
    master = mq.master
    if master_stl is not None:
        import trimesh

        t = trimesh.load(master_stl)
        master = m3d.Manifold(m3d.Mesh(vert_properties=t.vertices.astype(np.float32), tri_verts=t.faces.astype(np.uint32)))
    z_b, z_t = mq.z_b, mq.z_t
    zb = z_b - ALLOW

    def drop_rear(v):  # the boss and bore walls are vertical at the rear face
        v = np.array(v)
        v[v[:, 2] < z_b + 1e-4, 2] = zb
        return v

    master = master.warp_batch(drop_rear)

    # Frame: T of silicone around the faceplate, narrowing at 45 degrees to T
    # around the driver boss (saves ~40 % silicone). Its section grows
    # towards the front, so the silicone lifts out of the front end and the
    # frame drops back over it, flipped, for the epoxy pour.
    wide = mq.qpoly.buffer(T, join_style="mitre")
    narrow = unary_union([to_poly(master.slice(zb + 0.25)), box(0, 0, 1, 1)]).convex_hull.buffer(T, join_style="mitre")
    z_l = mq.z_l
    z_s = max(zb, z_l - (wide.bounds[2] - narrow.bounds[2]))

    def loft(off: float) -> m3d.Manifold:
        a, b = narrow.buffer(off, join_style="mitre"), wide.buffer(off, join_style="mitre")
        return m3d.Manifold.batch_hull([prism(a, zb, z_s + 0.01), prism(b, z_l, z_t)])

    inner = loft(0.0)
    frame = loft(WALL) - inner
    profiles = {seam: fin_profile(seam_section(master, seam), seam_section(inner, seam, -FIN_T / 2), zb, z_t) for seam in ("y", "x")}
    fins = {seam: place_fin(p, seam) for seam, p in profiles.items()}
    fin_mismatch = profiles["x"].symmetric_difference(profiles["y"]).area
    for seam, p in profiles.items():  # grooves: the fins plus clearance
        frame = frame - place_fin(p, seam, FIT)
    clearance = min(
        to_poly(master.slice(z)).distance(to_poly(inner.slice(z)).exterior) for z in np.arange(zb + 0.5, z_t, 1.0)
    )

    # The fins' faces only touch the master, and coplanar touching faces (and
    # the end planes) can join the two pieces numerically; the silicone model
    # uses fins 0.02 mm fatter and stops 0.01 mm short of the end planes.
    cutters = place_fin(profiles["x"], "x", 0.02) + place_fin(profiles["y"], "y", 0.02)
    silicone = (inner ^ prism(box(-1e4, -1e4, 1e4, 1e4), zb + 0.01, z_t - 0.01)) - master - cutters
    pieces = sorted(silicone.decompose(), key=lambda m: -m.volume())
    probe = m3d.Manifold.cube((2, 2, 2)).translate((1, 1, z_t - 3))  # in the bowl, on the axis
    core = next(p for p in pieces if (p ^ probe).volume() > 0)
    jacket = next(p for p in pieces if p is not core)
    stray = sum(p.volume() for p in pieces if p is not core and p is not jacket)

    fin_flat = cs(profiles["y"]).extrude(FIN_T)
    files = {
        "master-quadrant.stl": master,
        "frame.stl": frame,
        "fin.stl": fin_flat,
    }
    previews = {"silicone-core.stl": core, "silicone-jacket.stl": jacket, "fin-x.stl": fins["x"], "fin-y.stl": fins["y"]}
    (out / "preview").mkdir(exist_ok=True)
    watertight = {name: stl(out / name, s) for name, s in files.items()}
    watertight.update({name: stl(out / "preview" / name, s) for name, s in previews.items()})

    rep = {
        "design": design.get("name"),
        "tier": tier if master_stl is None else str(master_stl),
        "units": "mm",
        "pieces": len(pieces),
        "stray_silicone_cm3": stray / 1000,
        "fin_x_vs_y_mismatch_mm2": round(fin_mismatch, 2),
        "watertight": watertight,
        "master_triangles": master.num_tri(),
        "quadrant_cm3": master.volume() / 1000,
        "quadrant_epoxy_g": master.volume() / 1000 * EPOXY_G_CM3,
        "silicone_cm3": {"core": core.volume() / 1000, "jacket": jacket.volume() / 1000},
        "silicone_g": {"core": core.volume() / 1000 * SILICONE_G_CM3, "jacket": jacket.volume() / 1000 * SILICONE_G_CM3, "total": (core.volume() + jacket.volume()) / 1000 * SILICONE_G_CM3},
        "min_silicone_around_part_mm": round(clearance, 2),
        "frame_step_z": {"narrow_until": z_s, "wide_from": z_l},
        "sizes_mm": {k: [round(b - a, 1) for a, b in zip(v.bounding_box()[:3], v.bounding_box()[3:])] for k, v in files.items()},
        "release": release_check(master, core, jacket, zb, z_t),
        "ceiling_area_mm2_by_slope": ceilings(master, zb),
        **pour_loads(master, jacket, zb, z_t),
        "z": {"rear_with_allowance": zb, "rear": z_b, "front": z_t},
    }
    (out / "mould.json").write_text(json.dumps(rep, indent=1, default=float))
    return rep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--tier", default="print", help="mesh tier for the master: print (fine) or preview (fast)")
    ap.add_argument("--master", type=Path, help="use this quadrant STL as the master instead of building it")
    a = ap.parse_args()
    rep = build(json.loads(Path(a.design).read_text()), Path(a.out), a.tier, a.master)
    print(json.dumps({k: rep[k] for k in ("pieces", "stray_silicone_cm3", "fin_x_vs_y_mismatch_mm2", "master_triangles", "quadrant_epoxy_g", "silicone_g", "min_silicone_around_part_mm", "release", "ceiling_area_mm2_by_slope", "epoxy_pour", "silicone_pour", "thickest_section_mm")}, indent=1, default=float))


if __name__ == "__main__":
    main()
