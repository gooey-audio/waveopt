#!/usr/bin/env python3
"""What a compression driver presents at the horn's throat: a lumped model in place of the closed-tube guess.

The mid-entry study terminated the solver's throat plane with a rigid wall, a closed tube (d0..d44) or ρc.
This module chains, from the throat plane backwards,

    bore through the rear plate  ->  the driver's exit tube (conical)  ->  phase-plug channels
        ->  front (compression) chamber  ->  diaphragm: mass, suspension, loss, rear chamber, motor

and returns the acoustic impedance looking back into the driver as f -> Z (Pa·s/m³, exp(+iωt)), which
`midnet.solve(termination=...)` takes as it is. `full_eval` below is `study_design.full_eval` with that
impedance (or a named termination) at the throat.

The B&C DE250's lumped parameters are not published. `nominal()` is built from a hobbyist AkAbak script
fitted to B&C's impedance curve and from a teardown; `ensemble()` draws the uncertain ones inside ranges
(see RANGES and SOURCES). Tubes are lossless; the amplifier is a short by default (active crossover).

    python3 tools/acoustic-probes/cdterm.py ensemble        # runs/probes/mid/cd/ensemble.json
    python3 tools/acoustic-probes/cdterm.py designs         # runs/probes/mid/cd/designs.json
"""
from __future__ import annotations

import cmath
import json
import math
import random
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import midnet as mn  # noqa: E402

RHO, C0 = mn.RHO, mn.C0
OUT = HERE.parent.parent / "runs" / "probes" / "mid" / "cd"

SOURCES = {
    "akabak": "https://forum.speakerplans.com/akabak-script-for-de250-compression-driver_topic69888.html (hobbyist AkAbak script for the DE250, fitted by eye to B&C's impedance curve; dimensions said to be measured on dismantled units)",
    "datasheet": "https://www.bcspeakers.com/en/products/hf-driver/1-0/8/de250-8.pdf (maker: Le 0.11 mH, 44 mm coil, polyimide, impedance curve on the ME45 horn: about 6.2 ohm at DC, peaks near 15 ohm at 0.72 kHz and 18.5 ohm at 1.7 kHz, minimum 7.8 ohm)",
    "teardown": "http://redspade-audio.blogspot.com/2011/09/b-de250-1-compression-driver-looking.html (hobbyist teardown: 44 mm dome, concentric-slot plastic phase plug, conical exit tube of about 12 to 13 degrees included, small rear chamber with a little foam)",
}


@dataclass
class CD:
    """A compression driver and the bore it is bolted to. SI units."""

    name: str = "B&C DE250 (nominal guess)"
    re: float = 6.3  # Ω
    le: float = 0.11e-3  # H
    bl: float = 7.5  # T·m
    mms: float = 1.1e-3  # kg
    cms: float = 30e-6  # m/N, suspension alone
    rms: float = 0.5  # N·s/m
    sd: float = 14.9e-4  # m², diaphragm area acting on the front and rear chambers
    v_rear: float = 12e-6  # m³, rear chamber
    v_front: float = 2.0e-6  # m³, air between diaphragm and phase plug
    slot_len: float = 12e-3  # m, phase-plug channels
    slot_area: float = 2.5e-4  # m², their mean total area
    exit_len: float = 30e-3  # m, conical exit tube inside the driver
    exit_d0: float = 23.2e-3  # m, its diameter at the phase plug
    exit_d1: float = 25.4e-3  # m, its diameter at the driver's flange
    bore_len: float = 18e-3  # m, bore through the horn's rear plate, as printed
    bore_area: float | None = None  # m²; None = the area passed to `termination` (the solver's throat)
    rg: float = 0.0  # Ω in series with the coil (amplifier, cable, passive filter)

    # ------------------------------------------------------------------ diaphragm
    def k_total(self) -> float:
        """Suspension plus rear-chamber stiffness (N/m)."""
        k_rear = RHO * C0 * C0 * self.sd**2 / self.v_rear if self.v_rear > 0 and math.isfinite(self.v_rear) else 0.0
        return 1.0 / self.cms + k_rear

    def f_mech(self) -> float:
        """Mechanical resonance with the rear chamber, in vacuum at the front (Hz)."""
        return math.sqrt(self.k_total() / self.mms) / (2 * math.pi)

    def z_mech(self, f: float, amp: str = "short") -> complex:
        """Mechanical impedance of the diaphragm (N·s/m): mass, loss, stiffness and the motor's damping."""
        w = 2 * math.pi * f
        z = 1j * w * self.mms + self.rms + self.k_total() / (1j * w)
        if amp == "short":
            z += self.bl**2 / (self.re + self.rg + 1j * w * self.le)
        elif amp != "open":
            raise ValueError("amp is 'short' or 'open'")
        return z

    # ------------------------------------------------------------------ the chain, as admittances
    def segments(self, area: float | None = None, n_cone: int = 6) -> list[tuple[float, float]]:
        """(length, area) of each tube from the diaphragm side to the throat plane."""
        seg = [(self.slot_len, self.slot_area)]
        for i in range(n_cone):
            d = self.exit_d0 + (self.exit_d1 - self.exit_d0) * (i + 0.5) / n_cone
            seg.append((self.exit_len / n_cone, math.pi * d * d / 4))
        seg.append((self.bore_len, self.bore_area or area or math.pi * self.exit_d1**2 / 4))
        return [(length, a) for length, a in seg if length > 0]

    def y_throat(self, f: float, area: float | None = None, amp: str = "short", blocked: bool = False) -> complex:
        """Acoustic admittance looking back into the driver from the throat plane (m³/(Pa·s))."""
        w = 2 * math.pi * f
        k = w / C0
        y = 1j * w * self.v_front / (RHO * C0 * C0)
        if not blocked:
            y += self.sd**2 / self.z_mech(f, amp)
        for length, a in self.segments(area):
            y0 = a / (RHO * C0)
            c, s = math.cos(k * length), math.sin(k * length)
            y = y0 * (y * c + 1j * y0 * s) / (y0 * c + 1j * y * s)
        return y

    def z_throat(self, f: float, area: float | None = None, amp: str = "short", blocked: bool = False) -> complex:
        y = self.y_throat(f, area, amp, blocked)
        return 1.0 / y if abs(y) > 1e-30 else complex(1e30, 0.0)

    def termination(self, area: float | None = None, amp: str = "short", blocked: bool = False):
        """f -> Z at the solver's throat plane, for `midnet.solve(termination=...)`."""
        return lambda f: self.z_throat(f, area, amp, blocked)

    # ------------------------------------------------------------------ derived
    def enclosed_volume(self, area: float | None = None) -> float:
        return self.v_front + sum(length * a for length, a in self.segments(area))

    def compliance_lf(self, area: float | None = None) -> float:
        """Low-frequency acoustic compliance seen at the throat plane (m³/Pa): the enclosed air plus the diaphragm on its springs."""
        return self.enclosed_volume(area) / (RHO * C0 * C0) + self.sd**2 / self.k_total()

    def path_length(self) -> float:
        """Throat plane to diaphragm along the axis (m)."""
        return self.slot_len + self.exit_len + self.bore_len

    def electrical_impedance(self, f: float, load: str = "rhoc") -> complex:
        """Input impedance at the terminals with the driver's exit on a plane-wave tube ('rhoc') or blocked ('closed').
        A plausibility check against the data sheet's curve, which was taken on a horn."""
        w = 2 * math.pi * f
        k = w / C0
        a_exit = math.pi * self.exit_d1**2 / 4
        y = a_exit / (RHO * C0) if load == "rhoc" else 0j
        segs = [(length, a) for length, a in self.segments()[:-1]]  # no bore
        for length, a in reversed(segs):
            y0 = a / (RHO * C0)
            c, s = math.cos(k * length), math.sin(k * length)
            y = y0 * (y * c + 1j * y0 * s) / (y0 * c + 1j * y * s)
        y += 1j * w * self.v_front / (RHO * C0 * C0)
        z_ac = 1.0 / y if abs(y) > 1e-30 else complex(1e30, 0.0)
        zm = 1j * w * self.mms + self.rms + self.k_total() / (1j * w) + self.sd**2 * z_ac
        return self.re + 1j * w * self.le + self.bl**2 / zm


# --------------------------------------------------------------------------- named limits


def closed_tube(length_m: float, area: float):
    """f -> Z of a rigid closed tube; length 0 is the rigid throat ('rigid')."""
    if length_m <= 0:
        return "rigid"
    z0 = RHO * C0 / area

    def z(f):
        kd = 2 * math.pi * f / C0 * length_m
        s = math.sin(kd)
        return -1j * z0 * math.cos(kd) / (s if abs(s) > 1e-9 else 1e-9)

    return z


def make(spec, area: float):
    """A termination from 'rigid' | 'rhoc' | 'd<mm>' | a CD | an f -> Z callable."""
    if isinstance(spec, CD):
        return spec.termination(area)
    if callable(spec):
        return spec
    if spec in ("rigid", "rhoc"):
        return spec
    if isinstance(spec, str) and spec.startswith("d"):
        return closed_tube(float(spec[1:]) * 1e-3, area)
    raise ValueError(f"unknown termination {spec!r}")


def reflection(z: complex, area: float) -> complex:
    """Pressure reflection coefficient at the throat plane for a wave coming down a tube of `area` from the horn."""
    z0 = RHO * C0 / area
    return (z - z0) / (z + z0)


def equivalent_length(z: complex, f: float, area: float) -> float:
    """Length (m) of the rigid closed tube whose reflection has the same phase, in [0, half a wavelength)."""
    r = reflection(z, area)
    k = 2 * math.pi * f / C0
    return ((-cmath.phase(r)) % (2 * math.pi)) / (2 * k)


# --------------------------------------------------------------------------- nominal and ensemble

# (low, high, how drawn). The nominal sits inside each.
RANGES = {
    "bl": (6.5, 9.5, "uniform"),  # akabak: 9.3 fitted, "should be lower more like 7.5"
    "mms": (0.9e-3, 1.5e-3, "uniform"),  # akabak: 1.4 g fitted, "nearer 1 g" (scaled from a 4 in JBL diaphragm)
    "cms": (20e-6, 45e-6, "log"),  # akabak: 30e-6, "chosen to give the correct resonant frequencies"
    "rms": (0.3, 1.5, "log"),  # akabak: 0.5, a guess
    "sd": (13.0e-4, 17.3e-4, "uniform"),  # 40 mm dome .. 47 mm outer chamber diameter (akabak dimensions)
    "v_rear": (5e-6, 20e-6, "log"),  # akabak: 5 cm³ fitted, "about 20 cm³" measured by others
    "v_front": (1.2e-6, 3.5e-6, "uniform"),  # 1 mm under the dome .. plus the ring chamber
    "slot_len": (8e-3, 16e-3, "uniform"),  # not measured anywhere: a guess from the driver's depth
    "slot_area": (1.5e-4, 3.5e-4, "uniform"),  # compression ratio about 4 to 10: a guess
    "exit_len": (22e-3, 34e-3, "uniform"),  # akabak: 30 mm, 23.2 mm to 25.4 mm
    "re": (5.9, 6.4, "uniform"),  # akabak 6.3; a forum measurement of 6.1
}


def nominal(**changes) -> CD:
    """The DE250 as best guessed (see SOURCES); keyword arguments override fields."""
    return replace(CD(), **changes)


def plausible(cd: CD) -> bool:
    """Loose agreement with what the data sheet shows: a damped resonance between 0.6 and 2 kHz whose motional
    peak on a resistive load stands 3 to 25 ohm above Re."""
    best_f, best = 0.0, 0.0
    for i in range(60):
        f = 300 * (10 ** (i / 59 * math.log10(4000 / 300)))
        z = abs(cd.electrical_impedance(f))
        if z > best:
            best_f, best = f, z
    return 600 <= best_f <= 2000 and 3 <= best - cd.re <= 25


def ensemble(n: int = 48, seed: int = 20261229, **fixed) -> list[CD]:
    """`n` parameter sets drawn inside RANGES (seeded), keeping those that pass `plausible`. `fixed` pins fields."""
    rng = random.Random(seed)
    out = []
    tries = 0
    while len(out) < n and tries < 100 * n:
        tries += 1
        vals = {}
        for key, (lo, hi, how) in RANGES.items():
            vals[key] = math.exp(rng.uniform(math.log(lo), math.log(hi))) if how == "log" else rng.uniform(lo, hi)
        vals.update(fixed)
        cd = replace(CD(), name=f"draw {len(out):02d}", **vals)
        if plausible(cd):
            out.append(cd)
    return out


def from_dict(d: dict) -> CD:
    return CD(**{k: v for k, v in d.items() if k in CD.__dataclass_fields__})


# --------------------------------------------------------------------------- study_design with any termination


def full_eval(tp, branch, fc, term, **kw):
    """`study_design.full_eval` with `term` a name ('d26', 'rhoc'), a CD or an f -> Z callable."""
    import study_design as sd

    if isinstance(term, str):
        return sd.full_eval(tp, branch, fc, term, **kw)
    orig = sd.termination
    sd.termination = lambda name, area: make(term, area) if name == "_cd" else orig(name, area)
    try:
        return sd.full_eval(tp, branch, fc, "_cd", **kw)
    finally:
        sd.termination = orig


def port_null(pre, term):
    """`report_mid.port_null` with any termination: (frequency, depth) of the midrange's reflection null."""
    import report_mid as rm

    if isinstance(term, str):
        return rm.port_null(pre, term)
    pre._y["_cd"] = mn.termination_admittance(pre.tp, make(term, pre.tp.throat_area))
    try:
        return rm.port_null(pre, "_cd")
    finally:
        del pre._y["_cd"]


def reflection_dip(fine_tp, branch, term, lo=500.0, hi=1400.0):
    """Where the wave the ports send back to the driver takes most from the midrange: the lowest point of the
    midrange's on-axis response against the same response with an absorbing throat, between `lo` and `hi`.
    Returns (frequency, dB). `fine_tp` should be resampled finely (48 per octave)."""
    ref = mn.solve(fine_tp, branch, v_mid=1.0, termination="rhoc").axis_db()
    y = mn.solve(fine_tp, branch, v_mid=1.0, termination=make(term, fine_tp.throat_area)).axis_db()
    idx = [i for i, f in enumerate(fine_tp.freqs) if lo <= f <= hi]
    i = min(idx, key=lambda k: y[k] - ref[k])
    return fine_tp.freqs[i], y[i] - ref[i]


# --------------------------------------------------------------------------- the studies


def pct(values, q):
    v = sorted(values)
    if not v:
        return float("nan")
    x = q * (len(v) - 1)
    i = int(math.floor(x))
    j = min(i + 1, len(v) - 1)
    return v[i] + (v[j] - v[i]) * (x - i)


def stats(values):
    return {"p10": pct(values, 0.1), "median": pct(values, 0.5), "p90": pct(values, 0.9), "min": min(values), "max": max(values)}


THROAT_AREA = 0.0004937840864493226  # the solver's throat on the published horn (m²)


def study_ensemble(n=48, seed=20261229, area=THROAT_AREA):
    cds = ensemble(n, seed)
    nom = nominal()
    freqs = [300 * (10 / 1) ** (i / 40) for i in range(41)]  # 300 Hz .. 3 kHz
    rows = []
    for f in freqs:
        mags = [abs(reflection(c.z_throat(f, area), area)) for c in cds]
        lens = [equivalent_length(c.z_throat(f, area), f, area) * 1e3 for c in cds]
        zn = nom.z_throat(f, area)
        zb = nom.z_throat(f, area, blocked=True)
        zo = nom.z_throat(f, area, amp="open")
        rows.append({
            "f": f, "refl_mag": stats(mags), "equiv_len_mm": stats(lens),
            "nominal": {"refl_mag": abs(reflection(zn, area)), "equiv_len_mm": equivalent_length(zn, f, area) * 1e3},
            "nominal_blocked_equiv_len_mm": equivalent_length(zb, f, area) * 1e3,
            "nominal_open_circuit": {"refl_mag": abs(reflection(zo, area)), "equiv_len_mm": equivalent_length(zo, f, area) * 1e3},
            "half_wavelength_mm": C0 / f / 2 * 1e3,
        })
    out = {
        "note": "Reflection at the solver's throat plane looking into the bore and driver, amplifier connected. equiv_len_mm is the rigid closed tube with the same reflection phase (the earlier d0..d44 cases); it wraps at half a wavelength.",
        "seed": seed, "throat_area_m2": area, "sources": SOURCES, "ranges": {k: list(v) for k, v in RANGES.items()},
        "nominal": asdict(nom), "nominal_f_mech_hz": nom.f_mech(), "nominal_path_mm": nom.path_length() * 1e3,
        "draws": [asdict(c) | {"f_mech_hz": c.f_mech(), "path_mm": c.path_length() * 1e3} for c in cds],
        "by_frequency": rows,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(OUT / "ensemble.json", "w"), indent=1)
    return out


def study_designs(n=48, seed=20261229):
    import report_mid as rm
    import study_design as sd

    drivers = mn.load_drivers()
    cands = json.load(open(rm.MID / "design" / "candidates.json"))["candidates"]
    f1 = rm.rows_by_id(rm.FINAL / "f1.jsonl")
    cds = ensemble(n, seed)
    nom = nominal()
    cases = [("A", "LaVoce FSN041.00"), ("A", "FaitalPRO 4FE44"), ("A", "B&C Speakers 4NDF34"), ("R1", "FaitalPRO 3FE22")]
    fcs = (800.0, 900.0, 1000.0, 1100.0, 1200.0)
    geo = {}
    out = {"note": "Real-geometry rows; throat way equalised on the unported horn with the same termination. sum_err_db: largest departure of the summed on-axis response from target, f_low..4.5 kHz. cut_db: deepest cut the passive midranges make in the compression driver, fc..4.5 kHz. loss_db: worst off-axis loss of the sum inside the window, fc/1.5..1.5 fc. pass = sum_err <= 1.5 dB and loss <= 1.0 dB.",
           "seed": seed, "n": len(cds), "cases": []}
    for key, drv_name in cases:
        cfg = rm.DESIGNS[key]
        if key not in geo:
            real = mn.TwoPort(rm.merge(rm.row_of(cfg["real"]), rm.row_of(cfg["dense"])))
            base = mn.TwoPort(rm.merge(f1["base-w40"], rm.row_of(cfg["dense_base"])))
            pre = sd.Pre(mn.TwoPort(rm.row_of(cfg["patch"])), 48)
            geo[key] = (real, base, pre)
        real, base, pre = geo[key]
        br = mn.MidBranch(drivers[drv_name], n_drivers=2, vb=cands[cfg["cand"]]["vb_m3"])
        case = {"design": key, "driver": drv_name, "by_fc": []}
        for fc in fcs:
            ev = [full_eval(real, br, fc, c, per_octave=None, throat_tp=real, baseline_tp=base) for c in cds]
            en = full_eval(real, br, fc, nom, per_octave=None, throat_tp=real, baseline_tp=base)
            ref = {t: sd.full_eval(real, br, fc, t, per_octave=None, throat_tp=real, baseline_tp=base) for t in ("d26", "d44", "rhoc")}
            err, cut, loss = [e["err_db"] for e in ev], [e["thr_min_db"] for e in ev], [-e["sum_loss_band_db"] for e in ev]
            ok = [a <= 1.5 and b <= 1.0 for a, b in zip(err, loss)]
            case["by_fc"].append({
                "fc": fc, "sum_err_db": stats(err), "cut_db": stats(cut), "loss_db": stats(loss), "pass_fraction": sum(ok) / len(ok),
                "max_spl_db": stats([e["max_spl_db"] for e in ev]), "sens_db": stats([e["eff_sens_db"] for e in ev]), "eq_range_db": stats([e["tilt_db"] for e in ev]),
                "nominal": {"sum_err_db": en["err_db"], "cut_db": en["thr_min_db"], "loss_db": -en["sum_loss_band_db"]},
                "named": {t: {"sum_err_db": e["err_db"], "cut_db": e["thr_min_db"], "loss_db": -e["sum_loss_band_db"]} for t, e in ref.items()},
            })
            print(f"{key} {drv_name[:22]:22s} fc {fc:5.0f}: err {pct(err, .5):.2f} [{pct(err, .1):.2f}, {pct(err, .9):.2f}]  cut {pct(cut, .5):.2f} [{pct(cut, .1):.2f}, {pct(cut, .9):.2f}]  loss {pct(loss, .5):.2f} [{pct(loss, .1):.2f}, {pct(loss, .9):.2f}]  pass {sum(ok) / len(ok):.2f}  | nominal {en['err_db']:.2f}/{-en['sum_loss_band_db']:.2f}  d26 {ref['d26']['err_db']:.2f}/{-ref['d26']['sum_loss_band_db']:.2f}", flush=True)
        good = [b["fc"] for b in case["by_fc"] if b["pass_fraction"] >= 0.9]
        case["highest_fc_90pct"] = max(good) if good else None
        out["cases"].append(case)
    out["reflection_dip"] = {"note": "Lowest point of the midrange's on-axis response relative to an absorbing throat, 500 to 1400 Hz, 48 points per octave. This replaces report_mid.port_null here: that looks for a null 8 dB deep, and with a damped driver there is none."}
    variants = {
        "amplifier open circuit": nominal(rg=1e9),
        "8 ohm in series (passive network)": nominal(rg=8.0),
        "bore shortened to 6 mm": nominal(bore_len=6e-3),
        "no bore": nominal(bore_len=0.0),
    }
    for key, drv_name in (("A", "LaVoce FSN041.00"), ("R1", "FaitalPRO 3FE22")):
        real, base, pre = geo[key]
        cfg = rm.DESIGNS[key]
        br = mn.MidBranch(drivers[drv_name], n_drivers=2, vb=cands[cfg["cand"]]["vb_m3"])
        fine = mn.resample(real, 48)
        area = fine.throat_area
        dips = [reflection_dip(fine, br, c) for c in cds]
        named = {t: reflection_dip(fine, br, t) for t in ("d0", "d14", "d26", "d32", "d38", "d44")}
        named["nominal driver, diaphragm blocked"] = reflection_dip(fine, br, nom.termination(area, blocked=True))
        nd = reflection_dip(fine, br, nom)
        entry = {"driver": drv_name, "hz": stats([d[0] for d in dips]), "db": stats([d[1] for d in dips]), "nominal": {"hz": nd[0], "db": nd[1]},
                 "named": {k: {"hz": v[0], "db": v[1]} for k, v in named.items()}, "variants": {}}
        for vname, v in variants.items():
            d = reflection_dip(fine, br, v)
            ev = {}
            for fc in (900.0, 1000.0):
                e = full_eval(real, br, fc, v, per_octave=None, throat_tp=real, baseline_tp=base)
                ev[f"{fc:.0f}"] = {"sum_err_db": e["err_db"], "cut_db": e["thr_min_db"], "loss_db": -e["sum_loss_band_db"], "sens_db": e["eff_sens_db"], "eq_range_db": e["tilt_db"], "max_spl_db": e["max_spl_db"]}
            entry["variants"][vname] = {"dip_hz": d[0], "dip_db": d[1], "by_fc": ev}
            print(f"  {key} {vname:34s} dip {d[0]:.0f} Hz {d[1]:.1f} dB; fc 900: err {ev['900']['sum_err_db']:.2f} loss {ev['900']['loss_db']:.2f} sens {ev['900']['sens_db']:.1f}; fc 1000: err {ev['1000']['sum_err_db']:.2f} loss {ev['1000']['loss_db']:.2f} sens {ev['1000']['sens_db']:.1f}")
        out["reflection_dip"][key] = entry
        print(f"dip {key}: {pct([d[0] for d in dips], .5):.0f} Hz [{pct([d[0] for d in dips], .1):.0f}, {pct([d[0] for d in dips], .9):.0f}], {pct([d[1] for d in dips], .5):.1f} dB [{pct([d[1] for d in dips], .1):.1f}, {pct([d[1] for d in dips], .9):.1f}]; nominal {nd[0]:.0f} Hz {nd[1]:.1f} dB; " + "; ".join(f"{k} {v[0]:.0f} Hz {v[1]:.1f} dB" for k, v in named.items()))
    OUT.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(OUT / "designs.json", "w"), indent=1)
    return out


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "ensemble"
    if what == "ensemble":
        o = study_ensemble()
        nom = from_dict(o["nominal"])
        print(f"nominal: mechanical resonance {nom.f_mech():.0f} Hz, path {nom.path_length() * 1e3:.0f} mm, {len(o['draws'])} draws")
        for r in o["by_frequency"][::4]:
            e, m = r["equiv_len_mm"], r["refl_mag"]
            print(f"{r['f']:6.0f} Hz  |R| {m['median']:.2f} [{m['p10']:.2f}, {m['p90']:.2f}]  equivalent closed length {e['median']:5.1f} mm [{e['p10']:5.1f}, {e['p90']:5.1f}]  nominal {r['nominal']['equiv_len_mm']:5.1f}  blocked {r['nominal_blocked_equiv_len_mm']:5.1f}  open-circuit |R| {r['nominal_open_circuit']['refl_mag']:.2f} len {r['nominal_open_circuit']['equiv_len_mm']:5.1f}")
    elif what == "designs":
        study_designs()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
