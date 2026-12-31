"""What each horn does with a real driver at 2.83 V: level, pattern, cone travel, the driver's harmonics, and timing."""
import json, sys, time
import numpy as np
from horns import *
from axibem import C0, PREF
from drivers import DRIVERS, RHO

ANG = np.arange(0, 91, 7.5)


def solve(b, d, fs):
    """fs -> per-frequency p at 1 m (rms, phase from the mouth plane), velocity, velocity per internal force."""
    c = b.drive("cone", True); out = dict(p=[], v=[], y=[], zr=[])
    for f in fs:
        s = b.solve(f, [c])
        zr = np.sum(b.area * b.n[:, 1] * (b.tag == "cone") * s.P[:, 0])
        v, y = d.velocity(f, zr)
        far = s.far(ANG)[:, 0] * np.exp(-1j * s.k * b.front * np.cos(np.radians(ANG)))
        out["p"].append(far * v); out["v"].append(v); out["y"].append(y); out["zr"].append(zr)
    return {k: np.array(v) for k, v in out.items()} | dict(f=np.array(fs))


def grid(d, n=13):
    """In-band frequencies, and what is above them up to three times the top."""
    lo, hi = d.band
    fb = np.geomspace(lo, hi, n)
    return np.r_[fb, np.geomspace(hi, 3 * hi, 9)[1:]]


def level(p):
    return 20 * np.log10(np.abs(p) / PREF)


def metrics(r, r0, d):
    """r0: the same driver in a flat front."""
    lo, hi = d.band
    f = r["f"]; fb = np.geomspace(lo, hi, 25); L = np.log
    I = lambda x, A: np.interp(L(x), L(f), A)
    lv = level(r["p"]); on = I(fb, lv[:, 0])
    x = L(fb / np.sqrt(lo * hi)); trend = np.polyval(np.polyfit(x, on, 2), x)
    xo = lambda q: np.abs(q["v"]) / (2 * np.pi * f) / np.abs(q["p"][:, 0])       # travel per pascal
    T = lambda q: 20 * np.log10(np.abs(q["y"] * q["p"][:, 0] / q["v"]))          # pressure per newton made in the driver
    dx = 20 * np.log10(xo(r) / xo(r0))
    h = {n: I(n * fb, T(r) - T(r0)) + n * I(fb, dx) for n in (2, 3)}
    # -6 dB full beamwidth
    def bw(row):
        g = row - row[0]; k = np.nonzero(g < -6)[0]
        return 180. if not len(k) else 2 * np.interp(6, -g[k[0] - 1:k[0] + 1], ANG[k[0] - 1:k[0] + 1])
    B = np.array([bw(q) for q in lv])
    th = np.radians(ANG); e = 10 ** (lv / 10)
    fc = np.geomspace(max(lo, .43 * hi), hi, 13)
    at45 = np.interp(L(fc), L(f), lv[:, 6] - lv[:, 0]); at30 = np.interp(L(fc), L(f), lv[:, 4] - lv[:, 0])
    return dict(ripple=float(np.sqrt(np.mean((on - trend) ** 2))), sens=float(on.mean()), low=float(I(np.geomspace(lo, 1.4 * lo, 5), lv[:, 0]).mean()),
                tilt=float(on.max() - on.min()), h2=float(h[2].mean()), h3=float(h[3].mean()), h2f=h[2].tolist(), h3f=h[3].tolist(), dx=float(I(np.geomspace(lo, 1.4 * lo, 5), dx).mean()),
                pat=float(np.sqrt(np.mean((at45 + 6) ** 2 + (at30 + 2.7) ** 2) / 2)), beam=[float(I(q, B)) for q in np.geomspace(lo, hi, 9)], fb=fb.tolist(),
                x105=float(np.max(I(fb, 20 * np.log10(xo(r))))))


def cost(m, pat=1.):
    """Even response, 90 degrees held over the upper octave and a half, output at the bottom, and clean harmonics."""
    return m["ripple"] + pat * m["pat"] - .25 * m["low"] + 25 + .06 * m["h2"] + .03 * m["h3"] + .3 * max(0, m["tilt"] - 8)


ARMS = dict(open=8, plug=12, groove=14, fold=15)


def build(arm, d, depth, x, fmax=4500):
    k = d.a / 83.7
    c = dict(mouth=d.outer * (.55 + .42 * x[0]), T=.2 + 1.6 * x[1], bumps=[.6 * (q - .5) for q in x[2:5]], roll=6 + 40 * x[5] ** 2, fmax=fmax)
    if arm == "open":
        return straight(d, depth, **c)
    c.update(chamber=2 + 28 * x[6] ** 1.5, choke=k * (34 + 56 * x[7]), plg=dict(gap=7 + 8 * x[8], rim=.35 + .65 * x[9], nose=.25 + .75 * x[10]) if x[11] > .2 else None)
    if arm == "fold":
        c["mouth"] = d.outer * (.5 + .42 * x[0])
        return folded(d, depth, path=depth * (.9 + 1.3 * x[12]), turn=.6 + x[13], turn2=.6 + x[14], **c)
    if arm == "groove":
        c.update(groove=6 + 34 * x[12], sigma=.3 + 2 * x[13])
    return straight(d, depth, **c)


def search(arm, d, depth, evals, seed=1, fmax=None):
    fmax = fmax or 2.2 * d.band[1]                 # the pass band decides; harmonics get a coarser look
    fs = grid(d); r0 = solve(direct(d, fmax)[0], d, fs)
    rng = np.random.default_rng(seed); n = ARMS[arm] if arm != "open" else 6
    best, log, sig, t0, miss = None, [], .2, time.time(), 0
    while len(log) < evals:
        x = rng.random(n) if best is None or len(log) < evals // 3 else np.clip(np.array(best["x"]) + sig * rng.normal(size=n) * (rng.random(n) < .45), 0, 1)
        try:
            b, i = build(arm, d, depth, x, fmax)
        except ValueError:
            miss += 1
            if miss > 20000: raise RuntimeError("nothing fits")
            continue
        m = metrics(solve(b, d, fs), r0, d); m.update(i, x=x.tolist(), J=cost(m)); log.append(m)
        if best is None or m["J"] < best["J"]:
            best = m; sig = min(.25, 1.25 * sig)
        else:
            sig = max(.03, .97 * sig)
    print(arm, depth, seed, "misses", miss, "%.1f s/eval" % ((time.time() - t0) / evals), {k: round(best[k], 1) for k in ("J", "ripple", "pat", "low", "sens", "h2", "h3", "dx", "tilt", "path", "mouth", "width")}, np.round(best["beam"]), flush=True)
    return best, log


if __name__ == "__main__":
    key, arm, depth, evals = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
    d = DRIVERS[key]
    runs = [search(arm, d, depth, evals, s) for s in (1, 2)]
    best = min((r[0] for r in runs), key=lambda m: m["J"])
    P(f"../../../runs/mid-horn/{key}-{arm}-{depth:.0f}.json").write_text(json.dumps(dict(driver=key, arm=arm, depth=depth, best=best, J=[[m["J"] for m in r[1]] for r in runs])))
