"""Cone horns with a free throat, with or without a plug, for bands that reach the chamber's own modes. Millimetres.

One family covers the usual layouts. The wall's lip may reach in over the cone, so its opening is a full bore, a choke or
the outside of a ring slot. The plug follows the cone at a constant gap, then tapers to a nose. The horn's area law counts
the air only: the wall moves out by whatever the plug takes, so a plug never chokes the horn by accident."""
import sys
from pathlib import Path as P
sys.path.insert(0, str(P(__file__).resolve().parent.parent / "mid_horn"))
import numpy as np
from matplotlib.path import Path
from scipy.spatial import cKDTree
from horns import BOX, dense, direct
from study import ANG, level
from sweep import solve
from axibem import C0, Outline
from folded import law
from geometry import lip

MIN = 6.0                       # narrowest passage
NK = dict(none=6, plug=10, wavy=9)      # knobs. wavy: no plug, but a wall free to bulge and pinch in three places


def dims(d, depth, x, arm):
    r1 = d.a + 8
    k = dict(mouth=d.outer * (.5 + .46 * x[0]), T=.1 + 1.7 * x[1], roll=6 + 40 * x[2] ** 2, lip=r1 * (.35 + .65 * min(1, x[3] / .9)),
             lip_gap=MIN + 40 * x[4] ** 1.5, rim_gap=MIN + 26 * x[5] ** 1.5)
    if arm == "wavy": k["bumps"] = tuple(.6 * (float(q) - .5) for q in x[6:9])
    if arm == "plug": k.update(rp=k["lip"] * (.25 + .7 * x[6]), gap=MIN + 9 * x[7], nose=.1 + .9 * x[8], blunt=1 + 3 * x[9])
    return k


def horn(d, depth, k, fmax):
    """k: dims(); a plug if it has `rp`. Raises ValueError when it cannot be built."""
    h = 343e3 / fmax / 7
    z0, r1, ro = -depth, d.a + 8, d.outer / 2
    zc = lambda r: z0 - d.dish * (1 - np.clip((np.asarray(r, float) - d.cap) / (d.a - d.cap), 0, 1))
    fine = lambda w: min(h, max(4., 1.1 * w))
    zl = float(zc(k["lip"])) + k["lip_gap"]
    if zl > -.35 * depth: raise ValueError("no horn left")
    rp = lambda z: np.zeros_like(np.asarray(z, float))
    if "rp" in k:
        ze = float(zc(k["rp"])) + k["gap"]; zn = ze + 8 + k["nose"] * (-ze - 8)
        rp = lambda z: k["rp"] * (1 - np.clip((np.asarray(z, float) - ze) / (zn - ze), 0, 1) ** k["blunt"])
    a0 = np.sqrt(k["lip"] ** 2 - float(rp(zl)) ** 2)
    if k["mouth"] / 2 < 1.15 * a0: raise ValueError("no flare")
    s = np.linspace(0, -zl, 24); rw = np.sqrt(law(2 * a0, k["mouth"], -zl, k["T"], k.get("bumps", (0, 0, 0)))(s) ** 2 + rp(zl + s) ** 2)
    if rw.max() > ro - 6 or ("bumps" in k and rw.min() < .85 * k["lip"]): raise ValueError("wall out of bounds")
    hc = fine(min(k["lip_gap"], k["rim_gap"], k.get("gap", 99)))
    pts = [(0, z0 - d.dish, hc, "cone"), (d.cap, z0 - d.dish, hc, "cone"), (d.a, z0, hc, "cone"), (r1, z0, hc, "wall")]
    if k["lip"] < r1 - 1:
        pts += [(r1, z0 + k["rim_gap"], hc, "wall"), (k["lip"], zl, hc, "wall")]
    elif zl > z0 + 1: pts += [(r1, zl, hc, "wall")]
    pts += [(float(r), float(zl + q), min(h, max(hc, float(r) / 5)), "horn") for r, q in zip(rw[1:], s[1:])]
    roll = min(k["roll"], ro - rw[-1] - .5)
    pts += lip(float(rw[-1]), 0, roll, h) + [(ro, -roll, h, "body"), (ro, z0 - BOX, 2.5 * h, "body"), (0, z0 - BOX, 2.5 * h, "body")]
    poly = np.array([p[:2] for p in pts]); o = Outline().loop(pts); outline = [poly]; width = float("nan")
    if "rp" in k:
        z = np.linspace(ze, zn, 14)[::-1]
        q = [(float(r), float(v)) for r, v in zip(rp(z), z)] + ([(d.cap, float(zc(d.cap)) + k["gap"])] if k["rp"] > d.cap else []) + [(0, z0 - d.dish + k["gap"])]
        dn = dense(q)
        if Path(poly).contains_points(dn[dn[:, 0] > .1]).any(): raise ValueError("plug meets a wall")
        width = float(cKDTree(dense(pts)).query(dn)[0].min())
        if width < MIN - .8: raise ValueError("passage too narrow")
        hp = fine(width); o.loop([(r, v, hp, "plug") for r, v in q]); outline.append(np.array(q))
    b = o.done(); b.front = 0.; b.outline = outline; b.width = width
    return b


def fgrid(lo, hi, n=22): return np.linspace(lo, hi, n)


def measure(b, d, lo, hi, n=22):
    """What a band from lo to hi needs. `win` is the mean power over 0-30 degrees, so one on-axis null cannot decide it."""
    fs = fgrid(lo, hi, n); r = solve(b, d, fs); lv = level(r["p"])
    win = 10 * np.log10(np.mean(10 ** (lv[:, :5] / 10), 1))
    fb = np.geomspace(lo, hi, 40); I = lambda y: np.interp(fb, fs, y)
    w = I(win); u = np.log(fb / np.sqrt(lo * hi)); trend = np.polyval(np.polyfit(u, w, 2), u)
    m30, m45 = I(lv[:, 4] - lv[:, 0]), I(lv[:, 6] - lv[:, 0]); c = fb > 900
    ph = np.unwrap(np.angle(r["p"][:, 0])); gd = -np.gradient(ph, 2 * np.pi * fs) * C0 * 1e3
    v = (fs > 1.5 * lo) & (fs < .95 * hi); q = np.log(fs[v])
    m = dict(ripple=float(np.sqrt(np.mean((w - trend) ** 2))), low=float(w[fb < 1.4 * lo].mean()), top=float(w[fb > hi / 1.4].mean()), sens=float(w.mean()), dip=float((w - trend).min()), tilt=float(np.ptp(w)),
             pat=float(np.sqrt(np.mean((m45[c] + 6) ** 2 + (m30[c] + 2.7) ** 2) / 2)), gd_dev=float(np.sqrt(np.mean((gd[v] - np.polyval(np.polyfit(q, gd[v], 1), q)) ** 2))))
    m["J"] = m["ripple"] + m["pat"] - .25 * (m["low"] + m["top"]) + 50 + .3 * max(0, m["tilt"] - 8) + m["gd_dev"] / 40
    return m, dict(f=fs, lv=lv, win=win, v=r["v"])


def cma(fun, n, evals, seed, lam=10):
    """A small CMA-ES on [0, 1]^n. fun returns None for a horn that cannot be built; those are redrawn and cost nothing."""
    g = np.random.default_rng(seed); x0 = []
    while len(x0) < max(3 * lam, evals // 6):          # a random look first
        x = g.random(n); j = fun(x)
        if j is not None: x0.append((j, x))
    x0.sort(key=lambda t: t[0]); best = x0[0]; used = len(x0)
    mu = lam // 2; w = np.log(mu + .5) - np.log(np.arange(1, mu + 1)); w /= w.sum(); me = 1 / (w ** 2).sum()
    cs = (me + 2) / (n + me + 5); ds = 1 + cs; cc = (4 + me / n) / (n + 4 + 2 * me / n); c1 = 2 / ((n + 1.3) ** 2 + me); cm = min(1 - c1, 2 * (me - 2 + 1 / me) / ((n + 2) ** 2 + me))
    m, s, C, ps, pc, en = best[1].copy(), .18, np.eye(n), np.zeros(n), np.zeros(n), np.sqrt(n) * (1 - 1 / (4 * n))
    while used < evals:
        D, B = np.linalg.eigh(C); D = np.sqrt(np.maximum(D, 1e-12)); pop = []; tries = 0
        while len(pop) < lam:
            y = B @ (D * g.normal(size=n)); x = np.clip(m + s * y, 0, 1); tries += 1
            if tries > 400: s *= .7; tries = 0
            j = fun(x)
            if j is not None: pop.append((j, x))
        used += lam; pop.sort(key=lambda t: t[0])
        if pop[0][0] < best[0]: best = pop[0]
        Y = np.array([(p[1] - m) / s for p in pop[:mu]]); dy = w @ Y; m = m + s * dy
        ps = (1 - cs) * ps + np.sqrt(cs * (2 - cs) * me) * (B @ ((B.T @ dy) / D)); hs = np.linalg.norm(ps) < 1.6 * en
        pc = (1 - cc) * pc + hs * np.sqrt(cc * (2 - cc) * me) * dy
        C = (1 - c1 - cm) * C + c1 * np.outer(pc, pc) + cm * (Y.T * w) @ Y; s *= np.exp(cs / ds * (np.linalg.norm(ps) / en - 1)); s = min(s, .3)
    return best
