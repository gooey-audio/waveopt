"""Experimental CAD builds (docs/cad.md): the /api/cad/build route and health capabilities.

The switch and error paths run everywhere; the real builds need gooey-3d with its CAD worker
on PATH (or WAVEOPT_GOOEY_3D) and are skipped without it."""

import base64

import pytest
from fastapi.testclient import TestClient

from waveopt_studio import cad
from waveopt_studio.server import create_app

needs_engine = pytest.mark.skipif(not cad.status()[0], reason="gooey-3d with the CAD worker is not installed")


@pytest.fixture
def client():
    with TestClient(create_app(start_solver=False, cloud=False)) as c:
        yield c


def test_switched_off(monkeypatch, client):
    monkeypatch.setenv("WAVEOPT_CAD", "0")
    health = client.get("/api/health").json()
    assert "cad" not in health["features"] and "WAVEOPT_CAD=0" in health["notes"]["cad"]
    assert client.post("/api/cad/build", json={"template": "waveopt-round"}).status_code == 503


def test_missing_engine_is_reported(monkeypatch, client):
    monkeypatch.setenv("WAVEOPT_GOOEY_3D", "/nonexistent/gooey-3d")
    monkeypatch.setattr(cad, "_version", None)
    health = client.get("/api/health").json()
    assert "cad" not in health["features"] and "not installed" in health["notes"]["cad"]
    monkeypatch.setattr(cad, "_version", None)  # re-probe for the next test


@needs_engine
def test_bad_requests(client):
    assert client.post("/api/cad/build", json={"template": "../etc/passwd"}).status_code == 400
    assert client.post("/api/cad/build", json={"template": "waveopt-round", "params": [1]}).status_code == 400


@needs_engine
def test_template_build_and_failure(client):
    health = client.get("/api/health").json()
    assert {"cad", "cad-custom"} <= set(health["features"]) and health["cad_engine"]

    r = client.post("/api/cad/build", json={"template": "waveopt-round", "params": {"depth": 50}, "step": True, "revision": 3}).json()
    assert r["ok"], r.get("error")
    assert r["revision"] == 3 and r["adapter"] == "local" and r["params"] == {"depth": 50}
    assert r["report"]["pieces"] == 1 and r["report"]["brep_faces"] == 16
    assert abs(r["report"]["size_mm"][2] - 58.0) < 0.01
    assert base64.b64decode(r["step_b64"]).startswith(b"ISO-10303-21")
    assert len(base64.b64decode(r["stl_b64"])) > 84

    src = cad.template_source("waveopt-round").replace("  return body;\n}", "  throw new Error('deliberate');\n}")
    bad = client.post("/api/cad/build", json={"source": src}).json()
    assert not bad["ok"] and "deliberate" in bad["error"]["message"] and "/tmp" not in bad["error"]["message"]
