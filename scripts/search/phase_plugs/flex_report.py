"""Collect the bending-cone runs into docs/research/phase-plugs-flex-results.json and draw their figure.

    flex_report.py collect   from runs/phase-plugs (needs the runs)
    flex_report.py draw      from the committed JSON only"""
import json, sys
import numpy as np
from band_report import IMG, ROOT, RUNS, rnd

FILE = ROOT / "docs/research/phase-plugs-flex-results.json"
ARMS = (("none", "Plain wall, no plug", "#eb6834"), ("wavy", "Shaped wall, no plug", "#23876d"), ("plug", "Plug", "#257de0"))


def collect():
    J = lambda n: json.loads((RUNS / n).read_text()); C = J("cones.json")
    judge = {s: {c: {k: v for k, v in r.items() if k not in ("win", "f")} for c, r in o.items()} for s, o in J("flex-judge.json").items()}
    tuned = {p.stem[5:]: {k: v for k, v in json.loads(p.read_text()).items() if k != "secs"} for p in sorted(RUNS.glob("flex-*-[0-9].json"))}
    loud = {p.stem[5:]: {k: v for k, v in json.loads(p.read_text()).items() if k != "secs"} for p in sorted(RUNS.glob("loud-*-[0-9].json"))}
    checks = dict(tolerance=J("flexrobust.json"), **{p.stem: json.loads(p.read_text()) for p in sorted([*RUNS.glob("flex-*-3d.json"), *RUNS.glob("loud-*-3d.json")])})
    six = {p.stem: {k: v for k, v in json.loads(p.read_text()).items() if k != "secs"} for p in sorted([*RUNS.glob("flex6-*-[0-9].json"), *RUNS.glob("loud6-*-[0-9].json")])}
    C6 = J("cones6.json") if (RUNS / "cones6.json").exists() else None
    FILE.write_text(json.dumps(rnd(dict(note="J: lower is better, throat.py measure(). cones: fits to the 8NSM64 data sheet, best first. not_retuned: section 3's horns on cones that bend. tuned: searched on three cones (seen: fit 1, E -25 %, E +25 %), judged also on four others (unseen), 10 Hz grid. loud: the same search with GOAL=loud, where seen, unseen and J_search are that goal and cones holds the usual J. unplugged: plug-free searches started from the loud plugged horns, opening held at 140 mm or more. six_inch: the same for the 6NSM51, 120 mm deep, 400-3400 Hz.",
        cones=dict(f=C["f"], spl=C["spl"], ohm=C["ohm"], fits=C["cones"]), not_retuned=judge, tuned=tuned, loud=loud, checks=checks, unplugged=J("unplug.json"), six_inch=dict(cones=C6, runs=six, checks=dict(tolerance=J("flexrobust6.json"), **{p.stem: json.loads(p.read_text()) for p in sorted(RUNS.glob("flex6-*-3d.json"))})))), separators=(",", ":")) + "\n"); print(FILE, FILE.stat().st_size // 1000, "kB")


def draw():
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titlesize": 11, "axes.titlecolor": INK, "axes.titlelocation": "left", "savefig.dpi": 150, "legend.frameon": False, "legend.labelcolor": INK, "legend.fontsize": 9})
    D = json.loads(FILE.read_text()); every = [*D["tuned"].values(), *D["loud"].values()]
    best = {a: min((m for m in D["loud"].values() if m["arm"] == a), key=lambda m: m["seen"] + m["unseen"]) for a, _, _ in ARMS}
    def grid(a): a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0)
    f, ax = plt.subplots(2, 3, figsize=(12, 6.6), gridspec_kw=dict(height_ratios=[1, 1.15], hspace=.05))
    for a, (n, t, c) in zip(ax[0], ARMS):
        for i, l in enumerate(best[n]["outline"]):
            l = np.array(l)
            for s in (1, -1): a.fill(s * l[:, 0], l[:, 1], color=c if i else "#c9ced6", lw=0)
        a.set_aspect("equal"); a.set_ylim(-235, 8); a.set_xlim(-285, 285); a.set_axis_off(); a.set_title(t)
    a = ax[1, 0]; x = np.array(D["cones"]["f"]) / 1000; a.plot(x, D["cones"]["spl"], color=INK, lw=2, label="Data sheet"); a.plot(x, D["cones"]["fits"][0]["spl"], color="#8a63c9", lw=2, label="Bending cone, best fit")
    a.set_title("The driver alone (dB)"); a.legend(loc="lower left"); a.set_xticks([1, 2, 3]); a.set_xlabel("kHz"); grid(a)
    a = ax[1, 1]
    for n, t, c in ARMS:
        W = np.array(list(best[n]["win"].values())); q = np.array(best[n]["f"]) / 1000; a.fill_between(q, W.min(0), W.max(0), color=c, alpha=.18, lw=0); a.plot(q, best[n]["win"]["fit 1"], color=c, lw=2, label=t)
    a.set_title("Level, 0–30°, over seven cones (dB)"); a.legend(loc="lower center"); a.set_xticks([.3, 1, 1.5, 2, 2.6]); a.set_xlabel("kHz"); a.set_ylim(94, 114); grid(a)
    a = ax[1, 2]
    for k, (n, t, c) in enumerate(ARMS):
        for i, hi in enumerate((2200, 2600)):
            for j, m in enumerate(q for q in every if q["arm"] == n and q["hi"] == hi):
                F = np.array(m["f"]); L = [np.mean(np.array(w)[F >= 1200]) for w in m["win"].values()]; u = i + .27 * (k - 1) + .055 * (j - 1.5)
                a.plot([u, u], [min(L), max(L)], color=c, lw=2, alpha=.45); a.scatter([u], [np.mean(L)], s=36, color=c, lw=0, zorder=3)
    a.set_xticks((0, 1), ("2.2", "2.6")); a.set_xlabel("Top of the band, kHz"); a.set_xlim(-.5, 1.5); a.set_title("Every horn: level, 1.2 kHz to top (dB)", fontsize=10); grid(a)
    f.savefig(IMG / "bending-cone.png", bbox_inches="tight", facecolor="white"); print("bending-cone.png")


if __name__ == "__main__": {"collect": collect, "draw": draw}[sys.argv[1]]()
