#!/usr/bin/env python3
"""study_design: search for a buildable mid-entry design in the network domain.

The solver (`acoustic-probes mid`) gives the horn's two-port for a port layout.
`midnet` closes a driver, rear box, front chamber, duct and throat termination
round it. This script adds what a design search needs on top:

- `Pre`: one row resampled once, on axis only, so thousands of branch
  variants can be scored in milliseconds;
- `tube(delta)`: the reflection path behind the solver's throat plane (the
  bore through the rear plate and the driver's own volume) as a closed tube;
- `evaluate`: the whole system after an equalised Linkwitz-Riley crossover,
  with the compression driver equalised as on the unported horn, so that what
  the passive midrange branch takes from it shows in the sum;
- `radial_len`: the extra port length that stands for air converging on the
  port inside a thin chamber under the cone;
- `calibrate`: fit the chamber-side end correction to a real-geometry row;
- `packaging`: does a driver fit on the outside of the wall, in a principal
  plane, and how close to the throat can its port sit;
- `search`: every row × driver that packages × chamber × port resistance ×
  crossover, scored on axis under four throat terminations;
- `full_eval`: one design at every angle (sum loss, beamwidths, limits).

    python3 tools/acoustic-probes/study_design.py candidates [candidates.json]

rebuilds each recommended design from `runs/probes/mid/design/candidates.json`
and prints its headline numbers under each termination.
"""

from __future__ import annotations

import cmath
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import midnet as mn  # noqa: E402

RHO, C0 = mn.RHO, mn.C0
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "runs", "probes", "mid", "design")


# --------------------------------------------------------------------------- terminations


def tube(delta_m: float, area: float):
    """What a closed, lossless tube of length `delta_m` and cross-section `area` presents at the throat:
    Z = -j (rho c / S) cot(k delta). delta = 0 is the rigid throat of the solve."""
    if delta_m <= 0:
        return "rigid"
    z0 = RHO * C0 / area

    def z(f):
        kd = 2 * math.pi * f / C0 * delta_m
        s = math.sin(kd)
        if abs(s) < 1e-9:
            s = 1e-9
        return -1j * z0 * math.cos(kd) / s

    return z


def termination(name, area):
    """'d0' | 'd14' | 'd26' (closed tube of that many mm) | 'rhoc'."""
    if name == "rhoc":
        return "rhoc"
    return tube(float(name[1:]) * 1e-3, area)


# --------------------------------------------------------------------------- one row, on axis, resampled once


class Pre:
    """A patch row on a fine grid, with what the on-axis network needs as flat lists."""

    def __init__(self, tp: mn.TwoPort, per_octave: float = 24.0):
        self.src = tp
        self.tp = mn.resample(tp, per_octave)
        t = self.tp
        self.f = t.freqs
        n = len(self.f)
        self.ztt = [t.zval("throat", "throat", i) for i in range(n)]
        self.ztm = [t.zval("throat", "mid", i) for i in range(n)]
        self.zmt = [t.zval("mid", "throat", i) for i in range(n)]
        self.zmm = [t.zval("mid", "mid", i) for i in range(n)]
        self.ht = [t.h["throat"]["h"][i][0] for i in range(n)]
        self.hm = [t.h["mid"]["h"][i][0] for i in range(n)]
        self._y = {}

    def y(self, term_name: str):
        if term_name not in self._y:
            self._y[term_name] = mn.termination_admittance(self.tp, termination(term_name, self.tp.throat_area))
        return self._y[term_name]


def lr4_lp(f, fc):
    return mn.lr_lowpass(f, fc, 4)


def lr4_hp(f, fc):
    return mn.lr_highpass(f, fc, 4)


def axis_network(pre: Pre, branch: mn.MidBranch, term: str = "d0"):
    """On axis, per frequency: mid pressure per volt, throat pressure with the passive branch per unit source,
    throat pressure of the unported horn per unit source, cone excursion per volt, port velocity per volt,
    electrical admittance (real part) per driver."""
    tp = pre.tp
    y = pre.y(term)
    d = branch.driver
    out = {"mid": [], "thr": [], "thr0": [], "x": [], "vport": [], "g": []}
    for i, f in enumerate(pre.f):
        e = branch.elements(tp, i, "short")
        w = e["w"]
        den = 1 + pre.ztt[i] * y[i]
        z_load = pre.zmm[i] - pre.zmt[i] * pre.ztm[i] * y[i] / den
        a_ = 1 + 1j * w * e["c_f"] * e["z_drv"]
        zz = e["z_drv"] + a_ * (z_load + e["z_duct"])
        # mid drive, 1 V
        u_m = e["pg_per_volt"] / zz
        p_t = pre.ztm[i] * u_m / den
        u_t = -y[i] * p_t
        out["mid"].append(pre.ht[i] * u_t + pre.hm[i] * u_m)
        p_c = (z_load + e["z_duct"]) * u_m
        u_c = u_m + 1j * w * e["c_f"] * p_c
        v_c = u_c / (e["n"] * d.sd)
        out["x"].append(abs(v_c / (1j * w)))
        out["vport"].append(abs(u_m) / tp.port_area)
        i_el = (1.0 - d.bl * v_c) / e["ze"]
        out["g"].append(i_el.real)
        # throat drive, unit source
        p_mo = pre.zmt[i] / den
        u_m2 = -a_ * p_mo / zz
        p_t2 = (pre.ztt[i] + pre.ztm[i] * u_m2) / den
        u_t2 = 1 - y[i] * p_t2
        out["thr"].append(pre.ht[i] * u_t2 + pre.hm[i] * u_m2)
        out["thr0"].append(pre.ht[i] / den)
    return out


def score_net(pre: Pre, branch: mn.MidBranch, net: dict, fc: float, f_low: float = 500.0, level_db: float = 100.0, v_port_limit: float = 17.0, hf_fix_db: float = 0.0, f_top: float = 4500.0) -> dict:
    """Score one solved network on axis for a crossover at fc.

    The midrange is equalised to LR4 low-pass at fc times LR4 high-pass at f_low. Its equaliser may use any
    gain up to the largest it needs inside f_low..fc, so a null above the band is not filled. The compression
    driver is equalised to the LR4 high-pass as it would be on the unported horn, so what the passive branch
    takes from it is left in the sum (`hf_fix_db` > 0 lets its equaliser take out up to that many dB).

    eff_sens_db   level of the flat system when the largest voltage the midrange sees in band is 2.83 V
    tilt_db       spread of the gain the midrange equaliser needs in band
    err_db        largest deviation of the on-axis sum from flat, f_low..f_top; err_hz where; dip_db the worst dip
    thr_min_db    deepest point of the throat's response against the unported horn, fc..f_top; thr_min_hz
    max_spl_db    flat-system level at which the first of Xmax, port velocity or rated power is reached
    """
    f = pre.f
    n = len(f)
    r = pre.tp.radius
    sens_v = [mn.spl_db(net["mid"][i], r) for i in range(n)]  # dB at 1 V, 1 m
    lvl_m = [x + mn.db(2.83) for x in sens_v]
    ratio = [net["thr"][i] / net["thr0"][i] for i in range(n)]
    lp = [lr4_lp(x, fc) * lr4_hp(x, f_low) for x in f]
    # The compression driver's target carries the phase of the midrange's low high-pass (an all-pass in the
    # real crossover), so the two targets stay in phase through the crossover.
    hp = [lr4_hp(x, fc) * lr4_hp(x, f_low) / abs(lr4_hp(x, f_low)) for x in f]
    t_db = [mn.db(abs(x)) for x in lp]
    band = [i for i in range(n) if f_low <= f[i] <= fc]
    need = [t_db[i] - lvl_m[i] for i in range(n)]
    top = max(need[i] for i in band)
    tilt = top - min(need[i] for i in band)
    cap = [min(1.0, 10 ** ((top - need[i]) / 20.0)) for i in range(n)]
    dev = []
    lim = 10 ** (hf_fix_db / 20.0)
    for i in range(n):
        rr = ratio[i]
        if hf_fix_db > 0:
            rr = rr * min(max(1.0 / abs(rr), 1.0 / lim), lim)
        dev.append(mn.db(abs(lp[i] * cap[i] + hp[i] * rr) / abs(lp[i] + hp[i])))
    win = [i for i in range(n) if f_low <= f[i] <= f_top]
    i_e = max(win, key=lambda i: abs(dev[i]))
    thr_db = [mn.db(abs(x)) for x in ratio]
    hf_band = [i for i in range(n) if fc <= f[i] <= f_top]
    i_t = min(hf_band, key=lambda i: thr_db[i])
    d = branch.driver
    lmax = {"xmax": math.inf, "port": math.inf, "power": math.inf}
    for i in range(n):
        if f[i] < 0.8 * f_low or f[i] > 1.6 * fc:
            continue
        x_pk = math.sqrt(2) * net["x"][i]
        v_pk = math.sqrt(2) * net["vport"][i]
        g = net["g"][i]
        if d.xmax > 0 and x_pk > 0:
            lmax["xmax"] = min(lmax["xmax"], sens_v[i] + mn.db(d.xmax / x_pk) - t_db[i] - mn.db(cap[i]))
        if v_pk > 0:
            lmax["port"] = min(lmax["port"], sens_v[i] + mn.db(v_port_limit / v_pk) - t_db[i] - mn.db(cap[i]))
        if d.pe > 0 and g > 0:
            lmax["power"] = min(lmax["power"], sens_v[i] + mn.db(math.sqrt(d.pe / g)) - t_db[i] - mn.db(cap[i]))
    lim_by = min(lmax, key=lmax.get)
    lo, hi = mn.usable_band(f, lvl_m, (max(500.0, f_low), min(1000.0, fc)))
    volts = [10 ** ((level_db + t_db[i] + mn.db(cap[i]) - sens_v[i]) / 20.0) for i in range(n)]
    return {
        "eff_sens_db": -top,
        "tilt_db": tilt,
        "err_db": abs(dev[i_e]),
        "err_hz": f[i_e],
        "dip_db": min(dev[i] for i in win),
        "bump_db": max(dev[i] for i in win),
        "thr_min_db": thr_db[i_t],
        "thr_min_hz": f[i_t],
        "thr_max_db": max(thr_db[i] for i in hf_band),
        "band_lo_hz": lo,
        "band_hi_hz": hi,
        "max_spl_db": lmax[lim_by],
        "max_spl_by": lim_by,
        "max_xmax_db": lmax["xmax"],
        "max_port_db": lmax["port"],
        "max_power_db": lmax["power"],
        "x_peak_mm_at_level": max(math.sqrt(2) * net["x"][i] * volts[i] for i in range(n)) * 1e3,
        "v_port_at_level": max(math.sqrt(2) * net["vport"][i] * volts[i] for i in range(n)),
        "volts_max_at_level": max(volts[i] for i in band),
        "dev": dev,
        "thr_db": thr_db,
        "mid_db": lvl_m,
    }


def evaluate(pre: Pre, branch: mn.MidBranch, fc: float, term: str = "d0", **kw) -> dict:
    """Solve the on-axis network for one termination and score it (see `score_net`)."""
    return score_net(pre, branch, axis_network(pre, branch, term), fc, **kw)


# --------------------------------------------------------------------------- chamber and port geometry


def radial_len(port_area_one: float, sd: float, gap: float, offset: float = 0.0) -> float:
    """Extra port length (m) standing for the air that converges on one port inside a thin chamber of depth
    `gap` under a cone of area `sd` moving uniformly. From the Neumann function of a disc of radius R with a
    uniform source and a sink of radius a at `offset` from the centre:
        M = rho / (2 pi gap) * (ln(R / a) - 3/4 - ln(1 - s²) + s²),  s = offset / R,
    turned into a length of the port's own cross-section. Zero when the port fills the chamber. The centred
    case was checked against real-geometry rows; the off-centre term was not (the mesher only builds centred
    chambers)."""
    a = math.sqrt(port_area_one / math.pi)
    big = math.sqrt(sd / math.pi)
    if big <= a or gap <= 0:
        return 0.0
    sg = min(abs(offset) / big, 1.0 - a / big)
    m = (math.log(big / a) - 0.75 - math.log(max(1 - sg * sg, 1e-6)) + sg * sg) / (2 * math.pi * gap)
    return max(0.0, m) * port_area_one


def flanged_end(port_area_one: float) -> float:
    """Chamber-side end correction of a port opening into a wide space (m): 0.85 a."""
    return 0.85 * math.sqrt(port_area_one / math.pi)


def make_branch(driver, tp, gap_m, duct_len, r_extra=0.0, vb=0.3e-3, n_drivers=None, end_scale=1.0, vfc=None, extra_len=0.0, offset=0.0):
    """A branch with an honest chamber: volume = cone area × gap (or `vfc`), end correction = the calibrated
    share of the flanged end (`end_scale`) plus the radial spreading under the cone."""
    n = n_drivers or tp.n_ports
    per_driver = tp.n_ports / n
    s_one = tp.port_area_one
    v = vfc if vfc is not None else driver.sd * gap_m
    end = end_scale * flanged_end(s_one) + radial_len(s_one, driver.sd / per_driver, gap_m, offset) + extra_len
    return mn.MidBranch(driver, n_drivers=n, vb=vb, vfc=v, duct_len=duct_len, end_len=end, r_extra=r_extra)


# --------------------------------------------------------------------------- calibration against real geometry


def cone_drive_ratio(tp_patch: mn.TwoPort, vol_one: float, duct_len: float, end_len: float, freqs):
    """Lumped estimate of far-field pressure per unit cone volume velocity over pressure per unit port
    volume velocity (the patch row's own field), with a rigid throat: 1 / (1 + jwC (Z_duct + Z_load))."""
    tp = mn.resample(tp_patch, freqs=freqs)
    br = mn.MidBranch(next(iter(mn.load_drivers().values())), vfc=vol_one, duct_len=duct_len, end_len=end_len)
    out = []
    c_tot = tp.n_ports * vol_one / (RHO * C0 * C0)
    for i, f in enumerate(tp.freqs):
        w = 2 * math.pi * f
        z = br.duct_impedance(tp, f) / tp.n_ports + tp.zval("mid", "mid", i)
        out.append(tp.h["mid"]["h"][i][0] / (1 + 1j * w * c_tot * z))
    return tp, out


def calibrate(tp_patch: mn.TwoPort, tp_real: mn.TwoPort, f_hi: float = 3500.0, vol_share_duct: float = 0.5):
    """Find the chamber-side end correction (m) that makes the lumped cone-drive response match a real row
    up to `f_hi`. Returns (end_len, rms error dB, end_len / flanged end, freqs, real response, lumped response)."""
    freqs = [f for f in tp_real.freqs if f <= min(f_hi, tp_patch.freqs[-1])]
    idx = [i for i, f in enumerate(tp_real.freqs) if f <= min(f_hi, tp_patch.freqs[-1])]
    real = [tp_real.h["mid"]["h"][i][0] for i in idx]
    vol = tp_real.chamber_volume + vol_share_duct * tp_real.duct_volume
    duct = tp_real.chamber["duct_mm"] * 1e-3
    best = None
    for k in range(0, 161):
        end = k * 0.25e-3
        _, lump = cone_drive_ratio(tp_patch, vol, duct, end, freqs)
        err = math.sqrt(sum(mn.db(abs(a) / abs(b)) ** 2 for a, b in zip(lump, real)) / len(real))
        if best is None or err < best[1]:
            best = (end, err, lump)
    end, err, lump = best
    return end, err, end / flanged_end(tp_patch.port_area_one), freqs, real, lump


# --------------------------------------------------------------------------- packaging in a principal plane


def wall_at(profile, z):
    """Inner wall distance from the axis at z (mm); behind the throat plane the bore's radius."""
    if z <= profile[0][0]:
        return profile[0][1]
    for (z0, r0), (z1, r1) in zip(profile, profile[1:]):
        if z0 <= z <= z1:
            return r0 + (r1 - r0) * (z - z0) / max(z1 - z0, 1e-9)
    return profile[-1][1]


def packaging(profile, frame_mm, depth_mm, sd_cm2, port_x, t_min=4.0, magnet_frac=0.6, cd_face=-18.0, cd_radius=60.0, clear=2.0, z_front=86.0, basket_frac=0.8, duct_max=14.0, offset_weight=0.5):
    """Fit a driver, cone toward the horn, on a flat pad outside the wall in one principal plane.

    The pad is a straight line `t_min` clear of the inner wall under the frame. The driver is a frame of
    `frame_mm`, a basket of `basket_frac` × frame at the pad tapering to a magnet of `magnet_frac` × frame at
    `depth_mm`. It must stay in front of the compression driver's face (`cd_face`, with `clear`) wherever
    it is inside its radius, and behind `z_front` (the back of the mouth flange). The port at `port_x` must
    open under the cone. Scans pad angle and position for the least duct length plus `offset_weight` times the
    port's distance from the cone centre, with the duct no longer than `duct_max`.

    Returns None if nothing fits, else a dict with the pad (centre z, r, angle), the duct length at the port,
    the port's offset from the cone centre along the pad, and the largest gap between pad and wall under the cone.
    """
    a_cone = math.sqrt(sd_cm2 * 100 / math.pi)  # mm
    best = None
    for alpha_deg in range(0, 71, 2):
        al = math.radians(alpha_deg)
        ux, ur = math.cos(al), math.sin(al)  # along the pad, toward the mouth
        nx, nr = -math.sin(al), math.cos(al)  # pad normal, outward
        zc = -20.0
        while zc <= 100.0:
            zc += 1.0
            z1, z2 = zc - 0.5 * frame_mm * ux, zc + 0.5 * frame_mm * ux
            if z2 > z_front:
                break
            # lift the pad clear of the wall under the whole frame
            rc = -1e9
            zz = max(z1, cd_face)
            while zz <= z2 + 1e-9:
                rc = max(rc, wall_at(profile, max(zz, 0.0)) + t_min / max(math.cos(al), 0.2) - (zz - zc) * math.tan(al))
                zz += 1.0
            # frame rear edge, basket and magnet corners against the compression driver
            pts = [(zc - 0.5 * frame_mm * ux, rc - 0.5 * frame_mm * ur)]
            for frac, dep in ((basket_frac, 0.0), (magnet_frac, depth_mm)):
                pts.append((zc - 0.5 * frac * frame_mm * ux + dep * nx, rc - 0.5 * frac * frame_mm * ur + dep * nr))
            if any(z < cd_face + clear and r < cd_radius + clear for z, r in pts):
                continue
            if pts[0][1] < wall_at(profile, max(pts[0][0], 0.0)) + 1.0:
                continue
            # the port: where the pad normal through the wall point at port_x meets the pad
            rw = wall_at(profile, port_x)
            s = ((port_x - zc) * ux + (rw - rc) * ur)  # position along the pad from the cone centre
            gap = -((port_x - zc) * nx + (rw - rc) * nr)  # wall to pad along the normal
            if abs(s) > a_cone - 3.0 or gap < t_min - 1e-6:
                continue
            gaps = []
            for k in range(-10, 11):
                sz = zc + k / 10 * a_cone * ux
                sr = rc + k / 10 * a_cone * ur
                gaps.append((sr - wall_at(profile, max(sz, 0.0))) * math.cos(al))
            if gap > duct_max:
                continue
            r_out = max(rc + 0.5 * frame_mm * ur, rc + 0.5 * magnet_frac * frame_mm * ur + depth_mm * nr, rc - 0.5 * magnet_frac * frame_mm * ur + depth_mm * nr)
            cand = {"alpha_deg": alpha_deg, "zc": zc, "rc": rc, "duct_mm": gap, "port_offset_mm": s, "max_gap_mm": max(gaps), "rear_edge_z": pts[0][0], "rear_edge_r": pts[0][1], "magnet_corner": pts[2], "r_out_mm": r_out, "cost": gap + offset_weight * abs(s)}
            if best is None or cand["cost"] < best["cost"] - 1e-9:
                best = cand
    return best


def load_all(paths):
    tps = {}
    for p in paths:
        if os.path.exists(p):
            tps.update(mn.load_twoports(p))
    return tps


# --------------------------------------------------------------------------- the search


TERMS = ("d0", "d14", "d26", "rhoc")
VB = {"SB Acoustics SB65WBAC25-4": 0.15e-3}


def default_vb(driver) -> float:
    """Rear cup per driver (m³): small enough to build, large enough to keep the box resonance under 300 Hz."""
    if driver.name in VB:
        return VB[driver.name]
    if driver.sd < 40e-4:
        return 0.3e-3
    if driver.sd < 70e-4:
        return 0.5e-3
    return 1.0e-3


def wall_profile(horn: dict, angle_deg: float):
    """Inner wall profile for a port angle: the principal plane's, or between them the ellipse through both."""
    if angle_deg >= 89.9:
        return horn["wall_v"]
    if angle_deg <= 0.1:
        return horn["wall_h"]
    t = math.radians(angle_deg)
    out = []
    for (z, a), (_, b) in zip(horn["wall_h"], horn["wall_v"]):
        out.append([z, a * b / math.sqrt((a * math.sin(t)) ** 2 + (b * math.cos(t)) ** 2)])
    return out


def cost(m: dict, spl_goal: float = 105.0) -> float:
    """Lower is better: flatness of the sum first, then level, then how much equalising the midrange needs."""
    return m["err_db"] + 0.5 * max(0.0, spl_goal - m["max_spl_db"]) + 0.15 * max(0.0, m["tilt_db"] - 12.0) + 0.3 * max(0.0, 92.0 - m["eff_sens_db"])


def search(tps: dict, drivers: dict, frames: dict, horn: dict, end_scale: float, f_low: float = 500.0, fcs=(1000.0, 1250.0, 1600.0), gaps=(3e-3, 4.7e-3, 6e-3), r_units=(0.0, 0.1, 0.25, 0.5, 1.0), extra_ducts=(0.0,), per_octave: float = 24.0, rows=None, driver_names=None, terms=TERMS):
    """Every row × driver that packages × chamber gap × port resistance × crossover, under every termination.
    Returns a list of dicts, one per design, with `m[term]` the metrics (lists dropped) and `cost[term]`."""
    out = []
    for rid, tp in tps.items():
        if rows is not None and rid not in rows:
            continue
        if tp.geometry != "patch":
            continue
        pre = Pre(tp, per_octave)
        prof = wall_profile(horn, tp.ports["angle_deg"])
        s_one = tp.port_area_one
        for name, d in drivers.items():
            if d.placeholder or name not in frames or (driver_names is not None and name not in driver_names):
                continue
            fr, dep, sdc = frames[name]
            pk = packaging(prof, fr, dep, sdc, tp.ports["x"])
            if pk is None:
                continue
            for extra in extra_ducts:
                duct = (pk["duct_mm"] + extra) * 1e-3
                for gap in gaps:
                    for ru in r_units:
                        rex = ru * RHO * C0 / s_one
                        br = make_branch(d, tp, gap, duct, r_extra=rex, vb=default_vb(d), end_scale=end_scale, offset=abs(pk["port_offset_mm"]) * 1e-3)
                        nets = {t: axis_network(pre, br, t) for t in terms}
                        for fc in fcs:
                            ms = {}
                            for t in terms:
                                m = score_net(pre, br, nets[t], fc, f_low=f_low)
                                ms[t] = {k: v for k, v in m.items() if not isinstance(v, list)}
                            out.append({
                                "row": rid, "angle": tp.ports["angle_deg"], "x": tp.ports["x"], "port_cm2": s_one * 1e4, "n_ports": tp.n_ports,
                                "driver": name, "gap_mm": gap * 1e3, "vfc_cm3": br.vfc * 1e6, "duct_mm": duct * 1e3, "end_mm": br.end_len * 1e3,
                                "offset_mm": pk["port_offset_mm"], "pad_deg": pk["alpha_deg"], "r_units": ru, "r_extra": rex, "vb_l": br.vb * 1e3, "fc": fc, "f_low": f_low,
                                "m": ms, "cost": {t: cost(ms[t]) for t in terms},
                            })
    return out


# --------------------------------------------------------------------------- finalists: every angle


def full_eval(tp: mn.TwoPort, branch: mn.MidBranch, fc: float, term: str = "d0", f_low: float = 500.0, level_db: float = 100.0, window=(50.0, 35.0), per_octave: float = 48.0, throat_tp: mn.TwoPort | None = None, baseline_tp: mn.TwoPort | None = None, stopband_boost: bool = True) -> dict:
    """One design at every angle, on a fine grid.

    Filters as in `score_net`: the midrange equalised on axis to its LR4 target (gain capped at the most it
    needs in band), the compression driver equalised on axis to the LR4 high-pass as on the unported horn.
    `stopband_boost=False` stops the midrange equaliser from using more gain above fc than it uses at fc.
    `throat_tp` / `baseline_tp` take the throat way and its unported reference from other rows on the same
    grid (real geometry and its baseline); by default both come from `tp` (a patch row: the port at rest is
    the unported horn).

    Returns the on-axis scores plus: sum_loss_fc_db (worst |m+t|/(|m|+|t|) inside the window at fc),
    sum_loss_band_db (the same, worst over fc/1.5..1.5 fc), bw_* = [H, V] −6 dB beamwidths of the midrange,
    the throat and the sum at 0.8 fc, fc and 1.25 fc, thr_window_db (largest change of the throat's response
    inside the window, fc..4.5 kHz), and curves for plotting.
    """
    fine = tp if per_octave is None else mn.resample(tp, per_octave)
    f = fine.freqs
    n = len(f)
    term_ = termination(term, fine.throat_area)
    ttp = fine if throat_tp is None else (throat_tp if per_octave is None else mn.resample(throat_tp, freqs=f))
    btp = None if baseline_tp is None else (baseline_tp if per_octave is None else mn.resample(baseline_tp, freqs=f))
    mid = mn.solve(fine, branch, v_mid=1.0, termination=term_)
    thr = mn.solve(ttp, branch, u_throat=1.0, termination=term_)
    ref = mn.solve(btp, None, u_throat=1.0, termination=term_) if btp is not None else mn.solve(ttp if ttp.geometry == "patch" else fine, None, u_throat=1.0, termination=term_)
    r = fine.radius
    lp = [lr4_lp(x, fc) * lr4_hp(x, f_low) for x in f]
    # The compression driver's target carries the phase of the midrange's low high-pass (an all-pass in the
    # real crossover), so the two targets stay in phase through the crossover.
    hp = [lr4_hp(x, fc) * lr4_hp(x, f_low) / abs(lr4_hp(x, f_low)) for x in f]
    m_ax, t_ax, t0_ax = mid.axis(), thr.axis(), ref.axis()
    sens_v = [mn.spl_db(p, r) for p in m_ax]
    t_db = [mn.db(abs(x)) for x in lp]
    band = [i for i in range(n) if f_low <= f[i] <= fc]
    need = [t_db[i] - sens_v[i] for i in range(n)]
    top = max(need[i] for i in band)
    cap = [min(1.0, 10 ** ((top - need[i]) / 20.0)) for i in range(n)]
    if not stopband_boost:
        # Above the crossover the equaliser may cut but never asks for more gain than it uses at fc itself:
        # a null up there is left alone rather than filled.
        i_fc = min(range(n), key=lambda i: abs(math.log(f[i] / fc)))
        e_fc = need[i_fc] - t_db[i_fc]  # equaliser gain at fc, target roll-off taken out
        for i in range(n):
            if f[i] > fc:
                e_i = need[i] - t_db[i]
                cap[i] = min(cap[i], 10 ** ((e_fc - e_i) / 20.0)) if e_i > e_fc else cap[i]
    g = mn.P_REF * 10 ** (level_db / 20.0) / r
    fm = [g * lp[i] * cap[i] / m_ax[i] for i in range(n)]
    ft = [g * hp[i] / t0_ax[i] for i in range(n)]
    angles = fine.angles
    out = {"freqs": f, "angles": angles, "sum_h_db": [], "sum_v_db": [], "sum_db": [], "mid_db": [], "throat_db": [], "sum_loss_db": [], "thr_change_axis_db": [], "thr_change_window_db": [], "raw_mid_db": [x + mn.db(2.83) for x in sens_v]}
    bws = {"mid": [], "throat": [], "sum": []}
    for i in range(n):
        worst = 0.0
        wdev = 0.0
        planes = {}
        bw = {"mid": [], "throat": [], "sum": []}
        for plane, half in (("h", window[0]), ("v", window[1])):
            m = [mid.p[plane][i][a] * fm[i] for a in range(len(angles))]
            t = [thr.p[plane][i][a] * ft[i] for a in range(len(angles))]
            s = [m[a] + t[a] for a in range(len(angles))]
            planes[plane] = [mn.spl_db(x, r) for x in s]
            for a, ang in enumerate(angles):
                if ang <= half + 1e-9:
                    worst = min(worst, mn.db(abs(s[a]) / max(abs(m[a]) + abs(t[a]), 1e-300)))
                    dv = mn.db(abs(thr.p[plane][i][a]) / abs(ref.p[plane][i][a]))
                    if abs(dv) > abs(wdev):
                        wdev = dv
            bw["mid"].append(mn.beamwidth([mn.db(abs(x)) for x in m], angles))
            bw["throat"].append(mn.beamwidth([mn.db(abs(x)) for x in t], angles))
            bw["sum"].append(mn.beamwidth(planes[plane], angles))
        for k in bws:
            bws[k].append(bw[k])
        out["sum_h_db"].append(planes["h"])
        out["sum_v_db"].append(planes["v"])
        out["sum_db"].append(planes["h"][0])
        out["mid_db"].append(mn.spl_db(m_ax[i] * fm[i], r))
        out["throat_db"].append(mn.spl_db(t_ax[i] * ft[i], r))
        out["sum_loss_db"].append(worst)
        out["thr_change_axis_db"].append(mn.db(abs(t_ax[i]) / abs(t0_ax[i])))
        out["thr_change_window_db"].append(wdev)

    def at(freq):
        return min(range(n), key=lambda i: abs(math.log(f[i] / freq)))

    for name, fr in (("lo", 0.8 * fc), ("fc", fc), ("hi", 1.25 * fc)):
        i = at(fr)
        for k in bws:
            out[f"bw_{k}_{name}"] = bws[k][i]
    win = [i for i in range(n) if f_low <= f[i] <= min(4500.0, f[-1])]
    hf = [i for i in range(n) if fc <= f[i] <= min(4500.0, f[-1])]
    xo = [i for i in range(n) if fc / 1.5 <= f[i] <= fc * 1.5]
    dev = [out["sum_db"][i] - level_db - mn.db(abs(lp[i] + hp[i])) for i in range(n)]
    i_e = max(win, key=lambda i: abs(dev[i]))
    i_t = min(hf, key=lambda i: out["thr_change_axis_db"][i])
    d = branch.driver
    volts = [abs(fm[i]) for i in range(n)]
    lmax = {"xmax": math.inf, "port": math.inf, "power": math.inf}
    for i in range(n):
        if f[i] < 0.8 * f_low or f[i] > 1.6 * fc:
            continue
        x_pk = math.sqrt(2) * abs(mid.x_cone[i])
        v_pk = math.sqrt(2) * abs(mid.v_port[i])
        gg = (1.0 / mid.z_in[i]).real if mid.z_in[i] else 0.0
        if d.xmax > 0 and x_pk > 0:
            lmax["xmax"] = min(lmax["xmax"], sens_v[i] + mn.db(d.xmax / x_pk) - t_db[i] - mn.db(cap[i]))
        if v_pk > 0:
            lmax["port"] = min(lmax["port"], sens_v[i] + mn.db(17.0 / v_pk) - t_db[i] - mn.db(cap[i]))
        if d.pe > 0 and gg > 0:
            lmax["power"] = min(lmax["power"], sens_v[i] + mn.db(math.sqrt(d.pe / gg)) - t_db[i] - mn.db(cap[i]))
    out.update({
        "dev_db": dev,
        "err_db": abs(dev[i_e]), "err_hz": f[i_e],
        "thr_min_db": out["thr_change_axis_db"][i_t], "thr_min_hz": f[i_t],
        "thr_window_db": max((abs(out["thr_change_window_db"][i]) for i in hf), default=0.0),
        "sum_loss_fc_db": out["sum_loss_db"][at(fc)],
        "sum_loss_band_db": min(out["sum_loss_db"][i] for i in xo),
        "eff_sens_db": -top + mn.db(2.83),
        "tilt_db": top - min(need[i] for i in band),
        "max_spl_db": min(lmax.values()), "max_spl_by": min(lmax, key=lmax.get), "max_xmax_db": lmax["xmax"], "max_port_db": lmax["port"], "max_power_db": lmax["power"],
        "x_peak_mm_at_level": max(math.sqrt(2) * abs(mid.x_cone[i]) * volts[i] for i in range(n)) * 1e3,
        "v_port_at_level": max(math.sqrt(2) * abs(mid.v_port[i]) * volts[i] for i in range(n)),
        "volts_max_at_level": max(volts[i] for i in band),
        "z_in_min_ohm": min(abs(z) for z in mid.z_in if z),
    })
    return out


# --------------------------------------------------------------------------- rebuilding a recorded candidate


def rebuild_candidate(c: dict, drivers: dict | None = None):
    """The two-port and branch of an entry of candidates.json."""
    drivers = drivers or mn.load_drivers()
    tp = mn.load_twoports(os.path.join(ROOT, c["row_file"]))[c["row_id"]]
    br = mn.MidBranch(drivers[c["driver"]], n_drivers=c["n_drivers"], vb=c["vb_m3"], vfc=c["vfc_m3"], duct_len=c["duct_len_m"], end_len=c["end_len_m"], r_extra=c["r_extra_pa_s_m3"])
    return tp, br


def _candidates(path: str) -> None:
    with open(path) as fh:
        data = json.load(fh)["candidates"]
    for name, c in data.items():
        tp, br = rebuild_candidate(c)
        print(f"{name}: {c['title']}")
        print(f"   port {tp.port_area_one * 1e4:.2f} cm² × {tp.n_ports} at {tp.ports['x']:.0f} mm, chamber {br.vfc * 1e6:.1f} cm³, duct {br.duct_len * 1e3:.1f} + {br.end_len * 1e3:.1f} mm, port resistance {br.r_extra:.2e} Pa·s/m³, crossover {c['fc_hz']:.0f} Hz")
        for t in TERMS:
            e = full_eval(tp, br, c["fc_hz"], t, f_low=c.get("f_low_hz", 500.0))
            print(f"   {t:5s} sum error {e['err_db']:.2f} dB at {e['err_hz']:.0f} Hz, throat {e['thr_min_db']:.1f} dB, sum loss {e['sum_loss_band_db']:.1f} dB, max level {e['max_spl_db']:.1f} dB ({e['max_spl_by']}), sensitivity {e['eff_sens_db']:.1f} dB, tilt {e['tilt_db']:.1f} dB")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "candidates":
        _candidates(sys.argv[2] if len(sys.argv) > 2 else os.path.join(OUT, "candidates.json"))
    else:
        print(__doc__)
