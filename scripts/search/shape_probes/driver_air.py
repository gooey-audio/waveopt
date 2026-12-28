"""Probe 4: where does a compression driver's 2nd harmonic come from as it plays louder, and can geometry move it?

The air's own 2nd harmonic is solved to second order (Westervelt): the linear field P1 drives a volume source
Q = 2 beta k^2 P1^2 / (rho c^2) at 2f everywhere in the passage and the horn. By reciprocity its far field is the integral of
Q times the field a distant source would make there, so every slice's share is known. Outside the mouth the axis
integral of weak spherical distortion is used. The compression chamber's gap modulation is added as a 2f source.
"""
import json, sys
import numpy as np
from axibem import *
from geometry import expo_radius, lip

BETA = 1.2
# name: exit dia, diaphragm area cm2, chamber height mm, slot area cm2, passage length mm. Typical sizes, not one product.
DRIVERS = {'1 in': (25.4, 16, .4, 1.6, 25), '1.4 in': (35.6, 45, .5, 4.5, 35), '2 in': (49, 82, .5, 8.2, 50)}


def profile(kind, a, b, L):
    if kind == "exponential":
        return expo_radius(2 * a, 2 * b, L, .7)
    if kind == "conical":
        return lambda x: a + (b - a) * np.asarray(x) / L
    if kind == "slow start":       # a long narrow throat, then a fast flare
        return lambda x: a + (b - a) * (np.asarray(x) / L) ** 2.2
    if kind == "OS":
        t = np.sqrt(b * b - a * a) / L
        return lambda x: np.sqrt(a * a + (np.asarray(x) * t) ** 2)
    if kind == "fast start":
        return lambda x: a + (b - a) * (1.6 * (np.asarray(x) / L) - .6 * (np.asarray(x) / L) ** 2)
    raise KeyError(kind)


def device(driver="1.4 in", kind="OS", L=150, mouth=300, slot=1.0, passage=None, snout="area", f2max=20000):
    ex, sd, h, sl, lp = DRIVERS[driver]
    lp = passage or lp
    a0, a1 = np.sqrt(sl * slot * 100 / np.pi), ex / 2
    hh = 343e3 / f2max / 6
    rp = (lambda x: np.sqrt(a0**2 + (a1**2 - a0**2) * np.asarray(x) / lp)) if snout == "area" else (lambda x: a0 + (a1 - a0) * np.minimum(1, np.asarray(x) / lp / snout))
    rh = profile(kind, a1, mouth / 2, L)
    r = lambda z: np.where(z < -L, rp(np.maximum(z + L + lp, 0)), rh(np.maximum(z + L, 0)))
    z = np.r_[np.linspace(-L - lp, -L, max(4, int(lp / hh)) + 1), np.linspace(-L, 0, int(L / hh * 1.3) + 1)[1:]]
    pts = [(0, z[0], hh, "piston"), (a0, z[0], hh, "piston")] + [(float(r(q)), q, hh * (1 if q < -L / 3 else 1.5), "horn") for q in z[1:]]
    R = mouth / 2
    pts += lip(R, 0, 10, 2 * hh) + [(R + 10, -60, 12, "body"), (R + 10, -L - lp - 20, 20, "body"), (0, -L - lp - 20, 20, "body")]
    b = Outline().loop(pts).done()
    return dict(body=b, r=r, L=L, lp=lp, sd=sd * 1e-4, h=h * 1e-3, z0=z[0])


def grid(d, k2, per=9):
    """Cells of the air inside: points (m), volumes (m3)."""
    dz = 2 * np.pi / k2 / per
    n = int(np.ceil((d["L"] + d["lp"]) * 1e-3 / dz))
    z = d["z0"] * 1e-3 * (1 - (np.arange(n) + .5) / n)
    h = -d["z0"] * 1e-3 / n
    P, W = [], []
    for zi in z:
        R = float(d["r"](zi * 1e3)) * 1e-3
        g, w = gauss(max(3, int(np.ceil(R / dz * 1.0)) + 1))
        r = R * (g + 1) / 2
        P.append(np.c_[r, np.full_like(r, zi)]); W.append(2 * np.pi * r * w * R / 2 * h)
    return np.concatenate(P), np.concatenate(W)


def harmonic(d, f, spl=100.0, split=True):
    """2nd harmonic at 1 m on axis as complex shares of the fundamental, at `spl` dB there."""
    b = d["body"]
    s1 = b.solve(f, [b.drive("piston", True)])
    win = lambda q: np.sqrt(np.mean(abs(q.far(np.arange(0, 31, 5))[:, 0]) ** 2))    # level in the 0-30 degree window
    a1 = win(s1)
    A = PREF * 10 ** (spl / 20) * np.sqrt(2)
    c = A / a1                                                  # piston velocity for that level
    k = s1.k
    s2 = b.incident(2 * f)
    pts, vol = grid(d, 2 * k)
    P1, phi = s1.at(pts)[:, 0] * c, s2.at(pts)[:, 0]
    K = RHO * C0**2
    dB = -(2 * BETA * k**2 / K) * P1**2 * phi * vol / (4 * np.pi)
    ins = pts[:, 1] * 1e3 < -d["L"]
    x = np.geomspace(.004, 1.0, 60)
    ax = s1.at(np.c_[np.full_like(x, 1e-6), x])[:, 0] * c * x * np.exp(1j * k * x)
    out = np.trapezoid(1j * BETA * k / (2 * K) * ax**2 / x, x)
    # Chamber: U1 leaves the slots; the diaphragm also compresses the gas in a gap h that moves with it.
    U1 = c * b.flow(b.drive("piston", True))
    p = s1.mean("piston")[0] * c
    w = 2 * np.pi * f
    eps = p / K
    Sx = (U1 + 1j * w * d["sd"] * d["h"] * eps) / (1j * w)
    U2 = 1j * 2 * w * (Sx * eps / 2 + d["sd"] * d["h"] * .2 * eps**2 / 2) - eps * U1 / 2
    s2d = b.solve(2 * f, [b.drive("piston", True)])
    ch = U2 / b.flow(b.drive("piston", True)) * s2d.far(0)[0, 0]
    r = dict(f=f, passage=dB[ins].sum() / A, horn=dB[~ins].sum() / A, outside=out / A, chamber=ch / A, x_mm=abs(Sx) / d["sd"] * 1e3, p_throat=float(20 * np.log10(abs(p) / np.sqrt(2) / PREF)))
    # On-axis nulls of a round horn are not distortion: refer the harmonic to its own window level too.
    fix = win(s2d) / abs(s2d.far(0)[0, 0])
    for q in ("passage", "horn", "outside", "chamber"):
        r[q] = r[q] * fix
    r["air"] = r["passage"] + r["horn"] + r["outside"]
    r["total"] = r["air"] + r["chamber"]
    r["z"] = (pts[:, 1], dB / A)
    return r


def selftest():
    """A pulsating sphere, k a = 12: weak spherical distortion grows as ln(r/a)."""
    a = 50.0; t = np.linspace(0, np.pi, 121)
    b = Outline().loop([(a * np.sin(x), a * np.cos(x), 2, "s") for x in t]).done()
    f = 12 * C0 / (2 * np.pi * .05)
    s1, s2 = b.solve(f, [b.drive("s")]), b.incident(2 * f)
    k, r1 = s1.k, .075
    r, wr = gauss(40); r = .05 + (r1 - .05) * (r + 1) / 2; wr = wr * (r1 - .05) / 2
    m, wm = gauss(80); th = np.arccos(m)
    R, T = np.meshgrid(r, th, indexing="ij")
    pts = np.c_[(R * np.sin(T)).ravel(), (R * np.cos(T)).ravel()]
    vol = (2 * np.pi * R**2 * wr[:, None] * wm[None]).ravel()
    B = -(2 * BETA * k**2 / (RHO * C0**2) * s1.at(pts)[:, 0] ** 2 * s2.at(pts)[:, 0] * vol).sum() / (4 * np.pi)
    A = s1.far(0)[0, 0]
    ex = 1j * BETA * k / (2 * RHO * C0**2) * A**2 * np.log(r1 / .05)
    print("spherical distortion: solved / closed form", np.round(B / ex, 3))


FS = np.geomspace(800, 9500, 19)

if __name__ == "__main__":
    selftest()
    out = []
    def show(t, rows):
        rms = lambda q, lo, hi: 100 * np.sqrt(np.mean([abs(r[q]) ** 2 for r in rows if lo <= r["f"] <= hi]))
        print(f"{t:30s}", " | ".join(f"{lo}-{hi}: total {rms('total', lo, hi):.2f} pass {rms('passage', lo, hi):.2f} horn {rms('horn', lo, hi):.2f} out {rms('outside', lo, hi):.2f} chamber {rms('chamber', lo, hi):.2f}" for lo, hi in ((800, 1600), (1600, 4000), (4000, 9500))), f"x {rows[0]['x_mm']:.3f} mm", flush=True)
    cases = [(f"{n} driver, OS horn", dict(driver=n)) for n in DRIVERS]
    cases += [(f"1.4 in, {k}", dict(kind=k)) for k in ("exponential", "conical", "slow start", "fast start")]
    cases += [("1.4 in, passage 12 mm", dict(passage=12)), ("1.4 in, passage 60 mm", dict(passage=60)), ("1.4 in, slots x1.6", dict(slot=1.6)), ("1.4 in, slots x0.6", dict(slot=.6)), ("1.4 in, passage opens early", dict(snout=.4)), ("1.4 in, 250 mm deep", dict(L=250)), ("1.4 in, mouth 200", dict(mouth=200, L=100))]
    for name, kw in cases:
        d = device(**kw)
        rows = [harmonic(d, f) for f in FS]
        show(name, rows)
        out.append(dict(name=name, args=kw, rows=[{k: ([v.real, v.imag] if isinstance(v, complex) else float(v)) for k, v in r.items() if k != "z"} for r in rows]))
        json.dump(out, open("../../../runs/shape-probes/driver_air.json", "w"))
