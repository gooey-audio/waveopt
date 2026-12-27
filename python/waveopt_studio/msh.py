"""Read and write labelled triangle meshes as ASCII Gmsh 2.2 (`.msh`).

Every triangle belongs to one named physical group. This is the layout that
`horn_mesh::msh` (Rust) and Boundary Lab's Fusion exporter write. What each
group does is stored separately, see `case.py`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_ELEMENT_KINDS = {1: "line", 3: "quadrangle", 4: "tetrahedron", 9: "second-order triangle", 11: "second-order tetrahedron", 15: "point"}


class MshError(ValueError):
    pass


@dataclass
class LabelledMesh:
    vertices: np.ndarray  # (n, 3) float64, file units
    triangles: np.ndarray  # (m, 3) int64, zero-based
    tags: np.ndarray  # (m,) int64
    names: dict[int, str]  # tag -> surface name; may include names without triangles

    def surface(self, tag: int) -> str:
        return self.names.get(int(tag), f"tag {int(tag)}")


def _sections(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    name: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if name is None:
            if not line:
                continue
            if not line.startswith("$") or line.startswith("$End"):
                raise MshError(f"not a Gmsh mesh: unexpected {line[:40]!r}")
            name = line[1:]
            if name in out:
                raise MshError(f"section ${name} appears twice")
            out[name] = []
        elif line == f"$End{name}":
            name = None
        elif line:
            out[name].append(line)
    if name is not None:
        raise MshError(f"section ${name} is not closed (file cut short?)")
    return out


def _rows(sections: dict[str, list[str]], name: str) -> list[str]:
    lines = sections.get(name)
    if not lines:
        raise MshError(f"no ${name} section")
    try:
        count = int(lines[0])
    except ValueError:
        raise MshError(f"${name} does not start with a count") from None
    if count != len(lines) - 1:
        raise MshError(f"${name} lists {len(lines) - 1} entries, header says {count}")
    return lines[1:]


def parse_msh(data: bytes | str) -> LabelledMesh:
    if isinstance(data, bytes):
        head = data[:200].split()
        if len(head) >= 3 and head[0] == b"$MeshFormat" and head[2] != b"0":
            raise MshError("binary .msh files are not supported: export as ASCII")
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise MshError("not an ASCII Gmsh mesh") from None
    sections = _sections(data)
    fmt = (sections.get("MeshFormat") or [""])[0].split()
    if len(fmt) != 3:
        raise MshError("no $MeshFormat section")
    if fmt[0] not in ("2.2", "2.20"):
        raise MshError(f"Gmsh version {fmt[0]} is not supported: export as version 2.2")
    if fmt[1] != "0":
        raise MshError("binary .msh files are not supported: export as ASCII")

    names: dict[int, str] = {}
    for line in _rows(sections, "PhysicalNames"):
        parts = line.split(None, 2)
        if len(parts) != 3 or len(parts[2]) < 3 or parts[2][0] != '"' or parts[2][-1] != '"':
            raise MshError(f"bad physical name {line!r}")
        try:
            dim, tag = int(parts[0]), int(parts[1])
        except ValueError:
            raise MshError(f"bad physical name {line!r}") from None
        if dim != 2:
            continue
        name = parts[2][1:-1]
        if tag in names:
            raise MshError(f"surface tag {tag} has two names: '{names[tag]}' and '{name}'")
        if name in names.values():
            raise MshError(f"surface '{name}' names more than one tag")
        names[tag] = name

    index: dict[int, int] = {}
    nodes = _rows(sections, "Nodes")
    vertices = np.empty((len(nodes), 3))
    for i, line in enumerate(nodes):
        parts = line.split()
        try:
            node = int(parts[0])
            vertices[i] = [float(x) for x in parts[1:]] if len(parts) == 4 else math.nan
        except ValueError:
            raise MshError(f"bad node {line!r}") from None
        if not np.isfinite(vertices[i]).all():
            raise MshError(f"bad node {line!r}")
        if node in index:
            raise MshError(f"node {node} is defined twice")
        index[node] = i

    elements = _rows(sections, "Elements")
    if not elements:
        raise MshError("mesh has no triangles")
    triangles = np.empty((len(elements), 3), dtype=np.int64)
    tags = np.empty(len(elements), dtype=np.int64)
    for i, line in enumerate(elements):
        try:
            e = [int(x) for x in line.split()]
        except ValueError:
            raise MshError(f"bad element {line!r}") from None
        if len(e) < 3:
            raise MshError(f"bad element {line!r}")
        if e[1] != 2:
            raise MshError(f"element {e[0]} is a {_ELEMENT_KINDS.get(e[1], f'type {e[1]} element')}: only triangles are supported")
        if e[2] < 0 or len(e) != 6 + e[2]:
            raise MshError(f"bad element {line!r}")
        tag = e[3] if e[2] else 0
        if tag not in names:
            raise MshError(f"element {e[0]} is in no named surface (physical tag {tag})")
        try:
            t = [index[n] for n in e[-3:]]
        except KeyError as err:
            raise MshError(f"surface '{names[tag]}': element {e[0]} uses missing node {err.args[0]}") from None
        if len(set(t)) != 3:
            raise MshError(f"surface '{names[tag]}': element {e[0]} repeats a node")
        triangles[i], tags[i] = t, tag
    return LabelledMesh(vertices, triangles, tags, names)


def read_msh(path: str | Path) -> LabelledMesh:
    return parse_msh(Path(path).read_bytes())


def format_msh(mesh: LabelledMesh) -> str:
    """Gmsh 2.2 text; names without triangles are left out, as in Rust."""
    v = np.asarray(mesh.vertices, dtype=np.float64)
    t = np.asarray(mesh.triangles, dtype=np.int64)
    g = np.asarray(mesh.tags, dtype=np.int64)
    if not len(t):
        raise MshError("mesh has no triangles")
    if len(g) != len(t):
        raise MshError(f"{len(g)} tags for {len(t)} triangles")
    if not np.isfinite(v).all():
        raise MshError("mesh has vertices that are not finite")
    used = [int(x) for x in np.unique(g)]
    seen: set[str] = set()
    for tag in used:
        name = mesh.names.get(tag)
        if name is None:
            raise MshError(f"tag {tag} has no surface name")
        if tag <= 0:
            raise MshError(f"surface '{name}': tags must be positive")
        if not name.strip() or '"' in name or not name.isprintable():
            raise MshError(f"surface name {name!r} is empty or has quotes or control characters")
        if name in seen:
            raise MshError(f"surface '{name}' names more than one tag")
        seen.add(name)
    bad = ((t < 0) | (t >= len(v))).any(axis=1)
    if bad.any():
        raise MshError(f"surface '{mesh.surface(g[np.argmax(bad)])}': triangle {int(np.argmax(bad))} uses a missing vertex")
    lines = ["$MeshFormat", "2.2 0 8", "$EndMeshFormat", "$PhysicalNames", str(len(used))]
    lines += [f'2 {tag} "{mesh.names[tag]}"' for tag in used]
    lines += ["$EndPhysicalNames", "$Nodes", str(len(v))]
    # repr() is the shortest text that parses back to the same float.
    lines += [f"{i} {x!r} {y!r} {z!r}" for i, (x, y, z) in enumerate(v.tolist(), 1)]
    lines += ["$EndNodes", "$Elements", str(len(t))]
    lines += [f"{i} 2 2 {tag} {tag} {a} {b} {c}" for i, (tag, (a, b, c)) in enumerate(zip(g.tolist(), (t + 1).tolist()), 1)]
    return "\n".join([*lines, "$EndElements", ""])
