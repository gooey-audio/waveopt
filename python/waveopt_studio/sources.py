"""The driven surface of an imported mesh, marked by hand.

An STL says nothing about where the sound comes from. `inspect` splits a
mesh into what can be marked: surfaces (faces joined across edges flatter
than `edge_angle`) and holes. A hole is where the driver would sit:

- "open": a gap in the triangles, such as a horn exported without its throat;
- "bore": the rim of an opening in a solid, such as the throat of a print STL.

`normalize_marked` closes the marked holes and moves the body into the
standard frame of `normalize.py`. It also returns the source patch, the
triangles that move, which `references.bem_mesh` finds again after remeshing.
Marks move together by default. Independent marks retain their facet ranges
and use a full mesh so each can be driven separately.

Lengths are millimetres. Surface and hole ids hold for one file, unit and
`edge_angle`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .meshfix import _plane_frame
from .meshops import _manifold

EDGE_ANGLE = 25.0
#: A piston flush in a flat face is set back this far, as in `cabinet.py`:
#: the step keeps its outline through the remeshing.
RECESS_MM = 1.0
#: Smallest hole worth listing (equivalent diameter), and how many at most.
MIN_HOLE_MM = 2.0
MAX_HOLES = 60
#: Overlap (mm) between a plug and the body it closes.
_OVERLAP = 0.05
#: A plug outside the body reaches this far past the rim, and is this thick.
_STUB_MARGIN, _STUB_LENGTH = 5.0, 10.0


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Pick(_Model):
    kind: Literal["hole", "surface"]
    id: Annotated[int, Field(ge=0)]
    #: Bores only: along the hole's normal ("out") or down into it ("in").
    fires: Literal["in", "out"] = "in"


class Source(_Model):
    edge_angle: Annotated[float, Field(ge=5, le=60)] = EDGE_ANGLE
    independent: bool = False
    patches: Annotated[list[Pick], Field(min_length=1, max_length=32)]


def parse_source(text: str) -> Source:
    try:
        source = Source.model_validate_json(text)
    except ValidationError as e:
        raise ValueError("source: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())) from None
    if len({(p.kind, p.id) for p in source.patches}) != len(source.patches):
        raise ValueError("source: a surface or hole is marked twice")
    return source


@dataclass
class Hole:
    kind: str  # "open" | "bore"
    points: np.ndarray  # (n, 3) rim, counter-clockwise about `normal`
    normal: np.ndarray  # out of the body
    area: float
    flush: bool  # the surface around the rim lies in the plane of the hole

    @property
    def centre(self) -> np.ndarray:
        """Area centroid of the opening."""
        frame = _plane_frame(self.normal)
        c = self.polygon(frame).centroid
        return frame @ np.array([c.x, c.y, float((self.points @ frame)[:, 2].mean())])

    @property
    def diameter(self) -> float:
        return 2 * float(np.sqrt(self.area / np.pi))

    @property
    def depth(self) -> float:
        """How far the rim strays from its mean plane."""
        d = self.points @ self.normal
        return float(np.abs(d - d.mean()).max())

    def polygon(self, frame):
        from shapely.geometry import Polygon

        return Polygon((self.points @ frame)[:, :2])

    def cap(self) -> np.ndarray:
        """Triangles over `points`, facing along `normal`."""
        import manifold3d as m3d

        return np.asarray(m3d.triangulate([(self.points @ _plane_frame(self.normal))[:, :2]]), dtype=np.int64)

    def moved(self, matrix: np.ndarray) -> Hole:
        r = matrix[:3, :3]
        return replace(self, points=self.points @ r.T + matrix[:3, 3], normal=r @ self.normal)


# ------------------------------------------------------------- what is there
def regions(t, edge_angle: float = EDGE_ANGLE) -> np.ndarray:
    """Surface id of every face."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    pairs = t.face_adjacency[t.face_adjacency_angles < np.radians(edge_angle)]
    n = len(t.faces)
    return connected_components(coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n)), directed=False)[1]


def _loops(tail: np.ndarray, head: np.ndarray) -> list[list[int]]:
    """Closed cycles of directed edges, as edge indices. Cycles that touch at
    a vertex are separated; edges that do not close are left out."""
    out: dict[int, list[int]] = {}
    for e, a in enumerate(tail.tolist()):
        out.setdefault(a, []).append(e)
    ends = head.tolist()
    loops = []
    for start in list(out):
        while out[start]:
            path: list[int] = []
            at = {start: 0}
            v = start
            while out.get(v):
                e = out[v].pop()
                path.append(e)
                v = ends[e]
                if v in at:
                    k = at[v]
                    loops.append(path[k:])
                    for x in path[k:]:
                        at.pop(int(tail[x]), None)
                    path = path[:k]
                    at[v] = k
                else:
                    at[v] = len(path)
    return loops


def find_holes(t, labels: np.ndarray, edge_angle: float = EDGE_ANGLE) -> list[Hole]:
    """Open boundaries and rims of openings, largest first."""
    from shapely.geometry import Polygon

    f, v, fn = np.asarray(t.faces), np.asarray(t.vertices), np.asarray(t.face_normals)
    n = len(f)
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    face = np.tile(np.arange(n), 3)
    _, inv, count = np.unique(np.sort(edges, axis=1), axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    order = np.argsort(inv, kind="stable")
    first = np.r_[0, np.cumsum(count)[:-1]]
    twin = np.full(len(edges), -1)
    two = first[count == 2]
    twin[order[two]], twin[order[two + 1]] = order[two + 1], order[two]

    holes: list[Hole] = []
    seen: set[tuple[int, ...]] = set()

    def ring(tail, head, loop) -> tuple[np.ndarray, np.ndarray, float] | None:
        """Rim points, unit normal and area of a loop worth listing."""
        p = v[tail[loop]]
        if len(p) < 3:
            return None
        c = p.mean(axis=0)
        vec = 0.5 * np.cross(p - c, np.roll(p, -1, axis=0) - c).sum(axis=0)
        size = float(np.linalg.norm(vec))
        if size < np.pi * (MIN_HOLE_MM / 2) ** 2:
            return None
        unit = vec / size
        d = p @ unit
        if np.abs(d - d.mean()).max() > 0.5 * np.sqrt(size / np.pi):
            return None  # too far from flat to put a piston in
        poly = Polygon((p @ _plane_frame(unit))[:, :2])
        return (p, unit, float(poly.area)) if poly.is_valid else None

    # Gaps in the triangles. The missing face runs against its neighbours.
    gap = np.flatnonzero(count[inv] == 1)
    tail, head = edges[gap, 1], edges[gap, 0]
    for loop in _loops(tail, head):
        r = ring(tail, head, loop)
        if r is None:
            continue
        p, unit, area = r
        length = np.linalg.norm(v[head[loop]] - v[tail[loop]], axis=1)
        around = np.average(fn[face[gap[loop]]] @ unit, weights=length)
        holes.append(Hole("open", p, unit, area, bool(around > np.cos(np.radians(edge_angle)))))

    # Rims: loops of sharp edges with air, not material, just inside them.
    sharp = np.flatnonzero((twin >= 0) & (labels[face] != labels[face[twin]]))
    by_region = sharp[np.argsort(labels[face[sharp]], kind="stable")]
    splits = np.flatnonzero(np.diff(labels[face[by_region]])) + 1
    for e in np.split(by_region, splits) if len(by_region) else []:
        if len(e) < 3:
            continue
        tail, head = edges[e, 0], edges[e, 1]
        for loop in _loops(tail, head):
            r = ring(tail, head, loop)
            if r is None:
                continue
            p, unit, area = r
            key = tuple(sorted(tail[loop].tolist()))
            if key in seen:
                continue
            seen.add(key)
            run = v[head[loop]] - v[tail[loop]]
            length = np.linalg.norm(run, axis=1)
            inward = np.cross(unit, run / np.maximum(length, 1e-12)[:, None])
            a, b = face[e[loop]], face[twin[e[loop]]]
            na, nb = fn[a], fn[b]
            # Third corner of the neighbour, below the face on a convex edge.
            far = f[b][~((f[b] == tail[loop][:, None]) | (f[b] == head[loop][:, None]))]
            if len(far) != len(loop):
                continue
            convex = np.einsum("ij,ij->i", na, v[far] - p) < 0
            ua, ub = np.einsum("ij,ij->i", inward, na), np.einsum("ij,ij->i", inward, nb)
            air = np.where(convex, np.maximum(ua, ub), np.minimum(ua, ub)) > 0.2
            if np.average(air, weights=length) < 0.9:
                continue
            # Outwards is the side of the flatter face around the rim.
            sides = [float(np.average(m @ unit, weights=length)) for m in (na, nb)]
            around = max(sides, key=abs)
            if around < 0:
                p, unit = p[::-1], -unit
            holes.append(Hole("bore", p, unit, area, bool(abs(around) > np.cos(np.radians(edge_angle)))))
    holes.sort(key=lambda h: -h.area)
    return holes[:MAX_HOLES]


def _signed_volume(points, faces) -> float:
    c = np.asarray(points, float)[faces]
    return float(np.einsum("ij,ij->i", c[:, 0], np.cross(c[:, 1], c[:, 2])).sum()) / 6.0


def _survey(t, edge_angle: float):
    """(mesh, surface ids, holes). An open mesh that is wound inwards is
    turned around, so that its holes face out of the body too."""
    labels = regions(t, edge_angle)
    holes = find_holes(t, labels, edge_angle)
    gaps = [h for h in holes if h.kind == "open"]
    if gaps and _signed_volume(t.vertices, t.faces) + sum(_signed_volume(h.points, h.cap()) for h in gaps) < 0:
        t = _patch(t.vertices, np.asarray(t.faces)[:, ::-1])
        holes = find_holes(t, labels, edge_angle)
    return t, labels, holes


def inspect(data: bytes, filename: str, units: str = "auto", edge_angle: float = EDGE_ANGLE) -> dict:
    """What can be marked in a file, in the file's own axes (mm)."""
    from . import normalize

    if not 5 <= edge_angle <= 60:
        raise ValueError("edge_angle must be 5 to 60 degrees")
    t, notes = normalize.load_parts([(data, filename)], units, allow_open=True)
    t, labels, holes = _survey(t, edge_angle)
    return {
        "vertices": np.asarray(t.vertices).round(4).tolist(),
        "triangles": np.asarray(t.faces).tolist(),
        "surfaces": labels.tolist(),
        "holes": [
            {
                "id": i,
                "kind": h.kind,
                "diameter_mm": round(h.diameter, 2),
                "area_mm2": round(h.area, 2),
                "centre": h.centre.round(3).tolist(),
                "normal": h.normal.round(5).tolist(),
                "rim": h.points.round(4).tolist(),
                "cap": h.cap().tolist(),
            }
            for i, h in enumerate(holes)
        ],
        "closed": bool(t.is_watertight),
        "edge_angle": edge_angle,
        "notes": notes,
    }


# ------------------------------------------------------------- closing holes
def _patch(points, faces):
    import trimesh

    return trimesh.Trimesh(points, faces, process=False)


def _flat_cap(h: Hole, offset: float, out: bool):
    """The opening as a flat piston `offset` along the normal from its plane."""
    frame = _plane_frame(h.normal)
    q = h.points @ frame
    q[:, 2] = q[:, 2].mean() + offset
    tri = h.cap()
    return _patch(q @ frame.T, tri if out else tri[:, ::-1])


def _prism(h: Hole, lo: float, hi: float, margin: float = _OVERLAP, circle: float | None = None):
    """Solid over the opening from `lo` to `hi` along its normal: the rim
    grown by `margin`, or a disc of radius `circle` that covers it."""
    import manifold3d as m3d
    from shapely.geometry import Point
    from shapely.geometry.polygon import orient

    frame = _plane_frame(h.normal)
    z = float((h.points @ frame)[:, 2].mean())
    poly = h.polygon(frame)
    if circle is not None:
        c = poly.centroid
        reach = max(np.hypot(x - c.x, y - c.y) for x, y in poly.exterior.coords)
        poly = Point(c.x, c.y).buffer(max(circle, reach + _STUB_MARGIN), quad_segs=24)
    else:
        poly = poly.buffer(margin)
    ring = np.asarray(orient(poly).exterior.coords)[:-1]
    mat = np.hstack([frame, np.zeros((3, 1))])
    return m3d.CrossSection([ring]).extrude(hi - lo).translate((0.0, 0.0, z + lo)).transform(mat.tolist())


def _join(t, patches: list):
    """`t` with extra faces, vertices merged."""
    import trimesh

    out = trimesh.util.concatenate([_patch(t.vertices, t.faces), *patches])
    out.merge_vertices(digits_vertex=4)
    return out


def _close_gap(h: Hole, recess: bool):
    """Faces that close an open hole: (all of them, the piston)."""
    if not recess:
        cap = _patch(h.points, h.cap())
        return [cap], cap
    n = len(h.points)
    low = h.points - RECESS_MM * h.normal
    i, j = np.arange(n), np.roll(np.arange(n), -1)
    wall = _patch(np.r_[h.points, low], np.r_[np.c_[i, j, j + n], np.c_[i, j + n, i + n]])
    cap = _patch(low, h.cap())
    return [wall, cap], cap


def _outer(t):
    """Without sealed cavities: shells that are wound inwards."""
    import trimesh

    parts = t.split(only_watertight=False)
    kept = [p for p in parts if p.volume > 0]
    return trimesh.util.concatenate(kept) if kept else t


def _solid_free(t, holes: list[Hole], picks: list[Pick], close_openings: bool, plug_r: float | None, plug_len: float, notes: list[str]):
    """Closed free-standing body, the pistons in its holes, and the height of
    the rear face when a driver body was added behind it (else None)."""
    marked = {p.id for p in picks if p.kind == "hole"}
    pistons = {}
    if not t.is_watertight:
        caps, others = [], []
        for i, h in enumerate(holes):
            if h.kind != "open":
                continue
            faces, piston = _close_gap(h, recess=i in marked and h.flush)
            caps += faces
            if i in marked:
                pistons[i] = piston
            else:
                others.append(h)
        if others and not close_openings:
            sizes = ", ".join(f"Ø{h.diameter:.0f} mm" for h in others[:4])
            raise ValueError(
                f"the mesh is still open ({sizes}). A free-standing body must be closed: close the other openings with rigid caps, "
                "mount it in a baffle box, or export it as a solid"
            )
        if others:
            notes.append(f"closed {len(others)} other opening{'s' if len(others) > 1 else ''} with rigid caps")
        t = _join(t, caps)
        if not t.is_watertight:
            raise ValueError("the mesh has gaps that are not clean holes: repair it, or mount it in a baffle box")
        if not t.is_winding_consistent:
            raise ValueError("neighbouring triangles face opposite ways: unify the normals in your CAD tool, or mount it in a baffle box")

    body = _manifold(t.vertices, t.faces)
    if body.is_empty():
        raise ValueError("the mesh is not a valid solid (self-touching or non-manifold edges): repair it, or mount it in a baffle box")
    driver = None
    for p in picks:
        if p.kind != "hole" or holes[p.id].kind != "bore":
            continue
        h = holes[p.id]
        if p.fires == "out":
            back = -h.depth - (RECESS_MM if h.flush else 0.0)
            pistons[p.id] = _flat_cap(h, back, out=True)
            plug = _prism(h, back - 3.0, back)
        else:
            # Just inside the rim, so the plug bites into the material.
            front = -h.depth - _OVERLAP
            pistons[p.id] = _flat_cap(h, front, out=False)
            if h.normal[2] < -0.95:
                z = float(pistons[p.id].bounds[0][2])
                driver = z if driver is None else min(driver, z)
                plug = _prism(h, front, plug_len, circle=plug_r or 50.0)
            else:
                plug = _prism(h, front, _STUB_LENGTH, margin=_STUB_MARGIN)
        before = body.genus()
        body = body + plug
        # Closing a through hole removes a handle; closing a cavity adds a shell.
        if body.genus() >= before:
            notes.append(f"the Ø{h.diameter:.0f} mm hole may not be fully closed: check the sim mesh")
    m = body.to_mesh()
    return _outer(_patch(np.asarray(m.vert_properties)[:, :3].astype(float), np.asarray(m.tri_verts, dtype=np.int64))), pistons, driver


# ------------------------------------------------------------ finding it again
def patch_tolerance(mount: str) -> float:
    """How far (mm) a body may stray from the patch marked on it. The front of
    a baffle mount is resampled on a 0.4 mm grid (`normalize.fill_back`)."""
    return 0.4 if mount == "baffle" else 0.05


def driven_faces(v, f, patch, tol: float) -> np.ndarray:
    """Faces of (v, f) that lie on the source patch and face the same way."""
    import trimesh

    v, f = np.asarray(v, float), np.asarray(f)
    corners = v[f]
    out = np.zeros(len(f), bool)
    lo, hi = patch.bounds
    # A piston set `_OVERLAP` into a flaring bore is a little wider than its patch.
    slack = tol + 4 * _OVERLAP
    near = np.flatnonzero(((corners >= lo - slack) & (corners <= hi + slack)).all(axis=(1, 2)))
    if not len(near):
        return out
    n = np.cross(corners[near, 1] - corners[near, 0], corners[near, 2] - corners[near, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    _, d, at = trimesh.proximity.closest_point(patch, corners[near].mean(axis=1))
    out[near] = (d < tol) & (np.einsum("ij,ij->i", n, patch.face_normals[at]) > 0.7)
    return out


def transfer(body_v, body_f, driven: np.ndarray, v, f, patch, edge: float) -> np.ndarray:
    """Carry `driven` from a body to its remeshed copy: each new face takes
    the label of the nearest old one."""
    import trimesh

    body_v, body_f, v, f = np.asarray(body_v, float), np.asarray(body_f), np.asarray(v, float), np.asarray(f)
    out = np.zeros(len(f), bool)
    lo, hi = patch.bounds[0] - edge, patch.bounds[1] + edge
    c = v[f].mean(axis=1)
    near = np.flatnonzero(((c >= lo) & (c <= hi)).all(axis=1))
    corners = body_v[body_f]
    local = (corners.max(axis=1) >= lo - edge).all(axis=1) & (corners.min(axis=1) <= hi + edge).all(axis=1)
    if not len(near) or not (local & driven).any():
        return out
    moving = _patch(body_v, body_f[local & driven])
    _, d, at = trimesh.proximity.closest_point(moving, c[near])
    # Facing apart means the other side of a thin wall. Slivers have no normal.
    n = np.cross(v[f[near, 1]] - v[f[near, 0]], v[f[near, 2]] - v[f[near, 0]])
    apart = np.einsum("ij,ij->i", n, moving.face_normals[at]) < 0
    if (local & ~driven).any():
        rest = _patch(body_v, body_f[local & ~driven])
        apart |= trimesh.proximity.closest_point(rest, c[near])[1] <= d
    out[near] = ~apart
    return out


def face_areas(v, f) -> np.ndarray:
    v, f = np.asarray(v, float), np.asarray(f)
    return 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)


def _base_area(p) -> float:
    """Piston area: the projected area for a dome, all of it for a closed shape."""
    base = float(np.linalg.norm((p.face_normals * p.area_faces[:, None]).sum(axis=0)))
    return base if base > 0.25 * p.area else float(p.area)


# --------------------------------------------------------------- the pipeline
def normalize_marked(
    t,
    source: Source,
    *,
    frame: str = "x,y,z",
    swap_xy: bool = False,
    mount: str = "free",
    baffle: tuple[float, float, float] | None = None,
    plug_r: float | None = None,
    plug_len: float = 60.0,
    close_openings: bool = False,
    sym_tol: float = 1.0,
):
    """Like `normalize.normalize`, for a source marked on the mesh.

    Returns (body, source patch, manifest fields, notes). z = 0 is the source
    plane. X and Y are centred on the part of the source that faces the front,
    otherwise on the body."""
    import trimesh

    from . import normalize

    notes: list[str] = []
    t, labels, holes = _survey(t, source.edge_angle)
    for p in source.patches:
        if p.id >= (len(holes) if p.kind == "hole" else int(labels.max()) + 1):
            raise ValueError(f"{p.kind} {p.id} is not in this mesh: mark the source again")
    m = np.eye(4)
    if swap_xy:
        m = trimesh.transformations.rotation_matrix(np.pi / 2, (0, 0, 1))
    m[:3, :3] = m[:3, :3] @ normalize.frame_matrix(frame)
    t = t.copy().apply_transform(m)
    holes = [h.moved(m) for h in holes]

    pieces_by_id = {(p.kind, p.id): _patch(t.vertices, t.faces[labels == p.id]) for p in source.patches if p.kind == "surface"}
    driver = None
    if mount == "baffle":
        # Only the surface seen from the front is kept, so the pistons are
        # simply laid into the holes, facing it.
        caps = []
        for p in source.patches:
            if p.kind != "hole":
                continue
            h = holes[p.id]
            if abs(h.normal[2]) < 0.3:
                raise ValueError(f"the Ø{h.diameter:.0f} mm hole faces sideways: in a baffle box the source must face the front. Use the free-standing mount")
            caps.append(_flat_cap(h, -RECESS_MM if h.flush and h.normal[2] > 0 else 0.0, out=h.normal[2] > 0))
            pieces_by_id["hole", p.id] = caps[-1]
        closed = t.is_watertight
        t = _join(t, caps)
        if not closed:  # a sheet may be wound either way: show both sides
            t = _patch(t.vertices, np.r_[t.faces, t.faces[:, ::-1]])
    else:
        t, pistons, driver = _solid_free(t, holes, source.patches, close_openings, plug_r, plug_len, notes)
        pieces_by_id.update({("hole", i): part for i, part in pistons.items()})

    # Survey order can differ from pick order, especially for a mix of surfaces and bores.
    pieces = [pieces_by_id[p.kind, p.id] for p in source.patches]

    area = [_base_area(p) for p in pieces]
    patch = trimesh.util.concatenate(pieces)
    patch.remove_unreferenced_vertices()
    # The pistons that face the front define the axis and the source plane.
    ahead = [p for p in pieces if (p.face_normals[:, 2] * p.area_faces).sum() > 0.7 * p.area]
    if ahead:
        a = trimesh.util.concatenate(ahead)
        a.remove_unreferenced_vertices()
        centre = np.average(a.triangles_center, axis=0, weights=a.area_faces)
        centre[2] = a.bounds[0][2]
    else:
        centre = 0.5 * (t.bounds[0] + t.bounds[1])
        centre[2] = 0.5 * (patch.bounds[0][2] + patch.bounds[1][2])
    t.apply_translation(-centre)
    patch.apply_translation(-centre)
    rear = float(t.bounds[0][2])

    if mount == "baffle":
        base = 5.0
        t = normalize.fill_back(t, base=-base, bore=False)
        floor = float(t.bounds[0][2]) + base
    else:
        floor = rear if driver is None else driver - float(centre[2])
    if not t.is_watertight:
        raise ValueError("normalized body is not watertight")
    tol = patch_tolerance(mount)
    if source.independent:
        for pick, part in zip(source.patches, pieces):
            part.apply_translation(-centre)
            mask = driven_faces(t.vertices, t.faces, part, tol)
            if part.area <= 0 or t.area_faces[mask].sum() < 0.85 * part.area:
                raise ValueError(f"{pick.kind}-{pick.id} does not reach the outside air. Check the firing direction and mount.")
    seen = float(t.area_faces[driven_faces(t.vertices, t.faces, patch, tol)].sum()) / patch.area
    if seen < 0.85:
        why = (
            "In a baffle box it must be visible from the front: use the free-standing mount"
            if mount == "baffle"
            else "It may face a sealed cavity: try the other direction, or mark another surface"
        )
        raise ValueError(f"only {100 * seen:.0f}% of the marked source reaches the outside air. {why}")

    asym = {ax: max(normalize.symmetric(t, i), normalize.symmetric(patch, i)) for i, ax in enumerate("xy")}
    lo, hi = t.bounds
    entry = {
        "throat_radius": round(float(np.sqrt(sum(area) / np.pi)), 3),
        "symmetry": "xy" if max(asym.values()) <= sym_tol else "x" if asym["x"] <= sym_tol else "off",
        "plug": None,  # already part of the body
        "mount": normalize.baffle_mount(lo, hi, baffle) if mount == "baffle" else {"mode": "free"},
        "size_mm": [round(float(x), 1) for x in hi - lo],
        "asymmetry_mm": {k: round(v, 2) for k, v in asym.items()},
        "source_plane_mm": round(-rear, 2),
        "floor_mm": round(floor, 3),
        "source": {
            "edge_angle": source.edge_angle,
            "patches": [p.model_dump(exclude=None if p.kind == "hole" and holes[p.id].kind == "bore" else {"fires"}) for p in source.patches],
            "area_mm2": round(sum(area), 2),
            # The smallest piston decides how fine the mesh around it must be.
            "min_radius_mm": round(float(np.sqrt(min(area) / np.pi)), 2),
        },
    }
    if source.independent:
        entry["symmetry"] = "off"
        entry["source"].update(independent=True, face_counts=[len(p.faces) for p in pieces])
    return t, patch, entry, notes
