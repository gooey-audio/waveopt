#!/usr/bin/env python3
"""Moves the throat-lobes search record between the git-ignored runs folder and docs/research/throat-lobes-evidence.json.

    python/.venv/bin/python scripts/search/throat_lobes_evidence.py restore   # a fresh checkout: lets sculpt_study.py top --resume u run
    python/.venv/bin/python scripts/search/throat_lobes_evidence.py export    # after new runs: rewrites the JSON

`runs/sculpt-study` holds the raw balloons too; only scores, designs and search points are kept here."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = Path(os.environ.get("SCULPT_RUNS", ROOT / "runs" / "sculpt-study"))
FILE = ROOT / "docs" / "research" / "throat-lobes-evidence.json"
HORNS = {"rect": "310 x 180 mm, 1 in", "square": "300 x 300 mm, 1 in", "rect14": "310 x 180 mm, 1.4 in", "square2in": "300 x 300 mm, 2 in"}
TERMS = ("J", "coverage", "constancy", "lobing", "ripple")
# Names in the dense checks -> stage of the search. All on rect14.
CANDIDATES = {"smooth (r-knobs)": "smooth, second search", "smooth (t-knobs)": "smooth, final", "bumps a-full": "lobes, tuned to a flat driver",
              "bumps r-full": "lobes, three drivers", "bumps t-near r1": "lobes, top octave, round 2", "bumps t-near r2": "lobes, top octave, round 3",
              "bumps u r0": "lobes, top octave, round 4", "bumps u r1": "lobes, final", "bumps u r1 x0.9": "lobes, final, 10 % shallower",
              "bumps u r1 x1.1": "lobes, final, 10 % deeper"}


def lines(p):
    return [json.loads(q) for q in p.open()]


def terms(r):
    return {k: round(r[k], 4) for k in TERMS}


def export():
    out = {"note": "Lower J is better; differences under about 0.15 are noise. See throat-lobes.md.", "first_search": {}, "second_search": {}, "candidates": {}}
    for b, title in HORNS.items():
        v = json.loads((RUNS / b / "validate.json").read_text())
        out["first_search"][b] = {
            "horn": title,
            "solves": {a: [round(r["J"], 3) for r in lines(RUNS / b / f"a-{a}.jsonl")] for a in ("knobs", "rings", "full")},
            "designs": {"smooth": v["knobs"]["design"], "bumps": v["full"]["design"]},
            "validated": {k: {"source": r["source"], "triangles": r["triangles"], **terms(r)} for k, r in v.items()}}
    for n in ("r-knobs", "r-full", "t-knobs", "t-near", "u-near"):
        out["second_search"][n] = [{"round": r["round"], "J": round(r["J"], 4), "x": r["x"]} for r in lines(RUNS / "rect14" / f"{n}-rounds.jsonl")]
    for f in ("dense-1", "dense-2"):
        for k, r in json.loads((RUNS / "rect14" / f"{f}.json").read_text()).items():
            mesh, name = k.split("|")
            c = out["candidates"].setdefault(CANDIDATES[name], {"design": r["design"], "scores": {}})
            c["scores"][mesh] = {"triangles": r["n"], **{s: terms(q) for s, q in r["src"].items()}}
    FILE.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(FILE, FILE.stat().st_size // 1000, "kB")


def restore():
    d = json.loads(FILE.read_text())["second_search"]
    (RUNS / "rect14").mkdir(parents=True, exist_ok=True)
    for n, rounds in d.items():
        p = RUNS / "rect14" / f"{n}-rounds.jsonl"
        if p.exists():
            print("kept", p)
            continue
        p.write_text("".join(json.dumps(r) + "\n" for r in rounds))
        print("wrote", p)


if __name__ == "__main__":
    {"export": export, "restore": restore}[sys.argv[1]]()
