"""Uploaded cabinet models (enclosure designs).

Files are repaired and oriented by `meshfix` and stored under
`runs/uploads/<sha16>/` as `body.stl` (studio cabinet frame, mm),
`meta.json` and the original file. A design refers to an upload by id
(`cabinet.upload`), so saved designs only resolve on the server that
holds the file. Placed radiators (`cabinet.radiators`) name the driver
slot of each cone with `driver_index`.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import numpy as np

from .config import RUNS_DIR

UPLOAD_DIR = RUNS_DIR / "uploads"
MAX_BYTES = 50 * 1024 * 1024
EXTENSIONS = ("stl", "obj", "3mf", "ply")
PREVIEW_FACES = 60000
_ID = re.compile(r"^[0-9a-f]{16}$")


class UploadError(ValueError):
    pass


def _dir(upload_id: str) -> Path:
    if not _ID.match(upload_id or ""):
        raise FileNotFoundError(f"unknown upload {upload_id!r}")
    d = UPLOAD_DIR / upload_id
    if not (d / "meta.json").exists():
        raise FileNotFoundError(f"unknown upload {upload_id!r} (uploads live on the server that received them)")
    return d


def save(data: bytes, filename: str, wall_mm: float = 18.0, units: str = "auto") -> dict:
    """Repair, orient and store an uploaded model; returns its metadata."""
    from . import meshfix

    if len(data) > MAX_BYTES:
        raise UploadError(f"file is larger than {MAX_BYTES // (1024 * 1024)} MB")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in EXTENSIONS:
        raise UploadError(f"unsupported file type .{ext}: use {', '.join('.' + e for e in EXTENSIONS)}")
    sha = hashlib.sha256(data + f"|{wall_mm}|{units}".encode()).hexdigest()[:16]
    d = UPLOAD_DIR / sha
    if (d / "meta.json").exists():
        return meta(sha)
    try:
        body, info = meshfix.repair(data, filename, wall_mm=wall_mm, units=units)
    except UploadError:
        raise
    except Exception as exc:
        raise UploadError(f"could not read the model: {exc}") from exc
    d.mkdir(parents=True, exist_ok=True)
    (d / f"original.{ext}").write_bytes(data)
    body.export(d / "body.stl")
    m = {"id": sha, "name": Path(filename).name, **info, "radiators": []}
    (d / "meta.json").write_text(json.dumps(m, indent=1))
    return m


def radiator_slot(r: dict, n_slots: int, i: int = 0) -> int:
    """Driver slot of placed radiator `r` (its `driver_index`, default 0).
    Cones that share a slot are driven together by that slot's driver."""
    k = r.get("driver_index", 0)
    if isinstance(k, bool) or not isinstance(k, (int, float)) or k != int(k) or not 0 <= k < n_slots:
        raise ValueError(f"cabinet.radiators.{i}: driver_index {k!r} is not a driver slot (the design has {n_slots})")
    return int(k)


def meta(upload_id: str) -> dict:
    return json.loads((_dir(upload_id) / "meta.json").read_text())


def set_radiators(upload_id: str, radiators: list[dict]) -> dict:
    d = _dir(upload_id)
    m = meta(upload_id)
    m["radiators"] = radiators
    (d / "meta.json").write_text(json.dumps(m, indent=1))
    return m


def delete(upload_id: str) -> bool:
    try:
        d = _dir(upload_id)
    except FileNotFoundError:
        return False
    shutil.rmtree(d)
    return True


def _body(upload_id: str):
    import trimesh

    return trimesh.load(_dir(upload_id) / "body.stl", force="mesh")


def body_manifold(upload_id: str):
    """The stored exterior as a manifold3d solid."""
    from .meshops import _manifold

    t = _body(upload_id)
    m = _manifold(t.vertices, t.faces)
    if m.volume() <= 0:
        raise ValueError(f"upload {upload_id}: body is not a closed solid")
    return m


def preview_mesh(upload_id: str) -> dict:
    """Decimated body for the 3D view (positions, indices, tags)."""
    d = _dir(upload_id)
    cache = d / "preview.json"
    if cache.exists():
        return json.loads(cache.read_text())
    t = _body(upload_id)
    v, f = np.asarray(t.vertices, float), np.asarray(t.faces, np.int64)
    if len(f) > PREVIEW_FACES:
        import pymeshlab as ml

        ms = ml.MeshSet()
        ms.add_mesh(ml.Mesh(v, f.astype(np.int32)))
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=PREVIEW_FACES, preservetopology=True)
        mm = ms.current_mesh()
        v, f = mm.vertex_matrix(), mm.face_matrix()
    out = {"positions": np.asarray(v, np.float32).ravel().tolist(), "indices": np.asarray(f).ravel().tolist(), "tags": [3] * len(f)}
    cache.write_text(json.dumps(out))
    return out
