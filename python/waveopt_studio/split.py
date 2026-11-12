"""Split a printable waveguide into halves or quarters for small print beds.

The cuts are the x = 0 and y = 0 planes through the throat axis, so every part
keeps the mouth-up, support-free orientation of the full body (the cut faces
are vertical). Halves are cut at x = 0 only; quarters at both planes (their
x-seam keys are the same as the halves').

Seam registration follows `design.print.seam` (mirrored in api/_lib/split.ts):

- ``dowels``: blind sockets (pin radius + fit) cut across each seam before the
  split, so both faces get matching holes for loose dowel pins.
- ``pegs``: a socket on the female face only, and a printed peg with a
  chamfered tip unioned onto the male face after the split, so the seam
  section itself is unchanged.
- ``rail``: a tongue along the seam section's spine on the male face and a
  matching closed groove (+ fit) on the female face. Half-seams whose spine is
  too short fall back to pegs, with a note in the report.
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

# Defaults of `print.seam` (crates/horn-geometry/src/waveguide/design.rs).
SEAM_DEFAULTS = {
    "key": "pegs",
    "pin_diameter": 4.0,
    "pin_depth": 8.0,
    "per_side": 3,
    "fit": 0.25,
    "rail_width": 6.0,
    "rail_depth": 4.0,
}
SEAM_KEYS = ("dowels", "pegs", "rail")

_GRID = 0.5  # seam-section lattice (mm)
_CLEARANCE = 1.4  # material kept around a socket or groove in the seam plane
_MIN_AXIS = 12.0
_SPACING = 25.0
_SEGMENTS = 24
_CHAMFER = 0.8  # peg tip chamfer
_EMBED = 0.5  # pegs and tongues reach this far into the part that carries them
_CLAMP = 24.0  # distance cap for the rail spine (the TS port caps its search)
_RAIL_STEP = 3.0  # spacing of the rail polyline points


def seam_settings(design: dict | None = None, **overrides) -> dict:
    """`design.print.seam` with every missing field defaulted; non-None
    `overrides` (e.g. ``pin_diameter=6``) win over the design."""
    s = dict(SEAM_DEFAULTS)
    given = ((design or {}).get("print") or {}).get("seam") or {}
    s.update({k: v for k, v in given.items() if k in s and v is not None})
    s.update({k: v for k, v in overrides.items() if v is not None})
    if s["key"] not in SEAM_KEYS:
        raise ValueError(f"print.seam.key must be one of {', '.join(SEAM_KEYS)}")
    s["per_side"] = int(s["per_side"])
    return s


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


def _pin(seam: str, u: float, v: float, diameter: float, depth: float, segments: int = _SEGMENTS):
    """Cylinder of length 2*depth along the seam normal, centred on the seam."""
    import manifold3d as m3d

    rot = _FRAMES[seam]
    r = 0.5 * diameter
    cyl = m3d.Manifold.cylinder(2.0 * depth, r, r, segments).translate((u, v, -depth))
    return cyl.transform(_affine(rot.T))


def _to_world(seam: str, local, male: float):
    """Place a solid built in (u, v, t) seam coordinates, t = -male * w running
    from the male face into the female part, in the world."""
    if male > 0:
        local = local.mirror((0.0, 0.0, 1.0))
    return local.transform(_affine(_FRAMES[seam].T))


def _peg(seam: str, u: float, v: float, r: float, length: float, male: float):
    """Male peg: radius r, `length` proud of the seam, chamfered tip, embedded
    `_EMBED` into the male part."""
    import manifold3d as m3d

    ch = min(_CHAMFER, 0.5 * r, 0.5 * length)
    shank = m3d.Manifold.cylinder(length - ch + _EMBED, r, r, _SEGMENTS).translate((u, v, -_EMBED))
    tip = m3d.Manifold.cylinder(ch, r, r - ch, _SEGMENTS).translate((u, v, length - ch))
    return _to_world(seam, m3d.Manifold.batch_hull([shank, tip]), male)


def _socket(seam: str, u: float, v: float, r: float, depth: float, male: float):
    """Blind socket in the female part (its `_EMBED` overhang lies in the male part's space)."""
    import manifold3d as m3d

    cyl = m3d.Manifold.cylinder(depth + _EMBED, r, r, _SEGMENTS).translate((u, v, -_EMBED))
    return _to_world(seam, cyl, male)


def _rail_solid(seam: str, line, r: float, t0: float, t1: float, male: float):
    """Hull chain of discs (radius r, t from t0 to t1) along a (u, v) polyline."""
    import manifold3d as m3d

    discs = [m3d.Manifold.cylinder(t1 - t0, r, r, _SEGMENTS).translate((float(u), float(v), t0)) for u, v in line]
    links = [m3d.Manifold.batch_hull([a, b]) for a, b in zip(discs, discs[1:])] or discs
    return _to_world(seam, m3d.Manifold.batch_boolean(links, m3d.OpType.Add), male)


def _seam_world(seam: str, u: float, v: float) -> list[float]:
    rot = _FRAMES[seam]
    return [float(x) for x in rot.T @ np.array([u, v, 0.0])]


def _seam_uv(seam: str, center) -> tuple[float, float]:
    u, v, _w = _FRAMES[seam] @ np.asarray(center, float)
    return float(u), float(v)


def _lattice(solid, seam: str):
    """Points of the seam section on a 0.5 mm lattice, their distance to the
    section boundary and their integer lattice indices; None if empty."""
    from shapely import contains_xy, distance, points

    sec = _section(solid, seam)
    if sec.is_empty:
        return None
    lo_u, lo_v, hi_u, hi_v = sec.bounds
    ii, jj = np.meshgrid(np.arange(len(np.arange(lo_u, hi_u, _GRID))), np.arange(len(np.arange(lo_v, hi_v, _GRID))))
    ii, jj = ii.ravel(), jj.ravel()
    uu, vv = lo_u + ii * _GRID, lo_v + jj * _GRID
    inside = contains_xy(sec, uu, vv)
    uu, vv, ii, jj = uu[inside], vv[inside], ii[inside], jj[inside]
    clear = distance(sec.boundary, points(uu, vv))
    return uu, vv, clear, ii, jj


def _min_axis(depth: float, rp: float, fit: float, min_axis: float = _MIN_AXIS) -> float:
    """Keys stay this far from the axis so x- and y-seam keys never cross."""
    return max(min_axis, depth + rp + fit + 0.5)


def place_pins(
    solid,
    seam: str,
    diameter: float = SEAM_DEFAULTS["pin_diameter"],
    depth: float = SEAM_DEFAULTS["pin_depth"],
    per_side: int = SEAM_DEFAULTS["per_side"],
    clearance: float = _CLEARANCE,
    min_axis: float = _MIN_AXIS,
    spacing: float = _SPACING,
    fit: float = SEAM_DEFAULTS["fit"],
    lattice=None,
) -> list[dict]:
    """Pick pin positions on one seam, `per_side` on each side of the axis.

    Candidates keep `clearance` of material around the socket (pin radius +
    `fit`) in the seam plane, stay clear of the axis (so x- and y-seam pins
    never cross) and are accepted only when the whole socket lies inside the
    solid on both sides. Selection is farthest-point sampling seeded at the
    thickest spot. Every pin starts with ``male = +1`` (the peg on the +w side).
    """
    lat = _lattice(solid, seam) if lattice is None else lattice
    if lat is None:
        return []
    uu, vv, clear, _ii, _jj = lat
    rp = 0.5 * diameter
    rs = rp + fit
    need = rs + clearance
    ok = (clear >= need) & (np.abs(uu) >= _min_axis(depth, rp, fit, min_axis))
    uu, vv, clear = uu[ok], vv[ok], clear[ok]
    pin_vol = np.pi * rs * rs * 2.0 * depth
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
            pin = _pin(seam, cu[i], cv[i], 2.0 * rs, depth)
            if (pin ^ solid).volume() < 0.98 * pin_vol:
                continue  # breaks out of a thin wall; try the next spot
            chosen.append((cu[i], cv[i]))
            pins.append({
                "seam": seam,
                "center": _seam_world(seam, cu[i], cv[i]),
                "diameter": diameter,
                "depth_each_side": depth,
                "fit": fit,
                "male": 1,
                "clearance_mm": float(cc[i]),
            })
    return pins


def _resample(line: list[tuple[float, float]], step: float = _RAIL_STEP) -> list[tuple[float, float]]:
    """Every point about `step` apart along the polyline, both ends kept."""
    out = [line[0]]
    for p in line[1:-1]:
        if np.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) >= step:
            out.append(p)
    if len(line) > 1:
        if len(out) > 1 and np.hypot(line[-1][0] - out[-1][0], line[-1][1] - out[-1][1]) < 0.5 * step:
            out[-1] = line[-1]
        else:
            out.append(line[-1])
    return out


def _length(line) -> float:
    return float(sum(np.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(line, line[1:])))


def _spine(uu, vv, dd, ii, jj) -> tuple[list[tuple[float, float]], float]:
    """Medial polyline of the region covered by the lattice points
    (8-connected): per connected component, the
    two geodesically farthest points joined by the path of least
    sum(step / clearance^2), which follows the ridge of the distance field
    (boss, then wall, then flare). Returns the longest (line, length)."""
    import heapq

    at = {(int(i), int(j)): k for k, (i, j) in enumerate(zip(ii, jj))}
    steps = [(di, dj, float(np.hypot(di, dj))) for di in (-1, 0, 1) for dj in (-1, 0, 1) if di or dj]

    def nbrs(k):
        for di, dj, h in steps:
            n = at.get((int(ii[k]) + di, int(jj[k]) + dj))
            if n is not None:
                yield n, h

    def dijkstra(src: int, weighted: bool):
        dist, prev = {src: 0.0}, {src: -1}
        heap = [(0.0, src)]
        while heap:
            dk, k = heapq.heappop(heap)
            if dk > dist[k]:
                continue
            for n, h in nbrs(k):
                nd = dk + (h / (dd[n] * dd[n]) if weighted else h)
                if nd < dist.get(n, np.inf):
                    dist[n], prev[n] = nd, k
                    heapq.heappush(heap, (nd, n))
        return dist, prev

    def farthest(dist: dict) -> int:
        return max(dist, key=lambda k: (dist[k], -k))

    seen: set[int] = set()
    best: tuple[list, float] = ([], 0.0)
    for start in range(len(uu)):
        if start in seen:
            continue
        comp, _ = dijkstra(start, False)
        seen.update(comp)
        a = farthest(comp)
        b = farthest(dijkstra(a, False)[0])
        _, prev = dijkstra(a, True)
        path = [b]
        while prev[path[-1]] >= 0:
            path.append(prev[path[-1]])
        line = _resample([(float(uu[k]), float(vv[k])) for k in path])
        length = _length(line)
        if length > best[1] + 1e-9:
            best = (line, length)
    return best


def place_rail(solid, seam: str, sign: float, s: dict | None = None, lattice=None) -> tuple[dict | None, str | None]:
    """A medial rail on one half-seam (the side of the axis where sign(u) ==
    `sign`), or (None, why) when its spine is shorter than 3 rail widths or
    the groove would break through a wall."""
    s = s or seam_settings()
    lat = _lattice(solid, seam) if lattice is None else lattice
    hw, fit, depth = 0.5 * s["rail_width"], s["fit"], s["rail_depth"]
    side = f"{'+' if sign > 0 else '-'}{'y' if seam == 'x' else 'x'}"
    where = f"rail on the {seam} = 0 seam ({side} side)"
    if lat is None:
        return None, f"{where}: empty seam section, pegs instead"
    uu, vv, clear, ii, jj = lat
    dd = np.minimum(clear, _CLAMP)
    reach = max(s["pin_depth"], depth + fit)
    axis = max(_min_axis(s["pin_depth"], 0.5 * s["pin_diameter"], fit), reach + hw + fit + 0.5)
    ok = (dd >= hw + fit + _CLEARANCE) & (np.sign(uu) == sign) & (np.abs(uu) >= axis)
    line, length = _spine(uu[ok], vv[ok], dd[ok], ii[ok], jj[ok])
    if length < 3.0 * s["rail_width"]:
        return None, f"{where}: spine {length:.0f} mm is shorter than 3 x {s['rail_width']:g} mm, pegs instead"
    groove = _rail_solid(seam, line, hw + fit, -(depth + fit), depth + fit, -1.0)
    if (groove ^ solid).volume() < 0.98 * groove.volume():
        return None, f"{where}: groove would break through a wall, pegs instead"
    return {
        "seam": seam,
        "points": [_seam_world(seam, u, v) for u, v in line],
        "width": s["rail_width"],
        "depth": depth,
        "fit": fit,
        "male": 1,
        "length_mm": length,
    }, None


def _rot_z(quarter_turns: int) -> np.ndarray:
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][quarter_turns % 4]
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def _turned(features: list[dict]) -> dict[str, list[dict]]:
    """Copies of +x half-seam features on the y seam by quarter turns. The
    male sign travels with the seam normal, so the pegs land on every
    quarter's clockwise face (quarter 1's y = 0 face) and the sockets on its
    counter-clockwise face: the four quarters are identical."""
    out: dict[str, list[dict]] = {"x": [], "y": []}
    for k in range(4):
        rot = _rot_z(k)
        seam = "y" if k % 2 == 0 else "x"
        for f in features:
            male = f.get("male", 1) * int(round(float((rot @ _FRAMES[f["seam"]][2]) @ _FRAMES[seam][2])))
            g = {**f, "seam": seam, "male": male}
            if "center" in f:
                g["center"] = [float(v) for v in rot @ np.asarray(f["center"])]
            if "points" in f:
                g["points"] = [[float(v) for v in rot @ np.asarray(p)] for p in f["points"]]
            out[seam].append(g)
    return out


def place_pins_c4(
    solid,
    diameter: float = SEAM_DEFAULTS["pin_diameter"],
    depth: float = SEAM_DEFAULTS["pin_depth"],
    per_side: int = SEAM_DEFAULTS["per_side"],
    **kw,
) -> dict[str, list[dict]]:
    """Pin positions for a body with 90-degree rotational symmetry (C4).

    Pins are picked on the +x half of the y seam and copied by quarter
    turns onto the other three half-seams, so every quadrant carries the
    same keys on both of its cut faces: one mold makes all four parts.
    """
    base = [p for p in place_pins(solid, "y", diameter, depth, per_side, **kw) if p["center"][0] > 0]
    return _turned(base)


def place_keys(solid, seams, s: dict, c4: bool = False) -> tuple[dict, dict, list[str]]:
    """Pins and rails for `seams` under seam settings `s`: ({seam: pins},
    {seam: rails}, notes). With `c4` they are placed on the +x half of the y
    seam and copied by quarter turns."""
    pins: dict[str, list[dict]] = {"x": [], "y": []}
    rails: dict[str, list[dict]] = {"x": [], "y": []}
    notes: list[str] = []
    lattices: dict[str, object] = {}
    seam_pins: dict[str, list[dict]] = {}
    halves = [("y", 1.0)] if c4 else [(seam, sign) for seam in seams for sign in (1.0, -1.0)]
    for seam, sign in halves:
        if seam not in lattices:
            lattices[seam] = _lattice(solid, seam)
        if s["key"] == "rail":
            rail, note = place_rail(solid, seam, sign, s, lattices[seam])
            if rail:
                rails[seam].append(rail)
                continue
            notes.append(note)
        if seam not in seam_pins:
            seam_pins[seam] = place_pins(
                solid, seam, s["pin_diameter"], s["pin_depth"], s["per_side"], fit=s["fit"], lattice=lattices[seam]
            )
        pins[seam] += [p for p in seam_pins[seam] if np.sign(_seam_uv(seam, p["center"])[0]) == sign]
    if c4:
        pins, rails = _turned(pins["y"]), _turned(rails["y"])
    return pins, rails, notes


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
    """Dowel sockets through both faces (pin radius + fit, depth each side)."""
    import manifold3d as m3d

    cut = []
    for p in pins:
        u, v = _seam_uv(p["seam"], p["center"])
        cut.append(_pin(p["seam"], u, v, p["diameter"] + 2.0 * p.get("fit", 0.0), p["depth_each_side"]))
    return m3d.Manifold.batch_boolean(cut, m3d.OpType.Add)


def _piece(point, parts: int) -> str:
    """Short name (R/L, or RT/LT/LB/RB) of the part containing `point`."""
    name = "R" if point[0] > 0 else "L"
    return name if parts == 2 else name + ("T" if point[1] > 0 else "B")


def _sides(seam: str, at, male: float) -> tuple[np.ndarray, np.ndarray]:
    """Points 1 mm into the male and the female part of a key on `seam` at `at`."""
    w = _FRAMES[seam][2]
    at = np.asarray(at, float)
    return at + male * w, at - male * w


def _key_solids(pins: list[dict], rails: list[dict]):
    """[(male point, female point, peg/tongue, socket/groove)] for pegs and rails."""
    out = []
    for p in pins:
        u, v = _seam_uv(p["seam"], p["center"])
        rp, m = 0.5 * p["diameter"], p["male"]
        d = p["depth_each_side"]
        out.append((*_sides(p["seam"], p["center"], m), _peg(p["seam"], u, v, rp, d - 0.5, m), _socket(p["seam"], u, v, rp + p["fit"], d, m)))
    for r in rails:
        line = [_seam_uv(r["seam"], q) for q in r["points"]]
        hw, fit, d, m = 0.5 * r["width"], r["fit"], r["depth"], r["male"]
        tongue = _rail_solid(r["seam"], line, hw, -_EMBED, d, m)
        groove = _rail_solid(r["seam"], line, hw + fit, -_EMBED, d + fit, m)
        out.append((*_sides(r["seam"], r["points"][0], m), tongue, groove))
    return out


def split(
    solid,
    parts: int,
    pins: dict[str, list[dict]] | None = None,
    rails: dict[str, list[dict]] | None = None,
    key: str = "dowels",
) -> list[tuple[str, object]]:
    """Cut `solid` into 1, 2 (x seam) or 4 (x and y seams) named parts.

    ``dowels`` cuts the pin sockets through both faces before the split;
    ``pegs`` / ``rail`` cut sockets and grooves from the female parts and
    union pegs and tongues onto the male parts after it.
    """
    import manifold3d as m3d

    if parts == 1:
        return [("full", solid)]
    if parts not in (2, 4):
        raise ValueError("parts must be 1, 2 or 4")
    pins, rails = pins or {}, rails or {}
    seams = ["x"] if parts == 2 else ["x", "y"]
    cut_pins = [p for s in seams for p in pins.get(s, [])]
    cut_rails = [r for s in seams for r in rails.get(s, [])]
    dowels = key == "dowels"
    body = solid - _pin_cutters(cut_pins) if dowels and cut_pins else solid
    right, left = body.split_by_plane((1.0, 0.0, 0.0), 0.0)
    if parts == 2:
        pieces = {"R": right, "L": left}
    else:
        pieces = {}
        for name, half in (("R", right), ("L", left)):
            top, bottom = half.split_by_plane((0.0, 1.0, 0.0), 0.0)
            pieces[name + "T"], pieces[name + "B"] = top, bottom
    if not dowels:
        add: dict[str, list] = {n: [] for n in pieces}
        sub: dict[str, list] = {n: [] for n in pieces}
        for male_at, female_at, plus, minus in _key_solids(cut_pins, cut_rails):
            add[_piece(male_at, parts)].append(plus)
            sub[_piece(female_at, parts)].append(minus)
        for n in pieces:
            if sub[n]:
                pieces[n] = pieces[n] - m3d.Manifold.batch_boolean(sub[n], m3d.OpType.Add)
            if add[n]:
                pieces[n] = pieces[n] + m3d.Manifold.batch_boolean(add[n], m3d.OpType.Add)
    if parts == 2:
        return [("half-R", pieces["R"]), ("half-L", pieces["L"])]
    # Quadrant numbering: counter-clockwise from +x +y, viewed from the mouth.
    order = {"RT": 1, "LT": 2, "LB": 3, "RB": 4}
    return [(f"quarter-{order[n]}", pieces[n]) for n in sorted(pieces, key=lambda n: order[n])]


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


def _seam_report(s: dict, pins: dict, rails: dict, seams, notes: list[str]) -> dict:
    rep = {
        "key": s["key"],
        "count": sum(len(pins.get(x, [])) for x in seams),
        "diameter": s["pin_diameter"],
        "depth_each_side": s["pin_depth"],
        "fit": s["fit"],
    }
    if s["key"] == "rail":
        rep.update({"rail_width": s["rail_width"], "rail_depth": s["rail_depth"]})
    if notes:
        rep["notes"] = notes
    return rep


def print_kit(
    design: dict,
    tier: str = "preview",
    pin_diameter: float | None = None,
    pin_depth: float | None = None,
    c4: bool = False,
    key: str | None = None,
    fit: float | None = None,
    per_side: int | None = None,
    rail_width: float | None = None,
    rail_depth: float | None = None,
):
    """Full body, halves and quarters with seam keys, plus a report.

    Keys follow `design.print.seam`; explicit keyword arguments override it.
    `c4` places the keys by quarter turns and reports `quadrant_mismatch`;
    use it for rotationally symmetric designs that are cast or printed from
    one quadrant.

    Returns ({name: manifold}, report); ``report["pins"]`` and
    ``report["rails"]`` list the keys, ``report["seam"]`` summarises them.
    """
    from .export import build_solid

    s = seam_settings(
        design, key=key, pin_diameter=pin_diameter, pin_depth=pin_depth, fit=fit, per_side=per_side,
        rail_width=rail_width, rail_depth=rail_depth,
    )
    solid, pb = build_solid(design, tier)
    bed = _bed(design, pb)
    pins, rails, notes = place_keys(solid, ("x", "y"), s, c4)
    parts = {"full": solid}
    for n in (2, 4):
        parts.update(dict(split(solid, n, pins, rails, s["key"])))
    report = {
        "tier": tier,
        "print": pb["report"],
        "holes": pb["holes"],
        "seam": _seam_report(s, pins, rails, ("x", "y"), notes),
        "pins": pins["x"] + pins["y"],
        "rails": rails["x"] + rails["y"],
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
    pin_diameter: float | None = None,
    pin_depth: float | None = None,
    stem: str = "waveguide",
    key: str | None = None,
) -> tuple[bytes, dict]:
    """Halves (2) or quarters (4) with seam keys, as a zip of STLs, plus a report.

    Keys follow `design.print.seam` (explicit arguments override it).
    Quarters of a C4 body (`seam_mismatch` < 0.02) get their keys by quarter
    turns, so all four parts are identical and one print file serves for each.
    """
    from .export import build_solid, extra_files, stl_bytes

    if parts not in (2, 4):
        raise ValueError("parts must be 2 or 4")
    s = seam_settings(design, key=key, pin_diameter=pin_diameter, pin_depth=pin_depth)
    solid, pb = build_solid(design, tier)
    c4 = parts == 4 and seam_mismatch(solid) < 0.02
    seams = ("x",) if parts == 2 else ("x", "y")
    pins, rails, notes = place_keys(solid, seams, s, c4)
    pieces = split(solid, parts, pins, rails, s["key"])
    bed = _bed(design, pb)
    files, extras = extra_files(pb, stem)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, m in pieces:
            zf.writestr(f"{stem}-{name}.stl", stl_bytes(m))
        for name, data in files.items():
            zf.writestr(name, data)
    report = dict(pb["report"])
    report.update({
        "tier": tier,
        "holes": len(pb["holes"]),
        "split": parts,
        "c4": c4,
        "pins": _seam_report(s, pins, rails, seams, notes),
        "rails": sum(len(rails.get(x, [])) for x in seams),
        "parts": {name: part_report(m, bed) for name, m in pieces},
    })
    if extras:
        report["extras"] = extras
    return buf.getvalue(), report
