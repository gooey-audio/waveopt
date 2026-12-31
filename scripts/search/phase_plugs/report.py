"""Collect the phase-plug runs into docs/research/phase-plugs-results.json and draw docs/images/phase-plugs.

    report.py collect   from runs/ (needs the runs)
    report.py draw      from the committed JSON only"""
import json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
FILE = ROOT / "docs" / "research" / "phase-plugs-results.json"
IMG = ROOT / "docs" / "images" / "phase-plugs"
BANDS = ((800, 1600), (1600, 4000), (4000, 9500))
SHARES = ("passage", "horn", "outside", "chamber", "total")
KEYS = ("J2", "ripple", "pat", "low", "sens", "h2c", "h3c", "h2w", "gd", "gd_dev", "width", "beam", "evals", "seed")


def rnd(o, n=4):
    if isinstance(o, float): return None if o != o else round(o, n)
    if isinstance(o, dict): return {k: rnd(v, n) for k, v in o.items()}
    return [rnd(v, n) for v in o] if isinstance(o, list) else o


def collect():
    J = lambda p: json.loads((ROOT / "runs" / p).read_text())
    out = dict(note="h2c, h3c: 2nd and 3rd harmonic change in dB against the same driver in a flat front, averaged over 300-1400 Hz with reductions past 25 and 35 dB not counted. h2w: the worst 2nd. gd, gd_dev: delay and its spread, mm. x: knobs of mid_horn/study.py build().", cone={}, first_probe={}, first_round={}, compression_driver=[])
    curve = ("x", "f", "on", "a45", "fb", "h2f", "h3f", "outline")
    for d in (160, 220):
        for s in (1, 2):
            out["cone"][f"plug-{d}-{s}"] = {k: v for k, v in J(f"mid-horn/round2-smooth-{d}-{s}.json").items() if k in KEYS + curve}
            out["cone"][f"control-{d}-{s}"] = J(f"phase-plugs/control-{d}-{s}.json")
    out["cone"]["open-160-1"] = {k: v for k, v in J("mid-horn/round2-open-160-1.json").items() if k in KEYS + curve}
    out["ablation"] = {k: {n: {a: b for a, b in r.items() if a in KEYS + ("rim", "gap", "chamber", "choke", "nose", "plug", "error")} for n, r in v.items()} for k, v in J("phase-plugs/ablate.json").items()}
    out["checks"] = {"plug-160-2": J("mid-horn/checks2-smooth-160.json")} | {f"control-{k}": J(f"phase-plugs/check3d-control-{k}.json") for k in ("160-2", "220-1")}
    V = J("mid-horn/verify.json")
    out["first_round"] = {k: dict(tuned={a: V[k]["final"][a] for a in ("ripple", "pat", "low", "h2", "h3")}, plug_removed={a: V[k]["variants"]["plug removed"][a] for a in ("ripple", "pat", "low", "h2", "h3")}) for k in V if "plug removed" in V[k].get("variants", {})}
    C = J("shape-probes/chamber.json")
    out["first_probe"] = dict(fb=C["fb"], rows=[{k: r[k] for k in ("arm", "x", "J", "h2", "h3", "ripple", "choke", "chamber", "horn", "plug", "mouth")} for r in C["rows"]], **{a: {k: C[a][k] for k in ("x", "J", "h2", "h3", "ripple", "h2_total", "h3_total", "choke", "chamber", "horn", "plug", "mouth")} for a in ("open", "chamber")})
    for c in J("shape-probes/driver_air.json"):
        out["compression_driver"].append(dict(name=c["name"], args=c["args"], excursion_800_mm=c["rows"][0]["x_mm"], percent={q: [100 * float(np.sqrt(np.mean([r[q][0] ** 2 + r[q][1] ** 2 for r in c["rows"] if lo <= r["f"] <= hi]))) for lo, hi in BANDS] for q in SHARES}))
    FILE.write_text(json.dumps(rnd(out), separators=(",", ":")) + "\n"); print(FILE, FILE.stat().st_size // 1000, "kB")


def draw():
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    BLUE, ORANGE, GREEN, GOLD = "#257de0", "#eb6834", "#23876d", "#c98a00"
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titlesize": 11, "axes.titlecolor": INK, "axes.titlelocation": "left", "savefig.dpi": 150, "legend.frameon": False, "legend.labelcolor": INK, "legend.fontsize": 9})
    IMG.mkdir(parents=True, exist_ok=True); D = json.loads(FILE.read_text()); C = D["cone"]

    def grid(a): a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0)
    def logf(a, t):
        a.set_xscale("log"); a.set_xticks(t, [f"{q} Hz" if q < 1000 else f"{q/1000:g} kHz" for q in t]); a.minorticks_off()
    def save(f, n): f.savefig(IMG / n, bbox_inches="tight", facecolor="white"); plt.close(f); print(n)
    best = lambda kind: min((C[f"{kind}-160-{s}"] for s in (1, 2)), key=lambda m: m["J2"])
    three = (("Open horn", C["open-160-1"], ORANGE), ("Chamber, no plug", best("control"), GREEN), ("Chamber and plug", best("plug"), BLUE))

    f, ax = plt.subplots(2, 3, figsize=(12, 7), gridspec_kw=dict(height_ratios=[1, 1.1], hspace=.25))
    for a, (n, m, c) in zip(ax[0], three):
        for i, l in enumerate(m["outline"]):          # the cabinet with the horn cut into it, then the plug
            l = np.array(l)
            for s in (1, -1): a.fill(s * l[:, 0], l[:, 1], color=c if i else "#c9ced6", lw=0)
        a.set_aspect("equal"); a.set_ylim(-235, 8); a.set_xlim(-285, 285); a.set_axis_off(); a.set_title(n)
    for n, m, c in three:
        fr = np.array(m["f"]); k = fr <= 1400
        ax[1, 0].plot(fr[k], np.array(m["on"])[k], color=c, lw=2, label=n)
        for a, h in ((ax[1, 1], "h2f"), (ax[1, 2], "h3f")): a.plot(m["fb"], m[h], color=c, lw=2)
    for a, t in zip(ax[1], ("Level at 2.83 V, 1 m (dB)", "2nd harmonic, change (dB)", "3rd harmonic, change (dB)")): a.set_title(t); logf(a, (300, 500, 800, 1400)); grid(a)
    ax[1, 0].legend(); ax[1, 0].set_ylim(98, 114); ax[1, 1].set_ylim(-45, 10); ax[1, 2].set_ylim(-70, 10)
    save(f, "designs.png")

    f, ax = plt.subplots(1, 3, figsize=(12, 3.5), sharex=True)
    for (key, rows), c, l in zip(D["ablation"].items(), (BLUE, "#84b9f3", GREEN, "#8cc7b5"), ("160 mm, run 1", "160 mm, run 2", "220 mm, run 1", "220 mm, run 2")):
        P = [(0, rows["plug removed"])] + sorted((r["rim"], r) for n, r in rows.items() if (n.startswith("rim") or n == "as tuned") and "error" not in r)
        for a, h in zip(ax, ("h2c", "h3c", "h2w")): a.plot([p[0] * 100 for p in P], [p[1][h] for p in P], color=c, lw=2, marker="o", ms=4, label=l)
    for a, t in zip(ax, ("2nd harmonic, average (dB)", "3rd harmonic, average (dB)", "2nd harmonic, worst point (dB)")): a.set_title(t); a.set_xlabel("Plug radius, % of cone radius (0: removed)"); grid(a)
    ax[0].legend(); f.tight_layout(); save(f, "plug-size.png")

    Q = D["first_probe"]; f, ax = plt.subplots(1, 3, figsize=(12, 3.5))
    for a, h in zip(ax, ("h2_total", "h3_total")):
        for n, k, c in (("Best open horn", "open", ORANGE), ("Tuned chamber and plug", "chamber", BLUE)): a.plot(Q["fb"], Q[k][h], color=c, lw=2, label=n)
        a.axvline(500, color=SOFT, lw=1, ls=(0, (4, 3))); logf(a, (300, 500, 800, 1500)); grid(a); a.set_title(f"{h[1]}{'nd' if h[1] == '2' else 'rd'} harmonic, change (dB)")
    ax[0].legend(); ch = [r for r in Q["rows"] if r["arm"] == "chamber"]
    for n, t, c in (("No plug", lambda r: r["plug"] == 0, GREEN), ("Plug", lambda r: r["plug"] > 0, BLUE)):
        r = [q for q in ch if t(q)]; ax[2].scatter([q["h2"] for q in r], [q["h3"] for q in r], s=16, color=c, alpha=.7, lw=0, label=f"{n} ({len(r)} solves)")
    ax[2].set_title("Every chamber solved"); ax[2].set_xlabel("2nd harmonic, average (dB)"); ax[2].set_ylabel("3rd, average (dB)"); ax[2].legend(); grid(ax[2]); f.tight_layout(); save(f, "first-probe.png")

    want = (("1.4 in driver, OS horn", "35 mm passage"), ("1.4 in, passage 12 mm", "12 mm passage"), ("1.4 in, passage 60 mm", "60 mm passage"), ("1.4 in, slots x1.6", "Slots 1.6× area"), ("1.4 in, slots x0.6", "Slots 0.6× area"), ("1.4 in, fast start", "Fastest flare"), ("1.4 in, slow start", "Slowest flare"))
    by = {c["name"]: c for c in D["compression_driver"]}; f, ax = plt.subplots(1, 3, figsize=(12, 3.4), sharey=True)
    for i, (a, t) in enumerate(zip(ax, ("0.8–1.6 kHz", "1.6–4 kHz", "4–9.5 kHz"))):
        y = [by[k]["percent"]["total"][i] for k, _ in want]
        a.barh(range(len(want)), y, color=[SOFT] + [BLUE] * 4 + [ORANGE] * 2, height=.62)
        for j, v in enumerate(y): a.text(v + .015, j, f"{v:.2f}", va="center", color=INK, fontsize=9)
        a.set_title(t); a.set_xlim(0, 1.35); a.set_xlabel("2nd harmonic at 100 dB, 1 m (%)"); a.tick_params(length=0)
    ax[0].set_yticks(range(len(want)), [n for _, n in want]); ax[0].invert_yaxis(); f.tight_layout(); save(f, "compression-driver.png")


if __name__ == "__main__":
    {"collect": collect, "draw": draw}[sys.argv[1]]()
