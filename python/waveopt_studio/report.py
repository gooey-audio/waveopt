"""PDF design report: BEM charts, characteristics and a print/assembly sheet.

`python -m waveopt_studio report design.json --analysis analysis.json -o out.pdf`
builds the print kit itself (see split.py) for renders and part sizes.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import numpy as np

# Reference palette (dataviz skill): categorical slots in fixed order,
# blue sequential ramp, recessive chrome.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"]
BLUE_RAMP = ["#fcfcfb", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
INK, INK2, MUTED, GRID, AXIS, SURFACE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", "#fcfcfb"
PAGE = (11.0, 8.5)


def _style():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans"],
        "font.size": 9,
        "axes.edgecolor": AXIS,
        "axes.labelcolor": INK2,
        "axes.titlecolor": INK,
        "axes.titlesize": 11,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.grid": True,
        "axes.facecolor": SURFACE,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "lines.linewidth": 2.0,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "pdf.fonttype": 42,
    })
    return plt


def _hz(x, _pos=None) -> str:
    return f"{x / 1000:g}k" if x >= 1000 else f"{x:g}"


def _logx(ax, lo=250, hi=20000):
    from matplotlib.ticker import FuncFormatter, NullFormatter

    ax.set_xscale("log")
    ax.set_xlim(lo, hi)
    ax.set_xticks([t for t in (250, 500, 1000, 2000, 5000, 10000, 20000) if lo <= t <= hi])
    ax.xaxis.set_major_formatter(FuncFormatter(_hz))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlabel("Frequency (Hz)")


def _legend(leg, lw=2.5):
    for ln in leg.get_lines():
        ln.set_linewidth(lw)
    return leg


def _page(plt, title: str, subtitle: str = ""):
    fig = plt.figure(figsize=PAGE)
    fig.text(0.05, 0.955, title, fontsize=16, fontweight="bold", color=INK, va="top")
    if subtitle:
        fig.text(0.05, 0.915, subtitle, fontsize=9.5, color=INK2, va="top")
    return fig


def _footer(fig, design_name: str, n: int):
    fig.text(0.05, 0.02, f"{design_name} · WaveOpt Studio report", fontsize=7.5, color=MUTED)
    fig.text(0.95, 0.02, str(n), fontsize=7.5, color=MUTED, ha="right")


def _first_cross(f, y, level):
    """First frequency where y rises through `level` (log interpolation)."""
    for i in range(1, len(f)):
        if y[i - 1] < level <= y[i]:
            t = (level - y[i - 1]) / (y[i] - y[i - 1])
            return float(np.exp(np.log(f[i - 1]) + t * (np.log(f[i]) - np.log(f[i - 1]))))
    return None


def characteristics(a: dict) -> dict:
    f = np.asarray(a["freqs"])
    band = (f >= 1000) & (f <= 10000)
    spdi = np.asarray(a["spin"]["spdi"])
    on = np.asarray(a["spin"]["on_axis"])
    re = np.asarray(a["impedance_norm"]["re"])
    bh, bv = np.asarray(a["beamwidth_h"]), np.asarray(a["beamwidth_v"])
    return {
        "loading_hz": _first_cross(f, re, 0.5),
        "pattern_control_hz": a["pattern_control_hz"],
        "median_beamwidth": a["median_beamwidth"],
        "bw_range_h": (float(bh[band].min()), float(bh[band].max())),
        "bw_range_v": (float(bv[band].min()), float(bv[band].max())),
        "spdi_range": (float(spdi[band].min()), float(spdi[band].max())),
        "onaxis_ripple": float(on[band].max() - on[band].min()),
        "lobing_db": a["lobing_db"],
        "onaxis_dip_db": a["onaxis_dip_db"],
    }


def _crossover_advice(a: dict, ch: dict, driver_xo: float | None) -> tuple[tuple[float, float], str]:
    """High-pass range: no lower than the driver rating, vertical pattern
    control or light loading (Re 0.3); full loading (Re 0.5) bounds the top."""
    f = np.asarray(a["freqs"])
    re = np.asarray(a["impedance_norm"]["re"])
    pc_h, pc_v = ch["pattern_control_hz"]
    light = _first_cross(f, re, 0.3) or 0.0
    full = ch["loading_hz"] or 0.0
    lo = max(driver_xo or 0.0, max(pc_h, pc_v), light)
    hi = max(lo, full)
    lo, hi = (float(np.ceil(v / 100.0) * 100.0) for v in (lo, hi))
    why = (
        f"Beamwidth is constant from {pc_h:.0f} Hz (H) and {pc_v:.0f} Hz (V). Throat resistance reaches 0.3 at "
        f"{light:.0f} Hz and 0.5 at {full:.0f} Hz; below that the driver sees light loading (more excursion and distortion)"
        + (f"; it is rated from {driver_xo:.0f} Hz" if driver_xo else "")
        + f". Suggested: LR4 (24 dB/oct) high-pass between {lo / 1000:.1f} and {hi / 1000:.1f} kHz."
    )
    return (lo, hi), why


def _render(ax, solids, colors, elev=28, azim=-58, offsets=None, edges=False):
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    light = np.array([0.35, -0.55, 0.75])
    light /= np.linalg.norm(light)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for k, (solid, col) in enumerate(zip(solids, colors)):
        mesh = solid.to_mesh()
        v = np.asarray(mesh.vert_properties)[:, :3].astype(float)
        if offsets is not None:
            v = v + np.asarray(offsets[k])
        t = np.asarray(mesh.tri_verts)
        tris = v[t]
        n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        shade = 0.42 + 0.58 * np.clip(n @ light, 0, 1)
        base = np.array([int(col[i : i + 2], 16) / 255 for i in (1, 3, 5)])
        fc = np.c_[np.outer(shade, base), np.ones(len(shade))]
        ax.add_collection3d(Poly3DCollection(tris, facecolors=fc, edgecolors="none" if not edges else (0, 0, 0, 0.15), linewidths=0.1))
        lo, hi = np.minimum(lo, v.min(0)), np.maximum(hi, v.max(0))
    c, r = (lo + hi) / 2, (hi - lo).max() / 2
    ax.set_xlim(c[0] - r, c[0] + r)
    ax.set_ylim(c[1] - r, c[1] + r)
    ax.set_zlim(c[2] - r, c[2] + r)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()


def _wrap(fig, x, y, text, width=60, size=9, color=INK2, line=0.024):
    for para in text.split("\n"):
        for ln in textwrap.wrap(para, width) or [""]:
            fig.text(x, y, ln, fontsize=size, color=color, va="top")
            y -= line
    return y


def _driver_holes(drv: dict) -> str:
    """What the driver bolts go into: printed threads, heat-set inserts or
    through holes with nuts."""
    if drv.get("hole_style") == "thread":
        return f"M{drv.get('thread_diameter', 6):g} printed threads"
    if drv.get("hole_style") == "through":
        return f"M{drv.get('thread_diameter', 6):g} through-bolts with nuts"
    return "M6 heat-set inserts"


def _table(fig, x, y, rows, col2=0.2, size=9, line=0.026, key_color=INK2, val_color=INK):
    for k, v in rows:
        fig.text(x, y, k, fontsize=size, color=key_color, va="top")
        fig.text(x + col2, y, v, fontsize=size, color=val_color, va="top", fontweight="bold")
        y -= line
    return y


def build(
    design: dict,
    analysis: dict,
    parts: dict,
    kit: dict,
    out: Path,
    quick: dict | None = None,
    convergence: list[dict] | None = None,
    driver: str | None = None,
    driver_xo: float | None = None,
    alternative: str | None = None,
) -> Path:
    plt = _style()
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.colors import LinearSegmentedColormap

    a = analysis
    name = design.get("name", "Waveguide")
    f = np.asarray(a["freqs"])
    ang = np.asarray(a["angles"])
    ch = characteristics(a)
    xo_range, xo_why = _crossover_advice(a, ch, driver_xo)
    pr = kit["print"]
    full_vol = kit["parts"]["full"]["volume_cm3"]
    grams = pr.get("est_grams", 0.0)
    rim, prof, drv, fp = design["rim"], design["profile"], design["print"]["driver"], design["faceplate"]
    mount = design.get("mount", {})
    lip = fp.get("style") == "roundover"
    free = lip or mount.get("mode") == "free"
    mr = a.get("mesh_resolution", {})
    horn_tag = next((t for t in mr.get("tags", []) if t["name"] == "horn"), None)
    page = 0

    with PdfPages(out) as pdf:
        # ---------------------------------------------------------------- 1. summary
        page += 1
        kind = "Free-standing" if free else "Baffle-mounted"
        fig = _page(plt, name, f"{kind} waveguide for a 1\" compression driver · BEM characteristics and print kit")
        fig.text(0.05, 0.86, f"{a['score']:.1f}", fontsize=40, fontweight="bold", color=INK, va="top")
        fig.text(0.05, 0.775, f"Studio score / 100 · {a['verdict']}", fontsize=10, color=INK2, va="top")
        y = 0.73
        sub = [(k.replace("_", " ").capitalize(), f"{v * 100:.0f}%  (weight {a['weights'][k]})") for k, v in a["subscores"].items()]
        y = _table(fig, 0.05, y, sub, col2=0.17, size=8.5, line=0.024)
        y -= 0.02
        fig.text(0.05, y, "Characteristics (BEM, 1–10 kHz unless noted)", fontsize=11, fontweight="bold", color=INK, va="top")
        y -= 0.035
        mh, mv = ch["median_beamwidth"]
        rows = [
            ("Median −6 dB beamwidth", f"{mh:.0f}° H × {mv:.0f}° V"),
            ("Beamwidth range", f"H {ch['bw_range_h'][0]:.0f}–{ch['bw_range_h'][1]:.0f}°, V {ch['bw_range_v'][0]:.0f}–{ch['bw_range_v'][1]:.0f}°"),
            ("Constant beamwidth from", f"{ch['pattern_control_hz'][0]:.0f} Hz H, {ch['pattern_control_hz'][1]:.0f} Hz V"),
            ("Throat loading (Re ≥ 0.5)", f"from {ch['loading_hz']:.0f} Hz" if ch["loading_hz"] else "n/a"),
            ("Sound-power DI", f"{ch['spdi_range'][0]:.1f}–{ch['spdi_range'][1]:.1f} dB"),
            ("On-axis variation", f"{ch['onaxis_ripple']:.1f} dB peak-to-peak"),
            ("Lobing / on-axis dip", f"{ch['lobing_db']:.2f} dB / {ch['onaxis_dip_db']:.2f} dB"),
        ]
        y = _table(fig, 0.05, y, rows, col2=0.2, size=9)
        y -= 0.02
        fig.text(0.05, y, "Strengths", fontsize=10, fontweight="bold", color=INK, va="top")
        y -= 0.03
        for n in a["notes_good"]:
            y = _wrap(fig, 0.06, y, "+ " + n, width=78, size=8, line=0.021)
        y -= 0.008
        fig.text(0.05, y, "Caveats", fontsize=10, fontweight="bold", color=INK, va="top")
        y -= 0.03
        for n in a["notes_bad"]:
            n = n.split(". This is a guideline")[0] + ("." if "guideline" in n else "")
            y = _wrap(fig, 0.06, y, "– " + n, width=78, size=8, line=0.021)

        x2 = 0.56
        fig.text(x2, 0.86, "Geometry", fontsize=11, fontweight="bold", color=INK, va="top")
        size = pr["size_mm"]
        geo = [
            ("Mouth (rim)", f"{rim['width']:.0f} × {rim['height']:.0f} mm {rim['shape']} (n={rim.get('exponent', 2):g})"),
            ("Depth / throat", f"{design['depth']:.0f} mm / {design['throat']['diameter']:.1f} mm, {design['throat'].get('angle_deg', 0):g}° entry"),
            ("Coverage target", f"{prof.get('coverage_h_deg', 0):.0f}° H × {prof.get('coverage_v_deg', 0):.0f}° V ({prof.get('coverage_mode', 'auto')})"),
            ("Creases", ", ".join(f"{c['kind']} ×{c['harmonic']} {c['amplitude_deg']:g}°" for c in design.get("creases", [])) + f", twist {design.get('crease_twist_deg', 0):g}°"),
            ("Flutes", f"{design['flutes']['count']} × {design['flutes']['depth']:g} mm" if design.get("flutes", {}).get("count") else "none"),
            ("Overall part", f"{size[0]:.0f} × {size[1]:.0f} × {size[2]:.0f} mm, ~{grams:.0f} g PLA"),
            ("Faceplate", f"Rolled lip R{fp.get('lip_radius', 12):g} mm (no faceplate)" if lip else f"{fp['thickness']:g} mm, {fp['hole_count']} × Ø{fp['hole_diameter']:g} mm countersunk"),
            ("Simulated on", "the part alone (free-standing)" if mount.get("mode") == "free" else f"{mount.get('baffle_width', 0):.0f} × {mount.get('baffle_height', 0):.0f} mm baffle, {mount.get('box_depth', 0):.0f} mm box"),
        ]
        y2 = _table(fig, x2, 0.825, geo, col2=0.14, size=8.5, line=0.025)
        y2 -= 0.02
        fig.text(x2, y2, "Driver and crossover", fontsize=11, fontweight="bold", color=INK, va="top")
        y2 -= 0.035
        drv_rows = [
            ("Driver", driver or "1\" exit compression driver"),
            ("Mount", f"{drv['bolt_count']} × {_driver_holes(drv)} on Ø{drv['bolt_circle']:g} mm, at {drv['angle_deg']:g}°"),
        ]
        y2 = _table(fig, x2, y2, drv_rows, col2=0.14, size=8.5, line=0.025)
        y2 = _wrap(fig, x2, y2 - 0.005, xo_why, width=66, size=8.5, line=0.022)
        if alternative:
            y2 = _wrap(fig, x2, y2 - 0.01, alternative, width=66, size=8.5, line=0.022)
        y2 -= 0.015
        fig.text(x2, y2, "Simulation", fontsize=11, fontweight="bold", color=INK, va="top")
        y2 -= 0.035
        sim = [
            f"Native Rust Burton–Miller BEM, {len(f)} frequencies {f[0]:.0f} Hz–{f[-1] / 1000:.0f} kHz, polars every {ang[1] - ang[0]:g}° at 2 m.",
        ]
        steps = [r for r in (convergence or []) if r["type"] == "refinement"]
        if steps:
            worst_p = max(r["complex_pressure_relative_l2"] for r in steps)
            worst_b = max(max(r["beamwidth_change_deg"].values()) for r in steps)
            top = max(r["frequency_hz"] for r in steps)
            ok = all(r["within_tolerances"] for r in steps)
            sim.append(
                f"Mesh refinement on this geometry (page 8): up to {top / 1000:g} kHz, results moved at most "
                f"{100 * worst_p:.1f}% in pressure and {worst_b:.1f}° in beamwidth"
                + (" (within the 2% / 2° screening tolerance)." if ok else "; some steps exceed the 2% / 2° tolerance.")
            )
        elif horn_tag:
            sim.append(
                f"Horn mesh: longest edge {horn_tag['max_edge_mm']:.1f} mm, about 6 elements per wavelength up to "
                f"{horn_tag['guideline_frequency_hz'] / 1000:.1f} kHz. Above that, treat detail as indicative (see page 8)."
            )
        for s in sim:
            y2 = _wrap(fig, x2, y2, s, width=66, size=8.5, line=0.022)
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 2. renders
        page += 1
        fig = _page(plt, "The part", "Rendered from the exported STLs. Quarters exploded to show seams, seam keys and the 45° driver inserts.")
        full = parts["full"]
        ax = fig.add_axes([0.02, 0.47, 0.4, 0.4], projection="3d")
        _render(ax, [full], ["#9ec5f4"], elev=38, azim=-62)
        fig.text(0.05, 0.86, "Assembled, from the mouth", fontsize=10, fontweight="bold", color=INK, va="top")
        ax = fig.add_axes([0.02, 0.05, 0.4, 0.4], projection="3d")
        _render(ax, [full], ["#9ec5f4"], elev=-50, azim=-62)
        fig.text(0.05, 0.45, "Assembled, from the rear (driver face)", fontsize=10, fontweight="bold", color=INK, va="top")
        quarters = [parts[f"quarter-{i}"] for i in range(1, 5)]
        dirs = [(1, 1), (-1, 1), (-1, -1), (1, -1)]
        offs = [(30 * dx, 30 * dy, 0) for dx, dy in dirs]
        ax = fig.add_axes([0.42, 0.14, 0.56, 0.72], projection="3d")
        _render(ax, quarters, [SERIES[0], SERIES[2], SERIES[1], SERIES[3]], elev=40, azim=-62, offsets=offs)
        fig.text(0.47, 0.86, "Quarters 1–4, exploded", fontsize=10, fontweight="bold", color=INK, va="top")
        _wrap(fig, 0.47, 0.13, "Q1 blue (+X +Y), Q2 aqua (−X +Y), Q3 orange (−X −Y), Q4 yellow (+X −Y), viewed from the mouth. "
              f"Driver inserts land on the 45° diagonals, one per quarter with the 4-bolt pattern. {'The' if lip else 'Each quarter carries two faceplate holes; the'} pegs, rails and sockets on the cut faces register the seams.",
              width=85, size=8.5, line=0.022)
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 3. polar maps
        page += 1
        fig = _page(plt, "Directivity maps", "Normalized to on-axis. Contours at −3, −6 (bold) and −10 dB. 0° is on-axis; ±90° is the baffle plane.")
        cmap = LinearSegmentedColormap.from_list("blue_seq", BLUE_RAMP)
        keep = np.abs(ang) <= 90
        for k, (key, label) in enumerate((("norm_h", "Horizontal"), ("norm_v", "Vertical"))):
            ax = fig.add_axes([0.07 + 0.46 * k, 0.12, 0.38, 0.72])
            z = np.asarray(a[key])[:, keep].T
            z = np.clip(z, -30, 0)
            im = ax.pcolormesh(f, ang[keep], z, cmap=cmap, vmin=-30, vmax=0, shading="gouraud", rasterized=True)
            cs = ax.contour(f, ang[keep], z, levels=[-10, -6, -3], colors=[INK2, INK, INK2], linewidths=[0.6, 1.4, 0.6])
            ax.clabel(cs, fmt="%d", fontsize=7, colors=INK)
            _logx(ax, f[0], f[-1])
            ax.set_yticks(range(-90, 91, 30))
            ax.set_ylabel("Angle (°)")
            ax.set_title(label)
            ax.grid(False)
        cax = fig.add_axes([0.93, 0.12, 0.012, 0.72])
        cb = fig.colorbar(im, cax=cax)
        cb.set_label("dB re on-axis", color=INK2)
        cb.outline.set_visible(False)
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 4. beamwidth + normalized off-axis
        page += 1
        fig = _page(plt, "Beamwidth and off-axis response", "−6 dB beamwidth per plane, and response at 0–90° normalized to on-axis.")
        ax = fig.add_axes([0.07, 0.56, 0.86, 0.3])
        bh, bv = np.asarray(a["beamwidth_h"]), np.asarray(a["beamwidth_v"])
        ax.plot(f, bh, color=SERIES[0], label="Horizontal")
        ax.plot(f, bv, color=SERIES[1], label="Vertical")
        ax.plot(f, bh, "o", color=SERIES[0], ms=3)
        ax.plot(f, bv, "o", color=SERIES[1], ms=3)
        for k, (yv, lab) in enumerate(((prof.get("coverage_h_deg"), "H target"), (prof.get("coverage_v_deg"), "V target"))):
            if yv:
                ax.axhline(yv, color=SERIES[k], lw=0.8, ls=(0, (4, 3)), alpha=0.7)
        if quick:
            ax.plot(quick["freqs"], quick["beamwidth_h"], color=SERIES[0], lw=0.8, alpha=0.5, ls=":", label="H (quick mesh)")
            ax.plot(quick["freqs"], quick["beamwidth_v"], color=SERIES[1], lw=0.8, alpha=0.5, ls=":", label="V (quick mesh)")
        _logx(ax, f[0], f[-1])
        ax.set_ylim(0, 220)
        ax.set_ylabel("Beamwidth (°)")
        ax.set_title("−6 dB beamwidth")
        _legend(ax.legend(loc="upper right", ncol=4, fontsize=8))
        offs_deg = [0, 15, 30, 45, 60, 75, 90]
        shades = ["#0b0b0b", "#0d366b", "#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4"]
        for k, (key, label) in enumerate((("norm_h", "Horizontal"), ("norm_v", "Vertical"))):
            ax = fig.add_axes([0.07 + 0.46 * k, 0.1, 0.4, 0.34])
            z = np.asarray(a[key])
            for d, col in zip(offs_deg, shades):
                i = int(np.argmin(np.abs(ang - d)))
                ax.plot(f, z[:, i], color=col, lw=1.6 if d else 1.2, label=f"{d}°")
            _logx(ax, f[0], f[-1])
            ax.set_ylim(-30, 4)
            ax.set_ylabel("dB re on-axis")
            ax.set_title(f"{label} off-axis, normalized")
            if k == 1:
                _legend(ax.legend(loc="lower left", ncol=4, fontsize=7.5))
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 5. spinorama + DI
        page += 1
        fig = _page(plt, "CTA-2034 style curves", "Waveguide on its simulated baffle with a constant-velocity source, so absolute level follows source loading.\nCurves are offset to put on-axis at 0 dB (1–10 kHz mean).")
        sp = a["spin"]
        band = (f >= 1000) & (f <= 10000)
        ref = float(np.mean(np.asarray(sp["on_axis"])[band]))
        ax = fig.add_axes([0.07, 0.42, 0.86, 0.43])
        names = [("on_axis", "On-axis"), ("listening_window", "Listening window"), ("early_reflections", "Early reflections"), ("sound_power", "Sound power"), ("pir", "Predicted in-room")]
        for k, (key, lab) in enumerate(names):
            ax.plot(f, np.asarray(sp[key]) - ref, color=SERIES[k], label=lab, lw=2.0 if k < 2 else 1.6)
        _logx(ax, f[0], f[-1])
        ax.set_ylim(-35, 10)
        ax.set_ylabel("dB (relative)")
        ax.set_title("Spinorama")
        _legend(ax.legend(loc="lower right", ncol=3, fontsize=8))
        ax = fig.add_axes([0.07, 0.08, 0.86, 0.25])
        ax.plot(f, sp["spdi"], color=SERIES[0], label="Sound-power DI")
        ax.plot(f, sp["erdi"], color=SERIES[1], label="Early-reflections DI")
        _logx(ax, f[0], f[-1])
        ax.set_ylim(0, 14)
        ax.set_ylabel("DI (dB)")
        ax.set_title("Directivity index")
        _legend(ax.legend(loc="upper left", ncol=2, fontsize=8))
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 6. impedance
        page += 1
        fig = _page(plt, "Throat acoustic impedance", "Normalized to ρc/S at the throat. Re → 1 means the guide loads the driver like an infinite tube;\nripple in Re comes from mouth reflections.")
        ax = fig.add_axes([0.07, 0.12, 0.86, 0.7])
        z = a["impedance_norm"]
        ax.plot(f, z["re"], color=SERIES[0], label="Re (resistance)")
        ax.plot(f, z["im"], color=SERIES[1], label="Im (reactance)")
        ax.axhline(1.0, color=AXIS, lw=0.8)
        if ch["loading_hz"]:
            ax.axvline(ch["loading_hz"], color=MUTED, lw=0.8, ls=(0, (4, 3)))
            ax.text(ch["loading_hz"] * 1.03, 0.47, f"Re = 0.5 at {ch['loading_hz']:.0f} Hz", fontsize=8, color=INK2, va="top")
        ax.axvspan(*xo_range, color=SERIES[2], alpha=0.12, lw=0)
        ax.text(xo_range[0] * 0.97, 1.32, f"suggested crossover\n{xo_range[0] / 1000:.1f}–{xo_range[1] / 1000:.1f} kHz", fontsize=8, color=INK2, ha="right", va="top")
        _logx(ax, f[0], f[-1])
        ax.set_ylim(-0.2, 1.4)
        ax.set_ylabel("Normalized impedance")
        _legend(ax.legend(loc="upper left", fontsize=8.5))
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 7. polar plots
        page += 1
        fig = _page(plt, "Polar response", "Normalized to on-axis at each frequency, front half-space (baffle at ±90°). Rings every 6 dB.")
        pick = [1000, 2000, 4000, 8000, 16000]
        idx = [int(np.argmin(np.abs(np.log(f / p)))) for p in pick]
        for k, (key, label) in enumerate((("norm_h", "Horizontal"), ("norm_v", "Vertical"))):
            ax = fig.add_axes([0.03 + 0.5 * k, 0.12, 0.43, 0.8], projection="polar")
            ax.set_theta_zero_location("N")
            ax.set_theta_direction(-1)
            ax.set_thetamin(-90)
            ax.set_thetamax(90)
            z = np.asarray(a[key])
            for c, i in enumerate(idx):
                ax.plot(np.radians(ang[keep]), np.clip(z[i, keep], -30, 0) + 30, color=SERIES[c], lw=1.6, label=f"{f[i] / 1000:.1f} kHz")
            ax.set_ylim(0, 31)
            ax.set_yticks([6, 12, 18, 24, 30])
            ax.set_yticklabels(["−24", "−18", "−12", "−6", "0"], fontsize=7, color=MUTED)
            ax.set_xticks(np.radians(range(-90, 91, 30)))
            fig.text(0.05 + 0.49 * k, 0.8, label, fontsize=11, fontweight="bold", color=INK, va="top")
            ax.grid(color=GRID, lw=0.6)
            if k == 1:
                h, lab = ax.get_legend_handles_labels()
                _legend(fig.legend(h, lab, loc="lower center", bbox_to_anchor=(0.5, 0.1), ncol=5, fontsize=9))
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 8. confidence
        page += 1
        fig = _page(plt, "How far to trust the simulation", "Mesh-resolution guideline and a refinement check on this exact geometry.")
        y = 0.86
        if mr.get("tags"):
            rows = [(t["name"].capitalize(), f"longest edge {t['max_edge_mm']:.1f} mm → 6 el/λ up to {t['guideline_frequency_hz'] / 1000:.1f} kHz") for t in mr["tags"]]
            y = _table(fig, 0.05, y, rows, col2=0.13, size=9)
            y = _wrap(fig, 0.05, y - 0.01, "The 6 elements/wavelength rule is conservative. The enclosure is the large, flat baffle and box, where coarse elements matter least. The horn surface is what shapes directivity.", width=120, size=8.5)
        if quick:
            y -= 0.02
            qc = characteristics(quick)
            rows = [
                ("Quick mesh (16 freqs to 16 kHz)", f"score {quick['score']:.1f}, median {qc['median_beamwidth'][0]:.0f}° × {qc['median_beamwidth'][1]:.0f}°"),
                ("Full mesh (32 freqs to 20 kHz)", f"score {a['score']:.1f}, median {ch['median_beamwidth'][0]:.0f}° × {ch['median_beamwidth'][1]:.0f}°"),
            ]
            y = _table(fig, 0.05, y, rows, col2=0.25, size=9)
        if convergence:
            meshes = [r for r in convergence if r["type"] == "mesh"]
            steps = [r for r in convergence if r["type"] == "refinement"]
            summ = next((r for r in convergence if r["type"] == "summary"), None)
            y -= 0.02
            sizes = " → ".join(f"×{m['scale']:g} ({m['unknowns']} el.)" for m in meshes)
            fig.text(0.05, y, "Refinement study on this geometry", fontsize=11, fontweight="bold", color=INK, va="top")
            y -= 0.03
            y = _wrap(fig, 0.05, y, f"Element size {sizes}, {meshes[0]['precision']} solver. Change between successive meshes; "
                      "the screening tolerances are 2% pressure, 2% impedance and 2° beamwidth.", width=130, size=8.5)
            y -= 0.008
            hdr = ("Refinement", "Frequency", "Pressure Δ (L2, H+V arcs)", "Throat impedance Δ", "Beamwidth Δ H / V", "Within tolerance")
            xs = [0.05, 0.17, 0.27, 0.45, 0.6, 0.75]
            for x, h in zip(xs, hdr):
                fig.text(x, y, h, fontsize=8.5, color=MUTED, va="top")
            y -= 0.026
            for c in steps:
                bw = c["beamwidth_change_deg"]
                vals = (
                    f"×{c['from_scale']:g} → ×{c['to_scale']:g}",
                    _hz(c["frequency_hz"]) + "Hz",
                    f"{100 * c['complex_pressure_relative_l2']:.1f}%",
                    f"{100 * c['complex_impedance_relative_error']:.1f}%",
                    f"{bw.get('h', 0):.1f}° / {bw.get('v', 0):.1f}°",
                    "yes" if c["within_tolerances"] else "no",
                )
                for x, v in zip(xs, vals):
                    fig.text(x, y, v, fontsize=8.5, color=INK, va="top")
                y -= 0.023
            if summ:
                y = _wrap(fig, 0.05, y - 0.01, summ.get("note", ""), width=130, size=8.5)
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 9. seams
        page += 1
        seam_kit = kit.get("seam", {"key": "dowels"})
        key_name = {"pegs": "pegs", "rail": "rails", "dowels": "dowels"}[seam_kit["key"]]
        fig = _page(plt, f"Seam faces and {key_name}", f"Cut faces at X = 0 (halves and quarters) and Y = 0 (quarters only), drawn to scale. Circles are the Ø{seam_kit.get('diameter', 3.2):g} mm pegs or sockets; lines are rails.")
        from . import split as _split

        for k, (seam, label, axis) in enumerate((("x", "X = 0 seam", "Y (mm)"), ("y", "Y = 0 seam", "X (mm)"))):
            ax = fig.add_axes([0.07, 0.53 - 0.42 * k, 0.86, 0.32])
            sec = _split._section(parts["full"], seam)
            for g in getattr(sec, "geoms", [sec]):
                xs, ys = g.exterior.xy
                ax.fill(xs, ys, color="#cde2fb", lw=0)
                ax.plot(xs, ys, color=SERIES[0], lw=1.0)
                for hole in g.interiors:
                    hx, hy = hole.xy
                    ax.fill(hx, hy, color=SURFACE, lw=0)
                    ax.plot(hx, hy, color=SERIES[0], lw=1.0)
            rot = _split._FRAMES[seam]
            for pin in (q for q in kit["pins"] if q["seam"] == seam):
                u, v, _w = rot @ np.asarray(pin["center"])
                ax.add_patch(plt.Circle((u, v), pin["diameter"] / 2, fill=False, color=SERIES[1], lw=1.6))
                ax.annotate(f"{u:+.0f}, z {v:.0f}", (u, v), xytext=(0, 9), textcoords="offset points", ha="center", fontsize=7, color=INK2)
            for rail in (q for q in kit.get("rails", []) if q["seam"] == seam):
                uv = np.asarray([rot @ np.asarray(c) for c in rail.get("points", [])])
                if len(uv):
                    ax.plot(uv[:, 0], uv[:, 1], color=SERIES[1], lw=2.4)
            ax.set_aspect("equal")
            ax.set_xlabel(axis)
            ax.set_ylabel("Z (mm)")
            n_rails = sum(q["seam"] == seam for q in kit.get("rails", []))
            ax.set_title(f"{label}: {sum(q['seam'] == seam for q in kit['pins'])} {'pegs' if seam_kit['key'] == 'pegs' else 'dowels'}" + (f", {n_rails} rails" if n_rails else ""))
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------------------------------------------------------- 10. print sheet
        page += 1
        fig = _page(plt, "Print and assembly", "Sized for a 256 × 256 mm bed (Bambu A1). All parts print mouth-up with the rear plate on the bed.")
        hdr = ("File", "Size X × Y × Z (mm)", "Est. mass", "Fits bed")
        xs = [0.05, 0.22, 0.38, 0.47]
        y = 0.86
        for x, h in zip(xs, hdr):
            fig.text(x, y, h, fontsize=8.5, color=MUTED, va="top")
        y -= 0.027
        for pname, rep in kit["parts"].items():
            s = rep["size_mm"]
            g = grams * rep["volume_cm3"] / full_vol if full_vol else 0
            vals = (f"{name.lower().replace(' ', '-')}-{pname}.stl", f"{s[0]:.1f} × {s[1]:.1f} × {s[2]:.1f}", f"{g:.0f} g", "yes" if rep.get("fits_bed") else "NO")
            for x, v in zip(xs, vals):
                fig.text(x, y, v, fontsize=8.5, color=INK, va="top")
            y -= 0.024
        y -= 0.02
        pins = kit["pins"]
        pin_d = pins[0]["diameter"] if pins else 3.2
        pin_l = 2 * pins[0]["depth_each_side"] if pins else 16
        n_x = sum(p["seam"] == "x" for p in pins)
        n_y = sum(p["seam"] == "y" for p in pins)
        fig.text(0.05, y, "Hardware", fontsize=11, fontweight="bold", color=INK, va="top")
        y -= 0.033
        seam_kit = kit.get("seam", {"key": "dowels", "fit": 0.0})
        if seam_kit["key"] == "dowels":
            keys = f"{len(pins)} dowel pins Ø{pin_d:g} × {pin_l:g} mm (steel, or filament for a looser fit): {n_x} across the X = 0 seam (halves and quarters), {n_y} across Y = 0 (quarters only). Sockets are Ø{pin_d + 2 * seam_kit['fit']:g} mm × {pin_l / 2:g} mm deep per side."
        elif seam_kit["key"] == "pegs":
            keys = f"No pins needed: {len(pins)} printed pegs Ø{pin_d:g} mm ({n_x} on X = 0, {n_y} on Y = 0) drop into sockets with {seam_kit['fit']:g} mm clearance, so the parts cannot slide while clamped. Trim a tight peg with a knife."
        else:
            keys = f"No pins needed: printed tongue-and-groove rails ({len(kit.get('rails', []))} in all, {seam_kit.get('rail_width', 6):g} mm wide) lock each seam in every direction{f', plus {len(pins)} pegs where a seam was too short for a rail' if pins else ''}."
        hw = [
            keys,
            (
                f"{drv['bolt_count']} × M{drv.get('thread_diameter', 6):g} bolts for the driver, straight into the printed threads ({drv['hole_depth']:g} mm deep). Run a bolt in to clean each thread after gluing."
                if drv.get("hole_style") == "thread"
                else f"{drv['bolt_count']} × M{drv.get('thread_diameter', 6):g} studs or bolts in the driver, through {f'the {spacer:g} mm spacer and ' if (spacer := drv.get('spacer') or 0) else ''}the {drv['hole_depth']:g} mm flange, each with a washer and nut on the horn side."
                if drv.get("hole_style") == "through"
                else f"{drv['bolt_count']} × M6 heat-set inserts (Ø{drv['hole_diameter']:g} mm holes, {drv['hole_depth']:g} mm deep) and M6 bolts for the driver. Install them after gluing."
            ),
            *([] if lip or not fp.get("hole_count") else [f"{fp['hole_count']} × M4 or #8 countersunk screws through the faceplate into the baffle."]),
            "Glue: 5-minute or 30-minute epoxy (PLA or PETG), or medium CA for PLA.",
        ]
        for s in hw:
            y = _wrap(fig, 0.05, y, "• " + s, width=68, size=8.5, line=0.022)
        x2 = 0.56
        fig.text(x2, 0.86, "Print settings", fontsize=11, fontweight="bold", color=INK, va="top")
        y2 = 0.827
        ps = [
            "PLA or PETG, 0.2 mm layers (0.12–0.16 mm for a smoother horn), 4 walls, 5 top/bottom layers, 20% gyroid infill.",
            "Orientation: as exported (mouth up, rear plate on the bed). The horn is self-supporting.",
            "Supports: tree supports only on the outside (the slim outer body when Printing > Max overhang is above 45°; the rolled lip prints without them). Block supports inside the horn. Quarters can also lie on a cut face."
            if lip
            else "Supports: tree supports only on the outside (the faceplate ledge, and the slim outer body when Printing > Max overhang is above 45°). Block supports inside the horn. Quarters can also lie on a cut face.",
            "Two quarters per plate. Four at once does not fit with clearance.",
        ]
        for s in ps:
            y2 = _wrap(fig, x2, y2, "• " + s, width=64, size=8.5, line=0.022)
        y2 -= 0.015
        fig.text(x2, y2, "Assembly", fontsize=11, fontweight="bold", color=INK, va="top")
        y2 -= 0.033
        steps = [
            "Remove supports and dry-fit all four quarters on their pegs, rails or pins. Lightly sand cut faces flat.",
            f"Glue Q1 + Q4 (right half) and Q2 + Q3 (left half), then the two halves. Clamp face-down on a flat surface so the {'lip' if lip else 'faceplate front'} stays coplanar.",
            "Before the glue sets, check the throat bore is round with a 25 mm dowel or the driver itself.",
            "Fill and sand the seams inside the horn flush, especially near the throat where they matter most acoustically.",
            "Sand the rear driver face flat across the seams, then fit the M6 inserts and bolt on the driver with its gasket.",
        ]
        for i, s in enumerate(steps, 1):
            y2 = _wrap(fig, x2, y2, f"{i}. {s}", width=64, size=8.5, line=0.022)
        _footer(fig, name, page)
        pdf.savefig(fig)
        plt.close(fig)

        d = pdf.infodict()
        d["Title"] = f"{name}: BEM report and print kit"
        d["Author"] = "WaveOpt Studio"
    return out


def cli_add(sub) -> None:
    s = sub.add_parser("report", help="PDF report: BEM charts, characteristics and print kit")
    s.add_argument("design")
    s.add_argument("--analysis", required=True, help="analysis JSON from `solve -o`")
    s.add_argument("--quick", help="optional quick-tier analysis JSON for comparison")
    s.add_argument("--convergence", help="optional bem_convergence.py JSON-lines output")
    s.add_argument("--driver", help="driver name shown in the report")
    s.add_argument("--driver-xo", type=float, help="driver's rated minimum crossover (Hz)")
    s.add_argument("--alternative", help="extra driver note")
    s.add_argument("-o", "--output", default="report.pdf")
    s.set_defaults(fn=_cmd)


def _cmd(args) -> None:
    from . import split
    from .__main__ import _load_design

    design = _load_design(args.design)
    parts, kit = split.print_kit(design)
    load = lambda p: json.loads(Path(p).read_text()) if p else None  # noqa: E731
    conv = None
    if args.convergence:
        conv = [json.loads(ln) for ln in Path(args.convergence).read_text().splitlines() if ln.strip()]
    out = build(
        design,
        load(args.analysis),
        parts,
        kit,
        Path(args.output),
        quick=load(args.quick),
        convergence=conv,
        driver=args.driver,
        driver_xo=args.driver_xo,
        alternative=args.alternative,
    )
    print("wrote", out)
