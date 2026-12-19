import json
from pathlib import Path

from bench import CHECK, SWEEP, body, horn, solve
from shapes import attach, vertical
from spines import supported
from workshop import TIES, export, tie_export

FAN = ("Fan", 55, 160, 6, 55, 280, 0)
CASCADE = ("Cascade", 58, 152, 6, 54, 275, 90, 8)
SPECS = [FAN, CASCADE, *TIES]


def simulate(folder, tier, specs=SPECS):
    fs = SWEEP if tier == "sweep" else CHECK
    solve(body(tier), fs, folder / tier / "Bare.npz")
    for s in specs:
        name = "-".join(map(str, s)) if vertical(s) else s[0] + "-tie"
        b = attach(s, tier, True) if vertical(s) else supported(s, tier)
        print(name, len(b["mesh"]["tags"]), flush=True)
        solve(b, fs, folder / tier / (name + ".npz"))


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1])
    for spec in SPECS:
        (export if vertical(spec) else tie_export)(out, spec)
    (out / "horn.json").write_text(json.dumps(horn(), indent=2))
    for tier in ["sweep", "check"]:
        simulate(out, tier)
