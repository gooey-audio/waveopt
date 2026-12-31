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
Meshes imported in the studio (`imports.py`, ids `import-…`) are served the
same way from local storage.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

from . import blob, imports, sources
from .config import ROOT, RUNS_DIR
from .meshops import _axes, _drop_slivers, _manifold, _nonmanifold_verts, _outer_shell, _reduce, _remesh, _rounded_box, _snap

log = logging.getLogger(__name__)

REF_DIR = Path(os.environ.get("WAVEOPT_REFERENCES", ROOT / "references"))
BLOB_PREFIX = os.environ.get("WAVEOPT_REFERENCES_PREFIX", "waveopt/references/")
CACHE_DIR = RUNS_DIR / "references"
SOURCE_TAG, HORN_TAG, ENCLOSURE_TAG, OUTER_TAG = 2, 1, 3, 5
MESH_VERSION = "v7"
# The baffle pocket sits this far (mm) inside the part's front outline, so
# the box overlaps the part walls. With a hairline inset, decimated walls
# that lean in a fraction of a mm leave open cracks along the flange.
POCKET_INSET = 1.0
CATALOG_TTL_S = 300.0

# Element size (mm) per tier for reference bodies; coarser on exterior
# surfaces away from the horn (baffle box, driver plug, outer walls).
TIER_EDGE = {"screen": 12.0, "quick": 6.0, "full": 3.5, "preview": 3.0}
TIER_FAR_EDGE = {"screen": 30.0, "quick": 20.0, "full": 12.0}
#: Elements across the radius of a marked source, and the finest they get (mm).
SOURCE_ELEMENTS, MIN_SOURCE_EDGE = 3.0, 1.5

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
    if imports.is_import(ref_id):
        try:
            return imports.get(ref_id)
        except FileNotFoundError:
            return None
    return catalog().get(ref_id)


def list_references() -> list[dict]:
    keys = ("id", "name", "description", "author", "license", "source_url", "imported")
    refs = list(catalog().values()) + list(imports.entries().values())
    return [
        {
            **{k: r.get(k) for k in keys},
            "available": True,
            "independent": bool(r.get("source", {}).get("independent")),
            "labelled": bool(r.get("labelled")),
        }
        for r in refs
    ]


def is_reference(design: dict) -> bool:
    return isinstance(design, dict) and "reference" in design


def _entry(ref_id: str) -> dict:
    ref = get(ref_id)
    if ref is None:
        raise FileNotFoundError(f"unknown reference {ref_id!r}: not in the catalog (is WAVEOPT_BLOB_TOKEN set?)")
    return ref


def _body_file(ref: dict) -> Path:
    """Local path of the reference body STL, downloading it once."""
    if ref.get("imported"):
        return imports.body_path(ref["id"])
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


def _body(ref: dict):
    """Closed simulation body. Free-standing: the part plus the driver as a
    plug behind the throat; the plug's face inside the bore (z = 0) is the
    source. Baffle: the part flush in the front of a rounded box, whose face
    at the bottom of the bore is the source. An import with a marked source
    already contains what closes it (`plug` is null)."""
    import manifold3d as m3d
    from shapely.geometry.polygon import orient

    t = _load_body(ref)
    part = _manifold(t.vertices, t.faces)
    mount = _mount(ref)
    if mount["mode"] == "baffle":
        front = float(t.vertices[:, 2].max())
        w, h, d = float(mount["width"]), float(mount["height"]), float(mount["depth"])
        box = _rounded_box(w, h, d, float(mount.get("edge_radius", 12.0))).translate((0.0, 0.0, front - d / 2))
        sil = orient(_silhouette(t).buffer(-POCKET_INSET))
        pocket = m3d.CrossSection([np.asarray(sil.exterior.coords)[:-1]]).extrude(front + 5.0)
        return _outer_shell(((box - pocket) + part).to_mesh())
    if ref.get("source"):
        return part
    plug = ref.get("plug") or {}
    r, length = float(plug.get("radius", 50.0)), float(plug.get("length", 60.0))
    return part + m3d.Manifold.cylinder(length, r, r, 96).translate((0.0, 0.0, -length))


def _tag(v, f, throat_r: float) -> np.ndarray:
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    src = (np.abs(c[:, 2]) < 0.05) & (np.hypot(c[:, 0], c[:, 1]) < throat_r) & (n[:, 2] > 0.99)
    return np.where(src, SOURCE_TAG, HORN_TAG)


def _source_patch(ref: dict):
    """The driven surface marked on an import, or None (the throat disk)."""
    import trimesh

    return trimesh.load(imports.source_path(ref["id"]), force="mesh") if ref.get("source") else None


def _remesh_marked(body, mark: dict, patch, mode: str, edge: float, coarse: tuple[float, float, float], floor: float):
    """Remeshed fundamental domain of a body with a marked source. Cut first,
    as in `cabinet.py`: a boolean merges the triangles of flat faces, which
    would leave a flat piston with a handful of large ones."""
    for axis in _axes(mode):
        body = body.trim_by_plane(tuple(1.0 if i == axis else 0.0 for i in range(3)), 0.0)
    m = body.to_mesh()
    fine = min(edge, max(MIN_SOURCE_EDGE, mark["min_radius_mm"] / SOURCE_ELEMENTS))
    points = np.vstack([patch.vertices, patch.sample(4000, seed=1)])
    v, f = _remesh(
        np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), edge, coarse,
        floor=floor, feature_deg=min(40.0, mark["edge_angle"]), source=(points, fine),
    )  # fmt: skip
    v = v.copy()
    for axis in _axes(mode):
        n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
        cap = (np.abs(v[f][:, :, axis]) < 0.2).all(axis=1) & (n[:, axis] < -0.95)
        f = f[~cap]
        v[np.abs(v[:, axis]) < 0.2, axis] = 0.0
    used, inv = np.unique(f, return_inverse=True)
    return v[used], inv.reshape(f.shape)


def bem_mesh(ref_id: str, tier: str = "quick", *, multi: bool = False) -> dict:
    """BEM payload in the same shape as `horn-cli wg bem` output."""
    ref = _entry(ref_id)
    independent = bool(ref.get("source", {}).get("independent"))
    if independent != multi:
        raise ValueError("Independent marks need multi-source analysis. Grouped marks need single-source analysis.")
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
    body_v, body_f = np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts)
    patch = _source_patch(ref)
    floor = float(ref.get("floor_mm", 0.0))
    if patch is None:
        v, f = _remesh(body_v, body_f, edge, coarse)
        v = v.copy()
        for axis in _axes(mode):
            v[np.abs(v[:, axis]) < 0.3 * edge, axis] = 0.0
        v, f = _reduce(_manifold(v, f), mode)
    else:
        v, f = _remesh_marked(body, ref["source"], patch, mode, edge, coarse, floor)
    v = _snap(v, mode)
    v, f = _drop_slivers(v, f)
    if _nonmanifold_verts(f):
        raise RuntimeError(f"reference {ref_id}: mesh has non-manifold edges after the symmetry cut")
    # Snapping can flatten a face into a symmetry plane; the cut stays open.
    for axis in _axes(mode):
        f = f[~(v[f][:, :, axis] == 0.0).all(axis=1)]
    used, inv = np.unique(f, return_inverse=True)
    v, f = v[used], inv.reshape(f.shape)
    if patch is None:
        tags = _tag(v, f, throat_r)
        moving = tags == SOURCE_TAG
    else:
        parts = [patch]
        if independent:
            # The combined STL stores a contiguous raw facet range per mark.
            # Split before any welding, deduplication or reordering.
            import trimesh

            raw = trimesh.load(imports.source_path(ref_id), force="mesh", process=False)
            counts = ref["source"]["face_counts"]
            if sum(counts) != len(raw.faces) or len(counts) != len(ref["source"]["patches"]):
                raise RuntimeError("Marked source ranges do not match the imported mesh")
            parts = [raw.submesh([idx], append=True, repair=False)
                     for idx in np.split(np.arange(len(raw.faces)), np.cumsum(counts)[:-1])]
        tags = np.full(len(f), HORN_TAG)
        moving = np.zeros(len(f), dtype=bool)
        areas = sources.face_areas(v, f)
        for i, part in enumerate(parts):
            driven = sources.driven_faces(body_v, body_f, part, sources.patch_tolerance(_mount(ref)["mode"]))
            mask = sources.transfer(body_v, body_f, driven, v, f, part, edge)
            if (moving & mask).any():
                raise RuntimeError("Marked sources overlap after remeshing")
            got = float(areas[mask].sum()) * 2 ** len(_axes(mode)) / part.area
            if not 0.9 < got < 1.1:
                raise RuntimeError(f"{ref['name']}: driven surface {i + 1} came out at {100 * got:.0f}% of the marked area; try a finer tier")
            tags[mask] = 100 + i if independent else SOURCE_TAG
            moving |= mask
    if not moving.any():
        raise RuntimeError(f"reference {ref_id}: throat source faces not found")
    # Tag the coarsened exterior like the parametric meshes do, so resolution
    # diagnostics report the horn surface on its own.
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    r = np.hypot(c[:, 0], c[:, 1])
    rest = ~moving
    tags[rest & ((r > radius) | (c[:, 2] < floor - 2.0))] = ENCLOSURE_TAG  # box / driver plug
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
            "source_triangles": int(moving.sum()),
            "closed": True,
            "max_edge_mm": round(float(e.max()), 3),
            "max_edge_mm_by_tag": max_edge_by_tag,
            "mount": _mount(ref)["mode"],
        },
        "mesh": {"vertices": v.round(6).tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": mode},
    }
    if patch is not None:
        payload["source"] = ref["source"]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload))
    return payload


def preview_mesh(ref_id: str) -> dict:
    """Full (unreduced) body for the 3D view."""
    ref = _entry(ref_id)
    if ref.get("labelled"):
        from .case import load_pair

        mesh = load_pair(*imports.read_pair(ref_id)).mesh
        return {"positions": mesh.vertices.ravel().tolist(), "indices": mesh.triangles.ravel().tolist(), "tags": mesh.tags.tolist()}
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
    patch = _source_patch(ref)
    if patch is None:
        tags = _tag(v, f, float(ref["throat_radius"]))
    else:
        tags = np.where(sources.driven_faces(v, f, patch, sources.patch_tolerance(_mount(ref)["mode"])), SOURCE_TAG, HORN_TAG)
    out = {"positions": v.astype(np.float32).ravel().tolist(), "indices": f.ravel().tolist(), "tags": tags.tolist()}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out
