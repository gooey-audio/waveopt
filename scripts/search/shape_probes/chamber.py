"""Probe 3: a chamber and a choke in front of a cone, as an acoustic low-pass for the driver's own harmonics.

A crossover cannot remove harmonics the driver makes after it. A chamber can. First order, as in tools/acoustic-probes:
at equal level the n-th harmonic changes by G(nf) - n G(f) dB against the same cone flush in a flat cabinet front, split
here into loading, -(n-1) G(f), and filtering, G(nf) - G(f). Same cone, cabinet and mouth throughout.
"""
import json, sys
import numpy as np
from axibem import *
from geometry import lip
from folded import law

SD = 60.0           # cone radius, mm (a 6 in driver)
DISH = 22.0         # cone depth


def body(choke, chamber, depth, mouth=300, T=.7, bumps=(0, 0, 0), plug=0.0, fmax=4800, back=120, outer=165, direct=False):
    """Cone, a chamber `chamber` mm high in front of its rim, a hole of radius `choke`, then the horn.

    `plug` in 0..1 fills the cone's dish with a bullet carried by the choke plate (a separate body)."""
    h = 343e3 / fmax / 7
    z0 = 0.0
    pts = [(0, z0 - DISH, h, "cone"), (SD, z0, h, "cone")]
    if direct:
        pts += lip(outer - 10, z0, 10, h) if False else [(outer - 10, z0, h, "body")] + lip(outer - 10, z0, 10, h)
        pts += [(outer, z0 - DISH - back, 2 * h, "body"), (0, z0 - DISH - back, 2 * h, "body")]
        return Outline().loop(pts).done(), dict(depth=0, volume=0)
    z1 = z0 + chamber
    r1 = SD + 2
    pts += [(r1, z0, h, "wall"), (r1, z1, h, "wall")]
    rf = law(2 * choke, mouth, depth, T, bumps)
    hc = min(h, choke / 3)
    if choke < r1 - 1:
        pts += [(choke, z1, hc, "wall")]
    pts += [(float(rf(s)), z1 + s, min(h, max(hc, float(rf(s)) / 4)), "horn") for s in np.linspace(0, depth, 16)[1:]]
    R = float(rf(depth))
    ro = max(outer, R + 8)
    pts += lip(R, z1 + depth, 8, h) + [(ro, pts[-1][1] if False else z1 + depth - 8, h, "body")]
    pts += [(ro, z0 - DISH - back, 2 * h, "body"), (0, z0 - DISH - back, 2 * h, "body")]
    o = Outline().loop(pts)
    if plug > 0:
        # A bullet: rear cone parallel to the diaphragm, front ogive through the choke.
        gap = max(4.0, chamber)
        rp = plug * (SD - 4)
        zr = lambda r: -DISH * (1 - r / SD) + gap
        nose = z1 + .35 * depth
        q = np.linspace(0, 1, 8)
        rim = float(zr(rp))
        front = [(rp * np.sqrt(np.maximum(1 - t**2, 0)) if t < 1 else 0, rim + 2 + (nose - rim - 2) * t) for t in q][::-1]
        # elements no larger than the passage they line
        from scipy.spatial import cKDTree
        wall_ = np.concatenate([np.linspace(p[:2], q_[:2], 12) for p, q_ in zip(pts[:-1], pts[1:])])
        tree = cKDTree(wall_)
        width = float(min(tree.query(np.linspace(p, q_, 8))[0].min() for p, q_ in zip(front[1:-1], front[2:])))
        if width < 5 or nose > z1 + depth:
            raise ValueError("passage narrower than 5 mm")
        hc = min(hc, max(2.5, width))
        pts = [(p[0], p[1], min(p[2], hc) if z1 - 2 <= p[1] <= z1 + .3 * depth or p[3] == "wall" else p[2], p[3]) for p in pts]
        o = Outline().loop(pts)
        o.loop([(a, b, hc, "plug") for a, b in front] + [(rp, rim, hc, "plug"), (0, float(zr(0)), hc, "plug")])
    return o.done(), dict(depth=chamber + depth)


FB = np.geomspace(300, 1500, 15)      # the band it plays


def gains(b, fs, deg=0):
    v = b.drive("cone", True)
    U = b.flow(v)
    return np.array([20 * np.log10(abs(b.solve(f, [v]).far(deg)[0, 0]) / (RHO * f * U)) for f in fs])


def grid():
    """Frequencies that serve the fundamentals and their 2nd and 3rd harmonics."""
    return np.geomspace(300, 4500, 34)


def harmonics(fg, G, G0, fs=FB):
    g = lambda f, A: np.interp(np.log(f), np.log(fg), A)
    d = {}
    for n in (2, 3):
        load = -(n - 1) * (g(fs, G) - g(fs, G0))
        filt = (g(n * fs, G) - g(fs, G)) - (g(n * fs, G0) - g(fs, G0))
        d[n] = dict(total=load + filt, load=load, filt=filt)
    return d


def build(x, fine=1.0):
    """x in [0,1]^9 -> choke radius, chamber height, horn depth, flare, plug."""
    choke = 18 + 42 * x[0]; ch = 4 + 36 * x[1] ** 1.5; depth = 100 + 60 * x[2]
    plug = 0 if x[7] < .35 else .4 + .6 * x[8]
    b, i = body(choke, ch, depth, mouth=230 + 80 * x[3], T=.2 + 1.6 * x[4], bumps=[.5 * (x[5] - .5), .5 * (x[6] - .5), 0], plug=plug, fmax=4800 * fine)
    return b, dict(choke=choke, chamber=ch, horn=depth, plug=plug, mouth=230 + 80 * x[3])


def score(fg, G, G0):
    H = harmonics(fg, G, G0)
    g = np.interp(np.log(FB), np.log(fg), G)
    x = np.log(FB / 700)
    rip = float(np.sqrt(np.mean((g - np.polyval(np.polyfit(x, g, 2), x)) ** 2)))
    m = {f"h{n}_{k}": v.tolist() for n in H for k, v in H[n].items()}
    h2, h3 = H[2]["total"], H[3]["total"]
    # mean reduction, its worst point, and a response an equaliser can live with
    J = h2.mean() + .5 * h3.mean() + .3 * max(h2.max(), 0) + 1.5 * max(0, rip - 2) + .5 * max(0, 8 - g.min())
    return dict(J=float(J), ripple=rip, gmin=float(g.min()), gmean=float(g.mean()), h2=float(h2.mean()), h3=float(h3.mean()), **m)


if __name__ == "__main__":
    fg = grid()
    b0, _ = body(0, 0, 0, direct=True)
    G0 = gains(b0, fg)
    out = dict(f=fg.tolist(), direct=G0.tolist(), fb=FB.tolist(), rows=[])
    for arm, evals in (("open", 60), ("chamber", 170)):
        rng = np.random.default_rng(5); best = None; n = 0; sig = .2
        while n < evals:
            x = rng.random(9) if best is None or n < evals // 3 else np.clip(np.array(best["x"]) + sig * rng.normal(size=9) * (rng.random(9) < .5), 0, 1)
            if arm == "open":     # the control: the cone opens straight into the horn
                x[0], x[1], x[7] = 1, 0, 0
            try:
                b, i = build(x)
            except ValueError:
                continue
            n += 1
            G = gains(b, fg)
            r = dict(arm=arm, x=x.tolist(), G=G.tolist(), **i, **score(fg, G, G0))
            out["rows"].append(r)
            if best is None or r["J"] < best["J"]:
                best = r; sig = min(.25, sig * 1.2)
                print(arm, n, {k: round(r[k], 1) for k in ("J", "h2", "h3", "ripple", "gmin", "gmean", "choke", "chamber", "horn", "plug", "mouth")}, flush=True)
            else:
                sig = max(.03, sig * .97)
        b, i = build(np.array(best["x"]), fine=1.7)
        fc = np.geomspace(300, 4500, 60)
        g0 = gains(body(0, 0, 0, direct=True, fmax=8000)[0], fc)
        G = gains(b, fc)
        out[arm] = dict(x=best["x"], f=fc.tolist(), G=G.tolist(), G0=g0.tolist(), search=best, **i, **score(fc, G, g0))
        print("fine mesh, denser frequencies", arm, {k: round(out[arm][k], 1) for k in ("J", "h2", "h3", "ripple", "gmin", "gmean")}, flush=True)
    json.dump(out, open("../../../runs/shape-probes/chamber.json", "w"))
