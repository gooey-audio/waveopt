"""Digitize the ABEC results in Batík's R-OSSE paper (rev7) into a CSV (dev tool).

Downloads the PDF into .context/rosse/, extracts the embedded plot rasters with
`pdfimages` (poppler), calibrates each plot from its frame and gridlines, and
traces curves column by column from a hand-picked seed point. Writes
docs/validation/rosse/abec_r130.csv plus overlay PNGs for visual checking.

    python/.venv/bin/python scripts/dev/rosse_digitize.py
"""

import csv
import subprocess
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".context" / "rosse"
OUT = ROOT / "docs" / "validation" / "rosse"
URL = "https://at-horns.eu/release/R-OSSE%20Waveguide%20rev7.pdf"

# Plot rasters (pdfimages index on pages 8–13). x: frame edges are 200 Hz and
# 20 kHz on a log axis. y: two (pixel row, value) pairs read from gridlines.
FIGS = {
    "fig6": {"img": 1, "x": (69, 1056), "y": ((594, 0.0), (24, 90.0)), "unit": "deg"},
    "fig7": {"img": 2, "x": (99, 1087), "y": ((592, 0.0), (429, 10.0)), "unit": "dB"},
    "fig8": {"img": 3, "x": (82, 1069), "y": ((587, 0.0), (302, 1.0)), "unit": "rho_c/S"},
    "fig14": {"img": 12, "x": (83, 1033), "y": ((152, 0.0), (565, -30.0)), "unit": "dB"},
}

# (figure, series, line style, uncertainty, note, anchors). Anchors are rough
# (Hz, value) readings that only select which stroke to follow; the values come
# from the pixels. Uncertainty is the estimated digitization error (line width
# plus calibration) in data units.
SERIES = [
    ("fig6", "isobar_-1dB", "broken", 1.5, "angle where SPL is 1 dB below on-axis",
     [(265, 90), (300, 62), (400, 45), (500, 36), (700, 29), (1000, 25), (2000, 20), (5000, 20), (10000, 18), (15000, 16.5), (20000, 13.5)]),
    ("fig6", "isobar_-3dB", "solid", 1.5, "",
     [(430, 90), (460, 72), (500, 64), (700, 50), (1000, 42), (1500, 35), (2000, 32.5), (3000, 30.5), (5000, 30), (10000, 27), (15000, 25), (20000, 19.5)]),
    ("fig6", "isobar_-6dB", "broken", 1.5, "",
     [(600, 90), (700, 72), (1000, 62), (1500, 52), (2000, 47.5), (3000, 45), (5000, 42), (10000, 37), (15000, 33.5), (20000, 26)]),
    ("fig6", "isobar_-10dB", "broken", 1.5, "",
     [(853, 90), (1000, 84), (1500, 70), (2000, 66), (3000, 62), (5000, 56), (10000, 47), (15000, 42), (20000, 33)]),
    ("fig6", "isobar_-20dB", "broken", 1.5, "",
     [(6000, 90), (8000, 80), (10000, 74), (15000, 64), (20000, 50)]),
    ("fig7", "di_onaxis", "solid", 0.2, "on-axis (solid); the 10° dashed curve overlaps within 0.3 dB",
     [(200, 0.4), (300, 0.9), (500, 3.0), (700, 5.0), (1000, 6.8), (2000, 9.0), (3000, 9.6), (4000, 10.1), (5000, 10.1), (7000, 10.8), (10000, 11.5), (15000, 12.3), (17000, 12.5), (20000, 14.9)]),
    ("fig7", "di_20deg", "broken", 0.2, "",
     [(200, 0.4), (500, 2.8), (1000, 6.2), (2000, 7.8), (5000, 8.8), (10000, 9.6), (20000, 10.7)]),
    ("fig8", "z_re", "solid", 0.01, "",
     [(200, 0), (500, 0.01), (700, 0.03), (1000, 0.12), (1500, 0.27), (2000, 0.55), (3000, 0.98), (4000, 1.11), (5000, 1.11), (7000, 1.07), (10000, 1.035), (15000, 1.01), (20000, 1.01)]),
    ("fig8", "z_im", "broken", 0.01, "",
     [(200, 0.09), (500, 0.25), (1000, 0.50), (1500, 0.68), (2000, 0.78), (3000, 0.62), (4000, 0.42), (5000, 0.30), (7000, 0.18), (10000, 0.10), (15000, 0.065), (20000, 0.04)]),
    ("fig14", "spl_0deg", "any", 0.3, "R=130 dashed, mostly hidden under the R=260 solid; both styles traced (within 0.3 dB)",
     [(200, 0), (500, 0.1), (1000, 0.2), (2000, 0.3), (3000, 0.3), (5000, 0.3), (7000, 0.4), (10000, 0.4), (15000, 0.5), (20000, 1.0)]),
    ("fig14", "spl_30deg", "broken", 0.2, "R=130 dashed",
     [(200, -0.2), (300, -0.4), (500, -0.8), (1000, -1.4), (1500, -2.0), (2000, -2.6), (3000, -2.9), (5000, -2.9), (7000, -3.2), (10000, -3.8), (15000, -4.6), (17000, -4.7), (20000, -8.2)]),
    ("fig14", "spl_60deg", "broken", 0.2, "R=130 dashed",
     [(200, -0.3), (300, -0.8), (400, -1.8), (500, -2.8), (700, -4.6), (1000, -5.8), (1500, -8.0), (2000, -8.7), (3000, -9.3), (5000, -11.2), (7000, -12.8), (10000, -15.0), (15000, -17.8), (17000, -18.6), (20000, -25)]),
]


def fetch() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    pdf = WORK / "rosse_rev7.pdf"
    if not pdf.exists():
        urllib.request.urlretrieve(URL, pdf)
    if not (WORK / "img-012.png").exists():
        subprocess.run(["pdfimages", "-png", "-f", "8", "-l", "13", str(pdf), str(WORK / "img")], check=True)


class Plot:
    def __init__(self, img, x, y, unit):
        self.a = np.asarray(Image.open(WORK / f"img-{img:03d}.png").convert("L")).astype(int)
        self.x0, self.x1 = x
        (r0, v0), (r1, v1) = y
        self.sy = (v1 - v0) / (r1 - r0)
        self.r0, self.v0 = r0, v0
        self.unit = unit
        # Split dark pixels inside the frame into solid strokes and the short
        # segments of dashed/dotted lines, so a tracker only sees its own style.
        dark = self.a < 110
        inner = np.zeros_like(dark)
        top = int(np.argmax((self.a < 110).mean(1) > 0.6))
        bottom = len(self.a) - 1 - int(np.argmax((self.a[::-1] < 110).mean(1) > 0.6))
        inner[top + 10 : bottom - 9, self.x0 + 12 : self.x1 - 11] = True
        dark &= inner
        lab, n = ndimage.label(dark, structure=np.ones((3, 3)))
        sl = ndimage.find_objects(lab)
        big = np.zeros(n + 1, bool)
        for i, s in enumerate(sl, 1):
            big[i] = (s[0].stop - s[0].start) > 30 or (s[1].stop - s[1].start) > 30
        self.masks = {"solid": big[lab] & dark, "broken": ~big[lab] & dark, "any": dark}

    def f2px(self, f):
        return self.x0 + (self.x1 - self.x0) * np.log10(f / 200.0) / 2.0

    def px2f(self, px):
        return 200.0 * 10 ** (2.0 * (px - self.x0) / (self.x1 - self.x0))

    def v2row(self, v):
        return self.r0 + (v - self.v0) / self.sy

    def row2v(self, r):
        return self.v0 + (r - self.r0) * self.sy

    def runs(self, col, style):
        """Centres of dark pixel runs of one line style in a column."""
        c = self.masks[style][:, col]
        out, start = [], None
        for i, d in enumerate(c):
            if d and start is None:
                start = i
            elif not d and start is not None:
                out.append((start + i - 1) / 2.0)
                start = None
        return np.array(out)

    def trace(self, style, anchors, window=14, refine=4.0):
        """Pick, per column, the stroke nearest the anchor curve; then re-pick
        within a few pixels of the median-smoothed first pass."""
        af, av = np.array(anchors, float).T
        cols = np.arange(int(np.ceil(self.f2px(af.min()))), int(self.f2px(af.max())) + 1)
        guess = self.v2row(np.interp(np.log10(self.px2f(cols)), np.log10(af), av))
        found = {}
        for c, g in zip(cols, guess):
            rs = self.runs(c, style) if self.x0 + 12 <= c <= self.x1 - 12 else []
            if len(rs) and abs(rs - g).min() <= window:
                found[c] = rs[np.argmin(abs(rs - g))]
        xs = np.array(sorted(found))
        ys = np.array([found[x] for x in xs])
        smooth = np.array([np.median(ys[abs(xs - x) <= 15]) for x in xs])
        # Steep strokes span many rows per column; widen the gate there.
        slope = np.abs(np.gradient(self.v2row(np.interp(np.log10(self.px2f(xs)), np.log10(af), av)), xs))
        keep = abs(ys - smooth) <= refine + 15 * slope
        return xs[keep], ys[keep]


def main() -> None:
    fetch()
    OUT.mkdir(parents=True, exist_ok=True)
    plots = {k: Plot(**v) for k, v in FIGS.items()}
    overlays = {k: Image.open(WORK / f"img-{v['img']:03d}.png").convert("RGB") for k, v in FIGS.items()}
    colours = ["red", "blue", "green", "magenta", "orange", "cyan"]
    rows = []
    for i, (fig, name, style, unc, note, anchors) in enumerate(SERIES):
        p = plots[fig]
        # Re and Im differ in style, so fig8 can afford a wide gate on its steep slopes.
        xs, ys = p.trace(style, anchors, window={"any": 5, "fig8": 40}.get(style if style == "any" else fig, 14))
        draw = ImageDraw.Draw(overlays[fig])
        col = colours[i % len(colours)]
        for x, y in zip(xs, ys):
            draw.point((x, y), fill=col)
        # Resample at 1/12-octave points that fall inside the traced span.
        f = p.px2f(xs)
        grid = 1000.0 * 2.0 ** (np.arange(-60, 61) / 12.0)
        grid = grid[(grid >= f.min()) & (grid <= f.max()) & (grid >= 200) & (grid <= 20000)]
        lf = np.log10(f)
        for g in grid:
            # Skip resampling across untraced gaps wider than 1/6 octave.
            j = np.searchsorted(lf, np.log10(g))
            if 0 < j < len(lf) and lf[j] - lf[j - 1] > np.log10(2) / 6:
                continue
            y = np.interp(np.log10(g), lf, ys)
            v = p.row2v(y)
            x = p.f2px(g)
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), outline=col, width=2)
            rows.append({"figure": fig, "series": name, "freq_hz": round(g, 1), "value": round(float(v), 4), "unit": p.unit, "method": "traced", "uncert": unc, "note": note})
        print(f"{fig:6} {name:14} {f.min():7.0f}–{f.max():7.0f} Hz, {len(xs)} px")
    with open(OUT / "abec_r130.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for k, im in overlays.items():
        im.save(WORK / f"trace_{k}.png")
    print(f"wrote {len(rows)} rows to {OUT / 'abec_r130.csv'}; overlays in {WORK}")


if __name__ == "__main__":
    main()
