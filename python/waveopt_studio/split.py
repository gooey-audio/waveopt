"""Split a printable waveguide into halves or quarters for small print beds.

The cuts are the x = 0 and y = 0 planes through the throat axis, so every part
keeps the mouth-up, support-free orientation of the full body (the cut faces
are vertical). Dowel-pin holes are subtracted across each seam before cutting,
so both faces of a seam get matching blind holes. Halves are cut at x = 0 only;
quarters at both planes (their x-seam pins are the same as the halves').
"""

from __future__ import annotations

import io
import zipfile

import numpy as np

# Seam planes, by the axis they are normal to. Each frame is a rotation to
# seam coordinates (u, v, w): u runs across the seam away from the axis, v is
# the horn axis z and w is the seam normal, so Manifold.slice(0) gives the
# seam section. The transpose maps back.
_FRAMES = {
    "x": np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float),
    "y": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float),
}


def _affine(r: np.ndarray) -> np.ndarray:
    return np.c_[r, np.zeros(3)]


def _section(solid, seam: str):
    """Seam cross-section as a shapely geometry in (u, v) seam coordinates."""
    from shapely.geometry import Polygon

    rot = _FRAMES[seam]
    cs = solid.transform(_affine(rot)).slice(0.0)
    geom = Polygon()
    for c in cs.to_polygons():
        if len(c) >= 3:
            geom = geom.symmetric_difference(Polygon(np.asarray(c)))
    return geom


def _pin(seam: str, u: float, v: float, diameter: float, depth: float, segments: int = 24):
    """Cylinder of length 2*depth along the seam normal, centred on the seam."""
    import manifold3d as m3d

    rot = _FRAMES[seam]
    r = 0.5 * diameter
    cyl = m3d.Manifold.cylinder(2.0 * depth, r, r, segments).translate((u, v, -depth))
    return cyl.transform(_affine(rot.T))


def _seam_world(seam: str, u: float, v: float) -> list[float]:
    rot = _FRAMES[seam]
    return list(rot.T @ np.array([u, v, 0.0]))


def place_pins(
    solid,
    seam: str,
    diameter: float = 3.2,
    depth: float = 8.0,
    per_side: int = 3,
    clearance: float = 1.4,
    min_axis: float = 12.0,
    spacing: float = 25.0,
) -> list[dict]:
    """Pick dowel positions on one seam, `per_side` on each side of the axis.

    Candidates keep `clearance` of material around the hole in the seam plane,
    stay `min_axis` from the axis (so x- and y-seam pins never cross) and are
    accepted only when the whole pin lies inside the solid. Selection is
    farthest-point sampling seeded at the thickest spot.
    """
    from shapely import contains_xy, distance, points

    sec = _section(solid, seam)
    if sec.is_empty:
        return []
    rp = 0.5 * diameter
    need = rp + clearance
    lo_u, lo_v, hi_u, hi_v = sec.bounds
    uu, vv = np.meshgrid(np.arange(lo_u, hi_u, 0.5), np.arange(lo_v, hi_v, 0.5))
    uu, vv = uu.ravel(), vv.ravel()
    inside = contains_xy(sec, uu, vv)
    uu, vv = uu[inside], vv[inside]
    clear = distance(sec.boundary, points(uu, vv))
    ok = (clear >= need) & (np.abs(uu) >= min_axis)
    uu, vv, clear = uu[ok], vv[ok], clear[ok]
    pin_vol = np.pi * rp * rp * 2.0 * depth
    pins = []
    for sign in (1.0, -1.0):
        side = np.sign(uu) == sign
        cu, cv, cc = uu[side], vv[side], clear[side]
        chosen: list[tuple[float, float]] = []
        order = list(np.argsort(-cc))
        while len(chosen) < per_side and order:
            if chosen:
                dmin = np.min([np.hypot(cu[order] - a, cv[order] - b) for a, b in chosen], axis=0)
                best = int(np.argmax(dmin))
                if dmin[best] < spacing:
                    break
                i = order.pop(best)
            else:
                i = order.pop(0)
            # Re-centre on the thickest spot nearby (e.g. mid-plate, not at a face).
            near = [j for j in order if np.hypot(cu[j] - cu[i], cv[j] - cv[i]) <= 6.0]
            if near and cc[max(near, key=lambda j: cc[j])] > cc[i]:
                j = max(near, key=lambda j: cc[j])
                order.remove(j)
                order.append(i)
                i = j
            pin = _pin(seam, cu[i], cv[i], diameter, depth)
            if (pin ^ solid).volume() < 0.98 * pin_vol:
                continue  # breaks out of a thin wall; try the next spot
            chosen.append((cu[i], cv[i]))
            pins.append({
                "seam": seam,
                "center": _seam_world(seam, cu[i], cv[i]),
                "diameter": diameter,
                "depth_each_side": depth,
                "clearance_mm": float(cc[i]),
            })
    return pins


def _rot_z(quarter_turns: int) -> np.ndarray:
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][quarter_turns % 4]
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def place_pins_c4(solid, diameter: float = 3.2, depth: float = 8.0, per_side: int = 3, **kw) -> dict[str, list[dict]]:
    """Dowel positions for a body with 90-degree rotational symmetry (C4).

    Pins are picked on the +x half of the y seam and copied by quarter
    turns onto the other three half-seams, so every quadrant carries the
    same sockets on both of its cut faces: one mold makes all four parts.
    """
    base = [p for p in place_pins(solid, "y", diameter, depth, per_side, **kw) if p["center"][0] > 0]
    out: dict[str, list[dict]] = {"x": [], "y": []}
    for k in range(4):
        for p in base:
            c = _rot_z(k) @ np.asarray(p["center"])
            seam = "y" if k % 2 == 0 else "x"
            out[seam].append({**p, "seam": seam, "center": [float(v) for v in c]})
    return out


def quadrant_mismatch(parts: dict) -> list[float]:
    """Relative volume mismatch of quarters 2-4 rotated back onto quarter 1.

    Quarters are numbered counter-clockwise, so quarter k is quarter 1 turned
    by (k - 1) quarter turns when the body is C4. ~0 means identical parts.
    """
    q1 = parts["quarter-1"]
    out = []
    for k in (2, 3, 4):
        back = parts[f"quarter-{k}"].transform(_affine(_rot_z(-(k - 1))))
        diff = (back - q1).volume() + (q1 - back).volume()
        out.append(float(diff / q1.volume()))
    return out


def seam_mismatch(solid) -> float:
    """Area mismatch of the +x half of the y = 0 section against the +y half
    of the x = 0 section, both in (distance from axis, z). For identical
    quarters to mate, these faces must coincide; ~0 for a C4 body."""
    from shapely.geometry import box

    half = box(0.0, -1e5, 1e5, 1e5)
    a = _section(solid, "y").intersection(half)
    b = _section(solid, "x").intersection(half)
    return float(a.symmetric_difference(b).area / max(a.area, 1e-9))


def _pin_cutters(pins: list[dict]):
    import manifold3d as m3d

    cut = []
    for p in pins:
        rot = _FRAMES[p["seam"]]
        u, v, _w = rot @ np.asarray(p["center"])
        cut.append(_pin(p["seam"], u, v, p["diameter"], p["depth_each_side"]))
    return m3d.Manifold.batch_boolean(cut, m3d.OpType.Add)


def split(solid, parts: int, pins: dict[str, list[dict]] | None = None) -> list[tuple[str, object]]:
    """Cut `solid` into 1, 2 (x seam) or 4 (x and y seams) named parts."""
    if parts == 1:
        return [("full", solid)]
    if parts not in (2, 4):
        raise ValueError("parts must be 1, 2 or 4")
    pins = pins or {}
    seams = ["x"] if parts == 2 else ["x", "y"]
    cut_pins = [p for s in seams for p in pins.get(s, [])]
    body = solid - _pin_cutters(cut_pins) if cut_pins else solid
    right, left = body.split_by_plane((1.0, 0.0, 0.0), 0.0)
    if parts == 2:
        return [("half-R", right), ("half-L", left)]
    out = []
    # Quadrant numbering: counter-clockwise from +x +y, viewed from the mouth.
    for name, half in (("R", right), ("L", left)):
        top, bottom = half.split_by_plane((0.0, 1.0, 0.0), 0.0)
        out += [(name + "T", top), (name + "B", bottom)]
    order = {"RT": 1, "LT": 2, "LB": 3, "RB": 4}
    return [(f"quarter-{order[n]}", m) for n, m in sorted(out, key=lambda t: order[t[0]])]


def part_report(solid, bed: list[float] | None = None) -> dict:
    lo_hi = solid.bounding_box()
    size = [lo_hi[3] - lo_hi[0], lo_hi[4] - lo_hi[1], lo_hi[5] - lo_hi[2]]
    rep = {
        "size_mm": size,
        "volume_cm3": solid.volume() / 1000.0,
        "genus": solid.genus(),
        "triangles": solid.num_tri(),
        "valid": "NoError" in str(solid.status()),
    }
    if bed:
        footprint_ok = all(a <= b for a, b in zip(sorted(size[:2]), sorted(bed[:2])))
        rep["fits_bed"] = bool(footprint_ok and size[2] <= bed[2])
    return rep


def _bed(design: dict, pb: dict) -> list[float]:
    return (design.get("print") or {}).get("bed") or pb["report"].get("bed") or [256, 256, 256]


def _pins(solid, seams, diameter: float, depth: float, c4: bool) -> dict[str, list[dict]]:
    if c4:
        return place_pins_c4(solid, diameter, depth)
    return {s: place_pins(solid, s, diameter, depth) for s in seams}


def print_kit(design: dict, tier: str = "preview", pin_diameter: float = 3.2, pin_depth: float = 8.0, c4: bool = False):
    """Full body, halves and quarters with dowel holes, plus a report.

    `c4` places the dowels by quarter turns (`place_pins_c4`) and reports
    `quadrant_mismatch`; use it for rotationally symmetric designs that are
    cast or printed from one quadrant.

    Returns ({name: manifold}, report).
    """
    from .export import build_solid

    solid, pb = build_solid(design, tier)
    bed = _bed(design, pb)
    pins = _pins(solid, ("x", "y"), pin_diameter, pin_depth, c4)
    parts = {"full": solid}
    for n in (2, 4):
        parts.update(dict(split(solid, n, pins)))
    report = {
        "print": pb["report"],
        "holes": pb["holes"],
        "pins": pins["x"] + pins["y"],
        "parts": {name: part_report(m, bed) for name, m in parts.items()},
    }
    if c4:
        report["quadrant_mismatch"] = quadrant_mismatch(parts)
        report["seam_mismatch"] = seam_mismatch(solid)
    return parts, report


def export_parts(
    design: dict,
    parts: int,
    tier: str = "preview",
    pin_diameter: float = 3.2,
    pin_depth: float = 8.0,
    stem: str = "waveguide",
) -> tuple[bytes, dict]:
    """Halves (2) or quarters (4) with dowel holes, as a zip of STLs, plus a report.

    Quarters of a C4 body (`seam_mismatch` < 0.02) get dowels by quarter turns,
    so all four parts are identical and one print file serves for each.
    """
    from .export import build_solid, stl_bytes

    if parts not in (2, 4):
        raise ValueError("parts must be 2 or 4")
    solid, pb = build_solid(design, tier)
    c4 = parts == 4 and seam_mismatch(solid) < 0.02
    seams = ("x",) if parts == 2 else ("x", "y")
    pins = _pins(solid, seams, pin_diameter, pin_depth, c4)
    pieces = split(solid, parts, pins)
    bed = _bed(design, pb)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, m in pieces:
            zf.writestr(f"{stem}-{name}.stl", stl_bytes(m))
    report = dict(pb["report"])
    report.update({
        "holes": len(pb["holes"]),
        "split": parts,
        "c4": c4,
        "pins": {"count": sum(len(pins.get(s, [])) for s in seams), "diameter": pin_diameter, "depth_each_side": pin_depth},
        "parts": {name: part_report(m, bed) for name, m in pieces},
    })
    return buf.getvalue(), report
