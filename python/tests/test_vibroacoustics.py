"""The horn-cli vibration wrapper and the public vibration job workflow."""

import copy
import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from waveopt_studio import geometry, vibroacoustics
from waveopt_studio.beat.worker import Cancelled
from waveopt_studio.jobs import JobManager
from waveopt_studio.server import create_app
from waveopt_studio.vibroacoustics import materials, run, validate


def design():
    d = geometry.enclosure_presets()[0]
    d["structure"] = {
        "divisions": 8,
        "modes": 32,
        "n_freqs": 16,
        "f_max": 800,
        "braces": [{"axis": "x", "u": 0.45, "v": 0.5}],
    }
    return d


def test_validate_normalises_settings():
    s = validate(design())
    assert s["divisions"] == 8 and s["material"]["young_pa"] == 3e9
    assert s["braces"][0]["width_mm"] == 25
    assert s["field"] is True and s["shelves"] == [] and s["excitations"] == []
    d = design()
    d["structure"]["material"] = {"preset": "baltic_birch"}
    assert validate(d)["material"]["orthotropic"]["e2_pa"] == 5e9


@pytest.mark.parametrize(
    "patch",
    [
        {"divisions": 100},
        {"material": {"loss_factor": 0}},
        {"f_min": 1000, "f_max": 20},
        {"unknown": True},
        {"pressure": "fake"},
        {"braces": [{"u": 2}]},
        {"panels": {"front": {"grain": 45}}},
        {"excitations": [{"panel": "top", "x_mm": 900}]},
        {"shelves": [{"axis": "x"}, {"axis": "z"}]},
    ],
)
def test_invalid_settings(patch):
    d = design()
    d["structure"].update(patch)
    with pytest.raises(ValueError):
        validate(d)


def test_unsupported_geometry_and_intersecting_braces():
    d = design()
    d["cabinet"]["source"] = "upload"
    with pytest.raises(ValueError, match="parametric"):
        validate(d)
    d = design()
    d["structure"]["braces"] = [{"axis": "z", "u": 0.5, "v": 0.7}]
    with pytest.raises(ValueError, match="opening"):
        validate(d)
    d = design()
    d["structure"]["braces"] *= 2
    with pytest.raises(ValueError, match="overlap"):
        validate(d)


def test_materials_catalogue():
    m = {x["id"]: x for x in materials()}
    assert {"mdf", "baltic_birch", "aluminium_6061"} <= m.keys()
    assert m["baltic_birch"]["orthotropic"]["e2_pa"] < m["baltic_birch"]["young_pa"]


@pytest.mark.parametrize("pressure", ["uniform", "coupled"])
def test_response_scales_with_voltage_and_streams_progress(pressure):
    d = design()
    d["structure"]["pressure"] = pressure
    before = copy.deepcopy(d)
    events = []
    result = run(d, lambda kind, **k: events.append(kind))
    assert d == before
    assert "status" in events and events.count("freq") == 32
    d["sim"]["voltage"] *= 2
    twice = run(d, lambda *a, **k: None)
    for key, v in result["variants"].items():
        np.testing.assert_allclose(twice["variants"][key]["panel_velocity_rms_mm_s"], np.array(v["panel_velocity_rms_mm_s"]) * 2, rtol=1e-8)
        assert np.all(np.isfinite(v["peak_displacement_mm"]))
    json.dumps(result, allow_nan=False)


def test_new_structure_features_run():
    d = design()
    d["structure"].update(
        material={"preset": "baltic_birch"},
        panels={"front": {"thickness_mm": 25, "grain": 90}},
        shelves=[{"axis": "z", "position": 0.35}],
        excitations=[{"panel": "front", "x_mm": 0, "y_mm": -45, "radius_mm": 25}, {"panel": "rear", "y_mm": 60, "radius_mm": 50, "kind": "motor", "cavity_source": True}],
        braces=[{"axis": "x", "u": 0.3, "v": 0.8}],
    )
    out = run(d, lambda *a, **k: None)
    braced, unbraced = out["variants"]["braced"], out["variants"]["unbraced"]
    assert braced["thickness_mm"]["front"] == 25 and braced["shelves"][0]["mass_kg"] > 0
    assert len(braced["excitations"]) == 2 and unbraced["shelves"] == []
    assert braced["brace_mass_kg"] > unbraced["brace_mass_kg"]


def wait(job):
    until = time.monotonic() + 20
    while job.state not in ("done", "error", "cancelled"):
        assert time.monotonic() < until
        time.sleep(0.01)


def test_job_api_cache_keys_and_cancellation(tmp_path, monkeypatch):
    manager = JobManager({}, cache_dir=tmp_path)
    d = design()
    j = manager.submit_vibration(d)
    wait(j)
    assert j.state == "done", j.error
    again = manager.submit_vibration(d)
    wait(again)
    assert again.cached
    d["sim"]["voltage"] *= 2
    changed = manager.submit_vibration(d)
    wait(changed)
    assert not changed.cached and changed.key != j.key
    d["structure"]["braces"][0]["u"] += 0.1
    moved = manager.submit_vibration(d)
    wait(moved)
    assert not moved.cached and moved.key != changed.key
    flag = threading.Event()
    flag.set()
    with pytest.raises(Cancelled):
        run(d, lambda *a, **k: None, flag)
    from waveopt_studio import designs

    monkeypatch.setattr(designs, "DESIGNS_DIR", tmp_path / "designs")
    app = create_app(start_solver=False, backends={})
    app.state.manager.cache_dir = tmp_path
    with TestClient(app) as client:
        assert "physics" in client.get("/api/health").json()["features"]
        assert any(m["id"] == "mdf" for m in client.get("/api/materials").json())
        r = client.post("/api/box/vibration", json={"design": d})
        assert r.status_code == 200
        wait(app.state.manager.get(r.json()["id"]))
        bad = client.post("/api/box/vibration", json={"design": {"kind": "waveguide"}})
        assert bad.status_code == 422


def test_cancel_running_job_does_not_cache_partial_results(tmp_path, monkeypatch):
    started = threading.Event()

    def slow_run(design, emit, cancel):
        started.set()
        assert cancel.wait(5), "job cancellation was not delivered"
        raise Cancelled("cancelled")

    monkeypatch.setattr(vibroacoustics, "run", slow_run)
    manager = JobManager({}, cache_dir=tmp_path)
    job = manager.submit_vibration(design())
    assert started.wait(5)
    assert manager.cancel(job.id)
    wait(job)
    assert job.state == "cancelled"
    assert job.events[-1]["type"] == "cancelled"
    assert not manager._cache_path(job.key).exists()


def test_two_driver_two_port_design_runs():
    """Enclosure search M6: the N-driver/N-port lift through horn-cli."""
    d = next(p for p in geometry.enclosure_presets() if p["name"] == "2 × RS180 vented")
    d["structure"] = {"divisions": 8, "modes": 24, "n_freqs": 12, "f_max": 600, "braces": [{"axis": "x", "u": 0.5, "v": 0.5}]}
    assert validate(d)["braces"][0]["axis"] == "x"
    for pressure in ("uniform", "coupled"):
        d["structure"]["pressure"] = pressure
        out = run(d, lambda *a, **k: None)
        assert out["version"] == vibroacoustics.VERSION == 3
        braced = out["variants"]["braced"]
        assert sorted(h["tag"] for h in braced["panels"][0]["holes"]) == [10, 20, 21, 31]
        assert len(braced["basket_force_n"]) == 2
        assert any(w.startswith("2 drivers") for w in braced["warnings"])
        assert any(w.startswith("2 port openings") for w in braced["warnings"])
    d["wiring"] = "series"
    with pytest.raises(ValueError, match="parallel wiring"):
        validate(d)
    d["structure"]["pressure"] = "uniform"
    assert validate(d)["pressure"] == "uniform"
