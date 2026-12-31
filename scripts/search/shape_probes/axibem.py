"""A small axisymmetric boundary-element solver for wide, cheap sampling of bodies of revolution.

Metres, exp(+iwt), outgoing waves e^{-ikr}/r, normals from the solid into the air: the conventions of horn-bem.
Constant elements on the meridian, collocation. The static part of the ring kernel is integrated with elliptic
integrals, the rest with Gauss points in azimuth. CHIEF points inside the solid remove the irregular
frequencies. `to_3d` writes the same body for horn-bem, which checks every result quoted in the write-up.
"""
from __future__ import annotations

import json
import subprocess
from functools import lru_cache

import numpy as np
from matplotlib.path import Path
from scipy.linalg import lstsq
from scipy.special import ellipe, ellipkm1

RHO, C0 = 1.21, 343.0
PREF = 20e-6

gauss = lru_cache(None)(np.polynomial.legendre.leggauss)


class Outline:
    """Closed meridian outlines in mm, clockwise in (r right, z up): start at the axis, or anywhere for a ring."""

    def __init__(self):
        self.p0, self.p1, self.tag, self.loops = [], [], [], []

    def loop(self, pts):
        """pts: (r, z, h, tag); h is the element size there, tag names the piece that ends at the point."""
        poly = [(pts[0][0], pts[0][1])]
        for a, b in zip(pts[:-1], pts[1:]):
            a_, b_ = np.array(a[:2], float), np.array(b[:2], float)
            L = np.hypot(*(b_ - a_))
            if L < 1e-9:
                continue
            ha, hb = a[2], b[2]
            n = max(1, int(np.ceil(2 * L / (ha + hb))))
            u = np.linspace(0, 1, n + 1)
            if abs(hb / ha - 1) > .3 and n > 2:  # grade the steps from ha to hb
                w = np.linspace(ha, hb, n)
                u = np.r_[0, np.cumsum(w) / w.sum()]
            P = a_ + np.outer(u, b_ - a_)
            self.p0 += list(P[:-1]); self.p1 += list(P[1:]); self.tag += [b[3]] * n
            poly.append(tuple(b_))
        poly = np.array(poly)
        area = np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) - np.roll(poly[:, 0], -1) * poly[:, 1])
        if area > 0:
            raise ValueError("outline must run clockwise")
        self.loops.append(poly)
        return self

    def done(self, wall_loss=()):
        return Body(np.array(self.p0) * 1e-3, np.array(self.p1) * 1e-3, np.array(self.tag), [l * 1e-3 for l in self.loops], wall_loss)


def _static(r, z, rp, zp, nr, nz):
    """Ring integrals of 1/(4 pi R) and its normal derivative at the source, both times r'."""
    dz = zp - z
    A = (r + rp) ** 2 + dz**2
    B = (r - rp) ** 2 + dz**2
    K, E = ellipkm1(B / A), ellipe(1 - B / A)
    sA = np.sqrt(A)
    G = 4 * K / sA
    dGr = 2 / (rp * sA) * ((r**2 - rp**2 + dz**2) / B * E - K)
    dGz = -4 * dz * E / (B * sA)
    return G * rp / (4 * np.pi), (dGr * nr + dGz * nz) * rp / (4 * np.pi)


class Body:
    def __init__(self, p0, p1, tag, loops, wall_loss=()):
        self.p0, self.p1, self.tag, self.loops = p0, p1, tag, loops
        self.mid = (p0 + p1) / 2
        d = p1 - p0
        self.len = np.hypot(d[:, 0], d[:, 1])
        self.n = np.c_[-d[:, 1], d[:, 0]] / self.len[:, None]
        self.area = 2 * np.pi * self.mid[:, 0] * self.len
        self.lossy = np.isin(tag, list(wall_loss))
        self.N = len(tag)
        self.chief = self._chief()
        x = np.r_[self.mid, self.chief]
        self.S0, self.D0 = self._static_rows(x)
        # A closed rigid body: the static double layer sums to -1/2 on it (0 at the CHIEF points is -1: inside).
        i = np.arange(self.N)
        self.D0[i, i] = 0
        self.D0[i, i] = -.5 - self.D0[:self.N].sum(1)
        self.x = x

    def _chief(self, m=24):
        rng = np.random.default_rng(1)
        out = []
        for l in self.loops:
            P = Path(l)
            lo, hi = l.min(0), l.max(0)
            c = rng.uniform(lo, hi, (4000, 2))
            c = c[P.contains_points(c) & (c[:, 0] > 1e-4)]
            if not len(c):
                continue
            d = np.min(np.hypot(c[:, None, 0] - self.mid[None, :, 0], c[:, None, 1] - self.mid[None, :, 1]), 1)
            keep = c[d > .35 * d.max()]
            if d.max() > .012:  # thin shells have no low interior resonance
                out.append(keep[:m])
        return np.concatenate(out) if out else np.zeros((0, 2))

    def _pts(self, nq):
        g, w = gauss(nq)
        t = (g + 1) / 2
        y = self.p0[:, None] + (self.p1 - self.p0)[:, None] * t[None, :, None]
        return y, self.len[:, None] * w[None] / 2

    def _static_rows(self, x):
        S = np.empty((len(x), self.N)); D = np.empty_like(S)
        y, w = self._pts(4)
        g, gw = gauss(12)
        g, gw = (g + 1) / 2, gw / 2
        for a in range(0, len(x), 200):
            xb = x[a:a + 200]
            s, d = _static(xb[:, 0, None, None], xb[:, 1, None, None], y[None, ..., 0], y[None, ..., 1], self.n[None, :, None, 0], self.n[None, :, None, 1])
            Sb, Db = (s * w).sum(-1), (d * w).sum(-1)
            # Near elements: split at the closest point and grade towards it.
            t = np.einsum("ijk,jk->ij", xb[:, None] - self.p0[None], self.p1 - self.p0) / self.len**2
            t = np.clip(t, 0, 1)
            cp = self.p0[None] + t[..., None] * (self.p1 - self.p0)[None]
            near = np.hypot(*np.moveaxis(xb[:, None] - cp, -1, 0)) < 2.5 * self.len[None]
            I, J = np.nonzero(near)
            t0 = t[I, J]
            s_ = d_ = 0
            for side in (0, 1):
                span = (t0 if side == 0 else 1 - t0)[:, None]
                u, du = g**3, 3 * g**2 * gw
                tt = t0[:, None] + (-1 if side == 0 else 1) * span * u[None]
                yy = self.p0[J, None] + (self.p1 - self.p0)[J, None] * tt[..., None]
                with np.errstate(all="ignore"):
                    s, d = _static(xb[I, 0, None], xb[I, 1, None], yy[..., 0], yy[..., 1], self.n[J, None, 0], self.n[J, None, 1])
                ww = span * du[None] * self.len[J, None]
                s_ = s_ + np.nan_to_num(s * ww).sum(-1)
                d_ = d_ + np.nan_to_num(d * ww).sum(-1)
            Sb[I, J], Db[I, J] = s_, d_
            S[a:a + 200], D[a:a + 200] = Sb, Db
        return S, D

    def _dynamic_rows(self, x, k):
        """What e^{-ikR} adds to the static kernels."""
        y, w = self._pts(2)
        rmax = min(x[:, 0].max(), self.mid[:, 0].max())
        nt = int(np.clip(16 + 1.2 * k * rmax, 20, 96))
        g, gw = gauss(nt)
        th, tw = np.pi * (g + 1) / 2, np.pi * gw  # both halves of the circle
        c = np.cos(th)
        rp, zp = y[..., 0].ravel(), y[..., 1].ravel()
        nr, nz = np.repeat(self.n[:, 0], 2), np.repeat(self.n[:, 1], 2)
        W = (w.ravel() * rp) / (4 * np.pi)
        S = np.empty((len(x), self.N), complex); D = np.empty_like(S)
        step = max(1, int(6e6 / (len(rp) * nt)))
        for a in range(0, len(x), step):
            r, z = x[a:a + step, 0][:, None, None], x[a:a + step, 1][:, None, None]
            dz = zp[None, :, None] - z
            R = np.sqrt(np.maximum(r**2 + rp[None, :, None] ** 2 - 2 * r * rp[None, :, None] * c + dz**2, 1e-14))
            e = np.exp(-1j * k * R)
            f = (e - 1) / R
            dRn = ((rp[None, :, None] - r * c) * nr[None, :, None] + dz * nz[None, :, None]) / R
            df = (-1j * k * e - f) / R * dRn
            S[a:a + step] = ((f @ tw) * W).reshape(len(r), self.N, 2).sum(-1)
            D[a:a + step] = ((df @ tw) * W).reshape(len(r), self.N, 2).sum(-1)
        return S, D

    def admittance(self, f):
        """Normalised admittance of a rigid wall's viscous and thermal boundary layers (grazing upper bound)."""
        w = 2 * np.pi * f
        dv = np.sqrt(2 * 1.5e-5 / w)
        return (1 + 1j) / 2 * (w / C0) * dv * (1 + .4 / np.sqrt(.71))

    def solve(self, f, drives):
        """drives: list of normal velocities per element (m/s, into the air). Returns a Solution."""
        k = 2 * np.pi * f / C0
        V = np.array(drives, complex).T.reshape(self.N, -1)
        S1, D1 = self._dynamic_rows(self.x, k)
        S, D = self.S0 + S1, self.D0 + D1
        A = -D
        A[:self.N] += .5 * np.eye(self.N)
        A = A + S * (1j * k * self.admittance(f) * self.lossy)[None]
        b = 1j * k * RHO * C0 * (S @ V)
        P = lstsq(A, b, lapack_driver="gelsy", check_finite=False)[0] if len(self.chief) else np.linalg.solve(A, b)
        dpdn = -1j * k * RHO * C0 * V + (1j * k * self.admittance(f) * self.lossy)[:, None] * P
        return Solution(self, f, k, P, dpdn, V)

    def incident(self, f, z_src=None):
        """Rigid scattering of a unit source far up the axis: the field at y is e^{ik z_y} plus what the body adds.

        By reciprocity 4 pi r e^{ikr} G(x, y) for x at distance r up the axis, r large."""
        k = 2 * np.pi * f / C0
        S1, D1 = self._dynamic_rows(self.x, k)
        A = -(self.D0 + D1)
        A[:self.N] += .5 * np.eye(self.N)
        pin = np.exp(1j * k * self.x[:, 1])[:, None]
        P = lstsq(A, pin, lapack_driver="gelsy", check_finite=False)[0]
        s = Solution(self, f, k, P, np.zeros_like(P), None)
        s.inc = True
        return s

    def drive(self, tag, axial=False):
        """Unit velocity on a tag: along the normal, or a rigid piston moving along +z."""
        m = self.tag == tag
        return np.where(m, self.n[:, 1] if axial else 1.0, 0.0)

    def flow(self, v):
        return float(np.sum(self.area * v))


class Solution:
    inc = False

    def __init__(self, body, f, k, P, dpdn, V):
        self.b, self.f, self.k, self.P, self.dpdn, self.V = body, f, k, P, dpdn, V

    def at(self, pts):
        """Pressures at (r, z) points in metres off the wall: (points, drives)."""
        x = np.array(pts, float).reshape(-1, 2)
        x = np.c_[np.maximum(x[:, 0], 1e-6), x[:, 1]]
        S0, D0 = self.b._static_rows(x)
        S1, D1 = self.b._dynamic_rows(x, self.k)
        p = (D0 + D1) @ self.P - (S0 + S1) @ self.dpdn
        return p + np.exp(1j * self.k * x[:, 1])[:, None] if self.inc else p

    def far(self, deg):
        """r e^{ikr} p for r -> infinity, at angles from +z about the origin."""
        th = np.radians(np.atleast_1d(deg))
        from scipy.special import j0, j1
        b, k = self.b, self.k
        y, w = b._pts(3)
        r, z = y[None, ..., 0], y[None, ..., 1]
        s, c = np.sin(th)[:, None, None], np.cos(th)[:, None, None]
        ph = np.exp(1j * k * z * c) * w[None] * r / 2
        nr, nz = b.n[None, :, 0, None], b.n[None, :, 1, None]
        S = (ph * j0(k * r * s)).sum(-1)
        D = (ph * (1j * k * nz * c * j0(k * r * s) - k * s * nr * j1(k * r * s))).sum(-1)
        return D @ self.P - S @ self.dpdn

    def mean(self, tag):
        m = self.b.tag == tag
        return (self.b.area[m, None] * self.P[m]).sum(0) / self.b.area[m].sum()


def gain_db(sol, i=0, deg=0):
    """Far pressure against the same volume velocity flush in an infinite baffle."""
    U = abs(np.sum(sol.b.area * sol.V[:, i]))
    return 20 * np.log10(np.abs(sol.far(deg)[..., i]) / (RHO * sol.f * U))


def to_3d(body, h_scale=1.0):
    """Revolve the meridian through a quarter turn, for horn-bem's XY symmetry: vertices, triangles, meridian index."""
    V, T, src, ring, size = [], [], [], {}, {}
    key = lambda p: (round(p[0], 7), round(p[1], 7))
    for i in range(body.N):
        for p in (body.p0[i], body.p1[i]):
            size.setdefault(key(p), []).append(body.len[i])

    def station(p):
        k = key(p)
        if k not in ring:
            if p[0] < 1e-7:
                ring[k] = [len(V)]
                V.append([0, 0, p[1]])
            else:
                n = max(3, int(np.ceil(np.pi / 2 * p[0] / (np.mean(size[k]) * h_scale))))
                a = np.linspace(0, np.pi / 2, n + 1)
                ring[k] = list(range(len(V), len(V) + n + 1))
                x, y = p[0] * np.cos(a), p[0] * np.sin(a)
                x[-1] = y[0] = 0
                V.extend(np.c_[x, y, np.full(n + 1, p[1])].tolist())
        return ring[k]

    for i in range(body.N):
        A, B = station(body.p0[i]), station(body.p1[i])
        a, b, na, nb = 0, 0, len(A) - 1, len(B) - 1
        while a < na or b < nb:
            if b >= nb or (a < na and (a + .5) / na <= (b + .5) / nb):
                T.append([A[a], B[b], A[a + 1]])
                a += 1
            else:
                T.append([A[a], B[b], B[b + 1]])
                b += 1
            src.append(i)
    V, T, src = np.array(V), np.array(T), np.array(src)
    q = V[T]
    nn = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
    c = q.mean(1)
    rad = np.hypot(c[:, 0], c[:, 1])
    n = body.n[src]
    flip = (nn[:, 0] * c[:, 0] + nn[:, 1] * c[:, 1]) / rad * n[:, 0] + nn[:, 2] * n[:, 1] < 0
    T[flip] = T[flip][:, ::-1]
    return V, T, src


def solve_3d(body, freqs, v, deg=(0,), radius=20.0, exe="target/release/horn-bem", h_scale=1.0):
    """r e^{ikr} p from horn-bem on the revolved quarter mesh: (freqs, angles), and the triangle count."""
    V, T, src = to_3d(body, h_scale)
    th = np.radians(deg)
    obs = np.c_[radius * np.sin(th), 0 * th, radius * np.cos(th)]
    prob = dict(mesh=dict(vertices=V.tolist(), triangles=T.tolist(), tags=[1] * len(T)), frequencies=[float(f) for f in freqs],
                element_velocities=[[float(np.real(x)), float(np.imag(x))] for x in np.asarray(v)[src]],
                observation_points=obs.tolist(), options=dict(symmetry="XY"))
    out = subprocess.run([exe, "-"], input=json.dumps(prob), capture_output=True, text=True)
    rows = [json.loads(l) for l in out.stdout.splitlines()]
    if not rows or "error" in rows[0]:
        raise RuntimeError((out.stdout or out.stderr)[:500])
    by = {round(r.get("frequency", r.get("frequency_hz", 0)), 3): r for r in rows}
    P = []
    for f in freqs:
        r = by[round(float(f), 3)]
        p = np.array([complex(*x) for x in r["pressure_at_points"]])
        P.append(p * radius * np.exp(1j * 2 * np.pi * f / C0 * radius))
    return np.array(P), len(T)
