"""Server + job pipeline tests with a fake solver backend (fast, no Julia)."""

import time

import numpy as np
from fastapi.testclient import TestClient

from waveopt_studio import geometry
from waveopt_studio.jobs import JobManager, progressive_order
from waveopt_studio.server import create_app


class FakeBackend:
    """Analytic stand-in: a ~90° Gaussian beam narrowing slightly with frequency."""

    name = "fake"
    family = "fake"
    label = "Fake"
    kind = "local"

    def __init__(self):
        self.calls = 0

    def status(self):
        return {"name": self.name, "label": self.label, "state": "ready", "message": "", "kind": "local"}

    def start(self, warm_mesh=None):
        pass

    def solve(self, bem, spec, on_result, cancel=None):
        self.calls += 1
        ang = np.arange(-180.0, 180.0 + 0.5 * spec.step_deg, spec.step_deg)
        for f in spec.frequencies_hz:
            if cancel is not None and cancel.is_set():
                break
            bw = 100.0 * (1000.0 / f) ** 0.05
            s = (bw / 2) / np.sqrt(2 * 6 / (20 * np.log10(np.e)))
            p = np.exp(-(ang**2) / (2 * s * s)) + 1e-3
            on_result({"freq": f, "h": p.astype(complex), "v": p.astype(complex) * 0.9, "z": complex(1e-3, 2e-4), "elapsed_s": 0.0})
        return {"solved": len(spec.frequencies_hz), "elapsed_s": 0.01, "layout": {"angles_deg": ang.tolist(), "n_arc": len(ang)}}


def preset():
    return geometry.presets()[0]


def wait(job, timeout=30):
    t0 = time.time()
    while job.state not in ("done", "error", "cancelled"):
        assert time.time() - t0 < timeout
        time.sleep(0.05)


def test_progressive_order_is_a_permutation():
    for n in (1, 2, 5, 16, 32):
        o = progressive_order(n)
        assert sorted(o) == list(range(n))
        if n > 2:
            assert o[:2] == [0, n - 1]


def test_job_runs_and_caches(tmp_path):
    fb = FakeBackend()
    mgr = JobManager({"fake": fb}, cache_dir=tmp_path)
    job = mgr.submit(preset(), "quick", "fake")
    wait(job)
    assert job.state == "done", job.error
    assert job.analysis["score"] > 50
    kinds = [e["type"] for e in job.events]
    assert kinds.count("freq") == 16 and kinds[-1] == "done"
    again = mgr.submit(preset(), "quick", "fake")
    wait(again)
    assert again.cached and fb.calls == 1
    assert again.analysis["score"] == job.analysis["score"]


def test_server_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr("waveopt_studio.server.DESIGNS_DIR", tmp_path / "designs")
    app = create_app(start_solver=False, backends={"fake": FakeBackend()}, cloud=False)
    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"]
        assert len(c.get("/api/presets").json()) >= 6
        d = preset()
        assert c.post("/api/check", json=d).json()["symmetry"] == "xy"
        r = c.post("/api/export/stl", json=d)
        assert r.status_code == 200 and r.headers["content-type"] == "model/stl"
        assert len(r.content) > 10000
        job = c.post("/api/jobs", json={"design": d, "tier": "quick", "backend": "fake"}).json()
        events = []
        with c.stream("GET", f"/api/jobs/{job['id']}/events") as s:
            for line in s.iter_lines():
                if line.startswith("data: "):
                    import json

                    ev = json.loads(line[6:])
                    events.append(ev["type"])
                    if ev["type"] in ("done", "error"):
                        break
        assert events[-1] == "done" and "analysis" in events
        assert c.put("/api/designs/test one", json=d).json()["ok"]
        assert c.get("/api/designs").json()[0]["name"] == "test one"
        bad = dict(d, depth=-1)
        assert c.post("/api/export/stl", json=bad).status_code == 422


def test_explore_finds_candidates(tmp_path):
    from waveopt_studio.explore import Explorer, knobs_for

    mgr = JobManager({"fake": FakeBackend()}, cache_dir=tmp_path)
    ex = Explorer(mgr).start(preset(), "fake", rounds=1)
    t0 = time.time()
    while ex.state == "running":
        assert time.time() - t0 < 60
        time.sleep(0.05)
    assert ex.state == "done", ex.message
    assert ex.base_score is not None
    assert ex.evaluated == ex.budget == 1 + 2 * len(knobs_for(preset())) + 4


def test_reference_es800(tmp_path):
    """Builds the ES-800 reference body when its STL is present locally."""
    import pytest

    from waveopt_studio import references

    if not references.REFERENCES["es800"].available():
        pytest.skip("ES-800.STL not present in references/")
    b = geometry.bem_mesh({"reference": "es800", "name": "ES-800"}, "quick")
    assert b["mesh"]["symmetry"] == "xy" and b["summary"]["source_triangles"] > 0
    v = np.asarray(b["mesh"]["vertices"])
    assert v[:, 0].min() >= 0 and v[:, 1].min() >= 0
    mgr = JobManager({"fake": FakeBackend()}, cache_dir=tmp_path)
    job = mgr.submit({"reference": "es800", "name": "ES-800"}, "quick", "fake")
    wait(job)
    assert job.state == "done", job.error
