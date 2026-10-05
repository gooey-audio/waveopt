import struct

import numpy as np
import pytest

from waveopt_studio import export, geometry


def preset(name_prefix):
    return next(p for p in geometry.presets() if p["name"].startswith(name_prefix))


def test_presets_and_check():
    ps = geometry.presets()
    assert len(ps) >= 6
    rep = geometry.check(ps[0])
    assert rep["symmetry"] in ("xy", "x", "off")


@pytest.mark.parametrize("name", ["Tritonia", "Round", "Six-petal", "Vortex"])
def test_stl_export_is_watertight_with_holes(name):
    d = preset(name)
    data, rep = export.export_stl(d, tier="quick")
    n = struct.unpack("<I", data[80:84])[0]
    assert len(data) == 84 + 50 * n
    assert rep["watertight"]
    # Driver + faceplate holes add one handle each to the throat-bore torus
    # (blind holes don't change genus).
    n_through = sum(1 for _ in range(d["faceplate"]["hole_count"]))
    assert rep["genus"] == 1 + n_through
    assert rep["final_volume_cm3"] < rep["volume_cm3"]


def test_bem_mesh_payload():
    d = preset("Tritonia")
    bem = geometry.bem_mesh(d, "quick")
    assert bem["summary"]["closed"]
    assert bem["mesh"]["symmetry"] == "xy"
    tags = np.asarray(bem["mesh"]["tags"])
    assert (tags == 2).sum() > 0
