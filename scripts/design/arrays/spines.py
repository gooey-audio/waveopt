"""Square through-post support, including its exposed faces in the acoustic domain."""

import numpy as np
import trimesh
from shapes import SIZES, attach, complete, geometry

POST = 8


def posts(spec, h):
    family, _deg, _L, _n, _pitch, W = spec
    for x in [W / 2 - 23, 23 - W / 2]:
        for z in [34, 86]:
            y0 = -150
            y1 = 215 if family != "Fold" else 190
            ys = np.linspace(y0, y1, 1 + int(np.ceil((y1 - y0) / h)))
            a = POST / 2
            v = [
                (x + i, y, z + j)
                for y in ys
                for i, j in [(-a, -a), (-a, a), (a, a), (a, -a)]
            ]
            m = len(v) - 4
            t = [(2, 1, 0), (3, 2, 0), (m, m + 1, m + 2), (m, m + 2, m + 3)]
            for i in range(m):
                j = i + 1 if i % 4 != 3 else i - 3
                t.extend([(i, j, j + 4), (i, j + 4, i + 4)])
            rod = trimesh.Trimesh(v, t)
            assert rod.is_volume
            yield rod


def union(spec, h):
    sheets = [complete(q, 0) for q in geometry(spec, h)]
    sticks = list(posts(spec, h))
    import manifold3d as md

    def convert(q):
        return md.Manifold(
            md.Mesh(
                np.asarray(q.vertices, dtype="f", order="C"),
                np.asarray(q.faces, dtype="uint32", order="C"),
                face_id=np.arange(len(q.faces), dtype="uint32"),
            )
        )

    r = md.Manifold.batch_boolean(
        [convert(q) for q in sheets + sticks], md.OpType.Add
    ).to_mesh()
    m = trimesh.Trimesh(r.vert_properties, r.tri_verts)
    assert m.is_volume and m.body_count == 1
    return m


def supported(spec, tier):
    s = union(spec, SIZES[tier][-1])
    raw = attach(spec, tier, False)
    m = raw["mesh"]
    f = np.array(m["triangles"])
    tags = np.array(m["tags"])
    f = f[tags != 31]
    v = np.array(m["vertices"])[: f.max() + 1]
    faces = s.faces
    x = s.vertices[faces, 0]
    assert not ((x.min(1) < -1e-5) & (x.max(1) > 1e-5)).any()
    faces = faces[x.mean(1) > 0]
    ids, inv = np.unique(faces, return_inverse=True)
    m.update(
        vertices=np.vstack([v, s.vertices[ids]]).tolist(),
        triangles=np.vstack([f, inv.reshape(-1, 3) + len(v)]).tolist(),
        tags=tags[tags != 31].tolist() + [31] * len(faces),
    )
    return raw
