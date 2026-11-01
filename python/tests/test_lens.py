"""Acoustic lens designs: tiers, meshing through horn-cli, guards and scoring band."""

import time

import pytest

from waveopt_studio import geometry, metrics
from waveopt_studio.beat.request import tag_name
from waveopt_studio.jobs import JobManager, TIERS

from test_server import FakeBackend


def lens_preset(prefix: str) -> dict:
    return next(p for p in geometry.presets() if p["name"].startswith(prefix))


def wait(job, timeout=60):
    t0 = time.time()
    while job.state not in ("done", "error", "cancelled"):
        assert time.time() - t0 < timeout
        time.sleep(0.05)


def test_lens_tiers_stop_at_their_band_top():
    for name, top in (("lens-quick", 5000.0), ("lens-full", 8000.0)):
        tier = TIERS[name]
        assert tier["kind"] == "waveguide" and tier["mesh"] == name
        assert max(tier["freqs"]) == pytest.approx(top)
        assert tier["f_top"] == top
    assert tag_name(31) == "lens"


def test_lens_presets_mesh_as_half_models_with_lens_plates():
    d = lens_preset("Lens demo")
    assert d["lens"]["enabled"]
    bem = geometry.bem_mesh(d, "lens-quick")
    s = bem["summary"]
    assert s["symmetry"] == "x" and s["closed"]
    assert "31" in s["max_edge_mm_by_tag"]
    assert bem["sizing"]["lens"] == 11.0
    # Presets without a lens keep their quarter models and serialise no lens.
    plain = geometry.presets()[0]
    assert "lens" not in plain
    assert geometry.bem_mesh(plain, "quick")["summary"]["symmetry"] == "xy"


def test_lens_job_scores_against_the_lens_band(tmp_path):
    mgr = JobManager({"fake": FakeBackend()}, cache_dir=tmp_path)
    job = mgr.submit(lens_preset("Lens demo"), "lens-quick", "fake")
    wait(job)
    assert job.state == "done", job.error
    mesh = next(e["summary"] for e in job.events if e["type"] == "mesh")
    assert any(t["name"] == "lens" for t in mesh["resolution"]["tags"])
    notes = " ".join(job.analysis["notes_good"] + job.analysis["notes_bad"])
    assert "1–5 kHz" in notes and "1–16 kHz" not in notes


def test_matrix_limit_rejects_big_lens_meshes(tmp_path, monkeypatch):
    # The demo lens is ~2.1k triangles: a 34 MB matrix, over a 10 MB limit.
    monkeypatch.setenv("WAVEOPT_MAX_MATRIX_GB", "0.01")
    fb = FakeBackend()
    mgr = JobManager({"fake": fb}, cache_dir=tmp_path)
    job = mgr.submit(lens_preset("Lens demo"), "lens-quick", "fake")
    wait(job)
    assert job.state == "error"
    assert "GB matrix" in job.error
    assert fb.calls == 0


def test_analyze_defaults_are_unchanged():
    # The default band keeps waveguide scores (and the browser parity fixture) as they were.
    import inspect

    assert inspect.signature(metrics.analyze).parameters["f_top"].default == metrics.F_TOP
