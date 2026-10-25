"""Repair and orient uploaded cabinet models.

Accepted inputs, in order of preference:

1. a closed exterior surface (a solid block of the cabinet);
2. an exterior with the radiator openings left open: planar boundary
   loops are closed with flat caps and returned as suggested radiators;
3. a walled model (outer shell plus a closed inner cavity shell): the
   inner shell gives the measured internal volume;
4. a walled model with the driver and port holes cut through the baffle
   into the cavity: the holes in the largest holed planar face are
   plugged flush (2 mm deep), which seals the cavity (measured volume)
   and leaves a closed exterior; the holes become suggested radiators.

Anything else that stays open into the cavity falls back to the convex
hull, with a warning.

The result is in studio cabinet coordinates (mm): baffle in the z = 0
plane facing +Z, centred in x/y.
"""

from __future__ import annotations

import io

import numpy as np

UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}


def load_parts(data: bytes, filename: str, units: str = "auto"):
    """Load, clean and union the bodies in a file. Returns (trimesh, notes)."""
    import trimesh

    ext = filename.rsplit(".", 1)[-1].lower()
    t = trimesh.load(io.BytesIO(data), file_type=ext, force="mesh")
    if not isinstance(t, trimesh.Trimesh) or len(t.faces) == 0:
        raise ValueError("no triangles found in the file")
    notes: list[str] = []
    size = float((t.bounds[1] - t.bounds[0]).max())
    if units == "auto":
        units = "m" if size < 5.0 else "mm"
        if units != "mm":
            notes.append(f"model is {size:.2f} units across: read as metres")
    t.apply_scale(UNITS[units])
    t.merge_vertices(digits_vertex=3)
    t.update_faces(t.area_faces > 1e-6)  # CAD exports carry zero-area slivers
    t.remove_unreferenced_vertices()
    t.merge_vertices(digits_vertex=3)
    return t, notes


def _loops(t) -> list[np.ndarray]:
    """Boundary loops (vertex index cycles) of an open mesh."""
    import trimesh

    edges = t.edges_sorted
    groups = trimesh.grouping.group_rows(edges, require_count=1)
    boundary = t.edges[groups]
    nxt: dict[int, list[int]] = {}
    for a, b in boundary:
        nxt.setdefault(int(a), []).append(int(b))
    loops, seen = [], set()
    for start in list(nxt):
        if start in seen:
            continue
        loop, v = [], start
        while v not in seen and v in nxt:
            seen.add(v)
            loop.append(v)
            v = nxt[v][0]
        if len(loop) >= 3:
            loops.append(np.array(loop))
    return loops


def cap_loops(t) -> tuple[object, list[dict]]:
    """Close planar boundary loops with fan caps; each cap is a radiator
    suggestion {centre, normal, equivalent_radius, circularity}."""
    import trimesh

    suggestions = []
    verts = [t.vertices]
    faces = [t.faces]
    n0 = len(t.vertices)
    for loop in _loops(t):
        p = t.vertices[loop]
        c = p.mean(axis=0)
        # Plane fit; skip clearly non-planar loops.
        _, s, vt = np.linalg.svd(p - c)
        n = vt[2]
        if s[2] > 0.05 * s[0]:
            continue
        ring = np.r_[loop, loop[:1]]
        q = t.vertices[ring]
        area_vec = 0.5 * np.cross(q[:-1] - c, q[1:] - c).sum(axis=0)
        area = float(np.linalg.norm(area_vec))
        perim = float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum())
        idx = n0 + len(verts) - 1  # cap centres follow the original vertices
        verts.append(c[None, :])
        cap = np.c_[np.full(len(loop), idx), loop[1:].tolist() + loop[:1].tolist(), loop]
        faces.append(cap)
        suggestions.append({"centre": c, "normal": n, "equivalent_radius": float(np.sqrt(area / np.pi)), "circularity": float(4 * np.pi * area / max(perim**2, 1e-12)), "area_mm2": area})
    if len(verts) == 1:
        return t, []
    v = np.vstack(verts)
    f = np.vstack(faces)
    m = trimesh.Trimesh(v, f, process=False)
    trimesh.repair.fix_winding(m)
    if m.is_watertight and m.volume < 0:
        m.invert()
    return m, suggestions


def _edge_loops(edges: np.ndarray) -> list[np.ndarray]:
    """Vertex cycles from an unordered set of boundary edges."""
    adj: dict[int, list[int]] = {}
    for a, b in edges:
        adj.setdefault(int(a), []).append(int(b))
        adj.setdefault(int(b), []).append(int(a))
    loops, seen = [], set()
    for start in adj:
        if start in seen:
            continue
        loop, prev, v = [start], None, start
        seen.add(start)
        while True:
            nxt = [w for w in adj[v] if w != prev and (w not in seen or (w == start and len(loop) > 2))]
            if not nxt or nxt[0] == start:
                break
            prev, v = v, nxt[0]
            seen.add(v)
            loop.append(v)
        if len(loop) >= 3:
            loops.append(np.array(loop))
    return loops


def baffle_holes(t, min_frac: float = 0.02) -> tuple[np.ndarray, list[np.ndarray]] | None:
    """The planar face with the largest cut-out area: (normal, hole loops)."""
    best = None
    for i in np.argsort(-t.facets_area)[:16] if len(t.facets) else []:
        if t.facets_area[i] < min_frac * t.area:
            continue
        n = t.face_normals[t.facets[i][0]]
        loops = _edge_loops(t.facets_boundary[i])
        if len(loops) < 2:
            continue
        rot = _plane_frame(n)
        areas = []
        for lp in loops:
            q = t.vertices[lp] @ rot
            areas.append(0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1))))
        order = np.argsort(areas)[::-1]
        holes = [loops[k] for k in order[1:]]
        hole_area = float(sum(areas[k] for k in order[1:]))
        # The inside of a holed panel has the same holes: take the outer side.
        out = float((t.vertices[t.faces[t.facets[i][0], 0]] - t.centroid) @ n)
        key = (round(hole_area, 1), out)
        if out > 0 and (best is None or key > best[0]):
            best = (key, n, holes)
    return None if best is None else (best[1], best[2])


def _plane_frame(n) -> np.ndarray:
    """3×3 matrix whose columns are an in-plane basis (u, v) and n."""
    n = np.asarray(n, float) / np.linalg.norm(n)
    a = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, a)
    u /= np.linalg.norm(u)
    return np.c_[u, np.cross(n, u), n]


def plug_holes(t, n, holes: list[np.ndarray], depth: float = 2.0):
    """Plug cut-outs flush with the baffle; returns (trimesh, suggestions)."""
    import manifold3d as m3d
    import trimesh
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient as orient2d

    from .meshops import _manifold

    body = _manifold(t.vertices, t.faces)
    frame = _plane_frame(n)
    suggestions = []
    for lp in holes:
        p3 = t.vertices[lp]
        q = p3 @ frame
        z0 = float(q[:, 2].mean())
        poly = orient2d(Polygon(q[:, :2]).buffer(0.02))
        plug = m3d.CrossSection([np.asarray(poly.exterior.coords)[:-1]]).extrude(depth).translate((0.0, 0.0, z0 - depth))
        mat = np.hstack([frame, np.zeros((3, 1))])
        body = body + plug.transform(mat.tolist())
        area, perim = float(Polygon(q[:, :2]).area), float(Polygon(q[:, :2]).length)
        c2 = Polygon(q[:, :2]).centroid
        centre = frame @ np.array([c2.x, c2.y, z0])
        suggestions.append({"centre": centre, "normal": np.asarray(n, float), "equivalent_radius": float(np.sqrt(area / np.pi)), "circularity": float(4 * np.pi * area / max(perim**2, 1e-12)), "area_mm2": area})
    m = body.to_mesh()
    return trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts)), suggestions


def orient(t, suggestions: list[dict]) -> tuple[object, list[dict], list[str]]:
    """Rotate so the baffle faces +Z with its plane at z = 0, centred in x/y.

    The baffle is the face holding the suggested openings, else an
    existing +Z face, else the largest planar face."""
    from .cabinet import _rotation_to

    notes = []
    n = None
    if suggestions:
        big = max(suggestions, key=lambda s: s["area_mm2"])
        n = np.asarray(big["normal"], float)
        # Openings point out of the body.
        if np.dot(n, big["centre"] - t.centroid) < 0:
            n = -n
    else:
        big = [i for i in np.argsort(-t.facets_area)[:16] if t.facets_area[i] > 0.02 * t.area] if len(t.facets) else []
        plusz = [i for i in big if t.face_normals[t.facets[i][0]][2] > 0.99]
        if plusz:
            n = np.array([0.0, 0.0, 1.0])
        elif big:
            n = np.asarray(t.face_normals[t.facets[big[0]][0]], float)
            notes.append("no openings found: the largest flat face is taken as the baffle")
        else:
            notes.append("no planar baffle found: kept the model's +Z as the front")
            n = np.array([0.0, 0.0, 1.0])
    rot = _rotation_to(n).T  # takes n to +Z
    M = np.eye(4)
    M[:3, :3] = rot
    t = t.copy()
    t.apply_transform(M)
    lo, hi = t.bounds
    shift = np.array([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -hi[2]])
    t.apply_translation(shift)
    out = []
    for s in suggestions:
        c = rot @ np.asarray(s["centre"], float) + shift
        nn = rot @ np.asarray(s["normal"], float)
        if nn[2] < 0 and abs(c[2]) < 1.0:
            nn = -nn
        out.append({**s, "centre": c, "normal": nn})
    return t, out, notes


def detect_symmetry(t, samples: int = 3000) -> str:
    """Mirror symmetry about x = 0 (and y = 0) from sampled surface points."""
    import trimesh

    size = float((t.bounds[1] - t.bounds[0]).max())
    pts, _ = trimesh.sample.sample_surface(t, samples, seed=1)
    tol = 0.004 * size

    def mirrored(axis: int) -> bool:
        q = pts.copy()
        q[:, axis] *= -1
        _, d, _ = trimesh.proximity.closest_point(t, q)
        return float(np.percentile(d, 98)) < tol

    if not mirrored(0):
        return "off"
    return "xy" if mirrored(1) else "x"


def repair(data: bytes, filename: str, wall_mm: float = 18.0, units: str = "auto") -> tuple[object, dict]:
    """Full pipeline. Returns (exterior trimesh, info)."""
    t, notes = load_parts(data, filename, units)
    parts = [p for p in t.split(only_watertight=False) if len(p.faces) >= 0.002 * len(t.faces)]
    closed, opened = [], []
    suggestions: list[dict] = []
    for p in parts:
        if not p.is_watertight:
            p, sug = cap_loops(p)
            suggestions += sug
        if p.is_watertight:
            if p.volume < 0:
                p.invert()
            closed.append(p)
        else:
            opened.append(p)
    if not closed:
        raise ValueError("could not close the model: export a watertight cabinet (or one with only the radiator openings left open)")
    if opened:
        notes.append(f"{len(opened)} open fragment(s) ignored")
    closed.sort(key=lambda p: -abs(p.volume))
    if len(closed) == 1 and not suggestions:
        found = baffle_holes(closed[0])
        if found is not None:
            plugged, sug = plug_holes(closed[0], *found)
            shells = [p for p in plugged.split(only_watertight=False) if p.is_watertight]
            if shells:
                suggestions += sug
                closed = sorted(shells, key=lambda p: -abs(p.volume))
    outer = closed[0]
    vb_measured = None
    inner = [p for p in closed[1:] if np.all(p.bounds[0] >= outer.bounds[0] - 1) and np.all(p.bounds[1] <= outer.bounds[1] + 1)]
    if inner:
        vb_measured = float(abs(inner[0].volume)) / 1e6
        # The cavity shell's normals point into the walls; the body is the outer shell.
    bbox_vol = float(np.prod(outer.bounds[1] - outer.bounds[0]))
    if vb_measured is None and abs(outer.volume) < 0.35 * bbox_vol:
        notes.append("model looks like thin walls with openings into the cavity: the BEM uses its convex hull; close the openings for an exact exterior")
        outer = outer.convex_hull
    outer, suggestions, n2 = orient(outer, suggestions)
    notes += n2
    sym = detect_symmetry(outer)
    bounds = (outer.bounds[1] - outer.bounds[0]).tolist()
    area_m2 = float(outer.area) / 1e6
    vol_l = float(abs(outer.volume)) / 1e6
    info = {
        "triangles": int(len(outer.faces)),
        "bounds_mm": [round(b, 2) for b in bounds],
        "shells": len(closed),
        "outer_volume_l": round(vol_l, 4),
        "outer_area_m2": round(area_m2, 5),
        "vb_measured_l": None if vb_measured is None else round(vb_measured, 3),
        "vb_estimate_l": round(max(0.0, vol_l - wall_mm / 1000 * area_m2 * 1000), 3),
        "wall_mm": wall_mm,
        "symmetry": "x" if sym == "xy" else sym,
        "suggestions": [
            {"centre": [round(float(x), 2) for x in s["centre"]], "normal": [round(float(x), 5) for x in s["normal"]], "equivalent_radius": round(s["equivalent_radius"], 2), "circularity": round(s["circularity"], 3)}
            for s in sorted(suggestions, key=lambda s: -s["equivalent_radius"])
        ],
        "warnings": notes,
    }
    return outer, info
