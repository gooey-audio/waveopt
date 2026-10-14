"""Silicone mould kit for one quadrant of a C4 (identical-quadrant) waveguide.

The quadrant cannot come out of a mould split on one flat plane: the
silicone filling the horn bowl narrows towards the throat, and the outer
body has a waist between the driver boss and the faceplate. So the kit
uses three silicone pieces:

  A   core: fills the horn bowl and covers the faceplate front. Poured
      first, mouth up, in printed tub `box-a`.
  B1, B2  jacket halves, split on the diagonal plane x = y: cut faces,
      outer body and flange. Poured mouth up in the printed `frame` on
      the `base`, one half at a time against the printed `divider`
      pieces (their bumps become registration keys).

Casting: A slab-down on the bench, B1 + B2 around it, `frame` around
them as the mother mould, then the epoxy is poured into the open rear
face (the driver face), which is sanded flat afterwards. A shallow
15-degree gusset under the faceplate (non-acoustic, behind the baffle)
means no surface traps air in any pour.

Holes are drilled after casting with printed jigs: seam dowels
(`jig-seam`, fits both cut faces of every part), faceplate screws
(`jig-faceplate`), and the 4 adapter-plate screws on the assembled rear
(`jig-rear`). `adapter-plate` (.stl/.dxf, 6 mm aluminium) carries the
driver on its tapped M6 holes from the horn side; it replaces the first
6 mm of the straight throat bore (the design's rear thickness is 14 mm,
14 + 6 = the usual 20 mm).

    python/.venv/bin/python scripts/dev/mould_kit.py design.json -o out/
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from types import SimpleNamespace

import manifold3d as m3d
import numpy as np
from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from waveopt_studio import export, geometry, split

SLAB = 10.0  # silicone over the faceplate front (A)
JACKET = 10.0  # silicone around the outer body (B)
WALL = 3.0  # printed walls
FIT = 0.3  # clearance for printed parts that locate on the master
GUSSET_DEG = 15.0
EPOXY_G_CM3 = 1.15
SILICONE_G_CM3 = 1.1
BIG = 1000.0


# ----------------------------------------------------------------- helpers
def cs(poly) -> m3d.CrossSection:
    polys = poly.geoms if hasattr(poly, "geoms") else [poly]
    contours = []
    for p in polys:
        contours.append(np.asarray(p.exterior.coords)[:-1])
        contours += [np.asarray(r.coords)[:-1] for r in p.interiors]
    return m3d.CrossSection(contours, m3d.FillRule.EvenOdd)


def prism(poly, z0: float, z1: float) -> m3d.Manifold:
    return cs(poly).extrude(z1 - z0).translate((0, 0, z0))


def slab_diag(half: float, z0: float, z1: float) -> m3d.Manifold:
    """|x - y| <= half * sqrt(2), i.e. a slab of thickness 2*half about x = y."""
    s = Polygon([(-BIG, -BIG - 2 * half * math.sqrt(2)), (BIG, BIG - 2 * half * math.sqrt(2)), (BIG, BIG + 2 * half * math.sqrt(2)), (-BIG, -BIG + 2 * half * math.sqrt(2))])
    return prism(s, z0, z1)


def to_poly(section: m3d.CrossSection):
    geom = Polygon()
    for c in section.to_polygons():
        if len(c) >= 3:
            geom = geom.symmetric_difference(Polygon(np.asarray(c)))
    return geom


def component_at(m: m3d.Manifold, p) -> m3d.Manifold:
    probe = m3d.Manifold.cube((0.2, 0.2, 0.2), True).translate(p)
    for c in m.decompose():
        if (c ^ probe).volume() > 0:
            return c
    raise ValueError(f"no component at {p}")


def stl(path: Path, solid: m3d.Manifold) -> None:
    # Collapse the near-zero-area slivers that booleans on coplanar faces
    # leave, so the files load as watertight in slicers.
    import io

    import trimesh

    raw = export.stl_bytes(solid.simplify(1e-3))
    t = trimesh.load(io.BytesIO(raw), file_type="stl")
    t.update_faces(t.nondegenerate_faces(height=1e-6))
    t.remove_unreferenced_vertices()
    t.merge_vertices()
    path.write_bytes(t.export(file_type="stl") if t.is_watertight else raw)
    return t.is_watertight


def hemi(c, offset: float, r: float) -> m3d.Manifold:
    """Hemisphere of radius r on the x = y plane's +n side (n = (1, -1, 0)/sqrt 2),
    based `offset` from the mid plane at point c."""
    dome = m3d.Manifold.sphere(r, 32) ^ m3d.Manifold.cube((2 * r + 2, 2 * r + 2, r + 1)).translate((-r - 1, -r - 1, 0))
    return dome.translate((0, 0, offset)).rotate((0, 90, 0)).rotate((0, 0, -45)).translate(tuple(c))


def rot_z(m: m3d.Manifold, quarter_turns: int) -> m3d.Manifold:
    return m.rotate((0, 0, 90 * quarter_turns))


# ----------------------------------------------------------------- the kit
def master_quadrant(design: dict, tier: str = "print") -> SimpleNamespace:
    """The cast part: print body (no holes: they are drilled after casting)
    plus the faceplate gusset, as the full C4 body and its x, y >= 0 quarter."""
    pb = geometry.print_body(design, tier)
    body = export._manifold_from(pb["mesh"])
    z_b = -design["print"]["rear_thickness"]
    z_t = design["depth"]
    z_l = z_t - design["faceplate"]["thickness"]
    r0 = 0.5 * design["throat"]["diameter"]

    front = to_poly(body.slice(z_t - 0.5))
    plate = Polygon(max(getattr(front, "geoms", [front]), key=lambda p: p.area).exterior)
    hw = plate.bounds[2]
    quad = box(0, 0, BIG, BIG)
    qpoly = plate.intersection(quad)

    q_box = prism(box(0, 0, BIG, BIG), z_b - 1, z_t + SLAB + 1)
    q = body ^ q_box

    # Work on the full body and cut to the quarter at the end: faces that lie
    # exactly on the cut planes would otherwise join separate air regions.
    # Cavity (bowl + bore), used to keep added material out of it.
    # The probe prism is inset from the plate edge and overshoots the front so
    # no face is shared with the body.
    inset = plate.buffer(-0.5)
    cavity = component_at(prism(inset, z_b, z_t + 1) - body, (0.0, 0.0, z_t - 1))
    # Gusset: hull of the plate outline at the ledge and an apex on the axis.
    # Inset 0.05 mm: on the plate's own rim edge the two solids would only
    # touch along that edge, which leaves non-manifold edges in the STL.
    rim = plate.buffer(-0.05, join_style="mitre")
    pts = [(x, y, z_l) for x, y in np.asarray(rim.exterior.coords)[:-1]]
    pts.append((0.0, 0.0, z_l - math.tan(math.radians(GUSSET_DEG)) * hw))
    master_full = body + (m3d.Manifold.hull_points(pts) - cavity)
    master = master_full ^ q_box
    return SimpleNamespace(pb=pb, body=body, q=q, master_full=master_full, master=master, plate=plate, hw=hw, qpoly=qpoly, q_box=q_box, inset=inset, z_b=z_b, z_t=z_t, z_l=z_l, r0=r0)


def build(design: dict, out: Path, tier: str = "print") -> dict:
    out.mkdir(parents=True, exist_ok=True)
    mq = master_quadrant(design, tier)
    pb, q, master_full, master = mq.pb, mq.q, mq.master_full, mq.master
    plate, hw, qpoly, q_box, inset = mq.plate, mq.hw, mq.qpoly, mq.q_box, mq.inset
    z_b, z_t, z_l, r0 = mq.z_b, mq.z_t, mq.z_l, mq.r0

    # Silicone A: bowl + bore + slab over the faceplate front, inside the quarter prism.
    a = (component_at(prism(inset, z_b, z_t + 1) - master_full, (0.0, 0.0, z_t - 1)) + prism(plate, z_t, z_t + SLAB)) ^ q_box

    # Tub for A (mouth up, master stands on its rear face).
    box_a = prism(qpoly.buffer(FIT + WALL, join_style="mitre"), z_b - WALL, z_t + SLAB) - prism(qpoly.buffer(FIT, join_style="mitre"), z_b, z_t + SLAB + 1)

    # Jacket: frame on a base. The master+A footprint sits in a 1.5 mm pocket
    # whose floor is the rear-face plane z_b; the divider seats in a groove.
    pocket_d = 1.5
    g = qpoly.buffer(JACKET)
    foot = to_poly((master + a).slice(z_b + 0.2))
    base_top = z_b + pocket_d
    base = prism(g.buffer(WALL + 2.3), base_top - 5.5, base_top) + prism(g.buffer(WALL + 2.3).difference(g.buffer(WALL + FIT)), base_top, base_top + 3)
    base = base - prism(foot.buffer(FIT), z_b, base_top + 0.01) - (slab_diag(1.2, z_b, base_top + 0.01) ^ prism(g, z_b - 1, base_top + 1))
    frame = prism(g.buffer(WALL), base_top, z_t + SLAB) - prism(g, base_top - 1, z_t + SLAB + 1)
    frame = frame - (slab_diag(1.2, base_top - 1, z_t + SLAB + 1) ^ prism(g.buffer(1.5), base_top - 1, z_t + SLAB + 1))

    solid_ab = master + a
    jacket = prism(g, base_top, z_t + SLAB) - solid_ab
    # 0.2 mm clear of the flange edge: the slab outline and the meshed flange
    # edge differ by hundredths of a mm, which would leave a knife edge.
    divider = (prism(g.buffer(1.4), z_b, z_t + SLAB) ^ slab_diag(1.0, z_b, z_t + SLAB)) - solid_ab - prism(plate.buffer(0.2), z_l, z_t + SLAB + 1)
    # Registration keys: hemispheres on the +n (x > y) face of the divider.
    # B1 (x >= y) is poured first and gets dimples; B2 fills them.
    keys = []
    mid = slab_diag(1.0, -BIG, BIG)
    for piece in divider.decompose():
        lo, hi = np.array(piece.bounding_box()[:3]), np.array(piece.bounding_box()[3:])
        cands = []
        for t in np.linspace(0.1, 0.9, 9):
            for zz in np.linspace(lo[2] + 8, hi[2] - 8, 7):
                x = lo[0] + t * (hi[0] - lo[0])
                probe = m3d.Manifold.sphere(7.0, 16).translate((x, x, zz))
                if abs((probe ^ piece).volume() - (probe ^ mid).volume()) < 1e-3 * (probe ^ mid).volume():
                    cands.append(np.array([x, x, zz]))
        chosen = []
        for c in cands:
            if all(np.linalg.norm(c - o) > 35 for o in chosen):
                chosen.append(c)
        keys += [hemi(c, 1.0, 4.0) for c in chosen[:4]]
    if keys:
        keys = m3d.Manifold.batch_boolean(keys, m3d.OpType.Add)
        divider = divider + keys
    side1 = prism(Polygon([(-BIG, -BIG), (BIG, BIG), (BIG, -BIG)]), -BIG, BIG)  # x >= y
    b1 = jacket ^ side1
    b2 = jacket - side1
    if keys:
        b1 = b1 - keys
        b2 = b2 + keys

    # Full assembled cast (4 turned copies) for dowel placement.
    full = master_full
    pins = split.place_pins_c4(full, 6.0, 12.0)
    seam_pins = [p for p in pins["y"] if p["center"][0] > 0]

    # ---- jigs
    sec = split._section(master_full, "y").intersection(box(0, -BIG, BIG, BIG))  # (u = x, v = z)
    jt = 4.0
    seam_plate = cs(sec).extrude(jt).translate((0, 0, -jt / 2))
    seam_parts = [seam_plate]
    for p in seam_pins:
        u, v = p["center"][0], p["center"][2]
        seam_parts.append(m3d.Manifold.cylinder(2 * 8 + jt, 6.5, 6.5, 32).translate((u, v, -8 - jt / 2)))
    xs = sec.bounds
    # Lips (both faces, so one jig fits both cut faces of every part): rear face and flange edge.
    seam_parts.append(m3d.Manifold.cube((xs[2] - r0 - 8, 4, 2 * 10 + jt)).translate((r0 + 4, z_b - 4, -10 - jt / 2)))
    seam_parts.append(m3d.Manifold.cube((4, z_t - z_l, 2 * 10 + jt)).translate((hw, z_l, -10 - jt / 2)))
    seam_jig = m3d.Manifold.batch_boolean(seam_parts, m3d.OpType.Add)
    seam_jig = seam_jig - m3d.Manifold.batch_boolean([m3d.Manifold.cylinder(60, 3.1, 3.1, 32).translate((p["center"][0], p["center"][2], -30)) for p in seam_pins], m3d.OpType.Add)
    seam_jig = seam_jig.rotate((90, 0, 0))  # (u, v, w) -> (x = u, y = -w, z = v)

    fp_holes = [h for h in pb["holes"] if h["kind"] == "faceplate" and h["center"][0] > 0 and h["center"][1] > 0]
    fj = prism(qpoly, z_t, z_t + jt)
    fj = fj + prism(qpoly.difference(qpoly.buffer(-4)).intersection(box(hw - 4, -1, BIG, BIG).union(box(-1, hw - 4, BIG, BIG))), z_t - 8, z_t)
    fj = fj + m3d.Manifold.batch_boolean([m3d.Manifold.cylinder(10, 6, 6, 32).translate((*h["center"], z_t)) for h in fp_holes], m3d.OpType.Add)
    fj = fj - m3d.Manifold.batch_boolean([m3d.Manifold.cylinder(40, 2.8, 2.8, 32).translate((*h["center"], z_t - 20)) for h in fp_holes], m3d.OpType.Add)

    drv = design["print"]["driver"]
    rr = 0.5 * drv["bolt_circle"]
    rj = m3d.Manifold.cylinder(jt, rr + 15, rr + 15, 128).translate((0, 0, z_b - jt))
    rj = rj + m3d.Manifold.cylinder(14, r0 - 0.15, r0 - 0.15, 64).translate((0, 0, z_b - 0.01))
    angs = [math.radians(drv["angle_deg"] + 360 * i / drv["bolt_count"]) for i in range(drv["bolt_count"])]
    rj = rj + m3d.Manifold.batch_boolean([m3d.Manifold.cylinder(10, 6, 6, 32).translate((rr * math.cos(t), rr * math.sin(t), z_b - jt - 10)) for t in angs], m3d.OpType.Add)
    rj = rj - m3d.Manifold.batch_boolean([m3d.Manifold.cylinder(40, 2.15, 2.15, 32).translate((rr * math.cos(t), rr * math.sin(t), z_b - 30)) for t in angs], m3d.OpType.Add)
    # Seam notches at 0/90/180/270 so the jig sits square to the seams.
    rj = rj - m3d.Manifold.batch_boolean([m3d.Manifold.cube((6, 6, 20), True).translate(((rr + 15) * math.cos(k * math.pi / 2), (rr + 15) * math.sin(k * math.pi / 2), z_b)) for k in range(4)], m3d.OpType.Add)
    rj = rj - m3d.Manifold.cylinder(40, 4, 4, 32).translate((0, 0, z_b - 30))  # sight hole

    # ---- adapter plate (driver side down; countersinks face the horn)
    pr, pt = 80.0, 6.0
    plate_m = m3d.Manifold.cylinder(pt, pr, pr, 192)
    holes = [m3d.Manifold.cylinder(20, r0, r0, 96).translate((0, 0, -5))]
    dxf = [(0, 0, pr), (0, 0, r0)]
    for k in range(4):
        t = k * math.pi / 2
        x, y = 38.0 * math.cos(t), 38.0 * math.sin(t)
        holes.append(m3d.Manifold.cylinder(20, 3.3, 3.3, 32).translate((x, y, -5)))
        holes.append(m3d.Manifold.cylinder(3.35, 3.3, 6.65, 32).translate((x, y, pt - 3.35 + 0.001)))
        dxf.append((x, y, 3.3))
        t2 = math.radians(drv["angle_deg"]) + t
        x2, y2 = rr * math.cos(t2), rr * math.sin(t2)
        holes.append(m3d.Manifold.cylinder(20, 2.75, 2.75, 32).translate((x2, y2, -5)))
        dxf.append((x2, y2, 2.75))
    plate_m = plate_m - m3d.Manifold.batch_boolean(holes, m3d.OpType.Add)

    files = {
        "master-quadrant.stl": master,
        "box-a.stl": box_a,
        "jacket-base.stl": base,
        "jacket-frame.stl": frame,
        "jig-seam.stl": seam_jig,
        "jig-faceplate.stl": fj,
        "jig-rear.stl": rj,
        "adapter-plate.stl": plate_m,
        "silicone-a.stl": a,
        "silicone-b1.stl": b1,
        "silicone-b2.stl": b2,
    }
    for i, piece in enumerate(divider.decompose(), 1):
        files[f"divider-{i}.stl"] = piece
    (out / "preview").mkdir(exist_ok=True)
    watertight = {name: stl(out / ("preview" if name.startswith("silicone-") else ".") / name, solid) for name, solid in files.items()}
    write_dxf(out / "adapter-plate.dxf", dxf)

    thick = max_thickness(sec)
    rep = {
        "design": design.get("name"),
        "watertight": watertight,
        "units": "mm",
        "quadrant_cm3": master.volume() / 1000,
        "quadrant_epoxy_g": master.volume() / 1000 * EPOXY_G_CM3,
        "gusset_cm3": (master.volume() - q.volume()) / 1000,
        "thickest_section_mm": thick,
        "silicone_cm3": {"A": a.volume() / 1000, "B1": b1.volume() / 1000, "B2": b2.volume() / 1000},
        "silicone_g": {k: v / 1000 * SILICONE_G_CM3 for k, v in {"A": a.volume(), "B1": b1.volume(), "B2": b2.volume()}.items()},
        "sizes_mm": {k: [round(b - a_, 1) for a_, b in zip(v.bounding_box()[:3], v.bounding_box()[3:])] for k, v in files.items()},
        "dowels": [{"r": p["center"][0], "z": p["center"][2]} for p in seam_pins],
        "dowel": {"diameter": 6.0, "depth_each_side": 12.0},
        "faceplate_holes_q1": [h["center"] for h in fp_holes],
        "plate_screws": {"circle": drv["bolt_circle"], "angles_deg": [math.degrees(t) for t in angs]},
        "z": {"rear": z_b, "ledge": z_l, "front": z_t},
    }
    (out / "kit.json").write_text(json.dumps(rep, indent=1, default=float))
    return rep


def max_thickness(sec) -> float:
    """Diameter of the largest circle inside the seam section (thickest wall)."""
    lo_u, lo_v, hi_u, hi_v = sec.bounds
    uu, vv = np.meshgrid(np.arange(lo_u, hi_u, 0.5), np.arange(lo_v, hi_v, 0.5))
    from shapely import contains_xy, distance, points

    inside = contains_xy(sec, uu.ravel(), vv.ravel())
    d = distance(sec.boundary, points(uu.ravel()[inside], vv.ravel()[inside]))
    return float(2 * d.max())


def write_dxf(path: Path, circles) -> None:
    """Minimal R12 DXF: circles only (mm)."""
    rows = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for x, y, r in circles:
        rows += ["0", "CIRCLE", "8", "0", "10", f"{x:.4f}", "20", f"{y:.4f}", "30", "0.0", "40", f"{r:.4f}"]
    rows += ["0", "ENDSEC", "0", "EOF"]
    path.write_text("\n".join(rows) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--tier", default="print", help="mesh tier for the master: print (fine) or preview (fast)")
    a = ap.parse_args()
    rep = build(json.loads(Path(a.design).read_text()), Path(a.out), a.tier)
    print(json.dumps({k: rep[k] for k in ("quadrant_cm3", "quadrant_epoxy_g", "gusset_cm3", "thickest_section_mm", "silicone_g", "sizes_mm")}, indent=1, default=float))


if __name__ == "__main__":
    main()
