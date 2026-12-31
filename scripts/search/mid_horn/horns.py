"""Mid horns around a real cone: straight, grooved or folded, with an optional chamber, choke and plug. Millimetres."""
import sys
from pathlib import Path as P
sys.path.insert(0, str(P(__file__).resolve().parent.parent / "shape_probes"))
import numpy as np
from matplotlib.path import Path
from scipy.spatial import cKDTree
from axibem import Outline
from folded import law
from geometry import lip

MIN_PASSAGE = 7.0
BOX = 150          # cabinet behind the driver's flange


def dense(pts):
    return np.concatenate([np.linspace(p[:2], q[:2], max(2, int(np.hypot(p[0] - q[0], p[1] - q[1]) / 1.5) + 1)) for p, q in zip(pts[:-1], pts[1:])])


def front(d, chamber, choke, top, h):
    """The cone, its rim and the chamber up to the choke. The chamber's roof is at z = top."""
    z0 = top - chamber
    r1 = d.a + 8
    p = [(0, z0 - d.dish, h, "cone"), (d.cap, z0 - d.dish, h, "cone"), (d.a, z0, h, "cone"), (r1, z0, h, "wall")]
    if chamber > 0:
        hc = min(h, max(4, chamber / 2))
        p += [(r1, top, hc, "wall")]
    p += [(choke, top, min(h, choke / 4), "wall")] if choke < r1 - .5 else []
    return p, z0


def plug(d, z0, gap, rp, nose, body, h):
    """A bullet at a constant `gap` from the cone, rim radius rp, tip at z = nose."""
    zr = lambda r: z0 - d.dish * (1 - np.clip((r - d.cap) / (d.a - d.cap), 0, 1)) + gap
    rim = float(zr(rp))
    if nose < rim + 10:
        raise ValueError("plug has no height")
    t = np.linspace(0, 1, 10)
    fr = [(rp * np.sqrt(max(0, 1 - s**2)), rim + 2 + (nose - rim - 2) * s) for s in t][::-1]
    pts = [(r, z) for r, z in fr] + [(rp, rim)] + ([(d.cap, float(zr(d.cap)))] if rp > d.cap else []) + [(0, z0 - d.dish + gap)]
    dn, db = dense(pts), dense(body)
    if Path([p[:2] for p in body]).contains_points(dn[dn[:, 0] > .1]).any():
        raise ValueError("plug meets a wall")
    w = cKDTree(db).query(dn)[0].min()
    if w < MIN_PASSAGE - .5:
        raise ValueError("passage too narrow")
    hp = min(h, max(4., w))
    return [(r, z, hp, "plug") for r, z in pts], w


def straight(d, depth, mouth, T, bumps, roll, chamber=0, choke=None, plg=None, groove=0, sigma=1., fmax=4500, pitch=12, fill=.62):
    """depth: driver flange to mouth plane. `groove`: greatest groove depth, 0 for smooth walls."""
    h = 343e3 / fmax / 7
    r1 = d.a + 8
    choke = r1 if choke is None else choke
    L = depth - chamber
    rf = law(2 * choke, mouth, L, T, bumps)
    s_ = np.linspace(0, L, 60)
    if rf(s_).min() < .9 * choke or rf(s_).max() > d.outer / 2 - 6:
        raise ValueError("wall out of bounds")
    pts, z0 = front(d, chamber, choke, -L, h)
    R = float(rf(L))
    if groove:
        x, w, far = 6., pitch * fill, 0
        while x + pitch < L - 12:
            r = float(rf(x + w / 2)); g = min(groove, r * (np.sqrt(1 + sigma / fill) - 1), d.outer / 2 - 5 - r)
            if g > 2:
                hg = max(3.5, g / 3)
                pts += [(float(rf(x)), x - L, 4, "horn"), (r + g, x - L, hg, "groove"), (r + g, x + w - L, hg, "groove"), (float(rf(x + w)), x + w - L, 4, "groove")]
                far = max(far, r + g)
            x += pitch
        pts += [(float(rf(s)), s - L, h, "horn") for s in np.linspace(x, L, 3)]
        for a, b in zip(pts[:-1], pts[1:]):
            assert a != b
    else:
        pts += [(float(rf(s)), s - L, h, "horn") for s in np.linspace(0, L, 20)[1:]]
    ro = d.outer / 2
    roll = min(roll, ro - R - .5)
    pts += lip(R, 0, roll, h) + [(ro, -roll, h, "body"), (ro, z0 - BOX, 2.5 * h, "body"), (0, z0 - BOX, 2.5 * h, "body")]
    o = Outline().loop(pts)
    info = dict(depth=depth, path=L, width=float("nan"), mouth=2 * R)
    if plg:
        q, info["width"] = plug(d, z0, plg["gap"], plg["rim"] * (d.a - 3), z0 + plg["nose"] * depth, pts, h)
        o.loop(q)
    b = o.done(wall_loss=("groove", "horn") if groove else ())
    b.front = 0.; b.outline = [np.array([p[:2] for p in pts])] + ([np.array([p[:2] for p in q])] if plg else [])
    return b, info


def folded(d, depth, mouth, T, bumps, roll, path, turn=1., turn2=1., chamber=8, choke=40, plg=None, wall=4, fmax=4500):
    """Up a centre tube, back down an annulus in a cup, forward to the mouth; the chamber sits under the lower turn."""
    h = 343e3 / fmax / 7
    rf = law(2 * choke, mouth, path, T, bumps)
    S = lambda s: np.pi * rf(s) ** 2
    H = path / 3
    zt = np.linspace(0, H, 11)
    r1 = rf(zt)
    r2 = np.sqrt(S(2 * H - zt) / np.pi + (r1 + wall) ** 2); o2 = r2 + wall
    r3 = np.sqrt(S(2 * H + zt) / np.pi + o2**2)
    g1 = turn * float(S(H)) / (2 * np.pi * (r1[-1] + wall / 2)); g2 = turn2 * float(S(2 * H)) / (2 * np.pi * (r2[0] + wall / 2))
    ztop, top = H + g1 + wall, -g2 - 6
    ro = d.outer / 2
    if ztop - top + chamber > depth or r3.max() + 5 > ro or min(g1, g2, (r2 - r1).min() - wall, (r3 - o2).min()) < MIN_PASSAGE:
        raise ValueError("does not fit")
    ha = min(h, max(4., (r2 - r1).min() / 2.5))
    pts, z0 = front(d, chamber, choke, top, h)
    pts += [(float(r), float(z), min(h, choke / 4), "horn") for r, z in zip(r1, zt)]
    pts += [(r1[-1] + wall, H, 4, "horn")] + [(r + wall, z, ha, "horn") for r, z in zip(r1[::-1][1:], zt[::-1][1:])]
    pts += [(r1[0] + wall, -g2, ha, "horn"), (r3[0], -g2, h, "horn")] + [(r, z, h, "horn") for r, z in zip(r3, zt)] + [(r3[-1], ztop, h, "horn")]
    roll = min(roll, ro - r3[-1] - .5)
    pts += lip(r3[-1], ztop, roll, h) + [(ro, ztop - roll, h, "body"), (ro, z0 - BOX, 2.5 * h, "body"), (0, z0 - BOX, 2.5 * h, "body")]
    cup = [(0, ztop, h, "cup"), (o2[-1], ztop, h, "cup")] + [(r, z, h, "cup") for r, z in zip(o2[::-1], zt[::-1])]
    cup += [(r2[0], 0, 4, "cup")] + [(r, z, ha, "cup") for r, z in zip(r2[1:], zt[1:])] + [(r2[-1], H + g1, ha, "cup"), (0, H + g1, ha, "cup")]
    o = Outline().loop(pts).loop(cup)
    info = dict(depth=ztop - z0, path=path + g2 + 6, width=float("nan"), mouth=2 * float(r3[-1]))
    out = [pts, cup]
    if plg:
        q, info["width"] = plug(d, z0, plg["gap"], plg["rim"] * (d.a - 3), z0 + plg["nose"] * (H * .8 - z0), pts, h)
        o.loop(q); out.append(q)
    b = o.done()
    b.front = ztop * 1e-3; b.outline = [np.array([p[:2] for p in q]) for q in out]
    return b, info


def direct(d, fmax=4500):
    """The control: the same driver flush in the same cabinet front."""
    h = 343e3 / fmax / 7
    pts, z0 = front(d, 0, 1e9, 0, h)
    ro = d.outer / 2
    pts += lip(ro - 20, 0, 20, h) + [(ro, -BOX, 2.5 * h, "body"), (0, -BOX, 2.5 * h, "body")]
    b = Outline().loop(pts).done(); b.front = 0.; b.outline = [np.array([p[:2] for p in pts])]
    return b, dict(depth=0, path=0, width=float("nan"), mouth=0)
