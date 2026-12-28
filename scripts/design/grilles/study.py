"""Run WaveOpt's native BEM and compare to the same unguarded diaphragm."""

import time
from pathlib import Path

import numpy as np
from model import Grille, assembly, slant, solid
from waveopt_studio import metrics
from waveopt_studio.beat.request import SolveSpec
from waveopt_studio.jobs import TIERS
from waveopt_studio.rust_bem import RustBem

FAMILIES = ["Willow", "Iris", "Delta", "Reef", "Manta"]
FULL = TIERS["lens-full"]["freqs"]
SCREEN = [4500.0, 6000.0, 7000.0, 8000.0]


def run(g, h, freqs, out, step=5.0, precision="f32", control=False):
    name = (
        "Slant"
        if g == "Slant"
        else "-".join(map(str, vars(g).values()))
        if g
        else "Bare"
    )
    if control:
        name = "SlantBare"
    file = Path(out) / f"{name}.npz"
    file.parent.mkdir(exist_ok=True, parents=True)
    if (
        file.exists()
        and file.stat().st_mtime > Path(__file__).with_name("model.py").stat().st_mtime
    ):
        with np.load(file) as data:
            if (
                data["hsize"] == h
                and data["precision"] == precision
                and np.array_equal(data["freqs"], freqs)
                and data["angles"][1] + 180 == step
            ):
                return metrics.Polars(
                    *(data[k] for k in ("freqs", "angles", "h", "v", "z", "area"))
                )
    bem = slant(h) if g == "Slant" else assembly(g, h)
    mesh = bem["mesh"]
    t = np.array(mesh["triangles"])[np.array(mesh["tags"]) == 2]
    a, b, c = np.array(mesh["vertices"])[t].transpose(1, 0, 2)
    area = (1e-6 if g == "Slant" else 2e-6) * np.linalg.norm(
        np.cross(b - a, c - a), axis=1
    ).sum()
    rows = []
    start = time.time()
    info = RustBem(threads=4, precision=precision).solve(
        bem, SolveSpec(freqs, step_deg=step, symmetry=mesh["symmetry"]), rows.append
    )
    print(name, len(mesh["tags"]), round(time.time() - start, 2), flush=True)
    if len(rows) != len(freqs) or not np.allclose([r["freq"] for r in rows], freqs):
        raise RuntimeError("incomplete sweep")
    p = metrics.Polars(
        np.array(freqs),
        np.array(info["layout"]["angles_deg"]),
        *(np.array([r[k] for r in rows]) for k in ("h", "v", "z")),
        area,
    )
    np.savez_compressed(
        file,
        freqs=p.freqs,
        angles=p.angles,
        h=p.h,
        v=p.v,
        z=p.z,
        area=area,
        hsize=h,
        precision=precision,
        elements=len(mesh["tags"]),
    )
    return p


def widths(p):
    return np.array(
        [
            [
                metrics.beamwidth(row, p.angles)
                for row in metrics.normalized(metrics.spl(data), p.angles)
            ]
            for data in (p.h, p.v)
        ]
    )


def candidates():
    for vented in (False, True):
        grid = (
            [
                (23, 3, 4, 4),
                (28, 2.5, 3, 6),
                (19, 3, 4, 9),
                (26, 3, 6, 12),
                (30, 3, 3, 3),
            ]
            if vented
            else [
                (25, 3, 4, 5),
                (19, 3, 6, 3),
                (28, 4, 8, 8),
                (22, 4, 3, 12),
                (16, 3, 4, 6),
                (30, 2, 3, 4),
            ]
        )
        for row in grid:
            for family in FAMILIES:
                yield Grille(family, *row, 3 if vented else 0)
    yield from (
        Grille(f, *params)
        for params in [
            (31, 2.5, 3, 6, 8),
            (27, 3, 4, 9, 7),
            (30, 2, 3, 10, 6),
            (24, 2, 3, 6, 9),
            (31, 2, 3, 4, 10),
            (30, 2, 3, 15, 6),
            (30, 2, 3, 17, 0),
        ]
        for f in ["Iris", "Willow"]
    )
    yield from (
        Grille(f, *params)
        for params in [
            (31, 2.5, 3, 10, 10),
            (29, 2.5, 3, 13, 8),
            (29, 2.5, 3, 11, 9),
            (31, 2, 4, 12, 10),
            (28, 2.5, 3, 15, 7),
        ]
        for f in ["Iris", "Willow", "Delta", "Manta", "Reef"]
    )
    yield from (
        Grille(f, *params)
        for params in [
            (31, 2.5, 3, 10, 10, 6),
            (32, 2, 3, 11, 9, 4),
            (31, 2, 3, 12, 8, 8),
            (32, 2, 3, 10, 10, 0),
        ]
        for f in ["Coral", "Manta", "Delta", "Willow"]
    )
    yield from (
        Grille(f, *params)
        for params in [
            (32, 2, 3, 11, 9, 4),
            (31, 2.5, 3, 10, 10, 0),
            (32, 2, 3, 13, 8, 3),
            (31, 2, 3, 11, 8, 0),
        ]
        for f in ["Lotus", "Coral"]
    )


def evaluate(g, out):
    p = run(g, 7 if g == "Slant" else 6, FULL, Path(out) / "full")
    print(
        "studio score",
        metrics.analyze(p, 8000)["score"],
        widths(p)[:, -5:].round(),
        flush=True,
    )
    if isinstance(g, Grille):
        where = Path(out) / "stl"
        where.mkdir(exist_ok=True)
        solid(g, 6).export(where / f"{g.family}.stl")
    return p


FINAL = [
    Grille("Willow", 31, 2.5, 3, 10, 10),
    Grille("Iris", 31, 2.5, 3, 10, 10),
    Grille("Manta", 29, 2.5, 3, 13, 8),
    Grille("Lotus", 32, 2, 3, 11, 9, 4),
    Grille("Delta", 31, 2.5, 3, 10, 10, 6),
]

DENSE = list(range(4000, 8001, 250))
RING = Grille("Ring", 31, 2.5, 3, 10, 10)


def detail(out):
    for g in [None, *FINAL, RING, "Slant"]:
        p = run(g, 7, DENSE, Path(out) / "octave", step=2.5)
        print(
            "octave",
            g,
            metrics.analyze(p, 8000)["score"],
            widths(p)[0].round(),
            flush=True,
        )


def convergence(out):
    for g in [None, *FINAL]:
        p = run(g, 5, [6000, 7000, 8000], Path(out) / "fine", step=2.5)
        print("fine", g, widths(p)[0].round(), flush=True)


def sensitivity(out):
    """Vary only the spacer height for the most directional design."""
    from dataclasses import replace

    manta = next(g for g in FINAL if g.family == "Manta")
    for gap in (11, 13, 15):
        g = replace(manta, gap=gap)
        p = run(g, 7, [5000, 6000, 7000, 8000], Path(out) / "gap", step=2.5)
        print("gap", gap, widths(p), p.at("h", 0), p.at("h", 45))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--screen", action="store_true", help="Also rerun the coarse design search"
    )
    args = parser.parse_args()
    if args.screen:
        for grille in [None, *candidates()]:
            run(grille, 10, SCREEN, args.out / "screen")
    for grille in [None, "Slant", *FINAL]:
        evaluate(grille, args.out)

    run(None, 7, FULL, args.out / "full", control=True)
    detail(args.out)
    convergence(args.out)

    sensitivity(args.out)
