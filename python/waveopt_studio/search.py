"""Batch design search: evolve waveguides across the Studio parameter space and
keep the ones that score well under BEM.

    python -m waveopt_studio search --label wide-1 --pods 3 --budget-usd 25
    python -m waveopt_studio search --label smoke --backend rust --max-evals 40
    python -m waveopt_studio search --gallery wide-1

Instead of tweaking one design and waiting for each solve, the search samples
and evolves many designs in parallel and scores them in batches. The space is a
wide rectangular rim inside a cabinet cut-out (plate ≤ 12″ × 10″ by default)
with free depth, profile, up to two crease layers, spiral twist and flutes. The
throat stays at the 1″ default because it must match the driver.

Stages, all running concurrently on every solver slot:

1. Seed: Latin-hypercube samples over the continuous dimensions, with the
   structure (crease layers, twist, flutes) drawn at random, plus the shipped
   presets reshaped to fit the bounds.
2. Depth: a (μ+λ) evolution per structural family, so the population stays
   diverse. Gaussian mutation in normalized coordinates with 1/5-rule step
   sizes, crossover inside a family, occasional structural mutations. Every
   new family best above `polish_from` gets a coordinate polish (± every
   active dimension at once).
3. Confirm: a Quick score ≥ `confirm_from` triggers a Full-tier solve and
   `n_perturb` slightly perturbed Quick solves. A design is accepted when Full
   ≥ target, |Quick − Full| ≤ `max_tier_gap` and the median perturbed score ≥
   target − `robust_margin`, which screens out knife-edge optima.
4. Stop once `want` accepted designs are pairwise distinct (another family, or
   far enough apart in normalized parameters), or at the budget / time cap.

Every evaluation is appended to runs/search/<label>/evals.jsonl; results are
cached by the job manager, so `--resume` continues cheaply.
"""

from __future__ import annotations

import copy
import heapq
import itertools
import json
import logging
import math
import random
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import geometry
from .config import RUNS_DIR

log = logging.getLogger(__name__)

SEARCH_DIR = RUNS_DIR / "search"
INCH = 25.4
MARGIN = 14.0  # faceplate margin (default); plate = rim + 2·margin


# ------------------------------------------------------------------ space
@dataclass(frozen=True)
class Dim:
    name: str
    lo: float
    hi: float
    kind: str = "float"  # float | log | int | bool
    step: float = 0.01  # rounding of decoded values
    core: bool = False  # used by the diversity distance


@dataclass
class SearchConfig:
    max_plate_w: float = 12 * INCH
    max_plate_h: float = 10 * INCH
    min_aspect: float = 1.1  # rim width ≥ min_aspect × height
    target: float = 80.0
    want: int = 10
    confirm_from: float = 78.0
    polish_from: float = 74.0
    max_tier_gap: float = 4.0
    robust_margin: float = 3.0
    n_perturb: int = 4
    perturb_u: float = 0.03
    min_distance: float = 0.1
    n_seed: int = 1200
    seed: int = 1
    max_per_family: int = 1  # variety in the final list…
    max_per_style: int = 2  # …and across looks (plain / creases / ridges / twist / flutes)
    validate: bool = False  # finalists must also pass a refined-mesh (fine tier) solve
    polish_top: int = 30  # only polish designs among the best N so far
    confirm_window: float = 1.0  # confirm only within this of the family best
    min_hours: float = 1.0  # keep searching at least this long…
    stall_minutes: float = 20.0  # …then stop once the top-`want` stops changing
    # "score": optimize the score (converges on one best region).
    # "diverse": MAP-Elites over shape descriptors; keep the best design per
    # look, accept anything ≥ target, then pick the `want` most different.
    mode: str = "score"


RIM_KINDS = ["rectangle", "oval", "superellipse"]


def space(cfg: SearchConfig) -> list[Dim]:
    diverse = cfg.mode == "diverse"
    w_hi = cfg.max_plate_w - 2 * MARGIN
    h_hi = cfg.max_plate_h - 2 * MARGIN
    if cfg.min_aspect > 0:
        h_hi = min(h_hi, w_hi / cfg.min_aspect)
    amp = 25.0 if diverse else 20.0
    twist = 90.0 if diverse else 60.0
    dims = [
        Dim("width", 100.0 if diverse else 160.0, w_hi, step=1, core=True),
        Dim("height", 90.0 if diverse else 100.0, h_hi, step=1, core=True),
        Dim("rim_kind", 0, 2, "int", step=1),
        Dim("exponent", 2.0, 8.0, step=0.1),
        Dim("corner", 0.0, 40.0, step=0.5, core=True),
        Dim("depth", 40.0, 160.0 if diverse else 150.0, step=0.5, core=True),
        Dim("cov_manual", 0, 1, "bool"),
        Dim("guide", 0.6, 1.0, core=True),
        Dim("cov_h", 60.0, 130.0, step=0.5, core=True),
        Dim("cov_v", 40.0, 110.0, step=0.5, core=True),
        Dim("os_k", 0.3, 3.0, "log", core=True),
        Dim("term_s", 0.0, 1.2, core=True),
        Dim("term_s_hv", -0.4, 0.4, core=True),
        Dim("term_n", 2.0, 8.0, step=0.1, core=True),
        Dim("term_q", 0.98, 1.0, step=0.0005),
        Dim("fixed_part", 0.0, 0.5, core=True),
        Dim("rate", 0.8, 6.0, "log", step=0.05, core=True),
    ]
    for i in range(2):
        dims += [
            Dim(f"c{i}_on", 0, 1, "bool"),
            Dim(f"c{i}_peaks", 0, 1, "bool"),
            Dim(f"c{i}_harm", 1, 8, "int", step=1),
            Dim(f"c{i}_amp", -amp, amp, step=0.25),
            Dim(f"c{i}_sharp", 0.5, 16.0, "log", step=0.1),
            Dim(f"c{i}_phase", 0.0, 180.0, step=0.5),
        ]
    dims += [
        Dim("twist_on", 0, 1, "bool"),
        Dim("twist", -twist, twist, step=1),
        Dim("fl_on", 0, 1, "bool"),
        Dim("fl_count", 4, 40, "int", step=1),
        Dim("fl_depth", -4.0, 4.0, step=0.1),
        Dim("fl_sharp", 0.5, 6.0, step=0.1),
        Dim("fl_start", 0.0, 0.6),
        Dim("fl_end", 0.6, 1.0),
        Dim("fl_phase", 0.0, 180.0, step=1),
        Dim("fl_twist_on", 0, 1, "bool"),
        Dim("fl_twist", -90.0, 90.0, step=1),
        Dim("lb_on", 0, 1, "bool"),
        Dim("lb_count", 2, 12, "int", step=1),
        Dim("lb_depth", -18.0, 18.0, step=0.25),
        Dim("lb_sharp", 0.5, 6.0, step=0.1),
        Dim("lb_start", 0.0, 0.5),
        Dim("lb_end", 0.3, 1.0),
        Dim("lb_phase", 0.0, 180.0, step=1),
        Dim("lb_twist_on", 0, 1, "bool"),
        Dim("lb_twist", -90.0, 90.0, step=1),
        Dim("tilt_on", 0, 1, "bool"),
        Dim("tilt", -15.0, 15.0, step=0.5),
    ]
    return dims


def fill(g: Genome, dims: dict[str, Dim]) -> Genome:
    """Genomes from older runs lack newer dimensions: add them switched off."""
    for name, d in dims.items():
        if name not in g:
            g[name] = 0 if d.kind == "bool" or name == "rim_kind" else (4.0 if name == "exponent" else d.lo)
    return g


Genome = dict  # dim name -> value in real units


def to_u(d: Dim, v: float) -> float:
    if d.kind == "log":
        return (math.log(v) - math.log(d.lo)) / (math.log(d.hi) - math.log(d.lo))
    return (v - d.lo) / (d.hi - d.lo)


def from_u(d: Dim, u: float) -> float:
    u = min(1.0, max(0.0, u))
    if d.kind == "bool":
        return 1 if u >= 0.5 else 0
    if d.kind == "log":
        v = math.exp(math.log(d.lo) + u * (math.log(d.hi) - math.log(d.lo)))
    else:
        v = d.lo + u * (d.hi - d.lo)
    if d.kind == "int":
        return int(round(v))
    v = round(v / d.step) * d.step
    if v > d.hi + 1e-9:  # rounding must not leave the bounds
        v -= d.step
    elif v < d.lo - 1e-9:
        v += d.step
    return round(v, 6)


def effective_frequency(peaks: bool, harm: int) -> int:
    return 2 * harm if peaks else harm


def symmetric_phase(rng: random.Random, f_eff: int) -> float:
    """A phase that keeps both mirror planes (see horn-geometry symmetry.rs)."""
    if f_eff <= 0:
        return 0.0
    choices = [k * 90.0 / f_eff for k in range(0, 2 * f_eff + 1) if k * 90.0 / f_eff <= 180.0]
    # both mirrors need F·φ/180 and F·(90−φ)/180 integral; keep candidates that pass
    ok = [p for p in choices if abs(f_eff * p / 180 - round(f_eff * p / 180)) < 1e-9 and abs(f_eff * (90 - p) / 180 - round(f_eff * (90 - p) / 180)) < 1e-9]
    return rng.choice(ok or choices)


def repair(g: Genome, dims: dict[str, Dim], cfg: SearchConfig) -> Genome:
    """Clamp to bounds and enforce the cabinet / shape constraints."""
    fill(g, dims)
    for name, d in dims.items():
        g[name] = from_u(d, to_u(d, g[name])) if d.kind != "bool" else int(bool(g[name]))
    if cfg.min_aspect > 0 and g["width"] < cfg.min_aspect * g["height"]:
        g["height"] = round(max(dims["height"].lo, g["width"] / cfg.min_aspect) - 0.5)
        if g["width"] < cfg.min_aspect * g["height"]:
            g["width"] = min(dims["width"].hi, math.ceil(cfg.min_aspect * g["height"]))
    g["corner"] = min(g["corner"], round(0.45 * g["height"] * 2) / 2)
    if g["fl_end"] - g["fl_start"] < 0.25:
        g["fl_start"] = round(max(0.0, g["fl_end"] - 0.25), 2)
    if g["lb_end"] - g["lb_start"] < 0.15:
        g["lb_start"] = round(max(0.0, g["lb_end"] - 0.15), 2)
    return g


def decode(g: Genome, base: dict | None = None) -> dict:
    """Genome → Studio design JSON (baffle mount)."""
    d = copy.deepcopy(base) if base else {}
    d["name"] = "search"
    d["throat"] = {"diameter": 25.4, "angle_deg": 0.0}
    d["rim"] = {"shape": RIM_KINDS[int(g.get("rim_kind", 0))], "width": g["width"], "height": g["height"], "corner_radius": g["corner"], "exponent": g.get("exponent", 4.0)}
    d["depth"] = g["depth"]
    d["profile"] = {
        "coverage_mode": "manual" if g["cov_manual"] else "auto",
        "coverage_h_deg": g["cov_h"],
        "coverage_v_deg": g["cov_v"],
        "guide_fraction": g["guide"],
        "os_k": g["os_k"],
        "term_s": g["term_s"],
        "term_s_hv": g["term_s_hv"],
        "term_n": g["term_n"],
        "term_q": g["term_q"],
        "tilt_deg": g["tilt"] if g.get("tilt_on") else 0.0,
    }
    creases = []
    for i in range(2):
        if g[f"c{i}_on"]:
            creases.append(
                {
                    "kind": "peaks" if g[f"c{i}_peaks"] else "signed",
                    "harmonic": int(g[f"c{i}_harm"]),
                    "amplitude_deg": g[f"c{i}_amp"],
                    "sharpness": g[f"c{i}_sharp"],
                    "phase_deg": g[f"c{i}_phase"],
                }
            )
    d["creases"] = creases
    d["crease_twist_deg"] = g["twist"] if (g["twist_on"] and creases) else 0.0
    d["morph"] = {"fixed_part": g["fixed_part"], "rate": g["rate"]}
    if g["fl_on"]:
        d["flutes"] = {
            "count": int(g["fl_count"]),
            "depth": g["fl_depth"],
            "sharpness": g["fl_sharp"],
            "start": g["fl_start"],
            "end": g["fl_end"],
            "phase_deg": g["fl_phase"],
            "twist_deg": g["fl_twist"] if g.get("fl_twist_on") else 0.0,
        }
    else:
        d["flutes"] = {"count": 0, "depth": 0.0, "sharpness": 2.0, "start": 0.25, "end": 0.95, "phase_deg": 0.0, "twist_deg": 0.0}
    if g.get("lb_on"):
        d["lobes"] = {
            "count": int(g["lb_count"]),
            "depth": g["lb_depth"],
            "sharpness": g["lb_sharp"],
            "start": g["lb_start"],
            "end": g["lb_end"],
            "phase_deg": g["lb_phase"],
            "twist_deg": g["lb_twist"] if g.get("lb_twist_on") else 0.0,
        }
    else:
        d["lobes"] = {"count": 0, "depth": 0.0, "sharpness": 2.0, "start": 0.25, "end": 0.95, "phase_deg": 0.0, "twist_deg": 0.0}
    d.setdefault("faceplate", {})["margin"] = MARGIN
    fit_baffle(d)
    return d


def fit_baffle(d: dict, side: float = 30.0, top_bottom: float = 60.0) -> None:
    """Python port of presets.rs `fit_baffle` for a rectangular rim."""
    margin = d.get("faceplate", {}).get("margin", MARGIN)
    w, h = d["rim"]["width"] + 2 * margin, d["rim"]["height"] + 2 * margin
    m = d.setdefault("mount", {})
    m["mode"] = "baffle"
    m.setdefault("edge_radius", 12.0)
    m.setdefault("axis_offset_y", 0.0)
    m["baffle_width"] = float(round(w + 2 * side))
    m["baffle_height"] = float(round(h + 2 * top_bottom + 2 * abs(m["axis_offset_y"])))
    m["box_depth"] = max(240.0, d["depth"] + 2 * m["edge_radius"] + 60.0)


def encode(design: dict, dims: dict[str, Dim], cfg: SearchConfig) -> Genome:
    """Studio design → nearest genome (rim forced to a wide rectangle)."""
    p = design.get("profile", {})
    rim = design.get("rim", {})
    g: Genome = {
        "width": rim.get("width", 200),
        "height": rim.get("height", 150),
        "corner": rim.get("corner_radius", 10) if rim.get("shape") == "rectangle" else 20,
        "depth": design.get("depth", 70),
        "cov_manual": int(p.get("coverage_mode") == "manual"),
        "guide": p.get("guide_fraction", 0.82),
        "cov_h": p.get("coverage_h_deg", 100),
        "cov_v": p.get("coverage_v_deg", 90),
        "os_k": p.get("os_k", 1.0),
        "term_s": p.get("term_s", 0.7),
        "term_s_hv": p.get("term_s_hv", 0.2),
        "term_n": p.get("term_n", 3.7),
        "term_q": p.get("term_q", 0.995),
        "fixed_part": design.get("morph", {}).get("fixed_part", 0),
        "rate": design.get("morph", {}).get("rate", 3),
    }
    creases = [c for c in design.get("creases", []) if c.get("amplitude_deg")][:2]
    for i in range(2):
        c = creases[i] if i < len(creases) else None
        g[f"c{i}_on"] = int(c is not None)
        g[f"c{i}_peaks"] = int(bool(c) and c.get("kind") == "peaks")
        g[f"c{i}_harm"] = (c or {}).get("harmonic", 2)
        g[f"c{i}_amp"] = (c or {}).get("amplitude_deg", 0.0)
        g[f"c{i}_sharp"] = (c or {}).get("sharpness", 1.0)
        g[f"c{i}_phase"] = (c or {}).get("phase_deg", 0.0)
    tw = design.get("crease_twist_deg", 0.0)
    g["twist_on"], g["twist"] = int(bool(tw)), tw or 0.0
    fl = design.get("flutes", {})
    g["fl_on"] = int(bool(fl.get("count")) and bool(fl.get("depth")))
    g["fl_count"] = fl.get("count") or 24
    g["fl_depth"] = fl.get("depth", -1.5) or -1.5
    g["fl_sharp"] = fl.get("sharpness", 2.0)
    g["fl_start"] = fl.get("start", 0.25)
    g["fl_end"] = fl.get("end", 0.95)
    g["fl_phase"] = fl.get("phase_deg", 0.0)
    g["rim_kind"] = RIM_KINDS.index(rim.get("shape", "rectangle")) if cfg.mode == "diverse" and rim.get("shape") in RIM_KINDS else 0
    g["exponent"] = rim.get("exponent", 4.0)
    g["fl_twist_on"], g["fl_twist"] = int(bool(fl.get("twist_deg"))), fl.get("twist_deg", 0.0)
    lb = design.get("lobes", {})
    g["lb_on"] = int(bool(lb.get("count")) and bool(lb.get("depth")))
    g["lb_count"], g["lb_depth"], g["lb_sharp"] = lb.get("count") or 4, lb.get("depth") or 6.0, lb.get("sharpness", 2.0)
    g["lb_start"], g["lb_end"], g["lb_phase"] = lb.get("start", 0.25), lb.get("end", 0.95), lb.get("phase_deg", 0.0)
    g["lb_twist_on"], g["lb_twist"] = int(bool(lb.get("twist_deg"))), lb.get("twist_deg", 0.0)
    tilt = p.get("tilt_deg", 0.0)
    g["tilt_on"], g["tilt"] = int(bool(tilt)), tilt
    if cfg.min_aspect > 0 and g["width"] < g["height"]:
        g["width"], g["height"] = g["height"], g["width"]
    return repair(g, dims, cfg)


# Below these a feature barely changes the shape, so it doesn't make a new family.
WEAK_CREASE_DEG, WEAK_TWIST_DEG, WEAK_FLUTE_MM, WEAK_LOBE_MM, WEAK_TILT_DEG = 2.0, 5.0, 0.5, 2.0, 2.0


def family(g: Genome) -> str:
    """Structural family: the noticeable crease layers (duplicates merged),
    twist and flutes."""
    parts = sorted({f"{'p' if g[f'c{i}_peaks'] else 's'}{g[f'c{i}_harm']}" for i in range(2) if g[f"c{i}_on"] and abs(g[f"c{i}_amp"]) >= WEAK_CREASE_DEG})
    key = "+".join(parts) or "plain"
    if parts and g["twist_on"] and abs(g["twist"]) >= WEAK_TWIST_DEG:
        key += "·twist"
    if g["fl_on"] and abs(g["fl_depth"]) >= WEAK_FLUTE_MM:
        key += "·flutes"
        if g.get("fl_twist_on") and abs(g["fl_twist"]) >= WEAK_TWIST_DEG:
            key += "·spiral"
    if g.get("lb_on") and abs(g["lb_depth"]) >= WEAK_LOBE_MM:
        key += f"·lobes{g['lb_count']}"
        if g.get("lb_twist_on") and abs(g["lb_twist"]) >= WEAK_TWIST_DEG:
            key += "·swirl"
    if g.get("tilt_on") and abs(g["tilt"]) >= WEAK_TILT_DEG:
        key += "·tilt"
    kind = int(g.get("rim_kind", 0))
    return key if kind == 0 else f"{RIM_KINDS[kind]}:{key}"


def active_dims(g: Genome, dims: dict[str, Dim]) -> list[str]:
    """Continuous dimensions that change the geometry for this structure."""
    kind = int(g.get("rim_kind", 0))
    out = ["width", "height", "depth", "os_k", "term_s", "term_s_hv", "term_n", "term_q", "fixed_part", "rate"]
    out += ["corner"] if kind == 0 else (["exponent"] if kind == 2 else [])
    out += ["cov_h", "cov_v"] if g["cov_manual"] else ["guide"]
    for i in range(2):
        if g[f"c{i}_on"]:
            out += [f"c{i}_harm", f"c{i}_amp", f"c{i}_sharp", f"c{i}_phase"]
    if g["twist_on"] and (g["c0_on"] or g["c1_on"]):
        out.append("twist")
    if g["fl_on"]:
        out += ["fl_count", "fl_depth", "fl_sharp", "fl_start", "fl_end", "fl_phase"]
        if g.get("fl_twist_on"):
            out.append("fl_twist")
    if g.get("lb_on"):
        out += ["lb_count", "lb_depth", "lb_sharp", "lb_start", "lb_end", "lb_phase"]
        if g.get("lb_twist_on"):
            out.append("lb_twist")
    if g.get("tilt_on"):
        out.append("tilt")
    return out


def distance(a: Genome, b: Genome, dims: dict[str, Dim]) -> float:
    """RMS normalized distance over the core dimensions and the crease/flute
    parameters both designs use, plus a fixed penalty when the structural
    family differs."""
    shared = set(active_dims(a, dims)) & set(active_dims(b, dims))
    names = [n for n, d in dims.items() if d.core] + [n for n in dims if not dims[n].core and n in shared and n[:2] in ("c0", "c1", "fl", "tw", "lb", "ti")]
    if a["cov_manual"] != b["cov_manual"]:
        names = [n for n in names if n not in ("guide", "cov_h", "cov_v")]
    elif a["cov_manual"]:
        names = [n for n in names if n != "guide"]
    else:
        names = [n for n in names if n not in ("cov_h", "cov_v")]
    sq = [(_phase_gap(a, b, n) if n.endswith("_phase") else to_u(dims[n], a[n]) - to_u(dims[n], b[n])) ** 2 for n in names]
    d = math.sqrt(sum(sq) / len(sq))
    return d + (0.25 if family(a) != family(b) else 0.0)


def phase_period(g: Genome, name: str) -> float:
    """Rotation period (degrees) of a crease / flute pattern: |cos m(θ−φ)| repeats
    every 180°/m, sign(cos m(θ−φ)) every 360°/m, flutes every 360°/count."""
    if name == "fl_phase":
        return 360.0 / max(1, g["fl_count"])
    if name == "lb_phase":
        return 360.0 / max(1, g["lb_count"])
    i = name[1]
    return (180.0 if g[f"c{i}_peaks"] else 360.0) / max(1, g[f"c{i}_harm"])


def _phase_gap(a: Genome, b: Genome, name: str) -> float:
    """Phase difference as a fraction of half a period, treating rotations by
    a whole period and mirror images (φ ↔ −φ) as the same shape."""
    if phase_period(a, name) != phase_period(b, name):
        return 1.0
    p = phase_period(a, name)

    def gap(x: float) -> float:
        x %= p
        return min(x, p - x) / (p / 2)

    return min(gap(a[name] - b[name]), gap(a[name] + b[name]))


def style(g: Genome) -> str:
    """Coarse look: plain, creases (peaks), ridges/lobes (signed), twist, flutes."""
    f = family(g)
    parts = []
    if "p" in f.split("·")[0] and f != "plain":
        parts.append("creases")
    if any(t.startswith("s") for t in f.split("·")[0].split("+")):
        parts.append("ridges")
    if "twist" in f:
        parts.append("twist")
    if "flutes" in f:
        parts.append("flutes")
    return "+".join(parts) or "plain"


# ------------------------------------------------------------- operators
class Operators:
    def __init__(self, cfg: SearchConfig, rng: random.Random):
        self.cfg = cfg
        self.rng = rng
        self.dims = {d.name: d for d in space(cfg)}

    def random(self, u: dict[str, float] | None = None) -> Genome:
        """Random genome; `u` supplies stratified coordinates for some dims."""
        r = self.rng
        g: Genome = {}
        for name, d in self.dims.items():
            x = (u or {}).get(name, r.random())
            g[name] = from_u(d, x)
        g["cov_manual"] = int(r.random() < 0.35)
        n_creases = r.choices([0, 1, 2], [0.2, 0.45, 0.35])[0]
        g["c0_on"], g["c1_on"] = int(n_creases >= 1), int(n_creases >= 2)
        for i in range(2):
            g[f"c{i}_peaks"] = int(r.random() < 0.5)
            g[f"c{i}_harm"] = r.choice([1, 2, 2, 2, 3, 4, 4, 6, 8])
            g[f"c{i}_amp"] = round(r.uniform(-12, 12) * 4) / 4
            if r.random() < 0.5:
                g[f"c{i}_phase"] = symmetric_phase(r, effective_frequency(bool(g[f"c{i}_peaks"]), g[f"c{i}_harm"]))
        g["twist_on"] = int(n_creases > 0 and r.random() < 0.4)
        g["fl_on"] = int(r.random() < 0.35)
        if g["fl_on"] and r.random() < 0.5:
            g["fl_count"] = 2 * r.randint(4, 18)
            g["fl_phase"] = 0.0
        if self.cfg.mode == "diverse":
            g["rim_kind"] = r.choice([0, 0, 1, 2])
            g["fl_twist_on"] = int(r.random() < 0.3)
            g["lb_on"] = int(r.random() < 0.5)
            g["lb_twist_on"] = int(r.random() < 0.35)
            g["tilt_on"] = int(r.random() < 0.3)
            if g["lb_on"] and r.random() < 0.5:
                g["lb_phase"] = 0.0
        else:
            g["rim_kind"] = g["fl_twist_on"] = g["lb_on"] = g["lb_twist_on"] = g["tilt_on"] = 0
        return repair(g, self.dims, self.cfg)

    def mutate(self, g: Genome, sigma: float, structural: float = 0.08) -> Genome:
        r = self.rng
        c = dict(g)
        act = active_dims(c, self.dims)
        p = max(1.0 / len(act), 0.25)
        changed = False
        for name in act:
            if r.random() < p:
                d = self.dims[name]
                if d.kind == "int":
                    c[name] = int(c[name] + r.choice([-1, 1]) * max(1, round(abs(r.gauss(0, sigma)) * (d.hi - d.lo))))
                else:
                    c[name] = from_u(d, to_u(d, c[name]) + r.gauss(0, sigma))
                changed = True
        # structure: toggle a crease layer / twist / flutes / coverage mode
        if r.random() < structural:
            toggles = ["c0_on", "c1_on", "twist_on", "fl_on", "cov_manual", "c0_peaks", "c1_peaks"]
            if self.cfg.mode == "diverse":
                toggles += ["lb_on", "lb_on", "lb_twist_on", "fl_twist_on", "tilt_on", "rim_kind"]
            which = r.choice(toggles)
            if which == "rim_kind":
                c[which] = r.choice([k for k in range(len(RIM_KINDS)) if k != c[which]])
            else:
                c[which] = 1 - c[which]
            changed = True
        # rotation: snap a crease phase onto a symmetric value now and then
        for i in range(2):
            if c[f"c{i}_on"] and r.random() < 0.05:
                c[f"c{i}_phase"] = symmetric_phase(r, effective_frequency(bool(c[f"c{i}_peaks"]), c[f"c{i}_harm"]))
                changed = True
        if not changed:
            name = r.choice(act)
            c[name] = from_u(self.dims[name], to_u(self.dims[name], c[name]) + r.gauss(0, sigma))
        return repair(c, self.dims, self.cfg)

    def crossover(self, a: Genome, b: Genome) -> Genome:
        """Uniform crossover of continuous dims (structure from `a`)."""
        c = dict(a)
        for name in active_dims(a, self.dims):
            if self.rng.random() < 0.5:
                c[name] = b[name]
        return repair(c, self.dims, self.cfg)

    def perturb(self, g: Genome) -> Genome:
        """Small random move of every continuous dimension. Rotations (crease
        and flute phase) stay put: nudging a symmetric phase only breaks the
        mirror symmetry, which changes solve cost rather than the sound."""
        c = dict(g)
        for name in active_dims(g, self.dims):
            d = self.dims[name]
            if d.kind in ("int", "bool") or name.endswith("_phase"):
                continue
            c[name] = from_u(d, to_u(d, c[name]) + self.rng.choice([-1, 1]) * self.cfg.perturb_u * self.rng.uniform(0.5, 1.0))
        return repair(c, self.dims, self.cfg)

    def polish_moves(self, g: Genome, step: float) -> list[tuple[str, Genome]]:
        out = []
        for name in active_dims(g, self.dims):
            d = self.dims[name]
            for sign in (1, -1):
                c = dict(g)
                if d.kind == "int":
                    c[name] = int(c[name] + sign)
                else:
                    c[name] = from_u(d, to_u(d, c[name]) + sign * step)
                c = repair(c, self.dims, self.cfg)
                if c != g:
                    out.append((f"{name}{'+' if sign > 0 else '-'}", c))
        return out

    def lhs(self, n: int) -> list[Genome]:
        names = [k for k, d in self.dims.items() if d.kind not in ("bool",)]
        cols = {}
        for name in names:
            perm = list(range(n))
            self.rng.shuffle(perm)
            cols[name] = [(perm[i] + self.rng.random()) / n for i in range(n)]
        return [self.random({k: cols[k][i] for k in names}) for i in range(n)]


def screen(design: dict, cfg: SearchConfig) -> tuple[bool, str, dict | None]:
    """Instant geometry checks (horn-cli, a few ms): reject invalid, pinched or
    razor-sharp shapes and anything over the cabinet cut-out."""
    try:
        rep = geometry.check(design)
    except geometry.GeometryError as exc:
        return False, f"invalid: {exc}", None
    codes = {f["code"] for f in rep["findings"] if f["level"] in ("warn", "error")}
    for bad in ("invalid", "pinch", "sharp_crease"):
        if bad in codes:
            return False, bad, rep
    pw, ph = rep["plate_size_mm"]
    if pw > cfg.max_plate_w + 0.5 or ph > cfg.max_plate_h + 0.5:
        return False, "plate", rep
    if cfg.min_aspect > 0 and pw <= ph:
        return False, "aspect", rep
    return True, "", rep


# ------------------------------------------------------------- descriptors
RELIEF_BINS = [0.75, 2.0, 4.0, 7.0]  # mm RMS
HARMONIC_BINS = [(0, 0), (1, 2), (3, 4), (5, 6), (7, 10), (11, 99)]
PROPORTION_BINS = [0.35, 0.55]  # depth / sqrt(W·H)
ASPECT_BINS = [0.95, 1.15]  # W / H


def _bin(x: float, edges: list[float]) -> int:
    return sum(x >= e for e in edges)


def descriptors(g: Genome, shape: dict) -> dict:
    """How a design looks, from its sampled wall (horn-cli `wg check`):
    relief size, the dominant number of lobes/creases around the wall,
    twist, top/bottom asymmetry, rim kind, proportions. `cell` is the
    MAP-Elites archive cell."""
    relief = np.asarray(shape["relief"], float)
    rms = float(shape["relief_rms_mm"])
    spec = np.abs(np.fft.rfft(relief[4]))  # t = 0.75
    harm = int(np.argmax(spec[1:]) + 1) if rms >= RELIEF_BINS[0] else 0
    twisted = any(
        g.get(on) and abs(g.get(v, 0)) >= WEAK_TWIST_DEG
        for on, v in (("twist_on", "twist"), ("fl_twist_on", "fl_twist"), ("lb_twist_on", "lb_twist"))
    ) and rms >= RELIEF_BINS[0]
    tilted = bool(g.get("tilt_on")) and abs(g.get("tilt", 0)) >= WEAK_TILT_DEG
    prop = g["depth"] / math.sqrt(g["width"] * g["height"])
    aspect = g["width"] / g["height"]
    hb = next(i for i, (lo, hi) in enumerate(HARMONIC_BINS) if lo <= harm <= hi)
    cell = [_bin(rms, RELIEF_BINS), hb, int(twisted), int(tilted), int(g.get("rim_kind", 0)), _bin(prop, PROPORTION_BINS), _bin(aspect, ASPECT_BINS)]
    return {"relief_rms_mm": round(rms, 2), "relief_max_mm": round(float(shape["relief_max_mm"]), 2), "harmonic": harm, "twisted": twisted,
            "tilted": tilted, "proportion": round(prop, 3), "aspect": round(aspect, 3), "cell": cell}


def shape_features(g: Genome, shape: dict) -> np.ndarray:
    """Vector for "how different do two designs look": the wall radius grid
    normalized by the mean mouth radius (shape regardless of size), plus
    size and proportions."""
    r = np.asarray(shape["r"], float)
    scale = float(np.mean(r[-1])) or 1.0
    size = [math.log(g["width"]), math.log(g["height"]), math.log(g["depth"])]
    return np.concatenate([(r / scale).ravel(), 0.6 * np.asarray(size)])


def shape_distance(a: np.ndarray, b: np.ndarray, n_theta: int = 36) -> float:
    """RMS feature difference; a design and its mirror images look the same."""
    grid_a, grid_b = a[:-3].reshape(-1, n_theta), b[:-3].reshape(-1, n_theta)
    idx = np.arange(n_theta)
    best = np.inf
    for perm in (idx, (-idx) % n_theta, (n_theta // 2 - idx) % n_theta, (n_theta // 2 + idx) % n_theta):
        d = np.sqrt(np.mean((grid_a - grid_b[:, perm]) ** 2))
        best = min(best, d)
    return float(best + np.sqrt(np.mean((a[-3:] - b[-3:]) ** 2)))


# ------------------------------------------------------------- evaluation
@dataclass(order=True)
class Task:
    prio: float
    seq: int
    kind: str = field(compare=False)  # seed | evo | polish | confirm | perturb
    tier: str = field(compare=False)
    genome: Genome = field(compare=False)
    design: dict = field(compare=False)
    sym: str = field(compare=False, default="xy")
    parent: int | None = field(compare=False, default=None)
    group: int | None = field(compare=False, default=None)  # confirmation group (quick eval id)
    note: str = field(compare=False, default="")
    desc: dict | None = field(compare=False, default=None)  # shape descriptors (diverse mode)


PRIO = {"validate": 0, "confirm": 0, "perturb": 0, "polish": 1, "evo": 2, "seed": 3}
# queue class per task kind: confirmations first, then polish and exploration
# share the slots (so coordinate polishing can't starve breadth)
QCLASS = {"validate": "hi", "confirm": "hi", "perturb": "hi", "polish": "mid", "evo": "lo", "seed": "lo"}


def summarize(analysis: dict) -> dict:
    """The parts of an analysis worth keeping per evaluation."""
    return {"score": analysis["score"], "sub": {k: round(v, 4) for k, v in analysis["subscores"].items()}}


def detail(analysis: dict) -> dict:
    """Plot/table data kept for Full-tier solves (feeds the gallery)."""
    f = np.asarray(analysis["freqs"])
    di = np.asarray(analysis["spin"]["spdi"])
    band = (f >= 2000) & (f <= 10000)
    res = analysis.get("mesh_resolution") or {}
    return {
        "freqs": [round(x, 1) for x in analysis["freqs"]],
        "beamwidth_h": [round(x, 1) for x in analysis["beamwidth_h"]],
        "beamwidth_v": [round(x, 1) for x in analysis["beamwidth_v"]],
        "median_bw": [round(x, 1) for x in analysis["median_beamwidth"]],
        "pattern_control_hz": [round(x) for x in analysis["pattern_control_hz"]],
        "lobing_db": round(float(analysis["lobing_db"]), 3),
        "onaxis_dip_db": round(float(analysis["onaxis_dip_db"]), 3),
        "di_2_10k_db": round(float(np.mean(di[band])), 2) if band.any() else None,
        "spdi": [round(x, 2) for x in analysis["spin"]["spdi"]],
        "notes_good": analysis["notes_good"],
        "notes_bad": [n for n in analysis["notes_bad"] if not n.startswith("Mesh underresolved")],
        "underresolved": bool(res.get("underresolved")),
    }


class Evaluator:
    """Runs tasks on solver slots. Each slot has its own JobManager queue, so
    slots solve concurrently; several slots may share one backend object."""

    def __init__(self, backends: dict, slots: dict[str, str]):
        from .jobs import JobManager

        # slot name -> backend object (JobManager keys queues by name)
        self.slots = slots
        self.mgr = JobManager({s: backends[b] for s, b in slots.items()})
        self.backends = backends

    def run(self, task: Task, slot: str) -> dict:
        t0 = time.time()
        job = self.mgr.submit(task.design, task.tier, slot, supersede=False)
        while job.state not in ("done", "error", "cancelled"):
            time.sleep(0.05)
        self.mgr.jobs.pop(job.id, None)
        out = {"slot": slot, "wall_s": round(time.time() - t0, 2), "cached": job.cached}
        if job.state != "done" or job.analysis is None:
            out["error"] = job.error or job.state
            return out
        out.update(summarize(job.analysis))
        mesh = next((e.get("summary") for e in job.events if e["type"] == "mesh"), None) or {}
        out["triangles"] = mesh.get("triangles")
        if task.tier in ("full", "fine"):
            out["detail"] = detail(job.analysis)
        return out


# ------------------------------------------------------------------ search
@dataclass
class Record:
    id: int
    kind: str
    tier: str
    family: str
    genome: Genome
    design: dict
    sym: str
    parent: int | None
    group: int | None
    note: str
    t: float
    score: float | None = None
    sub: dict | None = None
    slot: str = ""
    wall_s: float = 0.0
    cached: bool = False
    triangles: int | None = None
    detail: dict | None = None
    error: str | None = None
    desc: dict | None = None


class Search:
    def __init__(self, label: str, evaluator: Evaluator | None, cfg: SearchConfig, spend=lambda: 0.0, budget_usd: float = 25.0,
                 hours: float = 12.0, max_evals: int | None = None, progress=print, solver: str = ""):
        self.label = label
        self.cfg = cfg
        self.ev = evaluator
        self.rng = random.Random(cfg.seed)
        self.ops = Operators(cfg, self.rng)
        self.dims = self.ops.dims
        self.dir = SEARCH_DIR / label
        self.dir.mkdir(parents=True, exist_ok=True)
        self.spend = spend
        self.budget = budget_usd
        self.hours = hours
        self.max_evals = max_evals
        self.progress = progress
        self.solver = solver

        self.records: list[Record] = []
        self.seen: set[tuple[str, str]] = set()
        self.elites: dict[str, list[tuple[float, int]]] = {}  # family -> [(score, rec id)] best first
        self.sigma: dict[str, float] = {}
        self.polished: set[int] = set()
        self.groups: dict[int, dict] = {}  # quick rec id -> {"full": id, "perturb": [ids]}
        self.accepted: dict[int, dict] = {}  # quick rec id -> verdict
        self.rejected = 0
        self.reject_why: dict[str, int] = {}
        self.queues: dict[str, list[Task]] = {"hi": [], "mid": [], "lo": []}
        self.top_scores: list[float] = []  # best quick scores (min-heap of polish_top)
        self.sel_sig: tuple = ()
        self.sel_changed = time.time()
        self.qlock = threading.Condition()
        self.results: list[tuple[Task, dict]] = []
        self.rlock = threading.Lock()
        self.seq = itertools.count()
        self.in_flight = 0
        self.stop = threading.Event()
        self.t0 = time.time()
        self.seed_left: list[Genome] = []
        self.log_f = None
        self.fails: dict[str, int] = {}
        self._sel_cache: tuple = (None, [])
        self._sel_time = 0.0
        self._n_fine = 0
        self.groups_by_family: dict[str, list[int]] = {}
        self.cells: dict[tuple, tuple[float, int]] = {}  # diverse mode: cell -> (best quick score, record id)
        self.cell_confirmed: dict[tuple, float] = {}
        self._features: dict[int, np.ndarray] = {}

    # ------------------------------------------------------------ persistence
    def _append(self, rec: Record) -> None:
        if self.log_f is None:
            self.log_f = open(self.dir / "evals.jsonl", "a")
        self.log_f.write(json.dumps(asdict(rec)) + "\n")
        self.log_f.flush()

    def load(self) -> None:
        path = self.dir / "evals.jsonl"
        if not path.exists():
            return
        for line in path.read_text().splitlines():
            try:
                rec = Record(**json.loads(line))
            except (json.JSONDecodeError, TypeError):
                continue
            rec.genome = fill(rec.genome, self.dims)
            rec.family = family(rec.genome)  # family rules may have changed since
            self.records.append(rec)
            self.seen.add((geometry.design_hash(rec.design), rec.tier))
        # replay bookkeeping
        for rec in self.records:
            self._account(rec, replay=True)
        for gid in self.groups:
            d = self.records[gid].desc
            if d is not None:
                cell = tuple(d["cell"])
                self.cell_confirmed[cell] = max(self.cell_confirmed.get(cell, -1.0), self.records[gid].score or 0)
        self.progress(f"resumed {len(self.records)} evaluations, {len(self.accepted)} accepted")

    def load_if_needed(self) -> None:
        if not self.records:
            self.load()

    def save_state(self) -> None:
        sel = self.selection()
        state = {
            "label": self.label,
            "solver": self.solver,
            "config": asdict(self.cfg),
            "updated": time.time(),
            "evals": len(self.records),
            "rejected": self.rejected,
            "reject_why": self.reject_why,
            "spent_usd": round(self.spend(), 2),
            "elapsed_s": round(time.time() - self.t0),
            "families": {f: {"best": e[0][0], "n": len(e), "sigma": round(self.sigma.get(f, 0.1), 3)} for f, e in sorted(self.elites.items(), key=lambda kv: -kv[1][0][0])},
            "accepted": self.accepted,
            "selected": sel,
        }
        tmp = self.dir / "state.json.tmp"
        tmp.write_text(json.dumps(state, indent=1))
        tmp.rename(self.dir / "state.json")

    # ------------------------------------------------------------ scheduling
    def push(self, task: Task) -> bool:
        key = (geometry.design_hash(task.design), task.tier)
        if key in self.seen:
            return False
        ok, why, rep = screen(task.design, self.cfg)
        if not ok:
            self.rejected += 1
            self.reject_why[why.split(":")[0]] = self.reject_why.get(why.split(":")[0], 0) + 1
            return False
        self.seen.add(key)
        task.sym = rep["symmetry"]
        if self.cfg.mode == "diverse" and task.desc is None:
            task.desc = descriptors(task.genome, rep["shape"])
        with self.qlock:
            heapq.heappush(self.queues[QCLASS[task.kind]], task)
            self.qlock.notify()
        return True

    @property
    def queued(self) -> int:
        return sum(len(q) for q in self.queues.values())

    def _pop(self) -> Task:
        q = self.queues
        if q["hi"]:
            return heapq.heappop(q["hi"])
        if q["mid"] and (not q["lo"] or self.rng.random() < 0.5):
            return heapq.heappop(q["mid"])
        return heapq.heappop(q["lo"])

    def task(self, kind: str, genome: Genome, tier: str = "quick", **kw) -> Task:
        return Task(PRIO[kind] + self.rng.random() * 0.1, next(self.seq), kind, tier, genome, decode(genome), **kw)

    def _slot_loop(self, slot: str) -> None:
        backend = self.ev.backends[self.ev.slots[slot]]
        while not self.stop.is_set():
            if getattr(backend, "state", "ready") != "ready":
                time.sleep(2)  # pod still booting (or being replaced)
                continue
            with self.qlock:
                while not self.queued and not self.stop.is_set():
                    self.qlock.wait(0.5)
                if self.stop.is_set():
                    return
                task = self._pop()
                self.in_flight += 1
            try:
                out = self.ev.run(task, slot)
            except Exception as exc:  # keep the slot alive
                log.exception("slot %s failed", slot)
                out = {"slot": slot, "error": str(exc)[:300]}
                time.sleep(2)
            if out.get("error"):
                fails = self.fails[slot] = self.fails.get(slot, 0) + 1
                if fails >= 5 and hasattr(backend, "state"):
                    log.warning("slot %s: %d consecutive failures; marking its pod as failed", slot, fails)
                    backend.state, backend.message = "error", f"{fails} consecutive solve failures: {out['error']}"
                    self.fails[slot] = 0
                if "retry" not in task.note:
                    # infrastructure hiccup: run it again elsewhere, don't record
                    task.note += " retry"
                    with self.qlock:
                        heapq.heappush(self.queues[QCLASS[task.kind]], task)
                        self.in_flight -= 1
                        self.qlock.notify()
                    continue
            else:
                self.fails[slot] = 0
            with self.rlock:
                self.results.append((task, out))
            with self.qlock:
                self.in_flight -= 1

    # ------------------------------------------------------------ bookkeeping
    def _record(self, task: Task, out: dict) -> Record:
        rec = Record(
            id=len(self.records), kind=task.kind, tier=task.tier, family=family(task.genome), genome=task.genome, design=task.design,
            sym=task.sym, parent=task.parent, group=task.group, note=task.note, t=round(time.time() - self.t0, 1),
            score=out.get("score"), sub=out.get("sub"), slot=out.get("slot", ""), wall_s=out.get("wall_s", 0.0), cached=out.get("cached", False),
            triangles=out.get("triangles"), detail=out.get("detail"), error=out.get("error"), desc=task.desc,
        )
        self.records.append(rec)
        self._append(rec)
        return rec

    def _account(self, rec: Record, replay: bool = False) -> None:
        if rec.score is None:
            return
        if rec.kind == "validate":
            v = self.accepted.get(rec.group)
            if v is not None:
                v["fine"], v["fine_id"] = rec.score, rec.id
                v["fine_ok"] = rec.score >= self.cfg.target and abs(rec.score - v["full"]) <= self.cfg.max_tier_gap
                self._n_fine += 1
            return
        if rec.kind in ("confirm", "perturb"):
            if rec.group not in self.groups:
                self.groups_by_family.setdefault(family(self.records[rec.group].genome), []).append(rec.group)
            g = self.groups.setdefault(rec.group, {"full": None, "perturb": [], "n_perturb": self.cfg.n_perturb})
            if rec.kind == "confirm":
                g["full"] = rec.id
                if rec.note.startswith("np="):
                    g["n_perturb"] = int(rec.note[3:].split()[0])
            else:
                g["perturb"].append(rec.id)
            self._judge(rec.group)
            return
        fam = rec.family
        el = self.elites.setdefault(fam, [])
        prev_best = el[0][0] if el else -1
        parent = self.records[rec.parent] if rec.parent is not None and rec.parent < len(self.records) else None
        if rec.kind == "evo" and parent is not None and parent.score is not None and parent.family == fam:
            s = self.sigma.get(fam, 0.1)
            s *= math.exp(1 / 3) if rec.score > parent.score + 0.2 else math.exp(-1 / 12)
            self.sigma[fam] = min(0.3, max(0.01, s))
        el.append((rec.score, rec.id))
        el.sort(key=lambda x: -x[0])
        del el[10:]
        if self.cfg.mode == "diverse":
            self._account_cell(rec, replay)
            return
        top = self.top_scores
        if len(top) < self.cfg.polish_top:
            heapq.heappush(top, rec.score)
        elif rec.score > top[0]:
            heapq.heapreplace(top, rec.score)
        if replay:
            if rec.kind == "polish" and rec.parent is not None:
                self.polished.add(rec.parent)
            return
        in_top = len(top) < self.cfg.polish_top or rec.score >= top[0]
        if rec.score > prev_best and rec.score >= self.cfg.polish_from and in_top and rec.id not in self.polished:
            self.polished.add(rec.id)
            step = 0.04 if rec.score < self.cfg.confirm_from else 0.02
            for note, c in self.ops.polish_moves(rec.genome, step):
                t = self.task("polish", c, parent=rec.id, note=note)
                t.prio = 1 - rec.score / 100  # polish the best parents first
                self.push(t)
        if (
            rec.score >= self.cfg.confirm_from
            and rec.score >= max(prev_best, rec.score) - self.cfg.confirm_window
            and rec.id not in self.groups
            and not self._near_confirmed(rec)
        ):
            self._confirm(rec)

    def _account_cell(self, rec: Record, replay: bool) -> None:
        """MAP-Elites: keep the best design per shape cell; confirm new cell
        bests that clear the floor (unless the cell already has a confirmed
        design about as good)."""
        if rec.desc is None:
            return
        cell = tuple(rec.desc["cell"])
        cur = self.cells.get(cell)
        if cur is not None and rec.score <= cur[0]:
            return
        self.cells[cell] = (rec.score, rec.id)
        if replay or rec.score < self.cfg.confirm_from or rec.id in self.groups:
            return
        if self.cell_confirmed.get(cell, -1.0) >= rec.score - 1.0:
            return
        self.cell_confirmed[cell] = rec.score
        self._confirm(rec)

    def _near_confirmed(self, rec: Record) -> bool:
        """Skip confirming a near-copy of an already confirmed design unless it
        is clearly better."""
        for gid in self.groups_by_family.get(rec.family, ()):
            other = self.records[gid]
            if distance(rec.genome, other.genome, self.dims) < 0.5 * self.cfg.min_distance and rec.score < (other.score or 0) + 1.0:
                return True
        return False

    def _confirm(self, rec: Record) -> None:
        self.groups[rec.id] = {"full": None, "perturb": []}
        self.groups_by_family.setdefault(rec.family, []).append(rec.id)
        n = 0
        for _ in range(self.cfg.n_perturb * 4):
            if n >= self.cfg.n_perturb:
                break
            if self.push(self.task("perturb", self.ops.perturb(rec.genome), parent=rec.id, group=rec.id)):
                n += 1
        self.groups[rec.id]["n_perturb"] = n
        # the confirm record carries the perturbation count, for resume
        t = self.task("confirm", rec.genome, tier="full", parent=rec.id, group=rec.id, note=f"np={n}")
        t.design = rec.design
        if not self.push(t):
            # already solved on Full (e.g. resumed): find it
            h = geometry.design_hash(rec.design)
            for r in self.records:
                if r.tier == "full" and r.score is not None and geometry.design_hash(r.design) == h:
                    self.groups[rec.id]["full"] = r.id
            self._judge(rec.id)

    def _judge(self, gid: int) -> None:
        g = self.groups.get(gid)
        if not g or g["full"] is None or len(g["perturb"]) < g.get("n_perturb", self.cfg.n_perturb):
            return
        quick = self.records[gid]
        full = self.records[g["full"]]
        pert = [self.records[i].score for i in g["perturb"] if self.records[i].score is not None]
        med = float(np.median(pert)) if pert else 0.0
        ok = (
            full.score >= self.cfg.target
            and abs(quick.score - full.score) <= self.cfg.max_tier_gap
            and med >= self.cfg.target - self.cfg.robust_margin
        )
        verdict = {"quick": quick.score, "full": full.score, "full_id": full.id, "perturb_median": round(med, 1), "perturb": pert, "family": quick.family, "ok": ok}
        g["verdict"] = verdict
        if ok:
            self.accepted[gid] = verdict

    def rank_score(self, gid: int) -> float:
        v = self.accepted[gid]
        return v["fine"] if v.get("fine") is not None else v["full"]

    def selection(self, want: int | None = None, require_fine: bool | None = None, fresh: bool = False) -> list[int]:
        """Greedy by score (fine-mesh score once validated), skipping near-
        duplicates and capping picks per family and per style. With
        validation on, designs that failed the fine check are skipped and
        unvalidated ones still count (they are what gets validated next)."""
        want = want or self.cfg.want
        key = (len(self.accepted), self._n_fine, want, require_fine)
        if self._sel_cache[0] == key:
            return list(self._sel_cache[1])
        if self.cfg.mode == "diverse":
            # farthest-point picks over thousands of accepted designs take a
            # while; during the search a selection up to a minute old will do
            if not fresh and self._sel_cache[0] is not None and self._sel_cache[0][2:] == key[2:] and time.time() - self._sel_time < 60:
                return list(self._sel_cache[1])
            out = self._selection_diverse(want, require_fine)
            self._sel_cache, self._sel_time = (key, out), time.time()
            return list(out)
        out: list[int] = []
        per_fam: dict[str, int] = {}
        per_style: dict[str, int] = {}
        for gid in sorted(self.accepted, key=lambda g: -self.rank_score(g)):
            v = self.accepted[gid]
            if v.get("fine_ok") is False:
                continue
            if require_fine and v.get("fine_ok") is not True:
                continue
            g = self.records[gid].genome
            fam, sty = family(g), style(g)
            if per_fam.get(fam, 0) >= self.cfg.max_per_family or per_style.get(sty, 0) >= self.cfg.max_per_style:
                continue
            if all(distance(g, self.records[o].genome, self.dims) >= self.cfg.min_distance for o in out):
                out.append(gid)
                per_fam[fam] = per_fam.get(fam, 0) + 1
                per_style[sty] = per_style.get(sty, 0) + 1
                if len(out) >= want:
                    break
        self._sel_cache = (key, out)
        return list(out)

    def features(self, gid: int) -> np.ndarray:
        if gid not in self._features:
            rec = self.records[gid]
            self._features[gid] = shape_features(rec.genome, geometry.check(rec.design)["shape"])
        return self._features[gid]

    def _selection_diverse(self, want: int, require_fine: bool | None) -> list[int]:
        """Farthest-point sampling over how the designs look: start from the
        best score, then repeatedly add the accepted design farthest from
        everything picked so far (a small score bonus breaks near-ties)."""
        cands = [g for g, v in self.accepted.items() if v.get("fine_ok") is not False and (not require_fine or v.get("fine_ok") is True)]
        if not cands:
            return []
        out = [max(cands, key=self.rank_score)]
        near = {g: shape_distance(self.features(g), self.features(out[0])) for g in cands}
        while len(out) < want:
            rest = [g for g in cands if g not in out]
            if not rest:
                break
            nxt = max(rest, key=lambda g: near[g] + 0.002 * (self.rank_score(g) - self.cfg.target))
            if near[nxt] <= 1e-6:
                break
            out.append(nxt)
            f = self.features(nxt)
            for g in rest:
                near[g] = min(near[g], shape_distance(self.features(g), f))
        return out

    # ------------------------------------------------------------ generation
    def _seeds(self) -> list[Genome]:
        out = []
        for p in geometry.presets():
            if p.get("mount", {}).get("mode") != "baffle":
                continue
            try:
                out.append(encode(p, self.dims, self.cfg))
            except (KeyError, TypeError):
                continue
        return out + self.ops.lhs(self.cfg.n_seed)

    def _pick_parent(self) -> Record | None:
        fams = [(f, e) for f, e in self.elites.items() if e and e[0][0] >= 50]
        if not fams:
            return None
        r = self.rng
        if r.random() < 0.25:
            f, e = r.choice(fams)
        else:
            best = max(e[0][0] for _, e in fams)
            w = [math.exp((e[0][0] - best) / 2.0) for _, e in fams]
            f, e = r.choices(fams, w)[0]
        k = min(len(e), 3)
        cand = r.sample(e[: max(k, min(len(e), 6))], k)
        return self.records[max(cand)[1]]

    def generate(self) -> None:
        """Top the queue up so every slot stays busy."""
        n_slots = len(self.ev.slots) if self.ev else 1
        tries = 0
        if self.cfg.mode == "diverse":
            return self._generate_diverse(n_slots)
        while len(self.queues["lo"]) < 2 * n_slots + 2 and tries < 50 and not self.stop.is_set():
            tries += 1
            if self.seed_left:
                self.push(self.task("seed", self.seed_left.pop()))
                continue
            parent = self._pick_parent()
            if parent is None or self.rng.random() < 0.08:
                self.push(self.task("seed", self.ops.random(), note="random"))
                continue
            fam = parent.family
            sigma = self.sigma.get(fam, 0.1)
            if self.rng.random() < 0.2 and len(self.elites[fam]) > 1:
                other = self.records[self.rng.choice(self.elites[fam][:5])[1]]
                child = self.ops.mutate(self.ops.crossover(parent.genome, other.genome), sigma * 0.5, structural=0.0)
                note = f"x{other.id}"
            else:
                child = self.ops.mutate(parent.genome, sigma)
                note = f"σ{sigma:.2f}"
            self.push(self.task("evo", child, parent=parent.id, note=note))

    def _generate_diverse(self, n_slots: int) -> None:
        """MAP-Elites: mutate the elite of a random occupied cell. Some
        children are bold (big steps, structural changes) to reach new cells;
        some are small steps from elites near the floor, to lift them over it."""
        r, floor = self.rng, self.cfg.target
        tries = 0
        while len(self.queues["lo"]) < 2 * n_slots + 2 and tries < 50 and not self.stop.is_set():
            tries += 1
            if self.seed_left:
                self.push(self.task("seed", self.seed_left.pop()))
                continue
            x = r.random()
            if x < 0.1 or not self.cells:
                self.push(self.task("seed", self.ops.random(), note="random"))
                continue
            occupied = list(self.cells.values())
            if x < 0.4:
                pool = [c for c in occupied if floor - 6 <= c[0] < floor + 4] or occupied
                sigma, structural, note = 0.04, 0.03, "lift"
            else:
                pool = [c for c in occupied if c[0] >= 55] or occupied
                sigma, structural, note = 0.12, 0.2, "explore"
            parent = self.records[r.choice(pool)[1]]
            self.push(self.task("evo", self.ops.mutate(parent.genome, sigma, structural), parent=parent.id, note=note))

    # ------------------------------------------------------------------ run
    def done_reason(self) -> str | None:
        sel = self.selection()
        sig = tuple(sel)
        if sig != self.sel_sig:
            self.sel_sig, self.sel_changed = sig, time.time()
        if (
            len(sel) >= self.cfg.want
            and time.time() - self.t0 >= self.cfg.min_hours * 3600
            and time.time() - self.sel_changed >= self.cfg.stall_minutes * 60
        ):
            return f"{self.cfg.want} distinct designs accepted; top {self.cfg.want} unchanged for {self.cfg.stall_minutes:g} min"
        if self.spend() >= self.budget:
            return f"budget ${self.budget:.0f} reached"
        if time.time() - self.t0 > self.hours * 3600:
            return f"time cap {self.hours} h reached"
        if self.max_evals is not None and len(self.records) >= self.max_evals:
            return f"{self.max_evals} evaluations"
        return None

    def status_line(self) -> str:
        el = time.time() - self.t0
        n = len(self.records)
        recent = [r for r in self.records if r.t > el - 300 and not r.cached]
        rate = len(recent) / min(5.0, max(el / 60, 1e-9))
        best = sorted(((e[0][0], f) for f, e in self.elites.items() if e), reverse=True)[:4]
        nq = sum(1 for r in self.records if r.tier == "quick" and r.kind not in ("perturb",) and (r.score or 0) >= self.cfg.confirm_from)
        return (
            f"[{el / 60:6.1f} min] evals {n} ({rate:.0f}/min) rejected {self.rejected} · queue {len(self.queues['hi'])}/{len(self.queues['mid'])}/{len(self.queues['lo'])} · ≥{self.cfg.confirm_from:g} {nq} · "
            f"accepted {len(self.accepted)} · selected {len(self.selection())}/{self.cfg.want} · ${self.spend():.2f} · "
            + (f"cells {len(self.cells)} (≥{self.cfg.target:g}: {sum(1 for c in self.cells.values() if c[0] >= self.cfg.target)}) · " if self.cfg.mode == "diverse" else "")
            + " ".join(f"{f}:{s:.1f}" for s, f in best)
        )

    def run(self) -> str:
        self.load()
        if not self.records:
            self.seed_left = self._seeds()
            self.rng.shuffle(self.seed_left)
        else:
            # resume: re-confirm unfinished groups
            for gid, g in list(self.groups.items()):
                if gid not in self.accepted and "verdict" not in g:
                    del self.groups[gid]
                    self._confirm(self.records[gid])
            # and keep sampling the seeds that were never reached
            done = {geometry.design_hash(r.design) for r in self.records}
            self.seed_left = [g for g in self._seeds() if geometry.design_hash(decode(g)) not in done]
            self.rng.shuffle(self.seed_left)
            self.rng.seed(self.cfg.seed + len(self.records))
        threads = [threading.Thread(target=self._slot_loop, args=(s,), daemon=True, name=f"slot-{s}") for s in self.ev.slots]
        for t in threads:
            t.start()
        last_print = last_save = 0.0
        reason = None
        try:
            while True:
                with self.rlock:
                    batch, self.results = self.results, []
                for task, out in batch:
                    rec = self._record(task, out)
                    self._account(rec)
                reason = self.done_reason()
                if reason:
                    break
                self.generate()
                now = time.time()
                if now - last_print > 30:
                    self.progress(self.status_line())
                    last_print = now
                if now - last_save > 60:
                    self.save_state()
                    last_save = now
                time.sleep(0.05)
        except KeyboardInterrupt:
            reason = "interrupted"
        finally:
            self.stop.set()
            with self.qlock:
                self.qlock.notify_all()
            self.save_state()
            self.progress(self.status_line())
            self.progress(f"stopped: {reason}")
        return reason or "stopped"


def _validate_loop(self: Search) -> str:
    """Refined-mesh check of the finalists: solve the current selection on the
    fine tier; designs whose fine score misses the target (or disagrees with
    Full) drop out and the next candidates are checked, until the top `want`
    have all passed or no candidates are left."""
    self.stop.clear()
    threads = [threading.Thread(target=self._slot_loop, args=(s,), daemon=True, name=f"val-{s}") for s in self.ev.slots]
    for t in threads:
        t.start()
    pending: set[int] = set()
    reason = "no candidates left"
    last = 0.0
    try:
        while True:
            with self.rlock:
                batch, self.results = self.results, []
            for task, out in batch:
                rec = self._record(task, out)
                self._account(rec)
                pending.discard(task.group)
                if rec.score is None and task.group in self.accepted:
                    # a fine solve that keeps failing (e.g. GPU memory) can't validate
                    self.accepted[task.group].update(fine_ok=False, fine_error=rec.error)
                    self._n_fine += 1
            sel = self.selection(fresh=True)
            todo = [g for g in sel if self.accepted[g].get("fine") is None and g not in pending]
            for gid in todo:
                q = self.records[gid]
                t = Task(0.0, next(self.seq), "validate", "fine", q.genome, q.design, sym=q.sym, parent=gid, group=gid)
                key = (geometry.design_hash(t.design), "fine")
                if key in self.seen:
                    continue
                self.seen.add(key)
                with self.qlock:
                    heapq.heappush(self.queues["hi"], t)
                    self.qlock.notify()
                pending.add(gid)
            if not pending and all(self.accepted[g].get("fine") is not None for g in sel):
                reason = f"{len(sel)} finalists validated on the fine mesh"
                break
            if self.spend() >= self.budget:
                reason = f"budget ${self.budget:.0f} reached"
                break
            if time.time() - last > 30:
                done = sum(1 for v in self.accepted.values() if v.get("fine") is not None)
                passed = sum(1 for v in self.accepted.values() if v.get("fine_ok"))
                self.progress(f"[validate] checked {done}, passed {passed}, pending {len(pending)} · ${self.spend():.2f}")
                last = time.time()
            time.sleep(0.2)
    except KeyboardInterrupt:
        reason = "interrupted"
    finally:
        self.stop.set()
        with self.qlock:
            self.qlock.notify_all()
        self.save_state()
    self.progress(f"validation: {reason}")
    return reason


Search.validate_loop = _validate_loop  # type: ignore[attr-defined]


# ------------------------------------------------------------------ pods
class PodPool:
    """N independent RunPod GPU pods (`waveopt-search-<i>`), with a spend
    meter and guaranteed teardown."""

    def __init__(self, n: int, pod_workers: int, max_hours: float, progress=print):
        from .runpod.client import RunPodClient
        from .runpod.session import CloudBackend, CloudConfig

        self.client = RunPodClient()
        self.progress = progress
        self.backends = []
        for i in range(n):
            cfg = CloudConfig(max_hours=max_hours, pod_workers=pod_workers, idle_minutes=20)
            self.backends.append(CloudBackend(self.client, cfg, instance=f"search-{i}"))
        self.retries: dict[int, int] = {}
        self.t_start = time.time()

    def start(self) -> None:
        first = self.backends[0]
        if first.cfg.use_volume:
            first._ensure_volume()
            for b in self.backends[1:]:
                b.st.volume_id, b.st.datacenter = first.st.volume_id, first.st.datacenter
                b.st.save()
        for b in self.backends:
            b.start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        while True:
            time.sleep(10)
            for i, b in enumerate(self.backends):
                if b.state == "ready" and b.st.pod_id and not b.st.cost_per_hr:
                    try:
                        pod = self.client.pod(b.st.pod_id) or {}
                        b.st.cost_per_hr = pod.get("costPerHr") or pod.get("adjustedCostPerHr")
                        for h in b.st.history:
                            if h.get("pod") == b.st.pod_id:
                                h["cost_per_hr"] = b.st.cost_per_hr
                        b.st.save()
                    except Exception:
                        pass
                if b.state == "error" and self.retries.get(i, 0) < 2:
                    self.retries[i] = self.retries.get(i, 0) + 1
                    # first failure may be volume multi-attach / GPU stock in
                    # the volume's datacenter: fall back to any datacenter
                    self.progress(f"pod {i}: {b.message[:160]}; replacing it (without the shared volume)")
                    if b.st.pod_id:
                        b.stop()
                    b.cfg.use_volume = False
                    b.state = "stopped"
                    b.start()

    def spent(self) -> float:
        total = 0.0
        now = time.time()
        for b in self.backends:
            for h in b.st.history:
                if h.get("start", 0) < self.t_start - 1:
                    continue
                rate = h.get("cost_per_hr") or b.st.cost_per_hr or 0.8
                total += ((h.get("end") or (now if b.st.pod_id == h.get("pod") else h["start"])) - h["start"]) / 3600 * rate
        return total

    def ready(self) -> list[int]:
        return [i for i, b in enumerate(self.backends) if b.state == "ready"]

    def stop(self) -> None:
        for b in self.backends:
            try:
                b.stop()
            except Exception as exc:  # pragma: no cover
                log.warning("stop failed: %s", exc)
        # belt and braces: nothing named waveopt-search-* may survive
        for p in self.client.pods():
            if p.get("name", "").startswith("waveopt-search-"):
                try:
                    self.client.delete_pod(p["id"])
                except Exception as exc:  # pragma: no cover
                    log.warning("delete %s failed: %s", p["id"], exc)


# ------------------------------------------------------------------ CLI
BLOB_SEARCH = "waveopt/search/"
UPLOAD_TYPES = {".stl": "model/stl", ".json": "application/json", ".html": "text/html", ".jsonl": "application/x-ndjson"}


def upload(label: str, progress=print) -> list[str]:
    """Copy a search's gallery, STLs, design JSONs, state and evaluation log
    to the private blob store under waveopt/search/<label>/."""
    from . import blob

    root = SEARCH_DIR / label
    files = [root / "gallery.html", root / "state.json", root / "evals.jsonl"]
    files += sorted((root / "stl").glob("*.stl")) + sorted((root / "designs").glob("*.json"))
    done = []
    for f in files:
        if not f.exists():
            continue
        path = f"{BLOB_SEARCH}{label}/{f.relative_to(root).as_posix()}"
        blob.put(path, f.read_bytes(), UPLOAD_TYPES.get(f.suffix, "application/octet-stream"))
        progress(f"  uploaded {path} ({f.stat().st_size / 1e6:.1f} MB)")
        done.append(path)
    return done


def cli(args) -> None:
    if args.upload:
        upload(args.upload)
        return
    if args.gallery:
        from .gallery import build_search

        out = build_search(args.gallery, studio_url=args.studio_url)
        print(f"wrote {out}")
        return
    diverse = args.mode == "diverse"
    pick = lambda v, score_default, diverse_default: v if v is not None else (diverse_default if diverse else score_default)
    target = pick(args.target, 80.0, 75.0)
    cfg = SearchConfig(target=target, want=args.want, n_seed=args.seeds, seed=args.seed, min_hours=args.min_hours, stall_minutes=args.stall_minutes,
                       max_plate_w=args.max_width_in * INCH, max_plate_h=args.max_height_in * INCH, mode=args.mode,
                       min_aspect=pick(args.min_aspect, 1.1, 0.0), confirm_from=pick(args.confirm_from, 78.0, target),
                       n_perturb=pick(args.perturb, 4, 2))
    label = args.label or time.strftime("%Y%m%d-%H%M")
    pool = None
    if args.backend == "rust":
        from .rust_bem import RustBem

        backends = {"rust": RustBem()}
        slots = {"rust": "rust"}
    else:
        pool = PodPool(args.pods, args.pod_workers, max_hours=args.hours + 0.5)
        backends = {f"gpu{i}": b for i, b in enumerate(pool.backends)}
        slots = {f"gpu{i}.{k}": f"gpu{i}" for i in range(args.pods) for k in range(args.slots_per_pod)}
    import signal

    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    ev = Evaluator(backends, slots)
    # spend and time carry over when a label is resumed
    prior = {}
    try:
        prior = json.loads((SEARCH_DIR / label / "state.json").read_text())
    except (OSError, json.JSONDecodeError):
        pass
    spent0 = float(prior.get("spent_usd", 0.0))
    spend = (lambda: spent0 + pool.spent()) if pool else (lambda: spent0)
    solver = "horn-bem (Rust, local CPU)" if args.backend == "rust" else "BEAT CUDA on RunPod GPUs"
    search = Search(label, ev, cfg, spend=spend, budget_usd=args.budget_usd, hours=args.hours, max_evals=args.max_evals, solver=solver)
    search.t0 -= float(prior.get("elapsed_s", 0.0))
    try:
        if pool:
            pool.start()
            print(f"starting {args.pods} GPU pod(s)…", flush=True)
            t0 = time.time()
            while not pool.ready():
                time.sleep(5)
                if time.time() - t0 > 1800:
                    raise SystemExit("no pod became ready within 30 min")
                if int(time.time() - t0) % 60 < 5:
                    print("  " + " | ".join(f"{b.state}: {b.message[:60]}" for b in pool.backends), flush=True)
        reason = search.run() if not args.no_search else "search skipped"
        if args.validate:
            search.load_if_needed()
            search.cfg.validate = True
            search.validate_loop()
    finally:
        if pool:
            print("stopping pods…", flush=True)
            pool.stop()
            print(f"spent ≈ ${pool.spent():.2f}", flush=True)
        for b in backends.values():
            getattr(b, "terminate", lambda: None)()
    print(f"done: {reason}. {len(search.selection())} selected; state in {search.dir}")
    if search.selection() or args.gallery_always:
        from .gallery import build_search

        print(f"wrote {build_search(label, studio_url=args.studio_url)}")
        from . import blob

        if blob.token():
            try:
                upload(label)
            except Exception as exc:  # the local copy is complete; never lose the run over this
                print(f"blob upload failed: {exc}")


def add_parser(sub) -> None:
    s = sub.add_parser("search", help="batch-evolve designs on GPU pods and keep the high scorers")
    s.add_argument("--label")
    s.add_argument("--backend", default="cloud", choices=["cloud", "rust"])
    s.add_argument("--pods", type=int, default=3)
    s.add_argument("--pod-workers", type=int, default=2, help="warm BEAT workers per pod")
    s.add_argument("--slots-per-pod", type=int, default=3, help="concurrent requests per pod")
    s.add_argument("--budget-usd", type=float, default=25.0)
    s.add_argument("--hours", type=float, default=11.0)
    s.add_argument("--max-evals", type=int)
    s.add_argument("--min-hours", type=float, default=1.0, help="search at least this long even once enough designs pass")
    s.add_argument("--stall-minutes", type=float, default=20.0, help="then stop when the top designs stop changing this long")
    s.add_argument("--mode", default="score", choices=["score", "diverse"], help="score: chase the best score; diverse: MAP-Elites over shapes, keep the most different decent designs")
    s.add_argument("--target", type=float, help="acceptance floor (Full tier); default 80 (score) / 75 (diverse)")
    s.add_argument("--confirm-from", type=float, help="Quick score that triggers confirmation; default 78 (score) / the target (diverse)")
    s.add_argument("--perturb", type=int, help="perturbed Quick solves per confirmation; default 4 (score) / 2 (diverse)")
    s.add_argument("--min-aspect", type=float, help="rim width ≥ this × height; 0 = any; default 1.1 (score) / 0 (diverse)")
    s.add_argument("--want", type=int, default=10)
    s.add_argument("--seeds", type=int, default=1200)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--max-width-in", type=float, default=12.0)
    s.add_argument("--max-height-in", type=float, default=10.0)
    s.add_argument("--validate", action="store_true", help="re-solve the finalists on a refined mesh before stopping the pods")
    s.add_argument("--no-validate", dest="validate", action="store_false", help="skip the fine-mesh check (overrides --validate)")
    s.add_argument("--no-search", action="store_true", help="skip the search phase (e.g. only --validate a finished search)")
    s.add_argument("--gallery", metavar="LABEL", help="write the HTML gallery of a search")
    s.add_argument("--upload", metavar="LABEL", help="copy a search's gallery, STLs and logs to the blob store (waveopt/search/<label>/)")
    s.add_argument("--gallery-always", action="store_true")
    s.add_argument("--studio-url", default="http://127.0.0.1:8765/")
    s.set_defaults(fn=cli)
