"""Probe 2: do sub-wavelength grooves in the wall act as extra length (delay) for a band-limited horn?

Annular grooves add compliance, so sound runs slower: c / sqrt(1 + groove volume / channel volume), until the grooves
near a quarter wave. The test horn is compared with the same horn without grooves and with a longer smooth one.
"""
import json, sys
import numpy as np
from axibem import *
from geometry import expo_radius, horn, lip


def grooved(throat, mouth, depth, sigma, dmax, pitch=8, fill=.62, T=.7, fmax=4000, back=30, wall=10, prof=None, start=6, loss=True, zref=0):
    """Grooves deep enough to add `sigma` times the channel's cross-section, capped at `dmax` mm."""
    rf = prof or expo_radius(throat, mouth, depth, T)
    h = 343e3 / fmax / 8
    ht = min(h, throat / 8)
    pts = [(0, -depth, ht, "piston"), (throat / 2, -depth, ht, "piston")]
    x, w = start, pitch * fill
    vol = 0
    R = 0
    while x + pitch < depth - 4:
        r = float(rf(x + w / 2))
        d = min(dmax, r * (np.sqrt(1 + sigma / fill) - 1))    # pi((r+d)^2 - r^2) fill = sigma pi r^2
        ra, rb = float(rf(x)), float(rf(x + w))
        pts += [(ra, x - depth, 3, "horn"), (r + d, x - depth, 4, "groove"), (r + d, x + w - depth, 4, "groove"), (rb, x + w - depth, 3, "groove")]
        R = max(R, r + d)
        x += pitch
    pts += [(float(rf(s)), s - depth, h, "horn") for s in np.linspace(x, depth, 3)]
    Rm = float(rf(depth))
    Ro = max(Rm + wall, R + 4)
    pts += lip(Rm, 0, Ro - Rm if Ro - Rm < 20 else wall, h)
    pts += [(Ro, pts[-1][1], h, "body"), (Ro, -depth - back, 1.5 * h, "body"), (0, -depth - back, 2 * h, "body")]
    return Outline().loop(pts).done(wall_loss=("groove", "horn") if loss else ()), dict(outer=2 * Ro)


def response(b, fs, deg=(0,)):
    v = b.drive("piston", True)
    U = b.flow(v)
    return np.array([b.solve(f, [v]).far(deg)[:, 0] / (1j * RHO * f * U) for f in fs])


if __name__ == "__main__":
    out = []
    for name, throat, mouth, depth, fs in [("mid", 50, 260, 150, np.linspace(200, 3200, 61)), ("hf", 25, 130, 60, np.linspace(500, 9000, 69))]:
        smooth, _ = horn(throat, mouth, depth, fmax=fs[-1] * 1.1, back=30)
        H0 = response(smooth, fs)[:, 0]
        out.append(dict(name=name, kind="smooth", depth=depth, f=fs.tolist(), H=[[z.real, z.imag] for z in H0]))
        for m in (1.2, 1.4, 1.7):
            b, _ = horn(throat, mouth, depth * m, fmax=fs[-1] * 1.1, back=30)
            H = response(b, fs)[:, 0]
            out.append(dict(name=name, kind="longer", depth=depth * m, f=fs.tolist(), H=[[z.real, z.imag] for z in H]))
        for sigma in (.5, 1, 2):
            for dmax in ((10, 20, 35) if name == "mid" else (4, 8, 14)):
                p = 8 if name == "mid" else 4
                b, i = grooved(throat, mouth, depth, sigma, dmax, pitch=p, fmax=fs[-1] * 1.1, start=4 if name == "mid" else 2)
                H = response(b, fs)[:, 0]
                ph = np.unwrap(np.angle(H / H0))
                lag = -ph / (2 * np.pi * fs) * C0 * 1e3
                lev = 20 * np.log10(abs(H / H0))
                out.append(dict(name=name, kind="grooved", depth=depth, sigma=sigma, dmax=dmax, f=fs.tolist(), H=[[z.real, z.imag] for z in H], **i))
                print(name, sigma, dmax, "N", b.N, "outer %.0f" % i["outer"], "extra delay mm", np.round(lag[::8], 0), "level", np.round(lev[::8], 1), flush=True)
    json.dump(out, open("../../../runs/shape-probes/slow_wall.json", "w"))
