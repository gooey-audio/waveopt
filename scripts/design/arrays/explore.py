from itertools import chain
from pathlib import Path

import numpy as np
from bench import CHECK, SEARCH, SWEEP, body, solve, widths
from shapes import attach
from waveopt_studio.lens_metrics import compare


def batches():
    for a, l in [(48, 165), (39, 150), (55, 160), (45, 110)]:
        yield ("Fan", a, l, 6, 55, 280)
        for name in ["Plume", "Crest", "Fold", "Bow"]:
            yield name, a, l, 6, 46, 500


def test(root, tier, grid, framed=True):
    fs = {"search": SEARCH, "sweep": SWEEP, "check": CHECK}[tier]
    base = Path(root) / tier
    b = solve(body(tier), fs, base / "Bare.npz")
    for spec in grid:
        p = solve(
            attach(spec, tier, framed), fs, base / ("-".join(map(str, spec)) + ".npz")
        )
        q = compare(p, b, (1000, 2000), 100)
        print(
            spec,
            *widths(p).round().astype(int),
            *[np.round(p.at("h", x) - b.at("h", x), 1) for x in [0, 50]],
            "RMS gain dip rebound",
            *[
                round(q[k], 1)
                for k in [
                    "target_rms_deg",
                    "mean_shoulder_gain_db",
                    "worst_center_dip_db",
                    "worst_rebound_db",
                ]
            ],
            flush=True,
        )


def fans():
    for k in [
        (52, 200, 8, 42, 260),
        (59, 195, 8, 42, 300),
        (54, 230, 6, 54, 300),
        (55, 160, 8, 40, 260),
        (62, 160, 6, 48, 260),
        (65, 195, 8, 39, 275),
        (57, 130, 10, 35, 300),
    ]:
        yield ("Fan", *k)


def mounted():
    yield from [
        ("Fan", 55, 160, 6, 55, 280),
        ("Fan", 57, 180, 8, 40, 300),
        ("Fan", 53, 210, 6, 55, 260),
        ("Fan", 58, 185, 6, 50, 250),
        ("Fan", 56, 180, 6, 54, 330),
    ]
    for a, L, n, p, W in [
        (40, 150, 6, 46, 500),
        (44, 145, 5, 55, 500),
        (43, 165, 5, 57, 560),
        (48, 130, 6, 46, 540),
        (41, 160, 6, 48, 460),
    ]:
        for name in ["Fold", "Bow", "Plume", "Crest"]:
            yield (name, a, L, n, p, W)


def skeletal():
    for a, l, n, p, w in [
        (55, 160, 6, 55, 280),
        (59, 195, 8, 42, 300),
        (53, 210, 6, 55, 260),
        (58, 185, 6, 50, 250),
    ]:
        yield ("Fan", a, l, n, p, w, 0)
    for a, L, n, p, W, r in [
        (40, 150, 6, 46, 560, 245),
        (43, 155, 5, 55, 560, 240),
        (42, 140, 6, 48, 510, 215),
        (48, 155, 6, 46, 580, 240),
    ]:
        for name in ["Plume", "Fold", "Crest", "Bow"]:
            yield (name, a, L, n, p, W, r)


def staged():
    for f, a, l, w, r in [
        ("Ray", 41, 150, 560, 240),
        ("Tandem", 42, 175, 550, 230),
        ("Fold", 39, 156, 560, 244),
        ("Ray", 46, 145, 600, 245),
        ("Tandem", 48, 165, 600, 245),
        ("Tandem", 39, 170, 500, 210),
        ("Ray", 44, 156, 520, 220),
    ]:
        yield f, a, l, 5, 56, w, r


SHORTLIST = [
    ("Fan", 53, 210, 6, 55, 260, 0),
    ("Bow", 43, 155, 5, 55, 560, 240),
    ("Fold", 39, 156, 5, 56, 560, 244),
    ("Plume", 40, 150, 6, 46, 560, 245),
]


def cascade():
    for a, L, n, p, W, ratio in [
        (60, 155, 6, 55, 270, 75),
        (65, 165, 6, 52, 260, 70),
        (60, 165, 8, 42, 260, 80),
        (67, 145, 6, 55, 280, 60),
        (62, 180, 6, 55, 295, 80),
        (68, 140, 8, 41, 255, 62),
    ]:
        yield "Cascade", a, L, n, p, W, ratio


def second():
    for a, l, p, ratio in [
        (62, 144, 55, 87),
        (56, 150, 55, 92),
        (60, 165, 56, 90),
        (58, 140, 54, 84),
        (60, 155, 53, 94),
        (61, 171, 55, 77),
    ]:
        yield "Cascade", a, l, 6, p, 280, ratio


def variations():
    for a, l, w, ratio in [
        (58, 143, 245, 94),
        (59, 150, 240, 90),
        (60, 155, 320, 88),
        (60, 150, 345, 94),
        (63, 150, 240, 82),
    ]:
        yield "Cascade", a, l, 6, 55, w, ratio


def close_stages():
    for a, l, w, r, d in [
        (57, 150, 280, 95, 9),
        (60, 140, 270, 84, 10),
        (58, 152, 275, 90, 8),
        (62, 150, 270, 76, 10),
    ]:
        yield "Cascade", a, l, 6, 54, w, r, d


if __name__ == "__main__":
    import sys

    folder = Path(sys.argv[1])
    test(folder / "open", "search", chain(batches(), fans()), False)
    test(folder / "solid", "search", mounted())
    test(folder / "light", "search", chain(skeletal(), staged(), cascade(), second()))
    test(folder / "compare", "sweep", chain(SHORTLIST, variations(), close_stages()))
