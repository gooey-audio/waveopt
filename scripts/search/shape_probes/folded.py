"""Probe 1: how much depth can a band-limited mid horn give up by folding, and where does the fold stop it?

A re-entrant horn: up a centre tube, back down an annulus inside a cup, forward again to the mouth, with the
area law of a straight horn of the same path length. Compared with that straight horn at equal volume velocity.
"""
import json, sys
import numpy as np
from axibem import *
from geometry import expo_radius, horn, lip


def law(throat, mouth, path, T, bumps):
    f = expo_radius(throat, mouth, path, T)
    return lambda s: f(s) * np.exp(sum(b * np.maximum(1 - ((np.asarray(s) / path - c) / .25) ** 2, 0) ** 2 for b, c in zip(bumps, (.25, .5, .75))))


def folded(throat=50, mouth=300, path=330, wall=4, T=.7, fmax=3000, turn=1.0, turn2=None, round_=0.0, outer=10, back=40, bumps=(0, 0, 0)):
    rf = law(throat, mouth, path, T, bumps)
    turn2 = turn if turn2 is None else turn2
    S = lambda s: np.pi * rf(s) ** 2
    H = path / 3
    h = 343e3 / fmax / 8
    n = 12
    x = np.linspace(0, H, n + 1)
    r1 = rf(x)                                    # tube wall, up
    zt = x
    i2 = lambda z: np.interp(z, zt, r1) + wall    # tube outside
    # annulus 1, running down: path H at the top to 2H at the bottom
    r2 = np.sqrt(S(2 * H - zt) / np.pi + i2(zt) ** 2)       # inside of the cup's skirt at height z
    o2 = r2 + wall
    r3 = np.sqrt(S(2 * H + zt) / np.pi + o2 ** 2)           # outer bell
    g1 = turn * float(S(H)) / (2 * np.pi * (r1[-1] + wall / 2))   # gap over the tube rim
    g2 = turn2 * float(S(2 * H)) / (2 * np.pi * (r2[0] + wall / 2))  # gap under the skirt
    zc = H + g1                                   # cup roof, inside
    zb = -g2                                      # floor of the lower turn
    ht = min(h, throat / 8)
    hh = lambda *w: min(h, max(3.0, min(w) / 2.5))
    ha = hh(r2[-1] - r1[-1])
    # Base, tube and bell. The throat piston sits at z = 0; the base floor at zb.
    pts = [(0, 0, ht, "piston"), (throat / 2, 0, ht, "piston")]
    pts += [(r, z, min(h, max(ht, r / 4)), "horn") for r, z in zip(r1[1:], zt[1:])]
    pts += [(r1[-1] + wall, H, 3, "horn")]
    pts += [(r + wall, z, ha, "horn") for r, z in zip(r1[::-1][1:], zt[::-1][1:])]
    pts += [(r1[0] + wall, zb, ha, "horn")]
    c = round_ * g2                               # rounded outer corner in the lower turn
    if c > 1:
        a = np.linspace(0, np.pi / 2, 5)
        pts += [(r3[0] - c + c * np.sin(t), zb + c - c * np.cos(t), h, "horn") for t in a]
    else:
        pts += [(r3[0], zb, h, "horn")]
    pts += [(r, z, h, "horn") for r, z in zip(r3, zt)]
    if zc + wall > H:                             # carry the bell on to the cup's top face
        pts += [(r3[-1], zc + wall, h, "horn")]
    ztop = zc + wall
    pts += lip(r3[-1], ztop, outer, h) + [(r3[-1] + outer, zb - back, 1.5 * h, "body"), (0, zb - back, 2 * h, "body")]
    # The cup, a floating body: roof top from the axis, out, down the skirt, up its inside, roof.
    cup = [(0, ztop, h, "cup"), (o2[-1], ztop, h, "cup")]
    cup += [(r, z, h, "cup") for r, z in zip(o2[::-1], zt[::-1])]
    cup += [(r2[0], 0, 3, "cup")]
    cup += [(r, z, ha, "cup") for r, z in zip(r2[1:], zt[1:])]
    c = round_ * g1
    if c > 1:
        a = np.linspace(0, np.pi / 2, 5)
        cup += [(r2[-1] - c + c * np.cos(t), zc - c + c * np.sin(t), ha, "cup") for t in a]
    else:
        cup += [(r2[-1], zc, ha, "cup")]
    cup += [(0, zc, ha, "cup")]
    b = Outline().loop(pts).loop(cup).done()
    return b, dict(depth=ztop - zb, outer=2 * r3[-1], gaps=[g1, g2], annuli=[float(r2[-1] - r1[-1] - wall), float(r3[0] - o2[0])], front=ztop)


BAND = np.geomspace(350, 2000, 26)
CHECK = np.geomspace(360, 1950, 41)


def measure(b, fs):
    v = b.drive("piston", True)
    G, off = [], []
    for f in fs:
        s = b.solve(f, [v])
        G.append(gain_db(s, deg=[0, 15, 30, 45, 60])[:])
    G = np.array(G)
    x = np.log(fs / 800)
    r = lambda g: float(np.sqrt(np.mean((g - np.polyval(np.polyfit(x, g, 2), x)) ** 2)))
    low = float(G[fs < 700, 0].mean())
    return dict(ripple=r(G[:, 0]), ripple30=r(G[:, 2]), low=low, mean=float(G[:, 0].mean()), G=G.tolist(), f=list(fs))


def build(kind, x, depth, fmax=2500, throat=50, outer=330):
    """x in [0, 1]^8 -> body, or None when it does not fit the depth and the diameter."""
    T = .2 + 1.6 * x[0]
    bumps = [.5 * (q - .5) for q in x[1:4]]
    if kind == "straight":
        mouth = outer * (.6 + .4 * x[4])
        b, _ = horn(throat, mouth, depth, prof=law(throat, mouth, depth, T, bumps), fmax=fmax)
        return b, dict(depth=depth, outer=mouth, path=depth)
    path = depth * (1.4 + 1.2 * x[4]); mouth = outer * (.6 + .35 * x[5])
    try:
        b, i = folded(throat, mouth, path, T=T, bumps=bumps, turn=.5 + x[6], turn2=.5 + x[7], round_=.9 * (x[8] > .5), fmax=fmax)
    except ValueError:
        return None
    if i["depth"] > depth or i["outer"] > outer or min(i["annuli"]) < 5:
        return None
    return b, dict(path=path, **i)


def cost(m, want=9.0):
    """Smooth on and 30 degrees off axis, with the loading of a long horn at the bottom of the band."""
    return m["ripple"] + .5 * m["ripple30"] + .5 * max(0, want - m["low"])


def search(kind, depth, evals, seed):
    rng = np.random.default_rng(seed)
    dim = 9 if kind == "folded" else 5
    log, best = [], None
    tried = 0
    sig = .25
    while len(log) < evals and tried < 40 * evals:
        tried += 1
        if len(log) < evals // 3 or best is None:
            x = rng.random(dim)
        else:
            x = np.clip(np.array(best["x"]) + sig * rng.normal(size=dim) * (rng.random(dim) < .5), 0, 1)
        r = build(kind, x, depth)
        if r is None:
            continue
        m = measure(r[0], BAND)
        m.update(x=list(x), J=cost(m), **r[1])
        log.append(m)
        if best is None or m["J"] < best["J"]:
            best = m; sig = min(.3, sig * 1.3)
        else:
            sig = max(.03, sig * .96)
    return best, log


if __name__ == "__main__":
    kind, depth = sys.argv[1], float(sys.argv[2])
    evals = int(sys.argv[3]) if len(sys.argv) > 3 else 200
    best, log = min((search(kind, depth, evals, s) for s in (1, 2)), key=lambda r: r[0]["J"])
    b, i = build(kind, best["x"], depth, fmax=4500)
    c = measure(b, CHECK)
    c.update(x=best["x"], J=cost(c), kind=kind, limit=depth, J_search=best["J"], **i)
    c["wide"] = measure(b, np.geomspace(150, 4000, 50))
    json.dump(dict(best=c, n=2 * len(log), J=[m["J"] for m in log]), open(f"../../../runs/shape-probes/folded-{kind}-{depth:.0f}.json", "w"))
    print(kind, depth, {k: np.round(v, 2) for k, v in c.items() if k in ("ripple", "ripple30", "low", "mean", "J", "J_search", "path", "outer", "depth")})
