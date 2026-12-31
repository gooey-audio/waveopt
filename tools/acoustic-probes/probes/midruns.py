"""The mid-entry runs: where their rows live, the designs of the first pass that were solved on real geometry,
and helpers to read and join rows.

    MID, FINAL                  runs/probes/mid and its final/ directory
    DESIGNS                     the first pass's designs: which rows hold their real-geometry, dense and mesh-check solves
    rows_by_id, row_of, merge   rows of a file by id (cached); one row by (file, id); two frequency grids as one row
    port_null                   where the ports' own response through the horn has its reflection null
"""

import json

from . import midnet as mn
from .paths import MID

FINAL = MID / "final"

# The designs solved on real geometry with their true chambers. `cand` is the entry of candidates.json,
# `plane` the principal plane the drivers sit in, `fc` the crossover the report evaluates.
DESIGNS = {
    "A": {"cand": "A", "plane": "h", "fc": 900.0, "real": ("alt.jsonl", "A-thin"), "dense": ("a-dense.jsonl", "A-thin"), "dense_base": ("a-dense.jsonl", "base-w40"), "patch": ("a-patch.jsonl", "A-patch"),
          "conv": {"std": ("a-conv-std.jsonl", "A-thin"), "h22": ("a-conv-h22.jsonl", "A-thin-h22"), "fine": ("a-conv-fine2.jsonl", "A-12-12"), "base": ("a-conv-std.jsonl", "base-w40"), "base_fine": ("a-conv-fine.jsonl", "base-w40")}},
    "R1": {"cand": "R1", "plane": "v", "fc": 1000.0, "real": ("f1.jsonl", "R1-thin"), "dense": ("dense.jsonl", "R1-thin"), "dense_base": ("dense.jsonl", "base-w40"), "patch": ("f1.jsonl", "R1-patch"),
           "conv": {"std": ("conv-std.jsonl", "R1-thin"), "h22": ("conv-h22.jsonl", "R1-thin-h22"), "fine": ("conv-fine.jsonl", "R1-thin"), "base": ("conv-std.jsonl", "base-w40"), "base_fine": ("conv-fine.jsonl", "base-w40")}},
}


_ROWS = {}


def rows_by_id(path):
    path = str(path)
    if path not in _ROWS:
        _ROWS[path] = {r["id"]: r for r in mn.load_rows(path)}
    return _ROWS[path]


def row_of(ref):
    return rows_by_id(FINAL / ref[0])[ref[1]]


def merge(a, b):
    """Two rows of the same job solved on different frequency grids, as one row."""
    pick = sorted([(f, 0, i) for i, f in enumerate(a["freqs"])] + [(f, 1, i) for i, f in enumerate(b["freqs"])])
    src = (a, b)
    out = json.loads(json.dumps(a))
    out["freqs"] = [p[0] for p in pick]
    for d in a["field"]:
        for pl in ("h", "v"):
            out["field"][d][pl] = [src[s]["field"][d][pl][i] for _, s, i in pick]
    for x in a["z"]:
        for y in a["z"][x]:
            out["z"][x][y] = [src[s]["z"][x][y][i] for _, s, i in pick]
    for d in a.get("power", {}):
        out["power"][d] = [src[s]["power"][d][i] for _, s, i in pick]
    return out


def band(f, y, lo, hi):
    return [v for x, v in zip(f, y) if lo <= x <= hi]


def port_null(pre, term):
    """First null of the ports' own on-axis response through the horn (no driver) above 1.1 kHz, for a throat
    termination: (frequency, depth below the 0.7 to 1.2 kHz mean)."""
    y = pre.y(term)
    lev = []
    for i, f in enumerate(pre.f):
        g = pre.hm[i] - pre.ht[i] * y[i] * pre.ztm[i] / (1 + pre.ztt[i] * y[i])
        lev.append(mn.db(abs(g) / (mn.RHO * f / pre.tp.radius)))
    ref = sum(band(pre.f, lev, 700, 1200)) / len(band(pre.f, lev, 700, 1200))
    idx = [i for i, f in enumerate(pre.f) if 1100 <= f <= 5000]
    for i in idx[1:-1]:
        if lev[i] < lev[i - 1] and lev[i] <= lev[i + 1] and lev[i] < ref - 8:
            return pre.f[i], lev[i] - ref
    i = min(idx, key=lambda k: lev[k])
    return pre.f[i], lev[i] - ref
