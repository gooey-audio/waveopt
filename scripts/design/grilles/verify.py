"""Export simulated solids and check a fresh STL read against the solver mesh."""

import sys
from pathlib import Path

import numpy as np
import trimesh
from model import assembly, outline, oval, solid
from study import FINAL


def export(root):
    root.mkdir(parents=True, exist_ok=True)
    for g in FINAL:
        path = root / f"{g.family}.stl"
        m = solid(g, 6)
        m.export(path)
        check = trimesh.load_mesh(path)
        assert check.is_volume and check.body_count == 1
        assert np.isclose(m.volume, check.volume, rtol=1e-5)
        assert check.nondegenerate_faces(height=1e-6).all()
        mesh = assembly(g, 6)["mesh"]
        t = np.array(mesh["triangles"])[np.array(mesh["tags"]) == 31]
        vertices = np.array(mesh["vertices"])[t]
        vertices[:, :, 2] -= g.gap
        assert np.allclose(vertices, check.triangles[: len(t)], atol=1e-5)
        assert len(check.faces) == len(t) * 4
        disk = oval(0, 0, 30, 30, 16)
        print(
            g.family,
            check.bounds,
            len(check.faces),
            check.volume,
            "piston open %",
            100 * (1 - 4 * (outline(g) & disk).area / disk.area),
            flush=True,
        )


if __name__ == "__main__":
    export(Path(sys.argv[1]) / "stl")
