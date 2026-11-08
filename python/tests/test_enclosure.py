"""Enclosure designs through horn-cli (`box ...`) and the server."""

import pytest
from fastapi.testclient import TestClient

from waveopt_studio import geometry
from waveopt_studio.server import create_app


def vented():
    return next(p for p in geometry.enclosure_presets() if p["name"] == "Vented 20 L")


def test_presets_and_drivers():
    presets = geometry.enclosure_presets()
    assert {p["name"] for p in presets} >= {"Closed 10 L", "Vented 20 L", "PR sub", "Infinite baffle"}
    assert all(p["kind"] == "enclosure" for p in presets)
    d = geometry.drivers()
    assert len(d["drivers"]) >= 4 and all(x["source"] for x in d["drivers"])
    assert d["radiators"]


def test_solve_round_trip():
    d = vented()
    r = geometry.lem_solve(d)
    assert len(r["spl"]) == d["sim"]["n"]
    assert r["derived"]["fb"] == pytest.approx(40.0)
    assert r["derived"]["port_length"] > 0
    assert abs(r["derived"]["spl_passband_db"] - r["derived"]["sensitivity_db"]) < 0.5
    # Same design with the port length given instead of Fb tunes to 40 Hz.
    d2 = {**d, "box": {**d["box"], "fb": None, "port": {**d["box"]["port"], "length": r["derived"]["port_length"]}}}
    assert geometry.lem_solve(d2)["derived"]["fb"] == pytest.approx(40.0, rel=1e-6)
    assert geometry.enclosure_check(d) == []


def test_invalid_design_reports_errors():
    d = vented()
    d["drivers"][0]["driver"]["re"] = -1
    assert any("driver.re" in e for e in geometry.enclosure_check(d))
    with pytest.raises(geometry.GeometryError):
        geometry.lem_solve(d)
    # A design saved before driver slots: the legacy `driver` is slot 0.
    legacy = vented()
    del legacy["drivers"], legacy["wiring"]
    legacy["driver"]["re"] = -1
    assert any("driver.re" in e for e in geometry.enclosure_check(legacy))


def test_every_preset_checks_clean_and_sync_round_trips():
    for p in geometry.enclosure_presets():
        assert geometry.enclosure_check(p) == [], p["name"]
        assert geometry.enclosure_sync(p) == p, p["name"]
        # Without the slot keys (an old save) sync restores them unchanged.
        legacy = {k: v for k, v in p.items() if k not in ("drivers", "wiring")}
        assert geometry.enclosure_sync(legacy) == p, p["name"]


def test_sync_clamps_every_slot_and_mirrors_slot_0():
    d = vented()
    d["structure"] = {"divisions": 8}
    d["cabinet"]["height"] = 520.0
    d["cabinet"]["port_y"] = -200.0
    second = {**d["drivers"][0], "y": -45.0}
    d["drivers"] = [{**d["drivers"][0], "x": 400.0, "y": 100.0}, {**second, "y": -900.0}]
    s = geometry.enclosure_sync(d)
    assert s["structure"] == {"divisions": 8}
    assert len(s["drivers"]) == 2 and s["wiring"] == "parallel"
    r = (s["drivers"][0]["driver"]["sd"] * 100 / 3.141592653589793) ** 0.5
    hx, hy = 0.5 * 220 - 18, 0.5 * 520 - 18
    assert s["drivers"][0]["x"] == pytest.approx(hx - r)
    assert s["drivers"][1]["y"] == pytest.approx(-(hy - r))
    assert (s["cabinet"]["driver_x"], s["cabinet"]["driver_y"]) == (s["drivers"][0]["x"], s["drivers"][0]["y"])
    assert s["driver"] == s["drivers"][0]["driver"]
    # Two slots validate, but the lumped model solves one driver until M2.
    s["box"]["port"]["position"] = "rear"
    assert geometry.enclosure_check(s) == []
    with pytest.raises(geometry.GeometryError, match="supports one driver"):
        geometry.lem_solve(s)
    s["drivers"][1]["y"] = s["drivers"][0]["y"] - 10
    assert any("overlap" in e for e in geometry.enclosure_check(s))


def test_server_box_endpoints():
    app = create_app(start_solver=False, backends={}, cloud=False)
    with TestClient(app) as c:
        presets = c.get("/api/presets?kind=enclosure").json()
        assert presets[0]["kind"] == "enclosure"
        assert c.get("/api/presets?kind=bogus").status_code == 400
        assert c.get("/api/drivers").json()["drivers"]
        r = c.post("/api/box/solve", json={"design": vented()}).json()
        assert r["derived"]["fb"] == pytest.approx(40.0)
        assert c.post("/api/box/solve", json={"design": geometry.presets()[0]}).status_code == 400
        # Waveguide-only endpoints refuse enclosures.
        assert c.post("/api/check", json=vented()).status_code == 400
        assert c.post("/api/export/stl", json=vented()).status_code == 400
        assert c.post("/api/export/report", json=vented()).status_code == 400
        tiers = c.get("/api/tiers").json()
        assert tiers["lf-quick"]["kind"] == "enclosure" and tiers["quick"]["kind"] == "waveguide"
