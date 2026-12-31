#!/usr/bin/env python3
"""Figures for docs/research/throat-lobes.md, from the committed data only.

    python/.venv/bin/python scripts/search/throat_lobes_figures.py

Needs a release horn-cli (it rebuilds the two walls). Balloons: docs/research/throat-lobes-balloons.json.
Search record: docs/research/throat-lobes-evidence.json."""
import io
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
import pinch_study as ps  # noqa: E402

DOC = ps.ROOT / "docs" / "research"
IMG = ps.ROOT / "docs" / "images" / "throat-lobes"
INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SMOOTH, LOBES = "#eb6834", "#257de0"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 11, "axes.titlecolor": INK, "axes.titlelocation": "left", "savefig.dpi": 160})


def wall(d):
    m = ps.geometry.bem_mesh(d, "quick", sizes=[1.3, 3.2, 40, 60])
    dep = m["depth"]
    v, t, tg = np.array(m["mesh"]["vertices"]), np.array(m["mesh"]["triangles"]), np.array(m["mesh"]["tags"])
    c, z = v[t].mean(1), v[t][:, :, 2]
    W, H = d["rim"]["width"] / 2, d["rim"]["height"] / 2
    keep = (z.max(1) <= dep + 1e-6) & (z.min(1) >= -1e-6) & (tg != 2) & (np.abs(c[:, 0]) <= W) & (np.abs(c[:, 1]) <= H) & ~(np.ptp(z, axis=1) < 1e-9)
    return v, t[keep], t[tg == 2], dep


def render(d, px=900, zoom=1.0, square=False, ss=2):
    v, t, th, dep = wall(d)
    W, H = d["rim"]["width"] / 2, d["rim"]["height"] / 2
    if square:
        W = H = min(W, H)
    f = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, t[:, k], f)
    vn[np.abs(v[:, 0]) < 1e-6, 0] = 0
    vn[np.abs(v[:, 1]) < 1e-6, 1] = 0
    n = vn[t].mean(1)
    n /= np.linalg.norm(n, axis=1)[:, None] + 1e-12
    n = -n if n[:, 2].mean() < 0 else n
    L = np.array([-.42, .5, .62]) / np.linalg.norm([-.42, .5, .62])
    w, h = int(px * ss), int(px * H / W * ss)
    sc = w / 2 / W * zoom * .985
    im = Image.new("RGB", (w, h), (255, 255, 255))
    dr, items = ImageDraw.Draw(im), []
    sgn = np.sign([v[np.argmax(np.abs(v[:, 0])), 0], v[np.argmax(np.abs(v[:, 1])), 1]])
    for sx in (1, -1):
        for sy in (1, -1):
            p = v[:, :2] * [sx, sy] * (900 / (dep + 900 - v[:, 2]))[:, None]
            p = np.stack([w / 2 + p[:, 0] * sc, h / 2 - p[:, 1] * sc], 1)
            q = sgn * [sx, sy]
            g = .12 + .9 * (.5 + .5 * (n * [q[0], q[1], 1] @ L)) ** 1.5
            zc = v[t][:, :, 2].mean(1)
            items += [(zc[i], p[t[i]], g[i]) for i in range(len(t))] + [(-1, p[a], -1) for a in th]
    for _, p, g in sorted(items, key=lambda a: a[0]):
        c = (28, 30, 34) if g < 0 else tuple(int(min(255, x * g)) for x in (222, 226, 232))
        dr.polygon([tuple(a) for a in p], fill=c, outline=c)
    return im.resize((w // ss, h // ss), Image.LANCZOS)


def section(d, frac):
    v, t, _, dep = wall(d)
    P = []
    for tri in v[t]:
        z = tri[:, 2] - frac * dep
        for i in range(3):
            a, b = i, (i + 1) % 3
            if z[a] * z[b] < 0:
                P.append(tri[a] + (tri[b] - tri[a]) * z[a] / (z[a] - z[b]))
    P = np.array(P)[:, :2]
    an = np.arctan2(P[:, 1], P[:, 0])
    o = np.argsort(an)
    th = np.linspace(0, 2 * np.pi, 361)
    R = np.interp(np.arctan2(np.abs(np.sin(th)), np.abs(np.cos(th))), an[o], np.hypot(*P[o].T))
    return R * np.cos(th), R * np.sin(th)


def save(fig, name):
    fig.savefig(IMG / name, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(name)


def freq_axis(a, lo=1100, hi=17700):
    a.set_xscale("log")
    a.set_xlim(lo, hi)
    a.xaxis.set_major_locator(matplotlib.ticker.FixedLocator([2000, 4000, 8000, 16000]))
    a.xaxis.set_major_formatter(lambda x, _: f"{x/1000:g} kHz")
    a.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())


def main():
    IMG.mkdir(parents=True, exist_ok=True)
    D = json.loads((DOC / "wall-sculpting-results.json").read_text())
    B = json.loads((DOC / "throat-lobes-balloons.json").read_text())
    ds, dl = D["smooth"]["design"], D["bumps"]["design"]

    fig, ax = plt.subplots(1, 3, figsize=(12, 3.2), gridspec_kw=dict(width_ratios=[1.722, 1.722, 1], wspace=.05))
    for a, im, t in zip(ax, (render(ds), render(dl), render(dl, 700, 2.4, True)), ("Best smooth horn", "Throat lobes", "Close-up of the throat")):
        a.imshow(np.asarray(im)); a.set_axis_off(); a.set_title(t)
    save(fig, "shape.png")

    fig, ax = plt.subplots(1, 4, figsize=(12, 3.3))
    for a, q in zip(ax, (.1, .2, .35, .5)):
        for d, c, l in ((ds, SMOOTH, "Smooth"), (dl, LOBES, "Lobes")):
            a.plot(*section(d, q), color=c, lw=2, label=l)
        a.set_aspect("equal"); a.set_title(f"{q * dl['depth']:.0f} mm from the exit"); a.grid(color=GRID, lw=.6); a.tick_params(length=0)
        a.set_axisbelow(True)
    ax[0].set_ylabel("mm")
    ax[0].legend(frameon=False, labelcolor=INK, loc="upper left", bbox_to_anchor=(-.05, -.12), ncol=2)
    fig.tight_layout()
    save(fig, "sections.png")

    names = (("flat", "Flat wavefront"), ("diverging", "Diverging, 10°"), ("edge-weak", "Half velocity at the edge"))
    f = np.array(D["smooth"]["freqs"])
    fig, ax = plt.subplots(2, 3, figsize=(12, 5.6), sharex=True, sharey="row")
    for j, (k, t) in enumerate(names):
        for i, (p, tgt) in enumerate(((0, 90), (4, 60))):
            a = ax[i, j]
            a.axhline(tgt, color=SOFT, lw=1, ls=(0, (4, 3)))
            for r, c, l in (("smooth", SMOOTH, "Smooth"), ("bumps", LOBES, "Lobes")):
                y = np.array(D[r]["scores"][k]["beamwidth"], float)[:, p]
                a.plot(f, y, color=c, lw=2, marker="o", ms=3.5, label=l)
            a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0); freq_axis(a)
            a.set_ylim(30, 150 if i == 0 else 130)
        ax[0, j].set_title(t)
    ax[0, 0].set_ylabel("Horizontal −6 dB beamwidth (°)"); ax[1, 0].set_ylabel("Vertical −6 dB beamwidth (°)")
    ax[0, 0].text(1150, 92, "target", color=SOFT, fontsize=9)
    ax[0, 0].legend(frameon=False, labelcolor=INK, loc="upper right")
    fig.tight_layout()
    save(fig, "beamwidth.png")

    th = np.array(B["theta"])
    fig, ax = plt.subplots(2, 3, figsize=(12, 5.6), sharex=True, sharey=True)
    cm = matplotlib.colors.LinearSegmentedColormap.from_list("b", ["#ffffff", "#cce3fd", "#84b9f3", "#257de0", "#0e3d7e"])
    for j, (k, t) in enumerate(names):
        for i, r in enumerate(("smooth", "bumps")):
            a = ax[i, j]
            Z = np.array(B[r][k])[:, 0]                          # frequency x angle, horizontal plane
            m = th <= 90
            y = np.r_[-th[m][::-1], th[m][1:]]
            Z = np.c_[Z[:, m][:, ::-1], Z[:, m][:, 1:]].T
            im = a.contourf(f, y, np.clip(Z, -24, 0), levels=np.arange(-24, 1, 3), cmap=cm)
            a.contour(f, y, Z, levels=[-6], colors=[INK], linewidths=1.4, linestyles="solid")
            for s in (-45, 45):
                a.axhline(s, color=SOFT, lw=1, ls=(0, (4, 3)))
            freq_axis(a); a.tick_params(length=0); a.set_yticks([-90, -45, 0, 45, 90])
            if i == 0:
                a.set_title(t)
        ax[0, 0].set_ylabel("Smooth: angle (°)"); ax[1, 0].set_ylabel("Lobes: angle (°)")
    cb = fig.colorbar(im, ax=ax, shrink=.8, pad=.015); cb.set_label("dB re on axis; black line is −6 dB", color=SOFT); cb.outline.set_visible(False)
    save(fig, "horizontal-beam.png")
    story(dl)


def story(final):
    """How the search got there: folds, first search, lineage, checks, and where the bumps sit."""
    E = json.loads((DOC / "throat-lobes-evidence.json").read_text())
    P = json.loads((DOC / "throat-pinch-results.json").read_text())["horns"]

    fig, a = plt.subplots(figsize=(7.5, 3.6))
    a.axhspan(-.15, .15, color=GRID, lw=0)
    a.text(4.35, -.1, "noise", color=SOFT, fontsize=9, ha="right")
    for (b, l), c in zip((("rect", "310 × 180 mm, 1 in"), ("square", "300 × 300 mm, 1 in"), ("square2in", "300 × 300 mm, 2 in")), (LOBES, SMOOTH, "#23876d")):
        a.plot([q["best_J"] - P[b]["best_smooth_J"] for q in P[b]["by_fold_depth"]], color=c, lw=2, marker="o", label=l)
    a.set_xticks(range(5), ["under 5 %\nor bulging", "5–15 %", "15–25 %", "25–35 %", "over 35 %"])
    a.set_xlabel("Deepest fold, share of local radius"); a.set_ylabel("Extra error score J"); a.set_title("Folds never beat the best smooth horn")
    a.legend(frameon=False, labelcolor=INK); a.tick_params(length=0)
    save(fig, "fold-depth.png")

    F = E["first_search"]
    fig, ax = plt.subplots(3, 4, figsize=(12, 7.6), gridspec_kw=dict(height_ratios=[1, 1, 1.1], hspace=.25))
    for j, b in enumerate(F):
        for i, (k, l, v) in enumerate((("smooth", "smooth", "knobs"), ("bumps", "bumps", "full"))):
            ax[i, j].imshow(np.asarray(render(F[b]["designs"][k], 600))); ax[i, j].set_axis_off()
            ax[i, j].set_title((F[b]["horn"].replace(" x ", " × ") + "\n" if i == 0 else "") + f"{l}, J {F[b]['validated'][v]['J']:.2f}")
        a = ax[2, j]
        for k, c, l in (("knobs", SMOOTH, "Profile only"), ("rings", "#23876d", "+ rings"), ("full", LOBES, "+ rings and lobes")):
            y = np.minimum.accumulate(F[b]["solves"][k])
            a.plot(np.arange(1, len(y) + 1), y, color=c, lw=2, label=l)
        a.grid(axis="y", color=GRID, lw=.6); a.tick_params(length=0); a.set_xlabel("Candidates solved")
    ax[2, 0].set_ylabel("Best J so far (search mesh)"); ax[2, 0].legend(frameon=False, labelcolor=INK, fontsize=9)
    save(fig, "first-search.png")

    C = E["candidates"]
    line = ("smooth, final", "lobes, tuned to a flat driver", "lobes, three drivers", "lobes, top octave, round 3", "lobes, final")
    fig, ax = plt.subplots(2, 5, figsize=(12, 5.4), gridspec_kw=dict(height_ratios=[1.35, 1], hspace=.12))
    names = ("Smooth", "1. Flat driver", "2. Three drivers", "3. Top octave", "4. Final")
    for j, (n, l) in enumerate(zip(line, names)):
        ax[0, j].imshow(np.asarray(render(C[n]["design"], 500, 2.4, True))); ax[0, j].set_axis_off(); ax[0, j].set_title(l)
        y = [C[n]["scores"]["8k"][s]["J"] for s in ("flat", "diverging", "edge-weak")]
        a = ax[1, j]
        a.bar(range(3), y, width=.62, color=SMOOTH if j == 0 else LOBES)
        for x, q in enumerate(y):
            a.text(x, q + .15, f"{q:.1f}", ha="center", color=INK, fontsize=9)
        a.set_ylim(0, 10.5); a.set_xticks(range(3), ["flat", "diverg.", "edge-w."]); a.tick_params(length=0)
        if j:
            a.set_yticks([]); a.spines["left"].set_visible(False)
    ax[1, 0].set_ylabel("J, 1.1–17.7 kHz")
    save(fig, "lineage.png")

    fig, ax = plt.subplots(1, 3, figsize=(12, 2.9), sharex=True, sharey=True)
    rows = (("smooth, final", "8k", "Smooth"), ("lobes, final", "8k", "Lobes"), ("lobes, final", "4.3k", "Lobes, coarser mesh"),
            ("lobes, final, 10 % shallower", "8k", "Bumps 10 % shallower"), ("lobes, final, 10 % deeper", "8k", "Bumps 10 % deeper"))
    for a, (s, l) in zip(ax, (("flat", "Flat wavefront"), ("diverging", "Diverging, 10°"), ("edge-weak", "Half velocity at the edge"))):
        a.axvline(C["smooth, final"]["scores"]["8k"][s]["J"], color=SMOOTH, lw=1, ls=(0, (4, 3)))
        for i, (n, m, _) in enumerate(rows):
            q = C[n]["scores"][m][s]["J"]
            a.plot(q, i, "o", color=LOBES if i else SMOOTH, ms=8); a.text(q + .12, i, f"{q:.2f}", va="center", color=INK, fontsize=9)
        a.set_title(l); a.set_xlabel("J (lower is better)"); a.grid(axis="y", color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0)
    ax[0].set_yticks(range(5), [r[2] for r in rows]); ax[0].invert_yaxis(); ax[0].set_xlim(4.5, 9)
    fig.tight_layout()
    save(fig, "checks.png")

    fig, a = plt.subplots(figsize=(8, 3.8))
    hs = (0, 2, 4, 6, 8, 10)
    top = max(abs(q["amount"]) for q in final["sculpt"])
    for q in final["sculpt"]:
        a.scatter(q["position"] * 100, hs.index(q["harmonic"]) + (.17 if q["width"] < .09 else -.17), s=420 * abs(q["amount"]) / top,
                  color=LOBES if q["amount"] > 0 else SMOOTH, lw=0)
    a.set_yticks(range(6), ["rings"] + [f"{h}-fold" for h in hs[1:]]); a.set_xlabel("Centre of the bump, % of depth from the exit")
    a.grid(color=GRID, lw=.6); a.set_axisbelow(True); a.tick_params(length=0); a.set_xlim(0, 95)
    a.set_title(f"The 59 bumps: area shows size (largest {100 * top:.0f} % of radius)\nblue positive, orange negative; upper row narrow, lower row wide")
    save(fig, "bumps.png")


if __name__ == "__main__":
    main()
