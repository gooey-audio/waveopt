"""TPU mould for casting the whole print body in concrete: a core and two
bolted halves, printed directly in TPU (no master, no silicone). Twin of
api/_lib/mould.ts; docs/tpu-mould.md walks through the cast.

For smaller beds the same mould comes in quadrants (split=4): the shell and
the core are cut on both x = 0 and y = 0 into four bolted quadrants and four
keyed core quarters (see _quad_frame).

A rolled lip (faceplate.style = "roundover") has no flat front to part on:
the halves part at the lip's widest point instead (see _parting_z), and the
core's slab, thicker by the lip in front of that, moulds the lip's front.

A cradle stand (print.base.kind = "stand") comes with its own one-piece cup
(see _part_cup): the stand is cast upside down, its floor face the open top.

A box (print.base.kind = "box") is a prism, so it needs no slab or shell: see
_box_mould. Four bolted wall quadrants stand on a flat board you supply (glass
or acrylic gives the front a gloss finish), a core plugs the horn, and a bridge
across the wall tops carries the tweeter-pocket puck. One rod through the
board, core and bridge clamps it all down. Pour to the line on the walls.

Cast mouth-down. The core is a base slab under the faceplate front plus a plug
that fills the flare and bore; it pulls out of the cast along +z (out of the
mouth). The halves wrap the outer body, split on x = 0 or y = 0 (whichever
leaves less undercut), and slide off sideways. The rear face (driver face) is
the open top: fill to the brim and screed. Ears on the sides carry the clamp
bolts: bolts across the seam flanges hold the halves together, bolts through a
bottom lip hold them down on the slab. Faceplate holes are cast in (pins on the
core); holes that do not open on the faceplate front are reported for drilling
after the cast. Vents run up from the rim of the faceplate back, the one big
flat ceiling of a mouth-down pour.
"""

from __future__ import annotations

import io
import math
import zipfile

import numpy as np

MOULD = {
    "wall": 12.0,  # TPU around the body
    "base": 10.0,  # core slab under the faceplate front
    "ear": 20.0,  # how far the clamp ears stand off the block
    "flange": 8.0,  # seam flange (per half) and bottom lip thickness
    "bolt": 5.5,  # M5 clearance
    "pocket": 14.0,  # nut/washer pocket diameter
    "bolt_spacing": 50.0,
    "vent": 3.0,  # air vents over the faceplate back
    "vent_spacing": 40.0,
    "key": 3.0,  # registration bump radius
    "key_fit": 0.3,
    "segments": 32,
}

TPU_G_CM3 = 1.21
TPU_FILL = 0.3  # ~1.2 mm walls + 10-15% gyroid, roughly
CONCRETE_G_CM3 = 2.3
G = 9.81
LOCKED_MM3 = 50.0  # release overlap above this means the piece is stuck
CEILING_NUP = 0.7  # mould faces within ~45 degrees of facing straight down

# The cup for a separate part (the cradle stand).
CUP = {
    "wall": 6.0,  # TPU around the part's outline
    "floor": 5.0,  # TPU under the deepest point of the cavity
}
CONCRETE_MIN_MM = 10.0  # thinner concrete sections chip and crack
RESIN_G_CM3 = 1.1  # clear casting epoxy

# The open-top box mould (_box_mould).
BOX = {
    "lift": 3.0,  # walls stand this far above the fill line; the bridge clears it by as much
    "groove": 0.6,  # fill-line groove depth in the wall faces
    "bar_width": 30.0,
    "bar_thickness": 10.0,
    "pin": 6.0,  # bridge pins into sockets in the wall tops
    "pin_depth": 5.0,
    "fit": 0.3,
}


# Design -> frame: the y seam builds in a frame turned -90 degrees about z
# (design y -> frame x), so the halves always split on frame x = 0.
_TURN = {"x": 0.0, "y": -90.0}
_PULLS = {"core": (0.0, 0.0, 1.0), "half-R": (1.0, 0.0, 0.0), "half-L": (-1.0, 0.0, 0.0)}


def _m3d():
    import manifold3d as m3d

    return m3d


def _box(x0, x1, y0, y1, z0, z1):
    return _m3d().Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def _rod(axis: str, at, length: float, d: float):
    """Cylinder from `at` to `at` + length along x, y or z."""
    c = _m3d().Manifold.cylinder(length, d / 2, d / 2, MOULD["segments"])
    if axis == "x":
        c = c.rotate((0.0, 90.0, 0.0))
    elif axis == "y":
        c = c.rotate((-90.0, 0.0, 0.0))
    return c.translate(tuple(at))


def _seam_ear(sx: float, sy: float, yb: float, xb: float, z0: float, z1: float, swap: bool = False):
    """Seam flange plus a 45 degree gusset back to the block, so it prints unsupported.
    The ear stands off the block face at `yb` on the x = 0 seam; `swap` mirrors
    it onto the y = 0 seam, standing off the block face at x = `yb`."""
    m3d = _m3d()
    ear, flange = MOULD["ear"], MOULD["flange"]
    reach = min(flange + ear, xb)
    pts = [(0, yb), (0, yb + ear), (flange, yb + ear), (reach, yb + ear - (reach - flange)), (reach, yb)]
    pts = [(sx * y, sy * x) if swap else (sx * x, sy * y) for x, y in pts]
    cs = m3d.CrossSection([pts], m3d.FillRule.NonZero)  # mirroring flips the winding
    return cs.extrude(z1 - z0).translate((0.0, 0.0, z0))


def _union(solids):
    m3d = _m3d()
    return m3d.Manifold.batch_boolean(list(solids), m3d.OpType.Add)


def _bbox(m):
    b = m.bounding_box()
    return np.array(b[:3]), np.array(b[3:])


def _linspace(a: float, b: float, n: int) -> list[float]:
    return [(a + b) / 2] if n == 1 else [a + (b - a) * i / (n - 1) for i in range(n)]


def _turn(m, deg: float):
    return m.rotate((0.0, 0.0, deg)) if deg else m


def _overlap(piece, cast, d, dist: float) -> float:
    """Overlap (mm^3) of a piece with the cast after sliding it `dist` mm along `d`."""
    moved = piece.translate(tuple(dist * c for c in d))
    return max(0.0, (moved ^ cast).volume())


def _triangles(m):
    mesh = m.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3].astype(float)
    t = np.asarray(mesh.tri_verts, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    length = np.linalg.norm(cross, axis=1)
    ok = length > 1e-12
    up = np.zeros(len(t))
    up[ok] = -cross[ok, 2] / length[ok]  # cast mouth-down, so "up" is -z
    return up, 0.5 * length, (a[:, 2] + b[:, 2] + c[:, 2]) / 3


def _pour_loads(cast, z_rear: float) -> dict:
    """Faces the concrete rises under (air traps) and the hydrostatic uplift on the mould."""
    up, area, z = _triangles(cast)
    depth = z - z_rear
    wet = (up > 0) & (depth >= 0.5)  # the open top is not a ceiling
    ceiling = area[wet & (up > CEILING_NUP)].sum()
    uplift = (CONCRETE_G_CM3 * 1000 * G * (depth[wet] / 1000) * (area[wet] / 1e6) * up[wet]).sum()
    return {"ceiling_area_cm2": float(ceiling / 100), "uplift_N": float(uplift), "hold_down_kg": float(uplift / G)}


def _parting_z(body, rolled: bool) -> float:
    """Height of the plane where the shell meets the core. A flat faceplate
    front parts on itself. A rolled lip parts at its widest point, the top of
    the highest face that looks back (design -z): everything in front of it
    faces the mouth and comes away with the core, everything behind it with
    the shell."""
    lo, hi = _bbox(body)
    if not rolled:
        return float(hi[2])
    mesh = body.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3].astype(float)
    t = np.asarray(mesh.tri_verts, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    length = np.linalg.norm(cross, axis=1)
    back = (length > 1e-12) & (cross[:, 2] < -1e-3 * np.maximum(length, 1e-12))
    z = float(np.max(np.maximum(np.maximum(a[back, 2], b[back, 2]), c[back, 2]))) if back.any() else float(lo[2])
    return min(max(z, float(lo[2]) + 1), float(hi[2]) - 1)


def _inside(polys, x: float, y: float) -> bool:
    hit = False
    for ring in polys:
        n = len(ring)
        for i in range(n):
            a, b = ring[i], ring[i - 1]
            if (a[1] > y) != (b[1] > y) and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                hit = not hit
    return hit


def _vents(body, z_rear: float, z_open: float | None = None, every: bool = False) -> list:
    """Vents over the biggest flat ceiling (the faceplate back, cast mouth-down):
    air under it has nowhere to go, so drill straight up from its outer edge
    through the halves to the open top (`z_open`, default the rear face),
    every `vent_spacing` mm. `every` vents each flat ceiling over 500 mm²."""
    m3d = _m3d()
    vent, spacing = MOULD["vent"], MOULD["vent_spacing"]
    up, area, z = _triangles(body)
    flat = (up >= 0.97) & (z - z_rear >= 1)
    if not flat.any():
        return []
    keys = np.round(z[flat] * 4) / 4
    zs, inv = np.unique(keys, return_inverse=True)
    sums = np.bincount(inv, weights=area[flat])
    if sums.max() <= 500:  # mm^2: smaller flat ceilings are left to vibration
        return []
    if every:
        return [v for z, a in zip(zs, sums) if a > 500 for v in _vents_at(body, z_rear, float(z), z_open)]
    return _vents_at(body, z_rear, float(zs[int(np.argmax(sums))]), z_open)


def _vents_at(body, z_rear: float, z_plate: float, z_open: float | None) -> list:
    m3d = _m3d()
    vent, spacing = MOULD["vent"], MOULD["vent_spacing"]
    r = vent / 2
    z_open = z_rear if z_open is None else z_open
    plate = body.slice(z_plate + 0.3)
    behind = body.slice(z_plate - 0.3)
    rings = plate.offset(-(r + 1.5), m3d.JoinType.Round).to_polygons()
    blocked = behind.offset(r + 2, m3d.JoinType.Round).to_polygons()
    lowered = body.translate((0.0, 0.0, -0.05))

    out, sites = [], []
    for ring in rings:
        carry = spacing / 2
        for i in range(len(ring)):
            a, b = ring[i], ring[(i + 1) % len(ring)]
            seg = math.hypot(b[0] - a[0], b[1] - a[1])
            s = carry
            while s < seg:
                x = a[0] + (b[0] - a[0]) * s / seg
                y = a[1] + (b[1] - a[1]) * s / seg
                s += spacing
                if _inside(blocked, x, y) or any(math.hypot(x - sx, y - sy) < spacing / 2 for sx, sy in sites):
                    continue
                v = _rod("z", (x, y, z_open - 1), z_plate - z_open + 1.01, vent)
                if (v ^ lowered).volume() < 0.5:
                    sites.append((x, y))
                    out.append(v)
            carry = ((carry - seg) % spacing + spacing) % spacing
    return out


def _frame(body, cast, z_part: float) -> dict:
    """The mould in a frame whose seam is x = 0: halves slide off along +-x,
    the core along +z. `cast` is the body less the cast-in pins. The shell
    meets the core's slab at `z_part` (see _parting_z)."""
    k = MOULD
    wall, base, ear, flange, bolt, pocket = k["wall"], k["base"], k["ear"], k["flange"], k["bolt"], k["pocket"]
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])
    xb = max(-lo[0], hi[0]) + wall
    yb = max(-lo[1], hi[1]) + wall
    ye = yb + ear
    z_base = z_front + base  # the slab's underside

    # Envelope: block, seam ears, bottom lips, slab. The halves are what the
    # block (no slab) leaves outside the body; the core is the rest, taken by
    # subtraction (a split at the faceplate plane leaves a zero-thickness skin
    # joining plug and halves, and touching solids do not fuse in a union).
    upper = [_box(-xb, xb, -yb, yb, z_rear, z_part)]
    upper += [_seam_ear(sx, sy, yb, xb, z_rear, z_part) for sx in (1, -1) for sy in (1, -1)]
    upper += [_box(-xb, xb, yb if sy > 0 else -ye, ye if sy > 0 else -yb, z_part - flange, z_part) for sy in (1, -1)]
    upper = _union(upper)
    envelope = upper + _box(-xb, xb, -ye, ye, z_part, z_base)

    exterior = [c for c in (upper - body).decompose() if max(-_bbox(c)[0][0], _bbox(c)[1][0]) >= xb - 1e-3]
    if not exterior:
        raise RuntimeError("mould: no material outside the body")
    shell = _union(exterior)
    core = (envelope - cast) - shell

    # Clamp bolts across the seam flanges, clear of the bottom lip; bolts down
    # through the lip and slab, midway between the gusset and the block end,
    # heads in pockets that leave base / 2 of slab under the lip.
    y_bolt = yb + ear / 2
    z_top = z_rear + pocket / 2 + 2
    z_bot = z_part - flange - pocket / 2 - 2
    nx = max(2, math.ceil((z_bot - z_top) / k["bolt_spacing"]) + 1) if z_bot > z_top else 1
    bolt_z = _linspace(z_top, max(z_top, z_bot), nx)
    xz = min((flange + ear + xb) / 2, xb - pocket / 2 - 1)
    x_len = flange + ear + 1
    cutters = []
    for sy in (1, -1):
        for z in bolt_z:
            cutters.append(_rod("x", (-x_len, sy * y_bolt, z), 2 * x_len, bolt))
            cutters.append(_rod("x", (flange, sy * y_bolt, z), x_len, pocket))
            cutters.append(_rod("x", (-flange - x_len, sy * y_bolt, z), x_len, pocket))
        for sx in (1, -1):
            cutters.append(_rod("z", (sx * xz, sy * y_bolt, z_part - flange - 1), z_base - z_part + flange + 2, bolt))
            cutters.append(_rod("z", (sx * xz, sy * y_bolt, z_part + base / 2), z_base - z_part - base / 2 + 1, pocket))
    cutter = _union(cutters)
    vents = _vents(body, z_rear)

    # Registration: a bump on R that sits in a socket on L, mid-flange.
    z_key = (bolt_z[0] + bolt_z[1]) / 2 if nx >= 2 else (z_rear + z_part - flange) / 2
    m3d = _m3d()

    def key_at(sy, r):
        return m3d.Manifold.sphere(r, k["segments"]).translate((0.0, sy * y_bolt, z_key))

    bumps = key_at(1, k["key"]) + key_at(-1, k["key"])
    sockets = key_at(1, k["key"] + k["key_fit"]) + key_at(-1, k["key"] + k["key_fit"])

    cut = shell - cutter
    if vents:
        cut = cut - _union(vents)
    right, left = cut.split_by_plane((1.0, 0.0, 0.0), 0.0)
    _, bump_l = bumps.split_by_plane((1.0, 0.0, 0.0), 0.0)
    parts = [("core", core - cutter), ("half-R", right + bump_l), ("half-L", left - sockets)]
    return {"parts": parts, "envelope": envelope, "seam_bolts": 2 * nx, "vents": len(vents)}


# Quadrant i (counter-clockwise from +x +y, seen from the mouth) and its signs.
_QUAD_SIGNS = ((1, 1), (-1, 1), (-1, -1), (1, -1))


def _lip_collar(xb, yb, xe, ye, z_low, z_lip, z_front):
    """Bottom lip on all four sides with a 45 degree chamfer under it back to
    the block, so the quadrants print rear face down without supports."""
    pts = [(sx * xb, sy * yb, z_low) for sx, sy in _QUAD_SIGNS]
    pts += [(sx * xe, sy * ye, z) for sx, sy in _QUAD_SIGNS for z in (z_lip, z_front)]
    return _m3d().Manifold.hull_points(np.asarray(pts, float))


def _solid(m):
    """Drop the zero-volume slivers coplanar faces leave behind."""
    comps = m.decompose()
    keep = [c for c in comps if c.volume() > 1] or comps
    return _m3d().Manifold.compose(keep)


def _split_quads(m) -> list:
    """Cut on x = 0 and y = 0: quarters counter-clockwise from +x +y."""
    right, left = m.split_by_plane((1.0, 0.0, 0.0), 0.0)
    q1, q4 = right.split_by_plane((0.0, 1.0, 0.0), 0.0)
    q2, q3 = left.split_by_plane((0.0, 1.0, 0.0), 0.0)
    return [q1, q2, q3, q4]


def _add_keys(parts: list, sites) -> list:
    """Site k sits on the seam between quarters k-1 and k (counter-clockwise from
    +x): a bump on quarter k, a socket in quarter k-1. Every quarter gets one
    bump and one socket, so a C4 body gives four identical parts."""
    m3d = _m3d()
    k = MOULD
    parts = list(parts)
    for i, at in enumerate(sites):
        q = i % 4
        parts[q] = parts[q] + m3d.Manifold.sphere(k["key"], k["segments"]).translate(tuple(at))
        parts[(q + 3) % 4] = parts[(q + 3) % 4] - m3d.Manifold.sphere(k["key"] + k["key_fit"], k["segments"]).translate(tuple(at))
    return parts


def _quad_frame(body, cast, z_part: float) -> dict:
    """The mould cut into quadrants on x = 0 and y = 0, in design coordinates:
    four core quarters that pull along +z and four shell quadrants bolted
    together on both seams. Each quadrant is bolted twice through its lip to
    the slab quarter under it, so every piece is held down on its own."""
    k = MOULD
    wall, base, ear, flange, bolt, pocket = k["wall"], k["base"], k["ear"], k["flange"], k["bolt"], k["pocket"]
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])
    xb = max(-lo[0], hi[0]) + wall
    yb = max(-lo[1], hi[1]) + wall
    xe, ye = xb + ear, yb + ear
    z_lip = z_part - flange
    z_base = z_front + base
    drop = min(ear, z_lip - z_rear)

    # Envelope: block, seam ears on both seams, the lip collar and the slab.
    # Shell and core as in _frame.
    upper = [_box(-xb, xb, -yb, yb, z_rear, z_part)]
    upper += [_seam_ear(sx, sy, yb, xb, z_rear, z_part) for sx in (1, -1) for sy in (1, -1)]
    upper += [_seam_ear(sx, sy, xb, yb, z_rear, z_part, swap=True) for sx in (1, -1) for sy in (1, -1)]
    upper.append(_lip_collar(xb, yb, xe, ye, z_lip - drop, z_lip, z_part))
    upper = _union(upper)
    envelope = upper + _box(-xe, xe, -ye, ye, z_part, z_base)

    exterior = [c for c in (upper - body).decompose() if max(-_bbox(c)[0][0], _bbox(c)[1][0]) >= xb - 1e-3]
    if not exterior:
        raise RuntimeError("mould: no material outside the body")
    shell = _union(exterior)
    core = (envelope - cast) - shell

    # Clamp bolts across both seams, clear of the collar; two hold-down bolts
    # per quadrant down through the lip and slab, nuts in wells under the lip.
    x_bolt, y_bolt = xb + ear / 2, yb + ear / 2
    z_top = z_rear + pocket / 2 + 2
    z_bot = z_lip - drop - pocket / 2 - 2
    nx = max(2, math.ceil((z_bot - z_top) / k["bolt_spacing"]) + 1) if z_bot > z_top else 1
    bolt_z = _linspace(z_top, max(z_top, z_bot), nx)
    xz = min((flange + ear + xb) / 2, xb - pocket / 2 - 1)
    yz = min((flange + ear + yb) / 2, yb - pocket / 2 - 1)
    length = flange + ear + 1
    cutters = []
    for s in (1, -1):
        for z in bolt_z:
            cutters.append(_rod("x", (-length, s * y_bolt, z), 2 * length, bolt))
            cutters.append(_rod("x", (flange, s * y_bolt, z), length, pocket))
            cutters.append(_rod("x", (-flange - length, s * y_bolt, z), length, pocket))
            cutters.append(_rod("y", (s * x_bolt, -length, z), 2 * length, bolt))
            cutters.append(_rod("y", (s * x_bolt, flange, z), length, pocket))
            cutters.append(_rod("y", (s * x_bolt, -flange - length, z), length, pocket))
    sites = []
    for sx, sy in _QUAD_SIGNS:
        sites += [(sx * xz, sy * y_bolt), (sx * x_bolt, sy * yz)]
    for x, y in sites:
        cutters.append(_rod("z", (x, y, z_lip - 1), z_base - z_lip + 2, bolt))
        cutters.append(_rod("z", (x, y, z_part + base / 2), z_base - z_part - base / 2 + 1, pocket))
        cutters.append(_rod("z", (x, y, z_lip - drop - 1), drop + 1, pocket))
    cutter = _union(cutters)
    vents = _vents(body, z_rear)

    # Registration: one key mid-flange on each half-seam of the shell, two on
    # each half-seam of the slab (under the ears and halfway to the axis).
    z_key = (bolt_z[0] + bolt_z[1]) / 2 if nx >= 2 else (z_rear + z_lip - drop) / 2
    ring = [(x_bolt, 0.0), (0.0, y_bolt), (-x_bolt, 0.0), (0.0, -y_bolt)]
    inner = [(xb / 2, 0.0), (0.0, yb / 2), (-xb / 2, 0.0), (0.0, -yb / 2)]
    z_slab = z_front + base / 2

    cut = shell - cutter
    if vents:
        cut = cut - _union(vents)
    quads = _add_keys(_split_quads(cut), [(x, y, z_key) for x, y in ring])
    cores = _add_keys(_split_quads(core - cutter), [(x, y, z_slab) for x, y in ring + inner])
    parts = [(f"core-{i + 1}", _solid(m)) for i, m in enumerate(cores)] + [(f"quad-{i + 1}", _solid(m)) for i, m in enumerate(quads)]
    return {
        "parts": parts,
        "envelope": envelope,
        "seam_bolts": 4 * nx,
        "base_sites": [[float(x), float(y)] for x, y in sites],
        "vents": len(vents),
    }


def _quad_release(parts, cast) -> dict:
    """Core quarters pull along +z. Each shell quadrant tries a diagonal pull and
    the two seam axes and keeps the diagonal unless an axis leaves clearly less
    in the way: only the diagonal moves away from both neighbours."""
    release = {}
    for name, m in parts:
        if name.startswith("core"):
            pulls = {"z": (0.0, 0.0, 1.0)}
        else:
            sx, sy = _QUAD_SIGNS[int(name[-1]) - 1]
            r = math.sqrt(0.5)
            pulls = {"diag": (sx * r, sy * r, 0.0), "x": (float(sx), 0.0, 0.0), "y": (0.0, float(sy), 0.0)}
        tried = {n: _overlap(m, cast, d, 5.0) for n, d in pulls.items()}
        best = None
        for n in pulls:
            if best is None or tried[n] < tried[best] - 1:
                best = n
        at5 = tried[best]
        release[name] = {
            "undercut_cm3_per_mm": _overlap(m, cast, pulls[best], 1.0) / 1000,
            "overlap_5mm_cm3": at5 / 1000,
            "locked": bool(at5 > LOCKED_MM3),
            "pull": list(pulls[best]),
        }
        if len(pulls) > 1:
            release[name]["pulls_tried"] = {n: v / 1000 for n, v in tried.items()}
    return release


def _outline(m):
    """The part's shadow on the xy plane, holes filled in."""
    m3d = _m3d()
    rings = []
    for ring in m.project().to_polygons():
        r = np.asarray(ring, float)
        if np.sum(r[:, 0] * np.roll(r[:, 1], -1) - np.roll(r[:, 0], -1) * r[:, 1]) > 0:  # outer rings run CCW
            rings.append(r)
    return m3d.CrossSection(rings, m3d.FillRule.Positive)


def _part_cup(part: dict) -> dict:
    """A one-piece TPU cup for a separate part built floor-down (the cradle
    stand). The stand is a heightfield over its floor with vertical holes, so
    it casts upside down: the floor face is the open top (fill to the brim and
    screed), every cavity face is under the concrete (no air traps, no
    uplift), and the cast lifts straight out. The screw holes come out of the
    cut as TPU pins standing up from the cup floor. The cup has a flat bottom
    and its cavity faces up, so it prints as it is used, without supports.
    Cup and cast are returned in that (print) position."""
    from .export import build_part

    m3d = _m3d()
    upright = build_part(part)
    lo, hi = _bbox(upright)
    height = float(hi[2] - lo[2])
    top = CUP["floor"] + height
    cast = upright.rotate((180.0, 0.0, 0.0))
    clo, chi = _bbox(cast)
    cast = cast.translate((-(clo[0] + chi[0]) / 2, -(clo[1] + chi[1]) / 2, top - chi[2]))
    outer = _outline(cast).offset(CUP["wall"], m3d.JoinType.Round).extrude(top)
    cup = _solid(outer - cast)

    # Thinnest concrete: the lowest face that looks up when the stand stands
    # on its floor (the saddle bottom, the arm, the feet, the pad).
    up, _, _ = _triangles(upright)
    mesh = upright.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts, dtype=np.int64)
    flat = up < -0.75  # _triangles measures "up" along -z; skips 45 degree countersinks
    thinnest = float(v[t[flat]][:, :, 2].min() - lo[2]) if flat.any() else height

    at1, at5 = _overlap(cup, cast, (0.0, 0.0, -1.0), 1.0), _overlap(cup, cast, (0.0, 0.0, -1.0), 5.0)
    cast_cm3, tpu_cm3 = cast.volume() / 1000, cup.volume() / 1000
    report = {
        "cup": {"wall_mm": CUP["wall"], "floor_mm": CUP["floor"]},
        "fill_height_mm": height,
        "concrete": {"volume_cm3": cast_cm3, "kg": cast_cm3 * CONCRETE_G_CM3 / 1000},
        "tpu": {"solid_cm3": tpu_cm3, "est_grams": tpu_cm3 * TPU_G_CM3 * TPU_FILL},
        "release": {
            "undercut_cm3_per_mm": at1 / 1000,
            "overlap_5mm_cm3": at5 / 1000,
            "locked": bool(at5 > LOCKED_MM3),
            "pull": [0.0, 0.0, 1.0],  # the cast lifts out of the cup
        },
        "pieces": len(cup.decompose()),
        "holes_cast": int(upright.genus()),
        "thinnest_mm": thinnest,
        "thin": bool(thinnest < CONCRETE_MIN_MM),
        "notes": list(part.get("notes") or []),
    }
    return {"cup": cup, "cast": cast, "report": report}


def _filled(cs):
    """A cross-section with its holes filled: the outer (CCW) rings only."""
    m3d = _m3d()
    rings = []
    for ring in cs.to_polygons():
        r = np.asarray(ring, float)
        if np.sum(r[:, 0] * np.roll(r[:, 1], -1) - np.roll(r[:, 0], -1) * r[:, 1]) > 0:
            rings.append(r)
    return m3d.CrossSection(rings, m3d.FillRule.Positive)


def _slab(cs, z0: float, z1: float):
    return cs.extrude(z1 - z0).translate((0.0, 0.0, z0))


def _seam_reach(m, d, z: float) -> float:
    """How far solid `m` reaches from the axis along the half-seam direction
    `d` ((1, 0), (0, 1), ...) at height z (0 if it does not)."""
    big = 1e4
    x0, x1 = (0.0, big) if d[0] > 0 else (-big, 0.0) if d[0] < 0 else (-0.3, 0.3)
    y0, y1 = (0.0, big) if d[1] > 0 else (-big, 0.0) if d[1] < 0 else (-0.3, 0.3)
    hit = m ^ _box(x0, x1, y0, y1, z - 0.3, z + 0.3)
    if hit.is_empty():
        return 0.0
    lo, hi = _bbox(hit)
    return float(max(hi[0], -lo[0]) if d[0] else max(hi[1], -lo[1]))


def _core_key_sites(core, r_in: float) -> list:
    """Key sites for a core cut on x = 0 and y = 0, in _add_keys order (+x, +y,
    -x, -y per level): a third and two thirds of the way from the throat to
    the mouth, midway between the rod hole and the horn wall on each
    half-seam, wherever the wall leaves room for a key all round."""
    k = MOULD["key"] + MOULD["key_fit"]
    lo, hi = _bbox(core)
    sites = []
    for f in (1 / 3, 2 / 3):
        z = float(lo[2] + f * (hi[2] - lo[2]))
        level = []
        for d in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            # The narrower section a key-radius towards the throat bounds it.
            reach = min(_seam_reach(core, d, z), _seam_reach(core, d, z - k - 1))
            r = max(r_in + k + 1.5, 0.5 * (r_in + reach))
            if reach - r < k + 2.5:
                break
            level.append((d[0] * r, d[1] * r, z))
        if len(level) == 4:
            sites += level
    return sites


def _box_mould(design: dict, body, pb: dict, split: int = 2) -> dict:
    """Open-top mould for a box base, in design coordinates (cast mouth-down
    on a flat board at z_front; the rear face, z_rear, is the free surface).

    The walls are the block's outside less the body, standing `lift` mm
    proud of the fill line with a groove marking it, cut into four bolted
    quadrants (each fits a 256 mm bed where two halves would not). The core
    is the horn's inside: the flare and the bore pull out through the mouth.
    A dome tweeter's pocket is wider than the bore, so its puck hangs from a
    bridge that is pinned across the wall tops. A rod through the
    board, the core and the bridge clamps the lot down: the bridge holds the
    walls on the board, the core against its buoyancy and the walls square
    to it.

    split=4 also cuts the core into four keyed quarters on x = 0 and y = 0,
    for beds too small for it whole; the bridge's puck (or stem) clamps
    their tops down together."""
    m3d = _m3d()
    k, b = MOULD, BOX
    wall, ear, flange, bolt, pocket = k["wall"], k["ear"], k["flange"], k["bolt"], k["pocket"]
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])
    z_top = z_rear - b["lift"]
    xb = max(-lo[0], hi[0]) + wall
    yb = max(-lo[1], hi[1]) + wall

    block = _box(-xb, xb, -yb, yb, z_rear, z_front)
    pieces = (block - body).decompose()
    outside = [c for c in pieces if max(-_bbox(c)[0][0], _bbox(c)[1][0]) >= xb - 1e-3]
    if not outside:
        raise RuntimeError("mould: no material outside the body")
    inside = [c for c in pieces if max(-_bbox(c)[0][0], _bbox(c)[1][0]) < xb - 1e-3 and c.volume() > 1]
    if not inside:
        raise RuntimeError("mould: the box has no horn to plug")
    rear = _filled(body.slice(z_rear + 0.25))
    collar = _box(-xb, xb, -yb, yb, z_top, z_rear) - _slab(rear, z_top - 1, z_rear + 0.01)
    ears = [_seam_ear(sx, sy, yb, xb, z_top, z_front) for sx in (1, -1) for sy in (1, -1)]
    ears += [_seam_ear(sx, sy, xb, yb, z_top, z_front, swap=True) for sx in (1, -1) for sy in (1, -1)]
    walls = _union(outside + [collar] + ears)

    # Fill line: a groove round the inside at the rear face's height.
    g = b["groove"]
    walls = walls - _slab(rear.offset(g, m3d.JoinType.Miter), z_rear - 0.5, z_rear + 0.5)

    # Core and puck: the horn's inside (the biggest piece), cut where a
    # tweeter pocket meets the bore. Anything else open on the rear face (a
    # pegged tweeter's relief) joins the puck. The puck rides on the bridge
    # on a stem; with no puck the core gets the stem.
    inside.sort(key=lambda c: -c.volume())
    plug, extras = inside[0], inside[1:]
    drv = (design.get("print") or {}).get("driver") or {}
    tw = (design.get("print") or {}).get("tweeter") or {}
    dome = drv.get("kind") == "dome_tweeter"
    pegged = dome and tw.get("seat") == "pegs"
    z_cut = z_rear + float(tw.get("pocket_depth") or 0.0)
    if dome and not pegged and z_cut > z_rear + 0.1:
        # Just into the bore: a cut on the pocket ceiling itself leaves a skin.
        core, puck = plug.split_by_plane((0.0, 0.0, 1.0), z_cut + 0.05)
    else:
        core, puck = plug, None
    if extras:
        puck = _union(([puck] if puck is not None else []) + extras)
    stem = _slab(_filled(_union(inside).slice(z_rear + 0.25)), z_top - 0.01, z_rear + 0.01)

    # Bridge: a bar along y over the axis, resting on the wall tops with two
    # pins at each end in sockets (holes from the bed when the walls print).
    # At least as wide as the stem, so it prints bar down unsupported.
    fit, tb, pin, pd = b["fit"], b["bar_thickness"], b["pin"], b["pin_depth"]
    hw = max(b["bar_width"] / 2, float(max(-_bbox(stem)[0][0], _bbox(stem)[1][0])))
    rlo, rhi = _bbox(_slab(rear, 0, 1))
    bar = _box(-hw, hw, -yb, yb, z_top - tb, z_top)
    # Mid-wall at each end (a box with a flat bottom sits off the axis).
    pin_sites = [(sx * hw / 2, y) for sx in (1, -1) for y in ((float(rhi[1]) + yb) / 2, (float(rlo[1]) - yb) / 2)]
    bar_keys = [_rod("z", (x, y, z_top - 0.01), pd, pin) for x, y in pin_sites]
    notches = [_rod("z", (x, y, z_top - 1), pd + fit + 1, pin + 2 * fit) for x, y in pin_sites]
    bridge = _union([bar, *bar_keys] + ([puck, stem] if puck is not None else []))
    if puck is not None:
        bridge = bridge - core  # the stem bears on the core's top, not into it
    if puck is None:
        core = core + _slab(_filled(plug.slice(z_rear + 0.25)), z_top, z_rear + 0.01)

    # Holes that open on the rear face under the bridge (a pegged tweeter's
    # sockets) are cast in: pins hang from the bridge down into them. The
    # rest are drilled after casting.
    from .export import _hole_solid

    under = _union([_box(-hw, hw, -yb, yb, z_top - 1, z_top + 0.5), stem, bridge])
    pins, drill = [], []
    for h in pb["holes"]:
        sock = _hole_solid(h) ^ body
        if sock.is_empty():
            continue
        cx, cy = h["center"]
        col = _rod("z", (cx, cy, z_top - 0.01), float(_bbox(sock)[1][2]) - z_top + 0.01, h["diameter"])
        top = col ^ _box(-1e4, 1e4, -1e4, 1e4, z_top - 0.01, z_rear)
        clear = abs((col ^ body).volume() - sock.volume()) < 0.5
        held = abs((top ^ under).volume() - top.volume()) < 0.5
        (pins if clear and held else drill).append((h, col, sock))
    if pins:
        bridge = bridge + _union([col for _, col, _ in pins])
    cast = body - _union([sock for _, _, sock in pins]) if pins else body
    bridge = bridge - cast  # the stem's overlap onto the ring round the throat

    # Clamp bolts across both wall seams, and the rod down the axis.
    x_bolt, y_bolt = xb + ear / 2, yb + ear / 2
    zb0, zb1 = z_top + pocket / 2 + 2, z_front - pocket / 2 - 2
    nb = max(2, math.ceil((zb1 - zb0) / k["bolt_spacing"]) + 1) if zb1 > zb0 else 1
    bolt_z = _linspace(zb0, max(zb0, zb1), nb)
    length = flange + ear + 1
    cutters = []
    for s in (1, -1):
        for z in bolt_z:
            cutters.append(_rod("x", (-length, s * y_bolt, z), 2 * length, bolt))
            cutters.append(_rod("x", (flange, s * y_bolt, z), length, pocket))
            cutters.append(_rod("x", (-flange - length, s * y_bolt, z), length, pocket))
            cutters.append(_rod("y", (s * x_bolt, -length, z), 2 * length, bolt))
            cutters.append(_rod("y", (s * x_bolt, flange, z), length, pocket))
            cutters.append(_rod("y", (s * x_bolt, -flange - length, z), length, pocket))
    rod = _rod("z", (0.0, 0.0, z_top - tb - 1), z_front - z_top + tb + 2, bolt)
    # Flat ceilings (the step's back under the walls, the pocket ceiling under
    # the puck) get vents up through the walls or the bridge.
    vents = [v for v in _vents(body, z_rear, z_top - tb - 1, every=True) if (v ^ (walls + bridge)).volume() > 1]
    walls = walls - _union(cutters + notches + vents)
    if vents:
        bridge = bridge - _union(vents)
    z_key = (bolt_z[0] + bolt_z[1]) / 2 if nb >= 2 else (z_top + z_front) / 2
    sites = [(x_bolt, 0.0, z_key), (0.0, y_bolt, z_key), (-x_bolt, 0.0, z_key), (0.0, -y_bolt, z_key)]
    quads = _add_keys(_split_quads(walls), sites)
    core = core - rod
    if split == 4:
        key_sites = _core_key_sites(core, bolt / 2)
        cores = [(f"core-{i + 1}", _solid(m)) for i, m in enumerate(_add_keys(_split_quads(core), key_sites))]
    else:
        key_sites, cores = [], [("core", _solid(core))]
    parts = cores + [("bridge", _solid(bridge - rod))]
    parts += [(f"quad-{i + 1}", _solid(m)) for i, m in enumerate(quads)]
    return {
        "parts": parts,
        "envelope": _box(-xb, xb, -yb, yb, z_top, z_front),
        "seam_bolts": 4 * nb,
        "vents": len(vents),
        "rod_mm": z_front - z_top + tb,
        "puck": puck is not None,
        "core_keys": len(key_sites),
        "cast": cast,
        "holes_cast": len(pins),
        "holes_drill": [h for h, _, _ in drill],
    }


def _build_box_mould(design: dict, body, pb: dict, split: int = 2) -> dict:
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])
    frame = _box_mould(design, body, pb, split)
    parts, cast = frame["parts"], frame["cast"]
    release = _quad_release([p for p in parts if p[0] != "bridge"], cast)
    bridge = dict(parts)["bridge"]
    at1, at5 = _overlap(bridge, cast, (0.0, 0.0, -1.0), 1.0), _overlap(bridge, cast, (0.0, 0.0, -1.0), 5.0)
    release["bridge"] = {"undercut_cm3_per_mm": at1 / 1000, "overlap_5mm_cm3": at5 / 1000, "locked": bool(at5 > LOCKED_MM3), "pull": [0.0, 0.0, -1.0]}
    tpu_cm3 = sum(m.volume() for _, m in parts) / 1000
    cast_cm3 = cast.volume() / 1000
    report = dict(pb["report"])
    report.update({
        "mould": True,
        "split": "box",
        "seam": "xy",
        "parting": {"rolled_lip": False, "z_mm": z_front, "below_front_mm": 0.0},
        "parts": {},
        "pieces": {n: len(m.decompose()) for n, m in parts},
        "release": release,
        "concrete": {"volume_cm3": cast_cm3, "kg": cast_cm3 * CONCRETE_G_CM3 / 1000},
        "resin": {"volume_cm3": cast_cm3, "kg": cast_cm3 * RESIN_G_CM3 / 1000},
        "tpu": {"solid_cm3": tpu_cm3, "est_grams": tpu_cm3 * TPU_G_CM3 * TPU_FILL},
        "bolts": {
            "size": "M5",
            "seam": {"count": frame["seam_bolts"], "grip_mm": 2 * MOULD["flange"], "suggest": "M5 × 25 + 2 washers + nut"},
            "rod": {"count": 1, "length_mm": frame["rod_mm"], "suggest": f"M5 threaded rod, {frame['rod_mm'] + 30:.0f} mm + board thickness, 2 nuts + 2 washers"},
        },
        "box": {"lift_mm": BOX["lift"], "puck": frame["puck"], "core_split": 4 if split == 4 else 1, "board_mm": [float(hi[0] - lo[0]) + 2 * MOULD["wall"] + 2 * MOULD["ear"] + 40, float(hi[1] - lo[1]) + 2 * MOULD["wall"] + 2 * MOULD["ear"] + 40]},
        "holes_cast": frame["holes_cast"],
        "holes_drill": [
            {"kind": h.get("kind"), "center": h["center"], "diameter": h["diameter"], "from_z": h["z0"], "to_z": h["z1"]}
            for h in frame["holes_drill"]
        ],
        "pour": {**_pour_loads(cast, z_rear), "fill_height_mm": z_front - z_rear, "vents": frame["vents"], "vent_diameter_mm": MOULD["vent"]},
    })
    if split == 4:
        report["keys"] = {"core": frame["core_keys"], "radius_mm": MOULD["key"], "fit_mm": MOULD["key_fit"]}
    return {"parts": parts, "cast": cast, "envelope": frame["envelope"], "seam": "xy", "report": report, "extras": _cups(pb, report)}


def _design_pull(seam: str, v) -> list[float]:
    return list(v) if seam == "x" else [-v[1], v[0], v[2]]


def build_mould(design: dict, tier: str = "preview", seams=("x", "y"), split: int = 2) -> dict:
    """The mould parts in cast position (design coordinates), the cast, the
    mould envelope, the seam ("x" or "y" for halves, "xy" for quadrants) and a
    report. split=2: core and two halves; split=4: four core quarters and four
    shell quadrants. A box base takes the open-top path (_box_mould): its
    walls are always quadrants, and split=4 also quarters its core."""
    from .export import _hole_solid, build_body

    rolled = (design.get("faceplate") or {}).get("style") == "roundover"
    body, pb = build_body(design, tier)
    if ((design.get("print") or {}).get("base") or {}).get("kind") == "box":
        return _build_box_mould(design, body, pb, split)
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])
    z_part = _parting_z(body, rolled)

    # Cast-in holes: the part of each hole that opens on the faceplate front
    # becomes a pin on the core. Anything else is drilled after casting.
    pins, drill = [], []
    for h in pb["holes"]:
        comps = (_hole_solid(h) ^ body).decompose()
        front = [c for c in comps if _bbox(c)[1][2] >= z_front - 0.01]
        pins += front
        if not front or len(comps) > 1:
            drill.append(h)
    cast = body - _union(pins) if pins else body
    if split == 4:
        # Quadrants use both seams: no seam to choose.
        seam, frame = "xy", _quad_frame(body, cast, z_part)
        parts, envelope = frame["parts"], frame["envelope"]
        release = _quad_release(parts, cast)
    else:
        # Halves split on x = 0 or y = 0: a seam whose parts fit the bed first,
        # then whichever leaves less undercut. The ears stand out along the seam,
        # so on a wide mouth only the seam across the long axis may fit.
        bed = (design.get("print") or {}).get("bed") or [256, 256, 256]
        best = None
        for seam in seams:
            b, c = _turn(body, _TURN[seam]), _turn(cast, _TURN[seam])
            frame = _frame(b, c, z_part)
            release, score = {}, 0.0
            for name, m in frame["parts"]:
                at1, at5 = _overlap(m, c, _PULLS[name], 1.0), _overlap(m, c, _PULLS[name], 5.0)
                if name != "core":
                    score += at5
                release[name] = {
                    "undercut_cm3_per_mm": at1 / 1000,
                    "overlap_5mm_cm3": at5 / 1000,
                    "locked": bool(at5 > LOCKED_MM3),
                    "pull": _design_pull(seam, _PULLS[name]),
                }
            fits = all(_frame_fits_bed(name, m, bed) for name, m in frame["parts"])
            if best is None or (fits and not best["fits"]) or (fits == best["fits"] and score < best["score"] - 1):
                best = {"seam": seam, "frame": frame, "release": release, "score": score, "fits": fits}
        seam, frame, release = best["seam"], best["frame"], best["release"]
        parts = [(n, _turn(m, -_TURN[seam])) for n, m in frame["parts"]]
        envelope = _turn(frame["envelope"], -_TURN[seam])

    tpu_cm3 = sum(m.volume() for _, m in parts) / 1000
    cast_cm3 = cast.volume() / 1000
    flange, base = MOULD["flange"], MOULD["base"]
    base_bolts = {"count": 4, "grip_mm": flange + base / 2, "suggest": "M5 × 20 + washer + nut"}
    if split == 4:
        base_bolts.update(count=len(frame["base_sites"]), sites=frame["base_sites"])
    report = dict(pb["report"])
    report.update({
        "mould": True,
        "split": split,
        "seam": seam,
        "parting": {"rolled_lip": rolled, "z_mm": z_part, "below_front_mm": z_front - z_part},
        "parts": {},
        "pieces": {n: len(m.decompose()) for n, m in parts},
        "release": release,
        "concrete": {"volume_cm3": cast_cm3, "kg": cast_cm3 * CONCRETE_G_CM3 / 1000},
        "tpu": {"solid_cm3": tpu_cm3, "est_grams": tpu_cm3 * TPU_G_CM3 * TPU_FILL},
        "bolts": {
            "size": "M5",
            "seam": {"count": frame["seam_bolts"], "grip_mm": 2 * flange, "suggest": "M5 × 25 + 2 washers + nut"},
            "base": base_bolts,
        },
        "holes_cast": len(pb["holes"]) - len(drill),
        "holes_drill": [
            {"kind": h.get("kind"), "center": h["center"], "diameter": h["diameter"], "from_z": h["z0"], "to_z": h["z1"]}
            for h in drill
        ],
        "pour": {
            **_pour_loads(cast, z_rear),
            "fill_height_mm": z_front - z_rear,
            "vents": frame["vents"],
            "vent_diameter_mm": MOULD["vent"],
        },
    })
    if split == 4:
        report["keys"] = {"shell": 4, "core": 8, "radius_mm": MOULD["key"], "fit_mm": MOULD["key_fit"]}
    return {"parts": parts, "cast": cast, "envelope": envelope, "seam": seam, "report": report, "extras": _cups(pb, report)}


def _cups(pb: dict, report: dict) -> list:
    """Separate parts (the cradle stand) each get a cup of their own: (name, cup, cast)."""
    extras = []
    for part in pb.get("parts") or []:
        cup = _part_cup(part)
        extras.append((part["name"], cup["cup"], cup["cast"]))
        report.setdefault("extras", {})[part["name"]] = cup["report"]
    return extras


def _frame_fits_bed(name: str, m, bed) -> bool:
    """Whether a halves part, in the seam frame, fits the bed in its print pose
    (_print_pose): the core lies slab down, each half lies on its outer face."""
    lo, hi = _bbox(m)
    dx, dy, dz = (hi - lo).tolist()
    foot, height = ((dz, dy), dx) if name.startswith("half-") else ((dx, dy), dz)
    return all(a <= b for a, b in zip(sorted(foot), sorted(bed[:2]))) and height <= bed[2]


def _print_pose(name: str, m, seam: str):
    """Lay each part on the bed: halves parting-face up, core (and core
    quarters) slab down, quadrants rear face down as cast. A box mould's core
    lies on its mouth face and its bridge on its top, puck up."""
    if not name.startswith("quad-") and name != "bridge":
        m = _turn(m, _TURN.get(seam, 0.0))
        rot = {
            "half-R": [[0, 0, 1], [0, 1, 0], [-1, 0, 0]],  # x' = z, z' = -x
            "half-L": [[0, 0, -1], [0, 1, 0], [1, 0, 0]],  # x' = -z, z' = x
        }.get(name, [[1, 0, 0], [0, -1, 0], [0, 0, -1]])  # core: flip about x
        m = m.transform(np.c_[np.asarray(rot, float), np.zeros(3)])
    lo, hi = _bbox(m)
    return m.translate((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]))


def _pull_label(v) -> str:
    """A quadrant's pull: diagonal (+x +y), along +x, ..."""
    axes = [f"{'+' if c > 0 else '-'}{a}" for a, c in zip("xy", v) if abs(c) > 1e-9]
    return f"diagonal ({' '.join(axes)})" if len(axes) == 2 else f"along {axes[0]}"


def _box_readme(stem: str, rep: dict) -> str:
    locked = [n for n, r in rep["release"].items() if r["locked"]]
    drill = rep["holes_drill"]
    bolts, pour, box = rep["bolts"], rep["pour"], rep["box"]
    quartered = box.get("core_split") == 4
    if quartered:
        core = [
            f"  {stem}-mould-core-1..4.stl  mouth face down; the horn plug in four keyed quarters (core-N fills quad-N's corner)",
        ]
        core_note = [
            f"Core quarters: {rep['keys']['core']} key bumps and sockets on their seam faces (Ø{2 * rep['keys']['radius_mm']:g} mm,",
            f"{rep['keys']['fit_mm']:g} mm fit). Press the four together round the rod, keys engaged, and run tape round the mouth end",
            "before standing them on the board. Wipe Vaseline on the seam faces: the seams touch the horn surface and",
            "any liquid that creeps in leaves a fine fin there. Sand it off (and polish, for clear resin).",
            "",
        ]
    else:
        core = [f"  {stem}-mould-core.stl       mouth face down; plugs the horn and its bore"]
        core_note = []
    lines = [
        f"Open-top TPU mould for {stem} (box base{', core in quarters' if quartered else ''})",
        "",
        "The box is a straight-sided block, so this mould is just walls, a core and a bridge on a flat board.",
        "",
        "Parts (STLs are already in print orientation):",
        f"  {stem}-mould-quad-1..4.stl  wall quadrants, top (rear) end down; no supports needed",
        *core,
        f"  {stem}-mould-bridge.stl     bar down" + (", tweeter-pocket puck up" if box["puck"] else ""),
        "Quadrants are numbered counter-clockwise from +x +y, seen from the mouth. Each has a key bump on one seam face",
        "and a key socket on the other.",
        "",
        *core_note,
        f"Print: TPU 95A, about {rep['tpu']['est_grams']:.0f} g in total. Dry the spool (about 70 °C for 8 h) and print from a dry box.",
        "  0.4 mm nozzle: 0.16 mm layers for the core (it moulds the horn), 0.20 mm for the rest, 3 walls, 5 top / 4 bottom layers,",
        "  10-15% gyroid. No supports, no brim.",
        "",
        "Hardware:",
        f"  {bolts['seam']['count']} x {bolts['seam']['suggest']} (wall seams)",
        f"  1 x {bolts['rod']['suggest']} (down the axis: board, core, bridge)",
        f"  A flat board at least {box['board_mm'][0]:.0f} x {box['board_mm'][1]:.0f} mm with a Ø5.5 mm hole in the middle:",
        "  acrylic or glass-smooth melamine. The front of the cast takes its finish, so for clear resin use acrylic.",
        "",
        "Cast (mouth down on the board, rear face is the open top):",
        "  1. Coat the walls, core, bridge and board with mould release (for epoxy: a PVA or wax release; for concrete:",
        "     form oil). Wipe Vaseline on the seam faces.",
        f"  2. Bolt the four quadrants into a ring on the board. Stand the core{' (quarters taped together)' if quartered else ''} mouth-down inside it, run the rod up from",
        "     under the board through the core and the bridge, seat the bridge's pins in the sockets on the wall tops",
        "     and tighten: the bridge centres the core and holds walls and core down on the board.",
        "  3. Run a thin bead of silicone round the outside foot of the walls and the core's mouth edge; let it skin.",
        f"  4. Pour to the groove on the walls (the fill line), {pour['fill_height_mm']:.0f} mm deep:",
        f"     resin about {rep['resin']['kg']:.2f} kg ({rep['resin']['volume_cm3']:.0f} cm³), or concrete about {rep['concrete']['kg']:.2f} kg.",
        "     Pour slowly into one corner so the level rises under the step's back without trapping air.",
        "  5. Demould: undo the rod and lift the bridge off, unbolt the quadrants and pull each one away on its",
        "     diagonal, lift the cast off the board and draw the core out through the mouth.",
        "",
        "Clear resin: use a deep-pour casting epoxy rated for this thickness, or pour in layers inside its rated depth",
        "(each layer shows as a faint line). Degas it, keep the room warm and still, and let it cure fully",
        "before demoulding. A pressure pot gives bubble-free castings if the mould fits in it.",
        "",
        f"Air traps: {pour['ceiling_area_cm2']:.0f} cm² of mould face points within 45° of straight down (mostly the step's back).",
    ]
    if pour["vents"]:
        lines.append(
            f"{pour['vents']} × Ø{pour['vent_diameter_mm']:g} mm vents run up through the walls from the step's back: "
            "liquid showing in them means it is full. Snap the sprues off the cast."
        )
    lines.append(f"Uplift at full fill (concrete): {pour['uplift_N']:.1f} N; the rod and bridge carry it.")
    if rep.get("holes_cast"):
        lines.append(f"Holes cast in by pins on the bridge: {rep['holes_cast']}.")
    lines += [n for n in rep.get("notes") or [] if n.startswith("Pegged tweeter")]
    for n in locked:
        lines.append(f"Undercut: {n} does not come straight off ({rep['release'][n]['undercut_cm3_per_mm']:.2f} cm³ in the way per mm of pull).")
    if not locked:
        lines.append("Release check: every part comes straight off.")
    if drill:
        lines.append(f"Drill after casting ({len(drill)}):")
        for h in drill:
            lines.append(
                f"  {h['kind']} Ø{h['diameter']:.1f} at ({h['center'][0]:.1f}, {h['center'][1]:.1f}), z {h['from_z']:.1f}..{h['to_z']:.1f}"
            )
    for name, r in (rep.get("extras") or {}).items():
        lines += ["", *_cup_readme(stem, name, r)]
    return "\n".join(lines) + "\n"


def readme(stem: str, rep: dict) -> str:
    if rep.get("split") == "box":
        return _box_readme(stem, rep)
    locked = [n for n, r in rep["release"].items() if r["locked"]]
    drill = rep["holes_drill"]
    quads = rep.get("split") == 4
    if quads:
        parts = [
            f"  {stem}-mould-core-1..4.stl  slab down; each carries a quarter of the plug and its pins",
            f"  {stem}-mould-quad-1..4.stl  rear (open-top) face down, lips up; no supports needed",
            "Quarters are numbered counter-clockwise from +x +y, seen from the mouth; core-N sits under quad-N.",
            "Each part has a key bump on one seam face and a key socket on the other.",
        ]
        hardware = [
            f"  {rep['bolts']['seam']['count']} x {rep['bolts']['seam']['suggest']} (seam flanges, both seams)",
            f"  {rep['bolts']['base']['count']} x {rep['bolts']['base']['suggest']} (two per quadrant through its lip and its slab quarter; heads in the slab pockets, nuts in the wells under the lip)",
        ]
        assemble = [
            "  3. Lay the four core quarters slab-down on a level surface, keys engaged, and check the plug",
            "     quarters meet along their full height (tape across the plug's top face holds them). Stand quad-N",
            "     on core-N, bumps into sockets, bolt both seams, then bolt each lip to its slab quarter.",
        ]
        demould = [
            "  5. Cure 24-48 h, keeping it damp. Unbolt, take each quadrant off along its pull (below), lift the cast",
            "     off the core, then draw the core quarters out of the mouth one at a time.",
        ]
    else:
        parts = [
            f"  {stem}-mould-core.stl    slab down; the plug fills the flare and bore",
            f"  {stem}-mould-half-R.stl  outer face down, parting face up (has the key bumps)",
            f"  {stem}-mould-half-L.stl  outer face down, parting face up (has the key sockets)",
        ]
        hardware = [
            f"  {rep['bolts']['seam']['count']} x {rep['bolts']['seam']['suggest']} (seam flanges)",
            f"  {rep['bolts']['base']['count']} x {rep['bolts']['base']['suggest']} (bottom lips to the slab; heads in the slab pockets)",
        ]
        assemble = [
            "  3. Stand the core slab-down on a level surface. Press the halves together round it",
            "     (bumps into sockets), bolt the seam flanges, then bolt the lips to the slab.",
        ]
        demould = ["  5. Cure 24-48 h, keeping it damp. Unbolt, slide the halves off sideways, then lift the cast off the core."]
    lines = [
        f"TPU concrete mould for {stem}" + (" (quadrants)" if quads else ""),
        "",
        "Parts (STLs are already in print orientation):",
        *parts,
        "",
        f"Print: TPU 95A (85A demoulds easier but prints harder), about {rep['tpu']['est_grams']:.0f} g of TPU in total.",
        "  Dry the spool (about 70 °C for 8 h) and print from a dry box; an AMS lite cannot feed TPU.",
        "  0.4 mm nozzle: 0.20 mm layers (0.16 mm for the core: it moulds the flare), 3 walls, 5 top / 4 bottom layers.",
        "  0.6 mm nozzle, about half the time: 0.28 mm layers, 2 walls, 4 top / 3 bottom layers.",
        "  10-15% gyroid, 20-25% infill/wall overlap, monotonic top surfaces, seam aligned. No supports, no brim.",
        "  Keep about 1.2 mm of wall on the cavity faces: thinner walls weep cement water and pit the cast.",
        "",
        "Hardware:",
        *hardware,
        "",
        "Cast (mouth down, rear face is the open top):",
        "  1. Coat every cavity face with release (form oil, vegetable oil or Vaseline).",
        "  2. Wipe a thin film of Vaseline on the parting faces to seal them.",
        *assemble,
        f"  4. Pour {rep['concrete']['kg']:.2f} kg of fine concrete (pancake-batter consistency) to the brim,",
        f"     {rep['pour']['fill_height_mm']:.0f} mm deep. Tap/vibrate the mould to raise air, then screed the top flat:",
        "     it becomes the driver face.",
        *demould,
        "",
        f"Air traps: {rep['pour']['ceiling_area_cm2']:.0f} cm² of mould face points within 45° of straight down; vibrate well.",
    ]
    if rep["pour"]["vents"]:
        lines.append(
            f"{rep['pour']['vents']} × Ø{rep['pour']['vent_diameter_mm']:g} mm vents run up from the faceplate back's rim: "
            "concrete showing in them means the rim is full. Snap the sprues off the cast."
        )
    lines += [
        f"Uplift on the mould at full fill: {rep['pour']['uplift_N']:.1f} N; the base bolts carry it.",
    ]
    if quads:
        pulls = [f"{n} {_pull_label(r['pull'])}" for n, r in rep["release"].items() if n.startswith("quad-")]
        lines += [
            "Quadrants split on the x = 0 and y = 0 planes. Pulls: " + ", ".join(pulls) + ".",
            "The core seams cross the faceplate front and the flare: seal them with Vaseline and sand off any fin.",
        ]
    else:
        lines.append(f"Halves split on the {rep['seam']} = 0 plane.")
    if (rep.get("parting") or {}).get("rolled_lip"):
        lines += [
            f"Rolled lip: the {'quadrants' if quads else 'halves'} meet the core {rep['parting']['below_front_mm']:.0f} mm "
            "behind the lip's front, at its widest point;",
            "the core's slab moulds the front of the lip. Sand off the fin the seam leaves round the lip.",
        ]
    for n in locked:
        lines.append(
            f"Undercut: {n} does not slide straight off ({rep['release'][n]['undercut_cm3_per_mm']:.2f} cm³ in the way per mm of pull). "
            "Shallow undercuts flex out of TPU; a few cm³/mm or more (a dome pocket, a strong twist) will trap it."
        )
    if not locked:
        lines.append("Release check: every part slides straight off.")
    lines.append(f"Holes cast in: {rep['holes_cast']}.")
    if drill:
        lines.append(f"Drill after casting ({len(drill)}):")
        for h in drill:
            lines.append(
                f"  {h['kind']} Ø{h['diameter']:.1f} at ({h['center'][0]:.1f}, {h['center'][1]:.1f}), z {h['from_z']:.1f}..{h['to_z']:.1f}"
            )
    for name, r in (rep.get("extras") or {}).items():
        lines += ["", *_cup_readme(stem, name, r)]
    return "\n".join(lines) + "\n"


def _cup_readme(stem: str, name: str, r: dict) -> list[str]:
    label = "cradle stand" if name == "stand" else name
    lines = [
        f"{label.capitalize()} mould: one piece, cast upside down",
        f"  {stem}-mould-{name}.stl  flat bottom on the bed, cavity up; no supports needed",
        f"  About {r['tpu']['est_grams']:.0f} g of TPU, same settings as above. No bolts.",
        "  1. Coat the cavity and the pins with release; stand the cup on a level surface.",
        f"  2. Pour {r['concrete']['kg']:.2f} kg of fine concrete to the brim, {r['fill_height_mm']:.0f} mm deep at the deepest.",
        "     Tap/vibrate, then screed the top flat: it becomes the face that sits on the cabinet.",
        "  3. Cure 24-48 h, keeping it damp. Flex the walls out and lift the cast straight up.",
        f"  Screw holes cast in (TPU pins): {r['holes_cast']}.",
    ]
    if r["release"]["locked"]:
        lines.append(
            f"  Undercut: the cast does not lift straight out ({r['release']['undercut_cm3_per_mm']:.2f} cm³ in the way per mm); flex the cup off it."
        )
    if r["thin"]:
        lines.append(
            f"  Thin concrete: the thinnest section is {r['thinnest_mm']:.1f} mm (below {CONCRETE_MIN_MM:g} mm chips and cracks). "
            "Raise Foot thickness, Arm height or Base below plate."
        )
    lines += [f"  {n}" for n in r["notes"]]
    return lines


def export_mould(design: dict, tier: str = "preview", stem: str = "waveguide", split: int = 2) -> tuple[bytes, dict]:
    """The mould (halves or quadrants) as a zip of print-ready STLs plus a README, and the report."""
    from .export import stl_bytes
    from .split import part_report

    built = build_mould(design, tier, split=split)
    report, seam = built["report"], built["seam"]
    report["tier"] = tier
    bed = (design.get("print") or {}).get("bed") or report.get("bed") or [256, 256, 256]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, m in built["parts"]:
            posed = _print_pose(name, m, seam)
            zf.writestr(f"{stem}-mould-{name}.stl", stl_bytes(posed))
            report["parts"][name] = part_report(posed, bed)
        for name, cup, _ in built["extras"]:
            zf.writestr(f"{stem}-mould-{name}.stl", stl_bytes(cup))  # already in print position
            report["parts"][name] = part_report(cup, bed)
        zf.writestr(f"{stem}-mould-README.txt", readme(stem, report))
    return buf.getvalue(), report
