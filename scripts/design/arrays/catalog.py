"""Generate the wide-coverage field guide and individual PNG sheets."""

import csv
import sys
import textwrap
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
from bench import metrics, widths
from deliver import SPECS
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from PIL import Image
from tables import data
from workshop import frame_parts, plans

root = Path(sys.argv[1])
p = data(root, "sweep")
bare = p["Bare"]
f = bare.freqs / 1000
names = [x[0] for x in SPECS]
results = {r["name"]: r for r in csv.DictReader((root / "summary.csv").open())}
ink = "#122B38"
teal = "#007771"
gray = "#536978"
rust = "#B74A27"
grid = "#D4DFE1"
paper = "#FAFAF7"
mpl.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "text.color": ink,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": grid,
        "axes.labelcolor": gray,
        "xtick.color": gray,
        "ytick.color": gray,
        "axes.facecolor": paper,
        "pdf.fonttype": 42,
    }
)
desc = {
    "Fan": (
        "Radial sector vanes",
        "557 × 304 × 178",
        "Six 280 × 160 mm plates fit between two combs. Each pair turns farther outward at 11°, 33° and 55°.",
        "First build for a broad audience. It stays closest to 100° horizontally. Check the vertical pinch near 1.7 kHz.",
    ),
    "Cascade": (
        "Two-stage refractor",
        "557 × 299 × 181",
        "Twelve vanes form six two-part paths. An 8 mm break separates each 68.4 mm inlet from its 83.6 mm exit.",
        "The second stage turns the wave farther out. Vertical coverage changes rapidly above 1.7 kHz. Test ceiling reflections.",
    ),
    "Plume": (
        "Graded wing stack",
        "500 × 365 × 131",
        "Three mirrored pairs have different scalloped leading edges. All six leaves climb at 39° on four through-posts.",
        "The most even of the three horizontal stacks. Around 1.5–1.6 kHz the beam exceeds 115° and axial output falls.",
    ),
    "Fold": (
        "Returning wings",
        "500 × 340 × 130",
        "Each leaf reverses its slope from +39° to −39° at 75 mm of developed length. Only the outer wings reach the fold.",
        "The widest midband option. Horizontal coverage peaks near 122° and narrows again. Check the center loss around 1.6 kHz.",
    ),
    "Bow": (
        "Rolled lamination",
        "500 × 365 × 156",
        "Each leaf follows a cylindrical arc from a 48° entry to 8.64° at the longest tips. Form the blank on a constant-radius jig.",
        "A continuous alternative to a hard return. Its broadest coverage occurs near 1.5 kHz. It is narrower near 1.1 kHz.",
    ),
}


def val(name, key):
    return float(results[name][key])


def text(x, y, s, size=11, c=ink, b=False, align="left", **kw):
    fig.text(
        x,
        y,
        s,
        ha=align,
        va="top",
        size=size,
        color=c,
        weight="bold" if b else "normal",
        **kw,
    )


def rule(y):
    fig.add_artist(
        Line2D([0.044, 0.956], [y, y], transform=fig.transFigure, lw=0.9, color=grid)
    )


def page(i, name, strap):
    global fig
    fig = plt.figure(figsize=(13, 10), facecolor=paper)
    text(0.044, 0.965, "WAVEOPT    /    LARGE FORMAT ACOUSTICS", 10, teal, True)
    text(
        0.956,
        0.965,
        f"WIDE COVERAGE      /      {i:02}    OF    08",
        10,
        gray,
        True,
        "right",
    )
    rule(0.94)
    text(0.044, 0.918, name, 25, ink, True)
    text(0.956, 0.905, strap, 11, gray, True, "right")
    rule(0.056)
    text(
        0.044,
        0.04,
        "6 m observation radius    /    5° angular spacing    /    1 m/s throat velocity    /    free field",
        9,
        gray,
    )
    text(
        0.956,
        0.04,
        "BEM PREDICTION     •     PROTOTYPE GEOMETRY",
        9,
        gray,
        True,
        "right",
    )


def finish(name):
    pdf.savefig(fig, dpi=170)
    fig.savefig(root / (name + ".png"), dpi=145)
    plt.close(fig)


def picture(n, view, box):
    ax = fig.add_axes(box)
    im = Image.open(root / n / (view + ".png")).convert("RGBA")
    im = im.crop(im.getbbox())
    ax.imshow(im)
    ax.axis("off")


def note(x, y, head, body, w=48):
    text(x, y, head, 12, teal, True)
    text(x, y - 0.028, textwrap.fill(body, w), 10, ink, linespacing=1.42)


def axes(x, y, w, h, title):
    ax = fig.add_axes([x, y, w, h])
    ax.set_title(title, loc="left", weight="bold", fontsize=10.5, pad=9)
    ax.grid(color=grid, lw=0.6)
    ax.set_axisbelow(True)
    ax.set(
        xlim=(0.6, 2),
        xticks=[0.6, 1, 1.5, 2],
        xticklabels=["600", "1k", "1.5k", "2k Hz"],
    )
    return ax


def overview():
    page(
        1,
        "Wide coverage from a horn mouth",
        "Five structural builds    /    1–2 kHz design band",
    )
    picture("Fan", "mounted", [0.04, 0.527, 0.335, 0.313])
    text(0.408, 0.819, "Prototype the radial Fan first", 20, teal, True)
    text(
        0.408,
        0.764,
        "At 2 kHz, the Fan widens the horizontal beam from 50° to 92°.\nAt 50° off axis it adds 2.7 dB, with a 1.4 dB loss straight ahead.",
        14,
        ink,
        linespacing=1.4,
    )
    text(
        0.408,
        0.679,
        "The Fan stays within 83–104° across the sampled octave. Plume is the strongest\nhorizontal stack for a wider central band. Fold reaches 122° at 1.5 kHz, with a\nlarger reduction on axis. None holds a constant vertical angle.",
        11,
        gray,
        linespacing=1.48,
    )
    text(
        0.408,
        0.584,
        "Fixture     /     50.8 mm throat    •    350 × 225 mm mouth    •    640 mm baffle",
        10,
        teal,
        True,
    )
    rule(0.515)
    xx = [0.044, 0.302, 0.422, 0.536, 0.667, 0.806, 0.949]
    for x, t in zip(
        xx,
        [
            "Assembly",
            "1–2 kHz H range",
            "2 kHz H",
            "2 kHz V",
            "Axis change",
            "At 50° H",
            "Studio /100",
        ],
    ):
        text(x, 0.49, t, 10, gray, True, "left" if x < 0.05 else "right")
    for j, n in enumerate(["Bare", *names]):
        vals = [
            n if n != "Bare" else "Horn alone",
            f"{val(n, 'H_min'):.0f}–{val(n, 'H_max'):.0f}°",
            f"{val(n, 'H2k'):.1f}°",
            f"{val(n, 'V2k'):.1f}°",
            f"{val(n, 'axis2k'):+.1f} dB",
            f"{val(n, 'gain50_2k'):+.1f} dB",
            f"{val(n, 'studio'):.1f}",
        ]
        for x, t in zip(xx, vals):
            text(
                x,
                0.452 - j * 0.039,
                t,
                11,
                teal if n == "Fan" else ink,
                n == "Fan" or x < 0.05,
                "left" if x < 0.05 else "right",
            )
    rule(0.217)
    note(
        0.044,
        0.193,
        "Read widths and levels together",
        "Widths are full −6 dB angles relative to each design’s own axis. Level changes compare the same angle at 2 kHz and identical drive. Near the bottom of the band the bare horn can be wider.",
        67,
    )
    note(
        0.537,
        0.193,
        "Why the bare horn scores higher",
        "WaveOpt rewards steady coverage, smooth impedance and low lobing. It does not test a 100° target. The Fan cuts horizontal target error from 35.5° to 7.8° RMS over 1–2 kHz.",
        65,
    )
    finish("Overview")


def detail(i, spec):
    n = spec[0]
    subtitle, dims, build, readout = desc[n]
    page(i, n + "   /   " + subtitle, dims + " mm    •    width × height × reach")
    for j, (lab, view) in enumerate(
        [
            ("01   Assembled", "assembly"),
            ("02   Separated parts", "exploded"),
            ("03   Mounted on the test horn", "mounted"),
        ]
    ):
        x = 0.044 + 0.31 * j
        picture(n, view, [x, 0.612, 0.293, 0.225])
        text(x + 0.146, 0.593, lab, 9, gray, True, "center")
    rule(0.56)
    note(0.044, 0.54, "Construction", build, 49)
    note(0.364, 0.54, "Coverage tradeoff", readout, 53)
    text(0.706, 0.54, "At 2 kHz", 12, teal, True)
    text(
        0.706,
        0.508,
        f"{val(n, 'H2k'):.0f}° H   ×   {val(n, 'V2k'):.0f}° V",
        17,
        ink,
        True,
    )
    text(
        0.706,
        0.468,
        f"{val(n, 'gain50_2k'):+.1f} dB at 50°    /    {val(n, 'axis2k'):+.1f} dB on axis",
        10,
        gray,
    )
    q = p[n]
    wh, wv = widths(q)
    ax = axes(0.073, 0.242, 0.253, 0.143, "Beamwidth (degrees)")
    for y, c, lab, ls in [
        (widths(bare)[0], gray, "Bare H", "--"),
        (wv, rust, "V", "-"),
        (wh, teal, "H", "-"),
    ]:
        ax.plot(f, y, ls, color=c, label=lab, lw=2)
    ax.axhline(100, lw=0.8, color=ink, ls=":")
    ax.set(ylim=(25, 172), yticks=[40, 80, 120, 160])
    ax.legend(loc="upper right", fontsize=8, ncol=3, columnspacing=0.8, frameon=False)
    ax = axes(0.38, 0.242, 0.247, 0.143, "Level change from bare (dB)")
    for a, c in [(0, ink), (30, rust), (50, teal)]:
        ax.plot(f, q.at("h", a) - bare.at("h", a), color=c, lw=1.9, label=f"{a}°")
    ax.axhline(0, lw=0.8, color=gray)
    ax.set(ylim=(-5, 7.6))
    ax.legend(loc="upper right", ncol=3, fontsize=8, frameon=False)
    ax = axes(0.687, 0.242, 0.22, 0.143, "Horizontal coverage (dB)")
    ax.grid(False)
    src = metrics.normalized(metrics.spl(q.h), q.angles)
    z = ax.pcolormesh(
        f,
        q.angles,
        src.T,
        cmap="viridis",
        vmin=-24,
        vmax=0,
        shading="nearest",
        rasterized=True,
    )
    ax.plot(f, wh / 2, "w", lw=1.3)
    ax.plot(f, -wh / 2, "w", lw=1.3)
    ax.set(
        ylim=(-90, 90),
        yticks=[-90, -45, 0, 45, 90],
        yticklabels=["−90°", "−45°", "0°", "45°", "90°"],
    )
    fig.colorbar(
        z, cax=fig.add_axes([0.919, 0.242, 0.009, 0.143]), ticks=[0, -6, -12, -18, -24]
    )
    text(
        0.044,
        0.177,
        "The dotted line marks the 100° horizontal goal. White contours show the first −6 dB crossings. The three level traces use the horizontal arc.",
        9.4,
        gray,
    )
    rule(0.148)
    for j, (label, v) in enumerate(
        [
            ("Studio score", f"{val(n, 'studio'):.1f} / 100"),
            ("H target error", f"{val(n, 'target_rms_deg'):.1f}° RMS"),
            ("Mean change at ±50°", f"{val(n, 'mean_shoulder_gain_db'):+.1f} dB"),
            ("Worst axial change", f"{val(n, 'min_axis_change_db'):+.1f} dB"),
        ]
    ):
        text(0.044 + j * 0.233, 0.129, label, 9, gray, True)
        text(0.044 + j * 0.233, 0.109, v, 13, teal, True)
    finish(n)


def fabrication():
    page(
        7,
        "Fabrication datums",
        "Millimetres    /    schematic scale    /    use the supplied DXFs",
    )
    for j, spec in enumerate(SPECS[:2]):
        x = 0.044 + j * 0.47
        n = spec[0]
        bound, marks = frame_parts(spec)
        ax = fig.add_axes([x, 0.67, 0.435, 0.17])
        ax.fill(*bound.exterior.xy, color="#D5B384")
        for poly in marks:
            ax.fill(*poly.exterior.xy, color=ink)
        for a in [-105, 105]:
            ax.add_patch(plt.Circle((a, 17), 3.5, color=rust))
        ax.axis("equal")
        ax.axis("off")
        text(x, 0.86, n + "    /    comb viewed from above", 11, teal, True)
        text(
            x,
            0.653,
            "Rear edge at Z = 4    •    dark marks are blade footprints",
            9.4,
            gray,
        )
    note(
        0.044,
        0.599,
        "Comb assemblies",
        "Use two 12 mm frames, 6 mm blades and four 26 × 26 × 3 angle cleats, each 16 mm wide. Mark inside faces, fixture the end grain against both combs and bond. The DXF layout marks are contact outlines. Leave them intact.",
        66,
    )
    note(
        0.537,
        0.599,
        "Fixing locations",
        "The two bracket holes per comb sit at X = ±105 and Z = 17. Center the baffle holes at X = ±105 and Y = ±169 for Fan or ±166.5 for Cascade. The two-stage vane tips have an 8 mm centerline break along the first stage.",
        65,
    )
    rule(0.425)
    for j, spec in enumerate(SPECS[2:]):
        x = 0.044 + j * 0.31
        text(x, 0.401, spec[0] + "    /    blade 01, developed", 10.5, teal, True)
        poly, _ = next(plans((*spec, 250)))
        ax = fig.add_axes([x, 0.268, 0.293, 0.11])
        ax.fill(*poly.exterior.xy, color=ink)
        if spec[0] == "Fold":
            for ln in poly.intersection(
                __import__("shapely").LineString([(-255, 75), (255, 75)])
            ).geoms:
                ax.plot(*ln.xy, color="#FFB86A", lw=2)
        ax.axis("equal")
        ax.axis("off")
    note(
        0.044,
        0.244,
        "Four square posts per stack",
        "Set 8 mm square bars at X = ±227, Z = 34 and 86. Blade roots sit at Y = ±23, ±69, ±115 and Z = 13. Guide the post cuts parallel to Y after forming. The DXF circles locate centers only. Bond in a rigid jig.",
        65,
    )
    note(
        0.537,
        0.244,
        "Forming the returns",
        "Fold changes slope at 75 mm on the developed surface. Split only the two wings on each leaf and mitre to the common plane. For Bow, laminate on a jig to a 240.2 mm center radius. Verify springback before cutting ports.",
        65,
    )
    text(
        0.044,
        0.082,
        "Cassette dimensions exclude cleats. Use the cut lists and the separate drill guide in each folder. All metalwork is preliminary.",
        9,
        gray,
    )
    finish("Fabrication")


def evidence():
    page(
        8,
        "What the solver establishes",
        "Model assumptions    /    frame sensitivity    /    bench checks",
    )
    for j, plane in enumerate(["h", "v"]):
        x = 0.075 + j * 0.468
        ax = axes(
            x,
            0.584,
            0.393,
            0.207,
            ("Horizontal" if not j else "Vertical") + " beamwidth (degrees)",
        )
        for n, c in zip(
            ["Bare", "Fan", "Cascade", "Plume", "Fold", "Bow"],
            [gray, teal, "#6683CB", rust, "#D99B24", "#954D92"],
        ):
            ax.plot(
                f,
                widths(p[n])[j],
                label=n,
                color=c,
                ls="--" if n == "Bare" else "-",
                lw=2.3 if n == "Fan" else 1.5,
            )
        ax.set(ylim=(25, 190), yticks=[40, 80, 120, 160])
        ax.legend(loc="upper right", ncol=3, columnspacing=1, fontsize=8, frameon=False)
    note(
        0.044,
        0.516,
        "Test fixture",
        "The horn is 250 mm deep in a 640 × 560 × 440 mm enclosure. The compression driver is represented by a 50.8 mm uniform piston. Rigid boundaries include both combs or all four through-posts. Cleats and individual fasteners are omitted.",
        65,
    )
    note(
        0.537,
        0.516,
        "Frequency and angle grids",
        "WaveOpt’s native Burton–Miller solver used 15 frequencies at 100 Hz intervals, 600–2,000 Hz, and two ±180° arcs. The 100° target and change metrics use 1–2 kHz. The standard score uses the whole sweep with a 2 kHz ceiling.",
        66,
    )
    rule(0.346)
    note(
        0.044,
        0.321,
        "How much precision to trust",
        "At 1, 1.5 and 2 kHz, mesh refinement changed H width by up to 3.0°, V by 6.6° and on-axis output by 0.25 dB. The checks do not exclude narrow resonances. The coarser cabinet faces and small gaps remain sources of uncertainty.",
        65,
    )
    note(
        0.537,
        0.321,
        "Test before scaling up",
        "Measure the same horn bare and loaded, with fixed drive and microphone position. Inspect horizontal and vertical cuts, impedance, buzz and panel motion. Check fastener retention and cabinet stiffness. The assemblies have no load rating.",
        66,
    )
    text(
        0.044,
        0.127,
        "This study covers a mid/high horn octave. It does not establish performance above 2 kHz, room coverage, maximum SPL or suitability for overhead use.",
        10,
        ink,
        True,
    )
    finish("Validation")


with PdfPages(root / "Wide-coverage.pdf") as pdf:
    overview()
    for i, spec in enumerate(SPECS, 2):
        detail(i, spec)
    fabrication()
    evidence()
