"""What ports in the horn wall cost the compression driver: its response with the ports in place against the
unported horn on the same mesh, wall and grid.

Measures (throat drive, ported against unported):
- narrow: the change in level at each solved frequency;
- smoothed: both responses power-averaged over a third octave first, so a lossless cavity's needle-thin
  resonance counts for the energy it moves, not its depth;
- on axis, and worst over the coverage window (WINDOW: +-50 degrees horizontal, +-35 degrees vertical);
- window mean: the change in the mean power over the window's angles;
- beamwidth: -6 dB width of the third-octave smoothed polar, ported minus unported.

    measures(row, base)         every measure, per frequency and per band
    smooth, throat_power        the third-octave power average; |p|^2 of the throat drive
    throat_distance             straight-line distance from the throat centre to a port on the wall
"""

from __future__ import annotations

import json
import math

WINDOW = (50.0, 35.0)
BANDS = [(1250, 3000), (3000, 6000), (6000, 12000)]


def cplx(v):
    return complex(v[0], v[1])


def throat_power(row, extra=None, termination="rigid"):
    """|p|² of the throat drive: {plane: [freq][angle]}. `extra`: a Solution to use instead (passive driver attached).
    `termination`: "rigid" is the solver's throat, a volume-velocity source that reflects everything coming back
    to it; "rhoc" puts the source behind ρc/S, so it absorbs what returns: U_t = U_s / (1 + Z_tt / (ρc/S))."""
    if extra is not None:
        return {pl: [[abs(p) ** 2 for p in fr] for fr in extra.p[pl]] for pl in ("h", "v")}
    scale = [1.0] * len(row["freqs"])
    if termination == "rhoc":
        z0 = 1.21 * 343.0 / row["throat_area_m2"]
        scale = [1.0 / abs(1.0 + cplx(z) / z0) ** 2 for z in row["z"]["throat"]["throat"]]
    return {pl: [[abs(cplx(p)) ** 2 * k for p in fr] for fr, k in zip(row["field"]["throat"][pl], scale)] for pl in ("h", "v")}


def smooth(freqs, y, frac=3.0):
    """Power average over a 1/frac-octave window centred on each frequency (y is a power)."""
    half = 2.0 ** (0.5 / frac)
    out = []
    for f in freqs:
        sel = [v for g, v in zip(freqs, y) if f / half <= g <= f * half]
        out.append(sum(sel) / len(sel))
    return out


def db10(x):
    return 10.0 * math.log10(max(x, 1e-300))


def beamwidth(levels_db, angles):
    """Full −6 dB width from a half polar (0..90°), re the level on axis; 180 if it never falls 6 dB."""
    ref = levels_db[0]
    for i in range(1, len(angles)):
        if levels_db[i] <= ref - 6.0:
            a0, a1, l0, l1 = angles[i - 1], angles[i], levels_db[i - 1], levels_db[i]
            t = (ref - 6.0 - l0) / (l1 - l0) if l1 != l0 else 0.0
            return 2.0 * (a0 + t * (a1 - a0))
    return 180.0


def measures(row, base, extra=None, termination="rigid"):
    """Ported against unported, throat drive. Returns per-frequency curves and per-band scalars."""
    f = row["freqs"]
    assert f == base["freqs"], "case and baseline are on different grids"
    ang = row["angles_deg"]
    pw, pb = throat_power(row, extra, termination), throat_power(base, None, termination)
    win = {"h": [i for i, a in enumerate(ang) if a <= WINDOW[0] + 1e-9], "v": [i for i, a in enumerate(ang) if a <= WINDOW[1] + 1e-9]}
    nf = len(f)
    # per angle: narrow and smoothed change
    narrow = {pl: [[db10(pw[pl][i][a] / pb[pl][i][a]) for a in range(len(ang))] for i in range(nf)] for pl in ("h", "v")}
    sm_w = {pl: [smooth(f, [pw[pl][i][a] for i in range(nf)]) for a in range(len(ang))] for pl in ("h", "v")}  # [angle][freq]
    sm_b = {pl: [smooth(f, [pb[pl][i][a] for i in range(nf)]) for a in range(len(ang))] for pl in ("h", "v")}
    smoothed = {pl: [[db10(sm_w[pl][a][i] / sm_b[pl][a][i]) for a in range(len(ang))] for i in range(nf)] for pl in ("h", "v")}
    axis_n = [narrow["h"][i][0] for i in range(nf)]
    axis_s = [smoothed["h"][i][0] for i in range(nf)]
    worst_n = [max(abs(narrow[pl][i][a]) for pl in ("h", "v") for a in win[pl]) for i in range(nf)]
    worst_s = [max(abs(smoothed[pl][i][a]) for pl in ("h", "v") for a in win[pl]) for i in range(nf)]
    # mean power over the window's angles (both planes), smoothed
    def wmean(p, i):
        vals = [p[pl][a][i] for pl in ("h", "v") for a in win[pl]]
        return sum(vals) / len(vals)
    wmean_s = [db10(wmean(sm_w, i) / wmean(sm_b, i)) for i in range(nf)]
    # change in the shape of the pattern inside the window: change at an angle minus the change on axis
    shape_s = [max(abs(smoothed[pl][i][a] - smoothed["h"][i][0]) for pl in ("h", "v") for a in win[pl]) for i in range(nf)]
    # beamwidth of the smoothed polars
    bw = {}
    for pl in ("h", "v"):
        w = [beamwidth([db10(sm_w[pl][a][i]) for a in range(len(ang))], ang) for i in range(nf)]
        b = [beamwidth([db10(sm_b[pl][a][i]) for a in range(len(ang))], ang) for i in range(nf)]
        bw[pl] = [x - y for x, y in zip(w, b)]
    power = None
    if extra is None and "power" in row and "throat" in row["power"]:
        power = [db10(a / b) for a, b in zip(row["power"]["throat"], base["power"]["throat"])]

    def band(y, lo, hi, fn):
        sel = [v for g, v in zip(f, y) if lo <= g <= hi]
        return fn(sel) if sel else float("nan")

    def rms(v):
        return math.sqrt(sum(x * x for x in v) / len(v))

    amax = lambda v: max(abs(x) for x in v)  # noqa: E731
    bands = {}
    for lo, hi in BANDS + [(3000, 12000), (4000, 12000), (4000, 8000), (8000, 12000)]:
        key = f"{lo / 1000:g}-{hi // 1000}k"
        bands[key] = {
            "axis_narrow_max": band(axis_n, lo, hi, amax),
            "axis_narrow_min": band(axis_n, lo, hi, min),
            "axis_smooth_max": band(axis_s, lo, hi, amax),
            "axis_smooth_rms": band(axis_s, lo, hi, rms),
            "window_narrow_max": band(worst_n, lo, hi, max),
            "window_smooth_max": band(worst_s, lo, hi, max),
            "window_mean_smooth_max": band(wmean_s, lo, hi, amax),
            "window_mean_smooth_avg": band(wmean_s, lo, hi, lambda v: sum(v) / len(v)),
            "shape_smooth_max": band(shape_s, lo, hi, max),
            "beamwidth_h_median": band(bw["h"], lo, hi, lambda v: sorted(abs(x) for x in v)[len(v) // 2]),
            "beamwidth_v_median": band(bw["v"], lo, hi, lambda v: sorted(abs(x) for x in v)[len(v) // 2]),
            "beamwidth_h_max": band(bw["h"], lo, hi, amax),
            "beamwidth_v_max": band(bw["v"], lo, hi, amax),
            "power_max": band(power, lo, hi, amax) if power else None,
        }
    # the cavity's own resonance (cone at rest): the deepest narrow dip below 6 kHz, how much a third octave
    # loses there, the rise just above it, and where the smoothed change has settled within 1 dB for good
    low = [i for i in range(nf) if f[i] <= 6000]
    i_dip = min(low, key=lambda i: axis_n[i])
    i_sm = min(low, key=lambda i: axis_s[i])
    above = [i for i in range(nf) if f[i_dip] < f[i] <= 3 * f[i_dip]]
    i_bump = max(above, key=lambda i: axis_s[i]) if above else i_dip
    settled = f[0]
    for i in range(nf - 1, -1, -1):
        if abs(axis_s[i]) > 1.0:
            settled = f[i + 1] if i + 1 < nf else float("nan")
            break
    i_wm = min(low, key=lambda i: wmean_s[i])
    notch = {"hz": f[i_dip], "narrow_db": axis_n[i_dip], "smooth_db": axis_s[i_sm], "smooth_hz": f[i_sm], "window_mean_smooth_db": wmean_s[i_wm], "bump_db": axis_s[i_bump], "bump_hz": f[i_bump], "bump_window_mean_db": max((wmean_s[i] for i in above), default=0.0), "within_1db_above_hz": settled}

    def displaced(lo, hi):
        """∫ |window-mean smoothed change| d(log2 f): how much of the window's energy is moved, in dB·octaves."""
        t = 0.0
        for i in range(nf - 1):
            if f[i] >= lo and f[i + 1] <= hi:
                t += 0.5 * (abs(wmean_s[i]) + abs(wmean_s[i + 1])) * math.log2(f[i + 1] / f[i])
        return t
    return {
        "notch": notch,
        "displaced_db_oct": {"1.25-4k": displaced(1250, 4000), "4-12k": displaced(4000, 12000)},
        "shape_smooth_db": shape_s,
        "freqs": f,
        "axis_narrow_db": axis_n,
        "axis_smooth_db": axis_s,
        "window_worst_narrow_db": worst_n,
        "window_worst_smooth_db": worst_s,
        "window_mean_smooth_db": wmean_s,
        "beamwidth_change_h_deg": bw["h"],
        "beamwidth_change_v_deg": bw["v"],
        "power_db": power,
        "deepest_axis_dip": {"hz": f[i_dip], "db": axis_n[i_dip]},
        "bands": bands,
    }


def throat_distance(x, angle_deg, horn="runs/probes/mid/horn.json"):
    """Straight-line distance from the centre of the throat to the port's place on the wall (mm), from the
    wall profiles `mid-horn` wrote; the wall between the two principal planes is taken as an ellipse."""
    try:
        h = json.load(open(horn))
    except OSError:
        return float("nan")

    def at(line):
        pts = sorted(line)
        for (z0, r0), (z1, r1) in zip(pts, pts[1:]):
            if z0 <= x <= z1 and z1 > z0:
                return r0 + (r1 - r0) * (x - z0) / (z1 - z0)
        return float("nan")

    a, b, t = at(h["wall_h"]), at(h["wall_v"]), math.radians(angle_deg)
    return math.hypot(x, 1.0 / math.sqrt((math.cos(t) / a) ** 2 + (math.sin(t) / b) ** 2))
