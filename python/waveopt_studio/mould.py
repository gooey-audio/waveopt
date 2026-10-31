"""TPU mould for casting the whole print body in concrete: a core and two
bolted halves, printed directly in TPU (no master, no silicone). Twin of
api/_lib/mould.ts; docs/tpu-mould.md walks through the cast.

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
TPU_FILL = 0.3  # 2-3 walls + 10-15% gyroid, roughly
CONCRETE_G_CM3 = 2.3
G = 9.81
LOCKED_MM3 = 50.0  # release overlap above this means the piece is stuck
CEILING_NUP = 0.7  # mould faces within ~45 degrees of facing straight down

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
    """Cylinder from `at` to `at` + length along x or z."""
    c = _m3d().Manifold.cylinder(length, d / 2, d / 2, MOULD["segments"])
    if axis == "x":
        c = c.rotate((0.0, 90.0, 0.0))
    return c.translate(tuple(at))


def _seam_ear(sx: float, sy: float, yb: float, xb: float, z0: float, z1: float):
    """Seam flange plus a 45 degree gusset back to the block, so it prints unsupported."""
    m3d = _m3d()
    ear, flange = MOULD["ear"], MOULD["flange"]
    reach = min(flange + ear, xb)
    pts = [(0, yb), (0, yb + ear), (flange, yb + ear), (reach, yb + ear - (reach - flange)), (reach, yb)]
    pts = [(sx * x, sy * y) for x, y in pts]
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


def _inside(polys, x: float, y: float) -> bool:
    hit = False
    for ring in polys:
        n = len(ring)
        for i in range(n):
            a, b = ring[i], ring[i - 1]
            if (a[1] > y) != (b[1] > y) and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                hit = not hit
    return hit


def _vents(body, z_rear: float) -> list:
    """Vents over the biggest flat ceiling (the faceplate back, cast mouth-down):
    air under it has nowhere to go, so drill straight up from its outer edge
    through the halves to the open top, every `vent_spacing` mm."""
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
    z_plate = float(zs[int(np.argmax(sums))])

    r = vent / 2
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
                v = _rod("z", (x, y, z_rear - 1), z_plate - z_rear + 1.01, vent)
                if (v ^ lowered).volume() < 0.5:
                    sites.append((x, y))
                    out.append(v)
            carry = ((carry - seg) % spacing + spacing) % spacing
    return out


def _frame(body, cast) -> dict:
    """The mould in a frame whose seam is x = 0: halves slide off along +-x,
    the core along +z. `cast` is the body less the cast-in pins."""
    k = MOULD
    wall, base, ear, flange, bolt, pocket = k["wall"], k["base"], k["ear"], k["flange"], k["bolt"], k["pocket"]
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])
    xb = max(-lo[0], hi[0]) + wall
    yb = max(-lo[1], hi[1]) + wall
    ye = yb + ear

    # Envelope: block, seam ears, bottom lips, slab. The halves are what the
    # block (no slab) leaves outside the body; the core is the rest, taken by
    # subtraction (a split at the faceplate plane leaves a zero-thickness skin
    # joining plug and halves, and touching solids do not fuse in a union).
    upper = [_box(-xb, xb, -yb, yb, z_rear, z_front)]
    upper += [_seam_ear(sx, sy, yb, xb, z_rear, z_front) for sx in (1, -1) for sy in (1, -1)]
    upper += [_box(-xb, xb, yb if sy > 0 else -ye, ye if sy > 0 else -yb, z_front - flange, z_front) for sy in (1, -1)]
    upper = _union(upper)
    envelope = upper + _box(-xb, xb, -ye, ye, z_front, z_front + base)

    exterior = [c for c in (upper - body).decompose() if max(-_bbox(c)[0][0], _bbox(c)[1][0]) >= xb - 1e-3]
    if not exterior:
        raise RuntimeError("mould: no material outside the body")
    shell = _union(exterior)
    core = (envelope - cast) - shell

    # Clamp bolts across the seam flanges, clear of the bottom lip; bolts down
    # through the lip and slab, midway between the gusset and the block end.
    y_bolt = yb + ear / 2
    z_top = z_rear + pocket / 2 + 2
    z_bot = z_front - flange - pocket / 2 - 2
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
            cutters.append(_rod("z", (sx * xz, sy * y_bolt, z_front - flange - 1), flange + base + 2, bolt))
            cutters.append(_rod("z", (sx * xz, sy * y_bolt, z_front + base / 2), base / 2 + 1, pocket))
    cutter = _union(cutters)
    vents = _vents(body, z_rear)

    # Registration: a bump on R that sits in a socket on L, mid-flange.
    z_key = (bolt_z[0] + bolt_z[1]) / 2 if nx >= 2 else (z_rear + z_front - flange) / 2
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


def _design_pull(seam: str, v) -> list[float]:
    return list(v) if seam == "x" else [-v[1], v[0], v[2]]


def build_mould(design: dict, tier: str = "preview", seams=("x", "y")) -> dict:
    """The three mould parts in cast position (design coordinates), the cast,
    the mould envelope, the chosen seam and a report."""
    from .export import _hole_solid, build_body
    from .geometry import GeometryError

    if (design.get("faceplate") or {}).get("style") == "roundover":
        # The mould parts on the flat faceplate front; a rolled lip has none.
        raise GeometryError("The TPU mould needs a flat faceplate front. Set Faceplate > Front to Flat flange.")
    body, pb = build_body(design, tier)
    lo, hi = _bbox(body)
    z_rear, z_front = float(lo[2]), float(hi[2])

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

    # Halves split on x = 0 or y = 0, whichever leaves less undercut.
    best = None
    for seam in seams:
        b, c = _turn(body, _TURN[seam]), _turn(cast, _TURN[seam])
        frame = _frame(b, c)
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
        if best is None or score < best["score"] - 1:
            best = {"seam": seam, "frame": frame, "release": release, "score": score}
    seam, frame = best["seam"], best["frame"]
    parts = [(n, _turn(m, -_TURN[seam])) for n, m in frame["parts"]]

    tpu_cm3 = sum(m.volume() for _, m in parts) / 1000
    cast_cm3 = cast.volume() / 1000
    flange, base = MOULD["flange"], MOULD["base"]
    report = dict(pb["report"])
    report.update({
        "mould": True,
        "seam": seam,
        "parts": {},
        "pieces": {n: len(m.decompose()) for n, m in parts},
        "release": best["release"],
        "concrete": {"volume_cm3": cast_cm3, "kg": cast_cm3 * CONCRETE_G_CM3 / 1000},
        "tpu": {"solid_cm3": tpu_cm3, "est_grams": tpu_cm3 * TPU_G_CM3 * TPU_FILL},
        "bolts": {
            "size": "M5",
            "seam": {"count": frame["seam_bolts"], "grip_mm": 2 * flange, "suggest": "M5 × 25 + 2 washers + nut"},
            "base": {"count": 4, "grip_mm": flange + base / 2, "suggest": "M5 × 20 + washer + nut"},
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
    envelope = _turn(frame["envelope"], -_TURN[seam])
    return {"parts": parts, "cast": cast, "envelope": envelope, "seam": seam, "report": report}


def _print_pose(name: str, m, seam: str):
    """Lay each part on the bed: halves parting-face up, core slab down."""
    m = _turn(m, _TURN[seam])
    rot = {
        "half-R": [[0, 0, 1], [0, 1, 0], [-1, 0, 0]],  # x' = z, z' = -x
        "half-L": [[0, 0, -1], [0, 1, 0], [1, 0, 0]],  # x' = -z, z' = x
        "core": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],  # flip about x
    }[name]
    m = m.transform(np.c_[np.asarray(rot, float), np.zeros(3)])
    lo, hi = _bbox(m)
    return m.translate((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]))


def readme(stem: str, rep: dict) -> str:
    locked = [n for n, r in rep["release"].items() if r["locked"]]
    drill = rep["holes_drill"]
    lines = [
        f"TPU concrete mould for {stem}",
        "",
        "Parts (STLs are already in print orientation):",
        f"  {stem}-mould-core.stl    slab down; the plug fills the flare and bore",
        f"  {stem}-mould-half-R.stl  outer face down, parting face up (has the key bumps)",
        f"  {stem}-mould-half-L.stl  outer face down, parting face up (has the key sockets)",
        "",
        "Print: TPU 95A (85A demoulds easier but prints harder), 2-3 walls, 10-15% gyroid,",
        f"about {rep['tpu']['est_grams']:.0f} g of TPU in total.",
        "",
        "Hardware:",
        f"  {rep['bolts']['seam']['count']} x {rep['bolts']['seam']['suggest']} (seam flanges)",
        f"  {rep['bolts']['base']['count']} x {rep['bolts']['base']['suggest']} (bottom lips to the slab; heads in the slab pockets)",
        "",
        "Cast (mouth down, rear face is the open top):",
        "  1. Coat every cavity face with release (form oil, vegetable oil or Vaseline).",
        "  2. Wipe a thin film of Vaseline on the parting faces to seal them.",
        "  3. Stand the core slab-down on a level surface. Press the halves together round it",
        "     (bumps into sockets), bolt the seam flanges, then bolt the lips to the slab.",
        f"  4. Pour {rep['concrete']['kg']:.2f} kg of fine concrete (pancake-batter consistency) to the brim,",
        f"     {rep['pour']['fill_height_mm']:.0f} mm deep. Tap/vibrate the mould to raise air, then screed the top flat:",
        "     it becomes the driver face.",
        "  5. Cure 24-48 h, keeping it damp. Unbolt, slide the halves off sideways, then lift the cast off the core.",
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
        f"Halves split on the {rep['seam']} = 0 plane.",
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
    return "\n".join(lines) + "\n"


def export_mould(design: dict, tier: str = "preview", stem: str = "waveguide") -> tuple[bytes, dict]:
    """The mould as a zip of print-ready STLs plus a README, and the report."""
    from .export import stl_bytes
    from .split import part_report

    built = build_mould(design, tier)
    report, seam = built["report"], built["seam"]
    bed = (design.get("print") or {}).get("bed") or report.get("bed") or [256, 256, 256]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, m in built["parts"]:
            posed = _print_pose(name, m, seam)
            zf.writestr(f"{stem}-mould-{name}.stl", stl_bytes(posed))
            report["parts"][name] = part_report(posed, bed)
        zf.writestr(f"{stem}-mould-README.txt", readme(stem, report))
    return buf.getvalue(), report
