"""Geometry checks for the optional wide-format study."""

import numpy as np
import pytest
import trimesh

pytest.importorskip("ezdxf")
pytest.importorskip("triangle")

from deliver import SPECS, export, tie_export
from shapes import vertical
from workshop import frame_parts, plans


@pytest.mark.parametrize("spec", SPECS)
def test_structural_export(tmp_path, spec):
    is_fan = vertical(spec)
    (export if is_fan else tie_export)(tmp_path, spec)
    folder = tmp_path / spec[0]
    shell = trimesh.load_mesh(folder / "cassette.stl")
    assert shell.is_volume and shell.body_count == 1
    assert shell.bounds[0, 2] >= 4 - 1e-6
    assert np.allclose(shell.bounds[0, 0], -shell.bounds[1, 0])
    if is_fan:
        frame, marks = frame_parts(spec)
        assert all(frame.contains(footprint) for footprint in marks)
        n = len(marks)
        assert len(list(plans(spec))) == n
    else:
        n = spec[3]
        assert len(list(plans((*spec, spec[5] / 2)))) == n
    assert len(list((folder / "parts").glob("Blade*.stl"))) == n
