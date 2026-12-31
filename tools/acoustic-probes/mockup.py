#!/usr/bin/env python3
"""A 3D mockup of a mid-entry build: the printed horn with its ports, the mounting pads, the
midrange drivers, their rear cups and the compression driver.

Millimetres; the throat plane is z = 0 and the mouth is toward +z, x is horizontal, y is up.

    python3 tools/acoustic-probes/mockup.py --preset A-fsn041
    python3 tools/acoustic-probes/mockup.py --preset all
    python3 tools/acoustic-probes/mockup.py --name mine --angle 0 --port-x 48 --port-len 10 --port-wid 10 \
        --port-area 2.0 --duct 14 --gap 3 --driver "LaVoce FSN041.00" --cup-l 0.5 --bore 18

Writes into runs/probes/mid/mockup/ (or --out):
    assembly-<name>.obj     one group per part, world coordinates
    parts-<name>.json       the same meshes with each part's role and exploded-view offset
    viewer-<name>.html      self-contained WebGL viewer (drag, zoom, exploded, cutaway, x-ray)
    shot-<view>-<name>.html the viewer fixed on one view, for screenshots
    clearance-<name>.json   3D clearances between the parts

What is exact and what is not:
  * the horn is the printable solid from `horn-cli wg print` (the studio's own print mesh);
  * each pad is placed by `study_design.packaging` (one principal plane), then lifted until the duct
    has the asked length; the pad is a round plate with a boss down to the horn's shell;
  * drivers are bodies of revolution from the data-sheet frame and depth (basket 0.8 x frame,
    magnet 0.6 x frame, as `packaging` assumes); square frames are drawn round; the cone is flat,
    as in the acoustic model (a real cone needs a shaped filler to leave the thin chamber);
  * a rear cup is a tapered can sized for the asked net volume behind the cone.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import study_design as sd  # noqa: E402

OUT = ROOT / "runs" / "probes" / "mid" / "mockup"
HORN_CLI = ROOT / "target" / "release" / "horn-cli"
TAG_INNER = 1  # the acoustic surface of the print mesh; 4 = faceplate front, 5 = outer body

PRESETS = {
    "A-fsn041": dict(angle=0.0, port_x=48.0, port_len=10.0, port_wid=10.0, port_area=2.0, duct=14.0, gap=3.0, driver="LaVoce FSN041.00", cup_l=0.5,
                     title="Two LaVoce FSN041.00 on the side walls", area_row=("runs/probes/mid/final/alt.jsonl", "A-thin")),
    "A-4ndf34": dict(angle=0.0, port_x=48.0, port_len=10.0, port_wid=10.0, port_area=2.0, duct=14.0, gap=3.0, driver="B&C Speakers 4NDF34", cup_l=0.5,
                     title="Two B&C 4NDF34 on the side walls", area_row=("runs/probes/mid/final/alt.jsonl", "A-thin")),
    "R1-3fe22": dict(angle=90.0, port_x=58.0, port_len=12.0, port_wid=12.0, port_area=1.32, duct=14.0, gap=3.0, driver="FaitalPRO 3FE22", cup_l=0.3,
                     title="Two FaitalPRO 3FE22 on the top and bottom walls"),
}
DEFAULTS = dict(points="web/public/findings/wgs3/fs-points.json", design_id="fs-EL-La039", drivers=2, bore=None, cd_diam=120.0, cd_len=62.0, cd_inner=8.0,
                plate=6.0, cup_wall=3.0, flange=3.0, cup_style="fitted", title="")


# --------------------------------------------------------------------------- small vector kit
def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


class Frame:
    """A pad's own axes: u along the pad toward the mouth, v across, w outward from the horn."""

    def __init__(self, o, u, v, w):
        self.o, self.u, self.v, self.w = o, u, v, w

    def world(self, p):
        return (self.o[0] + p[0] * self.u[0] + p[1] * self.v[0] + p[2] * self.w[0],
                self.o[1] + p[0] * self.u[1] + p[1] * self.v[1] + p[2] * self.w[1],
                self.o[2] + p[0] * self.u[2] + p[1] * self.v[2] + p[2] * self.w[2])

    def local(self, p):
        d = sub(p, self.o)
        return (dot(d, self.u), dot(d, self.v), dot(d, self.w))

    def plane(self, n, d):
        """A half-space n.p <= d given in pad coordinates, in world coordinates."""
        nw = (n[0] * self.u[0] + n[1] * self.v[0] + n[2] * self.w[0], n[0] * self.u[1] + n[1] * self.v[1] + n[2] * self.w[1], n[0] * self.u[2] + n[1] * self.v[2] + n[2] * self.w[2])
        return nw, d + dot(nw, self.o)


WORLD = Frame((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


class Mesh:
    def __init__(self, verts=None, tris=None):
        self.v = verts or []
        self.t = tris or []

    def moved(self, frame):
        return Mesh([frame.world(p) for p in self.v], list(self.t))

    def extend(self, other):
        n = len(self.v)
        self.v += other.v
        self.t += [(a + n, b + n, c + n) for a, b, c in other.t]
        return self


def weld(tri_points, digits=3):
    """Triangles given as point triples -> indexed mesh, dropping slivers."""
    index, verts, tris = {}, [], []
    for tri in tri_points:
        ids = []
        for p in tri:
            key = (round(p[0], digits), round(p[1], digits), round(p[2], digits))
            i = index.get(key)
            if i is None:
                i = index[key] = len(verts)
                verts.append(p)
            ids.append(i)
        if ids[0] != ids[1] and ids[1] != ids[2] and ids[0] != ids[2]:
            tris.append(tuple(ids))
    return Mesh(verts, tris)


def revolve(profile, segs=48, closed=False):
    """Revolve (r, w) points about the w axis. Run the profile counter-clockwise round the solid's
    section (r to the right, w up) for outward normals."""
    m = Mesh()
    n = len(profile)
    for r, w in profile:
        for s in range(segs):
            th = 2 * math.pi * s / segs
            m.v.append((r * math.cos(th), r * math.sin(th), w))
    last = n if closed else n - 1
    for k in range(last):
        k2 = (k + 1) % n
        (r0, _), (r1, _) = profile[k], profile[k2]
        if r0 < 1e-9 and r1 < 1e-9:
            continue
        for s in range(segs):
            s2 = (s + 1) % segs
            a, b, c, d = k * segs + s, k * segs + s2, k2 * segs + s, k2 * segs + s2
            if r0 > 1e-9:
                m.t.append((a, b, c))
            if r1 > 1e-9:
                m.t.append((b, d, c))
    return m


# --------------------------------------------------------------------------- clipping
def split(poly, n, d, eps=1e-7):
    """A convex polygon cut by the plane n.p = d: (the part with n.p <= d, the part beyond)."""
    dist = [dot(n, p) - d for p in poly]
    if max(dist) <= eps:
        return poly, None
    if min(dist) >= -eps:
        return None, poly
    inside, outside = [], []
    m = len(poly)
    for i in range(m):
        a, b, da, db = poly[i], poly[(i + 1) % m], dist[i], dist[(i + 1) % m]
        if da <= eps:
            inside.append(a)
        if da >= -eps:
            outside.append(a)
        if (da < -eps and db > eps) or (da > eps and db < -eps):
            t = da / (da - db)
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
            inside.append(p)
            outside.append(p)
    return (inside if len(inside) >= 3 else None), (outside if len(outside) >= 3 else None)


def fan(poly):
    return [(poly[0], poly[i], poly[i + 1]) for i in range(1, len(poly) - 1)]


def keep_inside(tris, planes):
    """Triangles (point triples with a tag) clipped to the convex region of all half-spaces."""
    out = []
    for tri, tag in tris:
        poly = list(tri)
        for n, d in planes:
            poly, _ = split(poly, n, d)
            if poly is None:
                break
        if poly:
            out += [(t, tag) for t in fan(poly)]
    return out


def subtract(tris, planes, corners):
    """Triangles with the convex region of `planes` removed. `corners` bound the region."""
    lo = [min(c[k] for c in corners) for k in range(3)]
    hi = [max(c[k] for c in corners) for k in range(3)]
    out = []
    for tri, tag in tris:
        if any(max(p[k] for p in tri) < lo[k] or min(p[k] for p in tri) > hi[k] for k in range(3)):
            out.append((tri, tag))
            continue
        poly = list(tri)
        pieces = []
        for n, d in planes:
            inside, outside = split(poly, n, d)
            if outside:
                pieces.append(outside)
            poly = inside
            if poly is None:
                break
        if poly is None and len(pieces) == 1 and len(pieces[0]) == 3:
            out.append((tri, tag))
            continue
        for piece in pieces:
            out += [(t, tag) for t in fan(piece)]
    return out


def prism(frame, u0, u1, v0, v1, w0, w1):
    """An axis-aligned box in pad coordinates as world half-spaces plus its corners."""
    planes = [frame.plane((1, 0, 0), u1), frame.plane((-1, 0, 0), -u0), frame.plane((0, 1, 0), v1), frame.plane((0, -1, 0), -v0), frame.plane((0, 0, 1), w1), frame.plane((0, 0, -1), -w0)]
    corners = [frame.world((u, v, w)) for u in (u0, u1) for v in (v0, v1) for w in (w0, w1)]
    return planes, corners


def column(frame, radius, w0, w1, sides=32):
    """A round column on the pad axis, as a many-sided prism."""
    planes = [frame.plane((0, 0, 1), w1), frame.plane((0, 0, -1), -w0)]
    apothem = radius * math.cos(math.pi / sides)
    for s in range(sides):
        th = 2 * math.pi * (s + 0.5) / sides
        planes.append(frame.plane((math.cos(th), math.sin(th), 0), apothem))
    corners = [frame.world((radius * cu, radius * cv, w)) for cu in (-1, 1) for cv in (-1, 1) for w in (w0, w1)]
    return planes, corners


# --------------------------------------------------------------------------- the horn
def horn_print(points, design_id, bore):
    """The design and the studio's printable solid for it (vertices, triangles, tags)."""
    designs = json.load(open(ROOT / points if not Path(points).is_absolute() else points))
    design = json.loads(json.dumps(next(p["design"] for p in designs if p["id"] == design_id)))
    if bore is not None:
        design["print"]["rear_thickness"] = bore
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(design, fh)
    try:
        run = subprocess.run([str(HORN_CLI), "wg", "print", fh.name], capture_output=True, text=True, check=True)
    finally:
        Path(fh.name).unlink(missing_ok=True)
    return design, json.loads(run.stdout)


def wall_profile(tris, angle_deg):
    """Inner wall (z, r) in the axial plane at `angle_deg` from horizontal, from the print mesh."""
    phi = math.radians(angle_deg)
    er, et = (math.cos(phi), math.sin(phi), 0.0), (-math.sin(phi), math.cos(phi), 0.0)
    pts = {}
    for tri, tag in tris:
        if tag != TAG_INNER:
            continue
        for i in range(3):
            a, b = tri[i], tri[(i + 1) % 3]
            da, db = dot(a, et), dot(b, et)
            if abs(da) < 1e-9:
                p = a
            elif da * db < 0:
                t = da / (da - db)
                p = add(a, mul(sub(b, a), t))
            else:
                continue
            r = dot(p, er)
            if r > 1e-6:
                pts[round(p[2], 2)] = r
    prof = sorted(pts.items())
    return [(z, r) for z, r in prof if z >= -1e-6]


def at(profile, z):
    return sd.wall_at(profile, z)


class Field:
    """The horn's surfaces seen along a pad's normal: which triangles lie over a point (u, v) and at what height."""

    def __init__(self, tris, frame, radius, cell=6.0):
        self.cell, self.buckets, self.tris = cell, {}, []
        for tri, tag in tris:
            loc = [frame.local(p) for p in tri]
            us, vs = [p[0] for p in loc], [p[1] for p in loc]
            if max(us) < -radius or min(us) > radius or max(vs) < -radius or min(vs) > radius:
                continue
            k = len(self.tris)
            self.tris.append((loc, tag))
            for i in range(int(math.floor(min(us) / cell)), int(math.floor(max(us) / cell)) + 1):
                for j in range(int(math.floor(min(vs) / cell)), int(math.floor(max(vs) / cell)) + 1):
                    self.buckets.setdefault((i, j), []).append(k)

    def hits(self, u, v):
        out = []
        for k in self.buckets.get((int(math.floor(u / self.cell)), int(math.floor(v / self.cell))), ()):
            (a, b, c), tag = self.tris[k]
            den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(den) < 1e-9:
                continue
            l1 = ((b[1] - c[1]) * (u - c[0]) + (c[0] - b[0]) * (v - c[1])) / den
            l2 = ((c[1] - a[1]) * (u - c[0]) + (a[0] - c[0]) * (v - c[1])) / den
            l3 = 1 - l1 - l2
            if l1 < -1e-9 or l2 < -1e-9 or l3 < -1e-9:
                continue
            out.append((l1 * a[2] + l2 * b[2] + l3 * c[2], tag))
        return out

    def inside(self, u, v, w):
        """Is the point inside the horn's solid? (crossings above it, along the pad normal)"""
        ws = sorted(h for h, _ in self.hits(u, v) if h > w)
        # coincident sheets (shared edges) count once
        n, last = 0, None
        for h in ws:
            if last is None or h - last > 1e-6:
                n += 1
            last = h
        return n % 2 == 1

    def below(self, u, v, w=0.0, tag=None, reach=1e9):
        hs = [h for h, g in self.hits(u, v) if h <= w + 1e-6 and h >= w - reach and (tag is None or g == tag)]
        return max(hs) if hs else None


# --------------------------------------------------------------------------- placing the parts
def place_pad(profile, drv, port_x, duct, bore, z_front):
    """Pad position in the axial plane from `packaging`, with the duct as long as asked."""
    best = None
    t = 4.0
    while t <= duct + 1e-6:
        pk = sd.packaging(profile, drv["frame_mm"], drv["depth_mm"], drv["sd_cm2"], port_x, t_min=t, cd_face=-bore, z_front=z_front, duct_max=duct + 0.25)
        if pk and (best is None or abs(pk["duct_mm"] - duct) < abs(best["duct_mm"] - duct)):
            best = dict(pk, t_min=t)
        t += 0.5
    if best is None:
        raise SystemExit(f"packaging finds no place for a {drv['frame_mm']:.0f} mm frame with the port {port_x} mm from the throat")
    return best


def cup_shape(drv, gap, flange, target_l, style="fitted"):
    """Inner outline (r, w) of a rear cup holding `target_l` litres behind the cone, net of the driver.

    "fitted": a collar round the frame, a taper that follows the basket, then a neck over the magnet as
    long as the volume needs: it keeps clear of whatever sits behind the driver.
    "can": a straight can over the frame, tapered at the top if that still holds the volume.
    Returns (outline, net litres)."""
    f, d = drv["frame_mm"], drv["depth_mm"]
    r_base, r_mag = f / 2 + 1.0, 0.3 * f
    basket_h = 0.55 * d
    r1, r2 = 0.4 * f, 0.3 * f
    v_basket = math.pi * basket_h / 3 * (r1 * r1 + r1 * r2 + r2 * r2)
    v_driver = math.pi * (f / 2) ** 2 * flange + 0.35 * v_basket + math.pi * r_mag**2 * (d - basket_h - flange)

    def net(outline):
        v = 0.0
        for (ra, wa), (rb, wb) in zip(outline, outline[1:]):
            lo, hi = max(wa, gap), max(wb, gap)
            if hi > lo:
                ta, tb = ra + (rb - ra) * (lo - wa) / (wb - wa), rb
                v += math.pi * (hi - lo) / 3 * (ta * ta + ta * tb + tb * tb)
        return (v - v_driver) * 1e-6

    h_min = gap + d + 6.0
    if style == "can":
        def outline(r_top, h):
            return [(r_base, 0.0), (r_top, h)]
        if net(outline(r_base, h_min)) < target_l:
            h = h_min
            while net(outline(r_base, h)) < target_l:
                h += 0.5
            return outline(r_base, h), net(outline(r_base, h))
        lo, hi = r_mag + 4.0, r_base
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if net(outline(mid, h_min)) < target_l else (lo, mid)
        return outline(hi, h_min), net(outline(hi, h_min))
    r_neck = r_mag + 6.0
    w1, w2 = gap + flange + 2.0, gap + basket_h + 4.0

    def outline(h):
        return [(r_base, 0.0), (r_base, w1), (r_neck, w2), (r_neck, h)]
    h = h_min
    while net(outline(h)) < target_l and h < h_min + 400:
        h += 0.5
    return outline(h), net(outline(h))


def build(cfg):
    cfg = {**DEFAULTS, **cfg}
    drivers = {d["name"]: d for d in json.load(open(HERE / "drivers.json"))["drivers"]}
    drv = drivers[cfg["driver"]]
    design, printed = horn_print(cfg["points"], cfg["design_id"], cfg["bore"])
    bore = design["print"]["rear_thickness"]
    depth = design["depth"]
    face_t = design["faceplate"]["thickness"]
    pm = printed["mesh"]
    full = [((tuple(pm["vertices"][a]), tuple(pm["vertices"][b]), tuple(pm["vertices"][c])), g) for (a, b, c), g in zip(pm["triangles"], pm["tags"])]

    if cfg.get("area_row"):
        path, rid = cfg["area_row"]
        try:
            for line in open(ROOT / path):
                row = json.loads(line)
                if row.get("id") == rid:
                    cfg["port_area"] = row["port_area_m2"] / row["n_ports"] * 1e4
        except OSError:
            pass
    plen, pwid = cfg["port_len"], cfg["port_wid"]
    if cfg.get("port_area"):
        k = math.sqrt(cfg["port_area"] / (plen * pwid * 1e-2))
        plen, pwid = plen * k, pwid * k

    # ---- pad frames
    profile = wall_profile(full, cfg["angle"])
    pk = place_pad(profile, drv, cfg["port_x"], cfg["duct"], bore, depth - face_t - 2.6)
    al = math.radians(pk["alpha_deg"])
    lift = cfg["duct"] - pk["duct_mm"]
    n = cfg["drivers"]
    if n == 2:
        phis = [cfg["angle"], cfg["angle"] + 180.0]
    elif n == 4:
        phis = [cfg["angle"], 180.0 - cfg["angle"], 180.0 + cfg["angle"], -cfg["angle"]]
    else:
        raise SystemExit("drivers must be 2 or 4")
    frames, port_pts = [], []
    for phi_deg in phis:
        phi = math.radians(phi_deg)
        er = (math.cos(phi), math.sin(phi), 0.0)
        u = (er[0] * math.sin(al), er[1] * math.sin(al), math.cos(al))
        w = (er[0] * math.cos(al), er[1] * math.cos(al), -math.sin(al))
        v = cross(w, u)
        o = add(add(mul(er, pk["rc"]), (0.0, 0.0, pk["zc"])), mul(w, lift))
        frames.append(Frame(o, u, v, w))
        port_pts.append(add(mul(er, at(profile, cfg["port_x"])), (0.0, 0.0, cfg["port_x"])))
    f0 = frames[0]
    port_local = f0.local(port_pts[0])
    u0 = port_local[0]

    gap, flange = cfg["gap"], cfg["flange"]
    F, D = drv["frame_mm"], drv["depth_mm"]
    a_cone = math.sqrt(drv["sd_cm2"] * 100 / math.pi)
    cup_in, cup_net = cup_shape(drv, gap, flange, cfg["cup_l"], cfg["cup_style"])
    r_base, h_cup = cup_in[0][0], cup_in[-1][1]
    r_pad = r_base + cfg["cup_wall"] + 2.0

    # ---- the horn: one quadrant, pads relieved and ducts cut
    field = Field(full, f0, r_pad + 14.0)
    quad = keep_inside(full, [((-1.0, 0.0, 0.0), 0.0), ((0.0, -1.0, 0.0), 0.0)])
    # Where the driver and its cup would sit inside the print (the rear plate's corner, mostly), a pocket is cut:
    # a round column on the pad, as high as the highest such point.
    tw = cfg["cup_wall"]
    pocket_h = 0.0
    for q in ringpts(driver_stations(F, D, gap, flange) + cup_stations(cup_in, tw)):
        if q[2] > pocket_h and field.inside(q[0], q[1], q[2]):
            pocket_h = q[2]
    relief = pocket_h
    pocket_h = pocket_h + 1.5 if pocket_h > 0 else 0.0
    duct_cut = []
    for fr in frames:
        if relief > 0:
            quad = subtract(quad, *column(fr, r_pad - 0.5, -0.01, pocket_h))
        cut = prism(fr, u0 - plen / 2, u0 + plen / 2, -pwid / 2, pwid / 2, -(cfg["duct"] + 9.0), 1.0)
        duct_cut.append(cut)
        quad = subtract(quad, *cut)
    horn_inner = weld([t for t, g in quad if g == TAG_INNER])
    horn_body = weld([t for t, g in quad if g != TAG_INNER])

    # ---- one pad, duct and port rim in pad coordinates
    # The pad is a round plate under the driver and the cup, on a boss round the port that runs down into the horn's shell.
    def disc(cu, cv, radius, top_fn, bot_fn, rings, segs):
        top, bot = [(cu, cv, top_fn(cu, cv))], [(cu, cv, bot_fn(cu, cv))]
        for j in range(1, rings + 1):
            r = radius * j / rings
            for s_ in range(segs):
                th = 2 * math.pi * s_ / segs
                uu, vv = cu + r * math.cos(th), cv + r * math.sin(th)
                top.append((uu, vv, top_fn(uu, vv)))
                bot.append((uu, vv, bot_fn(uu, vv)))

        def rid(j, s_):
            return 1 + (j - 1) * segs + s_ % segs
        tris = []
        for s_ in range(segs):
            tris.append(((top[0], top[rid(1, s_)], top[rid(1, s_ + 1)]), 0))
            tris.append(((bot[0], bot[rid(1, s_ + 1)], bot[rid(1, s_)]), 0))
            for j in range(1, rings):
                a, b, c, d = rid(j, s_), rid(j, s_ + 1), rid(j + 1, s_), rid(j + 1, s_ + 1)
                tris += [((top[a], top[c], top[d]), 0), ((top[a], top[d], top[b]), 0), ((bot[a], bot[d], bot[c]), 0), ((bot[a], bot[b], bot[d]), 0)]
            a, b = rid(rings, s_), rid(rings, s_ + 1)
            tris += [((bot[a], bot[b], top[a]), 0), ((bot[b], top[b], top[a]), 0)]
        return tris

    plate = cfg["plate"]

    def air_top(uu, vv):
        """Height of the horn's air under a pad point (its inner wall), or None."""
        return field.below(uu, vv, 0.5, tag=TAG_INNER, reach=60.0)

    def plate_floor(uu, vv):
        h = air_top(uu, vv)  # the plate never reaches into the horn's air
        return -plate if h is None else max(-plate, min(-0.3, h + 1.5))

    def boss_floor(uu, vv):
        top_ = plate_floor(uu, vv) - 0.5
        if field.inside(uu, vv, -plate):
            return top_
        h = field.below(uu, vv, -plate, reach=45.0)
        low = min(top_, h - 3.0) if h is not None else top_
        ha = air_top(uu, vv)
        return low if ha is None else max(low, min(top_, ha + 1.5))

    wall_left = min((-(h) for h in (air_top((r_pad * j / 12) * math.cos(2 * math.pi * k / 48), (r_pad * j / 12) * math.sin(2 * math.pi * k / 48)) for j in range(13) for k in range(48)) if h is not None), default=None)

    r_boss = 0.5 * math.hypot(plen, pwid) + 10.0
    pad_tris = disc(0.0, 0.0, r_pad, lambda *_: 0.0, plate_floor, 8, 64) + disc(u0, 0.0, r_boss, lambda uu, vv: plate_floor(uu, vv) + 0.3, boss_floor, 5, 32)
    local_cut = prism(WORLD, u0 - plen / 2, u0 + plen / 2, -pwid / 2, pwid / 2, -(cfg["duct"] + 9.0), 1.0)
    pad = weld([t for t, _ in subtract(pad_tris, *local_cut)])

    per_side = 6
    perim = []
    for k in range(per_side):
        perim.append((u0 - plen / 2 + plen * k / per_side, -pwid / 2))
    for k in range(per_side):
        perim.append((u0 + plen / 2, -pwid / 2 + pwid * k / per_side))
    for k in range(per_side):
        perim.append((u0 + plen / 2 - plen * k / per_side, pwid / 2))
    for k in range(per_side):
        perim.append((u0 - plen / 2, pwid / 2 - pwid * k / per_side))

    def wall_w(uu, vv):
        h = field.below(uu, vv, 0.0, tag=TAG_INNER, reach=cfg["duct"] + 25.0)
        return h if h is not None else port_local[2]

    duct_pts, rim_pts = [], []
    m = len(perim)
    for i in range(m):
        (ua, va), (ub, vb) = perim[i], perim[(i + 1) % m]
        a0, b0 = (ua, va, wall_w(ua, va)), (ub, vb, wall_w(ub, vb))
        a1, b1 = (ua, va, 0.0), (ub, vb, 0.0)
        duct_pts += [(a0, a1, b0), (b0, a1, b1)]  # normals into the channel
        grow = 1.8
        ca, cb = (ua - u0, va), (ub - u0, vb)
        oa = (u0 + ca[0] * (1 + 2 * grow / plen), ca[1] * (1 + 2 * grow / pwid))
        ob = (u0 + cb[0] * (1 + 2 * grow / plen), cb[1] * (1 + 2 * grow / pwid))
        ia, ib = (ua, va, a0[2] - 0.3), (ub, vb, b0[2] - 0.3)
        xa, xb = (oa[0], oa[1], wall_w(*oa) - 0.3), (ob[0], ob[1], wall_w(*ob) - 0.3)
        rim_pts += [(ia, ib, xa), (ib, xb, xa)]
    duct = weld(duct_pts)
    rim = weld(rim_pts)

    ring = revolve([(a_cone, 0.0), (F / 2, 0.0), (F / 2, gap), (a_cone, gap)], closed=True)
    body = revolve([(a_cone, gap), (F / 2, gap), (F / 2, gap + flange), (0.4 * F, gap + flange), (0.3 * F, gap + 0.55 * D), (0.3 * F, gap + D), (0.0, gap + D)])
    cone = revolve([(0.0, gap), (a_cone, gap)])
    cup_out = [(r + tw, w) for r, w in cup_in[:-1]] + [(cup_in[-1][0] + tw, h_cup + tw)]
    cup = revolve([cup_in[0]] + cup_out + [(0.0, h_cup + tw), (0.0, h_cup)] + cup_in[::-1])
    cd_r, cd_len = cfg["cd_diam"] / 2, cfg["cd_len"]
    zf, zr = -bore - 0.2, -bore - 0.2 - cd_len
    rt = design["throat"]["diameter"] / 2
    cd = revolve([(0.0, zr), (cd_r - 4.0, zr), (cd_r, zr + 4.0), (cd_r, zf), (rt, zf), (rt, zf - cfg["cd_inner"]), (0.0, zf - cfg["cd_inner"])])

    # ---- parts in world coordinates
    parts = [
        dict(name="horn-inner", group="Horn", role="horn_inner", mirror="xy", mesh=horn_inner, explode=(0, 0, 0)),
        dict(name="horn-body", group="Horn", role="horn", mirror="xy", mesh=horn_body, explode=(0, 0, 0)),
        dict(name="compression-driver", group="Compression driver", role="cd", mirror="", mesh=cd, explode=(0, 0, -75.0)),
    ]
    for i, fr in enumerate(frames):
        k = i + 1
        parts += [
            dict(name=f"pad-{k}", group="Pads", role="pad", mirror="", mesh=pad.moved(fr), explode=(0, 0, 0)),
            dict(name=f"duct-{k}", group="Ports", role="duct", mirror="", mesh=duct.moved(fr), explode=(0, 0, 0)),
            dict(name=f"port-rim-{k}", group="Ports", role="port", mirror="", mesh=rim.moved(fr), explode=(0, 0, 0)),
            dict(name=f"chamber-ring-{k}", group="Pads", role="ring", mirror="", mesh=ring.moved(fr), explode=mul(fr.w, 22.0)),
            dict(name=f"driver-{k}", group="Midrange drivers", role="driver", mirror="", mesh=body.moved(fr), explode=mul(fr.w, 60.0)),
            dict(name=f"cone-{k}", group="Midrange drivers", role="cone", mirror="", mesh=cone.moved(fr), explode=mul(fr.w, 60.0)),
            dict(name=f"cup-{k}", group="Rear cups", role="cup", mirror="", mesh=cup.moved(fr), explode=mul(fr.w, 60.0 + D + 45.0)),
        ]

    rim_w, rim_h = design["rim"]["width"], design["rim"]["height"]
    cutn = f0.v  # normal of the drivers' plane, turned so the cutaway is seen from above or from +x
    if cutn[1] < -1e-6 or (abs(cutn[1]) <= 1e-6 and cutn[0] < 0):
        cutn = mul(cutn, -1.0)
    def round_pts(frame, r, w, n=4, phase=0.0):
        return [frame.world((r * math.cos(phase + 2 * math.pi * k / n), r * math.sin(phase + 2 * math.pi * k / n), w)) for k in range(n)]

    cup_mid = 0.6 * h_cup
    cup_r_mid = next((ra + (rb - ra) * (cup_mid - wa) / (wb - wa) for (ra, wa), (rb, wb) in zip(cup_in, cup_in[1:]) if wa <= cup_mid <= wb and wb > wa), cup_in[-1][0]) + tw
    labels = [
        dict(text="Compression driver", part="compression-driver", pts=round_pts(WORLD, cd_r, zr + cd_len * 0.5, 8, 0.4) + [(0.0, 0.0, zr)]),
        dict(text=f"Midrange driver ({drv['name']})", part="driver-1", pts=round_pts(f0, 0.3 * F, gap + 0.8 * D, 6, 0.5) + [f0.world((0, 0, gap + D))] + round_pts(f0, F / 2, gap + flange * 0.5, 6, 0.5)),
        dict(text=f"Rear cup, {cup_net:.2f} l", part="cup-1", pts=round_pts(f0, cup_r_mid, cup_mid, 6, 0.5) + [f0.world((0, 0, h_cup + tw))]),
        dict(text=f"Port, {plen:.0f} x {pwid:.0f} mm", part="port-rim-1", pts=[f0.world((u0 + du * plen / 2, dv * pwid / 2, port_local[2] - 0.3)) for du, dv in ((0, 1), (0, -1), (1, 0), (-1, 0))]),
        dict(text="Pad and 3 mm chamber" if abs(gap - 3) < 1e-6 else f"Pad and {gap:g} mm chamber", part="pad-1", pts=round_pts(f0, r_pad, -plate / 2, 8, 0.2) + round_pts(f0, a_cone * 0.7, 0.0, 4)),
        dict(text="Horn (printed)", part="horn-body", pts=[(sx * 0.36 * rim_w * c, sy * 0.36 * rim_h * (1 - c), depth) for c in (0.0, 1.0) for sx in (1, -1) for sy in (1, -1)]
             + [(sx * (rim_w / 2 + 8) * c, sy * (rim_h / 2 + 8) * (1 - c), depth - face_t / 2) for c in (0.0, 1.0) for sx in (1, -1) for sy in (1, -1)]),
    ]

    # ---- clearances
    clearance = clearances(cfg, drv, frames, field, full, dict(gap=gap, flange=flange, F=F, D=D, tw=tw, cd_r=cd_r, zf=zf, zr=zr, depth=depth, face_t=face_t, r_pad=r_pad, pocket_h=pocket_h, cups={st: cup_shape(drv, gap, flange, cfg["cup_l"], st) for st in ("fitted", "can")}, style=cfg["cup_style"]),
                           rim_w, rim_h, printed["report"]["size_mm"])
    clearance.update(pad_geometry=dict(angle_deg=pk["alpha_deg"], centre_z_mm=round(f0.o[2], 2), centre_r_mm=round(math.hypot(f0.o[0], f0.o[1]), 2), duct_mm=cfg["duct"], port_offset_from_cone_centre_mm=round(u0, 2),
                              packaging_t_min_mm=pk["t_min"], lifted_mm=round(lift, 2), pocket_height_above_pad_mm=round(relief, 2), least_wall_under_pad_mm=None if wall_left is None else round(wall_left, 2), radius_mm=round(r_pad, 1)),
                     cup_geometry=dict(style=cfg["cup_style"], net_litres=round(cup_net, 3), asked_litres=cfg["cup_l"], inner_outline_r_w_mm=[[round(r, 1), round(w, 1)] for r, w in cup_in], height_mm=round(h_cup + tw, 1)),
                     port_geometry=dict(length_mm=round(plen, 2), width_mm=round(pwid, 2), area_cm2=round(plen * pwid / 100, 3)))

    meta = dict(name=cfg["name"], title=cfg["title"], driver=drv["name"], frame_mm=F, depth_mm=D, sd_cm2=drv["sd_cm2"], angle_deg=cfg["angle"], port_x_mm=cfg["port_x"], duct_mm=cfg["duct"], gap_mm=gap,
                bore_mm=bore, cd=f"{cfg['cd_diam']:.0f} x {cfg['cd_len']:.0f} mm", design=cfg["design_id"], cut_normal=norm(cutn), depth_mm_horn=depth, rim_mm=[rim_w, rim_h], cup_net_l=round(cup_net, 3),
                port_mm=[round(plen, 1), round(pwid, 1)])
    return parts, labels, meta, clearance


# --------------------------------------------------------------------------- clearances
def point_tri(p, a, b, c):
    """Distance from p to triangle abc (Ericson, Real-Time Collision Detection)."""
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return math.sqrt(dot(ap, ap))
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return math.sqrt(dot(bp, bp))
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        q = add(a, mul(ab, d1 / (d1 - d3)))
        return math.dist(p, q)
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return math.sqrt(dot(cp, cp))
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        q = add(a, mul(ac, d2 / (d2 - d6)))
        return math.dist(p, q)
    va = d3 * d6 - d5 * d4
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        q = add(b, mul(sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6))))
        return math.dist(p, q)
    den = 1.0 / (va + vb + vc)
    q = add(a, add(mul(ab, vb * den), mul(ac, vc * den)))
    return math.dist(p, q)


AROUND = 36


def ringpts(stations):
    return [(r * math.cos(2 * math.pi * s / AROUND), r * math.sin(2 * math.pi * s / AROUND), w) for r, w in stations for s in range(AROUND)]


def driver_stations(F, D, gap, fl):
    return [(F / 2, gap), (F / 2, gap + fl), (0.4 * F, gap + fl), (0.35 * F, gap + fl + 0.5 * (0.55 * D - fl)), (0.3 * F, gap + 0.55 * D), (0.3 * F, gap + 0.78 * D), (0.3 * F, gap + D), (0.15 * F, gap + D)]


def cup_stations(outline, tw):
    st = []
    for (ra, wa), (rb, wb) in zip(outline, outline[1:]):
        n = max(1, int(math.ceil(math.hypot(rb - ra, wb - wa) / 10.0)))
        st += [(ra + (rb - ra) * k / n + tw, wa + (wb - wa) * k / n) for k in range(n)]
    r_end, h = outline[-1]
    return st + [(r_end + tw, h + tw), (0.5 * r_end, h + tw)]


def clearances(cfg, drv, frames, field, full, g, rim_w, rim_h, size_mm, reach=45.0):
    """Smallest gaps in 3D, from points sampled on the first driver and its cup. Negative = overlap.

    The horn is taken as relieved for the pad: inside the pad's column, up to the relief height, the
    print is cut away, so points there do not count against the horn body."""
    f0 = frames[0]
    gap, fl, F, D, tw = g["gap"], g["flange"], g["F"], g["D"], g["tw"]
    drv_st = driver_stations(F, D, gap, fl)

    sets = {"driver": ringpts(drv_st)}
    for style, (outline, _) in g["cups"].items():
        sets["cup" if style == g["style"] else f"cup_if_{style}"] = ringpts(cup_stations(outline, tw))
    h_top = max(o[-1][1] for o, _ in g["cups"].values()) + tw

    def cyl(p):
        dr = math.hypot(p[0], p[1]) - g["cd_r"]
        dz = max(g["zr"] - p[2], p[2] - g["zf"])
        return math.hypot(dr, dz) if dr > 0 and dz > 0 else max(dr, dz)

    zflange = g["depth"] - g["face_t"] - 1e-3
    near = {"flange": [], "body": []}
    lim = g["r_pad"] + reach
    for tri, tag in full:
        if tag == TAG_INNER:
            continue
        loc = [f0.local(p) for p in tri]
        if min(math.hypot(p[0], p[1]) for p in loc) > lim or min(p[2] for p in loc) > h_top + reach or max(p[2] for p in loc) < -reach:
            continue
        near["flange" if min(p[2] for p in tri) >= zflange else "body"].append(loc)

    def nearest(p, tris):
        dmin = reach
        for a, b, c in tris:
            if min(a[2], b[2], c[2]) - p[2] > dmin or p[2] - max(a[2], b[2], c[2]) > dmin:
                continue
            d = point_tri(p, a, b, c)
            if d < dmin:
                dmin = d
        return dmin

    col_r, col_h = g["r_pad"] - 0.5, g["pocket_h"]
    out = {}
    for name, pts in sets.items():
        world = [f0.world(p) for p in pts]
        res = {"to_compression_driver_mm": round(min(cyl(p) for p in world), 2)}
        best = {"body": reach, "flange": reach}
        pocket = 0.0
        for p in pts:
            if p[2] <= col_h + 1e-6 and math.hypot(p[0], p[1]) <= col_r:
                # on the pad, inside the pocket cut for it: how deep this point sits in the uncut print
                if field.inside(p[0], p[1], p[2]):
                    pocket = max(pocket, min(nearest(p, tris) for tris in near.values()))
                continue
            d = {k: nearest(p, tris) for k, tris in near.items()}
            if field.inside(p[0], p[1], p[2]):
                k = min(d, key=d.get)
                d[k] = -d[k]
            for k in d:
                best[k] = min(best[k], d[k])
        for k, key in (("body", "to_horn_body_mm"), ("flange", "to_mouth_flange_mm")):
            res[key] = round(best[k], 2) if best[k] < reach else f">{reach:.0f}"
        res["sits_in_uncut_print_by_mm"] = round(pocket, 2)
        out[name] = res
    mine = [f0.world(p) for p in sets["driver"] + sets["cup"]]
    other = 1e9
    for fr in frames[1:]:
        theirs = [fr.world(p) for p in sets["driver"] + sets["cup"]]
        for p in mine[::2]:
            for q in theirs[::2]:
                d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2
                if d < other:
                    other = d
    out["to_other_driver_and_cup_mm"] = round(math.sqrt(other), 1)

    def excess(p, a, b):
        t = math.hypot(p[0] / a, p[1] / b)
        return (t - 1.0) * math.hypot(p[0], p[1]) / t if t > 1e-9 else -min(a, b)

    allpts = [fr.world(p) for fr in frames for p in sets["driver"] + sets["cup"]]
    e_mouth = max(excess(p, rim_w / 2, rim_h / 2) for p in allpts)
    e_face = max(excess(p, size_mm[0] / 2, size_mm[1] / 2) for p in allpts)
    out["front_view"] = dict(beyond_mouth_opening_mm=round(e_mouth, 1), beyond_faceplate_outline_mm=round(e_face, 1), hidden_behind_faceplate=e_face <= 0,
                             envelope_mm=[round(2 * max(abs(p[0]) for p in allpts), 1), round(2 * max(abs(p[1]) for p in allpts), 1)],
                             rearmost_z_mm=round(min(min(p[2] for p in allpts), g["zr"]), 1))
    worst = []
    for who in ("driver", "cup"):
        for k, v in out[who].items():
            if isinstance(v, (int, float)) and v < 0 and k.startswith("to_"):
                worst.append(f"{who} overlaps the {k[3:-3].replace('_', ' ')} by {-v:.1f} mm")
    out["collisions"] = worst
    return out


# --------------------------------------------------------------------------- output
def mirrored(part):
    """A part's full mesh in world coordinates (quadrant parts are mirrored four ways)."""
    m = part["mesh"]
    if part["mirror"] != "xy":
        return m.v, m.t
    verts, tris = [], []
    for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        n = len(verts)
        verts += [(p[0] * sx, p[1] * sy, p[2]) for p in m.v]
        tris += [(a + n, b + n, c + n) if sx * sy > 0 else (a + n, c + n, b + n) for a, b, c in m.t]
    return verts, tris


def write_obj(parts, path, meta):
    with open(path, "w") as fh:
        fh.write(f"# mid-entry mockup {meta['name']}: {meta['title']}\n# millimetres; throat plane z = 0, mouth toward +z\n")
        base = 1
        for part in parts:
            verts, tris = mirrored(part)
            fh.write(f"g {part['name']}\n")
            for p in verts:
                fh.write(f"v {p[0]:.3f} {p[1]:.3f} {p[2]:.3f}\n")
            for a, b, c in tris:
                fh.write(f"f {a + base} {b + base} {c + base}\n")
            base += len(verts)


def pack(part):
    m = part["mesh"]
    lo = [min(p[k] for p in m.v) for k in range(3)]
    hi = [max(p[k] for p in m.v) for k in range(3)]
    scale = max(max(hi[k] - lo[k] for k in range(3)) / 65534.0, 1e-9)
    q = struct.pack(f"<{3 * len(m.v)}H", *[min(65535, max(0, int(round((p[k] - lo[k]) / scale)))) for p in m.v for k in range(3)])
    if len(m.v) > 65535:
        raise SystemExit(f"part {part['name']} has too many vertices for 16-bit indices")
    idx = struct.pack(f"<{3 * len(m.t)}H", *[i for t in m.t for i in t])
    return dict(n=part["name"], g=part["group"], r=part["role"], m=part["mirror"], e=[round(x, 2) for x in part["explode"]], o=[round(x, 4) for x in lo], s=scale,
                v=base64.b64encode(q).decode(), i=base64.b64encode(idx).decode())


def viewer_html(parts, labels, meta, clearance, view="iso", shot=False):
    data = dict(parts=[pack(p) for p in parts], labels=[dict(t=lb["text"], part=lb["part"], p=[[round(x, 1) for x in q] for q in lb["pts"]]) for lb in labels], meta=meta)
    cl = clearance
    facts = [
        f"{meta['driver']}: frame {meta['frame_mm']:.0f} mm, depth {meta['depth_mm']:.0f} mm",
        f"ports {meta['port_mm'][0]:.0f} x {meta['port_mm'][1]:.0f} mm, {meta['port_x_mm']:.0f} mm from the throat, {meta['duct_mm']:.0f} mm ducts, {meta['gap_mm']:g} mm chambers",
        f"rear cups {meta['cup_net_l']:.2f} l net",
        f"{meta['bore_mm']:.0f} mm rear plate, compression driver body {meta['cd']}",
        f"envelope {cl['front_view']['envelope_mm'][0]:.0f} x {cl['front_view']['envelope_mm'][1]:.0f} mm across, {meta['depth_mm_horn'] - cl['front_view']['rearmost_z_mm']:.0f} mm deep",
    ]
    return (VIEWER.replace("__DATA__", json.dumps(data, separators=(",", ":"))).replace("__VIEW__", view).replace("__SHOT__", "1" if shot else "")
            .replace("__TITLE__", meta["title"] or meta["name"]).replace("__FACTS__", " · ".join(facts)).replace("__NAME__", meta["name"]))


VIEWER = r"""<!doctype html>
<meta charset="utf-8">
<title>Mid-entry mockup __NAME__</title>
<style>
.mock{font:13px/1.45 var(--font-sans,system-ui,sans-serif);color:var(--foreground,#ddd)}
.mock h2{font:600 15px/1.3 var(--font-sans,system-ui,sans-serif);margin:0 0 2px}
.mock .facts{margin:0 0 10px;color:var(--muted-foreground,#999);font-size:12.5px}
.mock .bar{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px}
.mock button{font:inherit;padding:4px 10px;border:1px solid var(--border,#444);border-radius:var(--radius,6px);background:transparent;color:inherit;cursor:pointer}
.mock button[aria-pressed=true]{background:var(--secondary,#333);border-color:var(--ring,#888)}
.mock .stage{position:relative;border:1px solid var(--border,#444);border-radius:var(--radius,6px);overflow:hidden;touch-action:none}
.mock canvas{display:block;width:100%;height:460px;cursor:grab}
.mock[data-shot="1"] canvas{height:760px}
.mock[data-shot="1"] .bar,.mock[data-shot="1"] .hint{display:none}
.mock .lab{position:absolute;left:0;top:0;pointer-events:none;font-size:11.5px;white-space:nowrap;padding:1px 6px;border-radius:4px;background:var(--popover,rgba(20,20,20,.82));color:var(--popover-foreground,var(--foreground,#eee));border:1px solid var(--border,#444);transform:translate(-50%,-150%)}
.mock .dot{position:absolute;left:0;top:0;width:5px;height:5px;margin:-3px 0 0 -3px;border-radius:50%;background:var(--foreground,#eee);pointer-events:none}
.mock .legend{display:flex;flex-wrap:wrap;gap:4px 14px;margin:8px 0 0}
.mock .legend label{display:flex;align-items:center;gap:6px;cursor:pointer}
.mock .sw{width:11px;height:11px;border-radius:3px;display:inline-block}
.mock .hint{margin:6px 0 0;color:var(--muted-foreground,#999);font-size:12px}
</style>
<div class="mock" id="mock" data-view="__VIEW__" data-shot="__SHOT__">
<h2>__TITLE__</h2>
<p class="facts">__FACTS__</p>
<div class="bar" role="group" aria-label="View">
<button data-mode="assembled">Assembled</button><button data-mode="exploded">Exploded</button><button data-mode="cutaway">Cutaway</button><button data-mode="xray">X-ray</button><button data-mode="rear">Rear</button><button data-act="labels" aria-pressed="true">Labels</button>
</div>
<div class="stage"><canvas></canvas></div>
<div class="legend"></div>
<p class="hint">Drag to rotate, scroll or pinch to zoom. The cutaway is through the plane of the midrange drivers.</p>
</div>
<script type="application/json" id="mock-data">__DATA__</script>
<script>
(function(){
const root=document.getElementById('mock'),D=JSON.parse(document.getElementById('mock-data').textContent);
const cv=root.querySelector('canvas'),stage=root.querySelector('.stage');
const gl=cv.getContext('webgl',{antialias:true,alpha:true,preserveDrawingBuffer:true});
if(!gl){stage.textContent='WebGL is not available here.';return;}
const ext=gl.getExtension('OES_standard_derivatives');
const b64=s=>{const b=atob(s),a=new Uint8Array(b.length);for(let i=0;i<b.length;i++)a[i]=b.charCodeAt(i);return a.buffer;};
// ---- colours from the theme
const probe=document.createElement('canvas');probe.width=probe.height=1;const pc=probe.getContext('2d',{willReadFrequently:true});
function css(name,fb){const s=getComputedStyle(document.documentElement).getPropertyValue(name).trim();pc.clearRect(0,0,1,1);pc.fillStyle=fb;if(s)pc.fillStyle=s;pc.fillRect(0,0,1,1);const d=pc.getImageData(0,0,1,1).data;return [d[0]/255,d[1]/255,d[2]/255];}
const mix=(a,b,t)=>a.map((x,i)=>x+(b[i]-x)*t);
let COL={},CSSCOL={};
function theme(){const fg=css('--foreground','#e8e8e8'),bg=css('--background','#151515');const dark=(bg[0]+bg[1]+bg[2])<1.5;
 const c=n=>css('--chart-'+n,['#4e9af1','#f2a33c','#5cc98b','#d86bd2','#e8615a','#3cc4c4'][n-1]);
 COL={horn:mix(bg,fg,dark?0.42:0.30),horn_inner:mix(bg,fg,dark?0.72:0.10),pad:mix(c(2),bg,0.15),ring:mix(c(2),fg,0.35),driver:mix(c(1),bg,0.05),cone:mix(c(1),fg,0.55),cup:mix(c(3),bg,0.1),cd:mix(c(5),bg,0.1),duct:mix(bg,fg,dark?0.2:0.55),port:c(4),cut:mix(bg,fg,dark?0.22:0.45),dark:dark};
 COL.cuts={};for(const k of ['driver','cone','cup','cd'])COL.cuts[k]=mix(COL[k],bg,0.5);
 const hex=v=>'#'+v.map(x=>Math.round(x*255).toString(16).padStart(2,'0')).join('');for(const k in COL)if(Array.isArray(COL[k]))CSSCOL[k]=hex(COL[k]);}
theme();
// ---- meshes
function normals(pos,idx){const n=new Float32Array(pos.length);for(let i=0;i<idx.length;i+=3){const a=idx[i]*3,b=idx[i+1]*3,c=idx[i+2]*3;
  const ux=pos[b]-pos[a],uy=pos[b+1]-pos[a+1],uz=pos[b+2]-pos[a+2],vx=pos[c]-pos[a],vy=pos[c+1]-pos[a+1],vz=pos[c+2]-pos[a+2];
  const x=uy*vz-uz*vy,y=uz*vx-ux*vz,z=ux*vy-uy*vx;for(const k of [a,b,c]){n[k]+=x;n[k+1]+=y;n[k+2]+=z;}}
 for(let i=0;i<n.length;i+=3){const l=Math.hypot(n[i],n[i+1],n[i+2])||1;n[i]/=l;n[i+1]/=l;n[i+2]/=l;}return n;}
const parts=[];let lo=[1e9,1e9,1e9],hi=[-1e9,-1e9,-1e9];
for(const p of D.parts){const q=new Uint16Array(b64(p.v)),ix=new Uint16Array(b64(p.i));const nv=q.length/3;
 let pos=new Float32Array(q.length);for(let i=0;i<nv;i++)for(let k=0;k<3;k++)pos[i*3+k]=p.o[k]+q[i*3+k]*p.s;
 let idx=ix;
 if(p.m==='xy'){ // quadrant: put seam normals in the mirror planes, then mirror four ways
  let nr=normals(pos,idx);for(let i=0;i<nv;i++){if(Math.abs(pos[i*3])<1e-3)nr[i*3]=0;if(Math.abs(pos[i*3+1])<1e-3)nr[i*3+1]=0;const l=Math.hypot(nr[i*3],nr[i*3+1],nr[i*3+2])||1;for(let k=0;k<3;k++)nr[i*3+k]/=l;}
  const P=new Float32Array(pos.length*4),N=new Float32Array(pos.length*4),I=new Uint32Array(idx.length*4);let c=0;
  for(const [sx,sy] of [[1,1],[-1,1],[-1,-1],[1,-1]]){for(let i=0;i<nv;i++){const o=(c*nv+i)*3;P[o]=pos[i*3]*sx;P[o+1]=pos[i*3+1]*sy;P[o+2]=pos[i*3+2];N[o]=nr[i*3]*sx;N[o+1]=nr[i*3+1]*sy;N[o+2]=nr[i*3+2];}
   for(let i=0;i<idx.length;i+=3){const o=c*idx.length+i,f=sx*sy>0;I[o]=idx[i]+c*nv;I[o+1]=idx[i+(f?1:2)]+c*nv;I[o+2]=idx[i+(f?2:1)]+c*nv;}c++;}
  p.pos=P;p.nor=N;p.idx=I;
 }else{p.pos=pos;p.nor=normals(pos,idx);p.idx=new Uint32Array(idx);}
 // unindexed buffers keep this to plain WebGL 1
 const m=p.idx.length,A=new Float32Array(m*3),B=new Float32Array(m*3);for(let i=0;i<m;i++){const s=p.idx[i]*3;for(let k=0;k<3;k++){A[i*3+k]=p.pos[s+k];B[i*3+k]=p.nor[s+k];}}
 p.A=A;p.count=m;p.vb=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,p.vb);gl.bufferData(gl.ARRAY_BUFFER,A,gl.STATIC_DRAW);p.nb=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,p.nb);gl.bufferData(gl.ARRAY_BUFFER,B,gl.STATIC_DRAW);
 for(let i=0;i<p.pos.length;i+=3)for(let k=0;k<3;k++){lo[k]=Math.min(lo[k],p.pos[i+k]);hi[k]=Math.max(hi[k],p.pos[i+k]);}
 p.show=true;parts.push(p);}
const centre=[(lo[0]+hi[0])/2,(lo[1]+hi[1])/2,(lo[2]+hi[2])/2];
let radius=0,radiusX=0;for(const p of parts)for(let i=0;i<p.pos.length;i+=3){const x=p.pos[i]-centre[0],y=p.pos[i+1]-centre[1],z=p.pos[i+2]-centre[2];radius=Math.max(radius,Math.hypot(x,y,z));radiusX=Math.max(radiusX,Math.hypot(x+p.e[0],y+p.e[1],z+p.e[2]+12));}
// ---- shaders
const VS=`attribute vec3 aP;attribute vec3 aN;uniform mat4 uVP;uniform mat4 uV;uniform vec3 uOff;varying vec3 vW;varying vec3 vN;varying vec3 vE;
void main(){vec3 w=aP+uOff;vW=aP;vN=mat3(uV)*aN;vec4 e=uV*vec4(w,1.);vE=e.xyz;gl_Position=uVP*vec4(w,1.);}`;
const FS=(ext?'#extension GL_OES_standard_derivatives : enable\n':'')+`precision mediump float;varying vec3 vW;varying vec3 vN;varying vec3 vE;uniform vec3 uC;uniform vec3 uCut;uniform vec4 uClip;uniform float uA;uniform float uUnlit;
void main(){if(uClip.w>-1e5&&dot(uClip.xyz,vW)>uClip.w)discard;
 vec3 n=normalize(vN);`+(ext?`vec3 f=normalize(cross(dFdx(vE),dFdy(vE)));if(f.z<0.)f=-f;vec3 ns=n.z<0.?-n:n;n=dot(ns,f)<0.9?f:ns;`:`if(n.z<0.)n=-n;`)+`
 vec3 c=uC;
 if(!gl_FrontFacing){if(uClip.w>-1e5){gl_FragColor=vec4(uCut*uA,uA);return;}c*=0.55;}
 vec3 L=normalize(vec3(0.35,0.55,1.));float d=max(dot(n,L),0.);float r=pow(1.-max(n.z,0.),3.);
 vec3 col=c*(0.34+0.66*d)+vec3(0.06)*r;col=mix(col,c,uUnlit);gl_FragColor=vec4(col*uA,uA);}`;
function sh(t,s){const o=gl.createShader(t);gl.shaderSource(o,s);gl.compileShader(o);if(!gl.getShaderParameter(o,gl.COMPILE_STATUS))console.error(gl.getShaderInfoLog(o));return o;}
const pr=gl.createProgram();gl.attachShader(pr,sh(gl.VERTEX_SHADER,VS));gl.attachShader(pr,sh(gl.FRAGMENT_SHADER,FS));gl.linkProgram(pr);gl.useProgram(pr);
const U={};for(const n of ['uVP','uV','uOff','uC','uCut','uClip','uA','uUnlit'])U[n]=gl.getUniformLocation(pr,n);
const aP=gl.getAttribLocation(pr,'aP'),aN=gl.getAttribLocation(pr,'aN');gl.enableVertexAttribArray(aP);gl.enableVertexAttribArray(aN);
// ---- camera
function persp(fov,asp,n,f){const t=1/Math.tan(fov/2);return [t/asp,0,0,0,0,t,0,0,0,0,(f+n)/(n-f),-1,0,0,2*f*n/(n-f),0];}
function look(e,c,up){let z=[e[0]-c[0],e[1]-c[1],e[2]-c[2]];let l=Math.hypot(...z);z=z.map(x=>x/l);let x=[up[1]*z[2]-up[2]*z[1],up[2]*z[0]-up[0]*z[2],up[0]*z[1]-up[1]*z[0]];l=Math.hypot(...x);x=x.map(v=>v/l);
 const y=[z[1]*x[2]-z[2]*x[1],z[2]*x[0]-z[0]*x[2],z[0]*x[1]-z[1]*x[0]];return [x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-(x[0]*e[0]+x[1]*e[1]+x[2]*e[2]),-(y[0]*e[0]+y[1]*e[1]+y[2]*e[2]),-(z[0]*e[0]+z[1]*e[1]+z[2]*e[2]),1];}
function mul(a,b){const o=new Array(16);for(let i=0;i<4;i++)for(let j=0;j<4;j++){let s=0;for(let k=0;k<4;k++)s+=a[k*4+j]*b[i*4+k];o[i*4+j]=s;}return o;}
const cn=D.meta.cut_normal;
function dirToAngles(d){const l=Math.hypot(...d);return [Math.atan2(d[0]/l,d[2]/l),Math.asin(d[1]/l)];}
const side=[cn[1],-cn[0],0]; // in the drivers' plane, across the axis
const cutDir=[cn[0]+side[0]*0.22,cn[1]+side[1]*0.22+0.25*(1-Math.abs(cn[1])),0.62];
const expDir=[cn[0]*0.8+side[0]*0.3,cn[1]*0.8+side[1]*0.3+0.3*(1-Math.abs(cn[1])),0.75];
const PRE={assembled:{a:[0.72,0.36],mode:'assembled'},iso:{a:[0.72,0.36],mode:'assembled'},exploded:{a:dirToAngles(expDir),mode:'exploded'},cutaway:{a:dirToAngles(cutDir),mode:'cutaway'},xray:{a:[0.72,0.36],mode:'xray'},rear:{a:[Math.PI-0.75,0.4],mode:'rear'}};
let S={yaw:0.72,pitch:0.36,zoom:1,mode:'assembled',t:0,labels:true};
function setMode(name,snap){const p=PRE[name]||PRE.assembled;S.mode=p.mode;S.yaw=p.a[0];S.pitch=Math.max(-1.45,Math.min(1.45,p.a[1]));S.zoom=1;
 for(const b of root.querySelectorAll('button[data-mode]'))b.setAttribute('aria-pressed',b.dataset.mode===name||(name==='iso'&&b.dataset.mode==='assembled')?'true':'false');
 if(snap){S.t=S.mode==='exploded'?1:0;draw();}else animate();}
let anim=0;function animate(){cancelAnimationFrame(anim);const goal=S.mode==='exploded'?1:0;(function step(){S.t+=(goal-S.t)*0.2;if(Math.abs(goal-S.t)<0.004)S.t=goal;draw();if(S.t!==goal)anim=requestAnimationFrame(step);})();}
// ---- labels and legend
const labs=D.labels.map(l=>{const e=document.createElement('div');e.className='lab';e.textContent=l.t;const d=document.createElement('div');d.className='dot';stage.appendChild(d);stage.appendChild(e);l.el=e;l.dot=d;l.partRef=parts.find(p=>p.n===l.part);return l;});
const groups=[];for(const p of parts)if(!groups.includes(p.g))groups.push(p.g);
const leg=root.querySelector('.legend');const sws=[];
for(const g of groups){const lb=document.createElement('label'),cb=document.createElement('input'),sw=document.createElement('span');cb.type='checkbox';cb.checked=true;sw.className='sw';
 const first=parts.find(p=>p.g===g&&p.r!=='horn_inner'&&p.r!=='duct'&&p.r!=='ring')||parts.find(p=>p.g===g);sws.push([sw,first.r]);
 cb.addEventListener('change',()=>{for(const p of parts)if(p.g===g)p.show=cb.checked;draw();});lb.append(cb,sw,document.createTextNode(g));leg.appendChild(lb);}
function paint(){for(const [sw,r] of sws)sw.style.background=CSSCOL[r];}paint();
// ---- drawing
function draw(){const dpr=Math.min(window.devicePixelRatio||1,2),w=Math.max(1,Math.round(cv.clientWidth*dpr)),h=Math.max(1,Math.round(cv.clientHeight*dpr));if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
 gl.viewport(0,0,w,h);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.enable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);
 const asp=w/h,fov=0.5,R=radius+S.t*(radiusX-radius),fit=R/Math.sin(Math.min(fov,2*Math.atan(Math.tan(fov/2)*asp))/2);const dist=fit*(asp<1.2?1.0:0.80+0.22*S.t)/S.zoom;
 const tgt=[centre[0],centre[1],centre[2]-S.t*12];const eye=[tgt[0]+dist*Math.cos(S.pitch)*Math.sin(S.yaw),tgt[1]+dist*Math.sin(S.pitch),tgt[2]+dist*Math.cos(S.pitch)*Math.cos(S.yaw)];
 const V=look(eye,tgt,[0,1,0]),P=persp(fov,asp,Math.max(5,dist-R*1.3),dist+R*1.3),VP=mul(P,V);
 gl.uniformMatrix4fv(U.uVP,false,VP);gl.uniformMatrix4fv(U.uV,false,V);
 const cut=S.mode==='cutaway';gl.uniform4f(U.uClip,cn[0],cn[1],cn[2],cut?0.01:-1e6);gl.uniform3fv(U.uCut,COL.cut);
 const xr=S.mode==='xray';
 function one(p,alpha){gl.uniform3f(U.uOff,p.e[0]*S.t,p.e[1]*S.t,p.e[2]*S.t);gl.uniform3fv(U.uC,COL[p.r]||COL.horn);gl.uniform3fv(U.uCut,COL.cuts[p.r]||COL.cut);gl.uniform1f(U.uA,alpha);gl.uniform1f(U.uUnlit,p.r==='port'?0.85:0);
  gl.bindBuffer(gl.ARRAY_BUFFER,p.vb);gl.vertexAttribPointer(aP,3,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ARRAY_BUFFER,p.nb);gl.vertexAttribPointer(aN,3,gl.FLOAT,false,0,0);gl.drawArrays(gl.TRIANGLES,0,p.count);}
 const ghost=p=>xr&&(p.g==='Horn'||p.g==='Rear cups'||p.g==='Pads');
 gl.disable(gl.BLEND);gl.depthMask(true);for(const p of parts)if(p.show&&!ghost(p))one(p,1);
 if(xr){gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.ONE,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);for(const p of parts)if(p.show&&ghost(p))one(p,0.22);gl.depthMask(true);gl.disable(gl.BLEND);}
 // labels
 const cw=cv.clientWidth,ch=cv.clientHeight;const placed=[];
 function hidden(q){const dx=q[0]-eye[0],dy=q[1]-eye[1],dz=q[2]-eye[2],tmax=1-0.6/Math.hypot(dx,dy,dz);
  for(const p of parts){if(!p.show||ghost(p))continue;const ox=p.e[0]*S.t,oy=p.e[1]*S.t,oz=p.e[2]*S.t,A=p.A,ex=eye[0]-ox,ey=eye[1]-oy,ez=eye[2]-oz;
   for(let i=0;i<A.length;i+=9){const ax=A[i],ay=A[i+1],az=A[i+2],e1x=A[i+3]-ax,e1y=A[i+4]-ay,e1z=A[i+5]-az,e2x=A[i+6]-ax,e2y=A[i+7]-ay,e2z=A[i+8]-az;
    const px=dy*e2z-dz*e2y,py=dz*e2x-dx*e2z,pz=dx*e2y-dy*e2x,det=e1x*px+e1y*py+e1z*pz;if(det>-1e-9&&det<1e-9)continue;const inv=1/det,tx=ex-ax,ty=ey-ay,tz=ez-az;
    const u=(tx*px+ty*py+tz*pz)*inv;if(u<0||u>1)continue;const qx=ty*e1z-tz*e1y,qy=tz*e1x-tx*e1z,qz=tx*e1y-ty*e1x;const v=(dx*qx+dy*qy+dz*qz)*inv;if(v<0||u+v>1)continue;
    const t=(e2x*qx+e2y*qy+e2z*qz)*inv;if(t<=1e-4||t>=tmax)continue;
    if(cut&&cn[0]*(ex+dx*t)+cn[1]*(ey+dy*t)+cn[2]*(ez+dz*t)>0.01)continue;return true;}}return false;}
 for(const l of labs){const p=l.partRef,on=S.labels&&p&&p.show&&!ghost(p)&&cw>=300;let x=0,y=0,ok=false;
  if(on)for(const c of l.p){const q=[c[0]+p.e[0]*S.t,c[1]+p.e[1]*S.t,c[2]+p.e[2]*S.t];if(cut&&cn[0]*c[0]+cn[1]*c[1]+cn[2]*c[2]>-0.5)continue;
   const X=VP[0]*q[0]+VP[4]*q[1]+VP[8]*q[2]+VP[12],Y=VP[1]*q[0]+VP[5]*q[1]+VP[9]*q[2]+VP[13],W=VP[3]*q[0]+VP[7]*q[1]+VP[11]*q[2]+VP[15];if(W<=0)continue;
   x=(X/W*0.5+0.5)*cw;y=(1-(Y/W*0.5+0.5))*ch;if(x>8&&x<cw-8&&y>24&&y<ch-6&&!hidden(q)){ok=true;break;}}
  if(ok){let ly=y;const half=l.el.offsetWidth/2+4;let lx=Math.max(half,Math.min(cw-half,x));for(let k=0;k<12;k++){const hit=placed.find(b=>Math.abs(b[0]-lx)<b[2]+half&&Math.abs(b[1]-ly)<21);if(!hit)break;ly=hit[1]+21;}
   placed.push([lx,ly,half]);l.el.style.display='';l.dot.style.display='';l.el.style.transform='translate('+lx+'px,'+ly+'px) translate(-50%,-150%)';l.dot.style.transform='translate('+x+'px,'+y+'px)';}
  else{l.el.style.display='none';l.dot.style.display='none';}}
}
// ---- interaction
const ptr=new Map();let pinch=0;
cv.addEventListener('pointerdown',e=>{cv.setPointerCapture(e.pointerId);ptr.set(e.pointerId,[e.clientX,e.clientY]);cv.style.cursor='grabbing';});
cv.addEventListener('pointermove',e=>{if(!ptr.has(e.pointerId))return;const p=ptr.get(e.pointerId);const dx=e.clientX-p[0],dy=e.clientY-p[1];ptr.set(e.pointerId,[e.clientX,e.clientY]);
 if(ptr.size===1){S.yaw-=dx*0.008;S.pitch=Math.max(-1.45,Math.min(1.45,S.pitch+dy*0.008));draw();}
 else if(ptr.size===2){const a=[...ptr.values()];const d=Math.hypot(a[0][0]-a[1][0],a[0][1]-a[1][1]);if(pinch)S.zoom=Math.max(0.5,Math.min(6,S.zoom*d/pinch));pinch=d;draw();}});
const up=e=>{ptr.delete(e.pointerId);pinch=0;cv.style.cursor='grab';};cv.addEventListener('pointerup',up);cv.addEventListener('pointercancel',up);
cv.addEventListener('wheel',e=>{e.preventDefault();S.zoom=Math.max(0.5,Math.min(6,S.zoom*Math.exp(-e.deltaY*0.0012)));draw();},{passive:false});
for(const b of root.querySelectorAll('button[data-mode]'))b.addEventListener('click',()=>setMode(b.dataset.mode));
root.querySelector('button[data-act=labels]').addEventListener('click',e=>{S.labels=!S.labels;e.currentTarget.setAttribute('aria-pressed',S.labels);draw();});
new MutationObserver(()=>{theme();paint();draw();}).observe(document.documentElement,{attributes:true,attributeFilter:['class','style','data-theme']});
if(window.matchMedia)window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>{theme();paint();draw();});
window.addEventListener('resize',draw);
const hv=(location.hash.match(/view=([a-z]+)/)||[])[1];setMode(hv||root.dataset.view||'iso',true);
})();
</script>
"""


def make(name, cfg, out):
    cfg = dict(cfg, name=name)
    parts, labels, meta, clearance = build(cfg)
    out.mkdir(parents=True, exist_ok=True)
    write_obj(parts, out / f"assembly-{name}.obj", meta)
    dump = dict(meta=meta, labels=labels, parts=[dict(name=p["name"], group=p["group"], role=p["role"], mirror=p["mirror"], explode=list(p["explode"]),
                                                      vertices=[[round(x, 3) for x in v] for v in p["mesh"].v], triangles=[list(t) for t in p["mesh"].t]) for p in parts])
    json.dump(dump, open(out / f"parts-{name}.json", "w"), separators=(",", ":"))
    json.dump(dict(meta=meta, clearance=clearance), open(out / f"clearance-{name}.json", "w"), indent=1)
    html = viewer_html(parts, labels, meta, clearance)
    (out / f"viewer-{name}.html").write_text(html)
    for view in ("iso", "exploded", "cutaway", "rear", "xray"):
        (out / f"shot-{view}-{name}.html").write_text(viewer_html(parts, labels, meta, clearance, view=view, shot=True))
    tris = sum(len(p["mesh"].t) * (4 if p["mirror"] == "xy" else 1) for p in parts)
    print(f"{name}: {len(parts)} parts, {tris} triangles, viewer {len(html) / 1024:.0f} kB")
    print(json.dumps(clearance, indent=1))
    return clearance


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", help="one of " + ", ".join(PRESETS) + ", or all")
    ap.add_argument("--name")
    ap.add_argument("--points")
    ap.add_argument("--design-id")
    ap.add_argument("--angle", type=float, help="0 = side walls, 90 = top and bottom")
    ap.add_argument("--port-x", type=float, help="port centre from the throat (mm)")
    ap.add_argument("--port-len", type=float)
    ap.add_argument("--port-wid", type=float)
    ap.add_argument("--port-area", type=float, help="area of one port (cm²); scales length and width to match")
    ap.add_argument("--duct", type=float)
    ap.add_argument("--gap", type=float, help="chamber depth under the cone (mm)")
    ap.add_argument("--driver", help="name in drivers.json")
    ap.add_argument("--drivers", type=int)
    ap.add_argument("--cup-l", type=float, help="net rear volume per driver (litres)")
    ap.add_argument("--cup-style", choices=("fitted", "can"), help="fitted (default): collar, taper along the basket, neck over the magnet; can: a straight can")
    ap.add_argument("--bore", type=float, help="rear plate thickness = bore length (mm); default the design's")
    ap.add_argument("--cd-diam", type=float)
    ap.add_argument("--cd-len", type=float)
    ap.add_argument("--title")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    over = {k: v for k, v in vars(args).items() if v is not None and k not in ("preset", "name", "out")}
    if args.preset == "all":
        for name, cfg in PRESETS.items():
            make(name, {**cfg, **over}, args.out)
        return
    base = PRESETS.get(args.preset, {}) if args.preset else {}
    if args.preset and args.preset not in PRESETS:
        raise SystemExit(f"unknown preset {args.preset}")
    cfg = {**base, **over}
    missing = [k for k in ("angle", "port_x", "port_len", "port_wid", "duct", "gap", "driver", "cup_l") if k not in cfg]
    if missing:
        raise SystemExit("missing: " + ", ".join("--" + k.replace("_", "-") for k in missing))
    make(args.name or args.preset or "custom", cfg, args.out)


if __name__ == "__main__":
    main()
