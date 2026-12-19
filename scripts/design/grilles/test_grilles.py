"""Checks for the optional study environment. No Julia, WASM or GPU needed."""

import numpy as np
import pytest

pytest.importorskip("triangle")

from model import Grille, assembly, outline, solid
from study import FINAL, candidates


def test_search():
    grid = set(candidates())
    assert len(grid) == 117
    assert set(FINAL) <= grid


@pytest.mark.parametrize("g", FINAL)
def test_solid_matches_boundary(g):
    m = solid(g)
    q = assembly(g)["mesh"]
    t = np.array(q["triangles"])[np.array(q["tags"]) == 31]
    assert q["symmetry"] == "xy"
    assert m.is_volume and m.body_count == 1
    assert np.allclose(
        np.array(q["vertices"])[t], m.triangles[: len(t)] + [0, 0, g.gap]
    )
    assert len(m.faces) == 4 * len(t)
    assert np.allclose(m.volume, 4 * outline(g).area * g.depth, rtol=1e-4)


def test_matched_source():
    b = assembly()["mesh"]
    faces = np.array(b["triangles"])[np.array(b["tags"]) == 2]
    a, y, z = np.array(b["vertices"])[faces].transpose(1, 0, 2)
    normals = np.cross(y - a, z - a)
    assert np.all(normals[:, 2] > 0)
    assert 2 * normals[:, 2].sum() == pytest.approx(np.pi * 30**2, rel=0.002)
    for g in FINAL:
        mesh = assembly(g)["mesh"]
        for k in ["vertices", "triangles", "tags"]:
            assert mesh[k][: len(b[k])] == b[k]


def test_bad_input():
    with pytest.raises(ValueError):
        assembly(Grille("Willow", 30, 2, 3, 0))
