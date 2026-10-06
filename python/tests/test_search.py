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


def test_diverse_space_shapes_and_descriptors():
    from waveopt_studio.search import RIM_KINDS, descriptors, shape_distance, shape_features

    cfg = SearchConfig(mode="diverse", min_aspect=0.0)
    ops = Operators(cfg, random.Random(3))
    gs = [ops.random() for _ in range(300)]
    kinds = {RIM_KINDS[g["rim_kind"]] for g in gs}
    assert kinds == set(RIM_KINDS)
    assert any(g["height"] > g["width"] for g in gs)  # tall rims allowed
    assert any(g["lb_on"] for g in gs) and any(g["tilt_on"] for g in gs)
    ok = 0
    cells = set()
    for g in gs[:80]:
        passed, _why, rep = screen(decode(g), cfg)
        if passed:
            ok += 1
            cells.add(tuple(descriptors(g, rep["shape"])["cell"]))
    assert ok >= 10 and len(cells) >= 8
    # mirror images look the same; a different shape does not
    g = next(g for g in gs if g["lb_on"])
    d = decode(g)
    mirrored = json.loads(json.dumps(d))
    mirrored["lobes"]["phase_deg"] = -d["lobes"]["phase_deg"]
    for c in mirrored["creases"]:
        c["phase_deg"] = -c["phase_deg"]
    mirrored["crease_twist_deg"] *= -1
    mirrored["lobes"]["twist_deg"] *= -1
    mirrored["flutes"]["phase_deg"] *= -1
    mirrored["flutes"]["twist_deg"] *= -1
    mirrored["profile"]["tilt_deg"] *= -1
    fa = shape_features(g, geometry.check(d)["shape"])
    fb = shape_features(g, geometry.check(mirrored)["shape"])
    h = next(x for x in gs if x is not g and screen(decode(x), cfg)[0])
    other = shape_features(h, geometry.check(decode(h))["shape"])
    assert shape_distance(fa, fb) < 0.005 < 0.05 < shape_distance(fa, other)


def test_diverse_search_loop_fills_cells(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_DIR", tmp_path)
    cfg = SearchConfig(mode="diverse", min_aspect=0.0, target=75, confirm_from=75, n_perturb=2, n_seed=40, want=4, min_hours=0, stall_minutes=0)
    s = Search("d", FakeEvaluator(), cfg, max_evals=300, progress=lambda *_: None)
    s.run()
    assert len(s.cells) >= 10
    sel = s.selection(fresh=True)
    assert sel and len(set(sel)) == len(sel)
    r = Search("d", FakeEvaluator(), cfg, max_evals=len(s.records), progress=lambda *_: None)
    r.load()
    assert set(r.cells) == set(s.cells)
