#!/usr/bin/env python3
"""midnet: close a driver, a chamber, a duct and a crossover round the horn's two-port.

`acoustic-probes mid` solves the horn once per port layout and writes it as an
acoustic two-port (throat, midrange surface) plus the pressure each of them
radiates per unit volume velocity. Everything else in a mid-entry design is
lumped: the midrange driver, its rear box, the chamber in front of its cone, the
duct through the horn wall, what the compression driver presents at the throat,
and the crossover. This module adds those without another BEM solve.

Pure Python (cmath and lists): the machine has no numpy.

Conventions
-----------
- Time dependence exp(+jωt): a mass is +jωM, a compliance 1/(jωC).
- Volume velocity is positive into the air, and is the total over all ports
  (mirror images move in phase). Areas are totals too.
- Phasors scale with the sources: volts rms in gives rms out; peak = √2 × rms.
- ρ = 1.21 kg/m³, c = 343 m/s, as in the solver.

The two-port (from a row of `mid`)
    p_t = Z_tt U_t + Z_tm U_m          mean pressure on the throat
    p_m = Z_mt U_t + Z_mm U_m          mean pressure on the midrange surface
    p(θ) = H_t(θ) U_t + H_m(θ) U_m     pressure at `radius_m`

The throat (a Norton source: U_s behind the driver's own impedance Z_term)
    U_t = U_s − p_t / Z_term           rigid: 1/Z_term = 0;  "rhoc": Z_term = ρc/S_throat

One midrange driver (n_drivers identical ones, each feeding n_ports/n_drivers ports)
    V   = (Re + Rg + jωLe) i + Bl v_c
    Bl i = (Rms + jωMmd + 1/(jωCms) + Sd²/(jωC_b)) v_c + Sd p_c       C_b = Vb/(ρc²)
    U_c − U_ports = jωC_f p_c                                         C_f = Vfc/(ρc²)
    p_c − p_m = (jωM_d + R_d) U_one_port                              M_d = ρ(L + ΔL)/S_one

  "patch" rows: the midrange surface is the port opening, so the chamber and the
  duct above are added here. "real" rows: the duct and chamber are in the mesh and
  the midrange surface is the cone, so C_f = 0 and the duct is left out; the driver
  attaches straight to the surface. "none" rows hold the unported horn (throat only).

Driver data
-----------
Drivers come from the driver library of the speakers repository, through the
snapshot `data/drivers.lock.json` (see `probes/drivers.py`; this tool holds no
driver data of its own). `Driver.from_dict` reads a flat record:
    {
        "name": "Maker Model",            required, unique
        "placeholder": false,             true for made-up data
        "source": "data sheet URL or note",
        "re_ohm": 5.6, "le_mh": 0.3,      voice coil resistance, inductance
        "bl_tm": 5.5, "mms_g": 5.5,       force factor; moving mass as the data sheet gives it (air load included)
        "cms_mm_per_n": 0.45, "rms_kg_s": 0.6,
        "sd_cm2": 55, "xmax_mm": 3, "pe_w": 30,
        -- any of bl/mms/cms/rms may be left out if these are given instead:
        "fs_hz": 100, "qms": 5, "qes": 0.6, "vas_l": 2.3,
        -- optional, carried through untouched:
        "nominal_ohm": 8, "sens_db": 88, "frame_mm": 105, "depth_mm": 55, "closed_back": false
    }
`Driver.from_dict` also accepts the bare data-sheet names (Re, Le, Bl, Mms, Cms,
Rms, Sd, Xmax, Pe, Fs, Qms, Qes, Vas) in the units above.

Index
-----
    load_rows, load_twoports, TwoPort, resample          the solver's rows; a finer frequency grid for the network
    Driver, load_drivers, driver_records, MidBranch                      the driver and everything between amplifier and port
    solve -> Solution                                    the coupled system for a mid voltage and/or a throat source
    port_load, branch_impedance, branch_resonances       the impedances either side of the port, and where they resonate
    mid_response, sensitivity_db, usable_band            the midrange way
    max_spl, at_level                                    limits (Xmax, port velocity, Pe) and what a level asks for
    throat_change                                        what the passive midrange branch costs the compression driver
    delay_distance, way_delays, bulk_delay               delay of each way, as a distance
    harmonic_change, baffle_reference, piston_row        first-order driver harmonics against a flat-baffle mounting
    crossover, lr_lowpass, lr_highpass                   equalised ('target') and plain-filter crossovers, summed polars
    summarize                                            one flat dict of scalars per design, for scoring a search

What the model leaves out is listed in `LIMITS`.
"""

from __future__ import annotations

import cmath
import json
import math
import sys
from dataclasses import dataclass, field, replace

from . import drivers as _drivers

RHO = 1.21
C0 = 343.0
P_REF = 20e-6
MU = 1.85e-5  # air viscosity, Pa·s

LIMITS = [
    "The compression driver is not modelled: the throat is a volume-velocity source (flat volume velocity), so the "
    "high-pass way has the horn's shape and directivity but not the driver's own response, sensitivity or distortion.",
    "With the midrange driving, the throat is rigid unless a termination is given; a real compression driver sits "
    "between rigid and ρc/S, so the two bracket the throat-reflection notch.",
    "The chamber is a pure compliance and the duct a mass with boundary-layer loss: no standing waves in either "
    "(valid while both are short against a quarter wavelength), no turbulence or level-dependent loss, no leaks.",
    "Patch rows treat the port opening as moving uniformly, so the scattering of the compression driver's sound by "
    "the hole itself above about c/(4 × port size) is missing; real-geometry rows are needed for that.",
    "Voice coil inductance is a plain Le (no semi-inductance), the suspension is linear, the rear box is lossless.",
    "harmonic_change covers distortion made in the motor and suspension (a force growing as excursion^n). It leaves "
    "out the air's own distortion in a small chamber at high pressure and anything a turbulent port adds.",
    "Identical branches are assumed to move in phase (mirror symmetry); one driver feeding several ports shares one chamber.",
    "The equalised crossover assumes each way is minimum phase apart from a delay, so a magnitude EQ plus that delay "
    "restores the phase as well. Driver break-up, cone directivity inside the chamber and cabinet effects below the "
    "horn's range are not in the data.",
]


# --------------------------------------------------------------------------- small numeric helpers


def db(x: float) -> float:
    return 20.0 * math.log10(max(abs(x), 1e-300))


def spl_db(p: complex, radius: float = 1.0) -> float:
    """SPL of a pressure phasor (rms) measured at `radius`, referred to 1 m."""
    return db(abs(p) / P_REF) + db(radius)


def geomspace(lo: float, hi: float, n: int) -> list[float]:
    return [lo * (hi / lo) ** (i / (n - 1)) for i in range(n)] if n > 1 else [lo]


def band_indices(freqs, lo, hi):
    return [i for i, f in enumerate(freqs) if lo * (1 - 1e-9) <= f <= hi * (1 + 1e-9)]


def band_mean(freqs, y, lo, hi) -> float:
    idx = band_indices(freqs, lo, hi)
    return sum(y[i] for i in idx) / len(idx) if idx else float("nan")


def band_range(freqs, y, lo, hi) -> float:
    idx = band_indices(freqs, lo, hi)
    return max(y[i] for i in idx) - min(y[i] for i in idx) if idx else float("nan")


def interp_logf(freqs, y, f):
    """Linear in log frequency; None outside the grid."""
    if f < freqs[0] * (1 - 1e-9) or f > freqs[-1] * (1 + 1e-9):
        return None
    for i in range(1, len(freqs)):
        if f <= freqs[i] * (1 + 1e-12):
            t = math.log(f / freqs[i - 1]) / math.log(freqs[i] / freqs[i - 1])
            t = min(max(t, 0.0), 1.0)
            return y[i - 1] + t * (y[i] - y[i - 1])
    return y[-1]


def unwrap(phases):
    out, off = [], 0.0
    for i, p in enumerate(phases):
        if i:
            d = p - phases[i - 1]
            off -= 2 * math.pi * round(d / (2 * math.pi))
        out.append(p + off)
    return out


def bessel_j1(x: float) -> float:
    if abs(x) > 25.0:
        return math.sqrt(2.0 / (math.pi * abs(x))) * math.cos(abs(x) - 0.75 * math.pi) * (1 if x > 0 else -1)
    term = x / 2.0
    total = term
    q = -(x / 2.0) ** 2
    for m in range(1, 200):
        term *= q / (m * (m + 1))
        total += term
        if abs(term) < 1e-17 * max(1.0, abs(total)):
            break
    return total


def struve_h1(x: float) -> float:
    if abs(x) > 25.0:
        ax = abs(x)
        y1 = math.sqrt(2.0 / (math.pi * ax)) * math.sin(ax - 0.75 * math.pi)
        return y1 + (2.0 / math.pi) * (1.0 + 1.0 / (ax * ax))
    # Σ (−1)^m (x/2)^(2m+2) / (Γ(m+3/2) Γ(m+5/2))
    term = (x / 2.0) ** 2 / (math.gamma(1.5) * math.gamma(2.5))
    total = term
    q = -(x / 2.0) ** 2
    for m in range(1, 200):
        term *= q / ((m + 0.5) * (m + 1.5))
        total += term
        if abs(term) < 1e-17 * max(1.0, abs(total)):
            break
    return total


def beamwidth(levels_db, angles) -> float:
    """Full −6 dB width (deg) of a pattern given from the axis outwards; 180 if it never falls 6 dB."""
    ref = levels_db[0]
    for i in range(1, len(angles)):
        if levels_db[i] <= ref - 6.0:
            a, b = levels_db[i - 1] - ref, levels_db[i] - ref
            t = (-6.0 - a) / (b - a) if b != a else 0.0
            return 2.0 * (angles[i - 1] + t * (angles[i] - angles[i - 1]))
    return 180.0


# --------------------------------------------------------------------------- the two-port


class TwoPort:
    """A row of `acoustic-probes mid`, with the complex arrays parsed.

    h[drive][plane][i][a]  pressure at `radius` per unit volume velocity (drive "throat" | "mid", plane "h" | "v")
    z[a][b][i]             mean pressure on a per unit volume velocity of b
    """

    def __init__(self, row: dict):
        self.row = row
        self.id = row.get("id", "")
        self.geometry = row.get("geometry", "patch")
        self.freqs = [float(f) for f in row["freqs"]]
        self.angles = [float(a) for a in row["angles_deg"]]
        self.radius = float(row.get("radius_m", 2.0))
        self.n_ports = int(row.get("n_ports", 0) or 0)
        self.throat_area = float(row.get("throat_area_m2", 0.0) or 0.0)
        self.port_area = float(row.get("port_area_m2", 0.0) or 0.0)
        self.mid_area = float(row.get("mid_area_m2", 0.0) or 0.0)
        self.ports = row.get("ports")
        self.chamber = row.get("chamber")
        self.duct_volume = float(row.get("duct_volume_m3", 0.0) or 0.0)
        self.chamber_volume = float(row.get("chamber_volume_m3", 0.0) or 0.0)

        def cplx(v):
            return v if isinstance(v, complex) else complex(v[0], v[1])

        fld = row.get("field", {})
        self.h = {d: {pl: [[cplx(c) for c in fr] for fr in fld[d][pl]] for pl in ("h", "v")} for d in fld}
        zz = row.get("z", {})
        self.z = {a: {b: [cplx(c) for c in zz[a][b]] for b in zz[a]} for a in zz}
        self.has_mid = "mid" in self.h and "mid" in self.z and "mid" in self.z["mid"]
        self.has_throat = "throat" in self.h

    def zval(self, a: str, b: str, i: int) -> complex:
        try:
            return self.z[a][b][i]
        except (KeyError, IndexError):
            return 0j

    def hval(self, drive: str, plane: str, i: int) -> list:
        try:
            return self.h[drive][plane][i]
        except (KeyError, IndexError):
            return [0j] * len(self.angles)

    @property
    def port_area_one(self) -> float:
        return self.port_area / self.n_ports if self.n_ports else 0.0


def load_rows(path: str) -> list[dict]:
    """Raw rows of a `mid` output file (one JSON object per line)."""
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_twoports(path: str) -> dict[str, TwoPort]:
    """Rows of a `mid` output file by id (the last row of an id wins)."""
    return {r["id"]: TwoPort(r) for r in load_rows(path)}


def _hermite(xs, ys, x):
    """Piecewise cubic through (xs, ys) with three-point tangents; ys may be complex. Clamped at the ends."""
    n = len(xs)
    if n == 1 or x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    j = next(i for i in range(1, n) if x <= xs[i])
    x0, x1 = xs[j - 1], xs[j]

    def tangent(i):
        if i == 0:
            return (ys[1] - ys[0]) / (xs[1] - xs[0])
        if i == n - 1:
            return (ys[-1] - ys[-2]) / (xs[-1] - xs[-2])
        return (ys[i + 1] - ys[i - 1]) / (xs[i + 1] - xs[i - 1])

    h = x1 - x0
    t = (x - x0) / h
    m0, m1 = tangent(j - 1) * h, tangent(j) * h
    return (2 * t**3 - 3 * t**2 + 1) * ys[j - 1] + (t**3 - 2 * t**2 + t) * m0 + (-2 * t**3 + 3 * t**2) * ys[j] + (t**3 - t**2) * m1


def resample(tp: TwoPort, per_octave: float = 24.0, freqs=None) -> TwoPort:
    """The same two-port on a finer frequency grid, by cubic interpolation in log frequency.

    The horn's impedances and transfers are smooth between the solved frequencies, but the lumped resonances
    closed round them (chamber against duct, the throat notch) can be far sharper than a 30-point sweep. This
    lets the network be evaluated between the solved points. It cannot show a horn feature the solve missed.
    The field is interpolated with its travel time taken out (radius plus each drive's mean delay)."""
    old = tp.freqs
    if freqs is None:
        n = max(2, int(round(math.log2(old[-1] / old[0]) * per_octave)) + 1)
        freqs = geomspace(old[0], old[-1], n)
    freqs = [min(max(f, old[0]), old[-1]) for f in freqs]
    xs = [math.log(f) for f in old]
    row = {k: v for k, v in tp.row.items() if k not in ("field", "z", "power", "freqs")}
    row["freqs"] = list(freqs)
    row["z"] = {a: {b: [_hermite(xs, tp.z[a][b], math.log(f)) for f in freqs] for b in tp.z[a]} for a in tp.z}
    row["field"] = {}
    na = len(tp.angles)
    for drive in tp.h:
        axis = [fr[0] for fr in tp.h[drive]["h"]]
        if all(abs(p) == 0 for p in axis):
            dist = tp.radius
        else:
            d = delay_distance(axis, old, tp.radius)
            dist = tp.radius + sum(d) / len(d)
        row["field"][drive] = {}
        for plane in ("h", "v"):
            cols = []
            for a in range(na):
                flat = [tp.h[drive][plane][i][a] * cmath.exp(2j * math.pi * old[i] / C0 * dist) for i in range(len(old))]
                cols.append([_hermite(xs, flat, math.log(f)) * cmath.exp(-2j * math.pi * f / C0 * dist) for f in freqs])
            row["field"][drive][plane] = [[cols[a][i] for a in range(na)] for i in range(len(freqs))]
    return TwoPort(row)


# --------------------------------------------------------------------------- the driver


@dataclass
class Driver:
    """A moving-coil driver, SI units. `mms` is the data-sheet moving mass (air load of both faces included)."""

    name: str
    re: float  # Ω
    le: float  # H
    bl: float  # T·m
    mms: float  # kg
    cms: float  # m/N
    rms: float  # kg/s
    sd: float  # m²
    xmax: float = 0.0  # m, one way
    pe: float = 0.0  # W
    placeholder: bool = False
    source: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def fs(self) -> float:
        return 1.0 / (2 * math.pi * math.sqrt(self.mms * self.cms))

    @property
    def qms(self) -> float:
        return 2 * math.pi * self.fs * self.mms / self.rms

    @property
    def qes(self) -> float:
        return 2 * math.pi * self.fs * self.mms * self.re / (self.bl * self.bl)

    @property
    def qts(self) -> float:
        return self.qms * self.qes / (self.qms + self.qes)

    @property
    def vas(self) -> float:
        return RHO * C0 * C0 * self.sd * self.sd * self.cms

    @property
    def radius(self) -> float:
        return math.sqrt(self.sd / math.pi)

    @property
    def front_air_mass(self) -> float:
        """Air load of one face of the cone on an infinite baffle, 8ρa³/3 (kg)."""
        return 8.0 * RHO * self.radius**3 / 3.0

    @staticmethod
    def from_ts(name, fs, qms, qes, vas, sd, re, le=0.0, xmax=0.0, pe=0.0, **kw) -> "Driver":
        """From small-signal parameters: fs (Hz), vas (m³), sd (m²), re (Ω), le (H)."""
        cms = vas / (RHO * C0 * C0 * sd * sd)
        mms = 1.0 / ((2 * math.pi * fs) ** 2 * cms)
        rms = 2 * math.pi * fs * mms / qms
        bl = math.sqrt(2 * math.pi * fs * mms * re / qes)
        return Driver(name=name, re=re, le=le, bl=bl, mms=mms, cms=cms, rms=rms, sd=sd, xmax=xmax, pe=pe, **kw)

    @staticmethod
    def from_dict(d: dict) -> "Driver":
        """From a flat driver record (see the module doc for names and units)."""
        k = {key.lower(): v for key, v in d.items()}

        def get(*names):
            for n in names:
                if n in k and k[n] is not None:
                    return float(k[n])
            return None

        re = get("re_ohm", "re")
        sd = get("sd_cm2", "sd")
        if re is None or sd is None:
            raise ValueError(f"driver {d.get('name')!r}: re_ohm and sd_cm2 are required")
        sd *= 1e-4
        le = (get("le_mh", "le") or 0.0) * 1e-3
        bl, mms, cms, rms = get("bl_tm", "bl"), get("mms_g", "mms"), get("cms_mm_per_n", "cms_mm_n", "cms"), get("rms_kg_s", "rms")
        fs, qms, qes, vas = get("fs_hz", "fs"), get("qms"), get("qes"), get("vas_l", "vas")
        mms = mms * 1e-3 if mms is not None else None
        cms = cms * 1e-3 if cms is not None else None
        vas = vas * 1e-3 if vas is not None else None
        if cms is None and vas is not None:
            cms = vas / (RHO * C0 * C0 * sd * sd)
        if cms is None and mms is not None and fs is not None:
            cms = 1.0 / ((2 * math.pi * fs) ** 2 * mms)
        if mms is None and cms is not None and fs is not None:
            mms = 1.0 / ((2 * math.pi * fs) ** 2 * cms)
        if mms is None or cms is None:
            raise ValueError(f"driver {d.get('name')!r}: need mms and cms, or two of them from fs and vas")
        f0 = 1.0 / (2 * math.pi * math.sqrt(mms * cms))
        if rms is None:
            if qms is None:
                raise ValueError(f"driver {d.get('name')!r}: need rms_kg_s or qms")
            rms = 2 * math.pi * f0 * mms / qms
        if bl is None:
            if qes is None:
                raise ValueError(f"driver {d.get('name')!r}: need bl_tm or qes")
            bl = math.sqrt(2 * math.pi * f0 * mms * re / qes)
        known = {"name", "placeholder", "source", "re_ohm", "re", "le_mh", "le", "bl_tm", "bl", "mms_g", "mms", "cms_mm_per_n", "cms_mm_n", "cms", "rms_kg_s", "rms", "sd_cm2", "sd", "xmax_mm", "xmax", "pe_w", "pe", "fs_hz", "fs", "qms", "qes", "vas_l", "vas"}
        return Driver(
            name=str(d.get("name", "driver")),
            re=re,
            le=le,
            bl=bl,
            mms=mms,
            cms=cms,
            rms=rms,
            sd=sd,
            xmax=(get("xmax_mm", "xmax") or 0.0) * 1e-3,
            pe=get("pe_w", "pe") or 0.0,
            placeholder=bool(d.get("placeholder", False)),
            source=str(d.get("source", "")),
            extra={key: v for key, v in d.items() if key.lower() not in known},
        )


def load_drivers(path: str | None = None, scope: str | None = "waveopt") -> dict[str, Driver]:
    """Drivers by name, from the snapshot of the speakers driver library.

    By default the drivers a waveopt study lists (`scope=None`: every library entry the
    network can model). `path` reads a flat driver file instead, for a trial that is
    not in the library yet.
    """
    if path:
        with open(path) as fh:
            data = json.load(fh)
        return {d["name"]: Driver.from_dict(d) for d in (data["drivers"] if isinstance(data, dict) else data)}
    out = {}
    for d in _drivers.records(scope=scope):
        try:
            out[d["name"]] = Driver.from_dict(d)
        except ValueError:
            if scope is not None:
                raise
    return out


def driver_records(scope: str | None = "waveopt") -> dict[str, dict]:
    """The flat records behind `load_drivers`, by name: frame, depth and the other fields the network does not use."""
    return {d["name"]: d for d in _drivers.records(scope=scope)}


# --------------------------------------------------------------------------- the midrange branch


@dataclass
class MidBranch:
    """Everything between the amplifier and the midrange surface of the two-port.

    Volumes and lengths are per driver / per port, SI units.
    """

    driver: Driver
    n_drivers: int | None = None  # default: one per port
    vb: float = math.inf  # rear box volume per driver (m³); inf = no stiffness added
    vfc: float = 30e-6  # front chamber volume per driver (m³); ignored for "real" rows
    duct_len: float = 0.012  # duct length through the wall (m); ignored for "real" rows
    end_factor: float = 0.85  # chamber-side end correction, in equivalent port radii (flanged)
    confined: bool = True  # shrink that end correction for a port that is large against its share of the cone
    end_len: float | None = None  # chamber-side end correction in metres, overriding the two above
    loss_scale: float = 1.0  # multiplies the duct's boundary-layer loss
    r_extra: float = 0.0  # extra acoustic resistance in each duct (Pa·s/m³), e.g. a mesh
    rg: float = 0.0  # amplifier and cable resistance in series with each driver (Ω)
    front_air: str = "remove"  # "remove": take the front face's air load out of Mms; "keep": use Mms as given

    def drivers(self, tp: TwoPort) -> int:
        n = self.n_drivers or tp.n_ports or 1
        if tp.n_ports and tp.n_ports % n:
            raise ValueError(f"{tp.n_ports} ports cannot be shared evenly by {n} drivers")
        return n

    @property
    def mmd(self) -> float:
        """Moving mass used on the cone: Mms without the front face's air load, which the acoustic side now carries."""
        return self.driver.mms - (self.driver.front_air_mass if self.front_air == "remove" else 0.0)

    def end_correction(self, tp: TwoPort) -> float:
        """Chamber-side end correction of one duct (m)."""
        if self.end_len is not None:
            return self.end_len
        s_one = tp.port_area_one
        a = math.sqrt(s_one / math.pi)
        if not self.confined:
            return self.end_factor * a
        per_driver = tp.n_ports / self.drivers(tp)
        xi = min(1.0, math.sqrt(s_one * per_driver / self.driver.sd))
        # An orifice in a tube (Rschevkin's fit to Fok's function): the correction vanishes as the port fills the tube.
        return self.end_factor * a * max(0.0, 1.0 - 1.47 * xi + 0.47 * xi**3)

    def duct_impedance(self, tp: TwoPort, f: float) -> complex:
        """Acoustic impedance of one duct: mass with the chamber-side end correction, plus boundary-layer loss."""
        s_one = tp.port_area_one
        if s_one <= 0.0:
            return 0j
        w = 2 * math.pi * f
        a = math.sqrt(s_one / math.pi)
        mass = RHO * (self.duct_len + self.end_correction(tp)) / s_one
        perimeter = 2 * math.pi * a
        if tp.ports and tp.ports.get("length") and tp.ports.get("width"):
            ln, wd = tp.ports["length"] * 1e-3, tp.ports["width"] * 1e-3
            perimeter = 2 * (ln + wd) * math.sqrt(s_one / (ln * wd))
        rs = math.sqrt(w * RHO * MU / 2.0)  # wall shear per unit velocity
        wall = perimeter * self.duct_len / s_one**2 * rs
        ends = perimeter * 2 * a / s_one**2 * rs  # Ingard: both ends together add one diameter
        return 1j * w * mass + self.loss_scale * ((1 + 1j) * wall + ends) + self.r_extra

    def elements(self, tp: TwoPort, i: int, amp: str = "short") -> dict:
        """Lumped elements at frequency index i, already combined over the identical branches."""
        f = tp.freqs[i]
        w = 2 * math.pi * f
        d = self.driver
        n = self.drivers(tp)
        ze = d.re + self.rg + 1j * w * d.le
        zm = d.rms + 1j * w * self.mmd + 1.0 / (1j * w * d.cms)
        if math.isfinite(self.vb):
            zm += d.sd**2 / (1j * w * self.vb / (RHO * C0 * C0))
        if amp == "short":
            z_drv = (zm + d.bl**2 / ze) / d.sd**2
            pg_per_volt = d.bl / (ze * d.sd)
        elif amp == "open":
            z_drv = zm / d.sd**2
            pg_per_volt = 0j
        else:
            raise ValueError("amp is 'short' or 'open'")
        if tp.geometry == "real":
            c_f, z_duct = 0.0, 0j
        else:
            c_f = n * self.vfc / (RHO * C0 * C0)
            z_duct = self.duct_impedance(tp, f) / tp.n_ports if tp.n_ports else 0j
        return {"n": n, "ze": ze, "zm": zm, "z_drv": z_drv / n, "pg_per_volt": pg_per_volt, "c_f": c_f, "z_duct": z_duct, "w": w}


def termination_admittance(tp: TwoPort, termination) -> list[complex]:
    """1/Z_term per frequency. 'rigid' | 'rhoc' | a complex impedance | a list | a function of frequency."""
    if termination is None or termination == "rigid":
        return [0j] * len(tp.freqs)
    if termination == "rhoc":
        return [complex(tp.throat_area / (RHO * C0))] * len(tp.freqs)
    if callable(termination):
        return [1.0 / complex(termination(f)) for f in tp.freqs]
    if isinstance(termination, (list, tuple)):
        if len(termination) != len(tp.freqs):
            raise ValueError("termination list must have one impedance per frequency")
        return [1.0 / complex(z) for z in termination]
    return [1.0 / complex(termination)] * len(tp.freqs)


def port_load(tp: TwoPort, termination="rigid") -> list[complex]:
    """Impedance the horn presents to the midrange surface, with the throat terminated (Pa·s/m³, totals)."""
    y = termination_admittance(tp, termination)
    out = []
    for i in range(len(tp.freqs)):
        ztt, ztm, zmt, zmm = tp.zval("throat", "throat", i), tp.zval("throat", "mid", i), tp.zval("mid", "throat", i), tp.zval("mid", "mid", i)
        out.append(zmm - zmt * ztm * y[i] / (1 + ztt * y[i]))
    return out


def branch_impedance(tp: TwoPort, branch: MidBranch, amp: str = "short") -> list[complex]:
    """What the horn sees looking into the midrange surface with the amplifier at rest (Pa·s/m³, totals):
    the duct in series with the chamber and the driver in parallel (patch rows), or the driver alone (real
    rows). Where its imaginary part rises through zero the branch shorts the port."""
    out = []
    for i, f in enumerate(tp.freqs):
        e = branch.elements(tp, i, amp)
        w = e["w"]
        out.append(e["z_duct"] + 1.0 / (1j * w * e["c_f"] + 1.0 / e["z_drv"]))
    return out


def zero_crossings(freqs, values) -> list[float]:
    """Frequencies where a real series changes sign (log-interpolated)."""
    out = []
    for i in range(1, len(freqs)):
        a, b = values[i - 1], values[i]
        if a == 0 or (a < 0) != (b < 0):
            t = a / (a - b) if a != b else 0.0
            out.append(freqs[i - 1] * (freqs[i] / freqs[i - 1]) ** t)
    return out


def branch_resonances(tp: TwoPort, branch: MidBranch, termination="rigid", amp: str = "short") -> dict:
    """The frequencies that shape a mid-entry design, from the reactances on the row's grid:
    'branch_hz'  series resonances of the passive branch alone, where it shorts the port: the driver in its
                 box (well damped by the motor) and, above it, the duct's mass against the chamber and cone.
                 The notch in the throat's response sits near the upper one, usually a little below it; take
                 its frequency and depth from `throat_change`.
    'corner_hz'  the same with the horn's load on the port included: the upper one is the top of the
                 midrange's own band.
    Each is a list (empty if there is no crossing on the grid). Use `resample` first for a fine answer."""
    zb = branch_impedance(tp, branch, amp)
    load = port_load(tp, termination)
    # Only rising crossings are series resonances (the branch turning from stiff to massive).
    def rising(vals):
        return [f for f in zero_crossings(tp.freqs, vals) if (interp_logf(tp.freqs, vals, f * 1.02) or 0) > (interp_logf(tp.freqs, vals, f / 1.02) or 0)]
    return {"branch_hz": rising([z.imag for z in zb]), "corner_hz": rising([(a + b).imag for a, b in zip(zb, load)])}


def cone_area_ratio(tp: TwoPort, branch: MidBranch) -> float:
    """Real rows: the drivers' cone area over the cone area in the mesh (1 = the mesh matches the driver)."""
    return branch.drivers(tp) * branch.driver.sd / tp.mid_area if tp.mid_area else float("nan")


class Solution:
    """One solved operating point, lists over frequency (rms phasors if the sources were rms)."""

    def __init__(self, tp: TwoPort, branch: MidBranch | None):
        self.tp, self.branch = tp, branch
        self.freqs, self.angles, self.radius = tp.freqs, tp.angles, tp.radius
        self.p = {"h": [], "v": []}  # p[plane][i][angle]
        self.u_mid = []  # total volume velocity through the midrange surface (ports, or cones on real rows)
        self.u_cone = []  # total cone volume velocity
        self.u_port = []  # total volume velocity through the port openings (estimated on real rows)
        self.v_cone = []  # cone velocity (m/s)
        self.x_cone = []  # cone displacement (m)
        self.v_port = []  # mean particle velocity in a port (m/s)
        self.p_chamber = []  # pressure in the front chamber (on the cone)
        self.p_mid = []  # mean pressure on the midrange surface
        self.p_throat = []
        self.u_throat = []
        self.current = []  # per driver (A)
        self.z_in = []  # electrical impedance of one driver (Ω); None when no voltage is applied

    def axis(self) -> list[complex]:
        return [fr[0] for fr in self.p["h"]]

    def axis_db(self) -> list[float]:
        """On-axis SPL referred to 1 m."""
        return [spl_db(p, self.radius) for p in self.axis()]


def solve(tp: TwoPort, branch: MidBranch | None, v_mid: complex = 0.0, u_throat: complex = 0.0, termination="rigid", amp: str = "short") -> Solution:
    """Solve the coupled system at every frequency of the row.

    v_mid        voltage across each midrange driver (they are in parallel)
    u_throat     source volume velocity at the throat (behind `termination` if one is given)
    termination  what the compression driver presents at the throat: 'rigid', 'rhoc', an impedance, a list or f → Z
    amp          'short': the midrange amplifier is a voltage source (v_mid, possibly 0); 'open': its terminals are open
    branch=None  leaves the midrange surface at rest (the unported horn on a patch row).
    """
    sol = Solution(tp, branch)
    y_term = termination_admittance(tp, termination)
    na = len(tp.angles)
    for i, f in enumerate(tp.freqs):
        ztt, ztm, zmt, zmm = tp.zval("throat", "throat", i), tp.zval("throat", "mid", i), tp.zval("mid", "throat", i), tp.zval("mid", "mid", i)
        y = y_term[i]
        den = 1 + ztt * y
        z_load = zmm - zmt * ztm * y / den
        p_mo = zmt * u_throat / den  # pressure on the midrange surface held at rest
        w = 2 * math.pi * f
        if branch is None or not tp.has_mid:
            u_m, u_c, p_c, i_el, v_c, z_in = 0j, 0j, p_mo, 0j, 0j, None
            p_m = p_mo
        else:
            e = branch.elements(tp, i, amp)
            a_ = 1 + 1j * w * e["c_f"] * e["z_drv"]
            p_g = e["pg_per_volt"] * v_mid
            u_m = (p_g - a_ * p_mo) / (e["z_drv"] + a_ * (z_load + e["z_duct"]))
            p_m = p_mo + z_load * u_m
            p_c = p_m + e["z_duct"] * u_m
            u_c = u_m + 1j * w * e["c_f"] * p_c
            v_c = u_c / (e["n"] * branch.driver.sd)
            if amp == "short":
                i_el = (v_mid - branch.driver.bl * v_c) / e["ze"]
                z_in = v_mid / i_el if v_mid != 0 and i_el != 0 else None
            else:
                i_el, z_in = 0j, None
        p_t = (ztt * u_throat + ztm * u_m) / den
        u_t = u_throat - y * p_t
        if tp.geometry == "real" and tp.n_ports:
            # The cone's flow less what the chamber and half the duct take up in compression.
            c_cav = tp.n_ports * (tp.chamber_volume + 0.5 * tp.duct_volume) / (RHO * C0 * C0)
            u_p = u_c - 1j * w * c_cav * p_c
        else:
            u_p = u_m
        for plane in ("h", "v"):
            ht, hm = tp.hval("throat", plane, i), tp.hval("mid", plane, i)
            sol.p[plane].append([ht[a] * u_t + hm[a] * u_m for a in range(na)])
        sol.u_mid.append(u_m)
        sol.u_cone.append(u_c)
        sol.u_port.append(u_p)
        sol.v_cone.append(v_c)
        sol.x_cone.append(v_c / (1j * w))
        sol.v_port.append(u_p / tp.port_area if tp.port_area else 0j)
        sol.p_chamber.append(p_c)
        sol.p_mid.append(p_m)
        sol.p_throat.append(p_t)
        sol.u_throat.append(u_t)
        sol.current.append(i_el)
        sol.z_in.append(z_in)
    return sol


# --------------------------------------------------------------------------- derived quantities


def mid_response(tp: TwoPort, branch: MidBranch, volts: float = 2.83, termination="rigid") -> Solution:
    """The midrange driven with `volts` rms across each driver, the throat passive."""
    return solve(tp, branch, v_mid=volts, termination=termination)


def sensitivity_db(tp: TwoPort, branch: MidBranch, termination="rigid") -> list[float]:
    """On-axis SPL at 2.83 V rms across each driver, referred to 1 m, per frequency."""
    return mid_response(tp, branch, 2.83, termination).axis_db()


def usable_band(freqs, level_db, ref=(500.0, 1000.0), drop: float = 6.0) -> tuple[float, float]:
    """Where the response first falls `drop` dB under the reference band's mean, walking down and up from the
    band's loudest point (interpolated in log frequency). A side that never falls returns the end of the grid."""
    idx = band_indices(freqs, *ref)
    if not idx:
        return float("nan"), float("nan")
    mean = band_mean(freqs, level_db, *ref)
    limit = mean - drop
    lo, hi = freqs[0], freqs[-1]
    peak = max(idx, key=lambda i: level_db[i])  # walk outwards from the loudest point of the reference band
    for i in range(peak, len(freqs) - 1):
        if level_db[i] >= limit > level_db[i + 1]:
            t = (limit - level_db[i]) / (level_db[i + 1] - level_db[i])
            hi = freqs[i] * (freqs[i + 1] / freqs[i]) ** t
            break
    for i in range(peak, 0, -1):
        if level_db[i] >= limit > level_db[i - 1]:
            t = (limit - level_db[i]) / (level_db[i - 1] - level_db[i])
            lo = freqs[i] * (freqs[i - 1] / freqs[i]) ** t
            break
    return lo, hi


def max_spl(tp: TwoPort, branch: MidBranch, v_port_peak: float = 17.0, termination="rigid") -> dict:
    """The highest sine level (dB SPL at 1 m, on axis) each limit allows, per frequency.

    'xmax'   peak cone excursion = Xmax
    'port'   peak particle velocity in the port = v_port_peak (m/s)
    'power'  real electrical power into one driver = Pe
    'limit'  the lowest of the three; 'volts' the rms voltage at that limit.
    """
    sol = solve(tp, branch, v_mid=1.0, termination=termination)
    d = branch.driver
    out = {"freqs": tp.freqs, "xmax": [], "port": [], "power": [], "limit": [], "volts": [], "limited_by": []}
    for i in range(len(tp.freqs)):
        sens = spl_db(sol.axis()[i], tp.radius)  # at 1 V
        x_pk = math.sqrt(2) * abs(sol.x_cone[i])
        v_pk = math.sqrt(2) * abs(sol.v_port[i])
        g = (1.0 / sol.z_in[i]).real if sol.z_in[i] else 0.0
        volts = {
            "xmax": d.xmax / x_pk if d.xmax > 0 and x_pk > 0 else math.inf,
            "port": v_port_peak / v_pk if v_pk > 0 else math.inf,
            "power": math.sqrt(d.pe / g) if d.pe > 0 and g > 0 else math.inf,
        }
        for k, v in volts.items():
            out[k].append(sens + db(v) if math.isfinite(v) else math.inf)
        k_min = min(volts, key=volts.get)
        out["limit"].append(out[k_min][-1])
        out["volts"].append(volts[k_min])
        out["limited_by"].append(k_min)
    return out


def at_level(tp: TwoPort, branch: MidBranch, level_db: float = 100.0, termination="rigid") -> dict:
    """What a sine at `level_db` (SPL at 1 m, on axis) asks of the midrange, per frequency:
    rms volts, peak excursion (m), peak port velocity (m/s), real power per driver (W)."""
    sol = solve(tp, branch, v_mid=1.0, termination=termination)
    out = {"freqs": tp.freqs, "volts": [], "x_peak": [], "v_port_peak": [], "power": []}
    for i in range(len(tp.freqs)):
        v = 10 ** ((level_db - spl_db(sol.axis()[i], tp.radius)) / 20.0)
        out["volts"].append(v)
        out["x_peak"].append(math.sqrt(2) * abs(sol.x_cone[i]) * v)
        out["v_port_peak"].append(math.sqrt(2) * abs(sol.v_port[i]) * v)
        out["power"].append(v * v * (1.0 / sol.z_in[i]).real if sol.z_in[i] else 0.0)
    return out


def throat_change(tp: TwoPort, branch: MidBranch | None, baseline: TwoPort | None = None, window=(50.0, 35.0), amp: str = "short", termination="rigid") -> dict:
    """What the ports cost the compression driver: its response with the passive midrange branch in place,
    against the unported horn, in dB.

    On a patch row the unported horn is the row's own throat drive with the port at rest. On a real row give
    the unported `baseline` (a "none" row on the same frequency grid); without one the reference is the same
    mesh with rigid cones, which shows the cone's share only. `branch=None` on a real row with a baseline
    gives the effect of the holes and cavities alone (rigid cones).

    Returns per frequency: 'axis_db', and 'worst_db' = the largest deviation in either direction inside the
    coverage window (half-angles in degrees, H and V), plus 'phase_deg' on axis.
    """
    with_branch = solve(tp, branch, u_throat=1.0, amp=amp, termination=termination)
    if baseline is not None:
        if len(baseline.freqs) != len(tp.freqs) or any(abs(a - b) > 1e-6 * a for a, b in zip(baseline.freqs, tp.freqs)):
            raise ValueError("the baseline must be solved on the same frequencies")
        ref = solve(baseline, None, u_throat=1.0, termination=termination)
    else:
        ref = solve(tp, None, u_throat=1.0, termination=termination)
    out = {"freqs": tp.freqs, "axis_db": [], "worst_db": [], "phase_deg": []}
    for i in range(len(tp.freqs)):
        ratio0 = with_branch.p["h"][i][0] / ref.p["h"][i][0]
        out["axis_db"].append(db(abs(ratio0)))
        out["phase_deg"].append(math.degrees(cmath.phase(ratio0)))
        worst = 0.0
        for plane, half in (("h", window[0]), ("v", window[1])):
            for a, ang in enumerate(tp.angles):
                if ang <= half + 1e-9:
                    dev = db(abs(with_branch.p[plane][i][a] / ref.p[plane][i][a]))
                    if abs(dev) > abs(worst):
                        worst = dev
        out["worst_db"].append(worst)
    return out


def delay_distance(p_axis, freqs, radius: float) -> list[float]:
    """Delay of a response as a distance (m): how far behind the origin a point source would have to sit
    to arrive as late, −dφ/dk − radius, from central differences of the unwrapped phase. It includes the
    delay that comes with the response's own shape. Divide by c for seconds."""
    k = [2 * math.pi * f / C0 for f in freqs]
    # Take the known travel out before unwrapping: the grid is too coarse for the raw phase.
    ph = unwrap([cmath.phase(p * cmath.exp(1j * k[i] * radius)) for i, p in enumerate(p_axis)])
    out = []
    for i in range(len(freqs)):
        a, b = max(i - 1, 0), min(i + 1, len(freqs) - 1)
        out.append(-(ph[b] - ph[a]) / (k[b] - k[a]))
    return out


def way_delays(tp: TwoPort, branch: MidBranch, termination="rigid", amp: str = "short") -> dict:
    """Delay of each way on axis as a distance behind the origin (m), per frequency: 'mid' (driver, chamber
    and duct included), 'throat' (with the passive branch in place), and 'mid_acoustic' (the horn's own
    transfer from the midrange surface, no driver)."""
    mid = solve(tp, branch, v_mid=1.0, termination=termination)
    thr = solve(tp, branch, u_throat=1.0, amp=amp, termination=termination)
    return {
        "freqs": tp.freqs,
        "mid": delay_distance(mid.axis(), tp.freqs, tp.radius),
        "throat": delay_distance(thr.axis(), tp.freqs, tp.radius),
        "mid_acoustic": delay_distance([fr[0] for fr in tp.h["mid"]["h"]], tp.freqs, tp.radius),
    }


def bulk_delay(p_axis, freqs, radius: float, lo: float, hi: float) -> float:
    """Mean delay over a band, in seconds (delay_distance averaged, over c)."""
    d = delay_distance(p_axis, freqs, radius)
    return band_mean(freqs, d, lo, hi) / C0


def harmonic_change(tp: TwoPort, branch: MidBranch, ref_tp: TwoPort, ref_branch: MidBranch, n: int = 3, termination="rigid") -> dict:
    """First-order change of the driver's n-th harmonic against a reference mounting, at equal fundamental
    level (dB, negative is better).

    A harmonic made by the motor or suspension acts as a force on the cone that grows as excursion^n, and a
    force radiates as a voltage does. So with X = excursion per unit on-axis pressure and S = on-axis pressure
    per volt:  ΔHDn(f) = n·[X(f) − X_ref(f)] + [S(n f) − S_ref(n f)]  (all in dB).
    Use `piston_row` with the same driver for a flat-baffle reference. Returns fundamentals for which n·f is
    on the grid."""
    a = solve(tp, branch, v_mid=1.0, termination=termination)
    b = solve(ref_tp, ref_branch, v_mid=1.0)
    sa, sb = [db(abs(p)) for p in a.axis()], [db(abs(p)) for p in b.axis()]
    xa = [db(abs(x)) - s for x, s in zip(a.x_cone, sa)]
    xb = [db(abs(x)) - s for x, s in zip(b.x_cone, sb)]
    out = {"freqs": [], "delta_db": [], "excursion_db": []}
    for i, f in enumerate(tp.freqs):
        s_hi, s_hi_ref = interp_logf(tp.freqs, sa, n * f), interp_logf(ref_tp.freqs, sb, n * f)
        x_ref = interp_logf(ref_tp.freqs, xb, f)
        if s_hi is None or s_hi_ref is None or x_ref is None:
            continue
        dx = xa[i] - x_ref
        out["freqs"].append(f)
        out["excursion_db"].append(dx)
        out["delta_db"].append(n * dx + s_hi - s_hi_ref)
    return out


# --------------------------------------------------------------------------- crossover


def butterworth(n: int, s: complex) -> complex:
    """Butterworth polynomial of order n at normalised s."""
    b = 1 + 0j
    for k in range(1, n + 1):
        b *= s - cmath.exp(1j * math.pi * (2 * k + n - 1) / (2 * n))
    return b


def lr_lowpass(f: float, fc: float, order: int = 4) -> complex:
    """Linkwitz–Riley low-pass (order 2, 4, 6 or 8): a Butterworth of half the order, squared."""
    return 1.0 / butterworth(order // 2, 1j * f / fc) ** 2


def lr_highpass(f: float, fc: float, order: int = 4) -> complex:
    """Linkwitz–Riley high-pass, with the polarity that makes low-pass + high-pass sum flat."""
    n = order // 2
    s = 1j * f / fc
    return (-1) ** n * (s**n / butterworth(n, s)) ** 2


def crossover(
    tp: TwoPort,
    branch: MidBranch,
    fc: float,
    order: int = 4,
    mode: str = "target",
    level_db: float = 100.0,
    f_low: float | None = None,
    low_order: int = 4,
    max_boost_db: float = 9.0,
    window=(50.0, 35.0),
    termination="rigid",
    amp: str = "short",
    throat_tp: TwoPort | None = None,
    max_delay_ms: float = 0.6,
) -> dict:
    """Cross the midrange (low-pass) and the throat (high-pass) over at `fc` and sum them.

    mode='target': each way is equalised on axis to an acoustic Linkwitz–Riley target (the EQ's boost is
      capped at `max_boost_db` above its lowest gain inside that way's passband) and one way is delayed by
      the difference of their acoustic delays round fc.
    mode='plain': electrical Linkwitz–Riley filters at fc, one gain per way (passband means matched to the
      target level) and one delay (within ±max_delay_ms) and polarity, found by scanning for the flattest
      on-axis sum from fc/2 to 2 fc.
    f_low adds a Linkwitz–Riley high-pass of `low_order` to the midrange (where a woofer would take over).
    level_db is the level of the flat system target (SPL at 1 m); the midrange volts, excursion and port
      velocity are quoted for a sine at that level.
    throat_tp takes the throat way from another row on the same grid (a real-geometry row, say, while the
      midrange comes from a patch row); the branch is attached to it as a passive load.
    The throat way is a volume-velocity source: its EQ and gain say nothing about a real compression driver.

    Returns lists over frequency unless noted:
      sum_db / mid_db / throat_db      on-axis SPL at 1 m of the sum and of each filtered way
      sum_h_db / sum_v_db              the sum at every angle (dB SPL at 1 m), [frequency][angle]
      bw_sum / bw_mid / bw_throat      −6 dB beamwidth [H, V] (deg) of the sum and of each way alone
      sum_loss_db                      worst |m + t| / (|m| + |t|) inside the coverage window (0 dB: in phase)
      mid_volts, x_peak, v_port_peak   what the level asks of the midrange (V rms, m, m/s)
      mid_gain_db / throat_gain_db     the filter gains (dB re 1 V and re 1 m³/s)
    and scalars: fc_used, ripple_db (range of the on-axis sum from fc/2 to 2 fc), sum_loss_fc_db, delay_ms and
      delay_mm (positive: the throat way is delayed), polarity (of the throat way, beyond the Linkwitz–Riley
      convention), mid_boost_db / throat_boost_db (largest EQ gain above the lowest one in the passband;
      'target' mode), capped (frequencies where the cap bit), x_peak_max (m) and its frequency, v_port_peak_max.
    """
    freqs, na, r = tp.freqs, len(tp.angles), tp.radius
    nf = len(freqs)
    mid = solve(tp, branch, v_mid=1.0, termination=termination)
    ttp = throat_tp or tp
    if ttp is not tp and (len(ttp.freqs) != nf or len(ttp.angles) != na or any(abs(a - b) > 1e-6 * a for a, b in zip(ttp.freqs, freqs))):
        raise ValueError("throat_tp must share the row's frequencies and angles")
    thr = solve(ttp, branch, u_throat=1.0, amp=amp, termination=termination)
    m_axis, t_axis = mid.axis(), thr.axis()
    g = P_REF * 10 ** (level_db / 20.0) / r  # target pressure at the observation radius
    # The midrange target: low-pass at fc, and a plain (unflipped) high-pass at f_low where a woofer takes over.
    lp = [lr_lowpass(f, fc, order) * (lr_highpass(f, f_low, low_order) * (-1) ** (low_order // 2) if f_low else 1.0) for f in freqs]
    hp = [lr_highpass(f, fc, order) for f in freqs]
    lo_edge = f_low if f_low else freqs[0]
    mid_band = band_indices(freqs, lo_edge, fc)
    thr_band = band_indices(freqs, fc, freqs[-1])
    kr = [2 * math.pi * f / C0 * r for f in freqs]
    out = {"freqs": freqs, "mode": mode, "fc": fc, "order": order}

    if mode == "target":
        # Acoustic delays from the horn alone (the driver and chamber are lumped: no travel time in them).
        acoustic_m = [fr[0] for fr in tp.h["mid"]["h"]]
        acoustic_t = [fr[0] for fr in ttp.h["throat"]["h"]]
        tau_m = bulk_delay(acoustic_m, freqs, r, fc / 1.4, fc * 1.4)
        tau_t = bulk_delay(acoustic_t, freqs, r, fc / 1.4, fc * 1.4)
        tau_c = max(tau_m, tau_t)
        fm, ft, capped = [], [], []
        boosts = {}
        for name, axis, tau, tgt, band, store in (("mid", m_axis, tau_m, lp, mid_band, fm), ("throat", t_axis, tau_t, hp, thr_band, ft)):
            eq = []
            for i, f in enumerate(freqs):
                w = 2 * math.pi * f
                a_ = axis[i] * cmath.exp(1j * kr[i]) * cmath.exp(1j * w * tau)  # travel and bulk delay removed
                eq.append(g * tgt[i] / a_ if abs(a_) > 0 else 0j)
            # The cap is on the EQ proper: the filter's gain with the target's own roll-off taken out.
            flat = [abs(eq[i]) / max(abs(tgt[i]), 1e-12) for i in range(nf)]
            floor = min(flat[i] for i in band) if band else min(flat)
            cap = floor * 10 ** (max_boost_db / 20.0)
            boosts[name] = max(db(flat[i] / floor) for i in band) if band else 0.0
            for i, f in enumerate(freqs):
                w = 2 * math.pi * f
                e = eq[i]
                if flat[i] > cap:
                    e *= cap / flat[i]
                    if abs(tgt[i]) > 0.1:
                        capped.append((name, f))
                store.append(e * cmath.exp(-1j * w * (tau_c - tau)))
        out.update({"delay_ms": (tau_m - tau_t) * 1e3, "delay_mm": (tau_m - tau_t) * C0 * 1e3, "polarity": 1, "mid_boost_db": min(boosts["mid"], max_boost_db), "throat_boost_db": min(boosts["throat"], max_boost_db), "mid_boost_wanted_db": boosts["mid"], "throat_boost_wanted_db": boosts["throat"], "capped": capped})
    elif mode == "plain":
        lvl_m = [db(abs(p)) for p in m_axis]
        lvl_t = [db(abs(p)) for p in t_axis]
        g_m = g / 10 ** (band_mean(freqs, lvl_m, max(lo_edge, fc / 2.5), fc / 1.25) / 20.0)
        g_t = g / 10 ** (band_mean(freqs, lvl_t, fc * 1.25, fc * 2.5) / 20.0)
        scan = band_indices(freqs, fc / 2.0, fc * 2.0)
        best = None
        for pol in (1, -1):
            steps = int(round(max_delay_ms * 1e-3 / 5e-6))
            for step in range(-steps, steps + 1):
                tau = step * 5e-6
                err = 0.0
                for i in scan:
                    w = 2 * math.pi * freqs[i]
                    s = g_m * lp[i] * m_axis[i] * cmath.exp(-1j * w * max(-tau, 0.0)) + pol * g_t * hp[i] * t_axis[i] * cmath.exp(-1j * w * max(tau, 0.0))
                    err += db(abs(s) / g) ** 2
                score = math.sqrt(err / max(len(scan), 1)) + 0.5 * abs(tau) * 1e3  # prefer the shorter of near-equal delays
                if best is None or score < best[0]:
                    best = (score, pol, tau)
        _, pol, tau = best
        fm = [g_m * lp[i] * cmath.exp(-1j * 2 * math.pi * f * max(-tau, 0.0)) for i, f in enumerate(freqs)]
        ft = [pol * g_t * hp[i] * cmath.exp(-1j * 2 * math.pi * f * max(tau, 0.0)) for i, f in enumerate(freqs)]
        out.update({"delay_ms": tau * 1e3, "delay_mm": tau * C0 * 1e3, "polarity": pol, "mid_boost_db": 0.0, "throat_boost_db": 0.0, "capped": []})
    else:
        raise ValueError("mode is 'target' or 'plain'")

    keys = ("sum_db", "mid_db", "throat_db", "sum_h_db", "sum_v_db", "bw_sum", "bw_mid", "bw_throat", "sum_loss_db", "mid_volts", "x_peak", "v_port_peak", "mid_gain_db", "throat_gain_db")
    for k in keys:
        out[k] = []
    for i in range(nf):
        planes = {}
        worst = 0.0
        bw = {"sum": [], "mid": [], "throat": []}
        for plane, half in (("h", window[0]), ("v", window[1])):
            m = [mid.p[plane][i][a] * fm[i] for a in range(na)]
            t = [thr.p[plane][i][a] * ft[i] for a in range(na)]
            s = [m[a] + t[a] for a in range(na)]
            planes[plane] = [spl_db(x, r) for x in s]
            for a, ang in enumerate(tp.angles):
                if ang <= half + 1e-9:
                    worst = min(worst, db(abs(s[a]) / max(abs(m[a]) + abs(t[a]), 1e-300)))
            bw["sum"].append(beamwidth(planes[plane], tp.angles))
            bw["mid"].append(beamwidth([db(abs(x)) for x in m], tp.angles))
            bw["throat"].append(beamwidth([db(abs(x)) for x in t], tp.angles))
        out["sum_db"].append(planes["h"][0])
        out["mid_db"].append(spl_db(m_axis[i] * fm[i], r))
        out["throat_db"].append(spl_db(t_axis[i] * ft[i], r))
        out["sum_h_db"].append(planes["h"])
        out["sum_v_db"].append(planes["v"])
        out["bw_sum"].append(bw["sum"])
        out["bw_mid"].append(bw["mid"])
        out["bw_throat"].append(bw["throat"])
        out["sum_loss_db"].append(worst)
        volts = abs(fm[i])
        out["mid_volts"].append(volts)
        out["x_peak"].append(math.sqrt(2) * abs(mid.x_cone[i]) * volts)
        out["v_port_peak"].append(math.sqrt(2) * abs(mid.v_port[i]) * volts)
        out["mid_gain_db"].append(db(abs(fm[i])))
        out["throat_gain_db"].append(db(abs(ft[i])))
    i_fc = min(range(nf), key=lambda i: abs(math.log(freqs[i] / fc)))
    out["fc_used"] = freqs[i_fc]
    out["ripple_db"] = band_range(freqs, out["sum_db"], fc / 2.0, fc * 2.0)
    out["sum_loss_fc_db"] = out["sum_loss_db"][i_fc]
    i_x = max(range(nf), key=lambda i: out["x_peak"][i])
    out["x_peak_max"], out["x_peak_max_hz"] = out["x_peak"][i_x], freqs[i_x]
    i_v = max(range(nf), key=lambda i: out["v_port_peak"][i])
    out["v_port_peak_max"], out["v_port_peak_max_hz"] = out["v_port_peak"][i_v], freqs[i_v]
    out["volts_max"] = max(out["mid_volts"])
    return out


def summarize(tp: TwoPort, branch: MidBranch, fc: float = 1250.0, level_db: float = 100.0, f_low: float | None = 300.0, termination="rigid", window=(50.0, 35.0), band=(500.0, 1000.0), v_port_peak: float = 17.0) -> dict:
    """One flat dict of scalars for a design: sensitivity, band, limits, what the ports cost the throat, and
    an equalised crossover at `fc`. For scoring a search; every number is also available from the functions above."""
    freqs = tp.freqs
    sens = sensitivity_db(tp, branch, termination)
    lo, hi = usable_band(freqs, sens, band)
    lim = max_spl(tp, branch, v_port_peak, termination)
    tc = throat_change(tp, branch, window=window)
    xo = crossover(tp, branch, fc, mode="target", level_db=level_db, f_low=f_low, termination=termination, window=window)
    above = band_indices(freqs, fc / 1.2, freqs[-1])
    i_fc = min(range(len(freqs)), key=lambda i: abs(math.log(freqs[i] / fc)))
    pass_lo = max(f_low or freqs[0], freqs[0])
    return {
        "id": tp.id,
        "driver": branch.driver.name,
        "n_drivers": branch.drivers(tp),
        "sens_db": band_mean(freqs, sens, *band),
        "sens_range_db": band_range(freqs, sens, pass_lo, fc),
        "band_lo_hz": lo,
        "band_hi_hz": hi,
        "max_spl_db": min(lim["limit"][i] for i in band_indices(freqs, pass_lo, fc)),
        "max_spl_limit": lim["limited_by"][min(band_indices(freqs, pass_lo, fc), key=lambda i: lim["limit"][i])],
        "throat_axis_max_db": max((abs(tc["axis_db"][i]) for i in above), default=0.0),
        "throat_worst_max_db": max((abs(tc["worst_db"][i]) for i in above), default=0.0),
        "fc_hz": xo["fc_used"],
        "xo_ripple_db": xo["ripple_db"],
        "xo_sum_loss_db": xo["sum_loss_fc_db"],
        "xo_delay_mm": xo["delay_mm"],
        "xo_mid_boost_db": xo["mid_boost_wanted_db"],
        "xo_x_peak_mm": xo["x_peak_max"] * 1e3,
        "xo_v_port_peak": xo["v_port_peak_max"],
        "xo_volts_max": xo["volts_max"],
        "bw_mid_fc": xo["bw_mid"][i_fc],
        "bw_throat_fc": xo["bw_throat"][i_fc],
        "bw_sum_fc": xo["bw_sum"][i_fc],
    }


# --------------------------------------------------------------------------- analytic two-ports


def piston_row(sd: float, freqs, angles=None, radius: float = 2.0, n: int = 1, id: str = "baffle") -> dict:
    """`n` circular pistons of area `sd` each in an infinite baffle, as a patch row: the flat-baffle reference.

    The field is the textbook piston (p = jωρU e^{−jkr}/(2πr) × 2J1(ka sinθ)/(ka sinθ)) and z.mid.mid the
    textbook radiation impedance. The pistons are taken as far apart for their loading (no mutual impedance)
    and coincident for the far field, so n only scales the totals. The throat entries are zero."""
    angles = list(angles) if angles is not None else [5.0 * i for i in range(19)]
    a = math.sqrt(sd / math.pi)
    field_mid, zmm = [], []
    for f in freqs:
        w = 2 * math.pi * f
        k = w / C0
        base = 1j * w * RHO * cmath.exp(-1j * k * radius) / (2 * math.pi * radius)
        row = []
        for ang in angles:
            x = k * a * math.sin(math.radians(ang))
            d = 2 * bessel_j1(x) / x if abs(x) > 1e-9 else 1.0
            row.append(base * d)
        field_mid.append(row)
        x2 = 2 * k * a
        r1 = 1 - 2 * bessel_j1(x2) / x2
        x1 = 2 * struve_h1(x2) / x2
        zmm.append(RHO * C0 / sd * complex(r1, x1) / n)
    zero = [0j] * len(freqs)
    zero_field = [[0j] * len(angles) for _ in freqs]
    return {
        "id": id,
        "origin": "analytic",
        "geometry": "patch",
        "ports": None,
        "chamber": None,
        "n_ports": n,
        "throat_area_m2": 1e-4,
        "port_area_m2": sd * n,
        "mid_area_m2": sd * n,
        "freqs": list(freqs),
        "angles_deg": angles,
        "radius_m": radius,
        "field": {"mid": {"h": field_mid, "v": field_mid}, "throat": {"h": zero_field, "v": zero_field}},
        "z": {"mid": {"mid": zmm, "throat": zero}, "throat": {"mid": zero, "throat": zero}},
    }


def tube_row(area: float, length: float, freqs, id: str = "tube") -> dict:
    """A lossless tube with the throat at one end and the midrange surface at the other, as a patch row.
    Z_tt = Z_mm = −j Z0 cot kL, Z_tm = Z_mt = −j Z0 / sin kL, Z0 = ρc/S. No field (zeros)."""
    z0 = RHO * C0 / area
    zs, zx = [], []
    for f in freqs:
        kl = 2 * math.pi * f / C0 * length
        zs.append(-1j * z0 / math.tan(kl))
        zx.append(-1j * z0 / math.sin(kl))
    zero_field = [[0j] for _ in freqs]
    return {
        "id": id,
        "origin": "analytic",
        "geometry": "patch",
        "ports": None,
        "chamber": None,
        "n_ports": 1,
        "throat_area_m2": area,
        "port_area_m2": area,
        "mid_area_m2": area,
        "freqs": list(freqs),
        "angles_deg": [0.0],
        "radius_m": 2.0,
        "field": {"mid": {"h": zero_field, "v": zero_field}, "throat": {"h": zero_field, "v": zero_field}},
        "z": {"mid": {"mid": zs, "throat": zx}, "throat": {"mid": zx, "throat": zs}},
    }


def baffle_reference(branch: MidBranch, freqs, n: int = 1, angles=None, radius: float = 2.0) -> tuple[TwoPort, MidBranch]:
    """The same driver and rear box flush in an infinite baffle (no chamber, no duct): what a horn's gain,
    excursion and harmonics are measured against."""
    tp = TwoPort(piston_row(branch.driver.sd, freqs, angles, radius, n))
    return tp, replace(branch, n_drivers=n, vfc=0.0, duct_len=0.0, end_len=0.0, loss_scale=0.0, r_extra=0.0)


# --------------------------------------------------------------------------- demo


def _demo(path: str, row_id: str = "ref-V29") -> None:
    tps = load_twoports(path)
    tp = tps.get(row_id) or next(iter(tps.values()))
    fine = resample(tp, per_octave=48.0)  # the network between the solved frequencies
    drv = load_drivers()
    d = next(iter(drv.values()))
    br = MidBranch(driver=d, vb=0.6e-3, vfc=40e-6, duct_len=0.012)
    n = br.drivers(tp)
    f = tp.freqs
    print(f"row {tp.id}: {tp.geometry}, {tp.n_ports} ports, {tp.port_area * 1e4:.1f} cm² together, {tp.ports}")
    print(f"driver {d.name}{' (placeholder)' if d.placeholder else ''}: fs {d.fs:.0f} Hz, Qts {d.qts:.2f}, Vas {d.vas * 1e3:.2f} L, Sd {d.sd * 1e4:.0f} cm², Mmd used {br.mmd * 1e3:.2f} g")
    print(f"branch: {n} drivers in parallel, rear box {br.vb * 1e3:.2f} L each, front chamber {br.vfc * 1e6:.0f} cm³, duct {br.duct_len * 1e3:.0f} mm + {br.end_correction(tp) * 1e3:.1f} mm end correction, compression ratio {d.sd * n / tp.port_area:.1f}")

    sol = mid_response(tp, br, 2.83)
    sens = sol.axis_db()
    sens_m = sensitivity_db(tp, br, "rhoc")
    need = at_level(tp, br, 100.0)
    lim = max_spl(tp, br)
    tc = throat_change(tp, br)
    ref_tp, ref_br = baffle_reference(br, f, n=n, angles=tp.angles, radius=tp.radius)
    base = sensitivity_db(ref_tp, ref_br)
    print("\n   Hz   sens  (ρc throat)  flat baffle  |Zin|   x pk @100dB  port v pk @100dB  max SPL (limit)   throat change axis / worst")
    for i in range(len(f)):
        print(
            f"{f[i]:6.0f} {sens[i]:6.1f}   {sens_m[i]:6.1f}      {base[i]:6.1f}   {abs(sol.z_in[i]):5.1f}   {need['x_peak'][i] * 1e3:7.3f} mm   {need['v_port_peak'][i]:8.2f} m/s      {lim['limit'][i]:6.1f} ({lim['limited_by'][i]:<5})   {tc['axis_db'][i]:+6.2f} / {tc['worst_db'][i]:+6.2f} dB"
        )
    res = branch_resonances(fine, br)
    print(f"\nseries resonances with the horn's load (the upper is the midrange's corner): {', '.join('%.0f' % x for x in res['corner_hz']) or 'none'} Hz; of the passive branch alone: {', '.join('%.0f' % x for x in res['branch_hz']) or 'none'} Hz")
    tcf = throat_change(fine, br)
    i_n = min(range(len(fine.freqs)), key=lambda j: tcf["axis_db"][j])
    print(f"deepest throat change on a 48-per-octave grid: {tcf['axis_db'][i_n]:+.1f} dB at {fine.freqs[i_n]:.0f} Hz")
    lo, hi = usable_band(f, sens)
    print(f"\nsensitivity 500–1000 Hz: {band_mean(f, sens, 500, 1000):.1f} dB at 2.83 V and 1 m (flat baffle, same {n} drivers: {band_mean(f, base, 500, 1000):.1f} dB)")
    print(f"usable band (−6 dB re 500–1000 Hz): {lo:.0f}–{hi:.0f} Hz rigid throat; {'%.0f–%.0f' % usable_band(f, sens_m)} Hz with a ρc throat")
    for n_h in (2, 3):
        h = harmonic_change(tp, br, ref_tp, ref_br, n_h)
        print(f"harmonic {n_h} against the flat baffle, fundamentals 500–1250 Hz: {band_mean(h['freqs'], h['delta_db'], 500, 1250):+.1f} dB (excursion {band_mean(h['freqs'], h['excursion_db'], 500, 1250):+.1f} dB)")
    for mode in ("target", "plain"):
        xo = crossover(fine, br, 1250.0, mode=mode, level_db=100.0, f_low=300.0)
        i = min(range(len(fine.freqs)), key=lambda j: abs(math.log(fine.freqs[j] / 1250.0)))
        print(
            f"crossover LR4 at 1250 Hz ({mode}): on-axis ripple fc/2–2fc {xo['ripple_db']:.2f} dB, delay {xo['delay_ms']:+.3f} ms ({xo['delay_mm']:+.1f} mm, + = throat delayed), polarity {xo['polarity']:+d}, "
            f"mid EQ boost {xo['mid_boost_db']:.1f} dB, sum loss in window at {xo['fc_used']:.0f} Hz {xo['sum_loss_fc_db']:.2f} dB, "
            f"beamwidth H×V at fc: mid {xo['bw_mid'][i][0]:.0f}×{xo['bw_mid'][i][1]:.0f}, throat {xo['bw_throat'][i][0]:.0f}×{xo['bw_throat'][i][1]:.0f}, sum {xo['bw_sum'][i][0]:.0f}×{xo['bw_sum'][i][1]:.0f} deg; "
            f"at 100 dB: {xo['volts_max']:.1f} V max, x peak {xo['x_peak_max'] * 1e3:.2f} mm at {xo['x_peak_max_hz']:.0f} Hz, port {xo['v_port_peak_max']:.1f} m/s at {xo['v_port_peak_max_hz']:.0f} Hz"
        )
    s = summarize(fine, br)
    print("\nsummarize() on the 48-per-octave grid:", json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()}))


if __name__ == "__main__":
    _demo(sys.argv[1] if len(sys.argv) > 1 else "runs/probes/mid/dev/sample.jsonl", sys.argv[2] if len(sys.argv) > 2 else "ref-V29")
