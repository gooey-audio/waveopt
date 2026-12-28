"""Large-format horn lens test bed. Coordinates are in mm. Mouth is at z=0."""

import copy
import time
from pathlib import Path

import numpy as np
from waveopt_studio import geometry, metrics
from waveopt_studio.beat.request import SolveSpec
from waveopt_studio.rust_bem import RustBem

SIZES = {
    "search": [16, 30, 64, 110, 42],
    "sweep": [12, 24, 50, 86, 32],
    "check": [10, 20, 40, 66, 25],
}
SEARCH = [1000, 1300, 1600, 1900]
SWEEP = list(range(600, 2100, 100))
CHECK = [1000, 1500, 2000]


def horn():
    d = copy.deepcopy(
        next(d for d in geometry.presets() if d["name"].startswith("Lens demo"))
    )
    d.pop("lens")
    d["name"] = "Wide coverage horn"
    d["depth"] = 250
    d["rim"].update(width=350, height=225, corner_radius=28)
    d["throat"]["diameter"] = 50.8
    d["mount"].update(
        baffle_width=640, baffle_height=560, box_depth=440, edge_radius=30
    )
    return d


def body(tier):
    b = geometry.bem_mesh(horn(), "lens-quick", sizes=SIZES[tier])
    m = b["mesh"]
    m["vertices"] = (np.array(m["vertices"]) - [0, 0, b["depth"]]).tolist()
    b["depth"] = 0
    return b


def solve(b, fs, file):
    file = Path(file)
    if b is None:
        with np.load(file) as r:
            return metrics.Polars(
                *(r[k] for k in ("freqs", "angles", "h", "v", "z", "throat_area_m2"))
            )
    import hashlib
    import json

    key = hashlib.sha256(json.dumps(b["mesh"]).encode()).hexdigest()
    if file.exists():
        with np.load(file) as r:
            if np.array_equal(r["freqs"], fs) and str(r.get("model", "")) == key:
                return solve(None, None, file)
    file.parent.mkdir(exist_ok=True, parents=True)
    m = b["mesh"]
    start = time.time()
    rows = []
    info = RustBem(threads=4).solve(
        b, SolveSpec(fs, step_deg=5, distance_m=6, symmetry=m["symmetry"]), rows.append
    )
    assert [r["freq"] for r in rows] == fs
    p = metrics.Polars(
        np.array(fs),
        np.array(info["layout"]["angles_deg"]),
        *(np.array([r[k] for r in rows]) for k in ("h", "v", "z")),
        np.pi * 0.0254**2,
    )
    assert np.all(np.isfinite(p.h)) and np.all(np.isfinite(p.v))
    np.savez_compressed(file, **vars(p), model=key, elements=len(m["tags"]))
    print(file.name, len(m["tags"]), round(time.time() - start, 1), flush=True)
    return p


def widths(p):
    return np.array(
        [
            [
                metrics.beamwidth(r, p.angles)
                for r in metrics.normalized(metrics.spl(a), p.angles)
            ]
            for a in [p.h, p.v]
        ]
    )
