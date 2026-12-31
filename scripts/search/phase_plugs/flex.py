"""A cone that bends: an axisymmetric paper shell driven at the voice coil, coupled to the air both ways.

`Air` solves the BEM once per horn for every ring of the cone, so any number of cones can then be tried in milliseconds.
The shell is conical-frustum elements (membrane and bending), clamped to a rigid coil and dust cap at the inner edge, with the
surround as a mass, spring and damper at the rim. Bell modes (not axisymmetric) are left out."""
import os, sys
from dataclasses import dataclass
import numpy as np
from throat import *
from sweep import solutions
from drivers import RHO

KEY = os.environ.get("DRIVER", "8")                    # which cone the flex_* scripts work on: 8 (8NSM64) or 6 (6NSM51)
DEPTH, TAG = {"8": 160, "6": 120}[KEY], {"8": "", "6": "6"}[KEY]


@dataclass(frozen=True)
class Cone:
    E: float = 3e9; t: float = .6e-3; rho: float = 700.; eta: float = .05       # paper: Pa, m, kg/m3, loss factor
    rim_m: float = 2e-3; rim_c: float = 3.; rim_k: float = .5; nu: float = .33  # surround: kg, N s/m, share of the total stiffness


class Air:
    """Pressure on the cone and far away, per unit normal velocity of each cone element."""

    def __init__(self, b, fs):
        self.b, self.fs = b, np.asarray(fs, float); m = b.tag == "cone"; self.m = m; i = np.nonzero(m)[0]
        V = np.zeros((b.N, len(i))); V[i, np.arange(len(i))] = 1; self.P, self.F = [], []
        for s in solutions(b, fs, V):
            self.P.append(s.P[i]); self.F.append(s.far(ANG) * np.exp(-1j * s.k * b.front * np.cos(np.radians(ANG)))[:, None])
        self.P, self.F = np.array(self.P), np.array(self.F)
        self.mid, self.n, self.area = b.mid[i], b.n[i], b.area[i]


def shell(d, c, n=24):
    """Mass and complex stiffness for (axial, radial, rotation) at n+1 nodes, and the nodes' radii (m)."""
    r = np.linspace(d.cap, d.a, n + 1) * 1e-3; z = np.linspace(-d.dish, 0, n + 1) * 1e-3; N = 3 * (n + 1); M, K = np.zeros((N, N)), np.zeros((N, N))
    L = np.hypot(r[1] - r[0], z[1] - z[0]); tr, tz = (r[1] - r[0]) / L, (z[1] - z[0]) / L
    Dm = c.E * c.t / (1 - c.nu**2) * np.array([[1, c.nu], [c.nu, 1]]); Db = Dm * c.t**2 / 12
    T1 = np.array([[tz, tr, 0], [tr, -tz, 0], [0, 0, 1.]]); T = np.kron(np.eye(2), T1)      # to (along, normal, rotation)
    g, w = np.polynomial.legendre.leggauss(4)
    for e in range(n):
        k = np.zeros((6, 6)); m = np.zeros((6, 6))
        for x, wx in zip((g + 1) / 2, w / 2):
            R = r[e] + x * (r[1] - r[0])
            U = np.array([1 - x, 0, 0, x, 0, 0]); dU = np.array([-1, 0, 0, 1, 0, 0]) / L
            H = np.array([0, 1 - 3 * x**2 + 2 * x**3, L * (x - 2 * x**2 + x**3), 0, 3 * x**2 - 2 * x**3, L * (x**3 - x**2)])
            dH = np.array([0, -6 * x + 6 * x**2, L * (1 - 4 * x + 3 * x**2), 0, 6 * x - 6 * x**2, L * (3 * x**2 - 2 * x)]) / L
            ddH = np.array([0, -6 + 12 * x, L * (-4 + 6 * x), 0, 6 - 12 * x, L * (6 * x - 2)]) / L**2
            Bm = np.array([dU, (tr * U - tz * H) / R]); Bb = np.array([-ddH, -tr / R * dH]); A = 2 * np.pi * R * L * wx
            k += A * (Bm.T @ Dm @ Bm + Bb.T @ Db @ Bb); m += A * c.rho * c.t * (np.outer(U, U) + np.outer(H, H))
        i = slice(3 * e, 3 * e + 6); K[i, i] += T.T @ k @ T; M[i, i] += T.T @ m @ T
    return M, K * (1 + 1j * c.eta), r


def respond(d, c, air, volts=2.83, least_coil=1e-3):
    """The driver on this air: r(dict) as study.solve gives, plus the electrical impedance and each ring's velocity."""
    M, K, r = shell(d, c); N = len(M); n = len(r) - 1; ax = np.arange(0, N, 3)
    dry = d.mms - 8 / 3 * RHO * (d.a * 1e-3) ** 3; coil = dry - M[np.ix_(ax, ax)].sum() - c.rim_m
    if coil < least_coil: raise ValueError("cone heavier than the driver")
    ks = d.mms * (2 * np.pi * d.fs) ** 2; cs = 2 * np.pi * d.fs * d.mms / d.qms
    M = M.copy(); K = K.astype(complex); M[0, 0] += coil; M[-3, -3] += c.rim_m; M[-2, -2] += c.rim_m
    K[0, 0] += (1 - c.rim_k) * ks; K[-3, -3] += c.rim_k * ks
    C = np.zeros((N, N)); C[0, 0] = cs; C[-3, -3] = C[-2, -2] = c.rim_c
    # normal velocity of each air element from the nodes: the cap moves with the coil
    rm = air.mid[:, 0]; Q = np.zeros((len(rm), N)); x = np.clip((rm - r[0]) / (r[1] - r[0]), 0, n - 1e-9); j = x.astype(int); u = x - j; q = np.arange(len(rm))
    for k, wt in ((j, 1 - u), (j + 1, u)):
        Q[q, 3 * k] += wt * air.n[:, 1]; Q[q, 3 * k + 1] += wt * air.n[:, 0]
    keep = np.array([i for i in range(N) if i not in (1, 2)])      # the former holds the inner edge round and square
    out = dict(p=[], v=[], ze=[], ring=[], un=[]); f0 = np.zeros(N); f0[0] = 1
    for f, P, F in zip(air.fs, air.P, air.F):
        w = 2 * np.pi * f; ze = d.re + 1j * w * d.le
        Zm = 1j * w * M + K / (1j * w) + C + Q.T @ (air.area[:, None] * P) @ Q; Zm[0, 0] += d.bl**2 / ze
        v = np.zeros(N, complex); v[keep] = np.linalg.solve(Zm[np.ix_(keep, keep)], f0[keep] * d.bl * volts / ze)
        out["p"].append(F @ (Q @ v)); out["v"].append(v[0]); out["ze"].append(volts / ((volts - d.bl * v[0]) / ze)); out["ring"].append(v[ax]); out["un"].append(Q @ v)
    return {k: np.array(v) for k, v in out.items()} | dict(f=air.fs)


if __name__ == "__main__":      # known answers: a very stiff cone is the rigid one; a flat clamped-centre plate has known modes
    from band_search import *
    from sweep import solve as rigid
    d = driver("8"); m = json.loads((RUNS / "polish-8-plug-160-2600-0.json").read_text()); b = horn(d, 160, m["dims"], 1.5 * 2600); fs = np.linspace(300, 2600, 24)
    a = rigid(b, d, fs)["p"][:, :7]; q = respond(d, Cone(E=3e14, rho=100, t=1e-3, rim_m=0, rim_c=0, rim_k=0), Air(b, fs))["p"][:, :7]
    e = abs(a - q).max() / abs(a).max(); print("stiff cone against the rigid model, largest difference", e); assert e < 5e-3
    from scipy.linalg import eigh
    plate = dataclasses.replace(d, dish=1e-6, cap=1e-3, sd=np.pi * .1**2); c = Cone(E=3e9, t=1e-3, rho=700, eta=0, nu=.33)
    M, K, r = shell(plate, c, 60); k = [0] + [i for i in range(3, len(M)) if i % 3 != 1]        # free disc, axial motion
    w2 = eigh(K.real[np.ix_(k, k)], M[np.ix_(k, k)], eigvals_only=True); D = c.E * c.t**3 / 12 / (1 - c.nu**2); lam = np.sqrt(np.sqrt(np.abs(w2)) * .1**2 * np.sqrt(c.rho * c.t / D))
    print("free disc, lambda", np.round(lam[:4], 3), "expected 0, 3.01, 6.20, 9.37"); assert abs(lam[1] / 3.01 - 1) < .02 and abs(lam[2] / 6.20 - 1) < .02
