"""Analysis cases (`.waveopt`): what each surface of a labelled `.msh` does.

The mesh says which triangles belong to a surface; the case says which
surfaces move, which move together, and where the response is observed.
Every excitation is solved at 1 m/s. All problems are raised as `CaseError`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .msh import LabelledMesh, MshError, format_msh, parse_msh


class CaseError(ValueError):
    pass


Axis = Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
Name = Annotated[str, Field(min_length=1)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class MeshRef(_Model):
    file: Name
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    units: Literal["mm"]
    symmetry: Literal["off", "x", "xy"]


class Observation(_Model):
    origin_mm: tuple[float, float, float]
    front: Axis
    up: Axis


class NormalMotion(_Model):
    kind: Literal["normal"]


class Excitation(_Model):
    id: Name
    surfaces: Annotated[list[Name], Field(min_length=1)]
    motion: NormalMotion


class Case(_Model):
    format: Literal["waveopt"]
    version: Literal[1]
    mesh: MeshRef
    observation: Observation
    boundaries: dict[Name, Literal["rigid", "moving"]]
    excitations: Annotated[list[Excitation], Field(min_length=1)]


@dataclass
class LoadedCase:
    case: Case
    mesh: LabelledMesh

    def tags_by_excitation(self) -> dict[str, list[int]]:
        tag = {name: t for t, name in self.mesh.names.items()}
        return {e.id: [tag[s] for s in e.surfaces] for e in self.case.excitations}


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise CaseError(f"'{key}' is given twice")
        out[key] = value
    return out


def parse_case(text: str | bytes) -> Case:
    """Parse and check everything that does not need the mesh."""
    try:
        raw = json.loads(text, object_pairs_hook=_no_duplicates)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise CaseError(f"not a .waveopt file: {e}") from None
    # Checked first: another version may differ in any other field.
    if not isinstance(raw, dict) or raw.get("format") != "waveopt":
        raise CaseError("not a .waveopt file")
    if type(raw.get("version")) is not int or raw["version"] != 1:
        raise CaseError(f".waveopt version {raw.get('version')!r} is not supported (expected 1)")
    try:
        case = Case.model_validate(raw)
    except ValidationError as e:
        raise CaseError("; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())) from None

    if case.mesh.file in (".", "..") or any(c in case.mesh.file for c in "/\\:\0"):
        raise CaseError(f"mesh.file must be a file name next to the case, not {case.mesh.file!r}")
    if case.observation.front[1] == case.observation.up[1]:
        raise CaseError("observation: front and up are on the same axis")
    ids: set[str] = set()
    driven: dict[str, str] = {}
    for e in case.excitations:
        if e.id in ids:
            raise CaseError(f"excitation '{e.id}' is given twice")
        ids.add(e.id)
        for s in e.surfaces:
            if s in driven:
                raise CaseError(f"surface '{s}' is driven more than once ('{driven[s]}' and '{e.id}')")
            driven[s] = e.id
            if s not in case.boundaries:
                raise CaseError(f"excitation '{e.id}' drives '{s}', which has no boundary")
            if case.boundaries[s] == "rigid":
                raise CaseError(f"surface '{s}' is rigid but excitation '{e.id}' drives it")
    for s, kind in case.boundaries.items():
        if kind == "moving" and s not in driven:
            raise CaseError(f"surface '{s}' is moving but no excitation drives it")
    return case


def check_mesh(case: Case, mesh: LabelledMesh) -> None:
    """Check that the labels match the mesh and that the mesh can be solved."""
    groups = set(mesh.names.values())
    for s in sorted(groups - set(case.boundaries)):
        raise CaseError(f"surface '{s}' is in the mesh but has no boundary")
    for s in sorted(set(case.boundaries) - groups):
        raise CaseError(f"boundary '{s}' is not a surface in the mesh")
    used = {mesh.surface(t) for t in np.unique(mesh.tags)}
    for s, kind in case.boundaries.items():
        if kind == "moving" and s not in used:
            raise CaseError(f"surface '{s}' is moving but has no triangles")
    _check_closed(mesh, case.mesh.symmetry)


def _check_closed(mesh: LabelledMesh, symmetry: str) -> None:
    v, t = mesh.vertices, mesh.triangles
    n = len(t)
    planes = {"off": [], "x": [0], "xy": [0, 1]}[symmetry]
    tol = 1e-6 * max(float(np.abs(v).max()), 1e-12)  # as horn_mesh::quality::edge_report

    def names(tri: np.ndarray) -> str:
        return ", ".join(f"'{mesh.surface(x)}'" for x in np.unique(mesh.tags[tri]))

    for ax in planes:
        out = (v[t][:, :, ax] < -tol).any(axis=1)
        if out.any():
            raise CaseError(f"symmetry '{symmetry}' keeps {'xy'[ax]} >= 0, but surface {names(np.flatnonzero(out))} crosses it")

    edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    owner = np.tile(np.arange(n), 3)
    _, inv, count = np.unique(np.sort(edges, axis=1), axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    uses = count[inv]
    on_plane = np.zeros(len(edges), dtype=bool)
    for ax in planes:
        on_plane |= (np.abs(v[edges][:, :, ax]) <= tol).all(axis=1)
    open_ = (uses == 1) & ~on_plane
    if open_.any():
        raise CaseError(f"mesh is not closed: {int(open_.sum())} open edges on surface {names(owner[open_])}")
    if (uses > 2).any():
        raise CaseError(f"more than two triangles share an edge on surface {names(owner[uses > 2])}")
    _, dinv, dcount = np.unique(edges, axis=0, return_inverse=True, return_counts=True)
    flipped = dcount[dinv.reshape(-1)] > 1
    if flipped.any():
        raise CaseError(f"neighbouring triangles are wound in opposite directions on surface {names(owner[flipped])}")

    # Each separate body must enclose positive volume. The planes a reduced
    # mesh is cut on pass through the origin and so add nothing to the sum.
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    order = np.argsort(inv, kind="stable")
    pair = np.flatnonzero(inv[order][1:] == inv[order][:-1])
    a, b = owner[order[pair]], owner[order[pair + 1]]
    parts, body = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(n, n)), directed=False)
    c = v[t]
    volume = np.bincount(body, np.einsum("ij,ij->i", c[:, 0], np.cross(c[:, 1], c[:, 2])) / 6.0, minlength=parts)
    if (volume <= 0).any():
        raise CaseError(f"triangles are wound inwards on surface {names(np.flatnonzero(volume[body] <= 0))}")


def load_case(path: str | Path) -> LoadedCase:
    """Read a `.waveopt` file and the `.msh` next to it, and check both."""
    path = Path(path)
    case = parse_case(path.read_bytes())
    msh = path.with_name(case.mesh.file)
    if not msh.is_file():
        raise CaseError(f"mesh {case.mesh.file} is not next to {path.name}")
    return load_pair(case, msh.read_bytes())


def load_pair(case: Case, data: bytes) -> LoadedCase:
    """Validate the exact mesh bytes for an already parsed case, including in-memory uploads."""
    if hashlib.sha256(data).hexdigest() != case.mesh.sha256:
        raise CaseError(f"{case.mesh.file} has changed since the case was written (sha256 differs)")
    try:
        mesh = parse_msh(data)
    except MshError as e:
        raise CaseError(f"{case.mesh.file}: {e}") from None
    check_mesh(case, mesh)
    return LoadedCase(case, mesh)


def save_case(
    path: str | Path,
    mesh: LabelledMesh,
    excitations: dict[str, list[str]],
    *,
    origin_mm: tuple[float, float, float] = (0.0, 0.0, 0.0),
    front: str = "+Z",
    up: str = "+Y",
    symmetry: str = "off",
) -> Case:
    """Write `<path>` and the `.msh` next to it. Surfaces in `excitations`
    (id -> surface names) move; all others are rigid. Nothing is written if
    the pair would not load."""
    path = Path(path)
    if path.suffix != ".waveopt":
        raise CaseError(f"{path.name} must end in .waveopt")
    data = format_msh(mesh).encode()
    moving = {s for surfaces in excitations.values() for s in surfaces}
    used = {mesh.names[int(t)] for t in np.unique(mesh.tags)}
    for s in sorted(moving - used):
        raise CaseError(f"surface '{s}' is moving but has no triangles")
    msh = path.with_suffix(".msh")
    raw = {
        "format": "waveopt",
        "version": 1,
        "mesh": {"file": msh.name, "sha256": hashlib.sha256(data).hexdigest(), "units": "mm", "symmetry": symmetry},
        "observation": {"origin_mm": [float(x) for x in origin_mm], "front": front, "up": up},
        "boundaries": {s: "moving" if s in moving else "rigid" for s in sorted(used)},
        "excitations": [{"id": i, "surfaces": list(s), "motion": {"kind": "normal"}} for i, s in excitations.items()],
    }
    text = json.dumps(raw, indent=2, ensure_ascii=False) + "\n"
    case = parse_case(text)
    check_mesh(case, parse_msh(data))
    msh.write_bytes(data)
    path.write_bytes(text.encode())
    return case
