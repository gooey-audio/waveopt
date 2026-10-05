"""Physics validation of the BEAT integration (slow: needs Julia + beat-engine).

Run with: pytest -m slow python/tests/test_beat_validation.py
"""

import numpy as np
import pytest

beat_engine = pytest.importorskip("beat_engine")

from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.beat.request import SolveSpec  # noqa: E402
from waveopt_studio.beat.worker import BeatWorker  # noqa: E402
from waveopt_studio.config import julia  # noqa: E402

pytestmark = [pytest.mark.slow, pytest.mark.skipif(julia() is None, reason="Julia not installed")]

RHO, C = 1.21, 343.0


@pytest.fixture(scope="module")
def worker():
    w = BeatWorker("cpu")
    w.start()
    w.wait_ready()
    yield w
    w.terminate()


def octa_sphere(level=3, radius=100.0):
    verts = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]
    faces = [[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]]
    for _ in range(level):
        cache, new = {}, []

        def mid(a, b):
            key = (min(a, b), max(a, b))
            if key not in cache:
                p = np.add(verts[a], verts[b]) / 2
                verts.append(list(p / np.linalg.norm(p)))
                cache[key] = len(verts) - 1
            return cache[key]

        for a, b, c in faces:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            new += [[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]]
        faces = new
    return np.array(verts) * radius, np.array(faces)


def quarter(v, f):
    """Faces in the x >= 0, y >= 0 quadrant, with unused vertices removed
    (BEAT validates every vertex against the fundamental domain)."""
    keep = np.array([t for t in f if np.all(v[t, 0] >= -1e-9) and np.all(v[t, 1] >= -1e-9)])
    used, inverse = np.unique(keep, return_inverse=True)
    return v[used], inverse.reshape(keep.shape)


def solve_mesh(worker, v, f, freqs, symmetry="off"):
    bem = {"mesh": {"vertices": v.tolist(), "triangles": f.tolist(), "tags": [2] * len(f), "symmetry": symmetry}, "depth": 0.0}
    out = []
    worker.solve(bem, SolveSpec(frequencies_hz=freqs, symmetry=symmetry, step_deg=30.0), out.append)
    return sorted(out, key=lambda r: r["freq"])


def analytic(f, a=0.1, r=2.0):
    k = 2 * np.pi * f / C
    z = RHO * C * 4 * np.pi * a * a * (1j * k * a) / (1 + 1j * k * a)
    p = 1j * 2 * np.pi * f * RHO * a * a / (r * (1 + 1j * k * a)) * np.exp(-1j * k * (r - a))
    return z, p


def test_pulsating_sphere_matches_analytic(worker):
    v, f = octa_sphere()
    freqs = [200.0, 800.0, 1715.0, 2500.0]  # 1715 Hz: ka = π (interior resonance)
    res = solve_mesh(worker, v, f, freqs)
    for r in res:
        z, p = analytic(r["freq"])
        assert abs(r["z"] - z) / abs(z) < 0.02, (r["freq"], r["z"], z)
        p0 = r["h"][len(r["h"]) // 2]  # on-axis (0°) sample
        assert abs(20 * np.log10(abs(p0) / abs(p))) < 0.3
        assert abs(np.angle(p0 / p, deg=True)) < 5.0


def test_quarter_symmetry_matches_full(worker):
    v, f = octa_sphere()
    full = solve_mesh(worker, v, f, [1000.0])
    vq, fq = quarter(v, f)
    q = solve_mesh(worker, vq, fq, [1000.0], symmetry="xy")
    assert abs(full[0]["z"] - q[0]["z"]) / abs(full[0]["z"]) < 0.01
    assert np.allclose(np.abs(full[0]["h"]), np.abs(q[0]["h"]), rtol=0.01)


def test_horn_quick_vs_full_mesh_agree(worker):
    from waveopt_studio.metrics import beamwidth, normalized, spl

    d = next(p for p in geometry.presets() if p["name"].startswith("Round"))
    freqs = [2000.0, 8000.0]
    bw = {}
    for tier in ("quick", "full"):
        bem = geometry.bem_mesh(d, tier)
        res = []
        worker.solve(bem, SolveSpec(frequencies_hz=freqs, symmetry=bem["mesh"]["symmetry"]), res.append)
        res.sort(key=lambda r: r["freq"])
        ang = np.arange(-180, 180.1, 5.0)
        bw[tier] = [beamwidth(normalized(spl(np.array([r["h"]])), ang)[0], ang) for r in res]
    for a, b in zip(bw["quick"], bw["full"]):
        assert abs(a - b) <= 0.12 * b, bw
