"""Directivity metrics and the "does it sound decent?" score.

Inputs are complex pressures on horizontal and vertical arcs (−180..180°)
at a set of frequencies, plus the throat radiation impedance. The curves
follow the CTA-2034 definitions (listening window, early reflections,
sound power from the two orbits with spherical-band weights). The 0–100
score and its thresholds are heuristics for screening designs; they are
documented in docs/studio.md and are not a standard.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

P_REF = 20e-6
# Directivity is judged up to this frequency. Above it, a 1" throat beams
# regardless of the horn and the ear is least sensitive; reported separately.
F_TOP = 16500.0
RHO_C = 1.21 * 343.0


def spl(p: np.ndarray) -> np.ndarray:
    return 20.0 * np.log10(np.maximum(np.abs(p), 1e-30) / P_REF)


def energy_mean_db(curves_db: list[np.ndarray] | np.ndarray, weights=None) -> np.ndarray:
    arr = np.asarray(curves_db, dtype=float)
    w = np.ones(arr.shape[0]) if weights is None else np.asarray(weights, float)
    lin = (10.0 ** (arr / 10.0)) * w[:, None]
    return 10.0 * np.log10(lin.sum(axis=0) / w.sum())


@dataclass
class Polars:
    freqs: np.ndarray  # (F,)
    angles: np.ndarray  # (A,) degrees, -180..180
    h: np.ndarray  # (F, A) complex
    v: np.ndarray  # (F, A) complex
    z: np.ndarray | None = None  # (F,) complex radiation impedance (N s/m)
    throat_area_m2: float | None = None

    def sorted(self) -> "Polars":
        order = np.argsort(self.freqs)
        return Polars(
            self.freqs[order],
            self.angles,
            self.h[order],
            self.v[order],
            None if self.z is None else self.z[order],
            self.throat_area_m2,
        )

    def at(self, plane: str, angle: float) -> np.ndarray:
        """SPL (dB) versus frequency at an angle (nearest sample)."""
        i = int(np.argmin(np.abs(self.angles - angle)))
        src = self.h if plane == "h" else self.v
        return spl(src[:, i])


def normalized(spl_db: np.ndarray, angles: np.ndarray) -> np.ndarray:
    """Normalize each frequency row to the on-axis level."""
    i0 = int(np.argmin(np.abs(angles)))
    return spl_db - spl_db[:, i0 : i0 + 1]


def _edge(norm_row: np.ndarray, angles: np.ndarray, level: float, direction: int) -> float:
    """Signed −6 dB crossing (deg) walking from 0° in `direction`; ±180 when none."""
    i = int(np.argmin(np.abs(angles)))
    while 0 <= i + direction < len(angles):
        j = i + direction
        if norm_row[j] <= level:
            a0, a1 = angles[i], angles[j]
            v0, v1 = norm_row[i], norm_row[j]
            t = 0.0 if v1 == v0 else (level - v0) / (v1 - v0)
            return float(a0 + t * (a1 - a0))
        i = j
    return direction * 180.0


def beamwidth(norm_row: np.ndarray, angles: np.ndarray, level: float = -6.0) -> float:
    """−6 dB beamwidth (deg): first crossings walking outward from 0°."""
    return abs(_edge(norm_row, angles, level, +1)) + abs(_edge(norm_row, angles, level, -1))


def beam_edges(norm_row: np.ndarray, angles: np.ndarray, level: float = -6.0) -> tuple[float, float]:
    """Signed −6 dB edges (deg) (negative side, positive side). On the
    vertical arc that is (down, up); the beam aims at their mean."""
    return _edge(norm_row, angles, level, -1), _edge(norm_row, angles, level, +1)


def control_band(freqs: np.ndarray, bw: np.ndarray, tol: float = 0.22) -> tuple[float, float]:
    """Lowest frequency above which beamwidth stays within ±tol of the band
    median (pattern-control frequency) and that median beamwidth."""
    n = len(freqs)
    best_lo = n - 1
    for lo in range(n - 1, -1, -1):
        band = bw[lo:]
        med = float(np.median(band))
        if np.all(np.abs(band / med - 1.0) <= tol):
            best_lo = lo
        else:
            # Allow one outlier at the top end only if the rest is tight.
            break
    med = float(np.median(bw[best_lo:]))
    return float(freqs[best_lo]), med


def control_fraction(freqs: np.ndarray, bw: np.ndarray, f_lo: float = 1000.0, f_hi: float = F_TOP) -> float:
    """Soft, log-frequency-weighted fraction of [f_lo, f_hi] where beamwidth
    stays near the median above 2 kHz (1 inside ±10 %, fading to 0 at ±30 %).
    Continuous, so small solver differences don't flip the score."""
    m = (freqs >= f_lo) & (freqs <= f_hi)
    if m.sum() < 2:
        return float("nan")
    ref_band = (freqs >= 2000.0) & (freqs <= f_hi)
    med = float(np.median(bw[ref_band] if ref_band.sum() >= 2 else bw[m]))
    dev = np.abs(bw[m] / med - 1.0)
    w_in = np.clip(1.0 - (dev - 0.10) / 0.20, 0.0, 1.0)
    lf = np.log(freqs[m])
    edges = np.concatenate([[lf[0]], 0.5 * (lf[1:] + lf[:-1]), [lf[-1]]])
    span = np.diff(edges)
    return float((w_in * span).sum() / span.sum())


def rebound_db(norm_row: np.ndarray, angles: np.ndarray, floor: float = -15.0) -> float:
    """Largest re-rise (dB) after a dip within the main lobe region: lobing
    or fingering. Walks outward from the axis on both sides."""
    i0 = int(np.argmin(np.abs(angles)))
    worst = 0.0
    for direction in (+1, -1):
        running_min = 0.0
        i = i0
        while 0 <= i + direction < len(angles) and abs(angles[i + direction]) <= 90.0:
            i += direction
            val = norm_row[i]
            if running_min < floor:
                break
            worst = max(worst, val - running_min)
            running_min = min(running_min, val)
    return worst


def sound_power_weights(theta_deg: np.ndarray, step: float) -> np.ndarray:
    """Spherical band weights for samples at polar angle theta (0..180)."""
    t = np.deg2rad(theta_deg)
    h = np.deg2rad(step) / 2.0
    lo = np.clip(t - h, 0.0, np.pi)
    hi = np.clip(t + h, 0.0, np.pi)
    return np.cos(lo) - np.cos(hi)


def spinorama(p: Polars) -> dict[str, np.ndarray]:
    """CTA-2034-style curves from H and V orbits (dB)."""
    sh, sv = spl(p.h), spl(p.v)
    ang = p.angles

    def h(a):
        return sh[:, int(np.argmin(np.abs(ang - a)))]

    def v(a):
        return sv[:, int(np.argmin(np.abs(ang - a)))]

    on = h(0)
    lw = energy_mean_db([on, v(10), v(-10), h(10), h(-10), h(20), h(-20), h(30), h(-30)])
    floor = energy_mean_db([v(-20), v(-30), v(-40)])
    ceiling = energy_mean_db([v(40), v(50), v(60)])
    front = energy_mean_db([on, h(10), h(-10), h(20), h(-20), h(30), h(-30)])
    side = energy_mean_db([h(a) for a in (40, 50, 60, 70, 80, -40, -50, -60, -70, -80)])
    rear = energy_mean_db([h(a) for a in (90, -90, 100, -100, 110, -110, 120, -120, 130, -130, 140, -140, 150, -150, 160, -160, 170, -170, 180)])
    er = energy_mean_db([floor, ceiling, front, side, rear])
    # Sound power: both orbits, every sample weighted by its spherical band.
    step = float(np.median(np.diff(ang)))
    theta = np.abs(ang)
    w = sound_power_weights(theta, step)
    # 0° and ±180° appear once per orbit; others twice (±): halve duplicates.
    w = np.where((theta > 0) & (theta < 180), w / 2.0, w)
    lin = (10 ** (sh / 10.0)) @ w + (10 ** (sv / 10.0)) @ w
    sp = 10.0 * np.log10(lin / (2.0 * w.sum()))
    pir = 10 * np.log10(0.12 * 10 ** (lw / 10) + 0.44 * 10 ** (er / 10) + 0.44 * 10 ** (sp / 10))
    return {
        "on_axis": on,
        "listening_window": lw,
        "early_reflections": er,
        "sound_power": sp,
        "pir": pir,
        "spdi": lw - sp,
        "erdi": lw - er,
    }


def _roughness(freqs: np.ndarray, y: np.ndarray, f_lo: float, f_hi: float) -> float:
    """RMS deviation (same units as y) from a quadratic fit in log2(f)."""
    m = (freqs >= f_lo) & (freqs <= f_hi)
    if m.sum() < 5:
        return float("nan")
    x = np.log2(freqs[m])
    coef = np.polyfit(x, y[m], 2)
    return float(np.sqrt(np.mean((y[m] - np.polyval(coef, x)) ** 2)))


def _ramp(x: float, good: float, bad: float) -> float:
    """1 at `good`, 0 at `bad`, linear between (either direction)."""
    if not np.isfinite(x):
        return 0.5
    t = (x - bad) / (good - bad)
    return float(np.clip(t, 0.0, 1.0))


def analyze(p: Polars, f_top: float = F_TOP) -> dict:
    """Score a sweep. `f_top` is the top of the judged band: lens tiers stop
    at 5 or 8 kHz instead of the waveguide tiers' 16 kHz."""
    p = p.sorted()
    f = p.freqs
    sh, sv = spl(p.h), spl(p.v)
    nh, nv = normalized(sh, p.angles), normalized(sv, p.angles)
    bw_h = np.array([beamwidth(r, p.angles) for r in nh])
    bw_v = np.array([beamwidth(r, p.angles) for r in nv])
    band = f <= f_top
    band_label = f"1–{f_top / 1000:.0f} kHz" if f_top < F_TOP else "1–16 kHz"
    fc_h, med_h = control_band(f[band], bw_h[band])
    fc_v, med_v = control_band(f[band], bw_v[band])
    # Vertical −6 dB edges: a defined-coverage horn aims off axis. Fixed
    # 1.5 kHz–F_TOP band (as for constancy): above the control band a narrow
    # throat often pulls the beam back on axis.
    edges_v = np.array([beam_edges(r, p.angles) for r in nv])
    band_v = band & (f >= 1500.0)
    med_edges_v = [float(np.median(edges_v[band_v, 0])), float(np.median(edges_v[band_v, 1]))]

    # Constancy is judged over a fixed band (1.5 kHz up), not only inside the
    # detected control band, so a horn that beams continuously scores low.
    def band_std(bw):
        m = (f >= 1500.0) & band
        return float(np.std(np.log2(bw[m]))) if m.sum() >= 3 else float("nan")

    std_h, std_v = band_std(bw_h), band_std(bw_v)
    reb_h = np.array([rebound_db(r, p.angles) for r in nh])
    reb_v = np.array([rebound_db(r, p.angles) for r in nv])
    hf = (f >= max(1000.0, min(fc_h, fc_v))) & band
    lobing = float(np.mean(np.maximum(reb_h[hf], reb_v[hf]))) if hf.any() else float("nan")
    # On-axis dip: anything within ±30° louder than on-axis.
    near = np.abs(p.angles) <= 30
    onaxis_dip = np.maximum(nh[:, near].max(axis=1), nv[:, near].max(axis=1))
    worst_dip = float(onaxis_dip[hf].max()) if hf.any() else 0.0

    spin = spinorama(p)
    di_rough = _roughness(f, spin["spdi"], 1000.0, 16000.0)
    lw_rough = _roughness(f, spin["listening_window"] - spin["listening_window"].mean(), 1000.0, 16000.0)

    z_norm = None
    z_rough = float("nan")
    if p.z is not None and p.throat_area_m2:
        z_norm = p.z / (RHO_C * p.throat_area_m2)
        z_rough = _roughness(f, z_norm.real, 1000.0, 12000.0)

    sub = {
        "pattern_control": 0.5 * (control_fraction(f, bw_h, f_hi=f_top) + control_fraction(f, bw_v, f_hi=f_top)),
        "constant_directivity": 0.5 * (_ramp(std_h, 0.05, 0.35) + _ramp(std_v, 0.05, 0.35)),
        "lobing": _ramp(lobing, 0.3, 3.0) * _ramp(worst_dip, 0.5, 3.0) ** 0.5,
        "di_smoothness": _ramp(di_rough, 0.4, 2.5),
        "impedance": _ramp(z_rough, 0.03, 0.25),
    }
    weights = {"pattern_control": 25, "constant_directivity": 25, "lobing": 20, "di_smoothness": 15, "impedance": 15}
    score = sum(weights[k] * sub[k] for k in weights)

    notes_good, notes_bad = [], []
    pct = 100 * sub["pattern_control"]
    if sub["pattern_control"] > 0.75:
        notes_good.append(f"Beamwidth stays on target over {pct:.0f}% of {band_label} (strictly constant from H {fc_h:.0f} Hz / V {fc_v:.0f} Hz).")
    else:
        notes_bad.append(f"Beamwidth stays on target over only {pct:.0f}% of {band_label} (strictly constant from H {fc_h:.0f} Hz / V {fc_v:.0f} Hz). A larger mouth or wider coverage lowers this.")
    if sub["constant_directivity"] > 0.7:
        notes_good.append(f"Beamwidth is steady at about {med_h:.0f}° H × {med_v:.0f}° V.")
    else:
        notes_bad.append(f"Beamwidth wanders (σ log2 H {std_h:.2f}, V {std_v:.2f}): look for narrowing or waistbanding in the beamwidth plot.")
    if sub["lobing"] < 0.6:
        msg = f"Off-axis lobing/fingering averages {lobing:.1f} dB"
        if worst_dip > 1.0:
            msg += f", and the response is {worst_dip:.1f} dB louder off-axis than on-axis at some frequencies"
        notes_bad.append(msg + ". Sharp creases, a short termination or an abrupt morph are typical causes.")
    else:
        notes_good.append("Polars fall off cleanly with little lobing.")
    if np.isfinite(di_rough):
        (notes_good if sub["di_smoothness"] > 0.7 else notes_bad).append(f"DI ripple {di_rough:.1f} dB RMS ({band_label}).")
    if np.isfinite(z_rough):
        (notes_good if sub["impedance"] > 0.7 else notes_bad).append(
            f"Throat impedance ripple {z_rough:.2f} (normalized Re, RMS), which indicates {'low' if sub['impedance'] > 0.7 else 'noticeable'} mouth reflections."
        )

    above = f > f_top
    if above.any():
        top_bw = (float(np.min(bw_h[above])), float(np.min(bw_v[above])))
        if min(top_bw) < 0.7 * min(med_h, med_v):
            notes_bad.append(f"Above {f_top / 1000:.1f} kHz the beam narrows to {top_bw[0]:.0f}° H / {top_bw[1]:.0f}° V (throat-limited; often acceptable).")
    verdict = "Excellent" if score >= 80 else "Good" if score >= 65 else "Fair" if score >= 50 else "Problematic"
    return {
        "freqs": f.tolist(),
        "angles": p.angles.tolist(),
        "spl_h": sh.tolist(),
        "spl_v": sv.tolist(),
        "norm_h": nh.tolist(),
        "norm_v": nv.tolist(),
        "beamwidth_h": bw_h.tolist(),
        "beamwidth_v": bw_v.tolist(),
        "pattern_control_hz": [fc_h, fc_v],
        "median_beamwidth": [med_h, med_v],
        "beam_edges_v": edges_v.tolist(),
        "median_beam_edges_v": med_edges_v,
        "lobing_db": lobing,
        "onaxis_dip_db": worst_dip,
        "spin": {k: v.tolist() for k, v in spin.items()},
        "impedance_norm": None if z_norm is None else {"re": z_norm.real.tolist(), "im": z_norm.imag.tolist()},
        "subscores": sub,
        "weights": weights,
        "score": round(float(score), 1),
        "verdict": verdict,
        "notes_good": notes_good,
        "notes_bad": notes_bad,
    }
