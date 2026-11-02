"""Waveguide search 2.0 (wgs2): rectangular two-half concrete castings for the gooey-audio 002 and 006 builds.

Run 2026-10-27/28 from the speakers repo against WaveOpt 76a19e8; results published as findings/wgs2. Kept so the
run can be reproduced and so its search metadata (constraints, limits) can be republished with `meta`.
"""

from __future__ import annotations

import copy

from waveopt_studio.explore import put

ID = "wgs2"
TITLE = "Waveguide search 2.0 \u00b7 rev 2 (002 DE250 + 006 SB26ADC)"
N_VALID = 48
N_SELECT = 6
MAX_PER_FAMILY = 1
LOCAL_BUDGET = 20
IGNORE_CHECKS: tuple[str, ...] = ()  # WaveOpt instant-check warnings that are not rejections
REFERENCE = True  # the C4 Cross Ribs reference stage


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


def seed_offset(build: str) -> int:
    return int(build)


def reasons(build: str, d: dict, chk: dict) -> list[str]:
    """Spec rejections on top of WaveOpt's instant checks: casting bounds, depth cap, 180-degree symmetry."""
    out = []
    pw, ph = chk["plate_size_mm"]
    (wl, wh), (hl, hh), (rl, rh) = BOUNDS["width"], BOUNDS["height"], BOUNDS["ratio"]
    if not (wl - TOL <= pw <= wh + TOL and hl - TOL <= ph <= hh + TOL and rl - 0.01 <= pw / ph <= rh + 0.01):
        out.append(f"bounds: plate {pw:.1f} x {ph:.1f} mm")
    if chk["overall_depth_mm"] > BUILDS[build]["depth_cap"] + TOL:
        out.append(f"depth: {chk['overall_depth_mm']:.1f} mm > cap")
    return out + c2_problems(d)


def casting_checks(build: str, d: dict, size: list[float], rear_body: list[float]) -> dict:
    """Spec checks on the exported casting; `ok` joins the generic watertight/halves checks."""
    out = {
        "bounds_ok": bool(BOUNDS["width"][0] - TOL <= size[0] <= BOUNDS["width"][1] + TOL
                          and BOUNDS["height"][0] - TOL <= size[1] <= BOUNDS["height"][1] + TOL
                          and BOUNDS["ratio"][0] - 0.01 <= size[0] / size[1] <= BOUNDS["ratio"][1] + 0.01
                          and size[2] <= BUILDS[build]["depth_cap"] + TOL),
        "depth_cap_mm": BUILDS[build]["depth_cap"],
        "a1_bed_side_clearance_mm": round((256.0 - size[0]) / 2, 2),
    }
    out["ok"] = out["bounds_ok"]
    if build == "006":
        clr = 0.6
        out["cabinet"] = {
            "pocket_mm": [round(size[0] + 2 * clr, 2), round(size[1] + 2 * clr, 2)],
            "pocket_depth_mm": d["faceplate"]["thickness"],
            "min_through_opening_mm": [round(rear_body[0] + 2 * clr, 2), round(rear_body[1] + 2 * clr, 2)],
            "body_behind_baffle_front_mm": round(size[2], 2),
            "screw_ledge_mm": [round((size[0] - rear_body[0]) / 2, 2), round((size[1] - rear_body[1]) / 2, 2)],
            "screw_ledge_ok": bool(min(size[0] - rear_body[0], size[1] - rear_body[1]) / 2 >= 25.4 - 1e-6),
            "tweeter_motor_behind_casting_mm": 34.7,
            "note": "0.6 mm fit clearance as in 006/build.json. The current baffle wants a 1 in screw ledge between the "
                    "pocket and the through-opening; screw_ledge_mm is what this casting leaves (body measured just "
                    "under the flange). Fixed-cabinet rules are rechecked when 006/cad/build006.py adopts a candidate.",
        }
    else:
        out["mounting"] = {"rear_plate_mm": 18, "bolt_pattern": "2 x M6 on 76 mm at 45 deg (holes not cut)"}
    return out


# Search metadata for the /findings explorer: what was asked, what was fixed, what was varied and what limited it.
SEARCH = {
    "question": "Rectangular waveguides cast in concrete as two identical halves, for the 002 (free-standing DE250) "
                "and 006 (SB26ADC flush in the cabinet baffle) builds.",
    "dates": ["2026-10-27", "2026-10-28"],
    "constraints": [
        ["Mouth shapes", "rounded rectangle, rectangular superellipse (n 3-10)"],
        ["Front", "flat faceplate flange only (the rolled lip did not exist yet)"],
        ["Mount / BEM boundary", "002: free-standing part alone (`mount.mode: free`); 006: flush, centred in the 006 "
                                 "cabinet baffle (`baffle`). Fixed per build, not searched."],
        ["Casting size", "W 210-230 x H 145-175 mm incl. flange, W/H 1.3-1.6"],
        ["Depth cap", "002 <= 120 mm, 006 <= 90 mm incl. rear mount"],
        ["Manufacture", "two identical halves split through the throat (180 deg symmetry)"],
        ["Target", "100 deg H x 70 deg V (-6 dB) over 1.6-16.5 kHz"],
        ["Drivers", "002: B&C DE250 (25.4 mm exit, 0 deg); 006: SB26ADC dome, faceplate removed (assumed geometry)"],
    ],
    "tags": {"mounts": ["free", "baffle"], "shapes": ["rectangle", "superellipse"], "fronts": ["flange"],
             "drivers": ["B&C DE250", "SB26ADC"]},
    "budget": {"samples_per_family": N_VALID, "local_solves_per_run": LOCAL_BUDGET, "screen_tier": "quick",
               "rescore_tier": "full"},
    "limitations": [
        "Mount mode was fixed per build, never a search parameter: 002 was only ever simulated free-standing and 006 only "
        "in its cabinet baffle.",
        "Solved on WaveOpt 76a19e8, before the free-mount BEM mesh fix (#26, 94e67ed). 43 BEAT solves needed the "
        "duplicate-vertex repair; re-solving 002's six candidates on main moved scores by -0.3 to +0.8 points and "
        "coverage error by <= 0.005 oct. 006's baffle meshes are unchanged.",
        "The slim printed outer body and max-overhang default arrived after the run, so 002's radiating body differs "
        "on current main.",
        "Local search had 20 Quick solves per run and most runs were still improving.",
        "006's dome geometry is assumed, not measured; its mesh refinement fails at 16-20 kHz.",
    ],
}
