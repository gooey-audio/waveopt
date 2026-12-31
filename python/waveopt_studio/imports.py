"""Imported waveguide meshes (STL/3MF/OBJ/PLY from other CAD tools).

An import is normalized into the reference standard format (`normalize.py`)
and stored under `runs/imports/<sha16>/` as `body.stl`, `entry.json` (a
reference manifest entry) and the original file. It then behaves like a
reference horn with id `import-<sha16>`: `{"reference": "import-…"}`
simulates, previews and pins for A/B like the shared references, but only on
the server that holds the file.

The source is the throat bore found by the normalizer, or the surfaces and
holes marked by hand (`sources.py`). Marked imports also hold `source.stl`,
the driven surface.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from .config import RUNS_DIR

IMPORT_DIR = RUNS_DIR / "imports"
PREFIX = "import-"
MAX_BYTES = 50 * 1024 * 1024
EXTENSIONS = ("stl", "obj", "3mf", "ply")
_ID = re.compile(r"^import-([0-9a-f]{16})$")


class MeshImportError(ValueError):
    pass


def _dir(ref_id: str) -> Path:
    m = _ID.match(ref_id or "")
    if not m:
        raise FileNotFoundError(f"unknown import {ref_id!r}")
    d = IMPORT_DIR / m.group(1)
    if not (d / "entry.json").exists():
        raise FileNotFoundError(f"unknown import {ref_id!r} (imports live on the server that received them)")
    return d


def _check(data: bytes, filename: str, units: str) -> str:
    """The file's extension, if the file and its units are acceptable."""
    from . import normalize

    if len(data) > MAX_BYTES:
        raise MeshImportError(f"file is larger than {MAX_BYTES // (1024 * 1024)} MB")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in EXTENSIONS:
        raise MeshImportError(f"unsupported file type .{ext}: use {', '.join('.' + e for e in EXTENSIONS)}")
    if units not in ("auto", *normalize.UNITS):
        raise MeshImportError(f"unknown units {units!r}")
    return ext


def is_import(ref_id: str) -> bool:
    return bool(_ID.match(ref_id or ""))


def save(
    data: bytes,
    filename: str,
    *,
    name: str = "",
    units: str = "auto",
    mouth: str = "+z",
    rotate: bool = False,
    mount: str = "baffle",
    baffle: tuple[float, float, float] | None = None,
    throat_z: float | None = None,
    throat_d: float | None = None,
    plug_r: float | None = None,
    plug_len: float | None = None,
    source: str | None = None,
    close_openings: bool = False,
) -> dict:
    """Normalize and store an uploaded waveguide mesh; returns its manifest
    entry. `source` is a `sources.Source` as JSON (None: find the throat)."""
    from . import normalize, sources

    ext = _check(data, filename, units)
    if mouth not in normalize.MOUTH_FRAMES:
        raise MeshImportError(f"unknown mouth direction {mouth!r}: use {', '.join(normalize.MOUTH_FRAMES)}")
    if mount not in ("baffle", "free"):
        raise MeshImportError(f"unknown mount {mount!r}: use baffle or free")
    opts = {"units": units, "mouth": mouth, "rotate": rotate, "mount": mount, "baffle": baffle, "throat_z": throat_z, "throat_d": throat_d}
    # Free mount: the driver body behind the throat (default Ø100 × 60 mm).
    plug = {k: v for k, v in (("plug_r", plug_r), ("plug_len", plug_len)) if v is not None}
    opts.update(plug)
    marked = None
    if source:
        if throat_z is not None or throat_d is not None:
            raise MeshImportError("give either a marked source or the throat's plane and diameter")
        try:
            marked = sources.parse_source(source)
        except ValueError as exc:
            raise MeshImportError(str(exc)) from exc
        opts.update(source=marked.model_dump(exclude=None if marked.independent else {"independent"}), close_openings=close_openings)
    sha = hashlib.sha256(data + json.dumps(opts, sort_keys=True).encode()).hexdigest()[:16]
    ref_id = PREFIX + sha
    d = IMPORT_DIR / sha
    if (d / "entry.json").exists():
        entry = get(ref_id)
        if name and entry["name"] != name:
            entry["name"] = name
            (d / "entry.json").write_text(json.dumps(entry, indent=1))
        return entry
    try:
        t, notes = normalize.load_parts([(data, filename)], units, allow_open=mount == "baffle" or marked is not None)
        place = {"frame": normalize.MOUTH_FRAMES[mouth], "swap_xy": rotate, "mount": mount, "baffle": baffle, **plug}
        patch = None
        if marked:
            body, patch, fields, more = sources.normalize_marked(t, marked, close_openings=close_openings, **place)
        else:
            body, fields, more = normalize.normalize(t, throat_z=throat_z, throat_d=throat_d, **place)
    except ValueError as exc:
        raise MeshImportError(str(exc)) from exc
    except Exception as exc:
        raise MeshImportError(f"could not read the model: {exc}") from exc
    stl = body.export(file_type="stl")
    d.mkdir(parents=True, exist_ok=True)
    (d / f"original.{ext}").write_bytes(data)
    (d / "body.stl").write_bytes(stl)
    if patch is not None:
        (d / "source.stl").write_bytes(patch.export(file_type="stl"))
    entry = {
        "id": ref_id,
        "name": name or Path(filename).stem,
        "description": f"Imported from {Path(filename).name}",
        "imported": True,
        "file": "body.stl",
        "sha256": hashlib.sha256(stl).hexdigest(),
        **fields,
        "options": opts,
        "notes": notes + more,
    }
    (d / "entry.json").write_text(json.dumps(entry, indent=1))
    return entry


def get(ref_id: str) -> dict:
    return json.loads((_dir(ref_id) / "entry.json").read_text())


def body_path(ref_id: str) -> Path:
    return _dir(ref_id) / "body.stl"


def source_path(ref_id: str) -> Path:
    return _dir(ref_id) / "source.stl"


def inspect(data: bytes, filename: str, *, units: str = "auto", edge_angle: float | None = None) -> dict:
    """The mesh with the surfaces and holes that can be marked as the source."""
    from . import sources

    _check(data, filename, units)
    try:
        return sources.inspect(data, filename, units, sources.EDGE_ANGLE if edge_angle is None else edge_angle)
    except ValueError as exc:
        raise MeshImportError(str(exc)) from exc
    except Exception as exc:
        raise MeshImportError(f"could not read the model: {exc}") from exc


def entries() -> dict[str, dict]:
    """id -> manifest entry for every stored import."""
    out = {}
    if IMPORT_DIR.exists():
        for f in sorted(IMPORT_DIR.glob("*/entry.json"), key=lambda p: p.stat().st_mtime):
            try:
                e = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            out[e["id"]] = e
    return out


def delete(ref_id: str) -> bool:
    try:
        d = _dir(ref_id)
    except FileNotFoundError:
        return False
    shutil.rmtree(d)
    return True


def save_pair(raw: bytes, data: bytes, name: str) -> dict:
    """Store an already validated pair under internal names, never user paths."""
    sha = hashlib.sha256(b"waveopt\0" + raw).hexdigest()[:16]
    d = IMPORT_DIR / sha
    d.mkdir(parents=True, exist_ok=True)
    (d / "model.waveopt").write_bytes(raw)
    (d / "body.msh").write_bytes(data)
    entry = {
        "id": PREFIX + sha, "name": Path(name).stem, "imported": True, "labelled": True,
        "description": "Labelled WaveOpt case", "source": {"independent": True},
    }
    (d / "entry.json").write_text(json.dumps(entry))
    return entry


def read_pair(ref_id: str):
    from .case import parse_case

    d = _dir(ref_id)
    return parse_case((d / "model.waveopt").read_bytes()), (d / "body.msh").read_bytes()
