"""Matched lens-versus-bare diagnostics for equal drive, distance and source geometry."""

import numpy as np

from .metrics import Polars, beamwidth, normalized, rebound_db, spl


def compare(
    lens: Polars, bare: Polars, band: tuple[float, float], target_deg: float
) -> dict:
    """Judge a specified band, including absolute shoulder output and insertion loss.

    Samples have equal weight. Use the same frequency grid for all comparisons.
    A fixed target avoids rewarding steady but excessively narrow patterns.
    """
    lens, bare = lens.sorted(), bare.sorted()
    if not (
        np.array_equal(lens.freqs, bare.freqs)
        and np.array_equal(lens.angles, bare.angles)
    ):
        raise ValueError("lens and control require matching frequencies and angles")
    angles = lens.angles
    if not (
        0 < target_deg <= 180
        and np.all(np.diff(angles) > 0)
        and 0 in angles
        and angles[0] <= -90
        and angles[-1] >= 90
    ):
        raise ValueError("invalid target or polar arc")
    use = (lens.freqs >= band[0]) & (lens.freqs <= band[1])
    if not use.any():
        raise ValueError("comparison band has no samples")
    h, v, bh, bv = [spl(a[use]) for a in (lens.h, lens.v, bare.h, bare.v)]
    if not np.isfinite([h, v, bh, bv]).all():
        raise ValueError("non-finite pressure")

    def widths(levels):
        return np.array([beamwidth(r, angles) for r in normalized(levels, angles)])

    wh, wv, ref_h, ref_v = map(widths, (h, v, bh, bv))
    axis = (h - bh)[:, angles == 0].ravel()
    shoulder = np.array(
        [np.interp([-target_deg / 2, target_deg / 2], angles, r) for r in h - bh]
    )
    nh, nv = normalized(h, angles), normalized(v, angles)
    rebound = [
        max(rebound_db(x, angles), rebound_db(y, angles)) for x, y in zip(nh, nv)
    ]
    near = np.abs(angles) <= 30
    return {
        "mean_widening_deg": float(np.mean(wh - ref_h)),
        "target_rms_deg": float(np.sqrt(np.mean((wh - target_deg) ** 2))),
        "vertical_rms_change_deg": float(np.sqrt(np.mean((wv - ref_v) ** 2))),
        "mean_shoulder_gain_db": float(shoulder.mean()),
        "min_axis_change_db": float(axis.min()),
        "max_axis_change_db": float(axis.max()),
        "worst_rebound_db": float(max(rebound)),
        "worst_center_dip_db": float(max(nh[:, near].max(), nv[:, near].max())),
    }
