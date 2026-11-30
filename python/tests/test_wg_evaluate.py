"""`horn-cli wg evaluate` (Rust mesh + solve + score) against the Python pipeline.

The Rust score (`horn_score::waveguide`) is a port of `metrics.analyze` and
`jobs.mesh_resolution`; Python is the oracle. On identical polars (`--raw`)
the two must agree to rounding; end to end through `JobManager` + `RustBem`
the solves differ only by f32 rounding and thread order.
"""

from __future__ import annotations

import json
import subprocess
import time

import numpy as np
import pytest

from waveopt_studio import geometry
from waveopt_studio.config import horn_bem, horn_cli
from waveopt_studio.jobs import TIERS, JobManager, mesh_resolution
from waveopt_studio.rust_bem import RustBem

PRESETS = ["SB26ADC · Rounded square 160", "Round OS", "Rectangle 240×150"]


def evaluate(design: str, tier: str, *extra: str) -> dict:
    p = subprocess.run([horn_cli(), "wg", "evaluate", design, "--tier", tier, *extra], capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def close(a, b, path="", rtol=1e-7, atol=1e-7):
    """Recursive comparison; None (JSON null) matches NaN."""
    if isinstance(a, dict):
        assert set(a) == set(b), f"{path}: keys {sorted(set(a) ^ set(b))}"
        for k in a:
            close(a[k], b[k], f"{path}.{k}", rtol, atol)
    elif isinstance(a, (list, tuple)) and not (a and isinstance(a[0], (int, float)) and not isinstance(a[0], bool)):
        assert len(a) == len(b), f"{path}: length {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            close(x, y, f"{path}[{i}]", rtol, atol)
    elif isinstance(a, (list, tuple)):
        x = np.array([np.nan if v is None else v for v in a], float)
        y = np.array([np.nan if v is None else v for v in b], float)
        np.testing.assert_allclose(x, y, rtol=rtol, atol=atol, equal_nan=True, err_msg=path)
    elif isinstance(a, bool) or isinstance(a, str) or a is None and b is None:
        assert a == b, f"{path}: {a!r} != {b!r}"
    elif a is None or b is None:
        x, y = (np.nan if v is None else v for v in (a, b))
        assert np.isnan(x) and np.isnan(y), f"{path}: {a!r} != {b!r}"
    else:
        np.testing.assert_allclose(float(a), float(b), rtol=rtol, atol=atol, equal_nan=True, err_msg=path)


def python_analysis(out: dict, tier: str) -> dict:
    raw = out["raw"]
    c = lambda m: np.asarray(m, float)[..., 0] + 1j * np.asarray(m, float)[..., 1]  # noqa: E731
    results = [{"freq": f, "h": c(h), "v": c(v), "z": complex(*z)} for f, h, v, z in zip(raw["freqs"], raw["h"], raw["v"], raw["z"])]
    summary = {**out["mesh"]["summary"]}
    res = mesh_resolution(summary, max(TIERS[tier]["freqs"]))
    a = JobManager._analyze(results, np.asarray(raw["angles"]), out["throat_area_m2"], res, TIERS[tier].get("f_top", 16500.0))
    return json.loads(json.dumps(a))  # tuples -> lists, numpy scalars -> floats


@pytest.mark.parametrize("name", PRESETS)
def test_rust_score_matches_python_on_the_same_polars(name):
    out = evaluate(f"preset:{name}", "quick", "--raw")
    py = python_analysis(out, "quick")
    rs = out["analysis"]
    assert rs["score"] == py["score"]
    assert rs["verdict"] == py["verdict"]
    assert rs["notes_good"] == py["notes_good"]
    assert rs["notes_bad"] == py["notes_bad"]
    close(rs, py)


def test_tiers_match_python():
    tiers = {t["name"]: t for t in json.loads(subprocess.run([horn_cli(), "wg", "evaluate", "-", "--tiers"], input="", capture_output=True, text=True, check=True).stdout)}
    for name in ("quick", "full", "lens-quick", "lens-full"):
        np.testing.assert_allclose(tiers[name]["freqs"], TIERS[name]["freqs"], rtol=1e-12)
        assert tiers[name]["mesh"] == TIERS[name]["mesh"]
        assert tiers[name]["f_top"] == TIERS[name].get("f_top", 16500.0)


@pytest.mark.skipif(horn_bem() is None, reason="horn-bem not built")
def test_end_to_end_matches_the_studio_pipeline(tmp_path):
    name = PRESETS[0]
    design = next(p for p in geometry.presets() if p["name"] == name)
    mgr = JobManager({"rust": RustBem()}, cache_dir=tmp_path)
    job = mgr.submit(design, "quick", "rust")
    while job.state not in ("done", "error", "cancelled"):
        time.sleep(0.05)
    assert job.state == "done", job.error
    out = evaluate(f"preset:{name}", "quick")
    a, b = out["analysis"], job.analysis
    assert abs(a["score"] - b["score"]) <= 0.1
    np.testing.assert_allclose(a["median_beamwidth"], b["median_beamwidth"], atol=0.5)
    np.testing.assert_allclose(a["beamwidth_h"], b["beamwidth_h"], atol=1.0)
    np.testing.assert_allclose(a["beamwidth_v"], b["beamwidth_v"], atol=1.0)
    mesh = next(e for e in job.events if e["type"] == "mesh")
    assert out["mesh"]["summary"]["triangles"] == mesh["summary"]["triangles"]
