#!/usr/bin/env python3
"""What the midrange ports do at level: the amplitude-dependent resistance of a sharp-edged port.

The first study capped the midrange at 17 m/s peak in the ports, a listening rule for bass-reflex vents.
Here the port's own nonlinear loss is put into the network instead (sources in
runs/probes/mid/research/port-limits.md):

    pressure drop over one port end   dp = (c_d / 2) rho u|u|        c_d = 2 sharp, 13/9 flanged   (Atig et al. 2004)
    its describing function           R = K rho u_peak / S            K = (4 / 3 pi) (c_d,1 + c_d,2) / 2
    third harmonic of u|u|            1/5 of the fundamental's pressure drop

K = 0.85 for two sharp ends (Ingard and Ising's rho u for a whole orifice), 0.73 for one sharp and one flanged.
The estimate is quasi-steady; Atig et al. saw sharp edges depart from it near Strouhal number 1 to 2, which is
where these ports work at their limit, and nobody has measured a port this small at these frequencies.
"""
from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import midnet as mn  # noqa: E402
import study_design as sd  # noqa: E402

RHO = mn.RHO
K_SHARP = 0.85


def _mid(pre, branch, y, i):
    """On axis at grid point i: far-field pressure per volt, total port volume velocity per volt, and the
    far-field pressure per unit of port volume velocity (the throat's termination included)."""
    tp = pre.tp
    e = branch.elements(tp, i, "short")
    den = 1 + pre.ztt[i] * y[i]
    z_load = pre.zmm[i] - pre.zmt[i] * pre.ztm[i] * y[i] / den
    a_ = 1 + 1j * e["w"] * e["c_f"] * e["z_drv"]
    zz = e["z_drv"] + a_ * (z_load + e["z_duct"])
    u = e["pg_per_volt"] / zz
    h = pre.hm[i] - pre.ht[i] * y[i] * pre.ztm[i] / den
    z_loop = e["z_duct"] + z_load + e["z_drv"] / a_  # what a pressure source in the duct drives
    return h * u, u, h, z_loop


def at_level(pre: sd.Pre, branch: mn.MidBranch, y, f: float, spl_db: float, k: float = K_SHARP, iters: int = 30) -> dict:
    """A sine at `f` from the midrange way at `spl_db` (1 m, on axis): the port's peak velocity, how many dB
    the nonlinear loss takes (compression), and the third harmonic it makes, relative to the fundamental."""
    tp = pre.tp
    i = min(range(len(pre.f)), key=lambda j: abs(math.log(pre.f[j] / f)))
    i3 = min(range(len(pre.f)), key=lambda j: abs(math.log(pre.f[j] / (3 * f))))
    s_all = tp.port_area
    target = mn.P_REF * 10 ** (spl_db / 20.0) / tp.radius * math.sqrt(2)  # peak pressure at the solve's radius
    p_v, u_v, h, _ = _mid(pre, branch, y, i)
    volts0 = target / abs(p_v)
    u_pk = abs(u_v) * volts0 / s_all
    r = 0.0
    volts = volts0
    for _ in range(iters):
        r_new = k * RHO * u_pk / tp.port_area_one  # per duct, Pa s/m3
        r = 0.5 * (r + r_new)
        br = replace(branch, r_extra=branch.r_extra + r)
        p_v, u_v, h, _ = _mid(pre, br, y, i)
        volts = target / abs(p_v)
        u_pk = abs(u_v) * volts / s_all
    br = replace(branch, r_extra=branch.r_extra + r)
    _, _, h3, z_loop3 = _mid(pre, br, y, i3)
    dp1 = k * RHO * u_pk * u_pk  # peak pressure drop at the fundamental
    u3 = (dp1 / 5.0) / z_loop3  # total volume velocity at 3f
    p3 = h3 * u3
    disp = u_pk / (2 * math.pi * f)
    a = math.sqrt(tp.port_area_one / math.pi)
    return {"f": pre.f[i], "spl_db": spl_db, "u_peak": u_pk, "strouhal": a / disp if disp > 0 else math.inf, "compression_db": mn.db(volts / volts0),
            "hd3_db": mn.db(abs(p3) / target), "hd3_pct": 100 * abs(p3) / target, "r_over_rhoc": k * u_pk / mn.C0, "volts": volts / math.sqrt(2)}


def level_for(pre, branch, y, f, key, limit, lo=80.0, hi=135.0):
    """The level at which `key` (compression_db, hd3_pct, u_peak or strouhal) reaches `limit`."""
    falling = key == "strouhal"
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        v = at_level(pre, branch, y, f, mid)[key]
        if (v < limit) != falling:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)
