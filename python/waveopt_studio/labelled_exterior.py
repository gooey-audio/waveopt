"""Bridge Studio's physical surfaces to full-body exterior BEM excitations."""

from __future__ import annotations

import numpy as np

from .case import CaseError, LoadedCase

MAX_FACES = 250_000


def frame(front: str, up: str) -> np.ndarray:
    """Rows are listener right, up and front in the original mesh coordinates."""

    def axis(name):
        return np.eye(3)["XYZ".index(name[1])] * (1 if name[0] == "+" else -1)

    z, y = axis(front), axis(up)
    return np.stack([np.cross(y, z), y, z])


def labelled_exterior(loaded: LoadedCase):
    case, mesh = loaded.case, loaded.mesh
    if case.mesh.symmetry != "off":
        raise CaseError("Multi-source BEM needs the complete mesh with symmetry off")
    if len(mesh.triangles) > MAX_FACES:
        raise CaseError("Mesh exceeds exterior preview budget")
    if any(not 0 < tag < 2**32 for tag in mesh.names):
        raise CaseError("Native BEM requires positive 32-bit physical tags")
    v, f, tags = mesh.vertices, mesh.triangles, mesh.tags
    xyz = v[f]
    a, b, c = xyz.transpose(1, 0, 2)
    vectors = np.cross(b - a, c - a)
    weights = np.linalg.norm(vectors, axis=1)
    if not np.all(np.isfinite(weights) & (weights > 0)):
        raise CaseError("Zero-area or nonfinite triangle")
    centres = xyz.mean(axis=1)
    edges = np.linalg.norm(xyz - np.roll(xyz, 1, axis=1), axis=2).max(axis=1)
    sizes = {}
    patches = {}
    for tag in np.unique(tags):
        idx = np.flatnonzero(tags == tag)
        name = mesh.surface(tag)
        sizes[name] = float(edges[idx].max())
        if case.boundaries[name] == "rigid":
            continue
        # Surface velocity always follows the local triangle normal. The arrow
        # only illustrates the area-weighted direction on a curved surface.
        direction = vectors[idx].sum(axis=0)
        area = weights[idx].sum()
        if np.linalg.norm(direction) < area * 1e-9:
            direction = vectors[idx[weights[idx].argmax()]]
        patches[int(tag)] = {
            "tag": int(tag),
            "name": name,
            "area_m2": float(area * 0.5e-6),
            "center_mm": np.average(centres[idx], weights=weights[idx], axis=0).tolist(),
            "normal": (direction / np.linalg.norm(direction)).tolist(),
        }

    sources = []
    for name, group in loaded.tags_by_excitation().items():
        parts = [patches[t] for t in group]
        sources.append(
            {
                "id": name,
                "role": "normal",
                "tags": group,
                "patches": parts,
                "area_m2": sum(p["area_m2"] for p in parts),
            }
        )
    obs = case.observation
    axes = frame(obs.front, obs.up)
    return {
        "sha256": case.mesh.sha256,
        "case": case.model_dump(mode="json"),
        "frame": axes.tolist(),
        "depth": 0,
        "cabinet_depth_mm": float(np.ptp(v @ axes[2])),
        "sources": sources,
        "max_edges_mm": sizes,
        "unknowns": len(f),
        "matrix_bytes": 16 * len(f) ** 2,
        "mesh": {"vertices": v.tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": "off"},
    }
