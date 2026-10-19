"""Step-by-step diagrams for a mould made by simple_mould.py.

    python/.venv/bin/python scripts/dev/mould_diagrams.py <mould dir> [-o docs/mould]

Writes 2D sections (matplotlib, from slices of the mould's STLs) and 3D step
renders (three.js in headless Chrome, via mould_shots.mjs) as PNGs. Colours
are by role: blue = master / epoxy, gold = silicone core, magenta = silicone
jacket, greys = printed tooling and the flat sheet.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
from pathlib import Path

import manifold3d as m3d
import matplotlib
import numpy as np
import trimesh
from mould_kit import prism, to_poly
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polylabel

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, PathPatch
from matplotlib.path import Path as MPath

ROOT = Path(__file__).resolve().parents[2]
COLORS = {"master": "#3d74b8", "core": "#c99418", "jacket": "#b0457a", "frame": "#b9b7b0", "fin": "#55534e", "sheet": "#dddcd6", "weight": "#77756f"}
INK, INK2, SURFACE = "#0b0b0b", "#52514e", "#fcfcfb"
S2 = 1 / np.sqrt(2)
BIG = 1000.0


def load(path: Path) -> m3d.Manifold:
    t = trimesh.load(path)
    return m3d.Manifold(m3d.Mesh(vert_properties=t.vertices.astype(np.float32), tri_verts=t.faces.astype(np.uint32)))


# ------------------------------------------------------------------ 2D
def diag(solid: m3d.Manifold, flip: bool = False):
    """Section on the diagonal plane x = y, in (s, z) with s = (x + y) / sqrt 2.
    `flip`: turned front-down (the epoxy pour), z -> -z."""
    r = np.array([[S2, S2, 0, 0], [0, 0, -1 if flip else 1, 0], [S2, -S2, 0, 0]])
    return to_poly(solid.transform(r).slice(0.0))


def plan(solid: m3d.Manifold, z: float):
    return to_poly(solid.slice(z))


def patch(ax, geom, color, alpha=1.0, z=1, lw=0.6, ec=None, hatch=None):
    for p in getattr(geom, "geoms", [geom]):
        if p.is_empty or p.geom_type != "Polygon":
            continue
        verts, codes = [], []
        for ring in [p.exterior, *p.interiors]:
            c = np.asarray(ring.coords)
            verts += c.tolist()
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(c) - 2) + [MPath.CLOSEPOLY]
        ax.add_patch(PathPatch(MPath(verts, codes), fc=color, ec=ec or SURFACE, lw=lw, alpha=alpha, zorder=z, hatch=hatch))


def label(ax, text, xy, xytext, size=9, ha="left"):
    ax.annotate(text, xy, xytext, fontsize=size, color=INK, ha=ha, va="center", zorder=20,
                arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.7, "shrinkA": 2, "shrinkB": 0}, bbox={"fc": SURFACE, "ec": "none", "pad": 1.5, "alpha": 0.92})


def tag(ax, text, xy, size=10):
    """Label sitting on the region it names."""
    ax.text(*xy, text, fontsize=size, color=INK, ha="center", va="center", zorder=20, weight="bold", bbox={"fc": SURFACE, "ec": "none", "pad": 1.5, "alpha": 0.85, "boxstyle": "round,pad=0.25"})


def note(ax, text, xy, size=8.5, ha="left", color=INK2):
    ax.text(*xy, text, fontsize=size, color=color, ha=ha, va="center", zorder=20, bbox={"fc": SURFACE, "ec": "none", "pad": 1.2, "alpha": 0.9})


def arrow(ax, a, b, color=INK, lw=2.2, scale=18):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=scale, lw=lw, color=color, zorder=15, shrinkA=0, shrinkB=0))


def legend(ax, roles, f):
    names = {"master": "master (printed)", "epoxy": "epoxy", "core": "silicone core", "jacket": "silicone jacket", "frame": "printed frame", "fin": "printed fin", "sheet": "flat sheet", "weight": "weight"}
    hs = [plt.Rectangle((0, 0), 1, 1, fc=COLORS["master" if r == "epoxy" else r]) for r in roles]
    f.legend(hs, [names[r] for r in roles], loc="lower center", ncol=len(roles), fontsize=9, frameon=False, bbox_to_anchor=(0.5, 0.005))


def fig(w=12, h=7):
    f, ax = plt.subplots(figsize=(w, h))
    f.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    ax.set_aspect("equal")
    ax.axis("off")
    return f, ax


def title(f, t, sub=None):
    f.text(0.02, 0.97, t, fontsize=15, weight="bold", color=INK, va="top")
    if sub:
        f.text(0.02, 0.915, sub, fontsize=10, color=INK2, va="top", linespacing=1.45)


def save(f, out: Path, top=0.83, bottom=0.07):
    f.subplots_adjust(left=0.01, right=0.99, top=top, bottom=bottom, wspace=0.03)
    f.savefig(out, dpi=150, facecolor=SURFACE)
    plt.close(f)
    print("wrote", out)


def biggest(geom):
    return max(getattr(geom, "geoms", [geom]), key=lambda p: p.area)


def plan_figure(g, out: Path):
    zs = [(g.z_mid, "Slice through the horn body"), (0.5 * (g.z_l + g.zt), "Slice through the faceplate")]
    f, axes = plt.subplots(1, 2, figsize=(14, 7.6))
    f.patch.set_facecolor(SURFACE)
    for i, (ax, (z, name)) in enumerate(zip(axes, zs)):
        ax.set_facecolor(SURFACE)
        ax.set_aspect("equal")
        ax.axis("off")
        fr, core, jac, m = plan(g.frame, z), plan(g.core, z), plan(g.jacket, z), plan(g.master, z)
        fins = plan(g.finx, z).union(plan(g.finy, z))
        patch(ax, fr, COLORS["frame"])
        patch(ax, core, COLORS["core"])
        patch(ax, jac, COLORS["jacket"])
        patch(ax, m, COLORS["master"])
        patch(ax, fins, COLORS["fin"], z=3, ec=COLORS["fin"], lw=1.2)
        lo, hi = fr.bounds[:2], fr.bounds[2:]
        for seg in (((0, lo[1] - 8), (0, hi[1] + 8)), ((lo[0] - 8, 0), (hi[0] + 8, 0))):
            ax.plot(*zip(*seg), ls=(0, (4, 3)), color=INK2, lw=0.8, zorder=4)
        ax.plot(0, 0, "+", color=INK, ms=11, mew=1.6, zorder=6)
        note(ax, "horn axis", (4, lo[1] - 9))
        note(ax, "cut plane\ny = 0", (hi[0] + 10, 0))
        note(ax, "cut plane x = 0", (0, hi[1] + 13), ha="center")
        # Region tags on the regions themselves.
        bowl = biggest(core.intersection(box(3, 3, BIG, BIG)))
        tag(ax, "core", (bowl.centroid.x, bowl.centroid.y) if bowl.contains(bowl.centroid) else (bowl.representative_point().x, bowl.representative_point().y))
        mp = biggest(m).representative_point()
        tag(ax, "master", (mp.x, mp.y))
        if biggest(jac).area > 4000:
            jp = biggest(jac).representative_point()
            tag(ax, "jacket", (jp.x, jp.y))
        else:
            jb = biggest(jac).intersection(box(hi[0] - 16, 0.4 * hi[1], BIG, 0.5 * hi[1])).centroid
            label(ax, "jacket (10 mm ring)", (jb.x, jb.y), (hi[0] + 10, 0.35 * hi[1]))
        label(ax, "core strip behind\nthe cut face", (-5, 0.25 * hi[1]), (lo[0] - 75, 0.25 * hi[1]))
        fe = plan(g.finy, z)
        b = fe.bounds
        label(ax, "fin", (0.5 * (b[0] + b[2]), -0.8), (0.5 * (b[0] + b[2]) + 10, lo[1] - 24))
        label(ax, "frame", (hi[0] - 2, 0.75 * hi[1]), (hi[0] + 10, 0.75 * hi[1]))
        # Release directions.
        k = 46
        arrow(ax, (14, 14), (14 - k, 14 - k), INK)
        note(ax, "core slides off\nthis way", (14 - k - 4, 14 - k - 10), ha="right", color=INK)
        a = 0.62 * hi[0]
        arrow(ax, (a, a), (a + k, a + k), INK)
        note(ax, "jacket slides off\nthis way", (a + k + 4, a + k + 8), color=INK)
        ax.set_xlim(lo[0] - 90, hi[0] + 85)
        ax.set_ylim(lo[1] - 60, hi[1] + 60)
        ax.set_title(f"{'AB'[i]} · {name} (z = {z:.0f} mm), seen from the front", fontsize=10.5, color=INK2, pad=2)
    legend(axes[0], ["master", "core", "jacket", "fin", "frame"], f)
    title(f, "How the split works: two fins cut the silicone into two pieces",
          "The quadrant's two cut faces lie on the planes x = 0 and y = 0. A fin on each plane runs from the part's outer edge to the frame wall. The silicone inside the fins is\n"
          "the core (the bowl, plus 10 mm behind both cut faces); the silicone outside them is the jacket. Every slice of the part opens towards the axis on the inside and\n"
          "away from it on the outside, so each piece slides straight off along the diagonal. The frame (a printed mother mould) comes off first.")
    save(f, out, top=0.8, bottom=0.06)


def fin_figure(g, out: Path):
    """The y = 0 seam plane in (x, z): the fin, the core behind the master's cut face, and the frame wall."""
    r = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0]], float)  # (x, z, -y)

    def at(solid, y):
        return to_poly(solid.transform(r).translate((0, 0, y)).slice(0.0))

    f, (ax, zx) = plt.subplots(1, 2, figsize=(14, 7), gridspec_kw={"width_ratios": [1.6, 1]})
    f.patch.set_facecolor(SURFACE)
    fr, fin, core, face = at(g.frame, -0.8), at(g.finy, -0.8), at(g.core, -0.8), at(g.master, 0.02)
    for a in (ax, zx):
        a.set_facecolor(SURFACE)
        a.set_aspect("equal")
        a.axis("off")
        patch(a, fr, COLORS["frame"])
        patch(a, core, COLORS["core"])
        patch(a, fin, COLORS["fin"], z=3)
        patch(a, face, "none", z=4, ec=COLORS["master"], lw=2.2)
        a.plot([-30, fr.bounds[2] + 10], [g.zb, g.zb], color=INK2, lw=1.2)
    b = fin.bounds
    rp = biggest(face.intersection(box(-BIG, g.zb, BIG, g.z_l))).representative_point()
    label(ax, "outline of the master's cut face\n(it presses against this side of the fin)", (rp.x, rp.y), (b[0] - 60, g.zt + 20))
    tag(ax, "fin", (b[2] - 0.35 * (b[2] - b[0]), g.zb + 22))
    tag(ax, "core", (0.25 * b[0] + 4, 0.5 * (g.zb + g.zt) + 15))
    label(ax, "frame wall", (b[2] + 1, 0.5 * (g.zb + g.z_l)), (b[2] + 18, 0.5 * (g.zb + g.z_l)))
    note(ax, "sheet", (fr.bounds[2] + 14, g.zb))
    ax.set_xlim(-60, fr.bounds[2] + 60)
    ax.set_ylim(g.zb - 14, g.zt + 34)
    ax.set_title("A · The y = 0 cut plane, looking at the fin face-on", fontsize=10.5, color=INK2, pad=2)
    # Zoom on the faceplate rim: the 0.5 mm overlap and the groove.
    rim = face.intersection(box(-BIG, g.z_l + 1, BIG, g.zt - 1)).bounds[2]
    from matplotlib.patches import Rectangle

    zx.set_xlim(rim - 6, rim + 18)
    zx.set_ylim(g.z_l - 6, g.zt + 3)
    ax.add_patch(Rectangle((rim - 6, g.z_l - 6), 24, g.zt + 3 - g.z_l + 6, fill=False, ec=INK, lw=1, zorder=30))
    zx.annotate("fin edge runs 0.5 mm under the cut face:\nthe master's edge seals against it", (rim - 0.25, g.z_l + 6), (0.03, 0.12), textcoords="axes fraction", fontsize=8.5, color=INK, va="center", zorder=20, bbox={"fc": SURFACE, "ec": "none", "pad": 2},
                arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.7})
    groove = biggest(fr.intersection(box(rim, g.z_l - 6, rim + 18, g.zt))).bounds
    zx.annotate("fin runs 2 mm into a groove\nin the frame wall", (groove[0] - 1, g.z_l + 2), (0.45, -0.06), textcoords="axes fraction", fontsize=8.5, color=INK, va="center", zorder=20,
                arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.7})
    zx.set_title("B · Zoom on the faceplate rim (box in A)", fontsize=10.5, color=INK2, pad=2)
    legend(ax, ["master", "core", "fin", "frame"], f)
    title(f, "The fin: one 1.6 mm plate on each cut plane (print fin.stl twice)",
          "The fin fills the cut plane from the part's outer edge out to the frame wall, and nothing inside it, so the core silicone moulds the whole cut face.\n"
          "The same fin fits both planes: the two cut faces of a C4 quadrant match to about 0.05 mm, well inside the 0.15 mm groove clearance.")
    save(f, out, top=0.83, bottom=0.07)


def gusset(g, flip=False):
    """Points along the underside of the faceplate gusset on the diagonal section, (s, z)."""
    sec = diag(g.master)
    ss = np.arange(1.0, g.s_plate - 0.5, 0.5)
    under = []
    for s in ss:
        hit = LineString([(s, -BIG), (s, BIG)]).intersection(sec)
        under.append(min(np.asarray(gm.coords)[:, 1].min() for gm in getattr(hit, "geoms", [hit])) if not hit.is_empty else np.nan)
    under = np.array(under)
    slope = np.gradient(under, ss)
    i = len(ss) - 1
    while i > 0 and slope[i - 1] < 0.45:
        i -= 1
    pts = np.c_[ss[i:], under[i:]]
    if flip:
        pts[:, 1] *= -1
    return pts


def silicone_section(g, out: Path):
    f, ax = fig()
    fr, core, jac, m = diag(g.frame), diag(g.core), diag(g.jacket), diag(g.master)
    lo, hi = fr.bounds[0], fr.bounds[2]
    patch(ax, box(lo - 30, g.zb - 7, hi + 40, g.zb), COLORS["sheet"])
    patch(ax, fr, COLORS["frame"])
    patch(ax, core, COLORS["core"])
    patch(ax, jac, COLORS["jacket"])
    patch(ax, m, COLORS["master"])
    ax.plot([lo, hi], [g.zt, g.zt], color=INK2, lw=0.9, ls=(0, (4, 3)), zorder=6)
    note(ax, "fill both to the brim\n(= faceplate front);\nscrape level", (hi + 8, g.zt))
    note(ax, "flat sheet", (hi + 44, g.zb - 3.5))
    # Two separate cavities: the bowl and the 10 mm gap around the faceplate.
    bx = 0.45 * g.s_plate
    arrow(ax, (bx, g.zt + 34), (bx, g.zt + 3))
    note(ax, "① pour the core into the bowl", (bx + 3, g.zt + 30), color=INK)
    gx = g.s_plate + 0.5 * (hi - g.s_plate)
    arrow(ax, (gx + 20, g.zt + 34), (gx, g.zt + 3))
    note(ax, "② pour the jacket into the 10 mm gap\n    round the faceplate (thin stream)", (gx - 6, g.zt + 44), color=INK)
    gp = gusset(g)
    a, b = gp[2] + (0, -4), gp[-3] + (0, -4)
    arrow(ax, tuple(a), tuple(b), "#1d1d1b", lw=1.4, scale=13)
    arrow(ax, (gx, g.z_l - 3), (gx, g.zt - 3), "#1d1d1b", lw=1.4, scale=13)
    label(ax, "air under the 15° gusset runs up\nand out through the gap: pour slowly", tuple(0.5 * (a + b) + (0, -1)), (hi + 8, g.z_l - 25))
    tag(ax, "core", (0.15 * g.s_plate, 0.5 * (g.zb + g.zt) + 10))
    jp = biggest(jac).representative_point()
    tag(ax, "jacket", (jp.x, jp.y))
    mp = biggest(m.intersection(box(-BIG, g.zb + 5, BIG, g.zb + 30))).representative_point()
    tag(ax, "master", (mp.x, mp.y))
    label(ax, "rear face taped to the sheet", (0.42 * g.s_plate, g.zb + 0.5), (0.2 * g.s_plate, g.zb - 18))
    fp = biggest(fr.intersection(box(0.5 * g.s_plate, g.zb + 30, BIG, g.zb + 31))).centroid
    label(ax, "frame (open at both ends)", (fp.x, fp.y), (hi + 8, g.zb + 25))
    ax.set_xlim(lo - 30, hi + 120)
    ax.set_ylim(g.zb - 26, g.zt + 52)
    legend(ax, ["master", "core", "jacket", "frame", "sheet"], f)
    title(f, "Pour 1 · silicone, rear face down (section on the diagonal x = y)",
          f"About {g.rep['silicone_g']['total'] / 1000:.2f} kg of platinum silicone, degassed. The fins and the master split the frame into two separate cavities, so fill each one.\n"
          "Every surface the silicone rises under slopes up to an opening, so no air is trapped; the shallowest one is the 15° gusset under the faceplate.")
    save(f, out)


def release_section(g, out: Path):
    f, ax = fig(12, 6.6)
    k = 55
    core, jac, m = diag(g.core, True), diag(g.jacket, True), diag(g.master, True)
    for geom in (core, jac):
        patch(ax, geom, "none", ec=INK2, lw=0.8, z=0)
    patch(ax, affinity.translate(core, -k, 0), COLORS["core"], z=2)
    patch(ax, affinity.translate(jac, k, 0), COLORS["jacket"], z=2)
    patch(ax, m, COLORS["master"], z=3)
    z0, z1 = -g.zt, -g.zb
    ax.plot([core.bounds[0] - k - 20, jac.bounds[2] + k + 20], [z0, z0], color=INK2, lw=1)
    yy = z1 + 14
    arrow(ax, (core.bounds[2] - k - 10, yy), (core.bounds[2] - 2 * k - 10, yy), INK)
    note(ax, "core: slide towards the axis\n(diagonally, −x −y)", (core.bounds[2] - 2 * k - 14, yy), ha="right", color=INK)
    arrow(ax, (jac.bounds[0] + k + 10, yy), (jac.bounds[0] + 2 * k + 10, yy), INK)
    note(ax, "jacket: slide away from the axis\n(diagonally, +x +y)", (jac.bounds[0] + 2 * k + 14, yy), color=INK)
    tag(ax, "core", (core.bounds[0] - k + 25, 0.5 * (z0 + z1)))
    jp = biggest(affinity.translate(jac, k, 0)).representative_point()
    tag(ax, "jacket", (jp.x, jp.y))
    mp = biggest(m.intersection(box(-BIG, z1 - 30, BIG, z1 - 5))).representative_point()
    tag(ax, "master", (mp.x, mp.y))
    from shapely.ops import nearest_points

    op = nearest_points(biggest(jac).exterior, Point(jac.bounds[0] + 20, z0 + 25))[0]
    label(ax, "outline: where the jacket was", (op.x, op.y), (jac.bounds[0] + 30, z0 - 9))
    note(ax, "front face down on the bench", (core.bounds[0] - k - 18, z0 - 7))
    ax.set_xlim(core.bounds[0] - k - 70, jac.bounds[2] + k + 60)
    ax.set_ylim(z0 - 20, z1 + 30)
    legend(ax, ["master", "core", "jacket"], f)
    title(f, "Demould · each silicone piece slides straight off, sideways (section on the diagonal)",
          "The bowl narrows to the throat and the body has a waist under the boss, so neither piece can lift straight off; sliding sideways, both clear.\n"
          f"The release check on 1 mm slices finds a worst overlap of {g.rep['release']['core']['overlap_mm2']} mm² for the core (under 0.1 mm deep, at a crease rib) and {g.rep['release']['jacket']['overlap_mm2']} mm² for the jacket.")
    save(f, out, top=0.82)


def epoxy_section(g, out: Path):
    f, ax = fig()
    fr, core, jac, m = diag(g.frame, True), diag(g.core, True), diag(g.jacket, True), diag(g.master, True)
    lo, hi = fr.bounds[0], fr.bounds[2]
    z0, z1 = -g.zt, -g.zb
    patch(ax, box(lo - 30, z0 - 7, hi + 40, z0), COLORS["sheet"])
    patch(ax, fr, COLORS["frame"])
    patch(ax, core, COLORS["core"])
    patch(ax, jac, COLORS["jacket"])
    patch(ax, m, COLORS["master"])
    top = fr.union(jac).intersection(box(-BIG, z1 - 1, BIG, z1 + 1))
    tb = biggest(top.intersection(box(0.3 * g.s_plate, -BIG, BIG, BIG))).bounds
    patch(ax, box(tb[0] + 2, z1, tb[2] + 6, z1 + 8), COLORS["weight"], z=5)
    ep = g.rep["epoxy_pour"]
    kg = max(1.0, np.ceil(2 * ep["frame_weight_kg_min"]))
    label(ax, f"weight on the frame and jacket: ≥ {kg:.0f} kg", (tb[2] + 4, z1 + 4), (hi + 8, z1 + 10))
    sb = m.intersection(box(-BIG, z1 - 0.5, BIG, z1 + 1)).bounds
    cx = 0.5 * (sb[0] + sb[2])
    arrow(ax, (cx, z1 + 34), (cx, z1 + 3))
    note(ax, "pour the epoxy into the open rear face", (cx + 3, z1 + 30), color=INK)
    gp = gusset(g, True)
    for t in (0.2, 0.5, 0.8):
        s, zz = gp[int(t * (len(gp) - 1))]
        arrow(ax, (s, zz + 1.5), (s, zz + 13), INK, lw=1.6, scale=13)
    s, zz = gp[len(gp) // 2]
    label(ax, f"the epoxy under the gusset pushes the jacket up:\n{ep['jacket_uplift_N']:.1f} N, against its own weight of {ep['jacket_weight_N']:.1f} N.\nThe jacket can only rise by lifting the frame.", (s + 6, zz + 10), (hi + 8, zz + 32))
    a, b = gp[-3] + (0, -4), gp[3] + (0, -4)
    arrow(ax, tuple(a), tuple(b), "#1d1d1b", lw=1.3, scale=12)
    label(ax, "air here rises towards the axis,\nthen up the body and out", tuple(0.5 * (a + b)), (hi + 8, z0 + 14))
    mp = biggest(m.intersection(box(-BIG, z1 - 30, BIG, z1 - 5))).representative_point()
    tag(ax, "epoxy", (mp.x, mp.y))
    tag(ax, "core", (0.15 * g.s_plate, 0.5 * (z0 + z1)))
    jp = biggest(jac).representative_point()
    tag(ax, "jacket", (jp.x, jp.y + 10))
    ax.plot([sb[0], sb[2]], [z1 - 1, z1 - 1], color=INK, lw=0.9, ls=(0, (2, 2)), zorder=7)
    label(ax, "fill to the brim; sand the rear face\n1 mm down to this line afterwards", (sb[0] + 3, z1 - 1), (lo - 25, z1 + 22), ha="left")
    note(ax, "release-coated sheet", (hi + 44, z0 - 3.5))
    ax.set_xlim(lo - 30, hi + 130)
    ax.set_ylim(z0 - 20, z1 + 46)
    legend(ax, ["epoxy", "core", "jacket", "frame", "weight", "sheet"], f)
    title(f, "Pour 2 · epoxy, front face down, no master (section on the diagonal)",
          f"About {g.rep['quadrant_epoxy_g']:.0f} g per quadrant. The thickest section is {g.rep['thickest_section_mm']:.0f} mm, so use a slow deep-pour casting epoxy, not a laminating one.\n"
          "The faces that were ceilings in pour 1 are ceilings again, and the air under them still finds its way out.")
    save(f, out)


# ------------------------------------------------------------------ 3D
def mesh_data(solid: m3d.Manifold) -> dict:
    mesh = solid.to_mesh()
    v = np.asarray(mesh.vert_properties, float)[:, :3]
    lo, hi = v.min(axis=0), v.max(axis=0)
    q = np.round((v - lo) / np.maximum(hi - lo, 1e-9) * 65535).astype("<u2")
    return {"lo": lo.tolist(), "hi": hi.tolist(), "pos": base64.b64encode(q.tobytes()).decode(), "idx": base64.b64encode(np.asarray(mesh.tri_verts).astype("<u4").tobytes()).decode()}


FLIP = np.array([[0, 1, 0], [1, 0, 0], [0, 0, -1]], float)  # front down, 180 deg about the x = y diagonal


def xf(flip=False, at=(0, 0, 0), rz=0):
    r = FLIP if flip else np.eye(3)
    c, s = np.cos(np.radians(rz)), np.sin(np.radians(rz))
    r = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ r
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = r, at
    return m


def P(m, p):
    return (m[:3, :3] @ np.asarray(p, float) + m[:3, 3]).round(2).tolist()


def scenes(g) -> list[dict]:
    zb, zt, zl = g.zb, g.zt, g.z_l
    hw = g.hw
    up = lambda d: xf(at=(0, 0, d))
    fl = xf(flip=True, at=(0, 0, zt))  # front face on z = 0
    sheet_un = xf(at=(0, 0, zb))
    sheet_fl = xf()

    def item(m, c, M=None, ghost=False):
        return {"m": m, "c": c, "M": (M if M is not None else np.eye(4)).T.ravel().tolist(), "ghost": ghost}

    mid = hw / 2
    out = []

    def on_cut(solid, zlo=-BIG, zhi=BIG):
        """A point inside `solid` on the diagonal cut face (unflipped coordinates)."""
        p = polylabel(biggest(diag(solid).intersection(box(-BIG, zlo, BIG, zhi))), 0.2)
        return [p.x * S2, p.x * S2, p.y]

    # 1 · parts
    ffl = xf(at=(-60, -hw - 75, 0))
    ffl2 = xf(at=(80, -hw - 75, 0))
    fr_at = xf(at=(hw + 70, 0, 0))
    out.append({"id": "step1-print", "title": "1 · Print the master, the frame and the fin (twice)",
                "items": [item("master", "master"), item("frame", "frame", fr_at), item("fin", "fin", ffl), item("fin", "fin", ffl2)],
                "labels": [["master-quadrant.stl: sand smooth and seal", [mid, mid, zt], [-40, -60]],
                           ["frame.stl: open at both ends", P(fr_at, [hw + 10, mid, zt]), [40, -40]],
                           ["fin.stl ×2: 1.6 mm plates", P(ffl2, [80, 60, 1.6]), [60, 30]]],
                "view": [0.55, -0.9, 0.75]})
    # 3 · set up
    mup, fup = up(300), up(160)
    out.append({"id": "step3-setup", "title": "3 · Set up: frame on the sheet, fins in their grooves, master in from the top",
                "items": [item("sheet", "sheet", sheet_un), item("frame", "frame"), item("finx", "fin", fup), item("finy", "fin", fup), item("master", "master", mup)],
                "labels": [["① frame on the sheet; seal its outside\n    edge with hot glue or clay", [hw + 12, 0.3 * hw, zb + 20], [60, 60]],
                           ["② drop both fins into their grooves", P(fup, [-0.8, hw * 0.75, 0.5 * (zb + zt)]), [-80, -30]],
                           ["③ lower the master in, rear face first, with double-sided\n    tape on it; push its cut faces against the fins, press down", P(mup, [mid, mid, zt]), [60, -50]]],
                "arrows": [[P(mup, [mid, mid, zb - 8]), [mid, mid, zt + 8]], [P(fup, [-0.8, hw * 0.45, zb - 4]), [-0.8, hw * 0.45, zt + 4]]],
                "view": [0.95, -0.7, 0.42]})
    # 4 · silicone poured (cutaway)
    out.append({"id": "step4-pour-silicone", "title": "4 · Pour the silicone to the brim (cutaway on the diagonal)",
                "items": [item("sheet", "sheet", sheet_un), item("cut/frame", "frame"), item("finy", "fin"), item("cut/core", "core"), item("cut/jacket", "jacket"), item("cut/master", "master")],
                "labels": [["core", on_cut(g.core), [-90, -60]], ["jacket", on_cut(g.jacket), [90, 40]], ["master", on_cut(g.master, zb, zb + 30), [60, 70]],
                           ["frame", on_cut(g.frame, zb + 20, zb + 40), [90, 30]], ["silicone filled to the brim\n(= the faceplate front)", on_cut(g.core, zt - 3, zt), [-60, -80]]],
                "view": [-0.8, 0.8, 0.45]})
    # 5 · demould
    k = 75
    mc, mj, mfr, mfin = xf(True, (-k * S2, -k * S2, zt)), xf(True, (k * S2, k * S2, zt)), xf(True, (0, 0, zt + 300)), xf(True, (0, 0, zt + 150))
    out.append({"id": "step5-demould", "title": "5 · Demould: flip, lift the frame off, pull the fins, slide both pieces off",
                "items": [item("frame", "frame", mfr), item("finx", "fin", mfin), item("finy", "fin", mfin), item("master", "master", fl), item("core", "core", mc), item("jacket", "jacket", mj)],
                "labels": [["frame lifts off upwards (its narrow end is now on top)", P(mfr, [hw + 10, hw * 0.4, zb]), [50, -30]],
                           ["fins: pull them out", P(mfin, [-0.8, hw * 0.8, 0.5 * (zb + zt)]), [-90, -20]],
                           ["core slides off towards the axis", P(mc, [mid * 0.3, mid * 0.3, zt - 10]), [-90, 40]],
                           ["jacket slides off away from the axis", P(mj, [hw, hw * 0.5, zl]), [70, 40]], ["master", P(fl, [mid, mid, zl]), [10, 70]]],
                "arrows": [[P(fl, [0, 0, zt - 30]), P(mc, [-5, -5, zt - 30])], [P(fl, [hw * 0.8, hw * 0.8, zl]), P(mj, [hw * 0.8, hw * 0.8, zl])],
                           [P(fl, [hw * 0.45, hw * 0.45, zb]), P(mfr, [hw * 0.45, hw * 0.45, zt])]],
                "view": [0.9, -0.55, 0.55]})
    # 6 · reassemble for epoxy
    wz = zt - zb
    out.append({"id": "step6-epoxy-setup", "title": "6 · Reassemble without the master, front face down; weight the frame",
                "items": [item("sheet", "sheet", sheet_fl), item("core", "core", fl), item("jacket", "jacket", fl), item("finx", "fin", fl), item("finy", "fin", fl),
                          item("frame", "frame", fl, ghost=True), item("weight", "weight", xf(at=(0, 0, wz)))],
                "labels": [["core, jacket and both fins back in place,\nthen the frame lowered over them", P(fl, [hw + 10, hw * 0.3, zl]), [60, 60]],
                           [f"≥ {max(1.0, np.ceil(2 * g.rep['epoxy_pour']['frame_weight_kg_min'])):.0f} kg of weights on the frame rim", g.weight_pt, [60, -60]],
                           ["release-coated sheet", [hw * 1.2, -hw * 0.3, 0], [40, 40]]],
                "arrows": [[[g.r_open * S2, g.r_open * S2, wz + 70], [g.r_open * S2, g.r_open * S2, wz + 4]]],
                "arrow_labels": ["pour epoxy here"],
                "view": [0.9, -0.6, 0.75]})
    # 7 · epoxy poured (cutaway)
    out.append({"id": "step7-pour-epoxy", "title": "7 · Pour the epoxy into the open rear face (cutaway on the diagonal)",
                "items": [item("sheet", "sheet", sheet_fl), item("cut/frame", "frame", fl), item("finy", "fin", fl), item("cut/core", "core", fl), item("cut/jacket", "jacket", fl),
                          item("cut/master", "master", fl)],
                "labels": [["epoxy", P(fl, on_cut(g.master, zb, zb + 30)), [-80, -60]], ["core", P(fl, on_cut(g.core)), [-90, 40]], ["jacket", P(fl, on_cut(g.jacket)), [90, 40]],
                           ["epoxy filled to the brim (the rear face);\n1 mm extra, sanded off afterwards", P(fl, on_cut(g.master, zb, zb + 2)), [-60, -110]]],
                "view": [0.8, -0.8, 0.45]})
    # 8 · finished
    out.append({"id": "step8-finish", "title": "8 · Cast four times, sand the rear 1 mm, join the four identical quarters",
                "items": [item("master", "master", xf(rz=90 * i)) for i in range(4)],
                "labels": [["seams on the cut planes", [0, hw * 0.75, zt], [40, -50]]],
                "view": [0.5, -0.85, 0.9]})
    return out


def render_3d(g, out_dir: Path) -> None:
    cut = prism(Polygon([(-BIG, -BIG), (BIG, BIG), (BIG, -BIG)]), -BIG, BIG)  # x >= y
    sheet = prism(box(-45, -45, g.hw + 55, g.hw + 55), -5, 0)
    rb = to_poly(g.frame.slice(g.zb + 0.5)).bounds
    weight = prism(box(rb[2] - 22, rb[1] + 8, rb[2] + 4, 0.75 * rb[3]).union(box(rb[0] + 8, rb[3] - 22, 0.75 * rb[2], rb[3] + 4)), 0, 18)
    solids = {"master": g.master, "frame": g.frame, "fin": g.fin, "finx": g.finx, "finy": g.finy, "core": g.core, "jacket": g.jacket, "sheet": sheet, "weight": weight}
    for k in ("master", "frame", "core", "jacket"):
        solids["cut/" + k] = solids[k] ^ cut
    data = {"scenes": scenes(g), "meshes": {k: mesh_data(v) for k, v in solids.items()}, "colors": COLORS}
    page = PAGE.replace("__DATA__", json.dumps(data).replace("</", "<\\/"))
    html = out_dir / ".diagrams.html"
    html.write_text(page)
    subprocess.run(["node", str(ROOT / "scripts/dev/mould_shots.mjs"), str(html), str(out_dir)], check=True)
    html.unlink()


PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"}}</script>
</head><body style="margin:0;background:#fcfcfb">
<script type="application/json" id="data">__DATA__</script>
<script type="module">
import * as THREE from "three";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
const { scenes, meshes, colors } = JSON.parse(document.getElementById("data").textContent);
const W = 1500, H = 950;
const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer;
const cache = {};
function geom(name) {
  if (cache[name]) return cache[name];
  const m = meshes[name], q = new Uint16Array(b64(m.pos)), pos = new Float32Array(q.length);
  for (let i = 0; i < q.length; i++) { const a = i % 3; pos[i] = m.lo[a] + (q[i] / 65535) * (m.hi[a] - m.lo[a]); }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setIndex(new THREE.BufferAttribute(new Uint32Array(b64(m.idx)), 1));
  const c = toCreasedNormals(g, THREE.MathUtils.degToRad(35));
  return (cache[name] = { mesh: c, edges: new THREE.EdgesGeometry(g, 40) });
}
const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
r.setPixelRatio(1); r.setSize(W, H); r.localClippingEnabled = true;
const out = {};
for (const st of scenes) {
  const s = new THREE.Scene(); s.background = new THREE.Color("#fcfcfb");
  const grp = new THREE.Group();
  for (const it of st.items) {
    const g = geom(it.m);
    const mat = new THREE.MeshStandardMaterial({ color: colors[it.c], roughness: 0.65, metalness: 0, transparent: it.ghost, opacity: it.ghost ? 0.25 : 1, depthWrite: !it.ghost, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    const o = new THREE.Mesh(g.mesh, mat); o.visible = !it.ghost;
    const e = new THREE.LineSegments(g.edges, new THREE.LineBasicMaterial({ color: 0x2b2b29, transparent: true, opacity: it.ghost ? 0.8 : 0.45 }));
    const h = new THREE.Group(); h.add(o); h.add(e);
    h.matrixAutoUpdate = false; h.matrix.fromArray(it.M); grp.add(h);
  }
  s.add(grp); grp.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(grp), c = box.getCenter(new THREE.Vector3()), R = box.getSize(new THREE.Vector3()).length() / 2;
  s.add(new THREE.HemisphereLight(0xffffff, 0x3a3a38, 1.0));
  const key = new THREE.DirectionalLight(0xffffff, 1.6); key.position.set(-0.6, -0.9, 1.4); s.add(key);
  const fill = new THREE.DirectionalLight(0xfff4e8, 0.9); fill.position.set(1, 0.7, 0.5); s.add(fill);
  const cam = new THREE.PerspectiveCamera(24, W / H, R / 50, R * 30); cam.up.set(0, 0, 1);
  const v = new THREE.Vector3(...st.view).normalize();
  cam.position.copy(c.clone().add(v.multiplyScalar(R / Math.sin(THREE.MathUtils.degToRad(12)) * 0.9)));
  cam.lookAt(c); cam.updateMatrixWorld(); cam.updateProjectionMatrix();
  const head = new THREE.DirectionalLight(0xffffff, 1.3); head.position.copy(cam.position).sub(c); s.add(head);
  r.render(s, cam);
  const cv = document.createElement("canvas"); cv.width = W; cv.height = H + 70;
  const x = cv.getContext("2d");
  x.fillStyle = "#fcfcfb"; x.fillRect(0, 0, cv.width, cv.height);
  x.drawImage(r.domElement, 0, 70);
  const px = (p) => { const q = new THREE.Vector3(...p).project(cam); return [(q.x + 1) / 2 * W, (1 - q.y) / 2 * H + 70]; };
  x.fillStyle = "#0b0b0b"; x.font = "600 30px system-ui, sans-serif"; x.fillText(st.title, 28, 46);
  const arrowAt = (a, b, color) => {
    const [x0, y0] = px(a), [x1, y1] = px(b), t = Math.atan2(y1 - y0, x1 - x0);
    x.strokeStyle = color; x.fillStyle = color; x.lineWidth = 4; x.beginPath(); x.moveTo(x0, y0); x.lineTo(x1 - 14 * Math.cos(t), y1 - 14 * Math.sin(t)); x.stroke();
    x.beginPath(); x.moveTo(x1, y1); x.lineTo(x1 - 22 * Math.cos(t - 0.4), y1 - 22 * Math.sin(t - 0.4)); x.lineTo(x1 - 22 * Math.cos(t + 0.4), y1 - 22 * Math.sin(t + 0.4)); x.closePath(); x.fill();
    return [x0, y0];
  };
  (st.arrows || []).forEach(([a, b], i) => {
    const [x0, y0] = arrowAt(a, b, "#0b0b0b");
    const t = (st.arrow_labels || [])[i];
    if (t) { x.font = "22px system-ui, sans-serif"; const w = x.measureText(t).width; x.fillStyle = "rgba(252,252,251,.9)"; x.fillRect(x0 - w / 2 - 6, y0 - 38, w + 12, 30); x.fillStyle = "#0b0b0b"; x.fillText(t, x0 - w / 2, y0 - 16); }
  });
  for (const [text, p, [dx, dy]] of st.labels) {
    const [ax, ay] = px(p), lx = ax + dx, ly = ay + dy, lines = text.split("\n");
    x.font = "22px system-ui, sans-serif";
    const w = Math.max(...lines.map((l) => x.measureText(l).width)), right = dx < 0;
    const tx = Math.min(Math.max(right ? lx - w - 8 : lx + 8, 12), W - w - 14);
    x.strokeStyle = "#52514e"; x.lineWidth = 1.6; x.beginPath(); x.moveTo(ax, ay); x.lineTo(lx, ly); x.stroke();
    x.fillStyle = "#0b0b0b"; x.beginPath(); x.arc(ax, ay, 4.5, 0, 2 * Math.PI); x.fill();
    const ty = Math.min(ly, H + 70 - 28 * lines.length);
    x.fillStyle = "rgba(252,252,251,.92)"; x.fillRect(tx - 6, ty - 18, w + 12, 28 * lines.length + 8);
    x.fillStyle = "#0b0b0b"; lines.forEach((l, i) => x.fillText(l, tx, ty + 4 + 28 * i));
  }
  out[st.id] = cv.toDataURL("image/png");
}
window.__shots = out;
</script></body></html>
"""


# ------------------------------------------------------------------ main
class Geo:
    def __init__(self, d: Path):
        self.rep = json.loads((d / "mould.json").read_text())
        self.master, self.frame, self.fin = load(d / "master-quadrant.stl"), load(d / "frame.stl"), load(d / "fin.stl")
        self.core, self.jacket = load(d / "preview/silicone-core.stl"), load(d / "preview/silicone-jacket.stl")
        self.finx, self.finy = load(d / "preview/fin-x.stl"), load(d / "preview/fin-y.stl")
        z = self.rep["z"]
        self.zb, self.zt, self.z_l = z["rear_with_allowance"], z["front"], self.rep["frame_step_z"]["wide_from"]
        self.hw = self.master.bounding_box()[3]
        self.z_mid = 0.5 * (self.zb + self.z_l)
        self.s_plate = diag(self.master).bounds[2]
        self.s_body = gusset(self)[0, 0]
        rear = to_poly(self.master.slice(self.zb + 0.3))
        self.r_open = 0.5 * (np.hypot(*rear.exterior.coords.xy).min() + np.hypot(*rear.exterior.coords.xy).max()) if rear.geom_type == "Polygon" else 40.0
        rb = to_poly(self.frame.slice(self.zb + 0.5)).bounds
        self.wx = rb[2] - 9
        self.weight_pt = [self.wx, 0.4 * self.wx, self.zt - self.zb + 18]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mould", type=Path, help="output dir of simple_mould.py")
    ap.add_argument("-o", "--out", type=Path, default=ROOT / "docs/mould")
    ap.add_argument("--no-3d", action="store_true", help="only the 2D sections")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    g = Geo(a.mould)
    plan_figure(g, a.out / "step2-split-plan.png")
    fin_figure(g, a.out / "step2-fin.png")
    silicone_section(g, a.out / "step4-pour-silicone-section.png")
    release_section(g, a.out / "step5-demould-section.png")
    epoxy_section(g, a.out / "step7-pour-epoxy-section.png")
    if not a.no_3d:
        render_3d(g, a.out)


if __name__ == "__main__":
    main()
