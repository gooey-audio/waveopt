"""Thin wrapper around `horn-cli wg|box ...` (the Rust geometry core and
the enclosure lumped model)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from functools import lru_cache

from .config import horn_cli


class GeometryError(RuntimeError):
    pass


def _run(args: list[str], design: dict | None = None, timeout: float = 120.0, family: str = "wg") -> dict | list:
    proc = subprocess.run(
        [horn_cli(), family, *args],
        input=json.dumps(design) if design is not None else None,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        msg = proc.stderr.strip().splitlines()
        raise GeometryError(msg[-1] if msg else f"horn-cli failed ({proc.returncode})")
    return json.loads(proc.stdout)


def kind_of(design: dict) -> str:
    """Design family: "waveguide" (default) or "enclosure"."""
    return design.get("kind", "waveguide") if isinstance(design, dict) else "waveguide"


def is_enclosure(design: dict) -> bool:
    return kind_of(design) == "enclosure"


@lru_cache(maxsize=1)
def presets() -> list[dict]:
    return _run(["presets"])  # type: ignore[return-value]


@lru_cache(maxsize=1)
def _enclosure_presets() -> str:
    return json.dumps(_run(["presets"], family="box"))


def enclosure_presets() -> list[dict]:
    """Built-in enclosure presets (fresh copies: callers may edit them)."""
    return json.loads(_enclosure_presets())


@lru_cache(maxsize=1)
def drivers() -> dict:
    return _run(["drivers"], family="box")  # type: ignore[return-value]


def nonlinear_args(nonlinear: bool | dict | None) -> list[str]:
    """`horn-cli box solve` flags for `nonlinear`: falsy for none, `True` for
    the defaults, or `{"drive_v": V, "freqs": [Hz, ...]}` (either optional)."""
    if not nonlinear:
        return []
    args = ["--nonlinear"]
    if isinstance(nonlinear, dict):
        unknown = set(nonlinear) - {"drive_v", "freqs"}
        if unknown:
            raise ValueError(f"nonlinear options take drive_v and freqs, not {', '.join(sorted(unknown))}")
        drive = nonlinear.get("drive_v")
        if drive is not None:
            if isinstance(drive, bool) or not isinstance(drive, (int, float)):
                raise ValueError("nonlinear.drive_v must be a number")
            args += ["--drive", repr(float(drive))]
        freqs = nonlinear.get("freqs")
        if freqs is not None:
            if not isinstance(freqs, (list, tuple)) or not freqs or any(isinstance(f, bool) or not isinstance(f, (int, float)) for f in freqs):
                raise ValueError("nonlinear.freqs must be a non-empty list of numbers")
            args += ["--nl-freqs", ",".join(repr(float(f)) for f in freqs)]
    elif nonlinear is not True:
        raise ValueError("nonlinear must be true or {drive_v, freqs}")
    return args


def lem_solve(design: dict, load: dict | None = None, nonlinear: bool | dict | None = None) -> dict:
    """Lumped-element solve; with a BEM radiation `load` the response gains
    `spl_bem` and `baffle_step_db`. `nonlinear` (True, or `{drive_v, freqs}`)
    adds the nonlinearity proxy under `nonlinear` (H2/H3/THD, compression,
    port compression and Strouhal; always on the lumped load)."""
    extra = nonlinear_args(nonlinear)
    if load is None:
        return _run(["solve", "-", *extra], design, family="box")  # type: ignore[return-value]
    return _run(["solve", "-", "--radiation-load", "-", *extra], {"design": design, "load": load}, family="box")  # type: ignore[return-value]


def enclosure_sync(design: dict) -> dict:
    """Derived values brought in line with the cabinet (`horn-cli box sync`):
    net volume, port length from a target Fb, drivers and ports kept on
    their panels, slot 0 mirrored into the legacy `driver` and
    `cabinet.driver_x/y`. Keys outside the enclosure schema (e.g.
    `structure`) are kept, as the studio's `enclosure_sync_json` does."""
    return {**design, **_run(["sync", "-"], design, family="box")}  # type: ignore[dict-item]


def enclosure_check(design: dict) -> list[str]:
    return _run(["check", "-"], design, family="box")  # type: ignore[return-value]


def check(design: dict) -> dict:
    from . import references

    if is_enclosure(design):
        raise GeometryError("enclosure designs have no waveguide checks; use /api/box/solve")
    if references.is_reference(design):
        raise GeometryError("reference horns have no parametric checks")
    return _run(["check", "-"], design)  # type: ignore[return-value]


#: Smallest BEM mesh scale (horn-mesh `MIN_BEM_SCALE`).
MIN_MESH_SCALE = 0.1


def check_mesh_scale(design: dict, scale: float) -> float:
    """Validate a BEM mesh scale (element sizes × scale); parametric waveguides only."""
    from . import references

    scale = float(scale)
    if not MIN_MESH_SCALE <= scale <= 1.0:
        raise ValueError(f"mesh scale {scale:g} outside {MIN_MESH_SCALE:g}..1")
    if scale != 1.0 and (is_enclosure(design) or references.is_reference(design)):
        raise ValueError("mesh scale applies to parametric waveguides only")
    return scale


def max_matrix_bytes() -> float:
    """Largest dense BEM matrix a server solve may build: `WAVEOPT_MAX_MATRIX_GB`, else half the RAM."""
    gb = os.environ.get("WAVEOPT_MAX_MATRIX_GB")
    if gb:
        return float(gb) * 1e9
    try:
        return 0.5 * os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):  # pragma: no cover - non-POSIX
        return 8e9


def matrix_too_large(triangles: int, scale: float = 1.0) -> str | None:
    """Why a mesh is too big to solve here (f32 complex dense matrix), or None."""
    need, limit = 8.0 * triangles * triangles, max_matrix_bytes()
    if need <= limit:
        return None
    return (
        f"mesh × {scale:g}: {triangles:,} triangles needs a {need / 1e9:.1f} GB matrix; "
        f"limit {limit / 1e9:.1f} GB (set WAVEOPT_MAX_MATRIX_GB to raise it)"
    )


def bem_mesh(design: dict, tier: str = "quick", sizes: list[float] | None = None, scale: float = 1.0) -> dict:
    from . import references

    check_mesh_scale(design, scale)
    if is_enclosure(design):
        from . import cabinet

        return cabinet.bem_mesh(design, tier)
    if references.is_reference(design):
        return references.bem_mesh(design["reference"], tier)
    args = ["bem", "-", "--tier", tier]
    if sizes:
        args += ["--sizes", ",".join(str(s) for s in sizes)]
    if scale != 1.0:
        args += ["--scale", str(scale)]
    return _run(args, design)  # type: ignore[return-value]


def print_body(design: dict, tier: str = "preview") -> dict:
    from . import references

    if is_enclosure(design):
        raise GeometryError("enclosure designs cannot be exported as a printable part")
    if references.is_reference(design):
        raise GeometryError("reference horns are third-party designs and cannot be exported")
    return _run(["print", "-", "--tier", tier], design)  # type: ignore[return-value]


def cabinet_preview(design: dict, detail: float = 1.5) -> dict:
    """The cabinet preview mesh of an enclosure design (`horn-cli box preview - --detail`): `{units, mesh{vertices,
    triangles, tags, symmetry}, radiators}` in mm, the baffle at z = 0 facing +z, cones tagged 6 and ports 7.
    `detail` scales the element size (1 = the studio's fine preview; larger is coarser)."""
    if not is_enclosure(design):
        raise GeometryError("only enclosure designs have a cabinet preview")
    return _run(["preview", "-", "--detail", str(float(detail))], design, family="box")  # type: ignore[return-value]


def design_hash(design: dict, *extra) -> str:
    blob = json.dumps([design, *extra], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]
