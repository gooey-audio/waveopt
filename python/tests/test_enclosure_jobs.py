"""Enclosure jobs with a fake monopole backend: one solve per radiator,
radiation load, lumped superposition and the radiation-only cache key."""

import copy
import time

import numpy as np
import pytest

from waveopt_studio import geometry
from waveopt_studio.beat.request import RHO, arc_points
from waveopt_studio.jobs import TIERS, JobManager


class MonopoleBackend:
    """Each driven radiator is a point monopole at its centre in free space:
    p = jωρ U e^{−jkr} / (4π r), with the radiation resistance of a small
    pulsating sphere and its mass (Za ≈ ρ k² c/(4π) + jωρ/(4π a))."""

    name = "mono"
    family = "mono"
    label = "Monopole"
    kind = "local"

    def __init__(self):
        self.calls = []

    def status(self):
        return {"name": self.name, "label": self.label, "state": "ready", "message": "", "kind": "local"}

    def start(self, warm_mesh=None):
        pass

    def solve(self, bem, spec, on_result, cancel=None):
        self.calls.append(dict(spec.velocities))
        rads = {r["tag"]: r for r in bem["radiators"]}
        driven = [rads[t] for t in spec.velocities if t in rads]
        area = sum(r["area_m2"] for r in driven)
        centre = np.mean([r["centre_m"] for r in driven], axis=0)
        angles, hp, vp = arc_points(spec.distance_m, spec.step_deg)
        pts = np.vstack([hp, vp, np.asarray(spec.extra_points_m, float).reshape(-1, 3)])
        for f in spec.frequencies_hz:
            w = 2 * np.pi * f
            k = w / 343.0
            r = np.linalg.norm(pts - centre, axis=1)
            p = 1j * w * RHO * area * np.exp(-1j * k * r) / (4 * np.pi * r)
            a_eq = np.sqrt(area / np.pi)
            za = RHO * 343.0 * k * k / (4 * np.pi) + 1j * w * RHO / (4 * np.pi * a_eq)
            force = {t: za * area * rads[t]["area_m2"] for t in rads}  # F = Za U A
            n = len(angles)
            on_result({"freq": f, "h": p[:n], "v": p[n : 2 * n], "extra": p[2 * n :], "z": za * area * area, "force_by_tag": force, "impedance_by_tag": {t: force[t] for t in spec.velocities}, "elapsed_s": 0.0})
        return {"solved": len(spec.frequencies_hz), "elapsed_s": 0.01, "layout": {"angles_deg": angles.tolist(), "n_arc": len(angles)}}


def fake_mesh(design, tier):
    rads = [{"tag": 10, "name": "cone", "role": "cone", "area_m2": design["driver"]["sd"] * 1e-4, "centre_m": [0.0, 0.0, 0.0], "normal": [0, 0, 1], "count": 1}]
    if design["box"]["type"] in ("vented", "passive_radiator"):
        rads.append({"tag": 20, "name": "port", "role": "port", "area_m2": 2e-3, "centre_m": [0.0, -0.1, 0.0], "normal": [0, 0, 1], "count": 1})
    return {"units": "mm", "depth": 0.0, "throat_radius": 60.0, "sizing": {}, "radiators": rads,
            "summary": {"triangles": 10, "symmetry": "x", "max_edge_mm_by_tag": {"3": 20.0, "10": 8.0, "20": 8.0}},
            "mesh": {"symmetry": "x", "vertices": [], "triangles": [], "tags": []}}


def wait(job, timeout=60):
    t0 = time.time()
    while job.state not in ("done", "error", "cancelled"):
        assert time.time() - t0 < timeout
        time.sleep(0.05)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", fake_mesh)
    be = MonopoleBackend()
    return be, JobManager({"mono": be}, cache_dir=tmp_path)


def vented():
    return next(p for p in geometry.enclosure_presets() if p["name"] == "Vented 20 L")


def test_two_solves_and_events(setup):
    be, mgr = setup
    job = mgr.submit(vented(), "lf-quick", "mono")
    wait(job)
    assert job.state == "done", job.error
    n = len(TIERS["lf-quick"]["freqs"])
    freq_events = [e for e in job.events if e["type"] == "freq"]
    assert len(freq_events) == 2 * n
    assert {e["stage"] for e in freq_events} == {"cone", "port"}
    assert be.calls == [{10: 1.0}, {20: 1.0}]
    a = job.analysis
    load = a["load"]
    assert set(load["za"]) == {"cone", "port", "cone_port"} and len(load["frequencies"]) == n
    # A free monopole has no baffle: BEM equals the lumped model in 4π, so
    # the step relative to the 2π lumped curve is −6 dB everywhere.
    step = np.array([s for s in a["lem"]["baffle_step_db"] if s is not None])
    assert np.all(np.abs(step + 6.02) < 0.6), step.min()
    assert abs(a["baffle_step_db"]) < 0.6
    assert a["polar"]["h_db"] and abs(np.array(a["di"]["di"])).max() < 0.5


def test_tier_kind_must_match(setup):
    _, mgr = setup
    with pytest.raises(ValueError):
        mgr.submit(vented(), "quick", "mono")
    with pytest.raises(ValueError):
        mgr.submit(geometry.presets()[0], "lf-quick", "mono")


def test_cache_hit_on_resubmit_and_box_edits(setup):
    be, mgr = setup
    d = vented()
    wait(mgr.submit(d, "lf-quick", "mono"))
    again = mgr.submit(d, "lf-quick", "mono")
    wait(again)
    assert again.cached and len(be.calls) == 2
    # Box tuning does not change the radiation: same cache, new lumped result.
    d2 = copy.deepcopy(d)
    d2["box"]["fb"] = 33.0
    j3 = mgr.submit(d2, "lf-quick", "mono")
    wait(j3)
    assert j3.cached and j3.analysis["lem"]["derived"]["fb"] == pytest.approx(33.0)
    # Moving the driver does.
    d3 = copy.deepcopy(d)
    d3["cabinet"]["driver_y"] += 10
    j4 = mgr.submit(d3, "lf-quick", "mono")
    wait(j4)
    assert not j4.cached and len(be.calls) == 4
