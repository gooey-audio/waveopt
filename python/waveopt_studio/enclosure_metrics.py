"""Figures for an enclosure BEM run: the real-cabinet response (lumped
volume velocities × BEM transfers), baffle step, low-frequency
directivity and max SPL, in the same `notes_good/notes_bad` shape as
`metrics.analyze`, plus the `flat` and `preference` scores of
`enclosure_score`."""

from __future__ import annotations

import numpy as np

SPACE_DB = 20 * np.log10(2.0)  # 2π → 4π


def _arr(v) -> np.ndarray:
    return np.array([np.nan if x is None else x for x in v], float)


def _crossing_below(f: np.ndarray, y: np.ndarray, start: int, level: float) -> float | None:
    for i in range(start, 0, -1):
        if np.isfinite(y[i - 1]) and np.isfinite(y[i]) and y[i - 1] <= level < y[i]:
            t = (y[i] - level) / (y[i] - y[i - 1])
            return float(np.exp(np.log(f[i]) + t * (np.log(f[i - 1]) - np.log(f[i]))))
    return None


def _sphere_mean(p: np.ndarray, angles_deg: np.ndarray) -> np.ndarray:
    """Power average of an orbit (rows = freqs), weighted by |sin θ| so
    the two orbits approximate the sphere."""
    w = np.abs(np.sin(np.deg2rad(angles_deg)))
    w = w / w.sum()
    return (np.abs(p) ** 2 * w).sum(axis=-1)


def analyze(
    lem: dict,
    freqs: np.ndarray,
    angles: np.ndarray,
    ph: np.ndarray,
    pv: np.ndarray,
    space: str = "half",
    *,
    design: dict | None = None,
    scorer: str = "flat",
    target=None,
    structure=None,
) -> dict:
    """`lem`: response with `spl_bem` (sweep grid); `ph`, `pv`: total
    complex pressure on the H/V orbits at the BEM frequencies. `scorer`
    picks the headline score; both are stored under `scores`."""
    f = np.asarray(lem["freqs"], float)
    spl = np.asarray(lem["spl"], float)
    bem = _arr(lem.get("spl_bem") or [None] * len(f))
    d = lem["derived"]
    # Step relative to a 4π lumped reference: 0 dB at low frequency, about
    # +6 dB once the baffle is large compared with the wavelength.
    rel = bem - spl + (SPACE_DB if space == "half" else 0.0)
    ok = np.isfinite(rel)
    notes_good: list[str] = []
    notes_bad: list[str] = []
    out: dict = {"kind": "enclosure"}
    f_res = max(x for x in (d.get("fs"), d.get("fc"), d.get("fb")) if x)
    if ok.sum() >= 4:
        fo, ro = f[ok], rel[ok]
        n = max(2, len(fo) // 8)
        lo, hi = float(np.mean(ro[:n])), float(np.mean(ro[-n:]))
        size = hi - lo
        mid = lo + 0.5 * size
        idx = np.where((ro[:-1] - mid) * (ro[1:] - mid) <= 0)[0]
        f_step = None
        if len(idx):
            i = int(idx[0])
            t = (mid - ro[i]) / (ro[i + 1] - ro[i]) if ro[i + 1] != ro[i] else 0.0
            f_step = float(np.exp(np.log(fo[i]) + t * (np.log(fo[i + 1]) - np.log(fo[i]))))
        out["baffle_step_db"] = round(size, 2)
        out["baffle_step_hz"] = None if f_step is None else round(f_step, 1)
        ripple = float(np.max(np.abs(np.diff(ro)))) if len(ro) > 2 else 0.0
        out["baffle_ripple_db"] = round(ripple, 2)
        if f_step:
            notes_good.append(f"Baffle step {size:.1f} dB centred near {f_step:.0f} Hz: a {size:.0f} dB shelf in the crossover flattens the anechoic response.")
        # F3 of the box in free space, relative to the 4π bass level (the
        # lumped passband moved to 4π), so the baffle step is not counted.
        pb = ok & (f >= min(4 * f_res, f[ok][-1] / 2)) & (f <= min(10 * f_res, f[ok][-1]))
        bass = d["spl_passband_db"] - (SPACE_DB if space == "half" else 0.0)
        start = int(np.where(ok)[0][-1]) if not pb.any() else int(np.where(pb)[0][0])
        f3 = _crossing_below(f, bem, start, bass - 3.0)
        out["bass_level_4pi_db"] = round(float(bass), 2)
        out["f3_bem"] = None if f3 is None else round(f3, 1)
        if f3 and d.get("f3"):
            notes_good.append(f"F3 in this cabinet in free space: {f3:.0f} Hz below the 4π bass level (lumped: {d['f3']:.0f} Hz).")
        ms = _arr(lem.get("max_spl") or [])
        if len(ms) == len(f):
            mb = ms + bem - spl
            sel = pb if pb.any() else ok
            out["max_spl_bem_db"] = round(float(np.nanmean(mb[sel])), 1)
    # Directivity from the orbits.
    if len(freqs):
        i0 = int(np.argmin(np.abs(angles)))
        axis = np.abs(ph[:, i0]) ** 2
        power = 0.5 * (_sphere_mean(ph, angles) + _sphere_mean(pv, angles))
        di = 10 * np.log10(np.maximum(axis, 1e-30) / np.maximum(power, 1e-30))
        norm = lambda p: (20 * np.log10(np.maximum(np.abs(p), 1e-12) / np.maximum(np.abs(p[:, [i0]]), 1e-12))).round(2)
        out["di"] = {"freqs": [float(x) for x in freqs], "di": di.round(2).tolist()}
        out["polar"] = {"freqs": [float(x) for x in freqs], "angles": [float(a) for a in angles], "h_db": norm(ph).tolist(), "v_db": norm(pv).tolist()}
        k = int(np.argmin(np.abs(np.log(freqs / 1000.0))))
        out["di_1k_db"] = round(float(di[k]), 2)
        lowf = freqs < 2.0 * f_res
        if lowf.any() and np.max(np.abs(di[lowf])) > 1.5:
            notes_bad.append("Directivity index exceeds 1.5 dB near resonance: check the mesh (the bass should be omnidirectional).")
        if freqs[-1] >= 800:
            notes_good.append(f"DI {di[k]:.1f} dB at {freqs[k]:.0f} Hz from the H/V orbits.")
    for w in lem.get("warnings", []):
        notes_bad.append(w)
    from . import enclosure_score, metrics

    polars = metrics.Polars(np.asarray(freqs, float), np.asarray(angles, float), ph, pv) if len(freqs) >= 2 else None
    sc = enclosure_score.score_lem(lem, design=design, scorer=scorer, target=target, polars=polars, structure=structure)
    out.update({k: v for k, v in sc.items() if k not in ("notes_good", "notes_bad")})
    out["notes_good"] = notes_good + sc["notes_good"]
    out["notes_bad"] = notes_bad + sc["notes_bad"]
    return out
