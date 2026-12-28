"""Tabulate absolute changes against the exact same horn, drive and angles."""

import csv
import json
import sys
from pathlib import Path

import ezdxf
import numpy as np
import trimesh
from bench import body, horn, metrics, solve, widths
from deliver import SPECS
from waveopt_studio.lens_metrics import compare
from workshop import mounts, vertical


def table(file, rows):
    with file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def data(root, tier):
    return {
        path.stem.split("-")[0]: solve(None, None, path)
        for path in sorted((root / tier).glob("*.npz"))
    }


def fixture(root):
    from shapes import mirror

    m = body("sweep")["mesh"]
    shell = mirror(mirror((np.array(m["vertices"]), np.array(m["triangles"])), 0), 1)
    host = trimesh.Trimesh(*shell)
    assert host.is_volume
    host.export(root / "fixture-envelope.stl")
    (root / "horn.json").write_text(json.dumps(horn(), indent=2))
    for spec in SPECS:
        name = spec[0]
        doc = ezdxf.new("R2010", units=ezdxf.units.MM)
        doc.layers.add("GUIDE", color=8)
        doc.layers.add("DRILL", color=1)
        space = doc.modelspace()
        for w, h in [(640, 560), (350, 225)]:
            space.add_lwpolyline(
                [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)],
                close=True,
                dxfattribs={"layer": "GUIDE"},
            )
        if vertical(spec):
            xy = [(x, y * side) for _, (x, y) in mounts(spec) for side in [-1, 1]]
        else:
            xy = [
                (x, y)
                for x in [-227, 227]
                for y in [-168, 208 if name == "Fold" else 233]
            ]
        for x, y in xy:
            space.add_circle((x, y), 2.75, dxfattribs={"layer": "DRILL"})
        doc.saveas(root / name / "baffle-drill.dxf")
        assert not ezdxf.readfile(root / name / "baffle-drill.dxf").audit().has_errors


def evaluate(root):
    grid = data(root, "sweep")
    finer = data(root, "check")
    ref = grid["Bare"]
    summ, measure, delta = [], [], []
    for name, p in grid.items():
        m = metrics.analyze(p, 2000)
        val = compare(p, ref, (1000, 2000), 100)
        H, V = widths(p)
        mask = p.freqs >= 1000
        sub = H[mask]
        assert (
            np.isfinite(p.h).all() and np.isfinite(p.v).all() and (p.z.real > 0).all()
        )
        summ.append(
            dict(
                name=name,
                studio=m["score"],
                H_min=sub.min(),
                H_max=sub.max(),
                H2k=H[-1],
                V2k=V[-1],
                axis2k=p.at("h", 0)[-1] - ref.at("h", 0)[-1],
                gain50_2k=p.at("h", 50)[-1] - ref.at("h", 50)[-1],
                **val,
            )
        )
        for j, hz in enumerate(p.freqs):
            measure.append(
                {
                    "name": name,
                    "Hz": hz,
                    "H": H[j],
                    "V": V[j],
                    "bottom": m["beam_edges_v"][j][0],
                    "top": m["beam_edges_v"][j][1],
                    "axis": p.at("h", 0)[j],
                    "H50": p.at("h", 50)[j],
                    "axis_change": p.at("h", 0)[j] - ref.at("h", 0)[j],
                    "gain50": p.at("h", 50)[j] - ref.at("h", 50)[j],
                    "impedance_real": p.z[j].real,
                    "impedance_imag": p.z[j].imag,
                }
            )
        q = finer[name]
        for j, hz in enumerate(q.freqs):
            k = list(p.freqs).index(hz)
            delta.append(
                {
                    "name": name,
                    "Hz": hz,
                    "dH": widths(q)[0, j] - H[k],
                    "dV": widths(q)[1, j] - V[k],
                    "axis_dB": q.at("h", 0)[j] - p.at("h", 0)[k],
                    "H50_dB": q.at("h", 50)[j] - p.at("h", 50)[k],
                }
            )
    for r in summ:
        print(" ".join([r["name"]] + [f"{x:.2f}" for x in list(r.values())[1:]]))
    table(root / "summary.csv", summ)
    table(root / "results.csv", measure)
    table(root / "mesh-check.csv", delta)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    fixture(root)
    evaluate(root)
