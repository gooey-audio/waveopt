"""Measured polars (REW text exports) against a BEM run.

One REW "Export measurement as text" file per angle, in one directory, named
by plane and signed angle: `h_0.txt`, `h_+30.txt`, `h_-30.txt`, `v_20.txt`.
Lines starting with `*` are REW's header; the data columns are frequency
(Hz), SPL (dB) and optionally phase. Export unsmoothed: the measurement is
smoothed here (1/N octave on power) before it is sampled at the run's
frequencies.

Only the shape of the polars is compared. Each plane is normalized to its
own 0° response, so the driver's on-axis response and the BEM's 1 m/s
piston drop out. When only one side of a plane was measured (0…+90°), the
horn is assumed mirror-symmetric and the other side is filled in.

    python -m waveopt_studio compare --sim run.json --meas meas/ -o compare.png
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from . import metrics

FILE_RE = re.compile(r"^(?P<plane>[hv])[_-]?(?P<angle>[+-]?\d+(?:\.\d+)?)(?:deg)?$", re.I)
CURVE_ANGLES = (15, 30, 45, 60, 90)


def read_rew(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Frequency (Hz) and SPL (dB) columns of a REW text export."""
    rows = []
    for line in Path(path).read_text(errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith(("*", "#", ";")):
            continue
        parts = re.split(r"[\s,;]+", line)
        try:
            f, s = float(parts[0]), float(parts[1])
        except (ValueError, IndexError):
            continue  # column titles and other text
        if f > 0:
            rows.append((f, s))
    if len(rows) < 2:
        raise ValueError(f"{path}: no frequency/SPL data")
    a = np.array(sorted(rows))
    return a[:, 0], a[:, 1]


def load_dir(path: Path) -> dict[str, dict[float, tuple[np.ndarray, np.ndarray]]]:
    """{plane: {angle: (freqs, spl)}} from a directory of per-angle exports."""
    out: dict[str, dict[float, tuple[np.ndarray, np.ndarray]]] = {}
    for p in sorted(Path(path).iterdir()):
        m = FILE_RE.match(p.stem)
        if m and p.is_file():
            out.setdefault(m["plane"].lower(), {})[float(m["angle"])] = read_rew(p)
    if not out:
        raise ValueError(f"{path}: no files named like h_+30.txt / v_-20.txt")
    return out


def smooth_at(freqs: np.ndarray, spl_db: np.ndarray, at: np.ndarray, fraction: float) -> np.ndarray:
    """1/fraction-octave power average of (freqs, spl_db) centred on each `at`."""
    if fraction <= 0:
        return np.interp(np.log(at), np.log(freqs), spl_db)
    half = 2.0 ** (0.5 / fraction)
    lin = 10.0 ** (spl_db / 10.0)
    out = np.empty(len(at))
    for i, fc in enumerate(at):
        m = (freqs >= fc / half) & (freqs <= fc * half)
        out[i] = 10.0 * np.log10(lin[m].mean()) if m.any() else np.interp(np.log(fc), np.log(freqs), spl_db)
    return out


def _mirrored(curves: dict[float, np.ndarray]) -> dict[float, np.ndarray]:
    if all(a >= 0 for a in curves) or all(a <= 0 for a in curves):
        curves = {**curves, **{-a: c for a, c in curves.items() if a != 0}}
    return dict(sorted(curves.items()))


def _sim_at(norm: np.ndarray, angles: np.ndarray, want: np.ndarray) -> np.ndarray:
    """Sim normalized dB (F, A) linearly interpolated onto angles `want`."""
    return np.stack([np.interp(want, angles, row) for row in norm])


def compare(sim: dict, meas: dict, smooth: float = 6.0, band: tuple[float, float] = (1500.0, 16000.0)) -> dict:
    """Errors (measured − sim, dB) and beamwidths per plane. `sim` is a
    `solve -o` analysis; `meas` comes from `load_dir`."""
    f_all = np.asarray(sim["freqs"], float)
    s_angles = np.asarray(sim["angles"], float)
    out: dict = {"smoothing_octave": f"1/{smooth:g}" if smooth > 0 else "none", "planes": {}}
    for plane, files in meas.items():
        if 0.0 not in files:
            raise ValueError(f"plane {plane}: no 0° measurement to normalize to")
        f_lo = max(band[0], max(f[0] for f, _ in files.values()))
        f_hi = min(band[1], min(f[-1] for f, _ in files.values()))
        fm = (f_all >= f_lo) & (f_all <= f_hi)
        if fm.sum() < 2:
            raise ValueError(f"plane {plane}: the measurement and the run share no band in {band}")
        f = f_all[fm]
        curves = _mirrored({a: smooth_at(fr, s, f, smooth) for a, (fr, s) in files.items()})
        angles = np.array(list(curves))
        m_spl = np.stack([curves[a] for a in angles], axis=1)  # (F, A)
        m_norm = metrics.normalized(m_spl, angles)
        s_norm = _sim_at(np.asarray(sim[f"norm_{plane}"], float)[fm], s_angles, angles)
        err = m_norm - s_norm
        bw_m = np.array([metrics.beamwidth(r, angles) for r in m_norm])
        # Sim beamwidth from the same angle samples, so sparse measurement
        # steps bias both alike; the full-grid value is reported too.
        bw_s = np.array([metrics.beamwidth(r, angles) for r in s_norm])
        bw_full = np.asarray(sim[f"beamwidth_{plane}"], float)[fm]
        side = angles[angles > 0]
        out["planes"][plane] = {
            "freqs": f.tolist(),
            "angles": angles.tolist(),
            "measured_angles": sorted(files),
            "norm_measured": m_norm.tolist(),
            "norm_sim": s_norm.tolist(),
            "rms_db": {f"{a:g}": float(np.sqrt(np.mean(err[:, angles == a] ** 2))) for a in side},
            "max_db": {f"{a:g}": float(np.max(np.abs(err[:, angles == a]))) for a in side},
            "beamwidth_measured": bw_m.tolist(),
            "beamwidth_sim": bw_s.tolist(),
            "beamwidth_sim_full_grid": bw_full.tolist(),
            "beamwidth_error_pct_rms": float(100 * np.sqrt(np.mean((bw_m / bw_s - 1.0) ** 2))),
            "pattern_control_hz": {"measured": metrics.control_band(f, bw_m)[0], "sim": metrics.control_band(f, bw_s)[0]},
        }
    return out


# Reference palette (dataviz skill): categorical slots in order, recessive ink.
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4")
INK, INK_2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
DIVERGING = ("#1c5cab", "#86b6ef", "#f0efec", "#f0a3a2", "#e34948")  # blue <-> red, gray midpoint


def plot(result: dict, out: Path, title: str = "") -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    planes = list(result["planes"])
    fig, axes = plt.subplots(len(planes), 3, figsize=(16, 4.6 * len(planes)), squeeze=False, constrained_layout=True)
    cmap = LinearSegmentedColormap.from_list("div", DIVERGING)
    ticks = [2000, 4000, 8000, 16000]
    for row, plane in zip(axes, planes):
        r = result["planes"][plane]
        f = np.array(r["freqs"])
        angles = np.array(r["angles"])
        mn, sn = np.array(r["norm_measured"]), np.array(r["norm_sim"])
        name = {"h": "Horizontal", "v": "Vertical"}[plane]
        ax = row[0]
        for color, a in zip(SERIES, [a for a in CURVE_ANGLES if a in angles]):
            i = int(np.flatnonzero(angles == a)[0])
            ax.plot(f, mn[:, i], color=color, lw=2, label=f"{a}°")
            ax.plot(f, sn[:, i], color=color, lw=1.5, ls="--")
            ax.annotate(f"{a}°", (f[-1], mn[-1, i]), xytext=(4, 0), textcoords="offset points", va="center", color=INK_2, fontsize=9)
        ax.plot([], [], color=INK_2, lw=2, label="measured")
        ax.plot([], [], color=INK_2, lw=1.5, ls="--", label="BEM")
        ax.set_ylim(-30, 5)
        ax.set_ylabel("dB re 0°")
        ax.set_title(f"{name}: off-axis, normalized", color=INK, loc="left")
        ax.legend(frameon=False, fontsize=9, ncol=2, loc="lower left")
        ax = row[1]
        ax.plot(f, r["beamwidth_measured"], color=SERIES[0], lw=2, label="measured")
        ax.plot(f, r["beamwidth_sim"], color=SERIES[1], lw=2, ls="--", label="BEM")
        ax.set_ylim(0, 200)
        ax.set_ylabel("−6 dB beamwidth (°)")
        ax.set_title(f"{name}: beamwidth (RMS error {r['beamwidth_error_pct_rms']:.0f}%)", color=INK, loc="left")
        ax.legend(frameon=False, fontsize=9)
        ax = row[2]
        err = mn - sn
        im = ax.pcolormesh(f, angles, err.T, cmap=cmap, vmin=-6, vmax=6, shading="nearest")
        ax.set_ylabel("angle (°)")
        ax.set_title(f"{name}: measured − BEM (dB)", color=INK, loc="left")
        fig.colorbar(im, ax=ax, label="dB")
        for ax in row:
            ax.set_xscale("log")
            ax.set_xticks([t for t in ticks if f[0] <= t <= f[-1]])
            ax.set_xticklabels([f"{t // 1000}k" for t in ticks if f[0] <= t <= f[-1]])
            ax.minorticks_off()
            ax.set_xlabel("Hz")
            ax.tick_params(colors=INK_2, labelsize=9)
            for s in ax.spines.values():
                s.set_color(GRID)
            if ax is not row[2]:
                ax.grid(color=GRID, lw=0.8)
    if title:
        fig.suptitle(title, color=INK, x=0.01, ha="left")
    fig.savefig(out, dpi=120)
    plt.close(fig)


def summary(result: dict) -> dict:
    """The per-plane numbers without the curves."""
    keep = ("measured_angles", "rms_db", "max_db", "beamwidth_error_pct_rms", "pattern_control_hz")
    return {
        "smoothing_octave": result["smoothing_octave"],
        "planes": {p: {"band_hz": [r["freqs"][0], r["freqs"][-1]], **{k: r[k] for k in keep}} for p, r in result["planes"].items()},
    }


def run(sim_path: Path, meas_dir: Path, out: Path, smooth: float = 6.0, band: tuple[float, float] = (1500.0, 16000.0)) -> dict:
    sim = json.loads(Path(sim_path).read_text())
    result = compare(sim, load_dir(meas_dir), smooth=smooth, band=band)
    plot(result, out, title=f"{Path(meas_dir).name} vs {Path(sim_path).name}")
    s = summary(result)
    out.with_suffix(".json").write_text(json.dumps(s, indent=1))
    return s
