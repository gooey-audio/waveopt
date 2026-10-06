"""Thin wrapper around `horn-cli wg ...` (the Rust geometry core)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from functools import lru_cache

from .config import horn_cli


class GeometryError(RuntimeError):
    pass


def _run(args: list[str], design: dict | None = None, timeout: float = 120.0) -> dict | list:
    proc = subprocess.run(
        [horn_cli(), "wg", *args],
        input=json.dumps(design) if design is not None else None,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        msg = proc.stderr.strip().splitlines()
        raise GeometryError(msg[-1] if msg else f"horn-cli failed ({proc.returncode})")
    return json.loads(proc.stdout)


@lru_cache(maxsize=1)
def presets() -> list[dict]:
    return _run(["presets"])  # type: ignore[return-value]


def check(design: dict) -> dict:
    from . import references

    if references.is_reference(design):
        raise GeometryError("reference horns have no parametric checks")
    return _run(["check", "-"], design)  # type: ignore[return-value]


def bem_mesh(design: dict, tier: str = "quick", sizes: list[float] | None = None) -> dict:
    from . import references

    if references.is_reference(design):
        return references.bem_mesh(design["reference"], tier)
    args = ["bem", "-", "--tier", tier]
    if sizes:
        args += ["--sizes", ",".join(str(s) for s in sizes)]
    return _run(args, design)  # type: ignore[return-value]


def print_body(design: dict, tier: str = "preview") -> dict:
    from . import references

    if references.is_reference(design):
        raise GeometryError("reference horns are third-party designs and cannot be exported")
    return _run(["print", "-", "--tier", tier], design)  # type: ignore[return-value]


def design_hash(design: dict, *extra) -> str:
    blob = json.dumps([design, *extra], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]
