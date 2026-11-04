"""Waveguide search 4 (wgs4): the wgs3 ellipse brought down to a TPU mould in two halves, as the final DE250 casting.

Owner brief (2026-11-03): the final free-standing horn for the B&C DE250, cast in concrete. It should look and
behave like wgs3 fs-EXR-Lb020 (ellipse with softened Cross Ribs), with a rolled lip and a slim body (lip taper 90
deg, no conical fill behind the lip), and bolt straight onto the driver's M6 studs through a 12 mm concrete flange,
as the printed "DE250 validation · Round 130 ALTERED · through-bolt" test part does. The mould must print on a
Bambu Lab A1 in halves, not quadrants. A halves core slab is (W + 24) x (H + 64) mm, so the front can be at most
about 230 x 190 mm: Lb020 (340 x 275 with a lip) does not fit and has to be re-optimised at about 0.66 scale.
"""

from __future__ import annotations

import copy

from specs import wgs3
from specs.wgs3 import symmetry_problems
from waveopt_studio.explore import put
from waveopt_studio.mould import MOULD

ID = "wgs4"
TITLE = "Waveguide search 4 · final DE250 ellipse (rolled lip, A1 halves mould)"
N_VALID = 40
N_SELECT = 4
MAX_PER_FAMILY = 3
LOCAL_BUDGET = 40
FINE_SCALE = 0.75
IGNORE_CHECKS = ("bed",)  # the casting is not printed; the halves mould fit replaces the bed check

TARGET_H, TARGET_V = wgs3.TARGET_H, wgs3.TARGET_V  # same targets as wgs2 / wgs3, so the scores compare
BAND = wgs3.BAND
BED = (256.0, 256.0, 256.0)  # Bambu Lab A1
BED_MARGIN = 2.0
REAR = 14.0  # 12 mm through-bolt flange + 2 mm of column; a 1/2 in birch brace adds 12.7 mm of bore behind it
FLANGE = 12.0  # concrete flange under the M6 nuts (validation print: 8 mm in PLA)
WALL = 10.0  # concrete minimum (waveopt_studio.mould.CONCRETE_MIN_MM)

BUILDS: dict[str, dict] = {
    "fh": {
        "title": "Final free-standing ellipse · B&C DE250, halves mould",
        "seed_offset": 4,
        "depth_range": (50.0, 150.0),
        "assumptions": [
            "B&C DE250-8, 25.4 mm (1 in) exit; throat wall angle 0 deg (as wgs3).",
            "Free-standing (WaveOpt mount 'free'): the casting alone radiates; no baffle and no cabinet under it. The "
            "rear face is closed flat (the driver body behind it is not modelled).",
            "Elliptical mouth (rim 'oval'), W/H 1.0-1.6, rolled-lip front only (10-25 mm radius) with a 90 deg lip "
            "taper: the outer body follows the wall, with no cone behind the lip.",
            "Concrete body: wall 10 mm, max overhang 90 deg, no base. Rear plate 14 mm with a flat 12 mm through-bolt "
            "flange, 2 x M6 clearance holes on a 76 mm circle at 0 deg (3 and 9 o'clock), drilled after casting.",
            "Size limit: the TPU mould in halves (docs/tpu-mould.md: 12 mm wall, 20 mm ears along the seam, 10 mm "
            "slab) must fit a Bambu Lab A1, 256 x 256 x 256 mm, with 2 mm to spare. The seam runs across the long "
            "axis, so the core is (W + 24) x (H + 64) mm.",
            "Both mirror planes kept: quarter-symmetric BEM and two mirror-image mould halves.",
            "Coverage judged from 1.6 kHz (DE250 recommended crossover) to 16.5 kHz against 100 deg H x 70 deg V.",
        ],
        "base": {
            "throat": {"diameter": 25.4, "angle_deg": 0.0},
            "faceplate": {"style": "roundover", "lip_radius": 14.0, "lip_taper_deg": 90, "margin": 15.0,
                          "thickness": 12.0, "corner_radius": 20, "hole_count": 0, "hole_diameter": 5.5,
                          "hole_inset": 9, "countersink": False},
            "mount": {"mode": "free", "baffle_width": 300, "baffle_height": 300, "box_depth": 240, "edge_radius": 12,
                      "axis_offset_y": 0},
            "print": {"wall": WALL, "rear_thickness": REAR, "ledge": "flat", "max_overhang_deg": 90,
                      "driver": {"kind": "compression", "bolt_count": 2, "bolt_circle": 76.0, "hole_diameter": 8,
                                 "hole_depth": FLANGE, "angle_deg": 0, "hole_style": "through",
                                 "thread_diameter": 6, "thread_pitch": 0, "thread_clearance": 0.3,
                                 "body_diameter": 120.396, "body_length": 71.628},
                      "base": {"kind": "none"}, "bed": list(BED)},
        },
        "knobs": [],
        "families": ["EXR", "EL"],
    },
}

COMMON_PROFILE = wgs3.COMMON_PROFILE
LIP_RANGE = (10.0, 25.0)  # >= print.wall; clamped to <= depth / 2 (WaveOpt rule)

COMMON_KNOBS = [
    ("mouth_w", 150.0, 215.0),
    ("aspect", 1.0, 1.6),
    ("depth_u", 0.0, 1.0),
    ("front_size", 0.0, 1.0),
    ("profile.guide_fraction", 0.80, 0.98),
    ("profile.os_k", 0.2, 1.6),
    ("profile.term_s", 0.15, 0.85),
    ("profile.term_n", 2.5, 8.0),
    ("profile.term_s_hv", -0.15, 0.4),
    ("morph.rate", 1.0, 4.0),
]
DERIVED = ("mouth_w", "aspect", "depth_u", "front_size")
CATEGORICAL = wgs3.CATEGORICAL
ORGANIC_FAMILIES = wgs3.ORGANIC_FAMILIES

FAMILIES: dict[str, dict] = {
    # Lb020's family; flute depth scaled with the mouth (wgs3: 1.5-4.0 mm on a ~300 mm mouth).
    "EXR": {**wgs3.FAMILIES["EXR"], "knobs": [("creases.0.amplitude_deg", -4.0, -1.0),
                                              ("creases.0.sharpness", 2.0, 6.0), ("flutes.depth", 1.0, 3.0)]},
    "EL": wgs3.FAMILIES["EL"],  # plain control: how much the ribs buy at this size
}


def _lb020_seed() -> dict:
    """wgs3 fs-EXR-Lb020 (lip version) with the mouth, depth and flutes scaled by 0.66 to fit the halves mould."""
    s = 0.66
    lo, hi = BUILDS["fh"]["depth_range"]
    return {"mouth_w": 293.678 * s, "aspect": 293.678 / 227.648, "depth_u": (99.745 * s - lo) / (hi - lo),
            "front_size": (21.629 * s - LIP_RANGE[0]) / (LIP_RANGE[1] - LIP_RANGE[0]),
            "profile.guide_fraction": 0.842, "profile.os_k": 0.39, "profile.term_s": 0.513, "profile.term_n": 6.901,
            "profile.term_s_hv": 0.099, "morph.rate": 2.499, "creases.0.amplitude_deg": -1.183,
            "creases.0.sharpness": 3.638, "flutes.depth": 2.693 * s}


# Knob values (physical units) solved alongside the random samples and used as extra local-search starts.
SEEDS = {"EXR": [{"why": "fs-EXR-Lb020 (wgs3 #4) scaled by 0.66 to fit the halves mould", "values": _lb020_seed()}]}


def seed_offset(build: str) -> int:
    return BUILDS[build]["seed_offset"]


def build_design(build: str, fam: str, values: dict[str, float]) -> dict:
    """Physical design from knob values (WaveOpt design JSON, mm and degrees)."""
    b, f = BUILDS[build], FAMILIES[fam]
    d = copy.deepcopy(b["base"])
    d.update({"name": "", "rim": {"shape": "oval", "width": 200, "height": 140, "corner_radius": 20, "exponent": 4},
              "depth": 100, "profile": dict(COMMON_PROFILE), "creases": [], "crease_twist_deg": 0.0,
              "morph": {"fixed_part": 0.0, "rate": 2.0},
              "flutes": {"count": 0, "depth": 0.0, "sharpness": 2.0, "start": 0.0, "end": 0.92, "phase_deg": 0.0}})
    for k, v in f["set"].items():
        put(d, k, copy.deepcopy(v))
    w = values["mouth_w"]
    d["rim"]["width"] = round(w, 3)
    d["rim"]["height"] = round(w / values["aspect"], 3)
    lo, hi = b["depth_range"]
    d["depth"] = round(lo + values["depth_u"] * (hi - lo), 3)
    u = values["front_size"]
    d["faceplate"]["lip_radius"] = round(min(LIP_RANGE[0] + u * (LIP_RANGE[1] - LIP_RANGE[0]), 0.5 * d["depth"]), 3)
    for k, v in values.items():
        if k in DERIVED:
            continue
        if k in CATEGORICAL:
            opts = CATEGORICAL[k]
            put(d, k, opts[min(len(opts) - 1, int(v * len(opts)))])
            continue
        put(d, k, round(float(v), 4))
    return d


def mould_envelope(plate_w: float, plate_h: float, depth_total: float) -> dict:
    """Bounding boxes of the halves TPU mould (python/waveopt_studio/mould.py `_frame`) in print pose, with the seam
    across the long axis (build_mould picks the seam that fits). The core is the block plus the seam ears along the
    seam and the slab under the plug; each half is half the block across the seam (plus the key bump), as long as the
    core, and lies on its outer face, so its height is half the core width."""
    wall, ear, base, key = MOULD["wall"], MOULD["ear"], MOULD["base"], MOULD["key"]
    across, along = max(plate_w, plate_h), min(plate_w, plate_h)
    core = [round(across + 2 * wall, 1), round(along + 2 * (wall + ear), 1), round(depth_total + base, 1)]
    half = [round(depth_total, 1), core[1], round(across / 2 + wall + key, 1)]
    lim = [x - BED_MARGIN for x in BED]

    def fits(s):
        return all(a <= b for a, b in zip(sorted(s[:2]), sorted(lim[:2]))) and s[2] <= lim[2]

    return {"core_mm": core, "half_mm": half, "bed_mm": list(BED), "margin_mm": BED_MARGIN,
            "fits": bool(fits(core) and fits(half)),
            "spare_mm": round(min(lim[0] - core[0], lim[1] - core[1], lim[2] - core[2]), 1)}


def reasons(build: str, d: dict, chk: dict) -> list[str]:
    out = []
    pw, ph = chk["plate_size_mm"]
    env = mould_envelope(pw, ph, chk["overall_depth_mm"])
    if not env["fits"]:
        out.append(f"mould: halves core {env['core_mm'][0]:.0f} x {env['core_mm'][1]:.0f} mm exceeds the A1 bed")
    return out + symmetry_problems(d)


def casting_checks(build: str, d: dict, size: list[float], rear_body: list[float]) -> dict:
    """The halves mould fit: the analytic envelope and the real mould parts (the lip parts at its widest point)."""
    env = mould_envelope(size[0], size[1], size[2])
    out = {"mould": {"envelope": env, "fits": env["fits"]}, "ok": env["fits"],
           "mounting": {"rear_plate_mm": REAR, "flange_mm": FLANGE,
                        "bolt_pattern": "2 x M6 through-bolts on 76 mm at 0 deg (holes drilled after casting)"}}
    from waveopt_studio.mould import _print_pose, build_mould
    from waveopt_studio.split import part_report

    built = build_mould(d, "preview", split=2)
    parts = {n: part_report(_print_pose(n, m, built["seam"]), [x - BED_MARGIN for x in BED]) for n, m in built["parts"]}
    out["mould"].update({
        "built": True, "seam": built["seam"],
        "parts": {n: {"size_mm": [round(x, 1) for x in p["size_mm"]], "fits_bed": p["fits_bed"]} for n, p in parts.items()},
        "release": {n: {"locked": r["locked"], "undercut_cm3_per_mm": round(r["undercut_cm3_per_mm"], 3)}
                    for n, r in built["report"]["release"].items()},
        "concrete_kg": round(built["report"]["concrete"]["kg"], 2),
        "tpu_g": round(built["report"]["tpu"]["est_grams"]),
    })
    out["mould"]["fits"] = all(p["fits_bed"] for p in parts.values())
    out["ok"] = out["mould"]["fits"]
    return out


SEARCH = {
    "question": "The final free-standing DE250 horn: wgs3's best ellipse (fs-EXR-Lb020) re-optimised with a rolled "
                "lip, a slim concrete body and a 12 mm through-bolt flange, small enough that its TPU mould prints in "
                "two halves on a Bambu Lab A1.",
    "constraints": [
        ["Mouth shape", "ellipse only (WaveOpt rim 'oval'), W/H 1.0-1.6, mouth width 150-215 mm"],
        ["Front", "rolled lip only, 10-25 mm radius (<= depth/2), 90 deg lip taper (no cone behind the lip)"],
        ["Mount / BEM boundary", "free-standing part alone (`mount.mode: free`): no baffle, no cabinet"],
        ["Size limit", "TPU mould in halves must fit a Bambu Lab A1, 256 x 256 x 256 mm (2 mm spare): front about "
                       "<= 230 x 190 mm"],
        ["Depth", "horn 50-150 mm + 14 mm rear plate"],
        ["Mounting", "flat 12 mm concrete flange, 2 x M6 through-bolts on 76 mm at 0 deg; wall 10 mm"],
        ["Families", "EXR (Lb020's softened Cross Ribs), seeded with Lb020 scaled by 0.66; EL as a plain control"],
        ["Target", "100 deg H x 70 deg V (-6 dB) over 1.6-16.5 kHz (same as wgs2 / wgs3)"],
        ["Driver", "B&C DE250, 25.4 mm exit, 0 deg wall angle"],
    ],
    "tags": {"mounts": ["free"], "shapes": ["oval"], "fronts": ["roundover"], "drivers": ["B&C DE250"]},
    "limitations": [
        "The cabinet top, the driver body, the birch brace and the stand are not in the BEM model: the casting "
        "radiates alone in free space.",
        "The parametric BEM drives a piston at the throat. The as-built bore (14 mm rear plate plus the 12.7 mm "
        "brace) is not modelled; the validation study found a bore moves the polars by about 1 dB at 90 deg.",
        "Two families only (EXR and the EL control), seeded from wgs3's Lb020; a smaller search than wgs3.",
        "Solved with the local horn-bem (collocation Burton-Miller, f32) on 4 CPUs; finalists are re-solved at a "
        "finer mesh, not with a second solver.",
    ],
}
