"""Collect the wide-band runs into docs/research/phase-plugs-band-results.json and draw their figure.

    band_report.py collect   from runs/phase-plugs (needs the runs)
    band_report.py draw      from the committed JSON only"""
import glob, json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
RUNS, FILE, IMG = ROOT / "runs/phase-plugs", ROOT / "docs/research/phase-plugs-band-results.json", ROOT / "docs/images/phase-plugs"
SCORES = ("J", "J_search", "ripple", "pat", "low", "top", "sens", "dip", "tilt", "gd_dev")


def rnd(o):
    if isinstance(o, float): return None if o != o else round(o, 3)
    if isinstance(o, dict): return {k: rnd(v) for k, v in o.items()}
    return [rnd(v) for v in o] if isinstance(o, list) else o


def collect():
    out = dict(note="J: lower is better, throat.py measure(). arm none: plain wall; wavy: wall free to bulge, no plug; plug. search: independent starts (grid 20 or 32 frequencies while searching). rescored: every horn again on one 10 Hz grid, the numbers to compare. refined: the best two known designs per arm, 100 more solves each. x: the knobs of throat.py dims().", search=[], refined={}, checks={})
    for p in sorted(glob.glob(str(RUNS / "band*-*.json"))):
        m = json.loads(Path(p).read_text())
        if "x" in m: out["search"].append({k: m[k] for k in ("driver", "arm", "depth", "hi", "seed", "evals", "x") + SCORES} | dict(grid=32 if "band32" in p else 20))
        else: out["checks"][Path(p).stem] = {k: ({a: b for a, b in v.items() if a in SCORES + ("error",)} if isinstance(v, dict) else v) for k, v in m.items()}
    for p in sorted(glob.glob(str(RUNS / "polish-*.json"))):
        m = json.loads(Path(p).read_text()); n = Path(p).stem[7:]
        if "x" in m: out["refined"][n] = {k: m[k] for k in ("driver", "arm", "depth", "hi", "evals", "x", "dims", "width", "f", "win", "outline") + SCORES} | dict(a45=[r[6] - r[0] for r in m["lv"]])
        else: out["checks"][n] = {k: ({a: b for a, b in v.items() if a in SCORES + ("error",)} if isinstance(v, dict) else v) for k, v in m.items()}
    out["rescored"] = json.loads((RUNS / "rescored.json").read_text())
    FILE.write_text(json.dumps(rnd(out), separators=(",", ":")) + "\n"); print(FILE, FILE.stat().st_size // 1000, "kB")


def draw():
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    ARMS = (("none", "Plain wall, no plug", "#eb6834"), ("wavy", "Shaped wall, no plug", "#23876d"), ("plug", "Plug", "#257de0"))
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titlesize": 11, "axes.titlecolor": INK, "axes.titlelocation": "left", "savefig.dpi": 150, "legend.frameon": False, "legend.labelcolor": INK, "legend.fontsize": 9})
    D = json.loads(FILE.read_text()); R = D["refined"]
    S = D["rescored"]          # every horn on one 10 Hz grid
    best = lambda a, hi: R[min((n[7:] for n, m in S.items() if n.startswith("polish") and (m["driver"], m["arm"], m["hi"]) == ("8", a, hi)), key=lambda n: S["polish-" + n]["J"])]
    def grid(a): a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0)
    def save(f, n): f.savefig(IMG / n, bbox_inches="tight", facecolor="white"); plt.close(f); print(n)

    f, ax = plt.subplots(2, 3, figsize=(12, 7), gridspec_kw=dict(height_ratios=[1, 1.15], hspace=.0))
    for a, (n, t, c) in zip(ax[0], ARMS):
        for i, l in enumerate(best(n, 2600)["outline"]):
            l = np.array(l)
            for s in (1, -1): a.fill(s * l[:, 0], l[:, 1], color=c if i else "#c9ced6", lw=0)
        a.set_aspect("equal"); a.set_ylim(-235, 8); a.set_xlim(-285, 285); a.set_axis_off(); a.set_title(t)
    for n, t, c in ARMS:
        m = best(n, 2600); fr = np.array(m["f"]) / 1000
        ax[1, 0].plot(fr, m["win"], color=c, lw=2, label=t); ax[1, 1].plot(fr, m["a45"], color=c, lw=2)
    ax[1, 0].set_title("Level, 0–30°, 2.83 V, 1 m (dB)"); ax[1, 0].legend(loc="lower center", bbox_to_anchor=(.42, 0)); ax[1, 1].set_title("45° against on axis (dB)"); ax[1, 1].axhline(-6, color=SOFT, lw=1, ls=(0, (4, 3))); ax[1, 1].set_ylim(-15, 0)
    for a in ax[1, :2]: a.set_xticks([.3, 1, 1.5, 2, 2.6]); a.set_xlabel("kHz"); grid(a)
    a = ax[1, 2]; tops = (1400, 1800, 2200, 2600)
    for k, (n, t, c) in enumerate(ARMS):
        for i, hi in enumerate(tops):
            J = [m["J"] for m in S.values() if (m["driver"], m["arm"], m["depth"], m["hi"]) == ("8", n, 160, hi)]
            if J: a.scatter([i + .22 * (k - 1)] * len(J), np.minimum(J, 7), s=34, color=c, alpha=.85, lw=0)
    a.set_xticks(range(4), [f"{t/1000:g}" for t in tops]); a.set_xlabel("Top of the band, kHz"); a.set_ylim(-2, 7.3); a.set_title("Every tuned horn, score (lower is better)", fontsize=10); grid(a)
    save(f, "wide-band.png")


if __name__ == "__main__":
    {"collect": collect, "draw": draw}[sys.argv[1]]()
