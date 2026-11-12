"""Parity fixtures for horn-score: lumped (and one BEM-stitched) horn-lem
responses scored by the Python reference `enclosure_score.score_lem`.

Run from the repo root:
    PYTHONPATH=python python/.venv/bin/python crates/horn-score/tests/fixtures/make_parity.py [horn-cli]

`horn-cli` defaults to target/release/horn-cli. Each fixture is
`{name, design, lem, target, polars, python_scores: {flat, preference}}`;
`lem` keeps only the fields the scorer reads and `polars` (or null) holds
`{freqs, angles, h, v}` with complex values as [re, im].
"""

import copy
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
ROOT = HERE.parents[3]
if len(sys.argv) > 1:
    os.environ["WAVEOPT_HORN_CLI"] = sys.argv[1]
elif "WAVEOPT_HORN_CLI" not in os.environ:
    os.environ["WAVEOPT_HORN_CLI"] = str(ROOT / "target" / "release" / "horn-cli")

from waveopt_studio import enclosure_score as es  # noqa: E402
from waveopt_studio import geometry, metrics  # noqa: E402

LEM_KEYS = ("freqs", "spl", "p_complex", "p_bem", "drivers", "drivers_si", "driver_si", "derived", "pr_excursion_mm", "port_velocity_ms", "max_spl", "excursion_mm", "power_w")
DRIVER_KEYS = ("spl", "excursion_mm", "power_w")


def preset(name):
    return copy.deepcopy(next(p for p in geometry.enclosure_presets() if p["name"] == name))


def trim(lem):
    out = {k: lem.get(k) for k in LEM_KEYS}
    out["drivers"] = [{k: d[k] for k in DRIVER_KEYS} for d in lem.get("drivers") or []]
    out["derived"] = {k: lem["derived"].get(k) for k in ("fs", "fc", "fb")}
    return out


def pairs(a):
    return [[[float(z.real), float(z.imag)] for z in row] for row in a]


def synthetic_polars():
    """Monopole-like orbits that narrow a little with frequency (a mild
    cardioid blend above 200 Hz), with a small H/V asymmetry."""
    f = np.geomspace(20.0, 2000.0, 24)
    ang = np.arange(-180.0, 180.0 + 5, 10.0)
    s = 1j * f / 45.0
    axis = 0.05 * s**4 / (s**4 + 2.6131259 * s**3 + 3.4142136 * s**2 + 2.6131259 * s + 1)
    beam = (1 + np.cos(np.deg2rad(ang)))[None, :] / 2
    k = np.clip(np.log2(f / 200.0) / np.log2(10), 0, 1)[:, None]
    h = axis[:, None] * ((1 - 0.6 * k) + 0.6 * k * beam)
    v = axis[:, None] * ((1 - 0.4 * k) + 0.4 * k * beam) * np.exp(1j * 0.1 * k * np.deg2rad(ang)[None, :])
    return {"freqs": f.tolist(), "angles": ang.tolist(), "h": pairs(h), "v": pairs(v)}, metrics.Polars(f, ang, h, v)


def write(name, slug, design, lem, target=None, polars=None):
    pj, pp = polars if polars else (None, None)
    scores = {sc: es.score_lem(lem, design=design, scorer=sc, target=target, polars=pp) for sc in es.SCORERS}
    fx = {"name": name, "design": design, "lem": trim(lem), "target": target, "polars": pj, "python_scores": scores}
    (HERE / f"parity_{slug}.json").write_text(json.dumps(fx, allow_nan=False, separators=(",", ":")))
    print(slug, {sc: scores[sc]["score"] for sc in es.SCORERS})


def main():
    for name, slug in (("Vented 20 L", "vented_20l"), ("Closed 10 L", "closed_10l"), ("2 × RS180 vented", "rs180_pair")):
        d = preset(name)
        write(name, slug, d, geometry.lem_solve(d))
    # The summation gate: slot 1 inverted.
    d = preset("2 × RS180 vented")
    d["drivers"][1]["polarity"] = "inverted"
    write("2 × RS180 vented, slot 1 inverted", "rs180_inverted", d, geometry.lem_solve(d))
    # BEM-stitched P, synthetic orbits and a non-default target.
    d = preset("Vented 20 L")
    load = json.loads((ROOT / "python/tests/fixtures/radiation_load/vented_20_l_monopole.json").read_text())["load"]
    target = {"kind": "tilt", "tilt_db_oct": -0.5, "smoothing": "erb", "highpass_hz": 25.0, "max_spl_db": 100.0, "weights": [[100.0, 300.0, 2.0]], "f3_hz": 38.0}
    write("Vented 20 L, BEM load, orbits, tilt target", "vented_bem_orbits", d, geometry.lem_solve(d, load), target, synthetic_polars())
    # A table target with a closed box, a user band.
    d = preset("Closed 10 L")
    target = {"kind": "table", "points": [[30.0, -2.0], [200.0, 0.0], [1500.0, -1.0]], "band_hz": [30.0, 1500.0], "smoothing": "1/3"}
    write("Closed 10 L, table target", "closed_table", d, geometry.lem_solve(d), target)


if __name__ == "__main__":
    main()
