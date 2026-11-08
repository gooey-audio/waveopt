"""Enclosure scores: `flat` (a target curve with weights) and `preference`
(Olive 2004 terms, a "preference proxy").

Both scorers read one `Context`: the on-axis complex pressure `P(f)` and the
lumped excursion, port velocity and power, plus optional H/V orbits (BEM),
a nonlinearity result (`lem.nonlinear`) and a structural metric. They work
on the lumped model alone, which is what a search screen has, and on a BEM
run. Every term is a formula with a ramp (`metrics._ramp`: 1 at `good`, 0 at
`bad`) and either a citation or an explicit "convention" label. Terms with
no input are left out and the weights of the others are renormalised to 100.
The formulas and thresholds are listed in docs/enclosure.md ("Scores") and
in docs/enclosure-search-plan.md (M4).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import metrics
from .enclosure_metrics import _crossing_below
from .metrics import _ramp

P_REF = 20e-6
C = 343.0  # horn-lem's speed of sound: P carries e^{−jωd/C}
SCORERS = ("flat", "preference")
SMOOTHINGS = ("1/3", "1/6", "1/12", "1/20", "erb")
TARGET_KINDS = ("flat", "tilt", "table")
# Default −6 and −10 dB points relative to the −3 dB point: those of a
# 4th-order Butterworth highpass, |H|² = x⁸/(1 + x⁸).
B4_F6 = 3.0 ** (-1 / 8)
B4_F10 = 9.0 ** (-1 / 8)
DENSE_PER_OCT = 48
# Group delay audibility (Blauert & Laws 1978), ms at 500 Hz–8 kHz.
GD_BL_F = (500.0, 1000.0, 2000.0, 4000.0, 8000.0)
GD_BL_MS = (3.2, 2.0, 1.0, 1.5, 2.0)
PIR_TILT_DB_OCT = -0.5
PREF_BAND = (20.0, 3000.0)
DEFAULT_BAND = (20.0, 3000.0)  # Target.band_hz when none is given
NBD_FROM_HZ = 100.0
LFX_REF_HZ = 300.0
STROUHAL_CHUFF = 0.3  # port chuffing risk below this (horn-lem::nonlinear)

FLAT_WEIGHTS = {"target_error": 30, "extension": 15, "ripple": 15, "time_domain": 15, "headroom": 15, "distortion": 10, "structure": 10}
PREF_WEIGHTS = {"nbd_on": 20, "nbd_pir": 15, "sm": 10, "lfx": 15, "tilt": 10, "time_domain": 10, "headroom": 10, "distortion": 10}
LABELS = {
    "target_error": "Target error",
    "extension": "Bass extension",
    "ripple": "Ripple",
    "time_domain": "Time domain",
    "headroom": "Headroom",
    "distortion": "Distortion",
    "structure": "Panels",
    "nbd_on": "NBD on axis",
    "nbd_pir": "NBD in room",
    "sm": "Smoothness (PIR)",
    "lfx": "LF extension",
    "tilt": "PIR tilt",
}


# ------------------------------------------------------------------ target
def _num(d: dict, key: str, default, *, positive: bool = False, allow_none: bool = True):
    v = d.get(key, default)
    if v is None:
        if allow_none:
            return None
        raise ValueError(f"target.{key} is required")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"target.{key} must be a finite number")
    if positive and v <= 0:
        raise ValueError(f"target.{key} must be positive")
    return float(v)


def _pairs(v, key: str, width: int) -> list[tuple[float, ...]]:
    if not isinstance(v, (list, tuple)):
        raise ValueError(f"target.{key} must be a list of [{', '.join(['…'] * width)}] rows")
    out = []
    for row in v:
        if not isinstance(row, (list, tuple)) or len(row) != width:
            raise ValueError(f"target.{key} rows must have {width} numbers")
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in row):
            raise ValueError(f"target.{key} rows must be finite numbers")
        out.append(tuple(float(x) for x in row))
    return out


@dataclass
class Target:
    """What the response should look like.

    `kind`: `flat`, `tilt` (`tilt_db_oct` dB/oct about 1 kHz) or `table`
    (`points` = [[f, dB], …], interpolated in log f, held at the ends).
    `band_hz`: the scoring band. `weights`: [[f_lo, f_hi, w], …] multiply
    the residual weight (1 elsewhere). `smoothing` is used for the residual.
    `f3_hz`/`f6_hz`/`f10_hz`: extension targets (f6, f10 default to the
    B4 ratios of f3). `max_spl_db`: the wanted passband max SPL (half
    space for the lumped model, as `max_spl`). `highpass_hz`: a protective
    2nd-order Butterworth highpass in the drive, applied to P, excursion,
    port velocity and power before scoring."""

    kind: str = "flat"
    tilt_db_oct: float = 0.0
    points: list[tuple[float, float]] = field(default_factory=list)
    band_hz: tuple[float, float] = DEFAULT_BAND
    weights: list[tuple[float, float, float]] = field(default_factory=list)
    smoothing: str = "1/6"
    f3_hz: float = 40.0
    f6_hz: float | None = None
    f10_hz: float | None = None
    max_spl_db: float | None = None
    highpass_hz: float | None = None

    FIELDS = ("kind", "tilt_db_oct", "points", "band_hz", "weights", "smoothing", "f3_hz", "f6_hz", "f10_hz", "max_spl_db", "highpass_hz")

    @classmethod
    def from_dict(cls, d: dict | None) -> "Target":
        """Validated target from user JSON (ValueError with a message)."""
        if d is None:
            return cls()
        if isinstance(d, Target):
            return d
        if not isinstance(d, dict):
            raise ValueError("target must be an object")
        unknown = sorted(set(d) - set(cls.FIELDS))
        if unknown:
            raise ValueError(f"unknown target field(s): {', '.join(unknown)}")
        kind = d.get("kind", "flat")
        if kind not in TARGET_KINDS:
            raise ValueError(f"target.kind must be one of {', '.join(TARGET_KINDS)}")
        smoothing = d.get("smoothing", "1/6")
        if smoothing not in SMOOTHINGS:
            raise ValueError(f"target.smoothing must be one of {', '.join(SMOOTHINGS)}")
        band = _pairs([d.get("band_hz", DEFAULT_BAND)], "band_hz", 2)[0]
        if not 0 < band[0] < band[1]:
            raise ValueError("target.band_hz must be [lo, hi] with 0 < lo < hi")
        points = [(f, y) for f, y in _pairs(d.get("points", []), "points", 2)]
        if kind == "table":
            if len(points) < 2:
                raise ValueError("a table target needs at least two points")
            fs = [p[0] for p in points]
            if fs[0] <= 0 or any(b <= a for a, b in zip(fs, fs[1:])):
                raise ValueError("target.points frequencies must be positive and increasing")
        weights = _pairs(d.get("weights", []), "weights", 3)
        for lo, hi, w in weights:
            if not (0 < lo < hi) or w < 0:
                raise ValueError("target.weights rows are [f_lo, f_hi, w] with 0 < f_lo < f_hi and w ≥ 0")
        return cls(
            kind=kind,
            tilt_db_oct=_num(d, "tilt_db_oct", 0.0, allow_none=False),
            points=points,
            band_hz=band,
            weights=weights,
            smoothing=smoothing,
            f3_hz=_num(d, "f3_hz", 40.0, positive=True, allow_none=False),
            f6_hz=_num(d, "f6_hz", None, positive=True),
            f10_hz=_num(d, "f10_hz", None, positive=True),
            max_spl_db=_num(d, "max_spl_db", None),
            highpass_hz=_num(d, "highpass_hz", None, positive=True),
        )

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "tilt_db_oct": self.tilt_db_oct,
            "points": [list(p) for p in self.points],
            "band_hz": list(self.band_hz),
            "weights": [list(w) for w in self.weights],
            "smoothing": self.smoothing,
            "f3_hz": self.f3_hz,
            "f6_hz": self.f6_hz,
            "f10_hz": self.f10_hz,
            "max_spl_db": self.max_spl_db,
            "highpass_hz": self.highpass_hz,
        }

    @property
    def t6(self) -> float:
        return self.f6_hz if self.f6_hz is not None else B4_F6 * self.f3_hz

    @property
    def t10(self) -> float:
        return self.f10_hz if self.f10_hz is not None else B4_F10 * self.f3_hz

    def curve(self, f: np.ndarray) -> np.ndarray:
        """Target shape (dB, before the level fit)."""
        f = np.asarray(f, float)
        if self.kind == "tilt":
            return self.tilt_db_oct * np.log2(f / 1000.0)
        if self.kind == "table":
            pf = np.array([p[0] for p in self.points])
            py = np.array([p[1] for p in self.points])
            return np.interp(np.log(f), np.log(pf), py)
        return np.zeros_like(f)

    def weight(self, f: np.ndarray) -> np.ndarray:
        w = np.ones_like(np.asarray(f, float))
        for lo, hi, k in self.weights:
            w = np.where((f >= lo) & (f <= hi), w * k, w)
        return w

    @property
    def on_axis_tilt(self) -> float:
        return self.tilt_db_oct if self.kind == "tilt" else 0.0


# ------------------------------------------------------------- primitives
def smoothing_width_oct(f: np.ndarray, kind: str) -> np.ndarray:
    """FWHM (octaves) of the smoothing kernel at each frequency."""
    f = np.asarray(f, float)
    if kind == "erb":
        erb = 24.7 * (4.37 * f / 1000.0 + 1.0)  # Glasberg & Moore 1990
        return np.maximum(erb / (f * np.log(2.0)), 1.0 / 6.0)
    if kind not in SMOOTHINGS:
        raise ValueError(f"unknown smoothing {kind}")
    return np.full_like(f, 1.0 / float(kind.split("/")[1]))


def smooth(f: np.ndarray, y: np.ndarray, kind: str) -> np.ndarray:
    """Gaussian smoothing in log2 f (FWHM 1/N oct, or ERB floored at 1/6 oct)
    of `y` (dB). Each sample is weighted by its log-frequency cell, and the
    kernel is renormalised where it runs off the ends."""
    f = np.asarray(f, float)
    y = np.asarray(y, float)
    x = np.log2(f)
    if len(x) < 3:
        return y.copy()
    cell = np.gradient(x)
    sigma = smoothing_width_oct(f, kind) / (2.0 * np.sqrt(2.0 * np.log(2.0)))
    d = x[None, :] - x[:, None]
    k = np.exp(-0.5 * (d / sigma[:, None]) ** 2) * cell[None, :]
    return (k @ y) / k.sum(axis=1)


def gd_threshold_ms(f: np.ndarray) -> np.ndarray:
    """Group delay audibility threshold (ms): Blauert & Laws 1978 at
    500 Hz–8 kHz, log-interpolated and held above 8 kHz. Below 500 Hz the
    threshold is max(3.2 ms, 1/f), a convention (one period)."""
    f = np.asarray(f, float)
    thr = np.interp(np.log(f), np.log(GD_BL_F), GD_BL_MS)
    return np.where(f < 500.0, np.maximum(3.2, 1000.0 / f), thr)


def group_delay_ms(f: np.ndarray, p: np.ndarray) -> np.ndarray:
    phase = np.unwrap(np.angle(p))
    return -np.gradient(phase, 2 * np.pi * np.asarray(f, float)) * 1e3


def butterworth_hp2(f: np.ndarray, fc: float) -> np.ndarray:
    s = 1j * np.asarray(f, float) / fc
    return s * s / (s * s + np.sqrt(2.0) * s + 1.0)


def _spectrum(f: np.ndarray, p: np.ndarray, band_hi: float, n: int) -> tuple[np.ndarray, np.ndarray, float]:
    """P on the linear IRFFT grid (Fs = 4·band_hi): magnitude (dB) and
    unwrapped phase interpolated in log f, magnitude held and the top group
    delay kept above the data, a half-cosine taper over the lowest 1/3 oct
    of the data and a zero-phase half-cosine lowpass from band_hi to
    1.5·band_hi. Zero below the data and at DC."""
    fs = 4.0 * band_hi
    fl = np.arange(n // 2 + 1) * fs / n
    f = np.asarray(f, float)
    mag = 20 * np.log10(np.maximum(np.abs(p), 1e-30))
    ph = np.unwrap(np.angle(p))
    pos = fl > 0
    lf = np.log(np.where(pos, fl, f[0]))
    m = np.interp(lf, np.log(f), mag)
    a = np.interp(lf, np.log(f), ph)
    above = fl > f[-1]
    slope = (ph[-1] - ph[-2]) / (f[-1] - f[-2]) if len(f) > 1 else 0.0
    a = np.where(above, ph[-1] + slope * (fl - f[-1]), a)
    lo = np.clip(np.log2(np.where(pos, fl, f[0]) / f[0]) * 3.0, 0.0, 1.0)
    w_lo = np.where(fl < f[0], 0.0, 0.5 - 0.5 * np.cos(np.pi * lo))
    hi = np.clip((fl - band_hi) / (0.5 * band_hi), 0.0, 1.0)
    w_hi = 0.5 + 0.5 * np.cos(np.pi * hi)
    h = 10 ** (m / 20) * np.exp(1j * a) * w_lo * w_hi
    h[0] = 0.0
    return fl, h, fs


def impulse_step(f: np.ndarray, p: np.ndarray, band_hi: float, n: int = 8192) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Impulse (1/s per unit of P) and step response of `P` from an IRFFT
    (see `_spectrum`). Returns (t in s, impulse, step); t starts before 0 so
    the zero-phase lowpass's pre-ringing is kept."""
    fl, h, fs = _spectrum(f, p, band_hi, n)
    x = np.fft.irfft(h, n)  # samples of h(t)·T
    pre = n // 32
    x = np.roll(x, pre)
    t = (np.arange(n) - pre) / fs
    # Trapezoidal running integral: the step at t_n, not at t_n + T/2.
    return t, x * fs, np.cumsum(x) - 0.5 * x


def decay_cycles(f: np.ndarray, p: np.ndarray, f_r: float, band_hi: float, n: int = 8192) -> float:
    """Cycles from the envelope peak to the last −20 dB point of P after an
    octave band-pass around `f_r` (zero phase, cos² in log2 f, FWHM 1 oct).
    The envelope is the magnitude of the analytic signal."""
    fl, h, fs = _spectrum(f, p, band_hi, n)
    x = np.log2(np.maximum(fl, 1e-9) / f_r)
    w = np.where(np.abs(x) < 1.0, np.cos(0.5 * np.pi * x) ** 2, 0.0)
    full = np.zeros(n, complex)
    full[: len(fl)] = 2.0 * h * w
    full[0] *= 0.5
    env = np.abs(np.fft.ifft(full))
    pre = n // 32
    env = np.roll(env, pre)[: n // 2]
    if not np.any(env > 0):
        return float("nan")
    k = int(np.argmax(env))
    above = np.where(env[k:] >= 0.1 * env[k])[0]
    return float(above[-1] / fs * f_r)


def nbd(f: np.ndarray, y: np.ndarray, lo: float, hi: float) -> float:
    """Narrow-band deviation (Olive 2004): the mean, over ½-oct bands from
    `lo` that fit below `hi`, of the mean |y − band mean| (dB)."""
    out = []
    k = 0
    while lo * 2 ** ((k + 1) / 2) <= hi * (1 + 1e-9):
        a, b = lo * 2 ** (k / 2), lo * 2 ** ((k + 1) / 2)
        m = (f >= a) & (f <= b)
        if m.sum() >= 2:
            out.append(float(np.mean(np.abs(y[m] - y[m].mean()))))
        k += 1
    return float(np.mean(out)) if out else float("nan")


def smoothness(f: np.ndarray, y: np.ndarray, lo: float, hi: float) -> tuple[float, float]:
    """(SM, slope dB/oct): r² of a straight-line fit of y against log f
    (Olive 2004). Convention: the total sum of squares is floored at
    (0.5 dB)² per point, so a flat line with small ripple counts as smooth
    instead of r² → 0/0."""
    m = (f >= lo) & (f <= hi)
    if m.sum() < 3:
        return float("nan"), float("nan")
    x = np.log2(f[m])
    coef = np.polyfit(x, y[m], 1)
    res = y[m] - np.polyval(coef, x)
    ss_tot = max(float(np.sum((y[m] - y[m].mean()) ** 2)), 0.25 * m.sum())
    return float(1.0 - np.sum(res**2) / ss_tot), float(coef[0])


def olive_pref(nbd_on: float, nbd_pir: float, f6_sp_hz: float, sm_pir: float) -> float:
    """Olive 2004 preference rating with LFX = log10(f6_SP / 1 Hz), the units
    its constant assumes. Reported for information only."""
    return 12.69 - 2.49 * nbd_on - 2.99 * nbd_pir - 4.31 * math.log10(f6_sp_hz) + 2.32 * sm_pir


def renormalised(subscores: dict, weights: dict) -> tuple[float, dict]:
    """Score (0–100) over the subscores that are present, and the weights
    actually used, scaled to sum to 100."""
    present = {k: w for k, w in weights.items() if subscores.get(k) is not None}
    total = sum(present.values())
    if total <= 0:
        return float("nan"), {}
    used = {k: 100.0 * w / total for k, w in present.items()}
    return float(sum(used[k] * subscores[k] for k in used)), used


def verdict(score: float) -> str:
    if not math.isfinite(score):
        return "Unknown"
    return "Excellent" if score >= 80 else "Good" if score >= 65 else "Fair" if score >= 50 else "Problematic"


# ----------------------------------------------------------------- context
def _cplx(v) -> np.ndarray:
    a = np.asarray(v, float)
    return a[..., 0] + 1j * a[..., 1]


def _arr(v) -> np.ndarray | None:
    if v is None:
        return None
    return np.array([np.nan if x is None else x for x in v], float)


@dataclass
class Context:
    """Everything the scorers read. `p` is the on-axis pressure (Pa) without
    the propagation delay. Per-slot arrays are lists, one per driver slot."""

    f: np.ndarray
    p: np.ndarray
    target: Target = field(default_factory=Target)
    source: str = "analytic"  # lumped | bem | analytic
    voltage: float = 2.83
    drive_v: float | None = None
    f_res: float | None = None
    excursion_mm: list[np.ndarray] = field(default_factory=list)
    xmax_mm: list[float] = field(default_factory=list)
    power_w: list[np.ndarray] = field(default_factory=list)
    pe_w: list[float] = field(default_factory=list)
    port_velocity_ms: np.ndarray | None = None
    pr_excursion_mm: np.ndarray | None = None
    pr_xmax_mm: float | None = None
    max_spl_db: np.ndarray | None = None
    summation_db: np.ndarray | None = None  # |Σ p_k| relative to Σ|p_k| (lumped), dB
    polars: metrics.Polars | None = None
    nonlinear: dict | None = None
    structure: dict | float | None = None

    @classmethod
    def from_lem(
        cls,
        lem: dict,
        *,
        design: dict | None = None,
        polars: metrics.Polars | None = None,
        target: Target | dict | None = None,
        drive_v: float | None = None,
        structure: dict | float | None = None,
    ) -> "Context":
        """From a horn-lem response. `P` is `lem.p_bem` where present; outside
        the BEM band it is `lem.p_complex` times the complex BEM/lumped ratio
        at the nearest BEM band edge."""
        design = design or {}
        sim = design.get("sim") or {}
        f = np.asarray(lem["freqs"], float)
        pl = _cplx(lem["p_complex"])
        p = pl.copy()
        source = "lumped"
        pb = lem.get("p_bem")
        if pb:
            ok = np.array([v is not None for v in pb])
            if ok.any():
                source = "bem"
                vals = _cplx([v for v in pb if v is not None])
                idx = np.where(ok)[0]
                p[idx] = vals
                i0, i1 = idx[0], idx[-1]
                p[:i0] = pl[:i0] * (p[i0] / pl[i0])
                p[i1 + 1 :] = pl[i1 + 1 :] * (p[i1] / pl[i1])
        distance = float(sim.get("distance", 1.0))
        undelay = np.exp(2j * np.pi * f * distance / C)
        d = lem.get("derived") or {}
        res = [d.get(k) for k in ("fs", "fc", "fb")]
        res = [x for x in res if x]
        drivers = lem.get("drivers") or []
        dsi = lem.get("drivers_si") or []
        exc = [np.asarray(r["excursion_mm"], float) for r in drivers]
        xmax = [float(s.get("xmax") or 0.0) * 1e3 for s in dsi]
        pw = [np.asarray(r["power_w"], float) for r in drivers]
        pe = [float(s.get("pe") or 0.0) for s in dsi]
        if not drivers:
            exc = [np.asarray(lem["excursion_mm"], float)]
            xmax = [float((lem.get("driver_si") or {}).get("xmax") or 0.0) * 1e3]
            pw = [np.asarray(lem["power_w"], float)]
            pe = [float((lem.get("driver_si") or {}).get("pe") or 0.0)]
        pr_x = _arr(lem.get("pr_excursion_mm"))
        box = design.get("box") or {}
        pr_xmax = None
        if pr_x is not None:
            pr_xmax = float((box.get("pr") or {}).get("xmax") or 0.0) or None
        port_v = _arr(lem.get("port_velocity_ms")) if pr_x is None and box.get("type", "vented") == "vented" else None
        ms = _arr(lem.get("max_spl"))
        if ms is not None and len(ms) == len(f):
            # The Xmax/thermal limit of the lumped model moved to the scored P.
            ms = ms + 20 * np.log10(np.maximum(np.abs(p), 1e-30) / np.maximum(np.abs(pl), 1e-30))
        else:
            ms = None
        summ = None
        if len(drivers) >= 2:
            inphase = sum(10 ** (np.asarray(r["spl"], float) / 20) for r in drivers)
            summ = np.asarray(lem["spl"], float) - 20 * np.log10(np.maximum(inphase, 1e-300))
        return cls(
            f=f,
            p=p * undelay,
            target=Target.from_dict(target) if not isinstance(target, Target) else target,
            source=source,
            voltage=float(sim.get("voltage", 2.83)),
            drive_v=drive_v,
            f_res=max(res) if res else None,
            excursion_mm=exc,
            xmax_mm=xmax,
            power_w=pw,
            pe_w=pe,
            port_velocity_ms=port_v,
            pr_excursion_mm=pr_x,
            pr_xmax_mm=pr_xmax,
            max_spl_db=ms,
            summation_db=summ,
            polars=polars,
            nonlinear=lem.get("nonlinear"),
            structure=structure,
        )


# ----------------------------------------------------------------- scoring
class BandError(ValueError):
    """The target band has less than half an octave inside the solved range."""


def _finite(x) -> float | None:
    return float(x) if x is not None and np.isfinite(x) else None


def _crossing(f: np.ndarray, y: np.ndarray, start: int, level: float) -> float:
    """First frequency below f[start] where y falls to `level`. When it
    never does, the bottom of the data if y stays above the level there
    (extension beyond the data), else f[start]."""
    x = _crossing_below(f, y, start, level)
    if x is not None:
        return x
    return float(f[0]) if np.all(y[: start + 1] > level) else float(f[start])


def _band_mask(f: np.ndarray, lo: float, hi: float) -> np.ndarray:
    return (f >= lo * (1 - 1e-9)) & (f <= hi * (1 + 1e-9))


def _headroom(ctx: Context, band: np.ndarray, hp: np.ndarray, level_db: float, err_mask_orig: np.ndarray) -> tuple[float | None, dict, dict]:
    """Headroom at the drive V_nl: `drive_v`, else the voltage that gives
    `target.max_spl_db` in the passband, else the solve voltage."""
    t = ctx.target
    figs: dict = {}
    parts: dict[str, float] = {}
    if ctx.drive_v is not None:
        v_nl = ctx.drive_v
    elif t.max_spl_db is not None and np.isfinite(level_db):
        v_nl = ctx.voltage * 10 ** ((t.max_spl_db - level_db) / 20)
    else:
        v_nl = ctx.voltage
    scale = v_nl / ctx.voltage
    figs["drive_v"] = v_nl
    hpm = np.abs(hp)
    margins = []
    for x, xm in zip(ctx.excursion_mm, ctx.xmax_mm):
        if xm > 0 and band.any():
            peak = float(np.max(x[band] * hpm[band])) * scale
            margins.append(20 * np.log10(xm / max(peak, 1e-12)))
    if ctx.pr_excursion_mm is not None and ctx.pr_xmax_mm and band.any():
        peak = float(np.nanmax(ctx.pr_excursion_mm[band] * hpm[band])) * scale
        margins.append(20 * np.log10(ctx.pr_xmax_mm / max(peak, 1e-12)))
    if margins:
        figs["x_margin_db"] = min(margins)
        parts["x"] = _ramp(figs["x_margin_db"], 6.0, -6.0)
    if ctx.port_velocity_ms is not None and band.any():
        figs["port_velocity_ms"] = float(np.nanmax(ctx.port_velocity_ms[band] * hpm[band])) * scale
        parts["port"] = _ramp(figs["port_velocity_ms"], 8.0, 20.0)
    ratios = [float(np.max(pw[band] * hpm[band] ** 2)) * scale**2 / pe for pw, pe in zip(ctx.power_w, ctx.pe_w) if pe > 0 and band.any()]
    if ratios:
        figs["power_ratio"] = max(ratios)
        parts["power"] = _ramp(figs["power_ratio"], 0.5, 1.5)
    if ctx.max_spl_db is not None and err_mask_orig.any():
        figs["max_spl_db"] = float(np.nanmean(ctx.max_spl_db[err_mask_orig]))
        if t.max_spl_db is not None:
            parts["max_spl"] = _ramp(figs["max_spl_db"] - t.max_spl_db, 0.0, -8.0)
    w = {"x": 0.4, "port": 0.25, "power": 0.15, "max_spl": 0.2}
    if not parts:
        return None, figs, parts
    return sum(w[k] * parts[k] for k in parts) / sum(w[k] for k in parts), figs, parts


def _distortion(ctx: Context) -> tuple[float | None, dict]:
    """M5's `lem.nonlinear` (the nonlinearity proxy): `thd_pct` and
    `compression_db` (each a number or a list on `freqs`, `null` where the
    proxy has no figure); compression is read at Fb (or the resonance).
    The port's Strouhal numbers and orifice compression are reported as
    figures (and a note) but not scored on their own: the port's loss is
    already in `compression_db`."""
    nl = ctx.nonlinear
    if not isinstance(nl, dict):
        return None, {}
    figs: dict = {}
    parts: dict[str, float] = {}
    nf = nl.get("freqs")
    nfa = np.atleast_1d(np.asarray(nf, float)) if nf is not None else None
    if nl.get("drive_v") is not None:
        figs["nl_drive_v"] = float(nl["drive_v"])

    def at_res(v: np.ndarray) -> float:
        ok = np.isfinite(v)
        if len(v) > 1 and nfa is not None and len(nfa) == len(v) and ctx.f_res and ok.sum() >= 2:
            return float(np.interp(np.log(ctx.f_res), np.log(nfa[ok]), v[ok]))
        return float(np.nanmax(v)) if ok.any() else float("nan")

    thd = nl.get("thd_pct")
    if thd is not None:
        t = np.atleast_1d(np.asarray(thd, float))
        if np.isfinite(t).any():
            i = int(np.nanargmax(t))
            figs["thd_max_pct"] = float(t[i])
            if nfa is not None and len(nfa) == len(t):
                figs["thd_max_hz"] = float(nfa[i])
            parts["thd"] = _ramp(figs["thd_max_pct"], 1.0, 10.0)
    comp = nl.get("compression_db")
    if comp is not None:
        c = at_res(np.atleast_1d(np.asarray(comp, float)))
        if np.isfinite(c):
            figs["compression_db"] = c
            parts["compression"] = _ramp(c, 0.5, 3.0)
    pc = nl.get("port_compression_db")
    if pc is not None:
        c = at_res(np.atleast_1d(np.asarray(pc, float)))
        if np.isfinite(c):
            figs["port_compression_db"] = c
    st = nl.get("strouhal")
    if st is not None:
        sa = np.atleast_1d(np.asarray(st, float))
        if np.isfinite(sa).any():
            i = int(np.nanargmin(sa))
            figs["port_strouhal_min"] = float(sa[i])
            if nfa is not None and len(nfa) == len(sa):
                figs["port_strouhal_min_hz"] = float(nfa[i])
            figs["chuffing_risk"] = bool(sa[i] < STROUHAL_CHUFF)
    w = {"thd": 0.7, "compression": 0.3}
    if not parts:
        return None, figs
    return sum(w[k] * parts[k] for k in parts) / sum(w[k] for k in parts), figs


def _structure(ctx: Context) -> tuple[float | None, dict]:
    s = ctx.structure
    if isinstance(s, dict):
        s = s.get("panel_rad_rel_db")
    if s is None or not np.isfinite(s):
        return None, {}
    return _ramp(float(s), -30.0, -12.0), {"panel_rad_rel_db": float(s)}


def _dense(ctx: Context) -> tuple[np.ndarray, np.ndarray]:
    lf = np.log2(ctx.f)
    x = np.arange(lf[0], lf[-1] + 1e-9, 1.0 / DENSE_PER_OCT)
    fd = 2.0**x
    spl = metrics.spl(ctx.p)
    return fd, np.interp(x, lf, spl)


def _spin_on_dense(ctx: Context, fd: np.ndarray, sd: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """PIR and SP on the dense grid: the on-axis curve plus the orbit
    curves' offset from the orbit on-axis (interpolated in log f, held at
    the ends). Without orbits both are the on-axis curve."""
    if ctx.polars is None or len(ctx.polars.freqs) < 2:
        return sd, sd
    p = ctx.polars.sorted()
    spin = metrics.spinorama(p)
    lx = np.log(p.freqs)
    d_pir = np.interp(np.log(fd), lx, spin["pir"] - spin["on_axis"])
    d_sp = np.interp(np.log(fd), lx, spin["sound_power"] - spin["on_axis"])
    return sd + d_pir, sd + d_sp


def evaluate(ctx: Context) -> dict:
    """All terms of both scorers, the figures and the curves."""
    t = ctx.target
    f = ctx.f
    hp = butterworth_hp2(f, t.highpass_hz) if t.highpass_hz else np.ones_like(f, complex)
    ctx_p = ctx.p * hp
    work = Context(**{**ctx.__dict__, "p": ctx_p})
    fd, sd = _dense(work)
    lo = max(t.band_hz[0], float(f[0]))
    hi = min(t.band_hz[1], float(f[-1]))
    if len(f) < 8 or hi < lo * 2 ** 0.5:
        raise BandError(f"target.band_hz {t.band_hz[0]:g}–{t.band_hz[1]:g} Hz needs at least half an octave of the solved {f[0]:g}–{f[-1]:g} Hz")
    figs: dict = {"source": ctx.source, "band_hz": [lo, hi]}
    notes_good: list[str] = []
    notes_bad: list[str] = []

    # Level fit and residual over the error band (above 2·f3 target).
    tcurve = t.curve(fd)
    s_t = smooth(fd, sd, t.smoothing)
    e_lo = max(lo, 2.0 * t.f3_hz)
    if e_lo >= hi / 1.5:
        e_lo = lo
    em = _band_mask(fd, e_lo, hi)
    w = t.weight(fd) * em
    if w.sum() <= 0:
        w = em.astype(float)
    level = float(np.sum(w * (s_t - tcurve)) / w.sum())
    r = s_t - tcurve - level
    err = float(np.sqrt(np.sum(w * r * r) / w.sum()))
    figs.update(error_band_hz=[e_lo, hi], level_db=level, target_error_db=err)

    # Extension: −3/−6/−10 dB crossings of the raw curve against the target.
    y = sd - tcurve
    start = int(np.argmax(em))
    f3 = _crossing(fd, y, start, level - 3.0)
    f6 = _crossing(fd, y, start, level - 6.0)
    f10 = _crossing(fd, y, start, level - 10.0)
    t3, t6, t10 = t.f3_hz, t.t6, t.t10
    figs.update(f3_hz=f3, f6_hz=f6, f10_hz=f10, target_f3_hz=t3, target_f6_hz=t6, target_f10_hz=t10)
    extension = 0.5 * _ramp(f3, t3, 1.8 * t3) + 0.3 * _ramp(f6, t6, 1.8 * t6) + 0.2 * _ramp(f10, t10, 1.8 * t10)

    # Ripple: peak-to-peak residual and the 1/12 − 1/3 oct roughness.
    pp = float(np.max(r[em]) - np.min(r[em]))
    rough = float(np.sqrt(np.mean((smooth(fd, sd, "1/12") - smooth(fd, sd, "1/3"))[em] ** 2)))
    ripple = float(np.sqrt(_ramp(pp, 1.5, 8.0) * _ramp(rough, 0.3, 2.0)))
    figs.update(ripple_pp_db=pp, roughness_db=rough)

    # Time domain.
    gd = group_delay_ms(f, ctx_p)
    thr = gd_threshold_ms(f)
    gm = _band_mask(f, max(lo, f10), hi)
    gd_excess = float(np.max(gd[gm] / thr[gm])) if gm.any() else float("nan")
    f_r = ctx.f_res or f3
    dc = decay_cycles(f, ctx_p, f_r, hi)
    figs.update(gd_excess=gd_excess, decay_cycles=dc, decay_hz=f_r)
    time_domain = 0.6 * _ramp(gd_excess, 0.5, 2.0) + 0.4 * _ramp(dc, 2.5, 7.0) if np.isfinite(gd_excess) and np.isfinite(dc) else None

    em_orig = _band_mask(f, e_lo, hi)
    band_orig = _band_mask(f, lo, hi)
    pass_db = float(np.mean(metrics.spl(ctx_p)[em_orig])) if em_orig.any() else level
    headroom, hfigs, _ = _headroom(ctx, band_orig, hp, pass_db, em_orig)
    figs.update(hfigs)
    distortion, dfigs = _distortion(ctx)
    figs.update(dfigs)
    structure, sfigs = _structure(ctx)
    figs.update(sfigs)

    # Preference proxy terms (20 Hz–3 kHz).
    p_hi = min(PREF_BAND[1], float(f[-1]))
    on20 = smooth(fd, sd, "1/20")
    pir_d, sp_d = _spin_on_dense(work, fd, sd)
    pir20 = smooth(fd, pir_d, "1/20")
    sp20 = smooth(fd, sp_d, "1/20")
    nbd_on = nbd(fd, on20, NBD_FROM_HZ, p_hi)
    nbd_pir = nbd(fd, pir20, NBD_FROM_HZ, p_hi)
    sm, slope = smoothness(fd, pir20, NBD_FROM_HZ, p_hi)
    ref_lo = LFX_REF_HZ if p_hi >= 2 * LFX_REF_HZ else p_hi / 2
    rm = _band_mask(fd, ref_lo, p_hi)
    sp_mean = float(np.mean(sp20[rm])) if rm.any() else float("nan")
    f6_sp = _crossing(fd, sp20, int(np.argmax(rm)), sp_mean - 6.0) if rm.any() else float("nan")
    lfx = math.log10(f6_sp / LFX_REF_HZ) if np.isfinite(f6_sp) else float("nan")
    want_tilt = PIR_TILT_DB_OCT if ctx.polars is not None else t.on_axis_tilt
    pref_proxy = olive_pref(nbd_on, nbd_pir, f6_sp, sm) if all(np.isfinite([nbd_on, nbd_pir, f6_sp, sm])) else float("nan")
    figs.update(nbd_on=nbd_on, nbd_pir=nbd_pir, sm_pir=sm, pir_tilt_db_oct=slope, pir_tilt_target_db_oct=want_tilt, f6_sp_hz=f6_sp, lfx=lfx, pref_proxy=pref_proxy, pir_from_orbits=ctx.polars is not None)

    def opt(x, good, bad):
        return _ramp(x, good, bad) if np.isfinite(x) else None

    shared = {"time_domain": time_domain, "headroom": headroom, "distortion": distortion, "structure": structure}
    flat = {"target_error": _ramp(err, 1.0, 6.0), "extension": extension, "ripple": ripple, **shared}
    pref = {
        "nbd_on": opt(nbd_on, 0.15, 0.6),
        "nbd_pir": opt(nbd_pir, 0.15, 0.6),
        "sm": opt(sm, 0.9, 0.4),
        "lfx": opt(lfx, math.log10(30.0 / LFX_REF_HZ), math.log10(120.0 / LFX_REF_HZ)),
        "tilt": opt(abs(slope - want_tilt), 0.25, 1.5),
        **{k: shared[k] for k in ("time_domain", "headroom", "distortion")},
    }

    # Polarity/summation gate: several slots whose lumped outputs cancel.
    gate = 1.0
    if ctx.summation_db is not None and em_orig.any():
        figs["summation_db"] = float(np.median(ctx.summation_db[em_orig]))
        gate = _ramp(figs["summation_db"], -6.0, -20.0)
    figs["summation_gate"] = gate

    # Notes.
    tname = {"flat": "flat", "tilt": f"{t.tilt_db_oct:+.1f} dB/oct", "table": "table"}[t.kind]
    (notes_good if err <= 2.0 else notes_bad).append(f"{err:.1f} dB RMS from the {tname} target over {e_lo:.0f}–{hi:.0f} Hz ({t.smoothing} oct smoothing).")
    if f3 >= e_lo * (1 - 1e-9):
        notes_bad.append(f"On axis the response is already 3 dB below the fitted level at {e_lo:.0f} Hz, the bottom of the error band (F6 {f6:.0f} Hz, F10 {f10:.0f} Hz; target F3 {t3:.0f} Hz): a baffle step or an early roll-off.")
    else:
        (notes_good if f3 <= 1.1 * t3 else notes_bad).append(f"F3 {f3:.0f} Hz, F6 {f6:.0f} Hz, F10 {f10:.0f} Hz on axis (target F3 {t3:.0f} Hz).")
    if pp > 3.0:
        notes_bad.append(f"Response ripple {pp:.1f} dB peak to peak about the target.")
    if np.isfinite(gd_excess):
        (notes_good if gd_excess <= 1.0 else notes_bad).append(f"Group delay peaks at {gd_excess:.2f}× the audibility threshold (Blauert & Laws).")
    if np.isfinite(dc) and dc > 4.5:
        notes_bad.append(f"Rings for {dc:.1f} cycles to −20 dB around {f_r:.0f} Hz.")
    if "x_margin_db" in figs and figs["x_margin_db"] < 0:
        notes_bad.append(f"Excursion exceeds Xmax by {-figs['x_margin_db']:.1f} dB at {figs['drive_v']:.1f} V.")
    if figs.get("port_velocity_ms", 0) > 17:
        notes_bad.append(f"Port air velocity reaches {figs['port_velocity_ms']:.0f} m/s at {figs['drive_v']:.1f} V: expect chuffing.")
    if figs.get("power_ratio", 0) > 1:
        notes_bad.append(f"Input power reaches {figs['power_ratio']:.1f}× Pe at {figs['drive_v']:.1f} V.")
    if "thd_max_pct" in figs:
        at = f" at {figs['thd_max_hz']:.0f} Hz" if "thd_max_hz" in figs else ""
        drive = f", {figs['nl_drive_v']:.1f} V" if "nl_drive_v" in figs else ""
        (notes_good if figs["thd_max_pct"] <= 3.0 else notes_bad).append(f"THD peaks at {figs['thd_max_pct']:.1f} %{at}{drive} (nonlinearity proxy: generic Bl/Cms/Le curves and port loss).")
    if figs.get("chuffing_risk"):
        at = f" at {figs['port_strouhal_min_hz']:.0f} Hz" if "port_strouhal_min_hz" in figs else ""
        notes_bad.append(f"Port Strouhal number falls to {figs['port_strouhal_min']:.2f}{at} (< {STROUHAL_CHUFF:g}): chuffing risk; use a larger or flared port.")
    if gate < 1.0:
        notes_bad.append(f"The driver slots cancel each other ({figs['summation_db']:.0f} dB against their in-phase sum): check polarity. The score is scaled by {gate:.2f}.")
    if np.isfinite(pref_proxy):
        notes_good.append(f"Preference proxy (Olive 2004 terms, 20 Hz–3 kHz, PIR {'from the orbits' if ctx.polars is not None else '= on axis'}): {pref_proxy:.1f}.")
    return {"flat": flat, "preference": pref, "figures": figs, "gate": gate, "notes_good": notes_good, "notes_bad": notes_bad,
            "dense": (fd, sd, s_t, tcurve + level), "gd": (gd, thr), "p": ctx_p, "band_hi": hi}


def _scored(sub: dict, weights: dict, gate: float) -> dict:
    s, used = renormalised(sub, weights)
    s *= gate
    return {
        "score": _finite(round(s, 1)) if np.isfinite(s) else None,
        "verdict": verdict(s),
        "subscores": {k: (None if v is None else round(float(v), 4)) for k, v in sub.items()},
        "weights": used,
    }


def _curves(ev: dict, ctx: Context, every: int = 2) -> dict:
    fd, sd, s_t, tgt = ev["dense"]
    sel = slice(None, None, every)
    gd, thr = ev["gd"]
    fc = fd[sel]
    t, imp, step = impulse_step(ctx.f, ev["p"], ev["band_hi"])
    norm = P_REF * 10 ** (ev["figures"]["level_db"] / 20)
    win = (t >= -0.002) & (t <= 0.1)
    k = max(1, int(win.sum()) // 400)
    peak = float(np.max(np.abs(imp[win]))) or 1.0
    return {
        "freqs": np.round(fc, 3).tolist(),
        "spl_axis": np.round(sd[sel], 2).tolist(),
        "spl_smoothed": np.round(s_t[sel], 2).tolist(),
        "target_db": np.round(tgt[sel], 2).tolist(),
        "gd_ms": np.round(np.interp(np.log(fc), np.log(ctx.f), gd), 3).tolist(),
        "gd_threshold_ms": np.round(gd_threshold_ms(fc), 3).tolist(),
        "impulse": {"t_ms": np.round(t[win][::k] * 1e3, 3).tolist(), "y": np.round(imp[win][::k] / peak, 4).tolist()},
        "step": {"t_ms": np.round(t[win][::k] * 1e3, 3).tolist(), "y": np.round(step[win][::k] / norm, 4).tolist()},
    }


def _clean(v):
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, np.integer):
        return int(v)
    return v


def _unscored(ctx: Context, scorer: str, note: str) -> dict:
    """The result shape of `score` with no score: `score` None, verdict
    "Unknown", empty subscores, figures and curves, and the reason in
    `notes_bad`."""
    empty = {"score": None, "verdict": "Unknown", "subscores": {}, "weights": {}}
    scores = {name: dict(empty) for name in SCORERS}
    scores["preference"]["label"] = "preference proxy"
    return _clean({
        "scorer": scorer,
        **empty,
        "notes_good": [],
        "notes_bad": [note],
        "figures": {"source": ctx.source, "scored": False},
        "curves": {},
        "scores": scores,
        "target": ctx.target.to_dict(),
    })


def score(ctx: Context, scorer: str = "flat") -> dict:
    """`{scorer, score, verdict, subscores, weights, notes_good, notes_bad,
    figures, curves, scores{flat, preference}, target}`. Both scorers are
    always computed; `scorer` picks the headline."""
    if scorer not in SCORERS:
        raise ValueError(f"scorer must be one of {', '.join(SCORERS)}")
    try:
        ev = evaluate(ctx)
    except BandError:
        # Only a band the user chose is an error. The default band does not
        # fit every valid sweep (e.g. 10–25 Hz), and the solve must still
        # return its other figures, so the design is left unscored.
        if tuple(ctx.target.band_hz) != DEFAULT_BAND:
            raise
        return _unscored(ctx, scorer, f"Not scored: the default scoring band {DEFAULT_BAND[0]:g}–{DEFAULT_BAND[1]:g} Hz needs at least half an octave of the solved {ctx.f[0]:g}–{ctx.f[-1]:g} Hz. Set target.band_hz inside the sweep to score it.")
    scores = {"flat": _scored(ev["flat"], FLAT_WEIGHTS, ev["gate"]), "preference": _scored(ev["preference"], PREF_WEIGHTS, ev["gate"])}
    scores["preference"]["label"] = "preference proxy"
    head = scores[scorer]
    out = {
        "scorer": scorer,
        "score": head["score"],
        "verdict": head["verdict"],
        "subscores": head["subscores"],
        "weights": head["weights"],
        "notes_good": ev["notes_good"],
        "notes_bad": ev["notes_bad"],
        "figures": ev["figures"],
        "curves": _curves(ev, ctx),
        "scores": scores,
        "target": ctx.target.to_dict(),
    }
    return _clean(out)


def score_lem(lem: dict, *, design: dict | None = None, scorer: str = "flat", target: Target | dict | None = None, polars: metrics.Polars | None = None, drive_v: float | None = None, structure=None) -> dict:
    """Score a horn-lem response (lumped, or with `p_bem` from a BEM load)."""
    return score(Context.from_lem(lem, design=design, polars=polars, target=target, drive_v=drive_v, structure=structure), scorer)
