"""axibem's solve over evenly spaced frequencies. Same quadrature and equations; the phase e^{-ikR} is stepped from one
frequency to the next by a multiplication, so the geometry and the exponentials are computed once per body."""
import sys
from pathlib import Path
for q in ("mid_horn", "shape_probes"): sys.path.insert(0, str(Path(__file__).resolve().parent.parent / q))
import numpy as np
from axibem import C0, RHO, Solution, gauss
from scipy.linalg import lstsq
from study import ANG


def solutions(b, fs, v):
    """Yields a Solution per frequency for one drive. Rigid walls only."""
    fs = np.asarray(fs, float); assert np.allclose(np.diff(fs), fs[1] - fs[0]) and not b.lossy.any()
    x, N = b.x, b.N; y, w = b._pts(2); ks = 2 * np.pi * fs / C0; dk = ks[1] - ks[0]
    nt = int(np.clip(16 + 1.2 * ks[-1] * min(x[:, 0].max(), b.mid[:, 0].max()), 20, 96))      # the top frequency's count
    g, gw = gauss(nt); th, tw = np.pi * (g + 1) / 2, np.pi * gw; c = np.cos(th)
    rp, zp = y[..., 0].ravel(), y[..., 1].ravel(); nr, nz = np.repeat(b.n[:, 0], 2), np.repeat(b.n[:, 1], 2)
    W = w.ravel() * rp / (4 * np.pi)
    r, dz = x[:, 0][:, None, None], zp[None, :, None] - x[:, 1][:, None, None]
    R = np.sqrt(np.maximum(r**2 + rp[None, :, None] ** 2 - 2 * r * rp[None, :, None] * c + dz**2, 1e-14))
    iR = tw / R; dRn = ((rp[None, :, None] - r * c) * nr[None, :, None] + dz * nz[None, :, None]) / R
    A1, A2 = dRn * tw, dRn * iR
    # Single precision for the oscillating part only: the static kernels and the solve stay double.
    e = np.exp(-1j * ks[0] * R).astype(np.complex64); step = np.exp(-1j * dk * R).astype(np.complex64); V = np.asarray(v, complex).reshape(N, -1)
    sh = (len(x), N, 2); dot = lambda M, e: np.einsum("ijk,ijk->ij", M, e.real) + 1j * np.einsum("ijk,ijk->ij", M, e.imag)
    A3 = (A2 / R).astype(np.float32); iR, A2 = iR.astype(np.float32), A2.astype(np.float32); s1, s2 = iR.sum(-1), A3.sum(-1)
    for i, (f, k) in enumerate(zip(fs, ks)):
        if i: e *= step
        S = ((dot(iR, e) - s1) * W).reshape(sh).sum(-1) + b.S0
        D = ((-1j * k * dot(A2, e) - dot(A3, e) + s2) * W).reshape(sh).sum(-1) + b.D0
        A = -D; A[:N] += .5 * np.eye(N); q = 1j * k * RHO * C0 * (S @ V)
        P = lstsq(A, q, lapack_driver="gelsy", check_finite=False)[0] if len(b.chief) else np.linalg.solve(A, q)
        yield Solution(b, f, k, P, -1j * k * RHO * C0 * V, V)


def solve(b, d, fs):
    """study.solve, faster."""
    c = b.drive("cone", True); out = dict(p=[], v=[], y=[], zr=[])
    for s in solutions(b, fs, c):
        zr = np.sum(b.area * b.n[:, 1] * (b.tag == "cone") * s.P[:, 0]); v, y = d.velocity(s.f, zr)
        far = s.far(ANG)[:, 0] * np.exp(-1j * s.k * b.front * np.cos(np.radians(ANG)))
        for n, q in zip(("p", "v", "y", "zr"), (far * v, v, y, zr)): out[n].append(q)
    return {k: np.array(v) for k, v in out.items()} | dict(f=np.array(fs))


if __name__ == "__main__":      # the same horns through both solvers
    import study
    from band_search import NK, dims, driver, horn
    d = driver("8"); g = np.random.default_rng(3); worst = 0; n = 0
    while n < 8:
        arm = ("none", "plug")[n % 2]; hi = (1400, 2600)[n // 4]
        try: b = horn(d, 160, dims(d, 160, g.random(NK[arm]), arm), 1.5 * hi)
        except ValueError: continue
        n += 1; fs = np.linspace(300, hi, 32); a, q = study.solve(b, d, fs)["p"][:, :7], solve(b, d, fs)["p"][:, :7]
        worst = max(worst, abs(a - q).max() / abs(a).max())
    print("largest difference from study.solve, 0-45 degrees, relative to the peak:", worst); assert worst < 1e-4
