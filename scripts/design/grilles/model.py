"""Rigid grille over a flush circular piston. All dimensions in mm, +z forward."""

from dataclasses import dataclass

import numpy as np
import shapely as sh
import triangle
import trimesh
from shapely.affinity import scale


@dataclass(frozen=True)
class Grille:
    family: str
    aperture: float  # horizontal semi-axis
    rib: float
    depth: float
    gap: float
    rim: float = 3
    rise: float = 0


def oval(x, y, a, b, n=12):
    return scale(sh.Point(x, y).buffer(1, quad_segs=n), a, b)


def stroke(points, width):
    return sh.LineString(points).buffer(width / 2, quad_segs=3)


def outline(g):
    """Build just the positive quadrant. Reflect after triangulation."""
    a, w = g.aperture, g.rib
    if not (
        10 <= a <= 33 and 1.5 <= w <= 8 and 2 <= g.depth <= 20 and 2 <= g.gap <= 25
    ):
        raise ValueError("dimensions outside study range")
    if not (0 <= g.rise <= 12 and 0 <= g.rim <= 11):
        raise ValueError("invalid crown or rim")
    if g.family == "Iris" and 0.44 * a <= w:
        raise ValueError("rib closes the central eye")
    frame = oval(0, 0, 44, 44, 18) - oval(0, 0, a, 33)
    if g.family == "Ring":
        ribs = []
    elif g.family == "Willow":
        # Midrib and arcing secondary veins.
        ribs = [sh.box(-w / 2, -1, w / 2, 36)]
        for y in (-1, 12):
            ribs.append(
                stroke(
                    [(0, y + 2), (0.32 * a, y + 5), (0.7 * a, y + 12), (a, y + 22)], w
                )
            )
    elif g.family == "Iris":
        # Petal windows between a central eye and the surround.
        ribs = [
            oval(0, 0, 0.44 * a, 13) - oval(0, 0, 0.44 * a - w, 13 - w),
            stroke([(0.28 * a, 8), (0.85 * a, 26)], w),
        ]
    elif g.family == "Delta":
        # Forked bridge around a lenticular central island.
        ribs = [
            oval(0, 0, 0.32 * a, w * 1.35),
            stroke([(0, 0), (0.52 * a, 0), (a, 13)], w),
        ]
    elif g.family == "Reef":
        # Perforated screen, staggered pores.
        holes = []
        for i in range(-2, 3):
            for j in range(-3, 4):
                x, y = i * 0.4 * a, (j + 0.5 * (i % 2)) * 11.6
                if (x / a) ** 2 + (y / 33) ** 2 < 0.88:
                    holes.append(oval(x, y, 0.225 * a - w / 2, 6.1 - w / 2, 4))
        ribs = [oval(0, 0, a + 1, 34) - sh.union_all(holes)]
    elif g.family == "Coral":
        # Open central oculus surrounded by twelve radial pores.
        holes = [oval(0, 0, a * 0.52, 17)]
        for theta in np.arange(12) * np.pi / 6:
            holes.append(
                oval(
                    0.755 * a * np.cos(theta),
                    24.9 * np.sin(theta),
                    0.21 * a - w / 2,
                    7 - w / 2,
                    5,
                )
            )
        ribs = [oval(0, 0, a + 1, 34) - sh.union_all(holes)]
    elif g.family == "Lotus":
        # A single six-lobed radial spline touches the rim at six tips.
        u = np.linspace(0, np.pi / 2, 31)
        r = 0.73 + 0.27 * np.cos(6 * u)
        ribs = [stroke(np.column_stack((a * r * np.cos(u), 33 * r * np.sin(u))), w)]
    elif g.family == "Manta":
        # Swept arches enclosing paired side fins.
        ribs = [
            stroke([(0, 16), (0.4 * a, 14), (0.73 * a, 8), (a, 0)], w),
            oval(a, 0, 0.34 * a, 2 * w),
        ]
    else:
        raise ValueError(g.family)
    if g.rim:
        window = oval(0, 0, a, 33)
        boss = stroke([(27.4, 27.4), (a * 0.63, 21)], 9)
        frame = (window.buffer(g.rim, quad_segs=2) | boss) - window
        ribs = [rib & window.buffer(1) for rib in ribs]
    hole = oval(27.4, 27.4, 1.8, 1.8, 4)
    p = ((sh.union_all([frame, *ribs]) - hole) & sh.box(0, 0, 44, 44)).simplify(0.06)
    if p.geom_type != "Polygon" or not p.is_valid:
        raise ValueError("disconnected grille")
    return p


def cap(poly, h, seam=None):
    # Triangle segments constrain both holes and the piston perimeter.
    points, lines, holes = [], [], []
    for ring in [poly.exterior, *poly.interiors]:
        first = len(points)
        points.extend(list(ring.coords)[:-1])
        lines.extend((i, i + 1) for i in range(first, len(points) - 1))
        lines.append((len(points) - 1, first))
        if first:
            holes.append(sh.Polygon(ring).representative_point().coords[0])
    if seam is not None:
        start = len(points)
        points.extend(seam)
        lines.extend((i, i + 1) for i in range(start, len(points) - 1))
    data = {"vertices": points, "segments": lines}
    if holes:
        data["holes"] = holes
    mesh = triangle.triangulate(data, f"pq25a{0.21 * h * h:.5f}Q")
    return mesh["vertices"], mesh["triangles"].astype(int)


def slab(poly, h, bottom, depth, source=False):
    if not 1 <= h <= 12:
        raise ValueError("nominal mesh size must be 1–12 mm")
    seam = None
    if source:
        seam = list(oval(0, 0, 30, 30, 16).exterior.coords)[-17:]
        if not np.allclose([seam[0], seam[-1]], [(0, 30), (30, 0)]):
            raise ValueError(
                "expected clockwise circle beginning on the positive x axis"
            )
        seam[0], seam[-1] = (0, 30), (30, 0)
    xy, faces = cap(poly, h, seam)
    n = len(xy)
    # Boundary directed CCW about material. Leave mirror planes open.
    edges = np.vstack([faces[:, [i, (i + 1) % 3]] for i in range(3)])
    _, idx, counts = np.unique(
        np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True
    )
    edges = edges[idx[counts == 1]]
    edges = edges[(xy[edges].max(axis=1) > 1e-8).all(axis=1)]
    verts = [(*p, z) for z in (bottom, bottom + depth) for p in xy]
    tris = [*faces[:, ::-1], *(faces + n)]
    layers = int(np.ceil(depth / (h * 0.7)))
    prev = np.arange(n)
    for layer in range(1, layers + 1):
        nxt = np.arange(n) + n
        if layer < layers:
            for i in np.unique(edges):
                nxt[i] = len(verts)
                verts.append((*xy[i], bottom + depth * layer / layers))
        for i, j in edges:
            tris.extend([(prev[i], prev[j], nxt[j]), (prev[i], nxt[j], nxt[i])])
        prev = nxt
    tags = np.full(len(tris), 5 if source else 31)
    if source:
        # Classify against the actual faceted source boundary.
        inside = sh.contains_xy(oval(0, 0, 30, 30, 16), *xy[faces].mean(axis=1).T)
        tags[len(faces) : 2 * len(faces)][inside] = 2
    return np.array(verts), np.array(tris), tags


def grille_mesh(g, h):
    v, t, tags = slab(outline(g), h, 0, g.depth)
    # Compact smooth crown with a flat mounting land.
    v[:, 2] += (
        g.rise
        * np.clip(1 - (v[:, 0] / g.aperture) ** 2 - (v[:, 1] / 33) ** 2, 0, 1) ** 2
    )
    return v, t, tags


def assembly(g=None, h=6):
    disk = oval(0, 0, 46, 46, 18) & sh.box(0, 0, 46, 46)
    v, t, tags = slab(disk, h, -16, 16, True)
    if g:
        vg, tg, gtags = grille_mesh(g, h)
        vg[:, 2] += g.gap
        t = np.vstack([t, tg + len(v)])
        v = np.vstack([v, vg])
        tags = np.r_[tags, gtags]
    return {
        "depth": 0,
        "mesh": {
            "vertices": v.tolist(),
            "triangles": t.tolist(),
            "tags": tags.tolist(),
            "symmetry": "xy",
        },
    }


def solid(g, h=6):
    v, t, _ = grille_mesh(g, h)
    for axis in (0, 1):
        mirror = v.copy()
        mirror[:, axis] *= -1
        t = np.vstack([t, t[:, ::-1] + len(v)])
        v = np.vstack([v, mirror])
    m = trimesh.Trimesh(v, t)
    if not m.is_volume or m.body_count != 1:
        raise ValueError("invalid solid")
    return m


def slant(h):
    """Transfer the actual horn-cli plates onto the same piston, mirroring y only for the body."""
    from copy import deepcopy

    from waveopt_studio import geometry

    design = deepcopy(
        next(d for d in geometry.presets() if d["name"].startswith("Lens demo"))
    )
    design["lens"].update(
        width=72,
        height=64,
        center_depth=4,
        plate_count=6,
        spread_deg=100,
        wavefront_radius=0,
        standoff=4,
    )
    result = geometry.bem_mesh(design, "lens-full", scale=h / 7)
    plates = result["mesh"]
    faces = np.array(plates["triangles"])[np.array(plates["tags"]) == 31]
    ids, idx = np.unique(faces.ravel(), return_inverse=True)
    lens = np.array(plates["vertices"])[ids]
    lens[:, 2] -= result["depth"]
    body = assembly(None, h)["mesh"]
    v, t = np.array(body["vertices"]), np.array(body["triangles"])
    half = trimesh.Trimesh(
        np.vstack([v, v * [1, -1, 1]]), np.vstack([t, t[:, ::-1] + len(v)])
    )
    return {
        "depth": 0,
        "mesh": {
            "vertices": np.vstack([half.vertices, lens]).tolist(),
            "triangles": np.vstack(
                [half.faces, idx.reshape(-1, 3) + len(half.vertices)]
            ).tolist(),
            "tags": body["tags"] * 2 + [31] * len(faces),
            "symmetry": "x",
        },
    }
