"""Work with the committed record of the mid-horn study, docs/research/mid-horn-results.json.

    evidence.py draw       comparison.png and front-and-build.png, from the JSON alone
    evidence.py restore    writes the round-two designs back to runs/mid-horn, so phase_checks.py works in a fresh checkout"""
import json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
FILE = ROOT / "docs" / "research" / "mid-horn-results.json"
IMG = ROOT / "docs" / "images" / "mid-horn"


def restore():
    out = ROOT / "runs" / "mid-horn"; out.mkdir(parents=True, exist_ok=True)
    for q in json.loads(FILE.read_text())["round2"]:
        p = out / f"round2-{q['name']}-{q['limit']:.0f}-{q['seed']}.json"
        if p.exists(): print("kept", p.name)
        else: p.write_text(json.dumps(q)); print("wrote", p.name)


def draw():
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    BLUE, ORANGE, GREEN, GOLD = "#257de0", "#eb6834", "#23876d", "#c98a00"
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 11, "axes.titlecolor": INK,
                         "axes.titlelocation": "left", "legend.frameon": False, "legend.labelcolor": INK, "legend.fontsize": 9})
    D = json.loads(FILE.read_text())
    def save(f, n): f.savefig(IMG / n, dpi=140, bbox_inches="tight", facecolor="white"); plt.close(f); print(n)

    rows = [("Open, 160 mm", "open", 160, SOFT), ("Chamber only, 160 mm", "plug-free", 160, GREEN), ("Chamber and plug, 160 mm", "smooth", 160, BLUE), ("Grooved, 160 mm", "groove", 160, ORANGE), ("Folded, 108 mm", "fold", 160, GOLD),
            ("Chamber only, 220 mm", "plug-free", 220, GREEN), ("Chamber and plug, 220 mm", "smooth", 220, BLUE), ("Grooved, 220 mm", "groove", 220, ORANGE)]
    R = D["round2"] + D["plug_free"]
    f, ax = plt.subplots(1, 4, figsize=(13, 3.9), sharey=True)
    for i, (_, n, d, c) in enumerate(rows):
        q = [m for m in R if m["name"] == n and m["limit"] == d]
        for a, k in zip(ax, ("h2c", "h2w", "h3c", "low")): a.plot([m[k] for m in q], [i] * len(q), "o", color=c, ms=8, alpha=.75, mew=0)
    for a, t in zip(ax, ("2nd harmonic, average (dB)", "2nd harmonic, worst point (dB)", "3rd harmonic, average (dB)", "Level, 300–420 Hz (dB)")):
        a.set_title(t); a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0); a.axhline(4.5, color=AXIS, lw=1)
    ax[0].set_yticks(range(len(rows)), [r[0] for r in rows]); ax[0].invert_yaxis(); f.tight_layout(); save(f, "comparison.png")

    f, ax = plt.subplots(1, 2, figsize=(12, 4), gridspec_kw=dict(width_ratios=[1, 1.15]))
    a = ax[0]; x = np.geomspace(300, 1400, 9)
    for q, c in zip(D["front"], (ORANGE, GREEN, BLUE)): a.plot(x, q["beam"], color=c, lw=2, marker="o", ms=4, label=f"{q['outer']} mm front")
    a.axhline(90, color=SOFT, lw=1, ls=(0, (4, 3))); a.set_xscale("log"); a.set_xticks([300, 500, 800, 1400], ["300 Hz", "500 Hz", "800 Hz", "1.4 kHz"]); a.minorticks_off(); a.set_ylim(45, 185); a.set_title("Beamwidth, 6 dB down (degrees)"); a.legend(); a.grid(axis="y", color=GRID, lw=.6); a.tick_params(length=0)
    a = ax[1]; C = D["checks2"]["groove-160"]; names = [k for k in C if isinstance(C[k], dict)]
    for i, k in enumerate(names):
        a.plot([C[k]["h2c"], C[k]["h2w"]], [i, i], color=AXIS, lw=1.5, zorder=1); a.plot(C[k]["h2c"], i, "o", color=BLUE, ms=8, label="Average" if not i else None); a.plot(C[k]["h2w"], i, "o", color=ORANGE, ms=8, label="Worst point" if not i else None)
    lab = {"groove limit +2 mm": "grooves 2 mm deeper", "groove limit -2 mm": "grooves 2 mm shallower", "BL -10 %": "motor 10 % weaker", "grooves filled": "grooves filled, not re-tuned"}
    a.set_yticks(range(len(names)), [lab.get(k, k) for k in names]); a.invert_yaxis(); a.set_title("Grooved 160 mm horn: 2nd harmonic (dB)"); a.legend(loc="lower left"); a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0)
    f.tight_layout(); save(f, "front-and-build.png")


if __name__ == "__main__":
    {"draw": draw, "restore": restore}[sys.argv[1]]()
