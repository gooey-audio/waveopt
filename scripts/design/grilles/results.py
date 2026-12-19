"""Summarize paired sweeps without changing WaveOpt's stock scoring weights."""

import csv
import sys
from pathlib import Path

import numpy as np
from study import FINAL, widths
from waveopt_studio import metrics
from waveopt_studio.lens_metrics import compare


def load(file):
    with np.load(file) as d:
        p = metrics.Polars(*(d[k] for k in ("freqs", "angles", "h", "v", "z", "area")))
    assert np.all(np.isfinite(p.h)) and np.all(np.isfinite(p.v))
    assert np.all(p.z.real > 0)
    assert np.allclose(p.h[:, p.angles == 0], p.v[:, p.angles == 0])
    return p


def table(file, data):
    with file.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)


def summarize(root):
    sweep, summary, checks = [], [], []
    for tier in ["screen", "full", "octave", "fine"]:
        folder = root / tier
        if not folder.exists():
            continue
        bare = load(folder / "Bare.npz")
        for file in sorted(folder.glob("*.npz")):
            if file.stem == "SlantBare":
                continue
            p = load(file)
            ref = (
                load(folder / "SlantBare.npz")
                if tier == "full" and file.stem == "Slant"
                else bare
            )
            name = file.stem.split("-")[0]
            wh, wv = widths(p)
            studio = (
                metrics.analyze(p, 8000)["score"]
                if tier in ("full", "octave")
                else None
            )
            with np.load(file) as d:
                n = int(d["elements"])
            summary.append(
                dict(
                    tier=tier,
                    design=file.stem,
                    unknowns=n,
                    studio=studio,
                    h8=wh[-1],
                    v8=wv[-1],
                    axis8=p.at("h", 0)[-1] - ref.at("h", 0)[-1],
                    shoulder8=p.at("h", 45)[-1] - ref.at("h", 45)[-1],
                    **compare(p, ref, (4000, 8000), 90),
                )
            )
            for i, f in enumerate(p.freqs):
                sweep.append(
                    {
                        "tier": tier,
                        "design": file.stem,
                        "Hz": f,
                        "H_deg": wh[i],
                        "V_deg": wv[i],
                        "axis_db": p.at("h", 0)[i] - ref.at("h", 0)[i],
                        "H45_db": p.at("h", 45)[i] - ref.at("h", 45)[i],
                        "axis_spl": p.at("h", 0)[i],
                        "Z_real": p.z[i].real,
                        "Z_imag": p.z[i].imag,
                    }
                )
            if tier == "fine":
                q = load(root / "octave" / file.name)
                for j, f in enumerate(p.freqs):
                    i = q.freqs.tolist().index(f)
                    checks.append(
                        {
                            "name": name,
                            "Hz": f,
                            "h_delta": wh[j] - widths(q)[0, i],
                            "v_delta": wv[j] - widths(q)[1, i],
                            "axis_delta": p.at("h", 0)[j] - q.at("h", 0)[i],
                            "shoulder_delta": p.at("h", 45)[j] - q.at("h", 45)[i],
                        }
                    )
    gaps = []
    for file in sorted((root / "gap").glob("*.npz")):
        p = load(file)
        for i, hz in enumerate(p.freqs):
            gaps.append(
                {
                    "gap_mm": file.stem.split("-")[4],
                    "Hz": hz,
                    "H_deg": widths(p)[0, i],
                    "V_deg": widths(p)[1, i],
                    "on_axis_spl": p.at("h", 0)[i],
                    "H45_spl": p.at("h", 45)[i],
                }
            )
    if gaps:
        table(root / "spacing.csv", gaps)
    table(root / "summary.csv", summary)
    table(root / "sweeps.csv", sweep)
    if checks:
        table(root / "refinement.csv", checks)
    table(root / "dimensions.csv", [vars(g) for g in FINAL])
    for r in summary:
        if r["studio"]:
            print(r["tier"], r["design"], *(round(r[k], 2) for k in list(r)[3:]))


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
