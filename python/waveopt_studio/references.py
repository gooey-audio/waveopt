"""Reference horns built from real CAD/STL geometry, for comparison.

Reference meshes are third-party designs and are *not* stored in git. They
live in the private Gooey Vercel Blob store under `waveopt/references/`,
with a catalog at `waveopt/references/manifest.json` (see `blob.py` for the
token). For offline work, a local `references/manifest.json` (or the dir in
`WAVEOPT_REFERENCES`) is used instead, with paths relative to that dir.

Standard format: each reference is one closed (watertight) STL of the whole
horn in studio coordinates, in mm. The throat centre is at the origin with
the throat (source) plane at z = 0, +Z points to the mouth, X is horizontal
and Y vertical. `scripts/dev/normalize_reference.py` turns downloaded files
into this format and uploads them. A manifest entry:

    {"id": "...", "name": "...", "description": "...", "author": "...",
     "source_url": "...", "license": "...", "file": "<id>/body.stl",
     "sha256": "...", "throat_radius": 12.7, "symmetry": "xy",
     "plug": {"radius": 50.0, "length": 60.0},
     "mount": {"mode": "free"}}

Mount "free" adds the driver as a plug behind the throat; "baffle" (with
width/height/depth/edge_radius) sets the part flush in the front of a box.

A reference design is the JSON `{"reference": "<id>", "name": ...}`; it can
be simulated and pinned for A/B comparison but not edited or exported.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

from . import blob
from .config import ROOT, RUNS_DIR

log = logging.getLogger(__name__)

REF_DIR = Path(os.environ.get("WAVEOPT_REFERENCES", ROOT / "references"))
BLOB_PREFIX = os.environ.get("WAVEOPT_REFERENCES_PREFIX", "waveopt/references/")
CACHE_DIR = RUNS_DIR / "references"
SOURCE_TAG, HORN_TAG, ENCLOSURE_TAG, OUTER_TAG = 2, 1, 3, 5
MESH_VERSION = "v6"
CATALOG_TTL_S = 300.0

# Element size (mm) per tier for reference bodies; coarser on exterior
# surfaces away from the horn (baffle box, driver plug, outer walls).
TIER_EDGE = {"quick": 6.0, "full": 3.5, "preview": 3.0}
TIER_FAR_EDGE = {"quick": 20.0, "full": 12.0}

_lock = threading.Lock()
_catalog: dict | None = None
_catalog_at = 0.0


def _local_manifest() -> Path:
    return REF_DIR / "manifest.json"


def _load_catalog() -> dict[str, dict]:
    """id -> manifest entry. Local manifest wins; else the blob store, with
    the last good copy on disk as an offline fallback."""
    if _local_manifest().exists():
        data = json.loads(_local_manifest().read_text())
    else:
        fallback = CACHE_DIR / "manifest.json"
        try:
            raw = blob.get(BLOB_PREFIX + "manifest.json", fresh=True)
            data = json.loads(raw)
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            fallback.write_bytes(raw)
        except (blob.BlobError, FileNotFoundError, OSError, ValueError) as exc:
            if not blob.token() or not fallback.exists():
                if blob.token():
                    log.warning("reference catalog unavailable: %s", exc)
                return {}
            log.warning("reference catalog: using cached copy (%s)", exc)
            data = json.loads(fallback.read_text())
    return {r["id"]: r for r in data.get("references", [])}


def catalog(refresh: bool = False) -> dict[str, dict]:
    global _catalog, _catalog_at
    with _lock:
        if refresh or _catalog is None or time.monotonic() - _catalog_at > CATALOG_TTL_S:
            _catalog = _load_catalog()
            _catalog_at = time.monotonic()
        return _catalog


def get(ref_id: str) -> dict | None:
    return catalog().get(ref_id)


def list_references() -> list[dict]:
    keys = ("id", "name", "description", "author", "license", "source_url")
    return [{**{k: r.get(k) for k in keys}, "available": True} for r in catalog().values()]


def is_reference(design: dict) -> bool:
    return isinstance(design, dict) and "reference" in design


def _entry(ref_id: str) -> dict:
    ref = get(ref_id)
    if ref is None:
        raise FileNotFoundError(f"unknown reference {ref_id!r}: not in the catalog (is WAVEOPT_BLOB_TOKEN set?)")
    return ref


def _body_file(ref: dict) -> Path:
    """Local path of the reference body STL, downloading it once."""
    if _local_manifest().exists():
        return REF_DIR / ref["file"]
    tag = ref.get("sha256", "")[:16] or "nohash"
    path = CACHE_DIR / "files" / f"{ref['id']}-{tag}.stl"
    if not path.exists():
        log.info("downloading reference %s", ref["file"])
        data = blob.get(BLOB_PREFIX + ref["file"])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path


def _cache_tag(ref: dict) -> str:
    return ref.get("sha256", "")[:16] or str(_body_file(ref).stat().st_size)


def _manifold(v, f):
    import manifold3d as m3d

    return m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(v, np.float32), tri_verts=np.asarray(f, np.uint32)))


def _load_body(ref: dict):
    import trimesh

    t = trimesh.load(_body_file(ref), force="mesh")
    if not t.is_watertight:
        t.merge_vertices(digits_vertex=4)
    if not t.is_watertight:
        raise ValueError(f"{ref['id']}: reference body is not watertight")
    return t


def _mount(ref: dict) -> dict:
    return ref.get("mount") or {"mode": "free"}


def _outer_shell(m):
    """Drop internal voids (closed pockets behind a flush-mounted part)."""
    import trimesh

    t = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)
    parts = t.split(only_watertight=False)
    if len(parts) > 1:
        t = max(parts, key=lambda p: p.area)
    return _manifold(t.vertices, t.faces)


def _silhouette(t):
    """Outline of the part seen from the front, holes filled (shapely)."""
    from shapely.geometry import MultiPolygon, Polygon
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union

    tri = t.vertices[t.faces][:, :, :2]
    a, b = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    area = 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
    sil = unary_union([Polygon(p) for p in tri[area > 1e-6]])
    if isinstance(sil, MultiPolygon):
        sil = max(sil.geoms, key=lambda g: g.area)
    return orient(Polygon(sil.exterior).simplify(0.05))  # counter-clockwise


def _rounded_box(w: float, h: float, d: float, r: float):
    import manifold3d as m3d

    r = max(min(r, 0.49 * min(w, h, d)), 0.1)
    ball = m3d.Manifold.sphere(r, 24)
    corners = [ball.translate((sx * (w / 2 - r), sy * (h / 2 - r), sz * (d / 2 - r))) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    return m3d.Manifold.batch_hull(corners)


def _body(ref: dict):
    """Closed simulation body. Free-standing: the part plus the driver as a
    plug behind the throat; the plug's face inside the bore (z = 0) is the
    source. Baffle: the part flush in the front of a rounded box, whose face
    at the bottom of the bore is the source."""
    import manifold3d as m3d
    from shapely.geometry.polygon import orient

    t = _load_body(ref)
    part = _manifold(t.vertices, t.faces)
    mount = _mount(ref)
    if mount["mode"] == "baffle":
        front = float(t.vertices[:, 2].max())
        w, h, d = float(mount["width"]), float(mount["height"]), float(mount["depth"])
        box = _rounded_box(w, h, d, float(mount.get("edge_radius", 12.0))).translate((0.0, 0.0, front - d / 2))
        sil = orient(_silhouette(t).buffer(-0.05))
        pocket = m3d.CrossSection([np.asarray(sil.exterior.coords)[:-1]]).extrude(front + 5.0)
        return _outer_shell(((box - pocket) + part).to_mesh())
    plug = ref.get("plug") or {}
    r, length = float(plug.get("radius", 50.0)), float(plug.get("length", 60.0))
    return part + m3d.Manifold.cylinder(length, r, r, 96).translate((0.0, 0.0, -length))


def _remesh(v, f, edge: float, coarse: tuple[float, float, float] | None = None):
    """Isotropic remesh at `edge`; with `coarse=(edge, radius, front)`,
    exterior faces that don't see the sound field from the horn (outside
    `radius`, behind the throat plane, facing backwards or outwards below
    the mouth rim at z = front) are then coarsened."""
    import pymeshlab as ml

    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(np.asarray(v, float), np.asarray(f, np.int32)))
    # Pass selectedonly every time: pymeshlab keeps it between calls.
    ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(edge), iterations=8, featuredeg=40, selectedonly=False)
    if coarse is not None:
        c_edge, radius, front = coarse
        r = "sqrt(x0*x0+y0*y0)"
        far = [
            f"({r} > {radius})",  # beyond the part (baffle box)
            "(z0 < -2)",  # behind the throat plane (plug, box)
            "(fnz < -0.7)",  # back-facing exterior
            f"((x0*fnx+y0*fny) > 0.7*{r} && z0 < {front - 20.0})",  # outer side walls, away from the mouth rim
        ]
        ms.compute_selection_by_condition_per_face(condselect=" || ".join(far))
        ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(c_edge), iterations=8, featuredeg=40, selectedonly=True)
    m = ms.current_mesh()
    return m.vertex_matrix(), m.face_matrix()


def _axes(mode: str) -> tuple[int, ...]:
    return {"xy": (0, 1), "x": (0,), "off": ()}[mode]


def _reduce(body, mode: str):
    """Cut to the fundamental domain (x >= 0[, y >= 0]) and drop the cap faces
    on the symmetry planes, leaving the cut open as the BEM expects."""
    for axis in _axes(mode):
        body = body.trim_by_plane(tuple(1.0 if i == axis else 0.0 for i in range(3)), 0.0)
    m = body.to_mesh()
    v = np.asarray(m.vert_properties)[:, :3].astype(float)
    f = np.asarray(m.tri_verts, dtype=np.int64)
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    cap = np.zeros(len(f), bool)
    for axis in _axes(mode):
        cap |= (np.abs(c[:, axis]) < 1e-4) & (n[:, axis] < -0.99)
    f = f[~cap]
    used, inv = np.unique(f, return_inverse=True)
    return v[used], inv.reshape(f.shape)


def _tag(v, f, throat_r: float) -> np.ndarray:
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    src = (np.abs(c[:, 2]) < 0.05) & (np.hypot(c[:, 0], c[:, 1]) < throat_r) & (n[:, 2] > 0.99)
    return np.where(src, SOURCE_TAG, HORN_TAG)


def _nonmanifold_verts(f) -> set[int]:
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    u, c = np.unique(e, axis=0, return_counts=True)
    return set(u[c > 2].ravel().tolist())


def _drop_slivers(v, f, ratio: float = 2e-3):
    """Collapse the shortest edge of sliver triangles (cut artefacts),
    skipping collapses that would pinch the surface (non-manifold edges)."""
    for _ in range(5):
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        e = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], axis=1)
        bad = np.where(area2 / np.maximum(e.max(axis=1) ** 2, 1e-30) < ratio)[0]
        if len(bad) == 0:
            break
        blocked: set[int] = set()
        for _attempt in range(5):
            remap = np.arange(len(v))
            used = set(blocked)
            for i in bad:
                k = int(np.argmin(e[i]))
                p, q = f[i, k], f[i, (k + 1) % 3]
                if p in used or q in used:
                    continue
                # Keep the vertex on a symmetry plane (if any) so cuts stay exact.
                keep, drop = (p, q) if (v[p, 0] == 0.0 or v[p, 1] == 0.0) else (q, p)
                remap[drop] = keep
                used.update((p, q))
            g = remap[f]
            g = g[(g[:, 0] != g[:, 1]) & (g[:, 1] != g[:, 2]) & (g[:, 0] != g[:, 2])]
            pinched = _nonmanifold_verts(g)
            if not pinched:
                break
            # Undo the collapses that merged into the pinched vertices.
            blocked |= {int(x) for x in np.where(np.isin(remap, list(pinched)) & (remap != np.arange(len(v))))[0]} | pinched
        else:
            break
        f = g
    used_v, inv = np.unique(f, return_inverse=True)
    return v[used_v], inv.reshape(f.shape)


def _snap(v, mode: str, tol: float = 1e-3):
    v = v.copy()
    for axis in _axes(mode):
        v[np.abs(v[:, axis]) < tol, axis] = 0.0
        v[v[:, axis] < 0, axis] = 0.0
    return v


def bem_mesh(ref_id: str, tier: str = "quick") -> dict:
    """BEM payload in the same shape as `horn-cli wg bem` output."""
    ref = _entry(ref_id)
    edge = TIER_EDGE.get(tier, TIER_EDGE["quick"])
    mode = ref.get("symmetry", "xy")
    throat_r = float(ref["throat_radius"])
    cache = CACHE_DIR / f"{ref_id}-{tier}-{edge}-{_cache_tag(ref)}-{MESH_VERSION}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    body = _body(ref)
    # Remesh the closed full body (robust, no boundaries), snap vertices that
    # are close to a symmetry plane onto it so the cut runs through existing
    # vertices (few slivers), then cut to the fundamental domain.
    m = body.to_mesh()
    part = _load_body(ref)
    radius = float(np.hypot(part.vertices[:, 0], part.vertices[:, 1]).max()) + 30.0
    coarse = (TIER_FAR_EDGE.get(tier, TIER_FAR_EDGE["quick"]), radius, float(part.vertices[:, 2].max()))
    v, f = _remesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), edge, coarse)
    v = v.copy()
    for axis in _axes(mode):
        v[np.abs(v[:, axis]) < 0.3 * edge, axis] = 0.0
    v, f = _reduce(_manifold(v, f), mode)
    v = _snap(v, mode)
    v, f = _drop_slivers(v, f)
    if _nonmanifold_verts(f):
        raise RuntimeError(f"reference {ref_id}: mesh has non-manifold edges after the symmetry cut")
    # Snapping can flatten a face into a symmetry plane; the cut stays open.
    for axis in _axes(mode):
        f = f[~(v[f][:, :, axis] == 0.0).all(axis=1)]
    used, inv = np.unique(f, return_inverse=True)
    v, f = v[used], inv.reshape(f.shape)
    tags = _tag(v, f, throat_r)
    if not (tags == SOURCE_TAG).any():
        raise RuntimeError(f"reference {ref_id}: throat source faces not found")
    # Tag the coarsened exterior like the parametric meshes do, so resolution
    # diagnostics report the horn surface on its own.
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    r = np.hypot(c[:, 0], c[:, 1])
    rest = tags != SOURCE_TAG
    tags[rest & ((r > radius) | (c[:, 2] < -2.0))] = ENCLOSURE_TAG  # box / driver plug
    outward = (c[:, 0] * n[:, 0] + c[:, 1] * n[:, 1]) > 0.7 * r
    tags[rest & (tags == HORN_TAG) & ((n[:, 2] < -0.7) | (outward & (c[:, 2] < coarse[2] - 20.0)))] = OUTER_TAG
    e = np.stack([np.linalg.norm(v[f[:, k]] - v[f[:, (k + 1) % 3]], axis=1) for k in range(3)], axis=1).max(axis=1)
    max_edge_by_tag = {str(int(t)): round(float(e[tags == t].max()), 3) for t in np.unique(tags)}
    payload = {
        "units": "mm",
        # Observation arcs are centred on the mouth plane: the backends
        # translate by -depth, so depth is the frontmost point of the horn.
        "depth": float(v[:, 2].max()),
        "throat_radius": throat_r,
        "sizing": {"uniform_edge": edge, "far_edge": coarse[0]},
        "summary": {
            "symmetry": mode,
            "triangles": int(len(f)),
            "vertices": int(len(v)),
            "source_triangles": int((tags == SOURCE_TAG).sum()),
            "closed": True,
            "max_edge_mm": round(float(e.max()), 3),
            "max_edge_mm_by_tag": max_edge_by_tag,
            "mount": _mount(ref)["mode"],
        },
        "mesh": {"vertices": v.round(6).tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": mode},
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload))
    return payload


def preview_mesh(ref_id: str) -> dict:
    """Full (unreduced) body for the 3D view."""
    ref = _entry(ref_id)
    cache = CACHE_DIR / f"{ref_id}-preview-{_cache_tag(ref)}-{MESH_VERSION}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    if _mount(ref)["mode"] == "baffle":  # show the part, not the box
        t = _load_body(ref)
        v, f = np.asarray(t.vertices, float), np.asarray(t.faces, np.int64)
    else:
        m = _body(ref).to_mesh()
        v = np.asarray(m.vert_properties)[:, :3].astype(float)
        f = np.asarray(m.tri_verts, dtype=np.int64)
    tags = _tag(v, f, float(ref["throat_radius"]))
    out = {"positions": v.astype(np.float32).ravel().tolist(), "indices": f.ravel().tolist(), "tags": tags.tolist()}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out
