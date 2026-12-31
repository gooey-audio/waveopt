from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from waveopt_studio import case, exterior, imports
from waveopt_studio.config import horn_bem
from waveopt_studio.labelled_exterior import labelled_exterior
from waveopt_studio.server import create_app

BOX = Path(__file__).parent / "fixtures/msh/tagged_box.waveopt"


def test_open_preview_and_export(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "IMPORT_DIR", tmp_path)
    with TestClient(create_app(start_solver=False, backends={}, cloud=False)) as client:
        program = {"ids": ["hf", "mid"], "drives": {"hf": {"input": [0, 2], "filter": {"500": [0, -1]}}}}
        reply = client.post("/api/multi/drives", json=program).json()
        assert reply["hf"]["input"] == [2, 0] and reply["hf"]["phaseDeg"] == 90
        assert reply["mid"]["muted"]
        assert exterior.Drive.model_validate(reply["hf"]).velocity(500) == pytest.approx(2)
        files = {"model": (BOX.name, BOX.read_bytes()), "mesh": ("box.msh", BOX.with_suffix(".msh").read_bytes())}
        assert client.post("/api/multi/open", files={**files, "mesh": ("bad.msh", b"bad")}).status_code == 422
        ref = client.post("/api/multi/open", files=files).json()["id"]
        url = f"/api/multi/{ref}"
        body = client.post(url + "/analyze").json()
        assert [s["tags"] for s in body["sources"]] == [[2], [10, 11]]
        assert body["depth"] == 0
        assert body["matrix_bytes"] == 16 * 12**2
        assert client.post(url + "/analyze?tier=bogus").status_code == 422
        with ZipFile(BytesIO(client.get(url + "/case").content)) as z:
            z.extractall(tmp_path)
        assert case.load_case(tmp_path / "analysis.waveopt").case == case.load_case(BOX).case


def test_velocity_and_frame():
    assert exterior.Drive(gain=20, delayMs=0.25).velocity(1000) == pytest.approx(-10j)
    assert exterior.Drive(phaseDeg=90, inverted=True).velocity(1000) == pytest.approx(-1j)
    assert exterior.Drive(filter={"500": [0, 1]}, input=(0, 2)).velocity(500) == pytest.approx(-2)
    assert exterior.Drive(muted=True).velocity(500) == 0
    loaded = case.load_case(BOX)
    loaded.case.observation.front = "-X"
    body = labelled_exterior(loaded)
    _, points = exterior.observers([10, 0, 0], body["frame"])
    assert points[0, 0, 180] == pytest.approx([-1.99, 0, 0])
    assert points[0, 0, 270] == pytest.approx([0.01, 0, 2])
    loaded.case.mesh.symmetry = "x"
    with pytest.raises(case.CaseError, match="symmetry"):
        labelled_exterior(loaded)


@pytest.mark.skipif(not horn_bem(), reason="build horn-bem first")
def test_grouped_native_columns_and_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(exterior, "CACHE", tmp_path)
    body = labelled_exterior(case.load_case(BOX))
    fields = exterior.basis(body, [500], verify=True)
    (row,) = fields["rows"]
    assert row["direct_error"] < 1e-5 and row["direct_force_error"] < 1e-5
    force = exterior.decode(row["force_n_per_m_s"])
    assert force.shape == (2, 2) and abs(force[1, 0]) > 0
    areas = [s["area_m2"] for s in body["sources"]]
    np.testing.assert_allclose(exterior.decode(row["za_pa_s_m3"]), force / np.outer(areas, areas))
    monkeypatch.setattr(exterior, "_solve", lambda *args: pytest.fail("unexpected solve"))
    assert exterior.basis(body, [500]) == fields
    _, v, p, f = next(exterior.Mixer(fields).combine({"mid": {"gain": 20, "phaseDeg": 90}}))
    assert v == pytest.approx([0, 10j])
    np.testing.assert_allclose(p, 10j * exterior.decode(row["pressure_pa_per_m_s"])[1])
    np.testing.assert_allclose(f, 10j * force[:, 1])
    with pytest.raises(ValueError, match="excitation IDs"):
        next(exterior.Mixer(fields).combine({"unknown": {}}))
    with pytest.raises(pytest.fail.Exception):
        exterior.basis(body, [500], origin_mm=[5, 0, 0])
    with pytest.raises(ValueError, match="dense matrix"):
        exterior.basis(body, [500], matrix_mb=0)
