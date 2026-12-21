"""Pre-tagged exterior meshes. No repairs, boolean cuts or inferred driver slots."""

import struct
from hashlib import sha256

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

MAX_FACES = 250_000
EDGE_CONTROL = "da9077f61e35f586bcecffe151c4fc9ef643b15bb5a809ad3d80026193ef17c5"


def _edge_tags(meta, n):
    # Only this isolated control has a known +80 mm mouth and no LF patch.
    if meta["mouth"] != "+Z" or set(meta["sources"]) != {"left", "right"}:
        raise ValueError("Invalid isolated control map")
    tags = np.ones(n, dtype=np.int64)
    groups = [dict(tag=1, id="rigid", role="rigid")]
    for name, tag, sign in [("left", 101, -1), ("right", 102, 1)]:
        indices = meta["sources"][name]
        if (
            len(indices) != 96
            or len(set(indices)) != 96
            or any(type(i) != int or not 0 <= i < n or tags[i] != 1 for i in indices)
        ):
            raise ValueError("Invalid isolated control source list")
        tags[indices] = tag
        groups.append(
            dict(
                tag=tag,
                id="hf_" + name,
                role="hf",
                radius_mm=12.5,
                center_mm=[sign * 38.435029, 0, -93.435029],
                normal=[-sign * 2**-0.5, 0, 2**-0.5],
                area_m2=0.00049043912,
            )
        )
    return tags, groups


def _refine(vertices, faces, tags, limit):
    """Bisect marked edges in descending length order on *both* adjacent faces."""
    if not limit:
        return vertices, faces, tags
    if not np.isfinite(limit) or limit <= 0:
        raise ValueError("Invalid edge limit")
    points = list(vertices)
    while True:
        edges = np.unique(np.sort(faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)), axis=0)
        lengths = np.linalg.norm(vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)
        marked = np.flatnonzero(lengths > limit)
        if not len(marked):
            return vertices, faces, tags
        if len(faces) + 2 * len(marked) > MAX_FACES:
            raise ValueError("Refinement exceeds preview budget")
        splits = {}
        for i in marked[np.argsort(-lengths[marked])]:
            a, b = edges[i]
            splits[a, b] = len(points)
            points.append((vertices[a] + vertices[b]) / 2)
        children, labels = [], []
        for face, tag in zip(faces, tags):
            pending = [tuple(face)]
            while pending:
                a, b, c = pending.pop()
                m, x, y, z = min(
                    (splits.get((min(x, y), max(x, y)), len(points)), x, y, z)
                    for x, y, z in ((a, b, c), (b, c, a), (c, a, b))
                )
                if m == len(points):
                    children.append((a, b, c))
                    labels.append(tag)
                else:
                    pending.extend(((x, m, z), (m, y, z)))
        vertices, faces, tags = np.array(points), np.array(children), np.array(labels)


def _connected(n, pairs):
    graph = coo_matrix((np.ones(len(pairs)), pairs.T), shape=(n, n))
    if connected_components(graph, directed=False, return_labels=False) != 1:
        raise ValueError("Disconnected body or source patch")


def _check(vertices, faces, tags, groups):
    xyz = vertices[faces]
    a, b, c = xyz.transpose(1, 0, 2)
    cross = np.cross(b - a, c - a)
    norm = np.linalg.norm(cross, axis=1)
    if not np.all(norm > 0):
        raise ValueError("Zero-area triangle")
    edges = faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
    order = np.lexsort(np.sort(edges, axis=1).T)
    if (
        len(edges) % 2
        or not np.array_equal(edges[order[::2]], edges[order[1::2], ::-1])
        or len(np.unique(edges, axis=0)) != len(edges)
    ):
        raise ValueError("Open, non-manifold or flipped edges")
    if np.sum(a * cross) <= 0:
        raise ValueError("Inward winding")
    pairs = order.reshape(-1, 2) // 3
    _connected(len(faces), pairs)
    maximum = np.linalg.norm(xyz - np.roll(xyz, 1, axis=1), axis=2).max(axis=1)
    sizes, sources = {}, []
    for g in groups:
        selected = tags == g["tag"]
        sizes[g["id"]] = float(maximum[selected].max())
        if g["role"] == "rigid":
            continue
        interior = pairs[selected[pairs].all(axis=1)]
        _connected(int(selected.sum()), np.cumsum(selected)[interior] - 1)
        weights = norm[selected]
        area = float(weights.sum() * 0.5e-6)
        center = np.average(xyz[selected].mean(axis=1), axis=0, weights=weights)
        normal = cross[selected].sum(axis=0) / weights.sum()
        delta = xyz[selected] - center
        if (
            np.linalg.norm(center - g["center_mm"]) > 0.001
            or np.max(np.linalg.norm(cross[selected] / weights[:, None] - g["normal"], axis=1)) > 0.0005
            or np.max(abs(delta @ normal)) > 0.001
            or np.max(np.linalg.norm(delta, axis=2)) > g["radius_mm"] + 0.001
            or not np.isclose(area, g["area_m2"], rtol=1e-6, atol=0)
        ):
            raise ValueError(f"Check scale, area, centre and normals of {g['id']}")
        sources.append(
            dict(
                id=g["id"],
                role=g["role"],
                tag=g["tag"],
                area_m2=area,
                center_mm=center.tolist(),
                normal=normal.tolist(),
            )
        )
    if not sources:
        raise ValueError("Missing source patches")
    return sizes, sources


def exterior(blob: bytes, meta: dict, edge_mm=0):
    digest = sha256(blob).hexdigest()
    if digest != meta["sha256"]:
        raise ValueError("STL digest mismatch. Supply its matching source map.")
    if meta["units"] != "mm" or (digest != EDGE_CONTROL and meta["front"] != "+Z"):
        raise ValueError("Expected millimetres and +Z front")
    n = struct.unpack_from("<I", blob, 80)[0] if len(blob) >= 84 else 0
    if not 0 < n <= MAX_FACES or len(blob) != 84 + 50 * n or (digest != EDGE_CONTROL and n != meta["triangles"]):
        raise ValueError("Invalid binary STL length or facet count")
    if digest == EDGE_CONTROL:
        tags, groups = _edge_tags(meta, n)
    else:
        tags, groups = _range_tags(meta, n)
    raw = np.ndarray((n, 3, 3), dtype="<f4", buffer=blob, offset=96, strides=(50, 12, 4))
    if not np.isfinite(raw).all():
        raise ValueError("Nonfinite STL coordinates")
    vertices, index = np.unique(raw.reshape(-1, 3), axis=0, return_inverse=True)
    v, f = vertices.astype(float), index.reshape(-1, 3)
    if digest == EDGE_CONTROL:
        v[:, 2] -= 80
    sizes, sources = _check(v, f, tags, groups)
    if edge_mm:
        v, f, tags = _refine(v, f, tags, edge_mm)
        sizes, sources = _check(v, f, tags, groups)
    return dict(
        sha256=digest,
        depth=0,
        cabinet_depth_mm=float(np.ptp(v[:, 2])),
        edge_mm=edge_mm,
        sources=sources,
        max_edges_mm=sizes,
        unknowns=len(f),
        matrix_bytes=16 * len(f) ** 2,
        mesh=dict(vertices=v.tolist(), triangles=f.tolist(), tags=tags.tolist(), symmetry="off"),
    )


def _range_tags(meta, n):
    tags = np.zeros(n, dtype=np.int64)
    groups, ids, seen = [], set(), set()
    if not isinstance(meta["groups"], list) or len(meta["groups"]) > 64:
        raise ValueError("Expected up to 64 tagged regions")
    for row in meta["groups"]:
        tag, start, count, name = (row[k] for k in ("tag", "start", "count", "id"))
        if (
            any(type(x) != int for x in (tag, start, count))
            or not 0 < tag < 2**32
            or tag in seen
            or not isinstance(name, str)
            or not name
            or name in ids
            or start < 0
            or count <= 0
            or start + count > n
            or tags[start : start + count].any()
        ):
            raise ValueError("Invalid or overlapping source ranges")
        tags[start : start + count] = tag
        ids.add(name)
        seen.add(tag)
        role = row.get("role", name.split("_")[0] if "normal" in row else "rigid")
        if name in {"woofer", "hf_left", "hf_right", "port_left", "port_right"} and role == "rigid":
            raise ValueError("Missing source geometry")
        if role == "rigid" and any(k in row for k in ("normal", "center_mm", "area_m2", "radius_mm")):
            raise ValueError("Incomplete or rigid source definition")
        if role != "rigid":
            for k, shape in (("normal", (3,)), ("center_mm", (3,)), ("area_m2", ()), ("radius_mm", ())):
                if np.shape(row[k]) != shape or not np.isfinite(row[k]).all():
                    raise ValueError("Invalid source dimensions")
        groups.append(dict(row, role=role))
    if not tags.all():
        raise ValueError("Incomplete facet ranges")
    return tags, groups
