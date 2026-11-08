"""Bracing as a search knob (enclosure search M6).

A search names its bracing with three numbers, `{kind, count, section_mm}`.
`layout()` turns that into the `structure.braces` / `structure.shelves`
entries horn-fem reads, `displacement_l()` gives the volume the braces take
out of the box, and `apply()` writes both into a design:

- `ties_x`: `count` square tie braces from the left to the right panel, at
  heights `u = k/(count+1)` and half depth (`v = 0.5`).
- `ties_z`: `count` square tie braces from the baffle to the rear panel on
  the vertical centre line (`u = 0.5`), at heights `v = k/(count+1)`. Their
  front ends land on the baffle, so they suit a baffle with a gap between
  the drivers; ends in a driver or port opening make horn-fem reject the
  design (`vibroacoustics.validate`), which the search counts as invalid.
- `shelves_y`: `count` horizontal 18 mm shelves at heights `k/(count+1)`,
  each with a centred window of 0.6 × 0.6 of its spans.

**One volume rule.** `apply()` sets `box.displacement` to the drivers plus
the braces and then runs `enclosure_sync`, so the net volume `box.vb`
already excludes them. horn-fem uses the entered `vb` as it is (its note
says so), so nothing is counted twice. `apply()` overwrites any earlier
`box.displacement`, so applying twice gives the same design.
"""

from __future__ import annotations

import copy

from . import geometry

KINDS = ("none", "ties_x", "ties_z", "shelves_y")

#: Shelf thickness (mm) and window fractions of `shelves_y`.
SHELF_MM = 18.0
WINDOW = 0.6

#: Most braces or shelves one layout may ask for (horn-fem allows 12 tie
#: braces and 4 shelves).
MAX_TIES = 6
MAX_SHELVES = 4

#: Driver displacement when a slot gives no `displacement_l`: litres per cm²
#: of Sd. A convention (about 0.6 L for a 7" woofer, 1.7 L for 10", 4 L for
#: 15"), not a measurement; set `drivers.k.displacement_l` from the datasheet.
DRIVER_L_PER_CM2 = 0.005


def normalise(bracing: dict | None) -> dict:
    """`{kind, count, section_mm}` with defaults; ValueError when out of range."""
    b = {"kind": "none", "count": 0, "section_mm": 25.0, **(bracing or {})}
    unknown = set(b) - {"kind", "count", "section_mm"}
    if unknown:
        raise ValueError(f"bracing has unknown keys {sorted(unknown)}")
    if b["kind"] not in KINDS:
        raise ValueError(f"bracing.kind must be one of {', '.join(KINDS)}")
    count = b["count"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("bracing.count must be a whole number >= 0")
    limit = MAX_SHELVES if b["kind"] == "shelves_y" else MAX_TIES
    if count > limit:
        raise ValueError(f"bracing.count allows at most {limit} for {b['kind']}")
    s = b["section_mm"]
    if isinstance(s, bool) or not isinstance(s, (int, float)) or not 5.0 <= s <= 100.0:
        raise ValueError("bracing.section_mm must be within 5..100")
    if b["kind"] == "none":
        b["count"] = 0
    return {"kind": b["kind"], "count": int(count), "section_mm": float(s)}


def layout(bracing: dict | None) -> dict:
    """`{"braces": [...], "shelves": [...]}` for `design.structure`."""
    b = normalise(bracing)
    n, s = b["count"], b["section_mm"]
    at = [k / (n + 1) for k in range(1, n + 1)]
    braces: list[dict] = []
    shelves: list[dict] = []
    if b["kind"] == "ties_x":
        braces = [{"axis": "x", "u": u, "v": 0.5, "width_mm": s, "depth_mm": s} for u in at]
    elif b["kind"] == "ties_z":
        braces = [{"axis": "z", "u": 0.5, "v": v, "width_mm": s, "depth_mm": s} for v in at]
    elif b["kind"] == "shelves_y":
        window = {"width": WINDOW, "height": WINDOW, "u": 0.5, "v": 0.5}
        shelves = [{"axis": "y", "position": p, "thickness_mm": SHELF_MM, "window": dict(window)} for p in at]
    return {"braces": braces, "shelves": shelves}


def interior_mm(design: dict) -> tuple[float, float, float]:
    """Interior width, height, depth (mm) of a parametric cabinet, with the
    per-wall thickness overrides of `structure.panels` that horn-fem uses."""
    c = design["cabinet"]
    t = {w: float(c["wall"]) for w in ("front", "rear", "left", "right", "bottom", "top")}
    for wall, p in ((design.get("structure") or {}).get("panels") or {}).items():
        if p and p.get("thickness_mm") is not None:
            t[wall] = float(p["thickness_mm"])
    return (
        float(c["width"]) - t["left"] - t["right"],
        float(c["height"]) - t["bottom"] - t["top"],
        float(c["depth"]) - t["front"] - t["rear"],
    )


def displacement_l(design: dict, bracing: dict | None) -> float:
    """Air volume (L) the braces of `bracing` take out of `design`'s box.

    Tie braces run between the inner faces: `count · s² · span`. Shelves are
    `count · 18 mm · w · d · (1 − 0.6²)` (the window is open). Matches
    horn-fem's `brace_volume_l` exactly for ties; its stepped shelf windows
    differ by the mesh resolution.
    """
    b = normalise(bracing)
    w, _, d = interior_mm(design)
    n, s = b["count"], b["section_mm"]
    if b["kind"] == "ties_x":
        mm3 = n * s * s * w
    elif b["kind"] == "ties_z":
        mm3 = n * s * s * d
    elif b["kind"] == "shelves_y":
        mm3 = n * SHELF_MM * w * d * (1.0 - WINDOW * WINDOW)
    else:
        mm3 = 0.0
    return mm3 * 1e-6


def _slots(design: dict) -> list[dict]:
    if design.get("drivers"):
        return design["drivers"]
    return [{"driver": design["driver"], "displacement_l": None}]


def driver_displacement_l(design: dict) -> float:
    """Total driver displacement (L): each slot's `displacement_l`, or
    `DRIVER_L_PER_CM2 · Sd` when it gives none."""
    total = 0.0
    for slot in _slots(design):
        v = slot.get("displacement_l")
        total += float(v) if v is not None else DRIVER_L_PER_CM2 * float(slot["driver"]["sd"])
    return total


def apply(design: dict, bracing: dict | None) -> dict:
    """A synced copy of `design` with the braces of `bracing` in
    `structure` and `box.displacement` = drivers + braces.

    With no braces, a design without `structure` gets none (and one with
    `structure` has its braces and shelves cleared).
    """
    d = copy.deepcopy(design)
    lay = layout(bracing)
    if lay["braces"] or lay["shelves"] or d.get("structure") is not None:
        d["structure"] = {**(d.get("structure") or {}), **lay}
    d["box"]["displacement"] = driver_displacement_l(d) + displacement_l(d, bracing)
    return geometry.enclosure_sync(d)


def describe(bracing: dict | None) -> str:
    """Short label, e.g. `2 × ties_x 25 mm`."""
    b = normalise(bracing)
    if b["count"] == 0:
        return "no bracing"
    size = f"{SHELF_MM:g} mm" if b["kind"] == "shelves_y" else f"{b['section_mm']:g} mm"
    return f"{b['count']} × {b['kind']} {size}"


__all__ = ["KINDS", "apply", "describe", "displacement_l", "driver_displacement_l", "interior_mm", "layout", "normalise"]
