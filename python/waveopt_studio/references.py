"""Reference horns built from real CAD/STL geometry, for comparison.

Reference meshes are third-party designs and are *not* stored in git: put
the files in `references/` (gitignored) or point the env var named in each
entry at them. A reference design is the JSON `{"reference": "<id>", "name": ...}`;
it can be simulated and pinned for A/B comparison but not edited or exported.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import ROOT, RUNS_DIR

REF_DIR = Path(os.environ.get("WAVEOPT_REFERENCES", ROOT / "references"))
CACHE_DIR = RUNS_DIR / "references"
SOURCE_TAG, HORN_TAG, OUTER_TAG = 2, 1, 5

# Uniform element size (mm) per tier for reference bodies.
TIER_EDGE = {"quick": 6.0, "full": 3.5, "preview": 3.0}


@dataclass(frozen=True)
class Reference:
    id: str
    name: str
    description: str
    filename: str
    env: str

    @property
    def path(self) -> Path:
        return Path(os.environ.get(self.env, REF_DIR / self.filename))

    def available(self) -> bool:
        return self.path.exists()


REFERENCES = {
    "es800": Reference(
        id="es800",
        name="ES-800 (real geometry)",
        description=(
            "Joseph Crowe ES-800 bi-radial wood horn, built from the lower-lip STL mirrored about the mating plane, "
            "with the 1\" driver as a plug whose face in the throat is the source. Free-standing (no cabinet)."
        ),
        filename="ES-800.STL",
        env="WAVEOPT_REF_ES800",
    ),
}


def list_references() -> list[dict]:
    return [{"id": r.id, "name": r.name, "description": r.description, "available": r.available()} for r in REFERENCES.values()]


def is_reference(design: dict) -> bool:
    return isinstance(design, dict) and "reference" in design


def _clean_stl(path: Path):
    import trimesh

    t = trimesh.load(path, force="mesh")
    t.merge_vertices(digits_vertex=3)
    t.update_faces(t.area_faces > 1e-6)  # CAD exports carry zero-area slivers
    t.remove_unreferenced_vertices()
    t.merge_vertices(digits_vertex=3)
    if not t.is_watertight:
        raise ValueError(f"{path.name}: mesh is not watertight after cleanup")
    return t


def _manifold(v, f):
    import manifold3d as m3d

    return m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(v, np.float32), tri_verts=np.asarray(f, np.uint32)))


def _es800_body(path: Path):
    """Full ES-800 body in studio coordinates (mm): throat centre at the
    origin, +Z towards the mouth, X horizontal, Y vertical. Returns
    (manifold, throat_radius, depth)."""
    import manifold3d as m3d

    t = _clean_stl(path)
    v = t.vertices.copy()
    ymax, zmax = v[:, 1].max(), v[:, 2].max()
    cx = 0.5 * (v[:, 0].min() + v[:, 0].max())
    # Studio frame: X = x - cx, Y = z - zmax (lip below the mating plane), Z = ymax - y.
    s = np.column_stack([v[:, 0] - cx, v[:, 2] - zmax, ymax - v[:, 1]])
    f = t.faces.copy()
    # (x, y, z) -> (x, z, -y) composed with a translation is a proper rotation
    # (det = +1), so the winding stays valid.
    lower = _manifold(s, f)
    upper = lower.mirror((0.0, 1.0, 0.0))
    body = m3d.Manifold.batch_boolean([lower, upper], m3d.OpType.Add)
    throat_r = 12.7
    # Driver body behind the throat: its front face inside the bore is the source.
    plug = m3d.Manifold.cylinder(60.0, 50.0, 50.0, 96).translate((0.0, 0.0, -60.0))
    body = body + plug
    depth = float(s[:, 2].max())
    return body, throat_r, depth


BUILDERS = {"es800": _es800_body}


def _remesh(v, f, edge: float):
    import pymeshlab as ml

    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(np.asarray(v, float), np.asarray(f, np.int32)))
    ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(edge), iterations=8, featuredeg=40)
    m = ms.current_mesh()
    return m.vertex_matrix(), m.face_matrix()


def _reduce(body, mode: str):
    """Cut to the fundamental domain (x >= 0[, y >= 0]) and drop the cap faces
    on the symmetry planes, leaving the cut open as the BEM expects."""
    if mode in ("x", "xy"):
        body = body.trim_by_plane((1.0, 0.0, 0.0), 0.0)
    if mode == "xy":
        body = body.trim_by_plane((0.0, 1.0, 0.0), 0.0)
    m = body.to_mesh()
    v = np.asarray(m.vert_properties)[:, :3].astype(float)
    f = np.asarray(m.tri_verts, dtype=np.int64)
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    cap = np.zeros(len(f), bool)
    if mode in ("x", "xy"):
        cap |= (np.abs(c[:, 0]) < 1e-4) & (n[:, 0] < -0.99)
    if mode == "xy":
        cap |= (np.abs(c[:, 1]) < 1e-4) & (n[:, 1] < -0.99)
    f = f[~cap]
    used, inv = np.unique(f, return_inverse=True)
    return v[used], inv.reshape(f.shape)


def _tag(v, f, throat_r: float) -> np.ndarray:
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    src = (np.abs(c[:, 2]) < 0.05) & (np.hypot(c[:, 0], c[:, 1]) < throat_r) & (n[:, 2] > 0.99)
    tags = np.where(src, SOURCE_TAG, HORN_TAG)
    return tags


def _drop_slivers(v, f, ratio: float = 2e-3):
    """Collapse the shortest edge of sliver triangles (cut artefacts)."""
    for _ in range(5):
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        e = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], axis=1)
        bad = np.where(area2 / np.maximum(e.max(axis=1) ** 2, 1e-30) < ratio)[0]
        if len(bad) == 0:
            break
        remap = np.arange(len(v))
        used = set()
        for i in bad:
            k = int(np.argmin(e[i]))
            p, q = f[i, k], f[i, (k + 1) % 3]
            if p in used or q in used:
                continue
            # Keep the vertex on a symmetry plane (if any) so cuts stay exact.
            keep, drop = (p, q) if (v[p, 0] == 0.0 or v[p, 1] == 0.0) else (q, p)
            remap[drop] = keep
            used.update((p, q))
        f = remap[f]
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    used_v, inv = np.unique(f, return_inverse=True)
    return v[used_v], inv.reshape(f.shape)


def _snap(v, mode: str, tol: float = 1e-3):
    v = v.copy()
    if mode in ("x", "xy"):
        v[np.abs(v[:, 0]) < tol, 0] = 0.0
        v[v[:, 0] < 0, 0] = 0.0
    if mode == "xy":
        v[np.abs(v[:, 1]) < tol, 1] = 0.0
        v[v[:, 1] < 0, 1] = 0.0
    return v


def bem_mesh(ref_id: str, tier: str = "quick") -> dict:
    """BEM payload in the same shape as `horn-cli wg bem` output."""
    ref = REFERENCES[ref_id]
    if not ref.available():
        raise FileNotFoundError(f"reference geometry missing: put {ref.filename} in {REF_DIR} or set {ref.env}")
    edge = TIER_EDGE.get(tier, TIER_EDGE["quick"])
    key = f"{ref_id}-{tier}-{edge}-{ref.path.stat().st_size}-v3"
    cache = CACHE_DIR / f"{key}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    body, throat_r, depth = BUILDERS[ref_id](ref.path)
    mode = "xy"
    # Remesh the closed full body (robust, no boundaries), snap vertices that
    # are close to a symmetry plane onto it so the cut runs through existing
    # vertices (few slivers), then cut to the fundamental domain.
    m = body.to_mesh()
    v, f = _remesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), edge)
    v = v.copy()
    for axis in (0, 1):
        near = np.abs(v[:, axis]) < 0.3 * edge
        v[near, axis] = 0.0
    body = _manifold(v, f)
    v, f = _reduce(body, mode)
    v = _snap(v, mode)
    v, f = _drop_slivers(v, f)
    tags = _tag(v, f, throat_r)
    if not (tags == SOURCE_TAG).any():
        raise RuntimeError("reference mesh: throat source faces not found")
    payload = {
        "units": "mm",
        "depth": 0.0,  # studio frame already has the throat at z = 0; see translate below
        "throat_radius": throat_r,
        "sizing": {"uniform_edge": edge},
        "summary": {
            "symmetry": mode,
            "triangles": int(len(f)),
            "vertices": int(len(v)),
            "source_triangles": int((tags == SOURCE_TAG).sum()),
            "closed": True,
        },
        "mesh": {"vertices": v.round(6).tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": mode},
    }
    # Observation arcs are centred on the mouth plane: shift so the frontmost
    # point of the horn sits at z = depth (the backends translate by -depth).
    payload["depth"] = float(v[:, 2].max())
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload))
    return payload


def preview_mesh(ref_id: str) -> dict:
    """Full (unreduced) body for the 3D view."""
    ref = REFERENCES[ref_id]
    if not ref.available():
        raise FileNotFoundError(f"reference geometry missing: put {ref.filename} in {REF_DIR} or set {ref.env}")
    cache = CACHE_DIR / f"{ref_id}-preview-{ref.path.stat().st_size}-v3.json"
    if cache.exists():
        return json.loads(cache.read_text())
    body, throat_r, _depth = BUILDERS[ref_id](ref.path)
    m = body.to_mesh()
    v = np.asarray(m.vert_properties)[:, :3].astype(float)
    f = np.asarray(m.tri_verts, dtype=np.int64)
    tags = _tag(v, f, throat_r)
    tags = np.where(tags == SOURCE_TAG, SOURCE_TAG, HORN_TAG)
    out = {"positions": v.astype(np.float32).ravel().tolist(), "indices": f.ravel().tolist(), "tags": tags.tolist()}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out
