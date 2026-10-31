#!/usr/bin/env python3
"""Waveguide search: rectangular two-half concrete castings for the gooey-audio 002 and 006 builds.

Breadth search over shape families per build with WaveOpt's geometry, a BEM backend (BEAT on a RunPod GPU by
default, or the local Rust horn-bem), local coordinate search, Full-tier rescoring and casting checks. First run:
"Waveguide search 2.0" (2026-10-27/28), run from the speakers repo against a pinned WaveOpt; this is its home now.
Method, results and learnings for the next run: docs/waveguide-search.md. Stages, each resumable (solves are
cached by design hash in <out>/.cache/jobs):

    waveguide_search.py sample  [--build 002 006]   draw 48 valid designs per family (fixed seed)
    waveguide_search.py screen  [--build ...]       Quick-tier BEM of every valid sample
    waveguide_search.py localsearch [--build ...]   coordinate search from both trade-off ends of every family
    waveguide_search.py rescore [--build ...]       Full tier for the start and best of every local-search run
    waveguide_search.py select  [--build ...]       six candidates per build
    waveguide_search.py reference                   earlier C4 Cross Ribs under 002 conditions
    waveguide_search.py crosscheck [--build ...]    local horn-bem vs the search backend; 006 at the real height
    waveguide_search.py refine  [--build ...]       mesh refinement of the strongest candidates
    waveguide_search.py export  [--build ...]       design JSON + full/upper/lower STL + casting checks
    waveguide_search.py findings --run-id ID        data for the hosted /findings explorer (web/public/findings)

From the repository root, with the studio venv (scripts/setup-local.sh) and release binaries:
    cargo build --release -p horn-cli -p horn-bem
    WGS_OUT=runs/waveguide-search/<run> python/.venv/bin/python scripts/search/waveguide_search.py all
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import platform
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

WAVEOPT = Path(__file__).resolve().parents[2]
# Run directory: results/, candidates/ and the solve cache. Searches write under runs/ (gitignored); the findings
# stage publishes the curated data into web/public/findings.
HERE = Path(os.environ.get("WGS_OUT", WAVEOPT / "runs" / "waveguide-search" / "latest")).resolve()
FINDINGS = WAVEOPT / "web" / "public" / "findings"
os.environ.setdefault("WAVEOPT_HORN_CLI", str(WAVEOPT / "target" / "release" / "horn-cli"))
os.environ.setdefault("WAVEOPT_HORN_BEM", str(WAVEOPT / "target" / "release" / "horn-bem"))
os.environ.setdefault("WAVEOPT_RUNS", str(HERE / ".cache" / "runs"))
sys.path.insert(0, str(WAVEOPT / "python"))

from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.explore import put  # noqa: E402
from waveopt_studio.jobs import TIERS, JobManager  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

RESULTS = HERE / "results"
CANDIDATES = HERE / "candidates"
SEED = 20261027
N_VALID = 48
N_SELECT = 6
THREADS = int(os.environ.get("WGS_THREADS", os.cpu_count() or 4))

# ---------------------------------------------------------------- targets

TARGET_H, TARGET_V = 100.0, 70.0  # -6 dB beamwidth (deg)
BAND = (1600.0, 16500.0)  # coverage band: DE250 1.6 kHz floor; 16.5 kHz = studio directivity ceiling
BOUNDS = {"width": (210.0, 230.0), "height": (145.0, 175.0), "ratio": (1.3, 1.6)}
TOL = 0.05  # mm / ratio slack for floating-point plate sizes

# ---------------------------------------------------------------- builds

BUILDS: dict[str, dict] = {
    "002": {
        "title": "002 · B&C DE250 compression driver, freestanding horn",
        "depth_cap": 120.0,
        "depth_range": (45.0, 102.0),  # + 18 mm rear plate <= 120
        "assumptions": [
            "B&C DE250-8, 25.4 mm (1 in) exit; throat wall angle 0 deg (exit angle not published; matches earlier studies).",
            "Freestanding horn (WaveOpt mount 'free'): the casting alone radiates, so the exposed flange edge and outer body are "
            "part of the mouth termination. The driver body behind the rear plate is not modelled (rear face closed flat).",
            "Rear plate 18 mm with a flat driver boss sized for 2 x M6 on a 76 mm circle (holes not cut; hardware is separate).",
            "Concrete: 12 mm flange, 10 mm minimum wall.",
            "Coverage judged from 1.6 kHz (DE250 recommended crossover) to 16.5 kHz.",
        ],
        "base": {
            "throat": {"diameter": 25.4, "angle_deg": 0.0},
            "faceplate": {"margin": 13, "thickness": 12, "corner_radius": 20, "hole_count": 0, "hole_diameter": 5.5,
                          "hole_inset": 9, "countersink": False},
            "mount": {"mode": "free", "baffle_width": 300, "baffle_height": 300, "box_depth": 240, "edge_radius": 12,
                      "axis_offset_y": 0},
            "print": {"wall": 10, "rear_thickness": 18, "ledge": "flat",
                      "driver": {"kind": "compression", "bolt_count": 2, "bolt_circle": 76.0, "hole_diameter": 8,
                                 "hole_depth": 12, "angle_deg": 45},
                      "bed": [256, 256, 256]},
        },
        "knobs": [],
        "families": ["RR", "SE", "RRF", "SEF", "XR", "TR", "OP", "OC", "OB"],
    },
    "006": {
        "title": "006 · SB26ADC dome (faceplate removed), flush in the 006 cabinet",
        "depth_cap": 90.0,
        "depth_range": (40.0, 86.0),  # + 3 mm pocket + 1 mm land <= 90
        "assumptions": [
            "SB Acoustics SB26ADC-C000-4 with the stock faceplate removed. Datasheet geometry: 100 mm faceplate, "
            "82.8 mm front body step, 70 mm motor, 34.7 mm behind the faceplate.",
            "ASSUMED (not measured): the casting's rear pocket registers on the 82.8 mm step (3 mm deep, 0.3 mm radial "
            "clearance) with a 1 mm land to the throat; 34 mm throat; radiating dome 32 mm including surround (Sd 6.2 cm2 is "
            "28.1 mm effective), 6 mm high, base 1 mm below the tweeter face. Measure the bare driver before casting.",
            "The dome is a rigid cap with uniform normal velocity (WaveOpt dome source); treat the top octave as approximate.",
            "Flush in the current 006 cabinet (baffle 304.8 x 539.75 mm, depth 317.5 mm, 3 mm edge radius for the "
            "square-edged Sapele sides), CENTRED on the baffle for the search and Full rescoring (owner decision, "
            "2026-10-27: quarter-symmetric model). The six selected candidates are also solved at the real tweeter "
            "position, 412.75 mm above the bottom (142.875 mm above baffle centre).",
            "Mirror symmetry required for 006 (owner decision): the twisted-ribs family is replaced by untwisted soft ribs.",
            "Concrete: flange 7.9375 mm (5/16 in, the existing pocket depth), 8 mm minimum wall.",
            "Coverage judged from 1.6 kHz (planned 1.6-1.8 kHz LR4) to 16.5 kHz.",
        ],
        "base": {
            "throat": {"diameter": 34.0, "angle_deg": 8.0},
            "faceplate": {"margin": 13, "thickness": 7.9375, "corner_radius": 20, "hole_count": 0, "hole_diameter": 4.5,
                          "hole_inset": 7, "countersink": False},
            "mount": {"mode": "baffle", "baffle_width": 304.8, "baffle_height": 539.75, "box_depth": 317.5,
                      "edge_radius": 3.0, "axis_offset_y": 0.0},
            "print": {"wall": 8, "rear_thickness": 4, "ledge": "flat",
                      "driver": {"kind": "dome_tweeter", "bolt_count": 0, "bolt_circle": 76.0, "hole_diameter": 8,
                                 "hole_depth": 12, "angle_deg": 0},
                      "tweeter": {"faceplate_diameter": 82.8, "pocket_depth": 3.0, "clearance": 0.3, "land": 1.0,
                                  "screw_count": 0, "screw_circle": 88.5, "screw_diameter": 2.5, "screw_depth": 8,
                                  "screw_angle_deg": 45, "dome_diameter": 32.0, "dome_height": 6.0, "dome_recess": 1.0},
                      "bed": [256, 256, 256]},
        },
        # A dome has no fixed exit angle, so the throat angle is a free flare knob here.
        "knobs": [("throat.angle_deg", 0.0, 20.0)],
        "families": ["RR", "SE", "RRF", "SEF", "XR", "UR", "OP", "OC", "OB"],
        "real_axis_offset_y": 142.875,
    },
}

COMMON_PROFILE = {
    "coverage_mode": "auto", "coverage_h_deg": TARGET_H, "coverage_v_deg": TARGET_V, "guide_fraction": 0.9,
    "os_k": 0.5, "term_s": 0.5, "term_s_hv": 0.1, "term_n": 4.0, "term_q": 0.995,
}

# Unit-cube knobs shared by every family: (name, lo, hi). overall_h_u and depth_u
# are positions inside ranges that depend on other knobs (see build_design).
COMMON_KNOBS = [
    ("overall_w", 210.0, 230.0),
    ("overall_h_u", 0.0, 1.0),
    ("margin", 10.0, 16.0),
    ("depth_u", 0.0, 1.0),
    ("profile.guide_fraction", 0.80, 0.98),
    ("profile.os_k", 0.2, 1.6),
    ("profile.term_s", 0.15, 0.85),
    ("profile.term_n", 2.5, 8.0),
    ("profile.term_s_hv", -0.15, 0.4),
    ("morph.rate", 1.0, 4.0),
]

FLUTE_COUNTS = [12, 16, 20, 24]  # all even: 180 deg rotational symmetry
# WaveOpt organic shaping (gooey-audio/waveopt#19). Spiral flow is out of scope (owner decision, 2026-10-28):
# mirrored flow only, so every organic design keeps both mirror planes and the two identical halves.
FLOW_CURVES = ["sweep", "bow", "s_curve", "return"]
PETAL_COUNTS = [4, 6, 8, 10, 12]  # WaveOpt requires even counts (mirror- and 180-degree-symmetric lobes)
CATEGORICAL = {"flutes.count": FLUTE_COUNTS, "organic.curve": FLOW_CURVES, "organic.petal_count": PETAL_COUNTS}
ORGANIC_BASE = {"enabled": True, "symmetry": "mirrored", "flow": 0.0, "curve": "sweep", "progression": 1.0,
                "swell_position": 0.55, "swell_width": 1.0, "width_taper": 0.0, "petal_count": 6, "petal_depth": 0.0,
                "petal_roundness": 1.0}
FLOW_KNOBS = [("organic.flow", -1.0, 1.0), ("organic.curve", 0.0, 1.0), ("organic.progression", 0.5, 3.0),
              ("organic.swell_position", 0.2, 0.8), ("organic.swell_width", 0.2, 1.0),
              ("organic.width_taper", -1.0, 1.0)]
PETAL_KNOBS = [("organic.petal_count", 0.0, 1.0), ("organic.petal_depth", -12.0, 12.0),
               ("organic.petal_roundness", 0.5, 3.0)]
ORGANIC_FAMILIES = ("OP", "OC", "OB")

FAMILIES: dict[str, dict] = {
    "RR": {
        "name": "Smooth rounded rectangle",
        "blurb": "Rounded-rectangle mouth, plain OS-SE wall: no creases or flutes.",
        "set": {"rim.shape": "rectangle", "creases": [], "flutes.count": 0, "flutes.depth": 0.0},
        "knobs": [("rim.corner_radius", 8.0, 40.0)],
    },
    "SE": {
        "name": "Smooth rectangular superellipse",
        "blurb": "Superellipse mouth (n 3-8, squircle to near-rectangle), plain wall.",
        "set": {"rim.shape": "superellipse", "creases": [], "flutes.count": 0, "flutes.depth": 0.0},
        "knobs": [("rim.exponent", 3.0, 8.0)],
    },
    "RRF": {
        "name": "Shallow-fluted rounded rectangle",
        "blurb": "Rounded rectangle with 12-24 shallow (0.6-2 mm) radial flutes fading out before the rim.",
        "set": {"rim.shape": "rectangle", "creases": [], "flutes.start": 0.0, "flutes.phase_deg": 0.0},
        "knobs": [("rim.corner_radius", 8.0, 40.0), ("flutes.count", 0.0, 1.0), ("flutes.depth", 0.6, 2.0),
                  ("flutes.sharpness", 1.2, 3.0), ("flutes.end", 0.80, 0.95)],
    },
    "SEF": {
        "name": "Shallow-fluted superellipse",
        "blurb": "Superellipse with 12-24 shallow radial flutes.",
        "set": {"rim.shape": "superellipse", "creases": [], "flutes.start": 0.0, "flutes.phase_deg": 0.0},
        "knobs": [("rim.exponent", 3.0, 8.0), ("flutes.count", 0.0, 1.0), ("flutes.depth", 0.6, 2.0),
                  ("flutes.sharpness", 1.2, 3.0), ("flutes.end", 0.80, 0.95)],
    },
    "XR": {
        "name": "Softened Cross Ribs",
        "blurb": "The C4 Cross Ribs language on a rectangle: eight crease lines (axes and 45 deg), softened "
                 "(sharpness 2-6 vs 6.3, depth 1-4 deg vs 5.5), under eight wide flutes.",
        "set": {"rim.shape": "rectangle", "flutes.count": 8, "flutes.sharpness": 1.5, "flutes.phase_deg": 22.5,
                "flutes.start": 0.0, "flutes.end": 0.92,
                "creases": [{"kind": "peaks", "harmonic": 4, "amplitude_deg": -3, "sharpness": 4, "phase_deg": 0}]},
        "knobs": [("rim.corner_radius", 8.0, 24.0), ("creases.0.amplitude_deg", -4.0, -1.0),
                  ("creases.0.sharpness", 2.0, 6.0), ("flutes.depth", 1.5, 4.0)],
    },
    "TR": {
        "name": "Mildly twisted ribs",
        "blurb": "Near-rectangular superellipse with four soft signed ribs twisting 10-30 deg (Mr Twister used 43) "
                 "and 16 shallow flutes. The twist removes the mirror planes but keeps 180 deg symmetry.",
        "set": {"rim.shape": "superellipse", "flutes.count": 16, "flutes.sharpness": 2.0, "flutes.phase_deg": 0.0,
                "flutes.start": 0.0, "flutes.end": 0.92,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -2, "sharpness": 4, "phase_deg": 21}]},
        "knobs": [("rim.exponent", 4.0, 10.0), ("creases.0.amplitude_deg", -3.0, -1.0),
                  ("creases.0.sharpness", 2.0, 6.0), ("crease_twist_deg", 10.0, 30.0), ("flutes.depth", 0.5, 1.5)],
    },
    "UR": {
        "name": "Soft ribs (untwisted)",
        "blurb": "006 replacement for the twisted ribs: the same four soft signed ribs and 16 shallow flutes with no "
                 "twist, so the model keeps both mirror planes.",
        "set": {"rim.shape": "superellipse", "flutes.count": 16, "flutes.sharpness": 2.0, "flutes.phase_deg": 0.0,
                "flutes.start": 0.0, "flutes.end": 0.92, "crease_twist_deg": 0.0,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -2, "sharpness": 4, "phase_deg": 45}]},
        "knobs": [("rim.exponent", 4.0, 10.0), ("creases.0.amplitude_deg", -3.0, -1.0),
                  ("creases.0.sharpness", 2.0, 6.0), ("flutes.depth", 0.5, 1.5)],
    },
    "OP": {
        "name": "Organic petals",
        "blurb": "Smooth superellipse with WaveOpt's botanical petals: 4-12 lobes up to +/-12 mm in a swell window, "
                 "bent by mirrored flow. Every non-spiral organic parameter varies.",
        "set": {"rim.shape": "superellipse", "creases": [], "flutes.count": 0, "flutes.depth": 0.0,
                "organic": ORGANIC_BASE},
        "knobs": [("rim.exponent", 3.0, 8.0)] + PETAL_KNOBS + FLOW_KNOBS,
    },
    "OC": {
        "name": "Organic current (flowing Cross Ribs)",
        "blurb": "Softened Cross Ribs whose eight creases and flutes bend along mirrored flow paths (sweep, bow, "
                 "S-curve or return), swelling and tapering along the axis. No petals.",
        "set": {"rim.shape": "rectangle", "flutes.count": 8, "flutes.sharpness": 1.5, "flutes.phase_deg": 22.5,
                "flutes.start": 0.0, "flutes.end": 0.92, "organic": ORGANIC_BASE,
                "creases": [{"kind": "peaks", "harmonic": 4, "amplitude_deg": -3, "sharpness": 4, "phase_deg": 0}]},
        "knobs": [("rim.corner_radius", 8.0, 24.0), ("creases.0.amplitude_deg", -4.0, -1.0),
                  ("creases.0.sharpness", 2.0, 6.0), ("flutes.depth", 1.5, 4.0)] + FLOW_KNOBS,
    },
    "OB": {
        "name": "Organic bloom",
        "blurb": "Soft untwisted ribs and 16 flutes with petals and mirrored flow together: the full non-spiral "
                 "organic parameter set.",
        "set": {"rim.shape": "superellipse", "flutes.count": 16, "flutes.sharpness": 2.0, "flutes.phase_deg": 0.0,
                "flutes.start": 0.0, "flutes.end": 0.92, "crease_twist_deg": 0.0, "organic": ORGANIC_BASE,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -2, "sharpness": 4, "phase_deg": 45}]},
        "knobs": [("rim.exponent", 4.0, 10.0), ("creases.0.amplitude_deg", -3.0, -1.0),
                  ("creases.0.sharpness", 2.0, 6.0), ("flutes.depth", 0.5, 1.5)] + PETAL_KNOBS + FLOW_KNOBS,
    },
}


def fams(build: str) -> list[str]:
    return BUILDS[build]["families"]


def knobs_for(build: str, fam: str) -> list[tuple[str, float, float]]:
    return COMMON_KNOBS + BUILDS[build]["knobs"] + FAMILIES[fam]["knobs"]


def build_design(build: str, fam: str, values: dict[str, float]) -> dict:
    """Physical design from knob values (WaveOpt design JSON, mm and degrees)."""
    b, f = BUILDS[build], FAMILIES[fam]
    d = copy.deepcopy(b["base"])
    d.update({"name": "", "rim": {"shape": "rectangle", "width": 200, "height": 140, "corner_radius": 20, "exponent": 4},
              "depth": 70, "profile": dict(COMMON_PROFILE), "creases": [], "crease_twist_deg": 0.0,
              "morph": {"fixed_part": 0.0, "rate": 2.0},
              "flutes": {"count": 0, "depth": 0.0, "sharpness": 2.0, "start": 0.0, "end": 0.92, "phase_deg": 0.0}})
    for k, v in f["set"].items():
        put(d, k, copy.deepcopy(v))
    w = values["overall_w"]
    h_lo, h_hi = max(BOUNDS["height"][0], w / BOUNDS["ratio"][1]), min(BOUNDS["height"][1], w / BOUNDS["ratio"][0])
    h = h_lo + values["overall_h_u"] * (h_hi - h_lo)
    m = values["margin"]
    d["faceplate"]["margin"] = round(m, 3)
    d["rim"]["width"] = round(w - 2 * m, 3)
    d["rim"]["height"] = round(h - 2 * m, 3)
    lo, hi = b["depth_range"]
    d["depth"] = round(lo + values["depth_u"] * (hi - lo), 3)
    for k, v in values.items():
        if k in ("overall_w", "overall_h_u", "margin", "depth_u"):
            continue
        if k in CATEGORICAL:
            opts = CATEGORICAL[k]
            put(d, k, opts[min(len(opts) - 1, int(v * len(opts)))])
            continue
        put(d, k, round(float(v), 4))
    if d["rim"]["shape"] == "rectangle":
        d["faceplate"]["corner_radius"] = round(d["rim"]["corner_radius"] + m, 3)
    return d


def c2_problems(d: dict) -> list[str]:
    """Parameter-level 180-degree symmetry: upper and lower halves are the same casting."""
    errs = []
    for i, c in enumerate(d["creases"]):
        if c["amplitude_deg"] and c["kind"] == "signed" and c["harmonic"] % 2:
            errs.append(f"crease {i}: odd signed harmonic")
    if d["flutes"]["count"] % 2 and d["flutes"]["depth"]:
        errs.append("odd flute count")
    if d["mount"]["mode"] == "free" and d["mount"]["axis_offset_y"]:
        errs.append("axis offset")
    o = d.get("organic", {})
    if o.get("enabled") and o.get("symmetry") != "mirrored":
        errs.append("spiral organic flow is out of scope")
    if o.get("enabled") and o.get("petal_depth") and o.get("petal_count", 0) % 2:
        errs.append("odd petal count")
    return errs


def validity(build: str, d: dict) -> tuple[list[str], dict]:
    """Rejection reasons (empty = geometrically valid) and the instant-check report."""
    try:
        chk = geometry.check(d)
    except Exception as exc:  # noqa: BLE001
        return [f"check failed: {exc}"], {}
    reasons = [f"{f['code']}: {f['message']}" for f in chk["findings"] if f["level"] in ("error", "warn")]
    # The WaveOpt `pinch` warning already rejects any narrowing wall (min dr/dz < 0), which is what the bowl needs to
    # release along the axis. No extra draft margin: a 0 deg compression-driver exit has zero slope at the throat by
    # construction, so a positive threshold would only filter on os_k.
    pw, ph = chk["plate_size_mm"]
    (wl, wh), (hl, hh), (rl, rh) = BOUNDS["width"], BOUNDS["height"], BOUNDS["ratio"]
    if not (wl - TOL <= pw <= wh + TOL and hl - TOL <= ph <= hh + TOL and rl - 0.01 <= pw / ph <= rh + 0.01):
        reasons.append(f"bounds: plate {pw:.1f} x {ph:.1f} mm")
    if chk["overall_depth_mm"] > BUILDS[build]["depth_cap"] + TOL:
        reasons.append(f"depth: {chk['overall_depth_mm']:.1f} mm > cap")
    reasons += c2_problems(d)
    return reasons, chk


# ---------------------------------------------------------------- metrics

def coverage(analysis: dict) -> dict:
    """Error against the requested H/V coverage over BAND, in octaves (log2 of beamwidth / target)."""
    f = np.asarray(analysis["freqs"])
    m = (f >= BAND[0]) & (f <= BAND[1])
    out = {"band_hz": list(BAND), "target_deg": [TARGET_H, TARGET_V], "n_freqs": int(m.sum())}
    lf = np.log(f[m])
    edges = np.concatenate([[lf[0]], 0.5 * (lf[1:] + lf[:-1]), [lf[-1]]])
    wts = np.diff(edges)
    wts = wts / wts.sum()
    planes = {}
    for key, target in (("h", TARGET_H), ("v", TARGET_V)):
        bw = np.asarray(analysis[f"beamwidth_{key}"])[m]
        e = np.log2(bw / target)
        within = np.abs(bw / target - 1.0) <= 0.2
        planes[key] = {
            "rms_oct": float(np.sqrt((wts * e**2).sum())),
            "mean_oct": float((wts * e).sum()),
            "geo_mean_deg": float(target * 2 ** (wts * e).sum()),
            "min_deg": float(bw.min()),
            "max_deg": float(bw.max()),
            "within_20pct": float((wts * within).sum()),
        }
    out.update(planes)
    out["error_oct"] = float(math.sqrt(0.5 * (planes["h"]["rms_oct"] ** 2 + planes["v"]["rms_oct"] ** 2)))
    unmet = []
    for key, name, target in (("h", "horizontal", TARGET_H), ("v", "vertical", TARGET_V)):
        p = planes[key]
        if p["within_20pct"] < 0.5:
            unmet.append(f"{name} {target:.0f} deg not met: within +/-20% over only {100 * p['within_20pct']:.0f}% of "
                         f"{BAND[0] / 1000:g}-{BAND[1] / 1000:g} kHz (mean {p['geo_mean_deg']:.0f} deg, "
                         f"range {p['min_deg']:.0f}-{p['max_deg']:.0f})")
    out["unmet"] = unmet
    return out


def summarize(analysis: dict, full: bool = False) -> dict:
    keys = ["score", "verdict", "subscores", "median_beamwidth", "pattern_control_hz", "lobing_db", "onaxis_dip_db",
            "freqs", "beamwidth_h", "beamwidth_v", "notes_good", "notes_bad"]
    out = {k: analysis[k] for k in keys}
    if full:
        out.update({k: analysis[k] for k in ("angles", "norm_h", "norm_v", "spin", "impedance_norm")})
    return out


# ---------------------------------------------------------------- solving

# Search backend: BEAT CUDA on a RunPod GPU (owner decision, 2026-10-27) or the local Rust horn-bem.
BACKEND = os.environ.get("WGS_BACKEND", "beat-cloud")
_MGRS: dict[str, JobManager] = {}
_CLOUD = None


def cloud():
    global _CLOUD
    if _CLOUD is None:
        from waveopt_studio.runpod.client import RunPodClient
        from waveopt_studio.runpod.session import CloudBackend, CloudConfig
        client = RunPodClient()
        create = client.create_pod

        def create_pod(spec: dict) -> dict:
            # WaveOpt pins pods to its network volume's datacenter (EU-RO-1). When that has no stock, take a GPU
            # anywhere with a pod-local volume instead (Julia/BEAT reinstall on boot, ~5 min; nothing persists).
            # RunPod's allowedCudaVersions filter matched no host at all on 2026-10-27 (any version), so it is
            # dropped too; the pod worker refuses to go ready unless BEAT's CUDA backend loads on the driver.
            try:
                return create(spec)
            except Exception as exc:  # noqa: BLE001
                if "no instances" not in str(exc):
                    raise
                drop = ("networkVolumeId", "dataCenterIds", "allowedCudaVersions")
                anywhere = {k: v for k, v in spec.items() if k not in drop}
                anywhere["volumeInGb"] = 40
                log("no GPU in the volume's datacenter; requesting one anywhere with a pod-local volume")
                return create(anywhere)

        client.create_pod = create_pod
        _CLOUD = CloudBackend(client, CloudConfig(max_hours=float(os.environ.get("WGS_CLOUD_MAX_HOURS", "8"))))
    return _CLOUD


def unfold(mesh: dict) -> dict:
    """Mirror a quarter (xy) or half (x) BEM body into the full closed body (vertices on the planes are shared)."""
    v = np.asarray(mesh["vertices"], float)
    t = np.asarray(mesh["triangles"], np.int64)
    tags = np.asarray(mesh["tags"])
    signs = {"x": [(1, 1), (-1, 1)], "xy": [(1, 1), (-1, 1), (1, -1), (-1, -1)]}[mesh["symmetry"]]
    vs, ts, gs = [], [], []
    for k, (sx, sy) in enumerate(signs):
        vs.append(v * [sx, sy, 1.0])
        tt = t + k * len(v)
        ts.append(tt if sx * sy > 0 else tt[:, [0, 2, 1]])
        gs.append(tags)
    allv = np.vstack(vs)
    key = np.round(allv, 6)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    tri = inv.reshape(-1)[np.vstack(ts)]
    return {**mesh, "vertices": uniq.tolist(), "triangles": tri.tolist(), "tags": np.concatenate(gs).tolist(),
            "symmetry": "off"}


def clean(mesh: dict) -> tuple[dict, int]:
    """Merge coincident vertices and drop the triangles that collapse. Some WaveOpt free-mount bodies carry a
    duplicated vertex pair at the flange edge with zero-area triangles between them; horn-bem tolerates that,
    BEAT's singular quadrature does not."""
    v = np.asarray(mesh["vertices"], float)
    t = np.asarray(mesh["triangles"], np.int64)
    uniq, first, inv = np.unique(np.round(v, 6), axis=0, return_index=True, return_inverse=True)
    if len(uniq) == len(v):
        return mesh, 0
    inv = inv.reshape(-1)
    tt = inv[t]
    keep = (tt[:, 0] != tt[:, 1]) & (tt[:, 1] != tt[:, 2]) & (tt[:, 0] != tt[:, 2])
    out = {**mesh, "vertices": v[first].tolist(), "triangles": tt[keep].tolist(),
           "tags": np.asarray(mesh["tags"])[keep].tolist()}
    return out, int((~keep).sum())


UNFOLDED = HERE / "results" / "beat-mesh-repairs.json"


class BeatWithUnfold:
    """BEAT 0.2.0 CUDA fails in its singular quadrature (`remap_shared_edge` BoundsError) on meshes with
    degenerate triangles. Meshes are cleaned first (see clean); if BEAT still fails, the design is re-solved as the
    unfolded full model. Every repair is listed in results/beat-mesh-repairs.json."""

    def __init__(self, inner):
        self.inner = inner
        for k in ("name", "family", "label", "kind"):
            setattr(self, k, getattr(inner, k))

    def __getattr__(self, k):
        return getattr(self.inner, k)

    def solve(self, bem, spec, on_result, cancel=None):
        mesh, dropped = clean(bem["mesh"])
        if dropped:
            bem = {**bem, "mesh": mesh}
            done = load(UNFOLDED, [])
            done.append({"name": CURRENT.get("name"), "tier": CURRENT.get("tier"), "repair": "merged duplicate "
                         f"vertices, dropped {dropped} zero-area triangles"})
            dump(UNFOLDED, done)
        try:
            return self.inner.solve(bem, spec, on_result, cancel)
        except RuntimeError as exc:
            if "BoundsError" not in str(exc) or bem["mesh"]["symmetry"] == "off":
                raise
            full = {**bem, "mesh": unfold(bem["mesh"])}
            spec.symmetry = "off"
            done = load(UNFOLDED, [])
            done.append({"name": CURRENT.get("name"), "tier": CURRENT.get("tier"), "repair": "unfolded "
                         f"{bem['mesh']['symmetry']} model to full ({len(full['mesh']['triangles'])} triangles)"})
            dump(UNFOLDED, done)
            log(f"BEAT symmetry bug on {CURRENT.get('name')}; re-solving the unfolded full model")
            return self.inner.solve(full, spec, on_result, cancel)


CURRENT: dict = {}


def manager(backend: str) -> JobManager:
    if backend not in _MGRS:
        impl = BeatWithUnfold(cloud()) if backend == "beat-cloud" else RustBem(threads=THREADS)
        _MGRS[backend] = JobManager({backend: impl}, cache_dir=HERE / ".cache" / "jobs")
    return _MGRS[backend]


def solve(d: dict, tier: str, backend: str | None = None) -> dict:
    backend = backend or BACKEND
    for attempt in range(int(os.environ.get("WGS_CLOUD_RETRIES", "60"))):
        try:
            return _solve(d, tier, backend)
        except RuntimeError as exc:
            # GPU stock comes and goes: wait and ask RunPod again instead of recording a failed sample.
            if backend != "beat-cloud" or ("cloud GPU" not in str(exc) and "instances" not in str(exc)):
                raise
            log(f"cloud unavailable (attempt {attempt + 1}): {str(exc)[:120]}; retrying in 60 s")
            c = cloud()
            transient = any(x in str(exc) for x in ("disconnected", "timed out", "ConnectError", "Temporary"))
            if transient and c.st.pod_id:
                c.state, c.message = "booting", "re-attaching after a network error"
                c._spawn(c._wait_ready)  # keep the pod (and its install); poll it again
            else:
                c.stop()  # deletes a pod that came up broken; nothing to delete if none was created
            time.sleep(60)
    raise RuntimeError("cloud GPU unavailable after retries")


def _solve(d: dict, tier: str, backend: str) -> dict:
    CURRENT.update(name=d.get("name"), tier=tier)
    t0 = time.time()
    job = manager(backend).submit(d, tier, backend, supersede=False)
    while job.state not in ("done", "error", "cancelled"):
        time.sleep(0.2)
    if job.state != "done":
        raise RuntimeError(job.error or job.state)
    mesh = next((e for e in job.events if e.get("type") == "mesh"), {})
    return {"analysis": job.analysis, "cached": job.cached, "elapsed_s": round(time.time() - t0, 1), "mesh_event": mesh,
            "backend": backend}


def mesh_info(d: dict, tier: str) -> dict:
    b = geometry.bem_mesh(d, TIERS[tier]["mesh"])
    from waveopt_studio.jobs import mesh_resolution
    res = mesh_resolution(b["summary"], max(TIERS[tier]["freqs"]))
    return {"triangles": len(b["mesh"]["triangles"]), "symmetry": b["mesh"]["symmetry"],
            "max_edge_mm_by_tag": b["summary"]["max_edge_mm_by_tag"], "resolution_warning": res["warning"],
            "guideline_hz_by_tag": {t["name"]: round(t["guideline_frequency_hz"]) for t in res["tags"]}}


def provenance() -> dict:
    def sha(p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
    head = subprocess.run(["git", "-C", str(WAVEOPT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(WAVEOPT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    return {"waveopt_commit": head, "dirty": bool(dirty),
            "horn_bem_sha256_16": sha(os.environ["WAVEOPT_HORN_BEM"]),
            "horn_cli_sha256_16": sha(os.environ["WAVEOPT_HORN_CLI"]),
            "backend": BACKEND,
            "backend_detail": ("BEAT Engine (Galerkin P1/DP0 Burton-Miller, float32) CUDA on a RunPod GPU, "
                               f"beat-engine {os.environ.get('WAVEOPT_BEAT_VERSION', '0.2.0')}"
                               + (f", {_CLOUD.st.gpu}" if _CLOUD is not None and _CLOUD.st.gpu else ""))
            if BACKEND == "beat-cloud" else "horn-bem (native Rust collocation Burton-Miller), f32",
            "rust_precision": "f32", "threads": THREADS, "host": f"{platform.machine()} {os.cpu_count()} cpu",
            "tiers": {k: {"mesh": TIERS[k]["mesh"], "freqs_hz": [round(x, 1) for x in TIERS[k]["freqs"]]}
                      for k in ("quick", "full")}}


def check_pin() -> None:
    """Refuse to search on a dirty checkout: every result records the WaveOpt commit it was solved with."""
    p = provenance()
    if p["dirty"] and not os.environ.get("WGS_ALLOW_DIRTY"):
        sys.exit("WaveOpt has uncommitted changes; commit them (or set WGS_ALLOW_DIRTY=1) so results are reproducible")


# ---------------------------------------------------------------- io

def rpath(build: str, name: str) -> Path:
    p = RESULTS / build / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, allow_nan=False))
    tmp.replace(path)


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ---------------------------------------------------------------- stages

def stage_sample(build: str) -> None:
    from scipy.stats import qmc

    out = {"build": build, "seed": SEED, "n_valid_target": N_VALID, "families": {}}
    for fi, fam in enumerate(fams(build)):
        ks = knobs_for(build, fam)
        seed = SEED + 1000 * int(build) + fi
        sampler = qmc.LatinHypercube(d=len(ks), seed=seed)
        draws, valid = [], 0
        for batch in range(40):
            for u in sampler.random(N_VALID):
                vals = {k: lo + float(x) * (hi - lo) for (k, lo, hi), x in zip(ks, u)}
                d = build_design(build, fam, vals)
                idx = len(draws)
                d["name"] = f"{build}-{fam}-{idx:03d}"
                reasons, chk = validity(build, d)
                rec = {"id": d["name"], "batch": batch, "unit": [round(float(x), 6) for x in u],
                       "values": {k: round(v, 5) for k, v in vals.items()}, "design": d, "valid": not reasons,
                       "rejected": reasons,
                       "check": {k: chk.get(k) for k in ("plate_size_mm", "overall_depth_mm", "min_flare_slope",
                                                          "min_crease_radius_mm", "min_mouth_wall_angle_deg",
                                                          "coverage_deg", "symmetry")}}
                if not reasons and valid < N_VALID:
                    valid += 1
                    rec["selected"] = True
                draws.append(rec)
            if valid >= N_VALID:
                break
        reasons_count: dict[str, int] = {}
        for r in draws:
            for x in r["rejected"]:
                key = x.split(":")[0]
                reasons_count[key] = reasons_count.get(key, 0) + 1
        out["families"][fam] = {"name": FAMILIES[fam]["name"], "seed": seed, "knobs": ks, "draws": draws,
                                "n_drawn": len(draws), "n_valid": valid, "rejections_by_reason": reasons_count}
        log(f"[{build}] {fam}: {valid} valid of {len(draws)} drawn; rejections {reasons_count}")
    dump(rpath(build, "samples.json"), out)


def selected_samples(build: str) -> dict[str, list[dict]]:
    s = load(rpath(build, "samples.json"))
    if s is None:
        sys.exit(f"run `sample --build {build}` first")
    return {fam: [r for r in s["families"][fam]["draws"] if r.get("selected")] for fam in fams(build)}


def all_designs(build: str) -> dict[str, dict]:
    """Every solved design by id: the selected samples plus every local-search point."""
    designs = {r["id"]: r["design"] for rs in selected_samples(build).values() for r in rs}
    for runs in load(rpath(build, "localsearch.json"), {"families": {}})["families"].values():
        for run in runs:
            designs.update({e["id"]: e["design"] for e in run["evals"]})
    return designs


def stage_screen(build: str, families: list[str] | None = None) -> None:
    path = rpath(build, "screen.json")
    screen = load(path, {"build": build, "tier": "quick", "results": {}})
    samples = selected_samples(build)
    for fam in families or fams(build):
        for r in samples[fam]:
            if r["id"] in screen["results"] and "error" not in screen["results"][r["id"]]:
                continue
            try:
                res = solve(r["design"], "quick")
                a = res["analysis"]
                screen["results"][r["id"]] = {"family": fam, **summarize(a), "coverage": coverage(a),
                                              "solve_s": res["elapsed_s"], "cached": res["cached"]}
                log(f"[{build}] {r['id']} quick {a['score']:5.1f} cov {screen['results'][r['id']]['coverage']['error_oct']:.3f} "
                    f"bw {a['median_beamwidth'][0]:.0f}x{a['median_beamwidth'][1]:.0f} ({res['elapsed_s']}s)")
            except Exception as exc:  # noqa: BLE001
                screen["results"][r["id"]] = {"family": fam, "error": str(exc)}
                log(f"[{build}] {r['id']} ERROR {exc}")
            dump(path, screen)
    screen["provenance"] = provenance()
    dump(path, screen)


def finalists_for(rows: list[tuple[str, dict]]) -> list[tuple[str, str]]:
    """Two finalists per family: coverage-leaning and quality-leaning ends of its trade-off."""
    ok = [(i, r) for i, r in rows if "error" not in r]
    if not ok:
        return []
    scores = np.array([r["score"] for _, r in ok])
    covs = np.array([r["coverage"]["error_oct"] for _, r in ok])
    med_s, med_c = float(np.median(scores)), float(np.median(covs))
    a = min((x for x in ok if x[1]["score"] >= med_s), key=lambda x: x[1]["coverage"]["error_oct"])
    b = max((x for x in ok if x[1]["coverage"]["error_oct"] <= med_c), key=lambda x: x[1]["score"])
    picks = [(a[0], "coverage-leaning: least coverage error among samples scoring at or above the family median")]
    if b[0] != a[0]:
        picks.append((b[0], "quality-leaning: best score among samples at or below the family median coverage error"))
    else:
        rank_s = (-scores).argsort().argsort()
        rank_c = covs.argsort().argsort()
        order = np.argsort(rank_s + rank_c)
        for j in order:
            if ok[j][0] != a[0]:
                picks.append((ok[j][0], "runner-up by summed score and coverage ranks (both ends picked the same sample)"))
                break
    return picks


LOCAL_BUDGET = int(os.environ.get("WGS_LOCAL_BUDGET", "20"))  # Quick BEM solves per local-search run
LOCAL_STEP, LOCAL_MIN_STEP = 0.12, 0.02  # unit-cube coordinate steps


def stage_localsearch(build: str) -> None:
    """Coordinate search in each family's unit cube from both trade-off ends found by screening.

    The coverage-leaning run minimises coverage error + 0.01 oct per score point below the family's median score;
    the quality-leaning run maximises score - 100 points per octave of coverage error above the family's median
    error. Each run gets LOCAL_BUDGET Quick solves; geometrically invalid steps are recorded but cost no solve.
    Steps start at 0.12 of each knob's range and halve after a pass without improvement.
    """
    import random

    screen = load(rpath(build, "screen.json"))
    samples = selected_samples(build)
    path = rpath(build, "localsearch.json")
    out = load(path, {"build": build, "budget_per_run": LOCAL_BUDGET, "families": {}})
    for fi, fam in enumerate(fams(build)):
        if out["families"].get(fam) and all(r.get("complete") for r in out["families"][fam]):
            continue
        rows = [(i, r) for i, r in screen["results"].items() if r["family"] == fam and "error" not in r]
        med_s = float(np.median([r["score"] for _, r in rows]))
        med_c = float(np.median([r["coverage"]["error_oct"] for _, r in rows]))
        ks = knobs_for(build, fam)
        by_id = {r["id"]: r for r in samples[fam]}
        runs = []
        for tag, (sid, why) in zip("ab", finalists_for([(i, r) for i, r in rows])):
            kind = "coverage" if why.startswith("coverage") else "quality"

            def objective(score: float, cov: float) -> float:  # lower is better
                if kind == "coverage":
                    return cov + 0.01 * max(0.0, med_s - score)
                return -(score - 100.0 * max(0.0, cov - med_c))

            start = screen["results"][sid]
            cur_u = list(by_id[sid]["unit"])
            cur_obj = objective(start["score"], start["coverage"]["error_oct"])
            run = {"start": sid, "kind": kind, "why": why, "median_score": med_s, "median_coverage_oct": med_c,
                   "start_objective": cur_obj, "best": sid, "best_objective": cur_obj, "evals": [], "rejected": 0}
            rng = random.Random(SEED + 1000 * int(build) + 100 * fi + (0 if tag == "a" else 1))
            steps = [LOCAL_STEP] * len(ks)
            solves = attempts = 0
            while solves < LOCAL_BUDGET and attempts < 8 * LOCAL_BUDGET and max(steps) >= LOCAL_MIN_STEP:
                improved = False
                for j in rng.sample(range(len(ks)), len(ks)):
                    if solves >= LOCAL_BUDGET:
                        break
                    for sign in (1, -1) if rng.random() < 0.5 else (-1, 1):
                        u = list(cur_u)
                        u[j] = min(1.0, max(0.0, u[j] + sign * steps[j]))
                        if u[j] == cur_u[j]:
                            continue
                        attempts += 1
                        vals = {k: lo + x * (hi - lo) for (k, lo, hi), x in zip(ks, u)}
                        d = build_design(build, fam, vals)
                        d["name"] = f"{build}-{fam}-L{tag}{len(run['evals']):03d}"
                        reasons, _ = validity(build, d)
                        ev = {"id": d["name"], "unit": [round(x, 6) for x in u], "knob": ks[j][0],
                              "step": round(sign * steps[j], 4), "values": {k: round(v, 5) for k, v in vals.items()},
                              "design": d, "rejected": reasons}
                        run["evals"].append(ev)
                        if reasons:
                            run["rejected"] += 1
                            continue
                        try:
                            a = solve(d, "quick")["analysis"]
                        except Exception as exc:  # noqa: BLE001
                            ev["error"] = str(exc)
                            continue
                        solves += 1
                        cov = coverage(a)
                        ev.update(score=a["score"], coverage_error_oct=cov["error_oct"])
                        screen["results"][d["name"]] = {"family": fam, "origin": f"local-{kind}", **summarize(a),
                                                        "coverage": cov}
                        obj = objective(a["score"], cov["error_oct"])
                        ev["objective"] = obj
                        log(f"[{build}] {d['name']} {ks[j][0]} {sign * steps[j]:+.3f}: {a['score']:5.1f} "
                            f"cov {cov['error_oct']:.3f} obj {obj:.4f} (best {cur_obj:.4f})")
                        if obj < cur_obj - 1e-4:
                            cur_u, cur_obj = u, obj
                            run["best"], run["best_objective"] = d["name"], obj
                            improved = True
                            break
                if not improved:
                    steps = [0.5 * x for x in steps]
            run["solves"], run["complete"] = solves, True
            runs.append(run)
            out["families"][fam] = runs
            dump(path, out)
            dump(rpath(build, "screen.json"), screen)
            log(f"[{build}] local {fam} {kind}: {sid} {run['start_objective']:.4f} -> {run['best']} "
                f"{run['best_objective']:.4f} ({solves} solves, {run['rejected']} rejected)")
    out["provenance"] = provenance()
    dump(path, out)


def finalists_after_local(build: str, fam: str, screen: dict) -> list[tuple[str, str]]:
    ls = load(rpath(build, "localsearch.json"), {"families": {}})["families"].get(fam)
    if not ls:
        rows = [(i, r) for i, r in screen["results"].items() if r["family"] == fam and not r.get("origin")]
        return finalists_for(rows)
    picks = []
    for run in ls:
        # Both ends of every run: the local-search best and its starting sample. The search optimises a Quick-tier
        # objective, so the Full tier decides; the start is kept so refinement can never lose a strong design.
        for sid, why in ((run["best"], f"{run['kind']}-leaning local-search best from {run['start']}"),
                         (run["start"], f"start of the {run['kind']}-leaning local search ({run['why']})")):
            if sid not in [p[0] for p in picks]:
                picks.append((sid, why))
    return picks


def stage_rescore(build: str) -> None:
    screen = load(rpath(build, "screen.json"))
    designs = all_designs(build)
    path = rpath(build, "finalists.json")
    fin = load(path, {"build": build, "tier": "full", "finalists": []})
    done = {f["id"]: f for f in fin["finalists"] if "error" not in f}
    out = []
    for fam in fams(build):
        for sid, why in finalists_after_local(build, fam, screen):
            if sid in done:
                out.append({**done[sid], "why": why})
                continue
            d = designs[sid]
            try:
                res = solve(d, "full")
                a = res["analysis"]
                rec = {"id": sid, "family": fam, "why": why, "quick": {"score": screen["results"][sid]["score"],
                       "coverage_error_oct": screen["results"][sid]["coverage"]["error_oct"]},
                       "full": {**summarize(a, full=True), "coverage": coverage(a)}, "solve_s": res["elapsed_s"],
                       "mesh": mesh_info(d, "full")}
                log(f"[{build}] {sid} FULL {a['score']:5.1f} cov {rec['full']['coverage']['error_oct']:.3f} ({res['elapsed_s']}s)")
            except Exception as exc:  # noqa: BLE001
                rec = {"id": sid, "family": fam, "why": why, "error": str(exc)}
                log(f"[{build}] {sid} FULL ERROR {exc}")
            out.append(rec)
            fin["finalists"] = out + [f for f in fin["finalists"] if f["id"] not in {o["id"] for o in out}]
            dump(path, fin)
    fin["finalists"] = out
    fin["provenance"] = provenance()
    dump(path, fin)


def pareto(points: list[tuple[float, float]]) -> list[bool]:
    """Non-dominated flags for (coverage error to minimise, score to maximise)."""
    flags = []
    for i, (c, s) in enumerate(points):
        dom = any((c2 <= c and s2 >= s) and (c2 < c or s2 > s) for j, (c2, s2) in enumerate(points) if j != i)
        flags.append(not dom)
    return flags


def stage_select(build: str) -> None:
    fin = [f for f in load(rpath(build, "finalists.json"))["finalists"] if "error" not in f]
    pts = [(f["full"]["coverage"]["error_oct"], f["full"]["score"]) for f in fin]
    front = pareto(pts)
    c = np.array([p[0] for p in pts])
    s = np.array([p[1] for p in pts])
    util = (s - s.min()) / max(1e-9, np.ptp(s)) - (c - c.min()) / max(1e-9, np.ptp(c))
    for f, on, u in zip(fin, front, util):
        f["pareto"], f["utility"] = bool(on), round(float(u), 4)
    chosen, used = [], set()
    for f in sorted(fin, key=lambda f: (not f["pareto"], -f["utility"])):
        if f["family"] not in used and len(chosen) < N_SELECT:
            chosen.append(f)
            used.add(f["family"])
    chosen.sort(key=lambda f: -f["utility"])
    sel = []
    for rank, f in enumerate(chosen, 1):
        sel.append({"rank": rank, "id": f["id"], "family": f["family"], "pareto": f["pareto"], "utility": f["utility"],
                    "score": f["full"]["score"], "coverage_error_oct": f["full"]["coverage"]["error_oct"],
                    "unmet": f["full"]["coverage"]["unmet"]})
    dump(rpath(build, "selection.json"), {
        "build": build,
        "rule": f"Pareto front over Full-tier (coverage error, score) of the {len(fin)} finalists (the start and the "
                f"best of both local-search runs per family); {N_SELECT} candidates, at most one per family (shape diversity), Pareto members "
                "first, then by utility = normalised score - normalised coverage error. Ranked by utility.",
        "finalists": [{"id": f["id"], "family": f["family"], "pareto": f["pareto"], "utility": f["utility"],
                       "score": f["full"]["score"], "coverage_error_oct": f["full"]["coverage"]["error_oct"]} for f in fin],
        "selected": sel})
    for x in sel:
        log(f"[{build}] #{x['rank']} {x['id']} score {x['score']} cov {x['coverage_error_oct']:.3f} pareto {x['pareto']}")


def stage_reference() -> None:
    src = WAVEOPT / "examples" / "designs" / "c4-cross-ribs.json"
    hist = json.loads(src.read_text())
    match = copy.deepcopy(hist)
    match["name"] = "C4 Cross Ribs (002 conditions: free-standing, DE250 throat)"
    match["mount"]["mode"] = "free"
    out = {"source": str(src.relative_to(WAVEOPT)), "note": "Historical design unchanged except the mount. Its 266.6 mm "
           "square casting is outside this study's bounds; it is a compression-driver reference, not a candidate.",
           "design_historical": hist, "design_matching": match, "runs": {}}
    for label, d in (("matching", match), ("historical_conditions", hist)):
        for tier in ("quick", "full"):
            res = solve(d, tier)
            a = res["analysis"]
            out["runs"][f"{label}_{tier}"] = {**summarize(a, full=(tier == "full")), "coverage": coverage(a),
                                             "mesh": mesh_info(d, tier)}
            log(f"[ref] {label} {tier}: {a['score']} cov {coverage(a)['error_oct']:.3f}")
    out["provenance"] = provenance()
    dump(RESULTS / "reference-cross-ribs.json", out)


def stage_crosscheck(build: str) -> None:
    """Selected candidates: local Rust horn-bem Full vs the search backend; 006 also at the real tweeter height."""
    sel = load(rpath(build, "selection.json"))["selected"]
    designs = all_designs(build)
    path = rpath(build, "crosscheck.json")
    out = load(path, {"build": build, "runs": {}})
    for x in sel:
        d = designs[x["id"]]
        runs = out["runs"].setdefault(x["id"], {})
        todo = [("rust_full", d, "full", "rust")]
        if BUILDS[build].get("real_axis_offset_y"):
            real = copy.deepcopy(d)
            real["mount"]["axis_offset_y"] = BUILDS[build]["real_axis_offset_y"]
            todo.append(("real_position_full", real, "full", BACKEND))
        for key, dd, tier, backend in todo:
            if key in runs and "error" not in runs[key]:
                continue
            try:
                res = solve(dd, tier, backend)
                a = res["analysis"]
                runs[key] = {"backend": backend, "axis_offset_y": dd["mount"]["axis_offset_y"],
                             **summarize(a, full=True), "coverage": coverage(a), "mesh": mesh_info(dd, tier),
                             "solve_s": res["elapsed_s"]}
                log(f"[{build}] crosscheck {x['id']} {key}: {a['score']} cov {runs[key]['coverage']['error_oct']:.3f} "
                    f"(search {x['score']} / {x['coverage_error_oct']:.3f}) {res['elapsed_s']}s")
            except Exception as exc:  # noqa: BLE001
                runs[key] = {"backend": backend, "error": str(exc)}
                log(f"[{build}] crosscheck {x['id']} {key} ERROR {exc}")
            dump(path, out)
    out["provenance"] = provenance()
    dump(path, out)


def stage_refine(build: str) -> None:
    """Mesh refinement of the strongest two candidates, plus the strongest two organic ones if not among them."""
    allsel = load(rpath(build, "selection.json"))["selected"]
    sel = allsel[:2] + [x for x in allsel[2:] if x["family"] in ORGANIC_FAMILIES][:max(0, 2 - sum(
        x["family"] in ORGANIC_FAMILIES for x in allsel[:2]))]
    designs = all_designs(build)
    script = WAVEOPT / "scripts" / "dev" / "bem_convergence.py"
    out = load(rpath(build, "refinement.json"), {"build": build, "runs": {}})
    for x in sel:
        if x["id"] in out["runs"] and out["runs"][x["id"]].get("complete"):
            continue
        d = designs[x["id"]]
        tier, scales = "full", [1.0, 0.8, 0.64]
        tri = mesh_info(d, tier)["triangles"]
        if tri * 2.45 > 9000:
            scales = [1.0, 0.9, 0.8] if tri * 1.6 <= 9000 else scales
            tier = "full" if tri * 1.6 <= 9000 else "quick"
        dpath = HERE / ".cache" / f"refine-{x['id']}.json"
        dpath.write_text(json.dumps(d))
        cmd = [sys.executable, str(script), "--design", str(dpath), "--tier", tier, "--scales", *map(str, scales),
               "--frequencies", "2000", "4000", "8000", "16000", "20000", "--max-unknowns", "9000"]
        log(f"[{build}] refine {x['id']} tier {tier} scales {scales} ({tri} tris at 1.0)")
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True)
        lines = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
        out["runs"][x["id"]] = {"tier": tier, "scales": scales, "frequencies_hz": [2000, 4000, 8000, 16000, 20000],
                                "tolerances": {"pressure_l2": 0.02, "impedance": 0.02, "beamwidth_deg": 2.0},
                                "lines": lines, "returncode": p.returncode, "stderr": p.stderr[-800:],
                                "elapsed_s": round(time.time() - t0), "complete": p.returncode == 0}
        dump(rpath(build, "refinement.json"), out)
        log(f"[{build}] refine {x['id']} rc {p.returncode} in {time.time() - t0:.0f}s")
    out["provenance"] = provenance()
    dump(rpath(build, "refinement.json"), out)


# ---------------------------------------------------------------- export

def write_stl(solid, path: Path, name: str) -> None:
    mesh = solid.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    tri = v[np.asarray(mesh.tri_verts)]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    n /= np.where(ln > 0, ln, 1)[:, None]
    rec = np.zeros(len(tri), dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"], rec["v"] = n, tri
    path.write_bytes(name.encode()[:80].ljust(80, b" ") + struct.pack("<I", len(rec)) + rec.tobytes())


def read_stl(path: Path):
    from manifold3d import Manifold, Mesh
    data = path.read_bytes()
    count = struct.unpack_from("<I", data, 80)[0]
    rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84,
                        count=count)
    verts, inv = np.unique(rec["v"].reshape(-1, 3), axis=0, return_inverse=True)
    m = Mesh(np.ascontiguousarray(verts, dtype=np.float32), np.ascontiguousarray(inv.reshape(-1, 3), dtype=np.uint32))
    return Manifold(m)


def export_candidate(build: str, rank: int, sid: str, d: dict, folder: Path) -> dict:
    """Positive casting (no holes), split on the horizontal plane through the throat (y = 0)."""
    from manifold3d import Manifold

    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / ".raw.stl"
    p = subprocess.run([os.environ["WAVEOPT_HORN_CLI"], "wg", "print", "-", "--tier", "preview", "--stl", str(raw),
                        "--no-mesh"], input=json.dumps(d), capture_output=True, text=True, check=True)
    report = json.loads(p.stdout)
    # WaveOpt frame: throat z = 0, mouth z = depth, +Y up. Shift so the rear face sits on z = 0.
    full = read_stl(raw).translate([0.0, 0.0, d["depth"] - report["report"]["size_mm"][2]])
    raw.unlink()
    lo, hi = np.array(full.bounding_box()[:3]), np.array(full.bounding_box()[3:])
    full = full.translate([0.0, 0.0, -lo[2]])
    upper = full.trim_by_plane([0.0, 1.0, 0.0], 0.0)
    lower = full.trim_by_plane([0.0, -1.0, 0.0], 0.0)
    vol = full.volume()

    def sym_diff(a, b):
        return (a - b).volume() + (b - a).volume()

    def bbox(m):
        b = m.bounding_box()
        return [round(b[3] - b[0], 2), round(b[4] - b[1], 2), round(b[5] - b[2], 2)]

    rot_lower = lower.rotate([0.0, 0.0, 180.0])
    seam_u = upper.trim_by_plane([0.0, -1.0, 0.0], -1e-3)  # sliver just above the seam
    seam_l = lower.trim_by_plane([0.0, 1.0, 0.0], -1e-3)
    size = bbox(full)
    checks = {
        "size_mm": size,
        "bounds_ok": bool(BOUNDS["width"][0] - TOL <= size[0] <= BOUNDS["width"][1] + TOL
                          and BOUNDS["height"][0] - TOL <= size[1] <= BOUNDS["height"][1] + TOL
                          and BOUNDS["ratio"][0] - 0.01 <= size[0] / size[1] <= BOUNDS["ratio"][1] + 0.01
                          and size[2] <= BUILDS[build]["depth_cap"] + TOL),
        "depth_cap_mm": BUILDS[build]["depth_cap"],
        "watertight": {k: m.status().name == "NoError" and not m.is_empty() for k, m in
                       (("full", full), ("upper", upper), ("lower", lower))},
        "genus": {"full": full.genus(), "upper": upper.genus(), "lower": lower.genus()},
        "components": {"full": len(full.decompose()), "upper": len(upper.decompose()), "lower": len(lower.decompose())},
        "volume_cm3": {"full": round(vol / 1000, 2), "upper": round(upper.volume() / 1000, 2),
                       "lower": round(lower.volume() / 1000, 2)},
        "reassembly_rel": sym_diff(upper + lower, full) / vol,
        "volume_balance_rel": abs(upper.volume() + lower.volume() - vol) / vol,
        "seam_area_mm2": {"upper": round(seam_u.volume() / 1e-3, 1), "lower": round(seam_l.volume() / 1e-3, 1)},
        "c2_halves_mismatch_rel": sym_diff(rot_lower, upper) / upper.volume(),
        "half_size_mm": {"upper": bbox(upper), "lower": bbox(lower)},
        "a1_bed_side_clearance_mm": round((256.0 - size[0]) / 2, 2),
        "est_concrete_kg": round(vol / 1e6 * 2.3, 2),
        "stl_tier": "preview (2.5-10 mm targets); regenerate masters at the WaveOpt `print` tier from design.json",
    }
    checks["seam_match_rel"] = abs(checks["seam_area_mm2"]["upper"] - checks["seam_area_mm2"]["lower"]) / max(
        1.0, checks["seam_area_mm2"]["upper"])
    checks["ok"] = bool(checks["bounds_ok"] and all(checks["watertight"].values())
                        and checks["components"] == {"full": 1, "upper": 1, "lower": 1}
                        and checks["reassembly_rel"] < 1e-4 and checks["seam_match_rel"] < 1e-3
                        and checks["c2_halves_mismatch_rel"] < 0.01)
    tag = f"{build} #{rank} {sid}"
    write_stl(full, folder / "full.stl", f"{tag} full casting mm")
    write_stl(upper, folder / "upper.stl", f"{tag} upper half mm")
    write_stl(lower, folder / "lower.stl", f"{tag} lower half mm")
    # Cabinet / mounting dimensions for follow-up work.
    tp = d["faceplate"]["thickness"]
    body = full.trim_by_plane([0.0, 0.0, -1.0], -(size[2] - tp - 0.01))
    checks["rear_body_mm"] = bbox(body)[:2]
    checks["flange_thickness_mm"] = tp
    if build == "006":
        clr = 0.6
        checks["cabinet"] = {
            "pocket_mm": [round(size[0] + 2 * clr, 2), round(size[1] + 2 * clr, 2)],
            "pocket_depth_mm": tp,
            "min_through_opening_mm": [round(checks["rear_body_mm"][0] + 2 * clr, 2),
                                       round(checks["rear_body_mm"][1] + 2 * clr, 2)],
            "body_behind_baffle_front_mm": round(size[2], 2),
            "screw_ledge_mm": [round((size[0] - checks["rear_body_mm"][0]) / 2, 2),
                               round((size[1] - checks["rear_body_mm"][1]) / 2, 2)],
            "screw_ledge_ok": bool(min(size[0] - checks["rear_body_mm"][0],
                                       size[1] - checks["rear_body_mm"][1]) / 2 >= 25.4 - 1e-6),
            "tweeter_motor_behind_casting_mm": 34.7,
            "note": "0.6 mm fit clearance as in 006/build.json. The current baffle wants a 1 in screw ledge between the "
                    "pocket and the through-opening; screw_ledge_mm is what this casting leaves (body measured just "
                    "under the flange). Fixed-cabinet rules are rechecked when 006/cad/build006.py adopts a candidate.",
        }
    else:
        checks["mounting"] = {"rear_plate_mm": 18, "bolt_pattern": "2 x M6 on 76 mm at 45 deg (holes not cut)"}
    design = copy.deepcopy(d)
    design["name"] = f"WGS2 {build} #{rank} {FAMILIES[d['name'].split('-')[1]]['name']} ({sid})"
    (folder / "design.json").write_text(json.dumps(design, indent=1))
    (folder / "checks.json").write_text(json.dumps(checks, indent=1))
    return checks


def stage_export(build: str) -> None:
    import shutil

    sel = load(rpath(build, "selection.json"))["selected"]
    for old in CANDIDATES.glob(f"{build}-*"):  # selections change between runs; keep only the current set
        shutil.rmtree(old)
    designs = all_designs(build)
    for x in sel:
        folder = CANDIDATES / f"{build}-{x['rank']}-{x['family'].lower()}"
        c = export_candidate(build, x["rank"], x["id"], designs[x["id"]], folder)
        log(f"[{build}] export {folder.name}: ok={c['ok']} size {c['size_mm']} reassembly {c['reassembly_rel']:.2e} "
            f"c2 {c['c2_halves_mismatch_rel']:.2e} comps {c['components']}")


# ---------------------------------------------------------------- findings (hosted explorer data)

def _r(x, nd: int = 3):
    """Round floats recursively so the published JSON stays small."""
    if isinstance(x, float):
        return round(x, nd) if math.isfinite(x) else None
    if isinstance(x, list):
        return [_r(v, nd) for v in x]
    if isinstance(x, dict):
        return {k: _r(v, nd) for k, v in x.items()}
    return x


def _curves(a: dict, polars: bool = False) -> dict:
    keys = ["score", "verdict", "subscores", "median_beamwidth", "pattern_control_hz", "lobing_db", "freqs",
            "beamwidth_h", "beamwidth_v", "coverage", "notes_good", "notes_bad"]
    if polars:
        keys += ["angles", "norm_h", "norm_v"]
    return {k: a[k] for k in keys if k in a}


def _compact(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False))


def stage_findings(run_id: str, title: str | None = None, notes: list[str] | None = None) -> None:
    """Publish a run for the hosted explorer: <FINDINGS>/<run_id>/run.json plus one points file per build, and the
    run list in <FINDINGS>/index.json. Every solved design is included so any point opens in the studio."""
    out = FINDINGS / run_id
    out.mkdir(parents=True, exist_ok=True)
    run = {"id": run_id, "title": title or f"Waveguide search · {run_id}", "generated": time.strftime("%Y-%m-%d"),
           "targets": {"h_deg": TARGET_H, "v_deg": TARGET_V, "band_hz": list(BAND)}, "bounds": BOUNDS,
           "families": {k: {"name": v["name"], "blurb": v["blurb"]} for k, v in FAMILIES.items()}, "builds": {},
           "notes": notes or []}
    for build in BUILDS:
        if not rpath(build, "selection.json").exists():
            continue
        screen = load(rpath(build, "screen.json"))
        fin = {f["id"]: f for f in load(rpath(build, "finalists.json"))["finalists"] if "error" not in f}
        sel = load(rpath(build, "selection.json"))
        ref = load(rpath(build, "refinement.json"), {"runs": {}})
        xc = load(rpath(build, "crosscheck.json"), {"runs": {}})
        lsearch = load(rpath(build, "localsearch.json"), {"families": {}})["families"]
        sdata = load(rpath(build, "samples.json"))
        designs = all_designs(build)
        run.setdefault("provenance", screen.get("provenance"))
        cands = []
        for x in sel["selected"]:
            f = fin[x["id"]]
            folder = CANDIDATES / f"{build}-{x['rank']}-{x['family'].lower()}"
            checks = load(folder / "checks.json", {})
            cands.append({**x, "design": designs[x["id"]], "why": f["why"], "quick": f["quick"],
                          "full": _curves(f["full"], polars=True), "mesh": f["mesh"], "checks": checks,
                          "refinement": ref["runs"].get(x["id"]),
                          "crosscheck": {k: _curves(v) | {"backend": v.get("backend"), "axis_offset_y": v.get("axis_offset_y")}
                                         for k, v in xc["runs"].get(x["id"], {}).items() if "error" not in v}})
        finalists = [{"id": f["id"], "family": f["family"], "why": f["why"], "pareto": s.get("pareto"),
                      "utility": s.get("utility"), "quick": f["quick"], "full": _curves(f["full"])}
                     for f in fin.values() for s in [next((y for y in sel["finalists"] if y["id"] == f["id"]), {})]]
        origin = {}
        for fam, runs in lsearch.items():
            for r in runs:
                for e in r["evals"]:
                    origin[e["id"]] = f"local-{r['kind']}"
        points = []
        for pid, r in screen["results"].items():
            if "error" in r or pid not in designs:
                continue
            cov = r["coverage"]
            points.append({"id": pid, "family": r["family"], "origin": origin.get(pid, "sample"), "score": r["score"],
                           "cov": cov["error_oct"], "bw": r["median_beamwidth"],
                           "geo": [cov["h"]["geo_mean_deg"], cov["v"]["geo_mean_deg"]], "freqs": r["freqs"],
                           "beamwidth_h": r["beamwidth_h"], "beamwidth_v": r["beamwidth_v"],
                           "subscores": r["subscores"], "design": designs[pid]})
        _compact(out / f"{build}-points.json", _r(points))
        run["builds"][build] = _r({
            "title": BUILDS[build]["title"], "assumptions": BUILDS[build]["assumptions"],
            "depth_cap": BUILDS[build]["depth_cap"], "rule": sel["rule"], "candidates": cands,
            "finalists": finalists, "points": f"{build}-points.json", "n_points": len(points),
            "localsearch": {fam: [{k: r[k] for k in ("start", "kind", "best", "start_objective", "best_objective",
                                                     "solves", "rejected")} for r in runs]
                            for fam, runs in lsearch.items()},
            "sampling": {fam: {"drawn": sdata["families"][fam]["n_drawn"], "valid": sdata["families"][fam]["n_valid"],
                               "rejections": sdata["families"][fam]["rejections_by_reason"]} for fam in fams(build)},
            "mesh_repairs": len([x for x in load(UNFOLDED, []) if str(x.get("name", "")).startswith(build)]),
        })
    refp = RESULTS / "reference-cross-ribs.json"
    if refp.exists():
        r = load(refp)
        run["reference"] = _r({"note": r["note"], "design": r["design_matching"],
                               "runs": {k: _curves(v) | {"mesh": v.get("mesh")} for k, v in r["runs"].items()}})
    _compact(out / "run.json", run)
    idx_path = FINDINGS / "index.json"
    idx = load(idx_path, {"runs": []})
    entry = {"id": run_id, "title": run["title"], "generated": run["generated"], "builds": list(run["builds"]),
             "waveopt_commit": (run.get("provenance") or {}).get("waveopt_commit"),
             "backend": (run.get("provenance") or {}).get("backend")}
    idx["runs"] = [e for e in idx["runs"] if e["id"] != run_id] + [entry]
    dump(idx_path, idx)
    counts = ", ".join(f"{b}: {v['n_points']} points" for b, v in run["builds"].items())
    log(f"wrote findings/{run_id} ({counts})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["sample", "screen", "localsearch", "rescore", "select", "reference",
                                      "crosscheck", "refine", "export", "findings", "all"])
    ap.add_argument("--run-id", default=os.environ.get("WGS_RUN_ID", "latest"), help="findings: run folder name")
    ap.add_argument("--title", default=None, help="findings: run title")
    ap.add_argument("--note", action="append", default=[], help="findings: note shown above the run (repeatable)")
    ap.add_argument("--build", nargs="+", default=list(BUILDS), choices=list(BUILDS))
    ap.add_argument("--family", nargs="+", choices=list(FAMILIES))
    a = ap.parse_args()
    if a.stage != "findings":
        check_pin()
    stages = ["sample", "screen", "localsearch", "rescore", "select", "export"] if a.stage == "all" else [a.stage]
    for st in stages:
        if st == "reference":
            stage_reference()
        elif st == "findings":
            stage_findings(a.run_id, a.title, a.note)
        else:
            for b in a.build:
                if st == "screen":
                    stage_screen(b, a.family)
                else:
                    {"sample": stage_sample, "localsearch": stage_localsearch, "rescore": stage_rescore,
                     "select": stage_select, "refine": stage_refine, "crosscheck": stage_crosscheck,
                     "export": stage_export}[st](b)
    if a.stage == "all":
        stage_reference()
        for b in a.build:
            stage_crosscheck(b)
        if _CLOUD is not None:
            _CLOUD.stop()  # GPU work is done; the rest is local
        for b in a.build:
            stage_refine(b)
        stage_findings(a.run_id, a.title, a.note)


if __name__ == "__main__":
    main()
