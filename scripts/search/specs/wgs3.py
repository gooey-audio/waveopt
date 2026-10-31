"""Waveguide search 3 (wgs3): free-standing elliptical horns for the B&C DE250, cast in concrete from a TPU mould.

Owner brief (2026-10-31): a horn that sits on top of a cabinet, not in a baffle, so the BEM models the casting alone
(`mount.mode: free`). Elliptical mouth only. The front is searched too: a flat faceplate flange or the rolled lip
(gooey-audio/waveopt#27). The one hard limit is the mould: printed in quadrants, every mould part must fit a Bambu
Lab A1 (256 x 256 x 256 mm).
"""

from __future__ import annotations

import copy

from waveopt_studio.explore import put
from waveopt_studio.mould import MOULD

ID = "wgs3"
TITLE = "Waveguide search 3 · free-standing ellipse (DE250, A1 quadrant mould)"
N_VALID = 48
N_SELECT = 8
MAX_PER_FAMILY = 2  # wgs2 learning: one per family hid good siblings
LOCAL_BUDGET = 40  # wgs2 learning: 20-solve runs were still improving
FINE_SCALE = 0.75  # finalists are re-solved at Full x this BEM mesh scale (gooey-audio/waveopt#31)
# The casting is not printed, so the print-bed warning does not apply; the mould fit below replaces it.
IGNORE_CHECKS = ("bed",)

TARGET_H, TARGET_V = 100.0, 70.0  # same as wgs2, so the runs are comparable
BAND = (1600.0, 16500.0)  # DE250 1.6 kHz recommended crossover to the studio's directivity ceiling
BED = (256.0, 256.0, 256.0)  # Bambu Lab A1
BED_MARGIN = 2.0  # mm kept clear of the bed edge
REAR = 18.0  # rear plate behind the throat

BUILDS: dict[str, dict] = {
    "fs": {
        "title": "Free-standing ellipse · B&C DE250, no baffle",
        "seed_offset": 3,
        "depth_range": (50.0, 220.0),
        "assumptions": [
            "B&C DE250-8, 25.4 mm (1 in) exit; throat wall angle 0 deg (as wgs2 002).",
            "Free-standing (WaveOpt mount 'free'): the casting alone radiates; no baffle and no cabinet under it. "
            "Its outer body, flange edge or lip are part of the mouth termination. The rear face is closed flat (the "
            "driver body behind it is not modelled). The cabinet top the horn sits on is not modelled either.",
            "Elliptical mouth (rim shape 'oval'), W/H 1.0-2.0. The front is a flat 12 mm flange or a rolled lip; both "
            "are part of the free-standing BEM body.",
            "Rear plate 18 mm with a flat boss for 2 x M6 on a 76 mm circle (holes not cut). No base: a stand or "
            "brackets carry the horn (print.base none); the body is set explicitly (wall 10 mm, max overhang 90 deg).",
            "Size limit: the TPU mould in quadrants (docs/tpu-mould.md: 12 mm wall, 20 mm ears, 10 mm slab) must fit "
            "a Bambu Lab A1 bed, 256 x 256 x 256 mm, with 2 mm to spare. No other size or weight limit.",
            "Both mirror planes kept (no twist, mirrored organic flow only): quarter-symmetric BEM models and four "
            "mirror-image mould quadrants.",
            "Coverage judged from 1.6 kHz (DE250 recommended crossover) to 16.5 kHz against 100 deg H x 70 deg V.",
        ],
        "base": {
            "throat": {"diameter": 25.4, "angle_deg": 0.0},
            "faceplate": {"style": "flange", "lip_radius": 20.0, "margin": 15.0, "thickness": 12.0, "corner_radius": 20,
                          "hole_count": 0, "hole_diameter": 5.5, "hole_inset": 9, "countersink": False},
            "mount": {"mode": "free", "baffle_width": 300, "baffle_height": 300, "box_depth": 240, "edge_radius": 12,
                      "axis_offset_y": 0},
            "print": {"wall": 10, "rear_thickness": REAR, "ledge": "flat", "max_overhang_deg": 90,
                      "driver": {"kind": "compression", "bolt_count": 2, "bolt_circle": 76.0, "hole_diameter": 8,
                                 "hole_depth": 12, "angle_deg": 45},
                      "base": {"kind": "none"}, "bed": list(BED)},
        },
        "knobs": [],
        "families": ["EL", "ELF", "EXR", "EUR", "EOP", "EOC", "EOB"],
    },
}

COMMON_PROFILE = {
    "coverage_mode": "auto", "coverage_h_deg": TARGET_H, "coverage_v_deg": TARGET_V, "guide_fraction": 0.9,
    "os_k": 0.5, "term_s": 0.5, "term_s_hv": 0.1, "term_n": 4.0, "term_q": 0.995,
}

FRONTS = ["flange", "roundover"]
LIP_RANGE = (10.0, 40.0)  # rolled-lip radius; >= print.wall, and clamped to <= depth / 2 (WaveOpt rule)
MARGIN_RANGE = (8.0, 30.0)  # flange width beyond the rim

# Unit-cube knobs shared by every family. `front` picks the style; `front_size` is the lip radius for a lip and the
# flange margin for a flange, so no knob is dead for either style.
COMMON_KNOBS = [
    ("mouth_w", 150.0, 410.0),
    ("aspect", 1.0, 2.0),
    ("depth_u", 0.0, 1.0),
    ("front", 0.0, 1.0),
    ("front_size", 0.0, 1.0),
    ("profile.guide_fraction", 0.80, 0.98),
    ("profile.os_k", 0.2, 1.6),
    ("profile.term_s", 0.15, 0.85),
    ("profile.term_n", 2.5, 8.0),
    ("profile.term_s_hv", -0.15, 0.4),
    ("morph.rate", 1.0, 4.0),
]
DERIVED = ("mouth_w", "aspect", "depth_u", "front", "front_size")

FLUTE_COUNTS = [12, 16, 20, 24]
FLOW_CURVES = ["sweep", "bow", "s_curve", "return"]
PETAL_COUNTS = [4, 6, 8, 10, 12]
CATEGORICAL = {"flutes.count": FLUTE_COUNTS, "organic.curve": FLOW_CURVES, "organic.petal_count": PETAL_COUNTS}
ORGANIC_BASE = {"enabled": True, "symmetry": "mirrored", "flow": 0.0, "curve": "sweep", "progression": 1.0,
                "swell_position": 0.55, "swell_width": 1.0, "width_taper": 0.0, "petal_count": 6, "petal_depth": 0.0,
                "petal_roundness": 1.0}
FLOW_KNOBS = [("organic.flow", -1.0, 1.0), ("organic.curve", 0.0, 1.0), ("organic.progression", 0.5, 3.0),
              ("organic.swell_position", 0.2, 0.8), ("organic.swell_width", 0.2, 1.0),
              ("organic.width_taper", -1.0, 1.0)]
PETAL_KNOBS = [("organic.petal_count", 0.0, 1.0), ("organic.petal_depth", -12.0, 12.0),
               ("organic.petal_roundness", 0.5, 3.0)]
ORGANIC_FAMILIES = ("EOP", "EOC", "EOB")
OVAL = {"rim.shape": "oval"}

FAMILIES: dict[str, dict] = {
    "EL": {
        "name": "Smooth ellipse",
        "blurb": "Elliptical mouth, plain OS-SE wall: no creases or flutes.",
        "set": {**OVAL, "creases": [], "flutes.count": 0, "flutes.depth": 0.0},
        "knobs": [],
    },
    "ELF": {
        "name": "Shallow-fluted ellipse",
        "blurb": "Ellipse with 12-24 shallow (0.6-2 mm) radial flutes fading out before the rim.",
        "set": {**OVAL, "creases": [], "flutes.start": 0.0, "flutes.phase_deg": 0.0},
        "knobs": [("flutes.count", 0.0, 1.0), ("flutes.depth", 0.6, 2.0), ("flutes.sharpness", 1.2, 3.0),
                  ("flutes.end", 0.80, 0.95)],
    },
    "EXR": {
        "name": "Ellipse with softened Cross Ribs",
        "blurb": "The C4 Cross Ribs language on an ellipse: eight soft crease lines (axes and 45 deg) under eight wide "
                 "flutes.",
        "set": {**OVAL, "flutes.count": 8, "flutes.sharpness": 1.5, "flutes.phase_deg": 22.5, "flutes.start": 0.0,
                "flutes.end": 0.92,
                "creases": [{"kind": "peaks", "harmonic": 4, "amplitude_deg": -3, "sharpness": 4, "phase_deg": 0}]},
        "knobs": [("creases.0.amplitude_deg", -4.0, -1.0), ("creases.0.sharpness", 2.0, 6.0),
                  ("flutes.depth", 1.5, 4.0)],
    },
    "EUR": {
        "name": "Ellipse with soft ribs",
        "blurb": "Four soft signed ribs on the diagonals and 16 shallow flutes, untwisted (both mirror planes kept).",
        "set": {**OVAL, "flutes.count": 16, "flutes.sharpness": 2.0, "flutes.phase_deg": 0.0, "flutes.start": 0.0,
                "flutes.end": 0.92, "crease_twist_deg": 0.0,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -2, "sharpness": 4, "phase_deg": 45}]},
        "knobs": [("creases.0.amplitude_deg", -3.0, -1.0), ("creases.0.sharpness", 2.0, 6.0),
                  ("flutes.depth", 0.5, 1.5)],
    },
    "EOP": {
        "name": "Elliptical organic petals",
        "blurb": "Smooth ellipse with WaveOpt's botanical petals: 4-12 lobes up to +/-12 mm in a swell window, bent "
                 "by mirrored flow.",
        "set": {**OVAL, "creases": [], "flutes.count": 0, "flutes.depth": 0.0, "organic": ORGANIC_BASE},
        "knobs": PETAL_KNOBS + FLOW_KNOBS,
    },
    "EOC": {
        "name": "Elliptical organic current",
        "blurb": "Softened Cross Ribs on an ellipse whose creases and flutes bend along mirrored flow paths. No petals.",
        "set": {**OVAL, "flutes.count": 8, "flutes.sharpness": 1.5, "flutes.phase_deg": 22.5, "flutes.start": 0.0,
                "flutes.end": 0.92, "organic": ORGANIC_BASE,
                "creases": [{"kind": "peaks", "harmonic": 4, "amplitude_deg": -3, "sharpness": 4, "phase_deg": 0}]},
        "knobs": [("creases.0.amplitude_deg", -4.0, -1.0), ("creases.0.sharpness", 2.0, 6.0),
                  ("flutes.depth", 1.5, 4.0)] + FLOW_KNOBS,
    },
    "EOB": {
        "name": "Elliptical organic bloom",
        "blurb": "Soft untwisted ribs and 16 flutes with petals and mirrored flow together on an ellipse.",
        "set": {**OVAL, "flutes.count": 16, "flutes.sharpness": 2.0, "flutes.phase_deg": 0.0, "flutes.start": 0.0,
                "flutes.end": 0.92, "crease_twist_deg": 0.0, "organic": ORGANIC_BASE,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -2, "sharpness": 4, "phase_deg": 45}]},
        "knobs": [("creases.0.amplitude_deg", -3.0, -1.0), ("creases.0.sharpness", 2.0, 6.0),
                  ("flutes.depth", 0.5, 1.5)] + PETAL_KNOBS + FLOW_KNOBS,
    },
}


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
    fp = d["faceplate"]
    fp["style"] = FRONTS[min(len(FRONTS) - 1, int(values["front"] * len(FRONTS)))]
    u = values["front_size"]
    if fp["style"] == "roundover":
        fp["lip_radius"] = round(min(LIP_RANGE[0] + u * (LIP_RANGE[1] - LIP_RANGE[0]), 0.5 * d["depth"]), 3)
    else:
        fp["margin"] = round(MARGIN_RANGE[0] + u * (MARGIN_RANGE[1] - MARGIN_RANGE[0]), 3)
    for k, v in values.items():
        if k in DERIVED:
            continue
        if k in CATEGORICAL:
            opts = CATEGORICAL[k]
            put(d, k, opts[min(len(opts) - 1, int(v * len(opts)))])
            continue
        put(d, k, round(float(v), 4))
    return d


def symmetry_problems(d: dict) -> list[str]:
    """Both mirror planes: quarter-symmetric BEM and mirror-image mould quadrants."""
    errs = []
    if d.get("crease_twist_deg"):
        errs.append("twist breaks the mirror planes")
    for i, c in enumerate(d["creases"]):
        if c["amplitude_deg"] and c["kind"] == "signed" and c["harmonic"] % 2:
            errs.append(f"crease {i}: odd signed harmonic")
    if d["flutes"]["count"] % 2 and d["flutes"]["depth"]:
        errs.append("odd flute count")
    o = d.get("organic", {})
    if o.get("enabled") and o.get("symmetry") != "mirrored":
        errs.append("spiral organic flow is out of scope")
    if o.get("enabled") and o.get("petal_depth") and o.get("petal_count", 0) % 2:
        errs.append("odd petal count")
    return errs


def mould_envelope(plate_w: float, plate_h: float, depth_total: float) -> dict:
    """Bounding boxes of the quadrant TPU mould parts (python/waveopt_studio/mould.py `_quad_frame`), in print pose.

    Each shell quadrant spans [0, xe] x [0, ye] (block + seam ears + lip collar), plus a registration bump standing
    `key` proud of one seam face, and prints rear face down, so it is as tall as the fill height. Each core quarter is
    the same footprint plus the slab under the plug. Checked against the built parts (fs-EOP-005: exact)."""
    wall, ear, base, key = MOULD["wall"], MOULD["ear"], MOULD["base"], MOULD["key"]
    xe, ye = plate_w / 2 + wall + ear + key, plate_h / 2 + wall + ear + key
    quad = [round(xe, 1), round(ye, 1), round(depth_total, 1)]
    core = [round(xe, 1), round(ye, 1), round(depth_total + base, 1)]
    lim = [x - BED_MARGIN for x in BED]

    def fits(s):
        return all(a <= b for a, b in zip(sorted(s[:2]), sorted(lim[:2]))) and s[2] <= lim[2]

    return {"quad_mm": quad, "core_mm": core, "bed_mm": list(BED), "margin_mm": BED_MARGIN,
            "fits": bool(fits(quad) and fits(core)),
            "spare_mm": round(min(lim[0] - max(xe, ye), lim[2] - core[2]), 1)}


def reasons(build: str, d: dict, chk: dict) -> list[str]:
    out = []
    pw, ph = chk["plate_size_mm"]
    env = mould_envelope(pw, ph, chk["overall_depth_mm"])
    if not env["fits"]:
        out.append(f"mould: quadrant {env['quad_mm'][0]:.0f} x {env['quad_mm'][1]:.0f} x {env['core_mm'][2]:.0f} mm "
                   f"exceeds the A1 bed")
    return out + symmetry_problems(d)


def casting_checks(build: str, d: dict, size: list[float], rear_body: list[float]) -> dict:
    """The quadrant mould fit: the analytic envelope for every design and, where WaveOpt can build it (flange
    fronts; its mould parts on the flat faceplate front and refuses a lip), the real mould parts."""
    env = mould_envelope(size[0], size[1], size[2])
    out = {"mould": {"envelope": env, "fits": env["fits"]}, "ok": env["fits"],
           "mounting": {"rear_plate_mm": REAR, "bolt_pattern": "2 x M6 on 76 mm at 45 deg (holes not cut)"}}
    if d["faceplate"].get("style") == "roundover":
        out["mould"]["built"] = False
        out["mould"]["note"] = ("WaveOpt's TPU mould export refuses a rolled lip (it parts on the flat faceplate "
                                "front), so only the envelope is checked. The lip changes the parting, not the size.")
        return out
    from waveopt_studio.mould import _print_pose, build_mould  # _print_pose: the pose the exported zip uses
    from waveopt_studio.split import part_report

    built = build_mould(d, "preview", split=4)
    parts = {n: part_report(_print_pose(n, m, built["seam"]), [x - BED_MARGIN for x in BED]) for n, m in built["parts"]}
    out["mould"].update({
        "built": True,
        "parts": {n: {"size_mm": [round(x, 1) for x in p["size_mm"]], "fits_bed": p["fits_bed"]} for n, p in parts.items()},
        "release": {n: {"locked": r["locked"], "undercut_cm3_per_mm": round(r["undercut_cm3_per_mm"], 3)}
                    for n, r in built["report"]["release"].items()},
        "concrete_kg": round(built["report"]["concrete"]["kg"], 2),
        "tpu_g": round(built["report"]["tpu"]["est_grams"]),
    })
    out["mould"]["fits"] = all(p["fits_bed"] for p in parts.values())
    out["ok"] = out["mould"]["fits"]
    return out


def flip_front(d: dict) -> dict:
    """The same horn with the other front, sized to stand out about as far: a lip of radius ~ the flange margin, or
    a flange as wide as the lip radius."""
    x = copy.deepcopy(d)
    fp = x["faceplate"]
    if fp["style"] == "roundover":
        fp["style"], fp["margin"] = "flange", round(min(max(fp["lip_radius"], MARGIN_RANGE[0]), MARGIN_RANGE[1]), 3)
    else:
        fp["style"] = "roundover"
        fp["lip_radius"] = round(min(max(fp["margin"], LIP_RANGE[0]), LIP_RANGE[1], 0.5 * x["depth"]), 3)
    return x


SEARCH = {
    "question": "Free-standing elliptical horns for the B&C DE250 that sit on top of a cabinet (no baffle), cast in "
                "concrete from a TPU mould printed in quadrants on a Bambu Lab A1.",
    "constraints": [
        ["Mouth shape", "ellipse only (WaveOpt rim 'oval'), W/H 1.0-2.0, mouth width 150-410 mm"],
        ["Front", "searched: flat 12 mm faceplate flange (8-30 mm margin) or rolled lip (10-40 mm radius, <= depth/2)"],
        ["Mount / BEM boundary", "free-standing part alone (`mount.mode: free`): no baffle, no cabinet"],
        ["Size limit", "TPU mould in quadrants must fit a Bambu Lab A1, 256 x 256 x 256 mm (2 mm spare); no other "
                       "size or weight limit"],
        ["Depth", "horn 50-220 mm + 18 mm rear plate, within the mould's bed height"],
        ["Manufacture", "concrete cast from a quadrant TPU mould; both mirror planes kept (no twist)"],
        ["Target", "100 deg H x 70 deg V (-6 dB) over 1.6-16.5 kHz (same as wgs2)"],
        ["Driver", "B&C DE250, 25.4 mm exit, 0 deg wall angle"],
    ],
    "tags": {"mounts": ["free"], "shapes": ["oval"], "fronts": ["flange", "roundover"], "drivers": ["B&C DE250"]},
    "limitations": [
        "The cabinet top under the horn, the driver body and any stand are not in the BEM model: the casting radiates "
        "alone in free space.",
        "WaveOpt's TPU mould export refuses rolled-lip fronts, so lip designs are checked against the mould envelope "
        "only; flange designs are also checked with the real quadrant mould parts. A test with that guard removed "
        "(2026-10-31) showed the current quadrant shell would lock on a lip (about 4.4 cm3 of undercut per mm of pull), "
        "so a lip needs its own parting (e.g. at the lip's widest ring) before it can be cast.",
        "A rolled lip's 45 deg taper fills the outer body: lip castings here weigh 9-19 kg of concrete against "
        "2-3.5 kg for flange castings of similar size.",
        "No twisted or spiral shapes (both mirror planes kept).",
        "Solved with the local horn-bem (collocation Burton-Miller, f32) on 4 CPUs, not BEAT; finalists are re-solved "
        "at a finer mesh, not with a second solver.",
    ],
}
