"""Bodies used by more than one probe. Millimetres in, axibem bodies out."""
import numpy as np
from axibem import Outline


def expo_radius(throat, mouth, depth, T=1.0):
    """Radius along a hyperbolic-exponential horn (T=1: exponential) that reaches `mouth` at `depth`."""
    a, b = throat / 2, mouth / 2
    from scipy.optimize import brentq
    if T >= 1:
        q = np.arccosh(b / a) if T > 1e6 else np.log(b / a)
        return lambda x: a * np.exp(q * np.asarray(x) / depth)
    q = brentq(lambda q: np.cosh(q) + T * np.sinh(q) - b / a, 1e-6, 20)
    return lambda x: a * (np.cosh(q * np.asarray(x) / depth) + T * np.sinh(q * np.asarray(x) / depth))


def lip(R, z, rad, h, tag="body", n=4):
    """A rounded front edge from (R, z) outwards, ending on the outer cylinder at R + 2 rad... as (r, z, h, tag)."""
    return [(R + rad * np.sin(a), z - rad * (1 - np.cos(a)), h, tag) for a in np.linspace(0, np.pi / 2, n + 1)[1:]]


def horn(throat=50, mouth=300, depth=300, h=None, wall=10, back=60, T=.7, prof=None, fmax=3000):
    """A straight horn in a solid cylinder with a rounded mouth, driven by a flat piston at the throat (z = -depth)."""
    h = h or 343e3 / fmax / 8
    rf = prof or expo_radius(throat, mouth, depth, T)
    ht = min(h, throat / 8)
    x = np.linspace(0, depth, max(12, int(depth / h * 1.5)) + 1)
    pts = [(0, -depth, ht, "piston"), (throat / 2, -depth, ht, "piston")]
    pts += [(float(rf(s)), s - depth, min(h, max(ht, float(rf(s)) / 4)), "horn") for s in x[1:]]
    R = float(rf(depth))
    pts += lip(R, 0, wall, h) + [(R + wall, -depth - back, 1.5 * h, "body"), (0, -depth - back, 2 * h, "body")]
    return Outline().loop(pts).done(), {}
