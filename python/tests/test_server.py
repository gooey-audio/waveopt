"""Server + job pipeline tests with a fake solver backend (fast, no Julia)."""

import io
import json
import re
import struct
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from waveopt_studio import geometry
from waveopt_studio.jobs import JobManager, MESH_VERSION, METRICS_VERSION, TIERS, mesh_resolution, progressive_order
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


def test_mesh_resolution_calculations():
    summary = {"max_edge_mm_by_tag": {"1": 10.0, "2": 2.0, "3": 50.0}}
    report = mesh_resolution(summary, 16000.0)
    horn, source, enclosure = report["tags"]
    assert horn["elements_per_wavelength"] == pytest.approx(343 / (16000 * 0.01))
    assert horn["kh"] == pytest.approx(2 * np.pi * 16000 * 0.01 / 343)
    assert enclosure["guideline_frequency_hz"] == pytest.approx(343 / (6 * 0.05))
    assert not source["underresolved"]
    assert report["underresolved"]
    assert "horn, enclosure" in report["warning"]
    assert "not a validated accuracy ceiling" in report["warning"]
    boundary = mesh_resolution(summary, enclosure["guideline_frequency_hz"])
    assert not boundary["underresolved"] and boundary["warning"] is None


def test_resolution_survives_disk_cache_and_report(tmp_path, monkeypatch):
    # The pipeline test needs no external mesher or solver binary.
    monkeypatch.setattr(geometry, "bem_mesh", lambda *args, **kw: {
        "summary": {"triangles": 3, "symmetry": "xy", "max_edge_mm_by_tag": {"1": 10.0, "2": 2.0, "3": 50.0}},
        "mesh": {"symmetry": "xy"}, "sizing": {}, "throat_radius": 12.7,
    })
    fb = FakeBackend()
    mgr = JobManager({"fake": fb}, cache_dir=tmp_path)
    job = mgr.submit({}, "quick", "fake")
    wait(job)
    assert job.state == "done", job.error
    mesh = next(e["summary"] for e in job.events if e["type"] == "mesh")
    resolution = mesh["resolution"]
    assert resolution["max_frequency_hz"] == max(TIERS["quick"]["freqs"])
    assert job.analysis["mesh_resolution"] == resolution
    assert resolution["warning"] in job.analysis["notes_bad"]
    assert sorted(r["freq"] for r in job.results) == TIERS["quick"]["freqs"]
    # A new manager must replay the warning from disk, without meshing again.
    monkeypatch.setattr(geometry, "bem_mesh", lambda *args, **kw: pytest.fail("cached job remeshed"))
    again = JobManager({"fake": fb}, cache_dir=tmp_path).submit({}, "quick", "fake")
    assert again.cached and fb.calls == 1
    assert again.analysis["mesh_resolution"] == resolution
    assert resolution["warning"] in again.analysis["notes_bad"]
    assert next(e["summary"] for e in again.events if e["type"] == "mesh") == mesh
    # The previous mesher's cache key cannot be reused after the symmetry fix.
    old_key = geometry.design_hash({}, "quick", "fake", METRICS_VERSION, MESH_VERSION - 1, TIERS["quick"])
    assert job.key != old_key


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


def test_mesh_scale_refines_and_keys_cache(tmp_path):
    fb = FakeBackend()
    mgr = JobManager({"fake": fb}, cache_dir=tmp_path)
    base = mgr.submit(preset(), "quick", "fake")
    wait(base)
    fine = mgr.submit(preset(), "quick", "fake", mesh_scale=0.7)
    wait(fine)
    assert fine.state == "done" and not fine.cached and fb.calls == 2
    assert fine.key != base.key and fine.summary()["mesh_scale"] == 0.7
    mesh = {e["type"]: e for e in base.events}["mesh"], {e["type"]: e for e in fine.events}["mesh"]
    assert mesh[1]["sizing"]["mouth"] == pytest.approx(0.7 * mesh[0]["sizing"]["mouth"])
    assert mesh[1]["summary"]["triangles"] > 1.5 * mesh[0]["summary"]["triangles"]
    for bad in (0.05, 1.5):
        with pytest.raises(ValueError):
            mgr.submit(preset(), "quick", "fake", mesh_scale=bad)
    with pytest.raises(ValueError, match="parametric waveguides"):
        geometry.check_mesh_scale({"reference": "x"}, 0.8)


def test_polar_origin_moves_the_arcs_and_keys_the_cache(tmp_path):
    class Spy(FakeBackend):
        depths: list = []

        def solve(self, bem, spec, on_result, cancel=None):
            self.depths.append(bem["depth"])
            return super().solve(bem, spec, on_result, cancel)

    mgr = JobManager({"fake": Spy()}, cache_dir=tmp_path)
    mouth = mgr.submit(preset(), "blab", "fake")
    wait(mouth)
    throat = mgr.submit(preset(), "blab", "fake", polar_origin="throat")
    wait(throat)
    assert mouth.state == throat.state == "done"
    assert Spy.depths == [preset()["depth"], 0.0]
    assert throat.key != mouth.key and throat.summary()["polar_origin"] == "throat"
    # Complex pressure reaches the client, live and from the cache.
    cached = mgr.submit(preset(), "blab", "fake", polar_origin="throat")
    assert cached.cached
    for job in (throat, cached):
        rows = [e for e in job.events if e["type"] == "freq"]
        assert len(rows) == 41 and all(np.shape(e["p_h"]) == np.shape(e["p_v"]) == (73, 2) for e in rows)
    with pytest.raises(ValueError, match="polar_origin"):
        mgr.submit(preset(), "blab", "fake", polar_origin="rear")


def test_mesh_scale_rejects_matrices_over_the_memory_limit(tmp_path, monkeypatch):
    fb = FakeBackend()
    mgr = JobManager({"fake": fb}, cache_dir=tmp_path)
    monkeypatch.setenv("WAVEOPT_MAX_MATRIX_GB", "1e-6")  # 1 kB: any real mesh is over
    job = mgr.submit(preset(), "quick", "fake", mesh_scale=0.5)
    wait(job)
    assert job.state == "error" and fb.calls == 0
    assert "triangles needs a" in job.error and "WAVEOPT_MAX_MATRIX_GB" in job.error
    monkeypatch.delenv("WAVEOPT_MAX_MATRIX_GB")
    assert geometry.max_matrix_bytes() > 1e9
    assert geometry.matrix_too_large(1000) is None


def test_server_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr("waveopt_studio.designs.DESIGNS_DIR", tmp_path / "designs")
    monkeypatch.delenv("WAVEOPT_BLOB_TOKEN", raising=False)
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)
    app = create_app(start_solver=False, backends={"fake": FakeBackend()}, cloud=False)
    with TestClient(app) as c:
        health = c.get("/api/health").json()
        assert health["ok"] and not health["hosted"] and "solve" in health["features"]
        assert len(c.get("/api/presets").json()) >= 6
        d = preset()
        assert c.post("/api/check", json=d).json()["symmetry"] == "xy"
        r = c.post("/api/export/stl", json=d)
        assert r.status_code == 200 and r.headers["content-type"] == "model/stl"
        assert len(r.content) > 10000
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", d["name"]).strip("-")
        for n, names in ((2, ["half-R", "half-L"]), (4, [f"quarter-{i}" for i in range(1, 5)])):
            r = c.post(f"/api/export/stl?split={n}", json=d)
            assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                assert sorted(zf.namelist()) == sorted(f"{stem}-{p}.stl" for p in names)
                for info in zf.infolist():
                    stl = zf.read(info)
                    assert len(stl) == 84 + 50 * struct.unpack("<I", stl[80:84])[0] and len(stl) > 10000
            rep = json.loads(r.headers["x-print-report"])
            assert rep["split"] == n and set(rep["parts"]) == set(names) and rep["pins"]["count"] > 0
        assert c.post("/api/export/stl?split=3", json=d).status_code == 422
        r = c.post("/api/export/stl?split=mould", json=d)
        assert r.status_code == 200 and r.headers["content-disposition"] == f'attachment; filename="{stem}-tpu-mould.zip"'
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            assert sorted(zf.namelist()) == sorted([f"{stem}-mould-{p}.stl" for p in ("core", "half-R", "half-L")] + [f"{stem}-mould-README.txt"])
        assert set(json.loads(r.headers["x-print-report"])["parts"]) == {"core", "half-R", "half-L"}
        quads = [f"core-{i}" for i in range(1, 5)] + [f"quad-{i}" for i in range(1, 5)]
        r = c.post("/api/export/stl?split=mould4", json=d)
        assert r.status_code == 200 and r.headers["content-disposition"] == f'attachment; filename="{stem}-tpu-mould-quadrants.zip"'
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            assert sorted(zf.namelist()) == sorted([f"{stem}-mould-{p}.stl" for p in quads] + [f"{stem}-mould-README.txt"])
        rep = json.loads(r.headers["x-print-report"])
        assert rep["split"] == 4 and set(rep["parts"]) == set(quads)
        assert c.post("/api/export/stl?split=mould8", json=d).status_code == 422
        # The fine print tier: same files, far more triangles, tier in the report.
        preview = json.loads(c.post("/api/export/stl", json=d).headers["x-print-report"])
        assert preview["tier"] == "preview"
        r = c.post("/api/export/stl?tier=print", json=d)
        assert r.status_code == 200 and r.headers["content-type"] == "model/stl"
        rep = json.loads(r.headers["x-print-report"])
        assert rep["tier"] == "print" and rep["triangles"] > 5 * preview["triangles"]
        assert len(r.content) == 84 + 50 * rep["triangles"]
        r = c.post("/api/export/stl?split=2&tier=print", json=d)
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
        rep = json.loads(r.headers["x-print-report"])
        assert rep["tier"] == "print" and all(p["triangles"] > 2 * preview["triangles"] for p in rep["parts"].values())
        r = c.post("/api/export/stl?split=mould&tier=print", json=d)
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
        assert json.loads(r.headers["x-print-report"])["tier"] == "print"
        assert c.post("/api/export/stl?tier=bogus", json=d).status_code == 422
        job = c.post("/api/jobs", json={"design": d, "tier": "quick", "backend": "fake"}).json()
        events = []
        with c.stream("GET", f"/api/jobs/{job['id']}/events") as s:
            for line in s.iter_lines():
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    events.append(ev["type"])
                    if ev["type"] in ("done", "error"):
                        break
        assert events[-1] == "done" and "analysis" in events
        assert c.put("/api/designs/test one", json=d).json()["ok"]
        assert c.get("/api/designs").json()[0]["name"] == "test one"
        assert c.delete("/api/designs/test one").json()["ok"]
        assert c.get("/api/designs").json() == []
        assert c.put("/api/designs/%21%21", json=d).status_code == 400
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


def _local_references(tmp_path, monkeypatch):
    """A tiny conical horn in the reference standard format, as a local catalog."""
    import json

    import manifold3d as m3d
    import trimesh

    from waveopt_studio import imports, references

    body = m3d.Manifold.cylinder(60.0, 60.0, 60.0, 64) - m3d.Manifold.cylinder(60.2, 12.7, 50.0, 64).translate((0.0, 0.0, -0.1))
    m = body.to_mesh()
    ref_dir = tmp_path / "refs"
    (ref_dir / "cone").mkdir(parents=True)
    trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts)).export(ref_dir / "cone" / "body.stl")
    entry = {"id": "cone", "name": "Cone", "file": "cone/body.stl", "throat_radius": 12.7, "symmetry": "xy", "plug": {"radius": 40.0, "length": 30.0}}
    baffle = {**entry, "id": "cone-baffle", "name": "Cone (baffle)", "mount": {"mode": "baffle", "width": 260.0, "height": 320.0, "depth": 240.0, "edge_radius": 12.0}}
    (ref_dir / "manifest.json").write_text(json.dumps({"references": [entry, baffle]}))
    monkeypatch.setattr(references, "REF_DIR", ref_dir)
    monkeypatch.setattr(references, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(references, "_catalog", None)  # restored on teardown
    monkeypatch.setattr(imports, "IMPORT_DIR", tmp_path / "imports")
    return references


@pytest.mark.parametrize("ref_id", ["cone", "cone-baffle"])
def test_reference_local_catalog(tmp_path, monkeypatch, ref_id):
    """Reference bodies in the standard format mesh, solve and are listed,
    free-standing and flush in a baffle box."""
    references = _local_references(tmp_path, monkeypatch)
    assert [r["id"] for r in references.list_references()] == ["cone", "cone-baffle"]
    b = geometry.bem_mesh({"reference": ref_id, "name": "Cone"}, "quick")
    assert b["mesh"]["symmetry"] == "xy" and b["summary"]["source_triangles"] > 0
    v = np.asarray(b["mesh"]["vertices"])
    assert v[:, 0].min() >= 0 and v[:, 1].min() >= 0
    assert abs(b["depth"] - 60.0) < 0.5
    if ref_id == "cone-baffle":
        assert v[:, 0].max() > 125 and v[:, 1].max() > 155  # the box
    assert len(references.preview_mesh(ref_id)["indices"]) > 0
    mgr = JobManager({"fake": FakeBackend()}, cache_dir=tmp_path)
    job = mgr.submit({"reference": ref_id, "name": "Cone"}, "quick", "fake")
    wait(job)
    assert job.state == "done", job.error


def test_reference_blob_catalog():
    """The private blob catalog loads and its first body meshes (needs WAVEOPT_BLOB_TOKEN)."""
    from waveopt_studio import blob, references

    if not blob.token() or references._local_manifest().exists():
        pytest.skip("WAVEOPT_BLOB_TOKEN not set")
    references.catalog(refresh=True)
    refs = references.list_references()
    assert refs, "blob catalog is empty"
    b = references.bem_mesh(refs[0]["id"], "quick")
    assert b["summary"]["source_triangles"] > 0
