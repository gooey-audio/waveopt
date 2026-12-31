"""Normalize a horn/waveguide mesh into the reference standard format.

Standard format (see `references.py`): one closed body, mm, throat centre at
the origin, throat (source) plane z = 0, +Z to the mouth, X horizontal, Y
vertical. Used by mesh imports in the studio (`imports.py`) and by
`scripts/dev/normalize_reference.py` for the shared reference catalog.

`frame` maps studio X,Y,Z to source axes (e.g. `x,z,-y`). Parts and the
bodies inside a file are unioned. X/Y are centred on the throat bore by
default, and the throat plane is the narrowest bore section in the rear
half (`throat_z` overrides). Mount "baffle" (flush waveguides) keeps only
the solid under the front-visible surface, plugging screw holes, since the
box covers the back.
"""

from __future__ import annotations

import io

import numpy as np

UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}

# Mouth direction in the source file -> `frame` (all proper rotations).
MOUTH_FRAMES = {"+z": "x,y,z", "-z": "x,-y,-z", "+y": "x,-z,y", "-y": "x,z,-y", "+x": "y,z,x", "-x": "-y,z,-x"}


def load_parts(files: list[tuple[bytes, str]], units: str = "mm", largest: bool = False, allow_open: bool = False):
    """Load, clean and union the input files and the bodies inside them.
    `files` holds (data, filename) pairs. Returns (trimesh, notes)."""
    import manifold3d as m3d
    import trimesh

    notes: list[str] = []
    bodies, open_bodies = [], []
    for data, name in files:
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else "stl"
        t = trimesh.load(io.BytesIO(data), file_type=ext, force="mesh")
        if not isinstance(t, trimesh.Trimesh) or len(t.faces) == 0:
            raise ValueError(f"{name}: no triangles found")
        u = units
        if u == "auto":
            size = float((t.bounds[1] - t.bounds[0]).max())
            u = "m" if size < 5.0 else "mm"
            if u == "m":
                notes.append(f"{name} is {size:.2f} units across: read as metres")
            elif size < 60.0:
                notes.append(f"{name} is only {size:.0f} mm across: if it was drawn in inches or cm, set the units")
        t.apply_scale(UNITS[u])
        t.merge_vertices(digits_vertex=3)
        t.update_faces(t.area_faces > 1e-6)  # CAD exports carry zero-area slivers
        t.remove_unreferenced_vertices()
        t.merge_vertices(digits_vertex=3)
        parts = t.split(only_watertight=False)
        if largest:
            parts = [max(parts, key=lambda b: len(b.faces))]
        for b in parts:
            if len(b.faces) < 0.005 * len(t.faces):
                continue  # stray slivers / fragments
            if not b.is_watertight:
                trimesh.repair.fill_holes(b)
            if b.is_watertight:
                if b.volume < 0:
                    b.invert()
                bodies.append(b)
            elif allow_open:
                open_bodies.append(b)
            else:
                raise ValueError(f"{name}: not watertight after cleanup (try the baffle mount, which only needs the front surface)")
    if len(bodies) > 1:
        ms = [m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(b.vertices, np.float32), tri_verts=np.asarray(b.faces, np.uint32))) for b in bodies]
        m = m3d.Manifold.batch_boolean(ms, m3d.OpType.Add).to_mesh()
        bodies = [trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))]
    if not bodies and not open_bodies:
        raise ValueError("no usable bodies in the file")
    return trimesh.util.concatenate(bodies + open_bodies), notes


def frame_matrix(frame: str) -> np.ndarray:
    """3×3 rotation from source to studio axes."""
    idx = {"x": 0, "y": 1, "z": 2}
    R = np.zeros((3, 3))
    for row, ax in enumerate(frame.split(",")):
        ax = ax.strip()
        sign = -1.0 if ax.startswith("-") else 1.0
        R[row, idx[ax.lstrip("+-")]] = sign
    if np.linalg.det(R) < 0:
        raise ValueError(f"frame {frame} is a reflection; flip one axis sign")
    return R


def reframe(t: trimesh.Trimesh, frame: str) -> trimesh.Trimesh:
    M = np.eye(4)
    M[:3, :3] = frame_matrix(frame)
    return t.copy().apply_transform(M)


def bore(t: trimesh.Trimesh, z: float, at=(0.0, 0.0)) -> tuple[np.ndarray, float] | None:
    """Centre and equivalent radius of the section hole at height z that
    contains the point `at` (the horn axis)."""
    from shapely.geometry import Point, Polygon

    sec = t.section(plane_origin=(0, 0, z), plane_normal=(0, 0, 1))
    if sec is None:
        return None
    planar, _ = sec.to_2D(to_2D=np.eye(4))  # keep world XY
    for poly in planar.polygons_full:
        for ring in poly.interiors:
            h = Polygon(ring)
            if h.contains(Point(*at)):
                return np.array([h.centroid.x, h.centroid.y]), float(np.sqrt(h.area / np.pi))
    return None


def find_throat(t: trimesh.Trimesh, at, step: float = 0.25) -> float:
    """Height of the narrowest bore section in the rear half (lowest one on
    ties): rear recesses for the driver sit below it."""
    lo, hi = t.bounds
    best = None
    for z in np.arange(lo[2] + step, lo[2] + 0.5 * (hi[2] - lo[2]), step):
        b = bore(t, z, at)
        if b is not None and (best is None or b[1] < best[1] - 0.05):
            best = (z, b[1])
    if best is None:
        raise ValueError("no throat bore found along the axis: check the mouth direction or set the source plane")
    return best[0] - lo[2]


def fill_back(t: trimesh.Trimesh, base: float = -5.0, cell: float = 0.4, bore: bool = True) -> trimesh.Trimesh:
    """Solid under the front-visible surface, from z = base up: what a
    flush-mounted part presents to the room. Hidden back structure (ribs,
    pockets, screw bosses) goes away; the open bore floor is z = 0.

    Without a `bore` (the source is a surface of `t`), every through-hole is
    plugged, and surfaces behind z = 0 are kept, with `base` below them."""
    import manifold3d as m3d
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union

    lo, hi = t.bounds
    cell = max(cell, (hi[:2] - lo[:2]).max() / 700)
    xs = np.arange(lo[0] - cell, hi[0] + 2 * cell, cell)
    ys = np.arange(lo[1] - cell, hi[1] + 2 * cell, cell)
    h = np.full((len(ys), len(xs)), -np.inf)
    tri = t.vertices[t.faces]
    for a, b, c in tri[t.face_normals[:, 2] > 1e-6]:  # z-buffer of front-facing triangles
        x0, x1 = np.searchsorted(xs, [min(a[0], b[0], c[0]), max(a[0], b[0], c[0])])
        y0, y1 = np.searchsorted(ys, [min(a[1], b[1], c[1]), max(a[1], b[1], c[1])])
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(xs[x0:x1], ys[y0:y1])
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            continue
        l1 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / d
        l2 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / d
        l3 = 1 - l1 - l2
        inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
        z = l1 * a[2] + l2 * b[2] + l3 * c[2]
        sub = h[y0:y1, x0:x1]
        np.maximum(sub, np.where(inside, z, -np.inf), out=sub)
    # Through-holes other than the bore (screw holes) are plugged at the
    # height around them, as the screws would; the open bore floor is z = 0.
    from scipy import ndimage

    lab, n_lab = ndimage.label(~np.isfinite(h))
    bore_lab = lab[np.searchsorted(ys, 0.0), np.searchsorted(xs, 0.0)] if bore else 0
    floor = 0.0 if bore else min(0.0, float(h[np.isfinite(h)].min(initial=0.0)))
    base += floor
    for k in range(1, n_lab + 1):
        if k == bore_lab:
            continue
        region = lab == k
        ring = ndimage.binary_dilation(region, iterations=2) & ~region & np.isfinite(h)
        if ring.any() and not (region[0].any() or region[-1].any() or region[:, 0].any() or region[:, -1].any()):
            h[region] = h[ring].max()
    h = np.maximum(np.where(np.isfinite(h), h, floor), floor)
    # Closed heightfield block over the grid, cut to the part's outline.
    ny, nx = h.shape
    gx, gy = np.meshgrid(xs, ys)
    top = np.c_[gx.ravel(), gy.ravel(), h.ravel()]
    bot = np.c_[gx.ravel(), gy.ravel(), np.full(h.size, base)]
    idx = np.arange(h.size).reshape(ny, nx)
    q = np.c_[idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()]
    faces = [np.c_[q[:, 0], q[:, 1], q[:, 2]], np.c_[q[:, 0], q[:, 2], q[:, 3]]]
    n = h.size
    faces += [np.c_[q[:, 0], q[:, 2], q[:, 1]] + n, np.c_[q[:, 0], q[:, 3], q[:, 2]] + n]
    ring = np.r_[idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]]
    for i in range(len(ring)):
        p0, p1 = ring[i], ring[(i + 1) % len(ring)]
        faces += [np.array([[p0, p1 + n, p1], [p0, p0 + n, p1 + n]])]
    block = m3d.Manifold(m3d.Mesh(vert_properties=np.r_[top, bot].astype(np.float32), tri_verts=np.concatenate(faces).astype(np.uint32)))
    if block.status() != m3d.Error.NoError or block.volume() <= 0:
        block = m3d.Manifold(m3d.Mesh(vert_properties=np.r_[top, bot].astype(np.float32), tri_verts=np.concatenate(faces)[:, ::-1].astype(np.uint32)))
    tri2 = tri[:, :, :2]
    e1, e2 = tri2[:, 1] - tri2[:, 0], tri2[:, 2] - tri2[:, 0]
    keep = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1e-6
    sil = unary_union([Polygon(p) for p in tri2[keep]])
    sil = orient(Polygon(max(getattr(sil, "geoms", [sil]), key=lambda g: g.area).exterior))
    prism = m3d.CrossSection([np.asarray(sil.exterior.coords)[:-1]]).extrude(hi[2] - base + 2.0).translate((0.0, 0.0, base - 1.0))
    m = (block ^ prism).to_mesh()
    return decimate(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))


def decimate(v, f, faces: int = 80000) -> trimesh.Trimesh:
    """Quadric decimation of the dense heightfield solid (flat areas collapse,
    curvature is kept), staying closed and manifold."""
    import pymeshlab as ml
    import trimesh

    for target in (faces, 2 * faces, 4 * faces):
        if len(f) <= target:
            break
        ms = ml.MeshSet()
        ms.add_mesh(ml.Mesh(np.asarray(v, float), np.asarray(f, np.int32)))
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=target, planarquadric=True, preservetopology=True, qualitythr=0.3, autoclean=True)
        m = ms.current_mesh()
        t = trimesh.Trimesh(m.vertex_matrix(), m.face_matrix(), process=False)
        if t.is_watertight and t.is_winding_consistent:
            return t
    return trimesh.Trimesh(v, f, process=False)


def symmetric(t: trimesh.Trimesh, axis: int) -> float:
    """95th-percentile distance (mm) between the mesh and its mirror image."""
    import trimesh

    pts = t.sample(4000, seed=1)
    pts[:, axis] *= -1
    _, d, _ = trimesh.proximity.closest_point(t, pts)
    return float(np.percentile(d, 95))


def baffle_mount(lo, hi, baffle: tuple[float, float, float] | None) -> dict:
    """Manifest mount for a box W×H×D, by default fitted to the part's bounds."""
    w, h, d = baffle or (max(260.0, hi[0] - lo[0] + 60.0), max(320.0, hi[1] - lo[1] + 60.0), 240.0)
    return {"mode": "baffle", "width": round(w, 1), "height": round(h, 1), "depth": round(d, 1), "edge_radius": 12.0}


def normalize(
    t: trimesh.Trimesh,
    *,
    frame: str = "x,y,z",
    swap_xy: bool = False,
    align_x: str = "throat",
    align_y: str = "throat",
    mirror: str | None = None,
    throat_z: float | None = None,
    throat_d: float | None = None,
    mount: str = "free",
    baffle: tuple[float, float, float] | None = None,
    fill: bool = False,
    symmetry: str = "auto",
    sym_tol: float = 1.0,
    plug_r: float | None = None,
    plug_len: float = 60.0,
) -> tuple[trimesh.Trimesh, dict, list[str]]:
    """Move `t` into the standard frame. Returns (body, manifest fields, notes).
    `throat_z` is the source plane height above the rearmost point (None:
    narrowest bore); `baffle` is the box W×H×D (None: fit the flange)."""
    import trimesh

    notes: list[str] = []
    t = reframe(t, frame)
    if swap_xy:
        t.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (0, 0, 1)))
    lo, hi = t.bounds
    shift = np.zeros(3)
    for ax, how in ((0, align_x), (1, align_y)):
        shift[ax] = {"center": -0.5 * (lo[ax] + hi[ax]), "min": -lo[ax], "max": -hi[ax]}.get(how, 0.0)
    t.apply_translation(shift)
    if mirror:
        import manifold3d as m3d

        ax = {"x": 0, "y": 1}[mirror]
        m = m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(t.vertices, np.float32), tri_verts=np.asarray(t.faces, np.uint32)))
        m = (m + m.mirror(tuple(1.0 if i == ax else 0.0 for i in range(3)))).to_mesh()
        t = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))
    lo, hi = t.bounds
    axis_xy = (0.5 * (lo[0] + hi[0]) if align_x == "throat" else 0.0, 0.5 * (lo[1] + hi[1]) if align_y == "throat" else 0.0)
    if throat_z is None:
        throat_z = find_throat(t, axis_xy)
    z0 = lo[2] + throat_z
    hole = bore(t, z0 + 0.05, axis_xy)
    shift = np.array([0.0, 0.0, -z0])
    for ax, how in ((0, align_x), (1, align_y)):
        if how == "throat":
            if hole is None:
                raise ValueError(f"no throat bore {throat_z:.1f} mm above the rear: check the mouth direction or the source plane")
            shift[ax] = -hole[0][ax]
    t.apply_translation(shift)
    hole = bore(t, 0.05)
    if mount == "baffle" or fill:
        t = fill_back(t)
    if not t.is_watertight:
        raise ValueError("normalized body is not watertight")
    throat_r = throat_d / 2 if throat_d else (hole[1] if hole else None)
    if throat_r is None:
        raise ValueError("could not measure the throat: give its diameter")
    if hole is not None and throat_d and abs(hole[1] - throat_r) > 1.0:
        notes.append(f"measured bore radius at the source plane is {hole[1]:.1f} mm")
    asym = {ax: symmetric(t, i) for i, ax in enumerate("xy")}
    if symmetry == "auto":
        symmetry = "xy" if max(asym.values()) <= sym_tol else "x" if asym["x"] <= sym_tol else "off"

    lo, hi = t.bounds
    entry = {
        "throat_radius": round(throat_r, 2),
        "symmetry": symmetry,
        "plug": {"radius": plug_r or max(50.0, throat_r + 10.0), "length": plug_len},
        "mount": baffle_mount(lo, hi, baffle) if mount == "baffle" else {"mode": "free"},
        "size_mm": [round(float(x), 1) for x in hi - lo],
        "asymmetry_mm": {k: round(v, 2) for k, v in asym.items()},
        "source_plane_mm": round(float(throat_z), 2),
    }
    return t, entry, notes
