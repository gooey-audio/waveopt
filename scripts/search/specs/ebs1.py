"""Enclosure search 1 (ebs1): two Dayton RS180-8 woofers in a floorstanding cabinet of 18 mm MDF.

The first enclosure search (docs/enclosure-search-plan.md, M8). One build, `w2`, with three families: both woofers
in parallel in a vented box (V2P), a 2.5-way where the lower woofer is rolled off by a 2nd-order low-pass (V25), and
both woofers in parallel in a closed box (C2). The knobs are the cabinet size and edge radius, the position of the
woofer stack on the baffle, the port (tuning, diameter, count, position, height), the fill and the bracing.

The spec interface is the one of scripts/search/enclosure_search.py (module globals, as in the waveguide specs):
`build_design()` turns knob values into a synced enclosure design, `reasons()` gives the spec's rejection reasons.
"""

from __future__ import annotations

import copy
import math

from waveopt_studio import bracing
from waveopt_studio.explore import put

ID = "ebs1"
TITLE = "Enclosure search 1 · two RS180-8 in a floorstander (vented, 2.5-way, closed)"

# Budgets (docs/enclosure-search-plan.md "Compute budget"): 3 families x 120 screens, 20 BEM each, two local-search
# runs of 30 BEM solves per family, lf-full for the start and best of every run.
N_VALID = 120
N_BEM = 20
N_SELECT = 6
MAX_PER_FAMILY = 2
LOCAL_BUDGET = 30

SCREEN_TIER = "lf-screen"  # the BEM tier of the `bem` and `localsearch` stages
RESCORE_TIER = "lf-full"

SCORER = "flat"  # headline score; both scorers are always stored (`scores`)
DRIVE_V = 2.83  # sim.voltage: SPL at 2.83 V / 1 m in half space
NL_DRIVE_V = 12.0  # drive of the nonlinearity proxy and of the scorer's headroom term
TARGET = {"kind": "flat", "band_hz": [30.0, 1500.0], "smoothing": "1/6", "f3_hz": 38.0, "max_spl_db": 102.0}
OBJECTIVES = (("target_error_db", "min"), ("score", "max"))
# Local search trade-off: score points worth one dB of target error. In the flat scorer the target-error term has
# weight 30 over a 1 -> 6 dB ramp, so 1 dB of error costs about 6 points (convention).
TRADE = 6.0

WALL = 18.0  # 18 mm MDF (horn-fem's default material is MDF)
INNER_DEPTH_MARGIN = 30.0  # a port must end at least this far from the opposite inner wall
MIN_VB_L = 15.0
MIN_ASPECT = 2.0  # height / width of a floorstander
PORT_CLEAR = 10.0  # mm between a front port and the lower woofer's cone

# The bracing knob: tie braces side to side (`bracing.ties_x`), so no brace lands on the baffle's openings. FEM
# settings over vibroacoustics.SEARCH_STRUCTURE go in `settings` (none: the search defaults).
STRUCTURE = {"bracing": "ties_x", "settings": {}}

RS180 = {
    "preset": "Dayton Audio RS180-8", "re": 6.4, "le": 0.73, "semi_inductance": None, "use_lumped": False,
    "fs": 35.7, "qms": 1.22, "qes": 0.42, "vas": 24.4, "bl": None, "mms": None, "mmd": None, "cms": None,
    "rms": None, "sd": 124.7, "xmax": 6.0, "pe": 60.0,
}


def _slot(y: float) -> dict:
    return {"driver": copy.deepcopy(RS180), "x": 0.0, "y": y, "polarity": "normal", "filter": {"kind": "none"},
            "displacement_l": None}


BASE = {
    "kind": "enclosure",
    "name": "",
    "driver": copy.deepcopy(RS180),
    "drivers": [_slot(175.0), _slot(-5.0)],
    "wiring": "parallel",
    "box": {
        "type": "vented", "vb": 40.0, "displacement": 0.0, "fill": "none", "qa": 100.0, "ql": 7.0, "qp": 100.0,
        "fb": None,
        "port": {"count": 1, "shape": {"kind": "round", "diameter": 70.0}, "length": 150.0, "ends": "one_flanged",
                 "position": "front"},
        "pr": {"count": 1, "sp": 330.0, "fp": None, "vap": None, "mmp": 150.0, "cmp": 0.35, "rmp": None, "qmp": 6.0,
               "xmax": 15.0},
    },
    "cabinet": {
        "source": "parametric", "width": 240.0, "height": 800.0, "depth": 320.0, "edge_radius": 12.0, "wall": WALL,
        "driver_x": 0.0, "driver_y": 175.0, "port_x": 0.0, "port_y": -300.0, "upload": None, "inner_volume": None,
        "radiators": [],
    },
    "sim": {"voltage": DRIVE_V, "space": "half", "distance": 1.0, "f_lo": 10.0, "f_hi": 2000.0, "n": 200, "rg": 0.0},
}

BUILDS: dict[str, dict] = {
    "w2": {
        "title": "Two Dayton RS180-8 in a vented floorstander",
        "seed_offset": 0,
        "base": BASE,
        "knobs": [],
        "families": ["V2P", "V25", "C2"],
        "assumptions": [
            "Two Dayton Audio RS180-8 (datasheet Thiele/Small parameters, generic Klippel-style nonlinear curves "
            "scaled to Xmax 6 mm), stacked vertically on the baffle centre line (x = 0, so the BEM keeps its mirror "
            "plane).",
            "18 mm MDF throughout; the edge radius rounds the outer edges only. Leakage Ql 7, port loss Qp 100.",
            "Response at 2.83 V / 1 m in half space, scored over 30-1500 Hz against a flat target with F3 38 Hz and "
            "102 dB maximum SPL. The nonlinearity proxy and the headroom term run at 12 V.",
            "Round ports with one flanged end. The port length follows from the tuning (box.fb) and the net volume, "
            "which already excludes the drivers, the braces and the ports (one volume rule, bracing.apply).",
            "Bracing: 0-2 square tie braces from side to side at mid depth (bracing kind ties_x).",
        ],
    },
}

# Knob values come from the unit cube linearly in [lo, hi]. Derived knobs (not design paths; `bracing.*` is the
# bracing.apply spec) are mapped by build_design; categorical knobs run 0..1 and pick from CATEGORICAL.
DERIVED = ("driver_top", "driver_gap", "port_y_u", "port_d", "lp_fc_oct", "bracing.count", "bracing.section_mm")
COMMON_KNOBS = [
    ("cabinet.width", 200.0, 320.0),
    ("cabinet.height", 650.0, 1000.0),
    ("cabinet.depth", 250.0, 420.0),
    ("cabinet.edge_radius", 6.0, 25.0),
    ("driver_top", 60.0, 200.0),  # cabinet top to the upper woofer's centre (mm)
    ("driver_gap", 170.0, 260.0),  # centre to centre of the two woofers (mm), a vertical stack
    ("box.fill", 0.0, 1.0),
    ("bracing.count", 0.0, 1.0),
    ("bracing.section_mm", 20.0, 40.0),
]
PORT_KNOBS = [
    ("box.fb", 28.0, 48.0),
    ("port_d", 40.0, 100.0),  # port inner diameter (mm)
    ("port_y_u", 0.0, 1.0),  # port height in its allowed span (0 = lowest)
    ("box.port.count", 0.0, 1.0),
    ("box.port.position", 0.0, 1.0),
]
LP_FC = (150.0, 600.0)
CATEGORICAL = {
    "box.port.count": [1, 2],
    "box.port.position": ["front", "rear"],
    "box.fill": ["none", "light", "heavy"],
    "bracing.count": [0, 1, 2],
}

FAMILIES: dict[str, dict] = {
    "V2P": {
        "name": "Vented, parallel",
        "blurb": "Both woofers full range in parallel in a vented box.",
        "set": {"box.type": "vented"},
        "knobs": PORT_KNOBS,
    },
    "V25": {
        "name": "Vented 2.5-way",
        "blurb": "Vented box; the lower woofer is rolled off by a 2nd-order low-pass at 150-600 Hz (log), the upper one "
                 "runs full range.",
        "set": {"box.type": "vented", "drivers.1.filter": {"kind": "lowpass", "fc": 300.0, "order": 2}},
        "knobs": PORT_KNOBS + [("lp_fc_oct", 0.0, math.log2(LP_FC[1] / LP_FC[0]))],  # fc = 150 Hz x 2^knob
    },
    "C2": {
        "name": "Closed, parallel",
        "blurb": "Both woofers full range in parallel in a closed box.",
        "set": {"box.type": "closed", "box.fb": None},
        "knobs": [],
    },
}


def seed_offset(build: str) -> int:
    return BUILDS[build]["seed_offset"]


def pick(name: str, v: float):
    """Categorical value of knob `name` at unit value `v`."""
    opts = CATEGORICAL[name]
    return opts[min(len(opts) - 1, int(v * len(opts)))]


def driver_radius_mm(driver: dict) -> float:
    """Cone radius from Sd (horn-geometry `Driver::radius_mm`)."""
    return math.sqrt(float(driver["sd"]) * 100.0 / math.pi)


def port_y_span(d: dict) -> tuple[float, float]:
    """Lowest and highest port-row centre (mm, panel centre) that keeps the ports on their panel and, on the baffle,
    clear of the lower woofer. lo > hi when there is no room."""
    c, p = d["cabinet"], d["box"]["port"]
    hy = 0.5 * c["height"] - c["wall"]
    ry = 0.5 * p["shape"]["diameter"]
    lo, hi = -hy + ry, hy - ry
    if p["position"] == "front":
        low = min(d["drivers"], key=lambda s: s["y"])
        hi = min(hi, low["y"] - driver_radius_mm(low["driver"]) - PORT_CLEAR - ry)
    return lo, hi


def intended_driver_y(values: dict[str, float]) -> list[float]:
    top = 0.5 * values["cabinet.height"] - values["driver_top"]
    return [top, top - values["driver_gap"]]


def bracing_of(values: dict[str, float]) -> dict:
    return {"kind": STRUCTURE["bracing"], "count": pick("bracing.count", values["bracing.count"]),
            "section_mm": round(float(values["bracing.section_mm"]), 3)}


def build_design(build: str, fam: str, values: dict[str, float]) -> dict:
    """Synced enclosure design from knob values (mm, Hz). Runs `bracing.apply`, so the result has its braces in
    `structure` (none for count 0), `box.displacement` = drivers + braces, and the port length and net volume
    derived by `horn-cli box sync`."""
    b, f = BUILDS[build], FAMILIES[fam]
    d = copy.deepcopy(b["base"])
    for k, v in f["set"].items():
        put(d, k, copy.deepcopy(v))
    for k, v in values.items():
        if k in DERIVED:
            continue
        put(d, k, pick(k, v) if k in CATEGORICAL else round(float(v), 4))
    for slot, y in zip(d["drivers"], intended_driver_y(values)):
        slot["x"], slot["y"] = 0.0, round(y, 3)
    if "lp_fc_oct" in values:
        d["drivers"][1]["filter"]["fc"] = round(LP_FC[0] * 2.0 ** values["lp_fc_oct"], 2)
    if d["box"]["type"] == "vented":
        d["box"]["port"]["shape"] = {"kind": "round", "diameter": round(float(values["port_d"]), 3)}
        d["box"]["port"]["length"] = None
        lo, hi = port_y_span(d)
        d["cabinet"]["port_x"] = 0.0
        d["cabinet"]["port_y"] = round(lo + values["port_y_u"] * (hi - lo), 3) if hi >= lo else round(lo, 3)
    else:
        d["box"]["fb"] = None
    return bracing.apply(d, bracing_of(values))


def reasons(build: str, d: dict, values: dict[str, float]) -> list[str]:
    """The spec's rejection reasons for a synced design that `horn-cli box check` accepts (empty = valid)."""
    out = []
    c, bx = d["cabinet"], d["box"]
    for k, (slot, y) in enumerate(zip(d["drivers"], intended_driver_y(values))):
        if abs(slot["y"] - y) > 0.5:
            out.append(f"driver: woofer {k + 1} does not fit on the baffle at {values['driver_top']:.0f} mm from the "
                       f"top (moved {slot['y'] - y:+.0f} mm)")
    inner_depth = c["depth"] - 2.0 * c["wall"]
    if bx["type"] == "vented":
        lo, hi = port_y_span(d)
        if hi < lo:
            out.append("port: no room for the port below the woofers")
        if bx.get("fb") is not None or bx["port"].get("length") is None:
            out.append(f"port: Fb {bx.get('fb') or 0:.1f} Hz cannot be reached in this box")
        elif bx["port"]["length"] > inner_depth - INNER_DEPTH_MARGIN:
            out.append(f"port: {bx['port']['length']:.0f} mm long, more than the inner depth {inner_depth:.0f} mm "
                       f"- {INNER_DEPTH_MARGIN:.0f} mm")
        else:
            out += _brace_port_clashes(d)
    if bx["vb"] < MIN_VB_L:
        out.append(f"volume: Vb {bx['vb']:.1f} L < {MIN_VB_L:.0f} L")
    if c["height"] / c["width"] < MIN_ASPECT:
        out.append(f"shape: height/width {c['height'] / c['width']:.2f} < {MIN_ASPECT:g}")
    return out


def _brace_port_clashes(d: dict) -> list[str]:
    """Tie braces (side to side at mid depth) that cross a port tube reaching past mid depth."""
    c, p = d["cabinet"], d["box"]["port"]
    braces = (d.get("structure") or {}).get("braces") or []
    inner_h = c["height"] - 2.0 * c["wall"]
    inner_d = c["depth"] - 2.0 * c["wall"]
    out = []
    for k, br in enumerate(braces):
        if br["axis"] != "x":
            continue
        y = -0.5 * inner_h + br["u"] * inner_h
        # Distance from the port's panel (baffle or rear) to the near face of the brace.
        z = br["v"] * inner_d if p["position"] == "front" else (1.0 - br["v"]) * inner_d
        reach = p["length"] > z - 0.5 * br["depth_mm"]
        if reach and abs(y - c["port_y"]) < 0.5 * p["shape"]["diameter"] + 0.5 * br["width_mm"]:
            out.append(f"bracing: tie brace {k + 1} at y {y:.0f} mm crosses the port tube")
    return out


SEARCH = {
    "question": "Which floorstanding cabinet for two Dayton RS180-8 woofers (vented, 2.5-way or closed) gives the "
                "flattest, most extended and cleanest bass for its size?",
    "constraints": [
        ["Drivers", "2 x Dayton Audio RS180-8, a vertical stack on the baffle centre line"],
        ["Cabinet", "18 mm MDF; W 200-320, H 650-1000, D 250-420 mm, edge radius 6-25 mm; H/W >= 2; Vb >= 15 L"],
        ["Families", "vented parallel (V2P), vented 2.5-way with a 150-600 Hz LP2 on the lower woofer (V25), closed "
                     "parallel (C2)"],
        ["Port", "1-2 round ports, 40-100 mm, Fb 28-48 Hz, front (below the woofers) or rear; length <= inner depth "
                 "- 30 mm"],
        ["Bracing", "0-2 side-to-side tie braces, 20-40 mm square"],
        ["Target", "flat, 30-1500 Hz, F3 38 Hz, 102 dB max SPL; 2.83 V / 1 m / 2pi; nonlinear proxy at 12 V"],
    ],
    "tags": {"drivers": ["Dayton RS180-8"], "box_types": ["vented", "closed"], "n_drivers": [2]},
    "limitations": [
        "The nonlinearity proxy uses generic Klippel-style curves scaled to Xmax, not measured curves; no thermal "
        "compression and no port noise.",
        "The structural figure is a coarse uniform-pressure FEM run (vibroacoustics.SEARCH_STRUCTURE); on these "
        "cabinets the baffle dominates it, so braces move it little.",
        "Driver magnets, the crossover parts and the port tubes are not in the FEM model; a tie brace is only checked "
        "against the port tube.",
        "BEM with the local horn-bem (collocation Burton-Miller, f32): one solve per cone and per port group.",
    ],
}
