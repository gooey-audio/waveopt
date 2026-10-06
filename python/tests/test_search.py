import json
import random

import pytest

from waveopt_studio import geometry, search
from waveopt_studio.search import INCH, Operators, Search, SearchConfig, decode, distance, encode, family, screen


@pytest.fixture
def ops():
    return Operators(SearchConfig(), random.Random(0))


def test_random_genomes_respect_bounds_and_cabinet(ops):
    cfg = ops.cfg
    for g in [ops.random() for _ in range(200)] + ops.lhs(50):
        for name, d in ops.dims.items():
            assert d.lo <= g[name] <= d.hi, name
        assert g["width"] >= cfg.min_aspect * g["height"] - 1
        d = decode(g)
        assert d["rim"]["shape"] == "rectangle"
        assert d["rim"]["width"] + 2 * search.MARGIN <= 12 * INCH + 0.5
        assert d["rim"]["height"] + 2 * search.MARGIN <= 10 * INCH + 0.5
        assert d["throat"] == {"diameter": 25.4, "angle_deg": 0.0}


def test_mutation_and_perturbation_stay_valid(ops):
    g = ops.random()
    for _ in range(200):
        g = ops.mutate(g, 0.2, structural=0.3)
        assert g["width"] >= ops.cfg.min_aspect * g["height"] - 1
        p = ops.perturb(g)
        assert all(p[k] == g[k] for k in g if k.endswith(("_on", "_peaks", "_harm")))
        assert all(p[k] == g[k] for k in g if k.endswith("_phase"))


def test_fit_baffle_matches_presets():
    for p in geometry.presets():
        if p["rim"]["shape"] != "rectangle" or p["mount"]["mode"] != "baffle":
            continue
        d = json.loads(json.dumps(p))
        search.fit_baffle(d)
        for k in ("baffle_width", "baffle_height", "box_depth"):
            assert d["mount"][k] == pytest.approx(p["mount"][k]), (p["name"], k)


def test_encode_decode_round_trip(ops):
    for p in geometry.presets():
        g = encode(p, ops.dims, ops.cfg)
        assert encode(decode(g), ops.dims, ops.cfg) == g


def test_screen_rejects_oversize_plate(ops):
    g = ops.random()
    d = decode(g)
    d["rim"]["width"] = 290  # plate 318 mm > 12"
    search.fit_baffle(d)
    ok, why, _ = screen(d, ops.cfg)
    assert not ok and why == "plate"


def test_distance_and_family(ops):
    g = ops.random()
    assert distance(g, g, ops.dims) == 0
    h = dict(g, fl_on=1 - g["fl_on"])
    assert family(h) != family(g)
    assert distance(g, h, ops.dims) >= 0.25


class FakeEvaluator:
    """Scores designs with a smooth function of the genome (no solver)."""

    slots = {"a": "fake", "b": "fake"}
    backends = {"fake": object()}

    def run(self, task, slot):
        g = task.genome
        score = 70 + 12 * (1 - abs(g["term_s"] - 0.5)) - 4 * abs(g["os_k"] - 0.6) + (2 if task.tier == "full" else 0)
        return {"slot": slot, "score": round(score, 1), "sub": {}, "wall_s": 0.0, "triangles": 100,
                "detail": {"freqs": [1000], "beamwidth_h": [90], "beamwidth_v": [80]} if task.tier == "full" else None}


def test_search_loop_accepts_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_DIR", tmp_path)
    cfg = SearchConfig(n_seed=30, want=3, min_hours=0, stall_minutes=0, min_distance=0.05)
    s = Search("t", FakeEvaluator(), cfg, max_evals=400, progress=lambda *_: None)
    reason = s.run()
    assert s.accepted, reason
    sel = s.selection()
    assert 1 <= len(sel) <= 3
    for gid in sel:
        v = s.accepted[gid]
        assert v["full"] >= cfg.target and v["ok"]
    n = len(s.records)
    # resume rebuilds bookkeeping from evals.jsonl
    r = Search("t", FakeEvaluator(), cfg, max_evals=n, progress=lambda *_: None)
    r.load()
    assert len(r.records) == n
    assert set(r.accepted) == set(s.accepted)


def test_gallery_render_generic_items(tmp_path):
    import numpy as np

    from waveopt_studio.gallery import display_mesh, render

    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    f = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]])
    item = {"name": "x", "score": 81.0, "verdict": "Excellent", "freqs": [1000, 2000], "beamwidth_h": [90, 80], "beamwidth_v": [70, 60],
            "median_bw": [85, 65], "subtitle": "s", "stats": "t", "subscores": [["Pattern control", 0.9, 25]], "params": [["Rim", "r"]],
            "links": [["STL", "a.stl"]], "notes": [["good", "n"]], "mesh": display_mesh(v, f)}
    out = render({"heading": "H", "line": "L", "table": {"columns": ["Rank"], "rows": [["#1"]]}}, [item], "T", tmp_path / "g.html")
    page = out.read_text()
    assert "<title>T</title>" in page and '"heading": "H"' in page and "__DATA__" not in page
