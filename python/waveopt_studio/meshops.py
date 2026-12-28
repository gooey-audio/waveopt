"""Mesh operations shared by the reference horns, cabinet BEM meshes and
uploaded models: manifold booleans, isotropic remeshing (pymeshlab),
symmetry reduction and sliver cleanup. Units are millimetres."""

from __future__ import annotations

import numpy as np


def _manifold(v, f):
    import manifold3d as m3d

    return m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(v, np.float32), tri_verts=np.asarray(f, np.uint32)))


def _outer_shell(m):
    """Drop internal voids (closed pockets behind a flush-mounted part)."""
    import trimesh

    t = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)
    parts = t.split(only_watertight=False)
    if len(parts) > 1:
        t = max(parts, key=lambda p: p.area)
    return _manifold(t.vertices, t.faces)


def _rounded_box(w: float, h: float, d: float, r: float):
    import manifold3d as m3d

    r = max(min(r, 0.49 * min(w, h, d)), 0.1)
    ball = m3d.Manifold.sphere(r, 24)
    corners = [ball.translate((sx * (w / 2 - r), sy * (h / 2 - r), sz * (d / 2 - r))) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    return m3d.Manifold.batch_hull(corners)


def _remesh(
    v,
    f,
    edge: float,
    coarse: tuple[float, float, float] | None = None,
    *,
    floor: float = 0.0,
    feature_deg: float = 40.0,
    source: tuple[np.ndarray, float] | None = None,
):
    """Isotropic remesh at `edge`; with `coarse=(edge, radius, front)`,
    exterior faces that don't see the sound field from the horn (outside
    `radius`, behind the throat plane, facing backwards or outwards below
    the mouth rim at z = front) are then coarsened.

    `floor` is the height of the throat plane. `source=(points, edge)` gives
    points on a source that may be anywhere on the body: the surface near them
    is meshed at that edge, and never coarsened."""
    import pymeshlab as ml

    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(np.asarray(v, float), np.asarray(f, np.int32)))

    # Keep the outline of a marked source: 1% of the body's size, the default,
    # lets the remesher cut the corners of a throat.
    stray = ml.PercentageValue(1) if source is None else ml.PureValue(0.1)

    def remesh(length: float, selected: bool) -> None:
        # Pass every option each time: pymeshlab keeps them between calls.
        ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(length), iterations=8, featuredeg=feature_deg, selectedonly=selected, maxsurfdist=stray)

    far_from_source = ""
    if source is not None:
        from scipy.spatial import cKDTree

        tree = cKDTree(source[0])

        def mark() -> None:
            """Face quality = distance of the face to the source."""
            m = ms.current_mesh()
            mv, mf = m.vertex_matrix(), m.face_matrix()
            ms.clear()
            ms.add_mesh(ml.Mesh(mv, mf, f_scalar_array=tree.query(mv[mf].mean(axis=1))[0]))

        far_from_source = f" && (fq > {2 * edge})"
        if source[1] < 0.8 * edge:
            # Small source: fine everywhere first, so its outline survives.
            remesh(source[1], False)
            mark()
            ms.compute_selection_by_condition_per_face(condselect=f"fq > {2 * edge}")
            remesh(edge, True)
        else:
            remesh(edge, False)
    else:
        remesh(edge, False)
    if coarse is not None:
        if source is not None:
            mark()
        c_edge, radius, front = coarse
        r = "sqrt(x0*x0+y0*y0)"
        far = [
            f"({r} > {radius})",  # beyond the part (baffle box)
            f"(z0 < {floor - 2})",  # behind the throat plane (plug, box)
            "(fnz < -0.7)",  # back-facing exterior
            f"((x0*fnx+y0*fny) > 0.7*{r} && z0 < {front - 20.0})",  # outer side walls, away from the mouth rim
        ]
        ms.compute_selection_by_condition_per_face(condselect=f"({' || '.join(far)}){far_from_source}")
        remesh(c_edge, True)
    m = ms.current_mesh()
    return m.vertex_matrix(), m.face_matrix()


def _axes(mode: str) -> tuple[int, ...]:
    return {"xy": (0, 1), "x": (0,), "off": ()}[mode]


def _reduce(body, mode: str):
    """Cut to the fundamental domain (x >= 0[, y >= 0]) and drop the cap faces
    on the symmetry planes, leaving the cut open as the BEM expects."""
    for axis in _axes(mode):
        body = body.trim_by_plane(tuple(1.0 if i == axis else 0.0 for i in range(3)), 0.0)
    m = body.to_mesh()
    v = np.asarray(m.vert_properties)[:, :3].astype(float)
    f = np.asarray(m.tri_verts, dtype=np.int64)
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    cap = np.zeros(len(f), bool)
    for axis in _axes(mode):
        cap |= (np.abs(c[:, axis]) < 1e-4) & (n[:, axis] < -0.99)
    f = f[~cap]
    used, inv = np.unique(f, return_inverse=True)
    return v[used], inv.reshape(f.shape)


def _nonmanifold_verts(f) -> set[int]:
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    u, c = np.unique(e, axis=0, return_counts=True)
    return set(u[c > 2].ravel().tolist())


def _drop_slivers(v, f, ratio: float = 2e-3):
    """Collapse the shortest edge of sliver triangles (cut artefacts),
    skipping collapses that would pinch the surface (non-manifold edges)."""
    for _ in range(5):
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        e = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], axis=1)
        bad = np.where(area2 / np.maximum(e.max(axis=1) ** 2, 1e-30) < ratio)[0]
        if len(bad) == 0:
            break
        blocked: set[int] = set()
        for _attempt in range(5):
            remap = np.arange(len(v))
            used = set(blocked)
            for i in bad:
                k = int(np.argmin(e[i]))
                p, q = f[i, k], f[i, (k + 1) % 3]
                if p in used or q in used:
                    continue
                # Keep the vertex on a symmetry plane (if any) so cuts stay exact.
                keep, drop = (p, q) if (v[p, 0] == 0.0 or v[p, 1] == 0.0) else (q, p)
                remap[drop] = keep
                used.update((p, q))
            g = remap[f]
            g = g[(g[:, 0] != g[:, 1]) & (g[:, 1] != g[:, 2]) & (g[:, 0] != g[:, 2])]
            pinched = _nonmanifold_verts(g)
            if not pinched:
                break
            # Undo the collapses that merged into the pinched vertices.
            blocked |= {int(x) for x in np.where(np.isin(remap, list(pinched)) & (remap != np.arange(len(v))))[0]} | pinched
        else:
            break
        f = g
    used_v, inv = np.unique(f, return_inverse=True)
    return v[used_v], inv.reshape(f.shape)


def _snap(v, mode: str, tol: float = 1e-3):
    v = v.copy()
    for axis in _axes(mode):
        v[np.abs(v[:, axis]) < tol, axis] = 0.0
        v[v[:, axis] < 0, axis] = 0.0
    return v
