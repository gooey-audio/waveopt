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
import sys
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
MODES = [(m, *k) for m in HARMONICS for k in KNOTS]
DIM = {"knobs": NK, "rings": NK + len(KNOTS), "full": NK + len(MODES)}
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
    if c["min_flare_slope"] < -0.7:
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
        for t in (0.4 * self.trust, self.trust, 2.0 * self.trust):
            lo, hi = self.bounds(t)

            def fun(v):
                V = np.concatenate([v[None], v + eps * np.eye(self.n), v - eps * np.eye(self.n)])
                f = self.predict(V) + 0.01 * (V**2).sum(1) / t**2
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
    jobs = [(design(r.build, x), [(r.fs, ps.SEARCH_SIZES)]) for r, xs in zip(runs, points) for x in xs]
    res = iter(gpu.solve(jobs))
    out = []
    for r, xs in zip(runs, points):
        got = [next(res) for _ in xs]
        r.solves += len(xs)
        out.append([None if isinstance(g, Exception) else observe(g) for g in got])
    return out


def stage_descend(a):
    runs = []
    for b in a.builds:
        fs = ps.freqs(b, a.freqs)
        x0 = start(b)
        for arm in a.arms:
            if a.resume:  # carry on from the best point of an earlier run
                rows = [json.loads(line) for line in (OUT / b / f"{a.resume}-{arm}.jsonl").open()]
                x0 = np.array(min(rows, key=lambda r: r["J"])["x"])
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
    a = ap.parse_args()
    a.fn(a)
