#!/usr/bin/env python3
"""Which wall deformations help a waveguide? Measure them instead of guessing shapes.

Starts from an optimised smooth horn and solves it with every member of a wide family of small wall bumps
(`sculpt`: rings and 2, 4, 6 and 8-fold lobes at seven depths). That gives the change of the whole balloon per
bump, so the best combination can be found on the linear model for free, checked with real solves, and the model
refreshed. Three nested arms say what earns the gain, all with the same optimiser and number of rounds:

    knobs   the ordinary smooth profile controls and the mouth's corner radius (the control)
    rings   knobs + axisymmetric rings and waists
    full    rings + lobes

    sculpt_study.py descend --builds rect square rect14 square2in --rounds 6
    sculpt_study.py validate                finer mesh, unseen frequencies, bumps removed by family

Objective, GPU backend and spend ledger are those of pinch_study.py. Method and results: docs/research/wall-sculpting.md.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pinch_study as ps  # noqa: E402

OUT = ps.ROOT / "runs" / "sculpt-study"
ps.BUILDS["rect14"] = {**ps.BUILDS["rect"], "title": "Rectangular 310 x 180 mm mouth, 1.4 in exit", "throat": 35.6}
ps.BUILDS["rect2in"] = {**ps.BUILDS["rect"], "title": "Rectangular 310 x 180 mm mouth, 2 in exit", "throat": 50.8}
START = {"rect": "rect", "square": "square", "rect14": "rect", "rect2in": "rect", "square2in": "square2in"}

KNOTS = [(0.1, 0.1), (0.2, 0.16), (0.32, 0.2), (0.46, 0.22), (0.6, 0.22), (0.74, 0.2), (0.87, 0.13)]
HARMONICS = [0, 2, 4, 6, 8]
NK = len(ps.BASE_KNOBS) + 1  # + corner radius
# Narrow bumps close to the exit, for the octave where the exit itself beams.
NEAR_KNOTS = [(0.05, 0.05), (0.1, 0.06), (0.16, 0.07), (0.23, 0.08)]
FIRST = [(m, *k) for m in HARMONICS for k in KNOTS]
MODES = FIRST + [(m, *k) for m in HARMONICS + [10] for k in NEAR_KNOTS]
DIM = {"knobs": NK, "rings": NK + len(KNOTS), "full": NK + len(FIRST), "near": NK + len(MODES)}
# One unit of x: a sixth of a knob's range, or 10 % of the radius.
UNIT = np.array([0.16] * NK + [0.1] * len(MODES))
STEP = 0.3  # finite difference, units


def corner_range(build):
    r = ps.BUILDS[build]["rim"]
    return 5.0, 0.48 * min(r["width"], r["height"])


def design(build: str, x: np.ndarray) -> dict:
    """x: knobs in 0..1 (nine), then bump amounts (log radius)."""
    d = ps.design(build, "smooth", x[: NK - 1])
    lo, hi = corner_range(build)
    d["rim"]["corner_radius"] = round(lo + float(np.clip(x[NK - 1], 0, 1)) * (hi - lo), 2)
    bumps = [{"harmonic": m, "position": p, "width": w, "amount": round(float(a), 5)} for (m, p, w), a in zip(MODES, x[NK:]) if abs(a) > 5e-6]
    if bumps:
        d["sculpt"] = bumps
    return d


def problems(d: dict) -> list[str]:
    """As pinch_study, but a waist is allowed: narrowing is one of the things to test, and ripple already pays for it."""
    c = ps.geometry.check(d)
    bad = [f["code"] for f in c["findings"] if f["level"] == "error" or f["code"] in ("sharp_crease", "mouth_angle")]
    if c["min_wall_radius_mm"] < 5.0:
        bad.append("gap < 5 mm radius")
    if c["min_flare_slope"] < -1.0:  # 45 degrees: still printable
        bad.append("undercut")
    return bad


# ---------------------------------------------------------------- fast score

def observe(r: dict) -> np.ndarray:
    """What the score reads: normalised levels (dB) and throat resistance, flattened."""
    lvl = 20 * np.log10(np.maximum(np.abs(r["p"]), 1e-12))
    return np.concatenate([(lvl - lvl[:, :1, :1]).ravel(), r["z"].real])


class Score:
    """`pinch_study.score` for a batch of observations."""

    def __init__(self, build: str, f: np.ndarray):
        self.nf, self.shape = len(f), (len(f), len(ps.PLANES), len(ps.THETA))
        tgt = ps.target_widths(build)
        limit = ps.mouth_limit(build, f)
        self.goal = np.log2(np.maximum(tgt, limit))
        self.w = np.array([0.5, 1, 1, 1, 0.5]) / 4.0
        self.sets = [(limit[:, j] <= t, ps.THETA <= min(90.0, 0.5 * t * 1.33)) for j, t in enumerate(tgt)]
        x = np.log2(f)
        v = np.vander(x, 4)
        self.detrend = np.eye(len(f)) - v @ np.linalg.pinv(v)

    def terms(self, y: np.ndarray) -> np.ndarray:
        n = len(y)
        lv = y[:, : -self.nf].reshape(n, *self.shape)
        below = lv[..., 1:] <= -6.0
        k = below.argmax(-1)
        v0 = np.take_along_axis(lv, k[..., None], -1)[..., 0]
        v1 = np.take_along_axis(lv, k[..., None] + 1, -1)[..., 0]
        dv = np.where(v1 == v0, 1.0, v1 - v0)
        half = np.where(below.any(-1), ps.STEP * (k + np.where(v1 == v0, 0.0, (-6.0 - v0) / dv)), 180.0)
        err = np.log2(np.maximum(2 * half, 5.0)) - self.goal
        coverage = np.sqrt(((err**2) @ self.w).mean(1))
        con = 0.0
        for j, (fs, th) in enumerate(self.sets):
            c = np.maximum(lv[:, fs][:, :, j][:, :, th], -15.0)
            con = con + self.w[j] * ((c - c.mean(1, keepdims=True)) ** 2).mean((1, 2))
        front = lv[..., 1 : int(90 / ps.STEP) + 1]
        run = np.minimum.accumulate(np.minimum(np.concatenate([np.zeros_like(front[..., :1]), front], -1), 0.0), -1)[..., :-1]
        rise = np.where(run >= -15.0, front - run, 0.0).max(-1)
        lobing = np.maximum(rise, 0.0).max(-1).mean(1)
        ripple = np.sqrt(((y[:, -self.nf:] @ self.detrend.T) ** 2).mean(1))
        return np.stack([coverage, np.sqrt(con), lobing, ripple], 1)

    def __call__(self, y: np.ndarray) -> np.ndarray:
        return self.terms(y) @ np.array([10.0, 2.0, 1.5, 10.0])


# Weights of the radial shapes 1, s, s^2, s^3 with s = (r/a)^2, for each driver wavefront (see SOURCES).
def source_weights(name: str, f: float, a: float) -> np.ndarray:
    if name == "flat":
        return np.array([1, 0, 0, 0], complex)
    if name == "edge-weak":
        return np.array([1, -0.5, 0, 0], complex)
    b = 2 * np.pi * f / 343.0 * a * np.tan(np.deg2rad(10.0)) / 2
    return np.array([1, -1j * b, (-1j * b) ** 2 / 2, (-1j * b) ** 3 / 6])


class Cpu:
    """Local `horn-cli wg evaluate-batch` processes, one thread each. Every solve covers all driver wavefronts."""

    usd = 0.0

    def __enter__(self):
        exe = os.environ["WAVEOPT_HORN_CLI"]
        self.p = [subprocess.Popen([exe, "wg", "evaluate-batch", "--backend", "cpu", "--threads", "1"], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, text=True) for _ in range(os.cpu_count())]
        return self

    def solve(self, jobs):
        """A list of results per job: one per wavefront, throat resistance always from the flat piston."""
        out, todo = [None] * len(jobs), queue.SimpleQueue()
        for i in range(len(jobs)):
            todo.put(i)

        def work(p):
            while True:
                try:
                    i = todo.get_nowait()
                except queue.Empty:
                    return
                d, bands = jobs[i]
                p.stdin.write(json.dumps({"id": str(i), "design": d, "probe": {"bands": [{"freqs": f, "sizes": z} for f, z in bands],
                              "planes_deg": ps.PLANES, "theta_deg": ps.THETA.tolist(), "radial_shapes": 4}}) + "\n")
                p.stdin.flush()
                r = json.loads(p.stdout.readline())
                if "error" in r:
                    out[i] = RuntimeError(r["error"])
                    continue
                q, a = np.array(r["p"]), d["throat"]["diameter"] / 2e3
                q = q[..., 0] + 1j * q[..., 1]  # frequency, shape, plane, angle
                z = np.array(r["z"]) @ [1, 1j] / (ps.metrics.RHO_C * np.pi * a**2)
                out[i] = [{"freqs": np.array(r["freqs"]), "z": z,
                           "p": np.stack([np.tensordot(source_weights(n, f, a), q[k], 1) for k, f in enumerate(r["freqs"])])} for n in SOURCES]

        th = [threading.Thread(target=work, args=(p,)) for p in self.p]
        [t.start() for t in th]
        [t.join() for t in th]
        if any(o is None for o in out):
            raise RuntimeError("a local solver process died")
        return out

    def __exit__(self, *_):
        for p in self.p:
            p.stdin.close()
            p.wait()


def by_source(r, d: dict):
    """Results per driver wavefront, from a solve of the radial shapes."""
    if isinstance(r, Exception):
        return r
    a = d["throat"]["diameter"] / 2e3
    return [{**r, "p": np.stack([np.tensordot(source_weights(n, f, a), r["p"][k], 1) for k, f in enumerate(r["freqs"])])} for n in SOURCES]


class MultiGpu(ps.Gpu):
    """The GPU backend with every driver wavefront per solve, as `Cpu`."""

    def solve(self, jobs):
        return [by_source(r, d) for r, (d, _) in zip(super().solve(jobs, shapes=4), jobs)]


class RobustScore(Score):
    """Mean score over the driver wavefronts; the observations are stacked in SOURCES order."""

    weights = [1.0, 1.0, 1.0]

    def __call__(self, y):
        return np.average([super(RobustScore, self).__call__(q) for q in np.split(y, len(SOURCES), axis=1)], 0, self.weights)

    def terms(self, y):
        return super().terms(y) if y.shape[1] == self.nf + int(np.prod(self.shape)) else np.mean([super(RobustScore, self).terms(q) for q in np.split(y, len(SOURCES), axis=1)], 0)


# ---------------------------------------------------------------- descent

class Descent:
    def __init__(self, build: str, arm: str, x0: np.ndarray, name: str, fs: list[float]):
        self.build, self.arm, self.name, self.n = build, arm, name, DIM[arm]
        self.x, self.fs = np.array(x0, float), fs
        self.score = Score(build, np.array(fs))
        self.J, self.y, self.D = np.inf, None, None
        self.trust = 1.0
        self.path = OUT / build / f"{name}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)
        self.solves = 0
        self.bands = ps.bands_of

    def full(self, v: np.ndarray) -> np.ndarray:
        """Unit steps of this arm -> a point, kept inside the bounds."""
        x = self.x.copy()
        x[: self.n] += v * UNIT[: self.n]
        x[:NK] = np.clip(x[:NK], 0, 1)
        x[NK:] = np.clip(x[NK:], -0.9, 0.9)
        return x

    def probes(self) -> list[np.ndarray]:
        out = [self.x.copy()]
        for i in range(self.n):
            e = np.zeros(self.n)
            e[i] = STEP if not (i < NK and self.x[i] + STEP * UNIT[i] > 1) else -STEP
            out.append(self.full(e))
        return out

    def learn(self, pts: list[np.ndarray], ys: list) -> None:
        """Rebuild the linear model from a probe batch."""
        self.y = ys[0]
        self.J = float(self.score(self.y[None])[0])
        self.D = np.zeros((len(self.y), self.n))
        for i, (x, y) in enumerate(zip(pts[1:], ys[1:])):
            h = (x[i] - self.x[i]) / UNIT[i]
            if y is not None and h:
                self.D[:, i] = (y - self.y) / h

    def predict(self, V: np.ndarray) -> np.ndarray:
        return self.score(self.y + V @ self.D.T)

    def bounds(self, t: float):
        lo = np.where(np.arange(self.n) < NK, 0.0, -0.9)
        hi = np.where(np.arange(self.n) < NK, 1.0, 0.9)
        x, u = self.x[: self.n], UNIT[: self.n]
        return np.maximum((lo - x) / u, -t), np.minimum((hi - x) / u, t)

    def candidates(self) -> list[np.ndarray]:
        """Best steps of the linear model in three trust regions, pulled back until the geometry is sound."""
        out = []
        eps = 0.02
        nudge = np.concatenate([np.zeros((1, len(self.y))), eps * self.D.T, -eps * self.D.T]).astype(np.float32)
        base = self.y.astype(np.float32)
        for t in (0.4 * self.trust, self.trust, 2.0 * self.trust):
            lo, hi = self.bounds(t)

            def fun(v):
                V = np.concatenate([v[None], v + eps * np.eye(self.n), v - eps * np.eye(self.n)])
                f = self.score(base + (self.D @ v).astype(np.float32) + nudge).astype(float) + 0.01 * (V**2).sum(1) / t**2
                return f[0], (f[1 : self.n + 1] - f[self.n + 1 :]) / (2 * eps)

            v = minimize(fun, np.clip(np.zeros(self.n), lo, hi), jac=True, method="L-BFGS-B", bounds=list(zip(lo, hi)), options={"maxiter": 40}).x
            for s in (1.0, 0.6):
                for _ in range(6):
                    x = self.full(s * v)
                    if not problems(design(self.build, x)):
                        out.append(x)
                        break
                    s *= 0.7
        return out

    def tell(self, xs: list[np.ndarray], ys: list) -> None:
        """Log real solves, correct the model with them (Broyden) and move to the best."""
        got = [(float(self.score(y[None])[0]), x, y) for x, y in zip(xs, ys) if y is not None]
        got.sort(key=lambda g: -g[0])
        for J, x, y in got:
            v = (x - self.x)[: self.n] / UNIT[: self.n]
            if v @ v > 1e-9:
                self.D += np.outer(y - self.y - self.D @ v, v) / (v @ v)
            self.log(x, y, J)
        if got and got[-1][0] < self.J - 1e-3:
            J, x, y = got[-1]
            step = np.abs((x - self.x)[: self.n] / UNIT[: self.n]).max()
            self.trust = float(np.clip(step * 1.2, 0.3, 3.0))
            self.J, self.x, self.y = J, x, y
        else:
            self.trust = max(0.15, 0.4 * self.trust)

    def log(self, x, y, J):
        t = self.score.terms(y[None])[0]
        with self.path.open("a") as fh:
            fh.write(json.dumps({"J": J, "coverage": t[0], "constancy": t[1], "lobing": t[2], "ripple": t[3], "x": np.round(x, 6).tolist(),
                                 "design": design(self.build, x)}) + "\n")


def start(build: str) -> np.ndarray:
    """The best smooth horn of the pinch study."""
    src = START[build]
    rows = [json.loads(line) for f in (ps.OUT / src).glob("smooth-*.jsonl") for line in f.open()]
    u = min(rows, key=lambda r: r["J"])["u"]
    lo, hi = corner_range(build)
    x = np.zeros(NK + len(MODES))
    x[: NK - 1] = u
    x[NK - 1] = (ps.BUILDS[build]["rim"]["corner_radius"] - lo) / (hi - lo)
    return x


def run(gpu, runs, points: list[list[np.ndarray]]) -> list[list]:
    bands = (lambda fs: runs[0].bands(fs)) if isinstance(gpu, (Cpu, MultiGpu)) else lambda fs: [(fs, ps.SEARCH_SIZES)]
    jobs = [(design(r.build, x), bands(r.fs)) for r, xs in zip(runs, points) for x in xs]
    res = iter(gpu.solve(jobs))
    out = []
    for r, xs in zip(runs, points):
        got = [next(res) for _ in xs]
        r.solves += len(xs)
        out.append([None if isinstance(g, Exception) else np.concatenate([observe(q) for q in g]) if isinstance(g, list) else observe(g) for g in got])
    return out


def stage_descend(a):
    runs = []
    for b in a.builds:
        fs = ps.freqs(b, a.freqs)
        x0 = start(b)
        for arm in a.arms:
            if a.resume:  # carry on from the best point of an earlier run
                rows = [json.loads(line) for line in (OUT / b / f"{a.resume}-{arm}.jsonl").open()]
                x0 = pad(min(rows, key=lambda r: r["J"])["x"])
            for k in range(a.starts):
                x = x0.copy()
                if k:  # a rough start: random smooth bumps, the same for every arm that has them
                    rng = np.random.default_rng(100 * k)
                    for _ in range(200):
                        x = x0.copy()
                        x[NK : DIM[arm]] = 0.12 * rng.standard_normal(DIM[arm] - NK)
                        if not problems(design(b, x)):
                            break
                runs.append(Descent(b, arm, x, f"{a.tag}-{arm}" + (f"-{k}" if k else ""), fs))
    with ThreadPoolExecutor(2) as pool, ps.Gpu() as gpu:
        for k in range(a.rounds):
            t0 = time.time()
            pts = [r.probes() for r in runs]
            for r, p, y in zip(runs, pts, run(gpu, runs, pts)):
                if y[0] is None:
                    raise RuntimeError(f"{r.build} {r.name}: the base point failed")
                r.learn(p, y)
                r.log(p[0], y[0], r.J)
                if k == 0:
                    np.savez(OUT / r.build / f"{r.name}-jacobian.npz", D=r.D, y=r.y, x=r.x, fs=r.fs)
            for _ in range(a.inner):
                pts = list(pool.map(Descent.candidates, runs))
                for r, p, y in zip(runs, pts, run(gpu, runs, pts)):
                    r.tell(p, y)
            print(f"round {k} {time.time() - t0:.0f}s ${gpu.usd:.2f} {sum(r.solves for r in runs)} solves | "
                  + "  ".join(f"{r.build}:{r.name}={r.J:.2f}({r.trust:.1f})" for r in runs), flush=True)


SOURCES = {
    "flat": lambda r, k, a: np.ones_like(r),
    # Spherical wavefront leaving the exit at 10 degrees half-angle: the edge lags.
    "diverging": lambda r, k, a: np.exp(-1j * k * r**2 * np.tan(np.deg2rad(10.0)) / (2 * a)),
    # Half the velocity at the edge.
    "edge-weak": lambda r, k, a: 1.0 - 0.5 * (r / a) ** 2,
}


def solve_local(d: dict, fs: list[float], source: str = "flat", threads: int = 2, sizes=None) -> dict:
    """A CPU solve with a chosen velocity over the driver exit."""
    mesh = ps.geometry.bem_mesh(d, "quick", sizes=list(sizes or ps.FINE_SIZES))
    m = mesh["mesh"]
    v, tri = np.asarray(m["vertices"], float) * 1e-3, np.asarray(m["triangles"])
    c = v[tri].mean(1)
    a = d["throat"]["diameter"] / 2e3
    on = np.asarray(m["tags"]) == 2
    r = np.minimum(np.hypot(c[:, 0], c[:, 1]), a)
    ev = np.array([np.where(on, SOURCES[source](r, 2 * np.pi * f / 343.0, a), 0.0) for f in fs], complex)
    pts = []
    for az in np.deg2rad(ps.PLANES):
        t = np.deg2rad(ps.THETA)
        pts.append(ps.DIST * np.column_stack([np.sin(t) * np.cos(az), np.sin(t) * np.sin(az), np.cos(t)]))
    rows: list[dict] = []
    spec = ps.SolveSpec(frequencies_hz=fs, step_deg=90.0, distance_m=ps.DIST, extra_points_m=np.vstack(pts).tolist(),
                        element_velocities_by_frequency=None if source == "flat" else ev)
    ps.RustBem(threads=threads, precision="f32").solve(mesh, spec, rows.append)
    rows.sort(key=lambda q: q["freq"])
    return {"freqs": np.array(fs), "p": np.array([q["extra"] for q in rows]).reshape(len(fs), len(ps.PLANES), len(ps.THETA)),
            "z": np.array([q["z"] for q in rows]) / (ps.metrics.RHO_C * np.pi * a**2), "triangles": len(tri)}


def pad(x) -> np.ndarray:
    """A saved point, with zeros for bumps added to the basis since."""
    return np.concatenate([x, np.zeros(NK + len(MODES) - len(x))])


def finalist(build: str, arm: str) -> dict:
    rows = [json.loads(line) for f in (OUT / build).glob(f"[a-q]-{arm}.jsonl") for line in f.open()]
    return min(rows, key=lambda r: r["J"])


def stage_validate(a):
    """Finalists on the fine mesh at frequencies the search never saw; with bumps removed; bumps 15 % too shallow or
    too deep; and with other wavefronts from the driver."""
    for b in a.builds:
        path = OUT / b / "validate.json"
        out = json.loads(path.read_text()) if path.exists() else {}
        fs = ps.freqs(b, 24, 0.5)
        full, knobs = finalist(b, "full")["design"], finalist(b, "knobs")["design"]

        def edit(f):
            d = copy.deepcopy(full)
            d["sculpt"] = [q for q in (f(dict(q)) for q in d["sculpt"]) if q]
            return d

        scaled = lambda k: edit(lambda q: {**q, "amount": q["amount"] * k})  # noqa: E731
        todo = [("knobs", knobs, "flat"), ("full", full, "flat"), ("full, no bumps", edit(lambda q: None), "flat")]
        if b in ("rect14", "square2in", "rect2in"):
            todo += [("full, throat bumps only", edit(lambda q: q if q["position"] < 0.4 else None), "flat"),
                     ("full, mouth bumps only", edit(lambda q: q if q["position"] > 0.4 else None), "flat"),
                     ("full, lobes only", edit(lambda q: q if q["harmonic"] else None), "flat"),
                     ("full, bumps x0.85", scaled(0.85), "flat"), ("full, bumps x1.15", scaled(1.15), "flat")]
            todo += [(f"{n}, {src} source", d, src) for src in ("diverging", "edge-weak") for n, d in (("knobs", knobs), ("full", full))]
        for name, d, src in todo:
            if out.get(name, {}).get("design") == d:
                continue
            t0 = time.time()
            r = solve_local(d, fs, src)
            s = ps.score(r, b)
            lvl = 20 * np.log10(np.maximum(np.abs(r["p"]), 1e-12))
            out[name] = {"design": d, "source": src, "freqs": fs, "triangles": r["triangles"], **s, "z_re": r["z"].real.tolist(),
                         "axis_db": lvl[:, 0, 0].round(2).tolist(), "level": (lvl - lvl[:, :1, :1]).round(2).tolist()}
            path.write_text(json.dumps(out))
            print(f"{b:10s} {name:28s} J={s['J']:6.3f} cov={s['coverage']:.3f} con={s['constancy']:.2f} lob={s['lobing']:.2f} "
                  f"rip={s['ripple']:.3f}  {time.time() - t0:.0f}s", flush=True)


def stage_robust(a):
    """Descend on the mean score over three driver wavefronts, on the CPU. Each round uses another frequency grid, so
    a design cannot settle between the lines of one; only the last round's scores are comparable with each other."""
    with Cpu() as cpu:
        for b in a.builds:
            runs = []
            for arm in a.arms:
                x0 = pad(finalist(b, arm)["x"])
                x0[NK:] *= 0.7 if arm != "knobs" else 0.0
                r = Descent(b, arm, x0, f"r-{arm}", ps.freqs(b, a.freqs))
                r.trust = 0.7
                runs.append(r)
            for k in range(a.rounds):
                t0 = time.time()
                fs = ps.freqs(b, a.freqs, 0.5 * (k % 2))
                for r in runs:
                    r.fs, r.score = fs, RobustScore(b, np.array(fs))
                pts = [r.probes() for r in runs]
                for r, p, y in zip(runs, pts, run(cpu, runs, pts)):
                    r.learn(p, y)
                    r.trust = max(r.trust, 0.4)
                first = [r.J for r in runs]
                for _ in range(a.inner):
                    pts = [r.candidates() for r in runs]
                    for r, p, y in zip(runs, pts, run(cpu, runs, pts)):
                        r.tell(p, y)
                for r in runs:
                    with (OUT / b / f"{r.name}-rounds.jsonl").open("a" if k else "w") as fh:
                        fh.write(json.dumps({"round": k, "J": r.J, "x": np.round(r.x, 6).tolist(), "design": design(b, r.x)}) + "\n")
                print(f"{b} round {k} {time.time() - t0:.0f}s | " + "  ".join(f"{r.name} {j:.2f} -> {r.J:.2f} (trust {r.trust:.1f})" for r, j in zip(runs, first)), flush=True)


def top_freqs(shift: float) -> list[float]:
    """Twelve of twenty frequencies in 8-18 kHz, so the top octave carries most of the score."""
    grid = lambda lo, hi, n: [float(q) for q in lo * (hi / lo) ** ((np.arange(n) + 0.5 * shift) / (n - 0.5))]  # noqa: E731
    return grid(1000.0, 7200.0, 8) + grid(8000.0, 18000.0, 12)


TOP_SIZES = [[3.8, 13.0, 40.0, 80.0], [3.0, 8.0, 30.0, 60.0], [2.0, 5.0, 20.0, 45.0]]  # to 3.2 kHz, 7.6 kHz and the top


def top_bands(fs):
    edges = [0, 3200, 7600, 1e9]
    return [(sub, z) for lo, hi, z in zip(edges, edges[1:], TOP_SIZES) if (sub := [f for f in fs if lo <= f < hi])]


def last_round(build: str, name: str) -> np.ndarray:
    return pad(json.loads((OUT / build / f"{name}-rounds.jsonl").read_text().splitlines()[-1])["x"])


def stage_top(a):
    """Widen the top octave: near-exit bumps, a score weighted to 8-18 kHz, all driver wavefronts."""
    b = a.build
    RobustScore.weights = a.weights
    with (MultiGpu() if a.gpu else Cpu()) as cpu, ThreadPoolExecutor(2) as pool:
        first = {"knobs": "r-knobs", "near": "r-full"}
        runs = [Descent(b, arm, last_round(b, a.resume and f"{a.resume}-{arm}" or first[arm]), f"{a.tag}-{arm}", top_freqs(0)) for arm in a.arms]
        for k in range(a.rounds):
            t0 = time.time()
            fs = top_freqs(k % 2)
            for r in runs:
                r.bands, r.fs, r.score = top_bands, fs, RobustScore(b, np.array(fs))
            pts = [r.probes() for r in runs]
            for r, p, y in zip(runs, pts, run(cpu, runs, pts)):
                r.learn(p, y)
                r.trust = max(r.trust, 0.5)
            first = [r.J for r in runs]
            for _ in range(a.inner):
                pts = list(pool.map(Descent.candidates, runs))
                for r, p, y in zip(runs, pts, run(cpu, runs, pts)):
                    r.tell(p, y)
            for r in runs:
                with (OUT / b / f"{r.name}-rounds.jsonl").open("a" if k else "w") as fh:
                    fh.write(json.dumps({"round": k, "J": r.J, "x": np.round(r.x, 6).tolist(), "design": design(b, r.x)}) + "\n")
            print(f"{b} round {k} {time.time() - t0:.0f}s | " + "  ".join(f"{r.name} {j:.2f} -> {r.J:.2f} (trust {r.trust:.1f})" for r, j in zip(runs, first)) + f"  ${cpu.usd:.2f}", flush=True)


def stage_selftest(a):
    """The fast score equals pinch_study.score; the screen's geometry is accepted."""
    for b in ("rect", "square"):
        rows = json.loads((ps.OUT / b / "validate.json").read_text())
        for n, r in list(rows.items())[:6]:
            y = np.concatenate([np.array(r["level"]).ravel(), r["z_re"]])
            t = Score(b, np.array(r["freqs"])).terms(y[None])[0]
            print(b, n, np.round(t - [r[k] for k in ("coverage", "constancy", "lobing", "ripple")], 4))
    for b in START:
        x = start(b)
        t = time.time()
        d = Descent(b, "full", x, "selftest", ps.freqs(b, 19))
        errs = [e for p in d.probes() for e in ps.geometry.check(design(b, p))["findings"] if e["level"] == "error"]
        print(b, "start problems", problems(design(b, x)), "probe errors", len(errs), f"{time.time() - t:.1f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="stage", required=True)
    sp.add_parser("selftest").set_defaults(fn=stage_selftest)
    q = sp.add_parser("descend")
    q.add_argument("--builds", nargs="+", choices=START, default=["rect", "square", "rect14", "square2in"])
    q.add_argument("--arms", nargs="+", choices=DIM, default=list(DIM))
    q.add_argument("--rounds", type=int, default=6)
    q.add_argument("--inner", type=int, default=3)
    q.add_argument("--starts", type=int, default=1)
    q.add_argument("--freqs", type=int, default=19)
    q.add_argument("--tag", default="a")
    q.add_argument("--resume", help="tag of an earlier run to continue from")
    q.set_defaults(fn=stage_descend)
    q = sp.add_parser("robust")
    q.add_argument("--builds", nargs="+", choices=START, default=["rect14", "square2in", "square"])
    q.add_argument("--arms", nargs="+", choices=DIM, default=["knobs", "full"])
    q.add_argument("--rounds", type=int, default=5)
    q.add_argument("--inner", type=int, default=2)
    q.add_argument("--freqs", type=int, default=19)
    q.set_defaults(fn=stage_robust)
    q = sp.add_parser("top")
    q.add_argument("--build", choices=START, default="rect14")
    q.add_argument("--rounds", type=int, default=6)
    q.add_argument("--inner", type=int, default=2)
    q.add_argument("--gpu", action="store_true")
    q.add_argument("--arms", nargs="+", choices=["knobs", "near"], default=["knobs", "near"])
    q.add_argument("--tag", default="t")
    q.add_argument("--resume", help="tag of an earlier top run to continue from")
    q.add_argument("--weights", nargs=3, type=float, default=[1, 1, 1], help="share of the flat, diverging and edge-weak drivers")
    q.set_defaults(fn=stage_top)
    q = sp.add_parser("validate")
    q.add_argument("--builds", nargs="+", choices=START, default=["square2in", "rect14", "square", "rect"])
    q.set_defaults(fn=stage_validate)
    a = ap.parse_args()
    a.fn(a)
