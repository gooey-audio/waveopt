"""BEM meshes of loudspeaker cabinets (enclosure designs).

The cabinet is a closed solid with the radiators imprinted as 1 mm deep
recesses; each recess floor is a tagged radiating surface (cones 10+i,
ports / passive radiators 20+j), the rest is rigid (tag 3). Every cone
carries the driver `slot` it belongs to: parametric cabinets have one cone
per slot (tag 10 + slot), uploads pick it per radiator (`driver_index`).
The job runner solves each slot's cones and the port group separately, so
it gets the full radiator coupling matrix (enclosure search M3). The interior
air is not part of the model: the lumped model (horn-lem) supplies the
cone and port volume velocities, the BEM supplies the radiation load and
the transfer to the listening point.

Frame (mm): the baffle is the z = 0 plane, the box extends to z = −depth,
X horizontal, Y vertical. Parametric cabinets are rounded boxes; uploaded
models come from `uploads.py` (already oriented with the baffle at +Z).
The payload has the same shape as `horn-cli wg bem` so the backends and
`jobs.mesh_resolution` work unchanged.
"""

from __future__ import annotations

import json
import math

import numpy as np

from .beat.request import TAG_CONE, TAG_PORT, tag_name
from .config import RUNS_DIR
from .meshops import _axes, _drop_slivers, _nonmanifold_verts, _rounded_box, _snap

ENCLOSURE_TAG = 3
MESH_VERSION = "c2"
CACHE_DIR = RUNS_DIR / "cache"
#: Far-field element size (mm) per tier; radiators get finer elements.
TIER_EDGE = {"lf-quick": 28.0, "lf-full": 18.0, "quick": 28.0, "full": 18.0}
RECESS_MM = 1.0


def _rotation_to(n) -> np.ndarray:
    """Rotation matrix taking +Z to the unit vector n."""
    n = np.asarray(n, float)
    n = n / np.linalg.norm(n)
    z = np.array([0.0, 0.0, 1.0])
    v = np.cross(z, n)
    c = float(np.dot(z, n))
    if np.linalg.norm(v) < 1e-12:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))


def _slots(design: dict) -> list[dict]:
    """Driver slots `{driver, x, y, ...}` of a design. `drivers` is the
    source of truth; a design saved before driver slots has one, built
    from the legacy `driver` and `cabinet.driver_x/y` (as horn-geometry's
    serde upgrade does)."""
    slots = design.get("drivers")
    if isinstance(slots, list) and slots:
        return slots
    c = design.get("cabinet", {})
    return [{"driver": design.get("driver", {}), "x": c.get("driver_x", 0.0), "y": c.get("driver_y", 0.0)}]


def radiators(design: dict) -> list[dict]:
    """Radiators of a design in cabinet coordinates (mm): role, centre,
    unit outward normal and shape (radius, or width/height for slots).
    Parametric cabinets get one cone per driver slot, then the ports.
    Cones carry their driver `slot`."""
    c = design.get("cabinet", {})
    b = design.get("box", {})
    slots = _slots(design)
    if c.get("source") == "upload":
        from .uploads import radiator_slot

        out = []
        for i, r in enumerate(c.get("radiators", [])):
            n = np.asarray(r.get("normal", [0, 0, 1]), float)
            n /= max(np.linalg.norm(n), 1e-12)
            rr = {"role": r.get("role", "cone"), "centre": [float(x) for x in r["centre_mm"]], "normal": n.tolist()}
            if rr["role"] == "cone":
                rr["slot"] = radiator_slot(r, len(slots), i)
            drv = slots[rr.get("slot", 0)].get("driver", {})
            if r.get("width_mm") and r.get("height_mm"):
                rr |= {"width": float(r["width_mm"]), "height": float(r["height_mm"])}
            else:
                default = math.sqrt(drv.get("sd", 100.0) * 100.0 / math.pi) * 2 if rr["role"] == "cone" else 50.0
                rr["radius"] = 0.5 * float(r.get("diameter_mm") or default)
            out.append(rr)
        return out
    depth = float(c["depth"])
    out = [
        {"role": "cone", "slot": k, "centre": [float(s.get("x", 0.0)), float(s.get("y", 0.0)), 0.0], "normal": [0.0, 0.0, 1.0], "radius": math.sqrt(s["driver"]["sd"] * 100.0 / math.pi)}
        for k, s in enumerate(slots)
    ]
    kind = b.get("type")
    port = b.get("port", {})
    rear = port.get("position") == "rear"
    z, nz = (-depth, -1.0) if rear else (0.0, 1.0)
    if kind == "vented":
        sh = port.get("shape", {"kind": "round", "diameter": 50.0})
        n = int(port.get("count", 1))
        w = sh["diameter"] if sh.get("kind", "round") == "round" else sh["width"]
        for k in range(n):
            x = float(c.get("port_x", 0.0)) + (k - 0.5 * (n - 1)) * w * 1.25
            r = {"role": "port", "centre": [x, float(c.get("port_y", 0.0)), z], "normal": [0.0, 0.0, nz]}
            if sh.get("kind", "round") == "round":
                r["radius"] = 0.5 * float(sh["diameter"])
            else:
                r |= {"width": float(sh["width"]), "height": float(sh["height"])}
            out.append(r)
    elif kind == "passive_radiator":
        pr = b.get("pr", {})
        rad = math.sqrt(pr["sp"] * 100.0 / math.pi)
        n = int(pr.get("count", 1))
        for k in range(n):
            x = float(c.get("port_x", 0.0)) + (k - 0.5 * (n - 1)) * 2 * rad * 1.25
            out.append({"role": "port", "centre": [x, float(c.get("port_y", 0.0)), z], "normal": [0.0, 0.0, nz], "radius": rad})
    return out


def _assign_tags(rads: list[dict], parametric: bool) -> None:
    """Parametric cabinets tag each cone by its driver slot (10 + slot) and
    drive all ports together (one tag); uploads tag each radiator
    separately (10 + i, 20 + j)."""
    i = j = 0
    for r in rads:
        if r["role"] == "cone":
            r["tag"] = TAG_CONE + (int(r.get("slot", 0)) if parametric else i)
            i += 1
        else:
            r["tag"] = TAG_PORT + (0 if parametric else j)
            j += 1


def drive_group(r: dict) -> str:
    """Name of the radiator group `r` moves with: `cone<slot>` or `port`
    (the names of horn-lem's radiation matrix)."""
    return f"cone{int(r.get('slot', 0))}" if r["role"] == "cone" else "port"


def _symmetric(rads: list[dict], tol: float = 0.5) -> bool:
    """Mirror symmetry about x = 0: every radiator on the plane or paired
    with a mirror image in the same drive group. A half-model solve moves
    both halves, so a cone off x = 0 whose mirror belongs to another slot
    (two drivers side by side) breaks the symmetry."""
    for r in rads:
        x = r["centre"][0]
        if abs(x) <= tol and abs(r["normal"][0]) < 1e-6:
            continue
        mirror = [-x, r["centre"][1], r["centre"][2]]
        if not any(
            drive_group(q) == drive_group(r) and np.allclose(q["centre"], mirror, atol=tol) and abs(q.get("radius", 0) - r.get("radius", 0)) < tol and abs(q["normal"][0] + r["normal"][0]) < 1e-6
            for q in rads
        ):
            return False
    return True


def _cutter(r: dict):
    """Solid removed from the body to imprint radiator `r` (spans ±1 mm)."""
    import manifold3d as m3d

    h = 2.0 * RECESS_MM
    if "radius" in r:
        seg = int(np.clip(2 * math.pi * r["radius"] / 2.0, 48, 192))
        tool = m3d.Manifold.cylinder(h, r["radius"], r["radius"], seg).translate((0.0, 0.0, -RECESS_MM))
    else:
        tool = m3d.Manifold.cube((r["width"], r["height"], h), True)
    rot = _rotation_to(r["normal"])
    mat = np.hstack([rot, np.asarray(r["centre"], float).reshape(3, 1)])
    return tool.transform(mat.tolist())


def _radiator_size(r: dict) -> float:
    return r["radius"] if "radius" in r else 0.5 * min(r["width"], r["height"])


def _remesh_graded(v, f, edge: float, rads: list[dict]):
    """Isotropic remesh fine enough for the smallest radiator outline, then
    coarsen everything away from the radiators to `edge`."""
    import pymeshlab as ml

    fine = float(np.clip(min(2 * math.pi * _radiator_size(r) / 28.0 for r in rads), 3.0, edge))
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(np.asarray(v, float), np.asarray(f, np.int32)))
    ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(fine), iterations=8, featuredeg=40, selectedonly=False)
    if edge > 1.5 * fine:
        far = []
        for r in rads:
            cx, cy, cz = r["centre"]
            rad = _radiator_size(r) if "radius" in r else 0.5 * math.hypot(r["width"], r["height"])
            reach = rad + 2.0 * edge
            far.append(f"((x0-({cx}))^2+(y0-({cy}))^2+(z0-({cz}))^2 > {reach * reach})")
        ms.compute_selection_by_condition_per_face(condselect=" && ".join(far))
        ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(edge), iterations=8, featuredeg=40, selectedonly=True)
    m = ms.current_mesh()
    return m.vertex_matrix(), m.face_matrix()


def _tag_faces(v, f, rads: list[dict]) -> np.ndarray:
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    tags = np.full(len(f), ENCLOSURE_TAG, dtype=np.int64)
    for r in rads:
        nn = np.asarray(r["normal"], float)
        floor = np.asarray(r["centre"], float) - RECESS_MM * nn
        d = c - floor
        on_plane = np.abs(d @ nn) < 0.05
        facing = (n @ nn) > 0.99
        rot = _rotation_to(nn)
        local = d @ rot  # in the radiator frame, z along the normal
        if "radius" in r:
            inside = np.hypot(local[:, 0], local[:, 1]) < r["radius"] + 0.05
        else:
            inside = (np.abs(local[:, 0]) < 0.5 * r["width"] + 0.05) & (np.abs(local[:, 1]) < 0.5 * r["height"] + 0.05)
        tags[on_plane & facing & inside] = r["tag"]
    return tags


def _body(design: dict):
    c = design["cabinet"]
    if c.get("source") == "upload":
        from . import uploads

        if not c.get("upload"):
            raise ValueError("upload a cabinet model first")
        return uploads.body_manifold(c["upload"])
    w, h, d = float(c["width"]), float(c["height"]), float(c["depth"])
    return _rounded_box(w, h, d, max(float(c.get("edge_radius", 0.0)), 0.1)).translate((0.0, 0.0, -d / 2))


def radiators_key(design: dict) -> list[dict]:
    """`radiators(design)` for cache keys. The slot of every cone is left
    out when all cones are on slot 0, so single-driver designs keep the
    keys they had before driver slots were tagged separately."""
    rads = radiators(design)
    if all(r.get("slot", 0) == 0 for r in rads):
        rads = [{k: v for k, v in r.items() if k != "slot"} for r in rads]
    return rads


def _cache_key(design: dict, tier: str) -> str:
    from .geometry import design_hash

    c = design["cabinet"]
    keep = {"cabinet": c, "radiators": radiators_key(design), "tier": tier, "v": MESH_VERSION}
    if c.get("source") == "upload":
        keep["upload"] = c.get("upload")
    return design_hash(keep)


def bem_mesh(design: dict, tier: str = "lf-quick") -> dict:
    """Cabinet BEM payload (same shape as `horn-cli wg bem`) plus
    `radiators: [{tag, name, role, area_m2, centre_m, normal, count}]`;
    cones also carry their driver `slot`."""
    rads = radiators(design)
    upload = design["cabinet"].get("source") == "upload"
    if not any(r["role"] == "cone" for r in rads):
        raise ValueError("place the driver cone on the cabinet first")
    for k in range(len(_slots(design))):
        if not any(r["role"] == "cone" and r.get("slot", 0) == k for r in rads):
            raise ValueError(f"drivers.{k} has no cone on the cabinet: give one of the cones `driver_index: {k}`")
    _assign_tags(rads, parametric=not upload)
    edge = TIER_EDGE.get(tier, TIER_EDGE["lf-quick"])
    cache = CACHE_DIR / f"cabinet-{_cache_key(design, tier)}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    body = _body(design)
    warnings = []
    try:
        for r in rads:
            body = body - _cutter(r)
        imprinted = True
    except Exception as exc:  # pragma: no cover - boolean failure fallback
        warnings.append(f"radiator imprint failed ({exc}); tagged by centroid radius instead")
        imprinted = False
    mode = "x" if _symmetric(rads) else "off"
    if upload:
        from . import uploads

        if uploads.meta(design["cabinet"]["upload"]).get("symmetry") == "off":
            mode = "off"
    # Cut first (manifold retriangulates flat faces during booleans), then
    # remesh the closed half body, drop the cap on the symmetry plane and
    # snap the cut edge onto it.
    for axis in _axes(mode):
        body = body.trim_by_plane(tuple(1.0 if i == axis else 0.0 for i in range(3)), 0.0)
    m = body.to_mesh()
    v, f = _remesh_graded(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), edge, rads)
    v, f = np.asarray(v, float).copy(), np.asarray(f, np.int64)
    for axis in _axes(mode):
        n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
        cap = (np.abs(v[f][:, :, axis]) < 0.2).all(axis=1) & (n[:, axis] < -0.95)
        f = f[~cap]
        v[np.abs(v[:, axis]) < 0.2, axis] = 0.0
    used, inv = np.unique(f, return_inverse=True)
    v, f = v[used], inv.reshape(f.shape)
    v = _snap(v, mode)
    v, f = _drop_slivers(v, f)
    if _nonmanifold_verts(f):
        raise RuntimeError("cabinet mesh has non-manifold edges after the symmetry cut")
    for axis in _axes(mode):
        f = f[~(v[f][:, :, axis] == 0.0).all(axis=1)]
    used, inv = np.unique(f, return_inverse=True)
    v, f = v[used], inv.reshape(f.shape)
    if imprinted:
        tags = _tag_faces(v, f, rads)
    else:  # no recess: tag the outer surface under each radiator
        tags = _tag_faces(v, f, [r | {"centre": (np.asarray(r["centre"]) + RECESS_MM * np.asarray(r["normal"])).tolist()} for r in rads])
    factor = 2.0 if mode == "x" else 1.0
    a = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    out_rads = []
    for tag in sorted({r["tag"] for r in rads}):
        group = [r for r in rads if r["tag"] == tag]
        area = float(a[tags == tag].sum()) * factor * 1e-6
        if area <= 0:
            if mode == "x" and all(r["centre"][0] < 0 for r in group):
                continue  # mirrored copy only
            raise RuntimeError(f"radiator {tag_name(tag)} has no faces in the mesh (is it on the surface?)")
        centre = np.mean([r["centre"] for r in group], axis=0) / 1000.0
        rad = {"tag": int(tag), "name": tag_name(tag), "role": group[0]["role"], "area_m2": area, "centre_m": centre.tolist(), "normal": group[0]["normal"], "count": len(group)}
        if group[0]["role"] == "cone":
            rad["slot"] = int(group[0].get("slot", 0))
        out_rads.append(rad)
    e = np.stack([np.linalg.norm(v[f[:, k]] - v[f[:, (k + 1) % 3]], axis=1) for k in range(3)], axis=1).max(axis=1)
    max_edge_by_tag = {str(int(t)): round(float(e[tags == t].max()), 3) for t in np.unique(tags)}
    payload = {
        "units": "mm",
        # Observation arcs are centred on the baffle plane (z = 0).
        "depth": 0.0,
        "throat_radius": next((r["radius"] for r in rads if r["role"] == "cone" and "radius" in r), 50.0),
        "front_z_mm": 0.0,
        "sizing": {"far_edge": edge},
        "summary": {
            "symmetry": mode,
            "triangles": int(len(f)),
            "vertices": int(len(v)),
            "source_triangles": int((tags != ENCLOSURE_TAG).sum()),
            "closed": True,
            "max_edge_mm": round(float(e.max()), 3),
            "max_edge_mm_by_tag": max_edge_by_tag,
            "mount": "cabinet",
            "warnings": warnings,
        },
        "mesh": {"vertices": v.round(6).tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": mode},
        "radiators": out_rads,
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload))
    return payload
