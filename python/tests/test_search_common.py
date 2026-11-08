"""Shared search machinery (scripts/search/common.py): selection, LHS sampling, coordinate search, index entries."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SEARCH = ROOT / "scripts" / "search"
sys.path.insert(0, str(SEARCH))

import common  # noqa: E402
from specs import wgs3  # noqa: E402


def test_pareto_on_a_hand_made_set():
    # (minimise, maximise): a and b trade off, c is dominated by a, d ties a on one axis and loses on the other,
    # e duplicates b exactly (neither dominates the other).
    pts = [(0.1, 80.0), (0.3, 90.0), (0.2, 70.0), (0.1, 75.0), (0.3, 90.0), (0.5, 60.0)]
    assert common.pareto(pts) == [True, True, False, False, True, False]
    assert common.pareto([]) == []
    assert common.pareto([(1.0, 1.0)]) == [True]


def _row(fid, fam, err, score):
    return {"id": fid, "family": fam, "err": err, "score": score}


def test_select_orders_by_pareto_then_utility_and_caps_per_family():
    rows = [
        _row("A1", "A", 0.10, 90.0),  # utility 1.0 - 0.0 = 1.0, Pareto
        _row("A2", "A", 0.12, 88.0),  # Pareto-dominated by A1
        _row("A3", "A", 0.15, 89.0),  # dominated
        _row("B1", "B", 0.30, 95.0),  # Pareto (best score)
        _row("B2", "B", 0.05, 60.0),  # Pareto (least error)
        _row("C1", "C", 0.20, 85.0),  # dominated by A1
    ]
    chosen = common.select_by_utility(rows, lambda r: r["err"], lambda r: r["score"], n_select=4, max_per_family=1)
    # Every row gets its flags in place.
    assert {r["id"]: r["pareto"] for r in rows} == {"A1": True, "A2": False, "A3": False, "B1": True, "B2": True,
                                                    "C1": False}
    util = {r["id"]: r["utility"] for r in rows}
    assert util["A1"] == pytest.approx((90 - 60) / 35 - (0.10 - 0.05) / 0.25, abs=1e-4)
    # Pareto members first (A1, B1; B2 is B's second and the cap is 1), then the best non-Pareto of an unused family
    # (C1); A2/A3 are capped out. The result is ranked by utility.
    assert [r["id"] for r in chosen] == sorted(["A1", "B1", "C1"], key=lambda i: -util[i])
    two = common.select_by_utility(rows, lambda r: r["err"], lambda r: r["score"], n_select=3, max_per_family=2)
    assert {r["id"] for r in two} == {"A1", "B1", "B2"}  # n_select reached with Pareto members only
    assert [r["utility"] for r in two] == sorted((r["utility"] for r in two), reverse=True)


def test_lhs_reproduces_wgs3_sample_fs_el_000():
    # waveguide_search.stage_sample seeds family fi of a build with SEED + 1000 * seed_offset(build) + fi and draws
    # batches of N_VALID; draw 0 of family EL is the published fs-EL-000 (findings round floats to 3 decimals).
    build, fam = "fs", "EL"
    fi = wgs3.BUILDS[build]["families"].index(fam)
    ks = wgs3.COMMON_KNOBS + wgs3.BUILDS[build]["knobs"] + wgs3.FAMILIES[fam]["knobs"]

    def accept(idx, vals):
        d = wgs3.build_design(build, fam, vals)
        d["name"] = f"{build}-{fam}-{idx:03d}"
        return d, [], {}

    res = common.lhs_sample(ks, wgs3.N_VALID, 20261027 + 1000 * wgs3.seed_offset(build) + fi, accept)
    assert res["n_drawn"] == res["n_valid"] == wgs3.N_VALID
    first = res["draws"][0]
    assert first["id"] == "fs-EL-000" and first["selected"] and first["batch"] == 0

    points = json.loads((ROOT / "web" / "public" / "findings" / "wgs3" / "fs-points.json").read_text())
    published = next(p for p in points if p["id"] == "fs-EL-000")["design"]

    def r3(x):
        if isinstance(x, float):
            return round(x, 3)
        if isinstance(x, list):
            return [r3(v) for v in x]
        if isinstance(x, dict):
            return {k: r3(v) for k, v in x.items()}
        return x

    assert r3(first["design"]) == published


def test_lhs_is_deterministic_and_stays_in_bounds():
    ks = [("a", 0.0, 1.0), ("b", -5.0, 5.0), ("c", 100.0, 200.0)]

    def ok(idx, vals):
        return {"name": f"p{idx}"}, [], {}

    one = common.lhs_sample(ks, 8, 7, ok)
    two = common.lhs_sample(ks, 8, 7, ok)
    assert one == two and one["n_drawn"] == 8
    for d in one["draws"]:
        for (k, lo, hi), u in zip(ks, d["unit"]):
            assert 0.0 <= u <= 1.0 and lo <= d["values"][k] <= hi
    # One point per stratum in every dimension (Latin hypercube).
    for j in range(len(ks)):
        assert sorted(int(d["unit"][j] * 8) for d in one["draws"]) == list(range(8))


def test_lhs_draws_batches_until_enough_are_valid():
    ks = [("a", 0.0, 1.0), ("b", 0.0, 1.0)]
    seen = []

    def odd_rejected(idx, vals):
        seen.append(idx)
        return {"name": f"p{idx:03d}"}, ([] if idx % 2 == 0 else ["odd: rejected", "also: no"]), {"check": idx}

    res = common.lhs_sample(ks, 3, 11, odd_rejected)
    draws = res["draws"]
    # Batch 0 (draws 0-2) has two valid draws, batch 1 (3-5) adds the third; the batch is finished but its extra
    # valid draws are not selected.
    assert res["n_valid"] == 3 and res["n_drawn"] == 6 == len(draws) and seen == list(range(6))
    assert [d["batch"] for d in draws] == [0, 0, 0, 1, 1, 1]
    assert [d["id"] for d in draws if d.get("selected")] == ["p000", "p002", "p004"]
    assert res["rejections_by_reason"] == {"odd": 3, "also": 3}
    assert draws[1]["valid"] is False and draws[1]["rejected"] == ["odd: rejected", "also: no"]
    assert [d["check"] for d in draws] == list(range(6))  # validity's extra lands in the record
    capped = common.lhs_sample(ks, 3, 11, lambda i, v: ({"name": str(i)}, ["never: valid"], {}), max_batches=2)
    assert capped["n_valid"] == 0 and capped["n_drawn"] == 6


def _quadratic_search(budget, rejected=lambda u: False, start=(0.9, 0.1, 0.5)):
    centre = [0.3, 0.7, 0.55]

    def f(u):
        return sum((x - c) ** 2 for x, c in zip(u, centre))

    knobs = [("x", 0.0, 1.0), ("y", 0.0, 1.0), ("z", 0.0, 1.0)]
    seen = []

    def evaluate(idx, u, j, step):
        seen.append(idx)
        ev = {"id": f"e{idx}", "unit": list(u), "knob": knobs[j][0], "step": step, "rejected": []}
        if rejected(u):
            ev["rejected"] = ["out"]
        else:
            ev["f"] = f(u)
        return ev

    res = common.coordinate_search(list(start), knobs, lambda ev: ev["f"], budget, evaluate, random.Random(3),
                                   start_objective=f(start))
    return res, f, seen, centre


def test_coordinate_search_descends_a_quadratic():
    res, f, seen, centre = _quadratic_search(200)
    assert seen == list(range(len(res["evals"])))
    assert res["best"] is not None and res["best_objective"] < 0.02 ** 2 * 3
    assert res["best_objective"] == pytest.approx(f(res["best_unit"]))
    assert all(abs(x - c) <= 0.02 for x, c in zip(res["best_unit"], centre))
    best = next(e for e in res["evals"] if e["id"] == res["best"])
    assert best["objective"] == res["best_objective"] and best["unit"] == res["best_unit"]
    assert res["solves"] == len(res["evals"]) and res["rejected"] == 0
    # Every eval moved one knob by +/- a halving step from 0.12 and stayed in the unit cube.
    for e in res["evals"]:
        assert any(abs(abs(e["step"]) - 0.12 * 0.5**k) < 1e-12 for k in range(4))
        assert all(0.0 <= x <= 1.0 for x in e["unit"])


def test_coordinate_search_budget_and_rejections():
    res, f, _, _ = _quadratic_search(5)
    assert res["solves"] <= 5 + 1  # the budget is checked before each knob, so the last knob may add one solve
    res, f, _, _ = _quadratic_search(50, rejected=lambda u: u[0] < 0.6)  # x may not drop below 0.6
    assert res["rejected"] > 0 and res["solves"] + res["rejected"] == len(res["evals"])
    assert all("objective" not in e for e in res["evals"] if e["rejected"])
    assert res["best_unit"][0] >= 0.6
    # A start that cannot be improved returns the start.
    still, _, _, centre = _quadratic_search(20, start=(0.3, 0.7, 0.55))
    assert still["best"] is None and still["best_unit"] == centre and still["best_objective"] == 0.0


def test_index_entry_kind_defaults_to_waveguide(tmp_path):
    run = {"id": "r1", "title": "T", "generated": "2026-11-08", "builds": {"b": {"title": "B", "n_points": 3,
           "candidates": [{"id": "b-X-000"}]}}, "search": {"spec": "s", "dates": ["2026-11-01"]}}
    e = common.index_entry(run)
    assert "kind" not in e and e["n_designs"] == 3 and e["builds_detail"]["b"]["best"] == "b-X-000"
    assert common.index_entry({**run, "kind": "enclosure"})["kind"] == "enclosure"
    common.publish_index(run, tmp_path)
    common.publish_index({**run, "id": "r0", "search": {"dates": ["2026-10-01"]}}, tmp_path)
    common.publish_index({**run, "title": "T2"}, tmp_path)  # replaces r1 in place
    idx = json.loads((tmp_path / "index.json").read_text())
    assert [(e["id"], e["title"]) for e in idx["runs"]] == [("r0", "T"), ("r1", "T2")]
