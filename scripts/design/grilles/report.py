"""PDF design sheets from exported STL views and native BEM results."""

import csv
import sys
import textwrap
from pathlib import Path

import matplotlib as mpl
from PIL import Image

mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from model import outline, oval, solid
from results import FINAL, load, metrics, widths

root = Path(sys.argv[1])
(root / "sheets").mkdir(exist_ok=True)
ink, teal, orange, gray, paper = "#132D39", "#007A75", "#C44F1E", "#647583", "#F8F8F4"
mpl.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.edgecolor": "#A4B2B7",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.labelcolor": ink,
        "text.color": ink,
        "xtick.color": gray,
        "ytick.color": gray,
        "axes.facecolor": paper,
        "pdf.fonttype": 42,
    }
)
names = [g.family for g in FINAL]
rows = {
    (r["tier"], r["design"].split("-")[0]): r
    for r in csv.DictReader((root / "summary.csv").open())
}
data = {
    tier: {p.stem.split("-")[0]: load(p) for p in (root / tier).glob("*.npz")}
    for tier in ["full", "octave"]
}
bare = data["octave"]["Bare"]
f = bare.freqs / 1000
ctrl = widths(bare)[0]
notes = {
    "Willow": (
        "Leaf veins",
        "The central spine carries four pairs of diagonal ribs. It has the most ribs and gives broad coverage in both planes. Watch floor and ceiling reflections.",
    ),
    "Iris": (
        "Suspended eye",
        "Four diagonal ties support a ring above the piston. A large opening keeps the center clear. The response is close to Willow with fewer ribs.",
    ),
    "Manta": (
        "Swept fins",
        "Two swept bridges connect opposing fins. This is the best starting point for wide horizontal coverage with less vertical expansion.",
    ),
    "Lotus": (
        "Six petals",
        "A continuous six-lobed web rises gently above the rim. The center stays open. Check the petal tips and the underside of the crown when slicing.",
    ),
    "Delta": (
        "Forked bridge",
        "Two Y-shaped supports lift a lenticular island above the center. This leaves the most open area. Check the long bridge for flex and audible buzz.",
    ),
}
disk = oval(0, 0, 30, 30, 16)
opening = {
    g.family: round(100 * (1 - 4 * (outline(g) & disk).area / disk.area), 1)
    for g in FINAL
}
height = {g.family: f"{solid(g, 6).extents[2]:.3g}" for g in FINAL}


def txt(x, y, s, size=11, c=ink, weight="normal", align="left", **kw):
    fig.text(
        x, y, s, color=c, fontsize=size, fontweight=weight, ha=align, va="top", **kw
    )


def rule(y):
    fig.add_artist(
        Line2D(
            [0.055, 0.945], [y, y], transform=fig.transFigure, lw=0.8, color="#C1CCCE"
        )
    )


def page(n, title, sub):
    global fig
    fig = plt.figure(figsize=(10, 12), facecolor=paper)
    txt(
        0.055,
        0.963,
        "WAVEOPT    /    ACOUSTIC LENSES                                       DESIGN STUDY",
        10,
        teal,
        "bold",
    )
    txt(0.945, 0.963, f"{n:02}    /    08", 10, gray, "bold", "right")
    rule(0.94)
    txt(0.055, 0.921, title, 27, ink, "bold")
    txt(0.055, 0.874, sub, 11, gray)
    rule(0.057)
    txt(
        0.055,
        0.043,
        "BEM PREDICTION    /    60 mm PISTON     •     2 m     •     1 m/s     •     RIGID BOUNDARIES",
        9,
        gray,
    )
    txt(0.945, 0.043, "WAVEOPT", 9, ink, "bold", "right")


def finish(name):
    pdf.savefig(fig, dpi=185)
    fig.savefig(root / "sheets" / f"{name}.png", dpi=150)
    plt.close(fig)


def view(name, rect, kind="face"):
    ax = fig.add_axes(rect)
    ax.imshow(Image.open(root / "views" / f"{name}-{kind}.png"))
    ax.axis("off")


def panel(x, y, title, w=0.376, h=0.175):
    ax = fig.add_axes([x, y, w, h])
    ax.grid(True, color="#DFE4E3", linewidth=0.75)
    ax.set_axisbelow(True)
    ax.set_title(title, loc="left", fontweight="bold", fontsize=11, pad=11)
    return ax


def spectrum(ax):
    ax.set(xlim=(4, 8), xticks=range(4, 9), xlabel="Frequency (kHz)")


def key(ax, loc="best", n=1):
    ax.legend(
        loc=loc, ncol=n, fontsize=8, framealpha=0.94, edgecolor="none", handlelength=2
    )


def line(ax, x, y, c, label, ls="-", lw=2):
    ax.plot(x, y, ls, color=c, lw=lw, label=label)


def val(t, n, k, fmt=".1f"):
    return format(float(rows[t, n][k]), fmt)


def block(x, y, title, body, width=54):
    txt(x, y, title, 13, teal, "bold")
    txt(x, y - 0.028, textwrap.fill(body, width), 10.5, ink, linespacing=1.45)


def sheet(i, g):
    n = g.family
    title, body = notes[n]
    page(
        i + 2,
        n + "   /   " + title,
        "Direct radiator     •     STL views at a common scale     •     Front and oblique",
    )
    view(n, [0.055, 0.61, 0.274, 0.228])
    view(n, [0.34, 0.61, 0.274, 0.228], "angle")
    x = 0.644
    txt(x, 0.833, "PROTOTYPE    /    mm", 10, teal, "bold")
    for j, (k, v) in enumerate(
        [
            ("Rear clearance", g.gap),
            ("Section thickness", g.depth),
            ("Total STL height", height[n]),
            ("Rib width", g.rib),
            ("Exposed piston", f"{opening[n]}%"),
        ]
    ):
        txt(x, 0.806 - 0.022 * j, k, 10, gray)
        txt(0.94, 0.806 - 0.022 * j, str(v), 10, ink, "bold", "right")
    txt(x, 0.688, textwrap.fill(body, 41), 9.2, ink, linespacing=1.32)
    rule(0.589)
    for a, (label, tier, k, suffix) in enumerate(
        [
            ("4–8 kHz score", "octave", "studio", " / 100"),
            ("Lens full score", "full", "studio", " / 100"),
            ("8 kHz H width", "full", "h8", "°"),
            ("8 kHz at 45°", "full", "shoulder8", " dB"),
        ]
    ):
        x = 0.055 + a * 0.23
        txt(x, 0.569, label, 10, gray, "bold")
        txt(
            x,
            0.548,
            val(tier, n, k, "+.1f" if a == 3 else ".1f") + suffix,
            17,
            teal,
            "bold",
        )
    p = data["octave"][n]
    wh, wv = widths(p)
    ax = panel(0.092, 0.325, "−6 dB beamwidth (degrees)", h=0.147)
    ax.axhline(90, ls=":", lw=1, color=ink)
    line(ax, f, ctrl, gray, "Bare H", "--")
    line(ax, f, wv, orange, "Grille V")
    line(ax, f, wh, teal, "Grille H")
    ax.set(ylim=(45, 110), yticks=[50, 60, 70, 80, 90, 100, 110])
    spectrum(ax)
    key(ax, "lower left", 3)
    ax = panel(0.565, 0.325, "Level change from bare (dB)", h=0.147)
    ax.axhline(0, lw=0.9, color=ink)
    for a, c in [(0, ink), (30, orange), (45, teal)]:
        line(ax, f, p.at("h", a) - bare.at("h", a), c, str(a) + "° H")
    ax.set(ylim=(-5, 6))
    spectrum(ax)
    key(ax, "upper left", 3)
    ax = panel(0.092, 0.124, "8 kHz response relative to axis (dB)", h=0.12)
    for p0, src, col, name in [
        (bare, bare.h, gray, "Bare H"),
        (p, p.v, orange, "Grille V"),
        (p, p.h, teal, "Grille H"),
    ]:
        line(
            ax,
            p0.angles,
            metrics.normalized(metrics.spl(src), p0.angles)[-1],
            col,
            name,
            "--" if col == gray else "-",
        )
    ax.axhline(-6, color=ink, ls=":", lw=1)
    ax.set(
        xlim=(-90, 90),
        ylim=(-36, 2),
        xticks=range(-90, 91, 30),
        xlabel="Angle (degrees)",
    )
    key(ax, "lower center", 3)
    ax = panel(0.565, 0.124, "Horizontal map relative to axis (dB)", w=0.32, h=0.12)
    ax.grid(False)
    m = ax.pcolormesh(
        f,
        p.angles,
        metrics.normalized(metrics.spl(p.h), p.angles).T,
        shading="nearest",
        cmap="viridis",
        vmin=-24,
        vmax=0,
        rasterized=True,
    )
    ax.plot(f, wh / 2, "w-", lw=1.25)
    ax.plot(f, -wh / 2, "w-", lw=1.25)
    ax.set(
        ylim=(-90, 90),
        yticks=[-90, -45, 0, 45, 90],
        yticklabels=["−90°", "−45°", "0°", "45°", "90°"],
    )
    fig.colorbar(
        m, cax=fig.add_axes([0.898, 0.124, 0.012, 0.12]), ticks=[-24, -18, -12, -6, 0]
    )
    spectrum(ax)
    txt(
        0.055,
        0.078,
        "Plots use the dense 4–8 kHz sweep. White lines mark −6 dB. The two 8 kHz figures above use the Lens full grid.",
        9,
        gray,
    )
    finish(n)


def overview():
    page(
        1,
        "Five grilles for a wider listening area",
        "117 distinct geometries screened     /     90° horizontal goal     /     4–8 kHz design band",
    )
    for i, n in enumerate(names):
        x = 0.055 + i * 0.18
        view(n, [x, 0.686, 0.17, 0.142])
        txt(x + 0.085, 0.676, n, 11, ink, "bold", "center")
    txt(0.055, 0.626, "Prototype Manta first", 17, teal, "bold")
    txt(
        0.055,
        0.591,
        "At 8 kHz, Manta widens the horizontal beam from 56° to 83° and adds 4.9 dB at 45°. It loses 3.4 dB\non axis. Choose Willow for broader vertical coverage or Lotus for an open, petal-shaped grille.",
        11,
        linespacing=1.45,
    )
    rule(0.53)
    for x, label in zip(
        [0.055, 0.29, 0.421, 0.539, 0.655, 0.796, 0.934],
        ["Design", "Lens full", "4–8 kHz", "H width", "V width", "On axis", "At 45° H"],
    ):
        txt(x, 0.513, label, 10, gray, "bold", "left" if x == 0.055 else "right")
    for i, n in enumerate(["Bare", "Slant", *names]):
        y = 0.482 - 0.031 * i
        c = teal if n == "Manta" else ink
        txt(0.055, y, n, 11, c, "bold")
        for x, t, k, s in [
            (0.29, "full", "studio", ""),
            (0.421, "octave", "studio", ""),
            (0.539, "full", "h8", "°"),
            (0.655, "full", "v8", "°"),
            (0.796, "full", "axis8", " dB"),
            (0.934, "full", "shoulder8", " dB"),
        ]:
            v = val(t, n, k, "+.1f" if s == " dB" else ".1f")
            if v == "-0.0":
                v = "0.0"
            txt(x, y, v + s, 10.5, c, "bold" if n == "Manta" else "normal", "right")
    rule(0.265)
    txt(
        0.055,
        0.25,
        "Widths use the first −6 dB crossings. Both widths and both level changes use the 8 kHz Lens full sample.\nChanges are relative to the bare piston at the same angle and drive. Scores are out of 100.",
        9.6,
        gray,
        linespacing=1.4,
    )
    block(
        0.055,
        0.186,
        "Why the scores differ",
        "Lens full spans 250 Hz to 8 kHz. The small piston radiates widely at low frequencies. All five score Fair overall and below bare. The 4–8 kHz column reruns the same heuristic where the piston starts to beam.",
        48,
    )
    block(
        0.53,
        0.186,
        "What the slats retain",
        "The six-plate reference gives more 45° output and tighter vertical control. Its front edge extends 50 mm beyond the piston. The new grilles reach 13–19 mm including the gap. No new design dominates every metric.",
        48,
    )
    finish("Overview")


def controls():
    page(
        7,
        "What changes the beam?",
        "Controls     /     Solid perimeter, internal ribs and diaphragm clearance",
    )
    ax = panel(0.093, 0.604, "Horizontal beamwidth (degrees)", h=0.185)
    ax.axhline(90, color=ink, ls=":", lw=1)
    for n, c, ls in [
        ("Bare", gray, "--"),
        ("Slant", ink, "-"),
        ("Manta", teal, "-"),
        ("Willow", orange, "-"),
    ]:
        line(ax, f, widths(data["octave"][n])[0], c, n, ls)
    spectrum(ax)
    ax.set_ylim(48, 110)
    key(ax, "lower left", 2)
    ax = panel(0.565, 0.604, "45° level change from bare (dB)", h=0.185)
    ax.axhline(0, lw=1, color=ink)
    for n, c, ls in [("Ring", gray, "--"), ("Iris", ink, "-"), ("Willow", orange, "-")]:
        line(ax, f, data["octave"][n].at("h", 45) - bare.at("h", 45), c, n, ls)
    spectrum(ax)
    key(ax, "upper left", 1)
    block(
        0.055,
        0.526,
        "Most of the effect survives without ribs",
        "Removing the inner web from Willow and Iris leaves a ring that already produces 80.7° H at 8 kHz on the dense grid. Willow alters the midband more than Iris. The shared rim and air gap deserve as much attention as the visible pattern.",
        53,
    )
    block(
        0.53,
        0.526,
        "Manta holds vertical spread closer to bare",
        "Over 4–8 kHz, Manta changes vertical width by 6.3° RMS versus 14.3° for Willow. Its horizontal width misses 90° by 6.4° RMS versus 17.6° bare. No grille hits the 90° target at every point.",
        49,
    )
    ax = panel(0.093, 0.147, "Manta spacer test  /  H width (degrees)", h=0.18)
    for path, c in zip(sorted((root / "gap").glob("*.npz")), [orange, teal, ink]):
        q = load(path)
        ax.plot(
            q.freqs / 1e3,
            widths(q)[0],
            "o-",
            lw=2,
            color=c,
            label=path.stem.split("-")[4] + " mm",
        )
    ax.set(xticks=range(5, 9), ylim=(66, 96), xlabel="Frequency (kHz)")
    key(ax, "lower right", 3)
    block(
        0.53,
        0.352,
        "Keep the spacer height controlled",
        "At 7 kHz, changing Manta’s gap from 11 to 13 to 15 mm produces 80°, 89° and 93° horizontally. At 8 kHz all three stay between 81° and 84°. A single frequency can conceal a tuning problem.",
        48,
    )
    block(
        0.53,
        0.204,
        "Reject false widening",
        "A narrow perforated screen in the search lost about 39 dB on axis at 7 kHz. The width routine then returned 360°. Inspect absolute levels and the main lobe before treating a large width as useful.",
        48,
    )
    finish("Controls")


def method():
    page(
        8,
        "Fixture and validation",
        "Reproducible screening assumptions     /     All dimensions in millimetres",
    )
    ax = fig.add_axes([0.06, 0.609, 0.43, 0.219])
    ax.set(xlim=(-56, 56), ylim=(-25, 31), aspect="equal")
    ax.axis("off")
    ax.add_patch(Rectangle((-46, -16), 92, 16, color=ink))
    ax.plot([-30, 30], [0, 0], color=orange, lw=4)
    ax.text(0, -9, "Ø92 × 16 rigid body", ha="center", color="white", size=10)
    ax.text(0, 2, "Ø60 piston", ha="center", color=orange, size=10)
    for a, b in [(-37, -19), (19, 37)]:
        ax.add_patch(Rectangle((a, 13), b - a, 3, color=teal))
    ax.annotate(
        "", xy=(42, 13), xytext=(42, 0), arrowprops={"arrowstyle": "<->", "color": ink}
    )
    ax.text(44, 6, "13", size=9)
    ax.text(
        0,
        20,
        "Manta   /   horizontal section",
        ha="center",
        color=teal,
        weight="bold",
        size=10,
    )
    ax.text(
        0,
        -22,
        "Front radiation points up   •   schematic",
        ha="center",
        color=gray,
        size=9,
    )
    block(
        0.53,
        0.825,
        "Attach to the fixed front plate",
        "Four nominal Ø3.6 through-holes on a 54.8 mm square accept M3 hardware. Fit equal spacers under the mounting lands and leave the perimeter vented. Measure from the stationary front face to the rear of the rim. Check excursion, screw-head clearance and the actual bolt pattern before printing.",
        48,
    )
    rule(0.595)
    block(
        0.055,
        0.569,
        "Source and geometry",
        "A flush, flat disk moves at uniform normal velocity. Air uses 343 m/s and 1.21 kg/m³. All other surfaces are rigid. Each grille is one closed solid. Mounting holes are present. Screws, spacers, surround motion, breakup, flex and losses are absent.",
        49,
    )
    block(
        0.53,
        0.569,
        "Search and scoring",
        "Screening used 4.5, 6, 7 and 8 kHz. Selection favored coverage near 90°, increased absolute 45° output, limited center loss and structural variety. WaveOpt scores use its original weights for control, constancy, lobing, DI smoothness and impedance.",
        49,
    )
    block(
        0.055,
        0.387,
        "Two independent grids",
        "Lens full uses 24 log samples from 250 Hz to 8 kHz and 5° arcs. The detailed pass uses 17 points every 250 Hz from 4 to 8 kHz and 2.5° arcs. Both use the native Burton–Miller solver with constant panels, f32 and symmetry images.",
        49,
    )
    checks = list(csv.DictReader((root / "refinement.csv").open()))
    dh, dv, da = [
        max(abs(float(r[k])) for r in checks)
        for k in ["h_delta", "v_delta", "axis_delta"]
    ]
    block(
        0.53,
        0.387,
        "Mesh sensitivity",
        f"At 6, 7 and 8 kHz, refining the nominal size from 7 to 5 mm changed H width by at most {dh:.1f}°, V by {dv:.1f}° and on-axis output by {da:.2f} dB. Small ranking differences are inconclusive. The 6 mm STL triangulation matches the Lens full grille mesh.",
        49,
    )
    rule(0.218)
    block(
        0.055,
        0.195,
        "Bench check",
        "Start with Manta, the bare driver and a rim-only control. Keep drive and microphone distance fixed. Sweep both planes in 5° increments, including 0°, 30° and 45°. Repeat with 11, 13 and 15 mm spacers. Confirm output and impedance before applying EQ. A different diaphragm or baffle requires a new solve.",
        107,
    )
    finish("Validation")


if __name__ == "__main__":
    with PdfPages(root / "Grille-study.pdf") as pdf:
        overview()
        for i, g in enumerate(FINAL):
            sheet(i, g)
        controls()
        method()
