"""Reference matrix report: deltas against a baseline run."""

import copy

from waveopt_studio import matrix


def _record(label, score=80.0, bw=90.0, solve_s=100.0, sha="abc", tris=1000):
    freqs = [1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
    r = {
        "name": "Horn A",
        "mount": "baffle",
        "throat_mm": 25.4,
        "size_mm": [100, 100, 30],
        "body_sha256": sha,
        "triangles": tris,
        "solve_s": solve_s,
        "score": score,
        "verdict": "Good",
        "subscores": {},
        "freqs": freqs,
        "beamwidth_h": [bw] * 5,
        "beamwidth_v": [bw] * 5,
        "spdi": [8.0] * 5,
        "di_2_10k_db": 8.0,
        "median_bw": [bw, bw],
        "pattern_control_hz": [1000, 1000],
        "lobing_db": 0.5,
        "onaxis_dip_db": 0.0,
    }
    return {
        "format": 1,
        "label": label,
        "created": "2026-10-05T00:00:00+00:00",
        "git": {"commit": "abc1234", "branch": "main", "dirty": False},
        "tier": "quick",
        "backend": "rust",
        "backend_label": "horn-bem",
        "solver": {"sha256": "s1"},
        "results": {"a": r},
        "failed": {},
        "wall_s": 100.0,
    }


def test_report_without_baseline():
    md = matrix.report(_record("run1"))
    assert "Horn A" in md and "90/90" in md and "Change vs baseline" not in md


def test_report_deltas_and_mesh_flag():
    base = _record("base")
    new = _record("new", score=78.5, bw=94.0, solve_s=50.0)
    md = matrix.report(new, base)
    assert "78.5 (-1.5)" in md
    assert "(+4/+4)" in md
    assert "2.00× speed" in md
    assert "⚠" not in md
    moved = copy.deepcopy(new)
    moved["results"]["a"]["triangles"] = 1200
    md = matrix.report(moved, base)
    assert "1200 ⚠" in md and "Mesh changed" in md
