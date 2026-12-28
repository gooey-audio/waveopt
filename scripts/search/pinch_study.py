#!/usr/bin/env python3
"""Throat-pinch study: does folding the wall near the throat improve a waveguide, all else equal?

A paired experiment instead of a gallery. Each build optimises the same smooth OS-SE horn twice with the same
optimiser, budget, seeds and bounds: once plain ("smooth") and once with the `pinch` knobs added ("pinch"). A
"petal" arm gives the older organic petals the same chance. The objective looks at the whole forward balloon
(five planes, not just H and V), because diagonal control is what X-shaped horns are claimed to improve.

    pinch_study.py converge                         mesh convergence of the search mesh on folded horns
    pinch_study.py search   --build rect --arm pinch --seed 1 --evals 260    one run, local CPU
    pinch_study.py gpu      --seeds 1 2 3 --evals 400                        every run at once on Modal GPUs
    pinch_study.py gpu      --warm --seeds 1 2 --evals 300                   start both arms from the best smooth horn
    pinch_study.py validate --gpu                  finer mesh, unseen frequencies, pinch-removed ablation

Method and results: docs/research/throat-pinch.md. Needs release builds of horn-cli and horn-bem and python/.venv;
the GPU stages also need bun, Modal credentials and a committed solver (tools/wgsearch). PINCH_BUDGET_USD caps
what all GPU stages may spend together (runs/pinch-study/spend.jsonl).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("PINCH_OUT", ROOT / "runs" / "pinch-study")).resolve()
os.environ.setdefault("WAVEOPT_HORN_CLI", str(ROOT / "target" / "release" / "horn-cli"))
os.environ.setdefault("WAVEOPT_HORN_BEM", str(ROOT / "target" / "release" / "horn-bem"))
sys.path.insert(0, str(ROOT / "python"))

from waveopt_studio import geometry, metrics  # noqa: E402
from waveopt_studio.beat.request import SolveSpec  # noqa: E402
from waveopt_studio.explore import put  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

# ---------------------------------------------------------------- problem

PLANES = [0.0, 22.5, 45.0, 67.5, 90.0]  # azimuths of the observed half-planes; both mirrors cover the rest
STEP = 5.0
THETA = np.arange(0.0, 180.0 + STEP / 2, STEP)
DIST = 2.0

BUILDS = {
    # An X33-like rectangular horn: 1" exit, flush in a cabinet front.
    "rect": {
        "title": "Rectangular 310 x 180 mm mouth, 1 in exit",
        "target": (90.0, 60.0),
        "band": (1000.0, 16000.0),
        "rim": {"shape": "rectangle", "width": 310.0, "height": 180.0, "corner_radius": 14.0, "exponent": 4.0},
        "depth": (110.0, 200.0),
        "box": (350.0, 220.0, 260.0),
    },
    # A Solana-like square horn (its woofer ports are not modelled).
    "square": {
        "title": "Square 300 x 300 mm mouth, 1 in exit",
        "target": (90.0, 90.0),
        "band": (1000.0, 16000.0),
        "rim": {"shape": "rectangle", "width": 300.0, "height": 300.0, "corner_radius": 20.0, "exponent": 4.0},
        "depth": (90.0, 200.0),
        "box": (340.0, 340.0, 260.0),
    },
    # The same mouth on a 2 in exit, which beams by itself from about 5 kHz: the case where folds near the throat
    # have a job that the mouth and the wall angle cannot do.
    "square2in": {
        "title": "Square 300 x 300 mm mouth, 2 in exit",
        "throat": 50.8,
        "target": (90.0, 90.0),
        "band": (1000.0, 16000.0),
        "rim": {"shape": "rectangle", "width": 300.0, "height": 300.0, "corner_radius": 20.0, "exponent": 4.0},
        "depth": (90.0, 200.0),
        "box": (340.0, 340.0, 260.0),
    },
}

BASE_KNOBS = [
    ("depth", None, None),
    ("profile.guide_fraction", 0.55, 0.98),
    ("profile.os_k", 0.2, 3.0),
    ("profile.term_s", 0.1, 1.2),
    ("profile.term_s_hv", -0.3, 0.5),
    ("profile.term_n", 2.0, 8.0),
    ("morph.fixed_part", 0.0, 0.5),
    ("morph.rate", 1.0, 5.0),
]
PINCH_KNOBS = [
    ("pinch.side", -0.2, 0.6),
    ("pinch.top", -0.2, 0.6),
    ("pinch.diagonal", -0.2, 0.4),
    ("pinch.position", 0.05, 0.6),
    ("pinch.span", 0.15, 0.8),  # release = position + span, capped at 1
    ("pinch.sharpness", 1.0, 5.0),
    ("pinch.relief", 0.0, 1.0),
]
PETAL_KNOBS = [
    ("organic.petal_depth", -12.0, 12.0),
    ("organic.petal_roundness", 0.5, 3.0),
    ("organic.swell_position", 0.2, 0.8),
    ("organic.swell_width", 0.2, 1.0),
    ("organic.count_u", 0.0, 1.0),
]
ARMS = {"smooth": BASE_KNOBS, "pinch": BASE_KNOBS + PINCH_KNOBS, "petal": BASE_KNOBS + PETAL_KNOBS}


def knobs(build: str, arm: str):
    return [(k, *(BUILDS[build]["depth"] if k == "depth" else (lo, hi))) for k, lo, hi in ARMS[arm]]


def design(build: str, arm: str, u) -> dict:
    b = BUILDS[build]
    v = {k: lo + float(np.clip(x, 0, 1)) * (hi - lo) for (k, lo, hi), x in zip(knobs(build, arm), u)}
    d = {
        "name": f"{build} {arm}",
        "throat": {"diameter": b.get("throat", 25.4), "angle_deg": 0.0},
        "rim": dict(b["rim"]),
        "depth": round(v.pop("depth"), 2),
        "profile": {"coverage_mode": "auto", "coverage_h_deg": b["target"][0], "coverage_v_deg": b["target"][1], "term_q": 0.995},
        "creases": [],
        "morph": {"fixed_part": 0.0, "rate": 2.0},
        "flutes": {"count": 0, "depth": 0.0},
        "mount": {"mode": "baffle", "baffle_width": b["box"][0], "baffle_height": b["box"][1], "box_depth": b["box"][2], "edge_radius": 12.0},
        "faceplate": {"margin": 5.0, "thickness": 6.0, "corner_radius": 14.0, "hole_count": 0},
        "print": {"wall": 4.0, "rear_thickness": 12.0},
    }
    if arm == "pinch":
        d["pinch"] = {"enabled": True, "release": round(min(1.0, v["pinch.position"] + v.pop("pinch.span")), 4)}
    if arm == "petal":
        n = [4, 6, 8, 10, 12][min(4, int(v.pop("organic.count_u") * 5))]
        d["organic"] = {"enabled": True, "petal_count": n}
    for k, x in v.items():
        put(d, k, round(x, 4))
    return d


def problems(d: dict) -> list[str]:
    """Geometry rules shared by every arm. Folds may narrow a wall locally, but no arm may choke the section."""
    c = geometry.check(d)
    bad = [f["code"] for f in c["findings"] if f["level"] == "error" or f["code"] in ("sharp_crease", "mouth_angle")]
    if c["min_area_ratio"] < 0.97:
        bad.append("choke")
    if c["min_wall_radius_mm"] < 5.0:
        bad.append("throat gap < 5 mm radius")
    if c["min_flare_slope"] < -0.35:
        bad.append("undercut")
    return bad


# ---------------------------------------------------------------- solve and score

SEARCH_SIZES = [3.2, 10.0, 28.0, 50.0]  # throat, mouth, baffle, rear (mm)
# The search solves each part of the band on the coarsest mesh that holds it: (up to Hz, sizes).
SEARCH_BANDS = [(3200.0, [4.5, 17.0, 45.0, 80.0]), (7000.0, [3.8, 13.0, 40.0, 80.0]), (1e9, [3.2, 10.0, 36.0, 70.0])]


def freqs(build: str, n: int, offset: float = 0.0) -> list[float]:
    lo, hi = BUILDS[build]["band"]
    k = np.arange(n) + offset
    return [float(x) for x in lo * (hi / lo) ** (k / (n - 1)) if x <= hi * 1.0001]


def solve(d: dict, fs: list[float], sizes=SEARCH_SIZES, threads: int = 1, precision: str = "f32") -> dict:
    """Balloon pressures [frequency, plane, theta], throat impedance and mesh size. Cached by request."""
    head = hashlib.sha256(Path(os.environ["WAVEOPT_HORN_BEM"]).read_bytes()).hexdigest()[:12]
    mesh = geometry.bem_mesh(d, "quick", sizes=list(sizes))
    key = hashlib.sha256(json.dumps([mesh["mesh"], fs, precision, head, PLANES, STEP], sort_keys=True).encode()).hexdigest()[:20]
    path = OUT / "cache" / f"{key}.npz"
    if path.exists():
        z = np.load(path)
        return {"freqs": np.asarray(fs), "p": z["p"], "z": z["z"], "triangles": int(z["n"])}
    pts = []
    for az in np.deg2rad(PLANES):
        t = np.deg2rad(THETA)
        pts.append(DIST * np.column_stack([np.sin(t) * np.cos(az), np.sin(t) * np.sin(az), np.cos(t)]))
    rows: list[dict] = []
    spec = SolveSpec(frequencies_hz=fs, step_deg=90.0, distance_m=DIST, extra_points_m=np.vstack(pts).tolist())
    RustBem(threads=threads, precision=precision).solve(mesh, spec, rows.append)
    rows.sort(key=lambda r: r["freq"])
    p = np.array([r["extra"] for r in rows]).reshape(len(rows), len(PLANES), len(THETA))
    zt = np.array([r["z"] for r in rows]) / (metrics.RHO_C * np.pi * (d["throat"]["diameter"] / 2e3) ** 2)
    n = len(mesh["mesh"]["triangles"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")  # a full disk must not leave a truncated entry
    np.savez(tmp, p=p, z=zt, n=n)
    tmp.replace(path)
    return {"freqs": np.asarray(fs), "p": p, "z": zt, "triangles": n}


def solve_banded(d: dict, fs: list[float], threads: int = 1) -> dict:
    parts = [solve(d, sub, sizes=sizes, threads=threads) for sub, sizes in bands_of(fs)]
    return {"freqs": np.concatenate([p["freqs"] for p in parts]), "p": np.concatenate([p["p"] for p in parts]),
            "z": np.concatenate([p["z"] for p in parts]), "triangles": max(p["triangles"] for p in parts)}


class Gpu:
    """Batches of probes on Modal GPUs through tools/wgsearch/src/serve.ts. Use as a context manager: leaving it
    closes the sandboxes. Spend is logged, and all sessions together stop at PINCH_BUDGET_USD."""

    LEDGER = OUT / "spend.jsonl"

    def __enter__(self):
        spent = sum(json.loads(x)["usd"] for x in self.LEDGER.read_text().splitlines()) if self.LEDGER.exists() else 0.0
        left = float(os.environ.get("PINCH_BUDGET_USD", "5")) - spent
        if left <= 0.05:
            raise SystemExit(f"GPU budget used: ${spent:.2f}")
        self.usd, self.last = 0.0, {}
        bun = shutil.which("bun") or os.environ["BUN"]
        self.p = subprocess.Popen([bun, "src/serve.ts", "--cap", f"{left:.3f}", "--cache", str(OUT / "gpu-cache")],
                                  cwd=ROOT / "tools" / "wgsearch", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.t = threading.Thread(target=self._stderr, daemon=True)
        self.t.start()
        print(f"GPU session: ${spent:.2f} spent before, ${left:.2f} left", flush=True)
        return self

    def _stderr(self):
        for line in self.p.stderr:
            if "{" in line and line.startswith("[spend]"):
                self.last = json.loads(line[line.index("{"):])
                self.usd = self.last["est_cost_usd"]
            else:
                print(line.rstrip(), file=sys.stderr, flush=True)

    def solve(self, jobs: list[tuple[dict, list[tuple[list[float], list[float]]]]], shapes: int = 0) -> list[dict | Exception]:
        """jobs: (design, [(frequencies, mesh sizes)]). Results as `solve`, in order. With `shapes`, `p` is
        [frequency, radial velocity shape, plane, theta]."""
        extra = {"radial_shapes": shapes} if shapes else {}
        reqs = [{"design": d, "tier": "quick", "probe": {"bands": [{"freqs": f, "sizes": z} for f, z in bands],
                 "planes_deg": PLANES, "theta_deg": THETA.tolist(), **extra}} for d, bands in jobs]
        self.p.stdin.write(json.dumps(reqs) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(f"the GPU server stopped (exit {self.p.wait()}); spend {self.last}")
        out = []
        for r, (d, _) in zip(json.loads(line), jobs):
            if "error" in r:
                out.append(RuntimeError(r["error"]))
                continue
            p, z = np.array(r["p"]), np.array(r["z"])
            out.append({"freqs": np.array(r["freqs"]), "p": p[..., 0] + 1j * p[..., 1],
                        "z": (z[:, 0] + 1j * z[:, 1]) / (metrics.RHO_C * np.pi * (d["throat"]["diameter"] / 2e3) ** 2), "triangles": max(r["unknowns"]),
                        "solve_s": r["timings"]["total_s"]})
        return out

    def __exit__(self, kind, *_):
        if kind:  # interrupted or failed: do not let a batch in flight run on, billed
            self.p.terminate()
        self.p.stdin.close()
        try:
            self.p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            self.p.terminate()
            self.p.wait(timeout=60)
        self.t.join(timeout=10)
        OUT.mkdir(parents=True, exist_ok=True)
        with self.LEDGER.open("a") as fh:
            fh.write(json.dumps({"at": time.strftime("%F %T"), "argv": sys.argv[1:], "usd": self.usd, **self.last}) + "\n")
        print(f"GPU session: {self.last}", flush=True)


def bands_of(fs: list[float]) -> list[tuple[list[float], list[float]]]:
    out, lo = [], 0.0
    for hi, sizes in SEARCH_BANDS:
        sub = [f for f in fs if lo < f <= hi]
        if sub:
            out.append((sub, sizes))
        lo = hi
    return out


def target_widths(build: str) -> np.ndarray:
    """Beamwidth wanted in each plane: an elliptical beam between the H and V targets."""
    h, v = BUILDS[build]["target"]
    a = np.deg2rad(PLANES)
    return 1.0 / np.sqrt((np.cos(a) / h) ** 2 + (np.sin(a) / v) ** 2)


def mouth_limit(build: str, f: np.ndarray) -> np.ndarray:
    """Narrowest beam the mouth can hold [frequency, plane] (Keele: 25 400 deg Hz m), so no arm is charged for a
    width that its mouth cannot reach."""
    hw, hh = BUILDS[build]["rim"]["width"] / 2e3, BUILDS[build]["rim"]["height"] / 2e3
    a = np.deg2rad(PLANES)
    reach = np.minimum(hw / np.maximum(np.cos(a), 1e-9), hh / np.maximum(np.sin(a), 1e-9))
    return np.minimum(25400.0 / (f[:, None] * 2 * reach), 180.0)


def score(r: dict, build: str) -> dict:
    """Terms of the objective (all smaller is better).

    coverage   RMS octaves between the -6 dB width and the target (or the mouth's limit, where that is wider),
               over frequency and the five planes
    constancy  RMS dB by which the pattern inside the target beam x 1.33 changes with frequency, above the
               mouth's control frequency in each plane
    lobing     mean dB of re-rise off axis (worst plane at each frequency)
    ripple     RMS of the normalised throat resistance about a smooth trend
    """
    f = r["freqs"]
    lvl = 20 * np.log10(np.maximum(np.abs(r["p"]), 1e-12))
    nrm = lvl - lvl[:, :1, :1]
    tgt = target_widths(build)
    sym = np.concatenate([-THETA[:0:-1], THETA])
    bw = np.array([[metrics.beamwidth(np.concatenate([row[:0:-1], row]), sym) for row in fr] for fr in nrm])
    limit = mouth_limit(build, f)
    err = np.log2(np.maximum(bw, 5.0) / np.maximum(tgt, limit))
    # Quarter-turn quadrature: the end planes stand for half a wedge.
    w = np.array([0.5, 1, 1, 1, 0.5]) / 4.0
    coverage = float(np.sqrt((err**2 @ w).mean()))
    var = []
    for j, t in enumerate(tgt):
        inside = THETA <= min(90.0, 0.5 * t * 1.33)
        clipped = np.maximum(nrm[limit[:, j] <= t][:, j, inside], -15.0)
        var.append((clipped - clipped.mean(0)) ** 2)
    constancy = float(np.sqrt(sum(wi * v.mean() for wi, v in zip(w, var))))
    reb = np.array([[metrics.rebound_db(np.concatenate([row[:0:-1], row]), sym) for row in fr] for fr in nrm])
    lobing = float(reb.max(1).mean())
    x = np.log2(f)
    re = r["z"].real
    ripple = float(np.sqrt(np.mean((re - np.polyval(np.polyfit(x, re, 3), x)) ** 2)))
    out = {"coverage": coverage, "constancy": constancy, "lobing": lobing, "ripple": ripple,
           "coverage_by_plane": [float(np.sqrt((err[:, j] ** 2).mean())) for j in range(len(PLANES))],
           "beamwidth": bw.round(1).tolist(), "target": tgt.round(1).tolist()}
    # Weights turn each term into comparable units: 0.1 oct ~ 0.5 dB ~ 0.67 dB ~ 0.1 rho c.
    out["J"] = 10 * coverage + 2 * constancy + 1.5 * lobing + 10 * ripple
    return out


# ---------------------------------------------------------------- optimiser

def cma(ok, n: int, evals: int, seed: int, sigma: float = 0.25, lam: int | None = None, start=None):
    """Plain CMA-ES on the unit cube (Hansen's tutorial constants); out-of-range steps are clipped and penalised.

    A generator: it yields the points of a generation and is sent their values. `ok(x)` is the geometry check;
    a rejected draw is drawn again and costs no solve."""
    rng = np.random.default_rng(seed)
    lam = lam or 4 + int(3 * np.log(n))
    mu = lam // 2
    w = np.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
    w /= w.sum()
    me = 1 / (w**2).sum()
    cs, cc = (me + 2) / (n + me + 5), (4 + me / n) / (n + 4 + 2 * me / n)
    c1 = 2 / ((n + 1.3) ** 2 + me)
    cmu = min(1 - c1, 2 * (me - 2 + 1 / me) / ((n + 2) ** 2 + me))
    damp = 1 + 2 * max(0, np.sqrt((me - 1) / (n + 1)) - 1) + cs
    chi = np.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
    m, C, ps, pc = np.full(n, 0.5) if start is None else np.array(start, float), np.eye(n), np.zeros(n), np.zeros(n)
    used, gen = 0, 0
    while used < evals:
        D, B = np.linalg.eigh(C)
        D = np.sqrt(np.maximum(D, 1e-12))
        xs, ys, cs_ = [], [], []
        for _ in range(4000):
            y = B @ (D * rng.standard_normal(n))
            x = m + sigma * y
            c = np.clip(x, 0, 1)
            if ok(c):
                xs.append(x), ys.append(y), cs_.append(c)
                if len(xs) == lam:
                    break
        if len(xs) < lam:
            return
        used += lam
        vals = yield cs_
        fs = [v + 5 * ((x - c) ** 2).sum() for v, x, c in zip(vals, xs, cs_)]
        order = np.argsort(fs)[:mu]
        yw = w @ np.array(ys)[order]
        m = np.clip(m + sigma * yw, -0.05, 1.05)
        ps = (1 - cs) * ps + np.sqrt(cs * (2 - cs) * me) * (B @ ((B.T @ yw) / D))
        gen += 1
        hs = np.linalg.norm(ps) / np.sqrt(1 - (1 - cs) ** (2 * gen)) < (1.4 + 2 / (n + 1)) * chi
        pc = (1 - cc) * pc + hs * np.sqrt(cc * (2 - cc) * me) * yw
        Y = np.array(ys)[order]
        C = (1 - c1 - cmu) * C + c1 * (np.outer(pc, pc) + (1 - hs) * cc * (2 - cc) * C) + cmu * (Y.T * w) @ Y
        sigma *= float(np.exp((cs / damp) * (np.linalg.norm(ps) / chi - 1)))
        sigma = min(sigma, 0.5)


class Run:
    """One optimisation: an arm of a build from one seed, logged point by point."""

    def __init__(self, build: str, arm: str, seed: int, evals: int, fs: list[float], start=None, suffix: str = ""):
        self.build, self.arm, self.fs = build, arm, fs
        self.name = f"{arm}{suffix}-{seed}"
        self.path = OUT / build / f"{self.name}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)
        self.best, self.count, self.t0 = np.inf, 0, time.time()
        self.rejected = 0
        self.gen = cma(self.ok, len(ARMS[arm]), evals, 1000 * seed + 7, start=start, sigma=0.25 if start is None else 0.12)
        self.points: list | None = None

    def ok(self, u) -> bool:
        bad = problems(design(self.build, self.arm, u))
        self.rejected += bool(bad)
        return not bad

    def ask(self, values=None) -> bool:
        try:
            self.points = self.gen.send(values)
        except StopIteration:
            self.points = None
        return self.points is not None

    def designs(self) -> list[dict]:
        return [design(self.build, self.arm, u) for u in self.points]

    def tell(self, results: list) -> list[float]:
        vals = []
        with self.path.open("a") as fh:
            for u, r in zip(self.points, results):
                if isinstance(r, Exception):
                    print(f"{self.build} {self.name}: {r}", flush=True)
                    vals.append(50.0)
                    continue
                s = score(r, self.build)
                self.count += 1
                self.best = min(self.best, s["J"])
                fh.write(json.dumps({"i": self.count, "u": [round(float(x), 6) for x in u], "design": design(self.build, self.arm, u),
                                     "rejected": self.rejected, **s}) + "\n")
                vals.append(s["J"])
        return vals


def stage_search(a):
    fs = freqs(a.build, a.freqs)
    run = Run(a.build, a.arm, a.seed, a.evals, fs)
    more = run.ask()
    while more:
        vals = run.tell([solve_banded(d, fs) for d in run.designs()])
        print(f"{a.build} {run.name} #{run.count:4d} best J={run.best:.3f}  {time.time() - run.t0:.0f}s", flush=True)
        more = run.ask(vals)


def warm_start(build: str, arm: str) -> list[float]:
    """The best smooth horn of a build as a point of `arm`: the same horn, with folds at zero."""
    u = min(best(build, "smooth").values(), key=lambda r: r["J"])["u"]
    zero = {"pinch.side": 0.0, "pinch.top": 0.0, "pinch.diagonal": 0.0, "organic.petal_depth": 0.0}
    return u + [(zero[k] - lo) / (hi - lo) if k in zero else 0.5 for k, lo, hi in knobs(build, arm)[len(u):]]


def stage_gpu(a):
    """All runs in step: each round solves one generation of every run as one batch."""
    runs = []
    for seed in a.seeds:
        for build in a.builds:
            for arm in a.arms:
                start = warm_start(build, arm) if a.warm else None
                runs.append(Run(build, arm, seed, a.evals, freqs(build, a.freqs), start, "-warm" if a.warm else ""))
    with ThreadPoolExecutor(os.cpu_count()) as pool, Gpu() as gpu:
        live = [r for r, more in zip(runs, pool.map(Run.ask, runs)) if more]
        t0 = time.time()
        for k in range(10**6):
            if not live:
                break
            jobs = [(r, d) for r in live for d in r.designs()]
            t = time.time()
            res = gpu.solve([(d, [(r.fs, SEARCH_SIZES)]) for r, d in jobs])  # on a GPU one mesh costs no more than bands
            took, i, vals = time.time() - t, 0, []
            for r in live:
                vals.append(r.tell(res[i:i + len(r.points)]))
                i += len(r.points)
            print(f"round {k} {len(jobs)} designs in {took:.0f}s, {time.time() - t0:.0f}s total, ${gpu.usd:.2f} | "
                  + "  ".join(f"{r.build[0]}:{r.name}={r.best:.2f}" for r in runs), flush=True)
            live = [r for r, more in zip(live, pool.map(Run.ask, live, vals)) if more]


def stage_bench(a):
    """GPU solves of designs the CPU search has already solved: same pressures? how long? what does it cost?"""
    rows = [json.loads(x) for x in (OUT / "rect" / "pinch-2.jsonl").read_text().splitlines()][: a.n]
    fs = freqs("rect", 13)
    with Gpu() as gpu:
        for label, bands in (("banded", bands_of(fs)), ("banded again, more", None), ("one mesh", [(fs, SEARCH_SIZES)])):
            use = rows if bands else [json.loads(x) for x in (OUT / "rect" / "smooth-2.jsonl").read_text().splitlines()][: a.n]
            t, usd = time.time(), gpu.usd
            res = gpu.solve([(r["design"], bands or bands_of(fs)) for r in use])
            time.sleep(0.5)
            dj = [score(x, "rect")["J"] - r["J"] for x, r in zip(res, use)]
            print(f"{label}: {len(use)} in {time.time() - t:.0f}s, median solve {np.median([x['solve_s'] for x in res]):.2f}s, "
                  f"${gpu.usd - usd:.3f}, J minus CPU J: max |{np.abs(dj).max():.5f}|", flush=True)


def stage_converge(a):
    """The same folded horn on finer and finer meshes, against the finest."""
    b = "rect"
    fs = freqs(b, 13)
    smooth = {k: 0.5 for k, *_ in BASE_KNOBS}
    hard = {"pinch.side": 0.9, "pinch.top": 0.7, "pinch.diagonal": 0.4, "pinch.position": 0.25, "pinch.span": 0.5,
            "pinch.sharpness": 0.5, "pinch.relief": 1.0}
    for arm, vals in (("smooth", smooth), ("pinch", {**smooth, **hard})):
        d = design(b, arm, [vals[k] for k, *_ in ARMS[arm]])
        print(arm, d.get("pinch"), problems(d))
        ref = None
        for sizes in ([2.0, 5.0, 16, 32], [2.5, 6.5, 20, 40], [3.2, 8, 24, 45], SEARCH_SIZES, [5, 11, 24, 45], None):
            t = time.time()
            r = solve(d, fs, sizes=sizes, threads=2) if sizes else solve_banded(d, fs, threads=2)
            s = score(r, b)
            lv = 20 * np.log10(np.abs(r["p"]))
            lv -= lv[:, :1, :1]
            ref = lv if ref is None else ref
            e = np.sqrt(((lv - ref)[:, :, THETA <= 60] ** 2).mean((1, 2)))
            print(f"  {sizes or 'banded'} n={r['triangles']} {time.time() - t:.0f}s J={s['J']:.3f} cov={s['coverage']:.3f} con={s['constancy']:.3f} "
                  f"lob={s['lobing']:.3f} rip={s['ripple']:.3f} rms dB vs finest {e.round(2)}", flush=True)


def best(build: str, arm: str) -> dict[int, dict]:
    """Best search point of every seed."""
    out = {}
    for path in sorted((OUT / build).glob(f"{arm}-*.jsonl")):
        rows = [json.loads(x) for x in path.read_text().splitlines()]
        if path.stem.rsplit("-", 1)[0] == arm and rows:  # "pinch" must not take "pinch-warm"
            out[int(path.stem.rsplit("-", 1)[1])] = min(rows, key=lambda r: r["J"])
    return out


FINE_SIZES = [2.5, 6.5, 20.0, 40.0]


def stage_validate(a):
    """Finalists on a finer mesh at frequencies the search never saw. `pinch-off` is a pinch finalist with the folds
    removed and nothing else changed: it shows what the folds do inside that design, not whether they were needed."""
    todo = []
    for build in a.builds:
        fs = freqs(build, 24, 0.5)  # half a step off a denser grid
        for arm in [x + w for x in ARMS for w in ("", "-warm")]:
            for seed, r in best(build, arm).items():
                todo.append((build, f"{arm}-{seed}", r["design"], fs, r["J"]))
                if arm.startswith("pinch"):
                    off = copy.deepcopy(r["design"])
                    off["pinch"]["enabled"] = False
                    todo.append((build, f"{arm}-{seed}-off", off, fs, None))
    if a.gpu:
        with Gpu() as gpu:
            res = gpu.solve([(d, [(fs, FINE_SIZES)]) for _, _, d, fs, _ in todo])
    else:
        res = (solve(d, fs, sizes=FINE_SIZES, threads=a.threads) for _, _, d, fs, _ in todo)
    out = {}
    for (build, name, d, fs, searched), r in zip(todo, res):
        if isinstance(r, Exception):
            print(f"{build} {name}: {r}")
            continue
        s = score(r, build)
        c = geometry.check(d)
        check = {k: c[k] for k in ("min_area_ratio", "min_wall_radius_mm", "min_flare_slope", "min_crease_radius_mm")}
        level = 20 * np.log10(np.maximum(np.abs(r["p"]), 1e-12))
        out.setdefault(build, {})[name] = {"design": d, "freqs": fs, "search_J": searched, "triangles": r["triangles"], "check": check, **s,
                                           "z_re": r["z"].real.tolist(), "level": (level - level[:, :1, :1]).round(2).tolist()}
        print(f"{build} {name:18s} J={s['J']:.3f} (search {searched or np.nan:.3f}) cov={s['coverage']:.3f} con={s['constancy']:.2f} "
              f"lob={s['lobing']:.2f} rip={s['ripple']:.3f} by plane {np.round(s['coverage_by_plane'], 3)}", flush=True)
    for build, rows in out.items():
        (OUT / build / "validate.json").write_text(json.dumps(rows))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="stage", required=True)
    sp.add_parser("converge").set_defaults(fn=stage_converge)
    q = sp.add_parser("search")
    q.add_argument("--build", choices=BUILDS, required=True)
    q.add_argument("--arm", choices=ARMS, required=True)
    q.add_argument("--seed", type=int, default=1)
    q.add_argument("--evals", type=int, default=260)
    q.add_argument("--freqs", type=int, default=13)
    q.set_defaults(fn=stage_search)
    q = sp.add_parser("gpu")
    q.add_argument("--builds", nargs="+", choices=BUILDS, default=["rect", "square"])
    q.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    q.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    q.add_argument("--evals", type=int, default=400)
    q.add_argument("--freqs", type=int, default=19)
    q.add_argument("--warm", action="store_true")
    q.set_defaults(fn=stage_gpu)
    q = sp.add_parser("bench")
    q.add_argument("--n", type=int, default=16)
    q.set_defaults(fn=stage_bench)
    q = sp.add_parser("validate")
    q.add_argument("--builds", nargs="+", choices=BUILDS, default=["rect", "square"])
    q.add_argument("--threads", type=int, default=os.cpu_count())
    q.add_argument("--gpu", action="store_true")
    q.set_defaults(fn=stage_validate)
    a = ap.parse_args()
    a.fn(a)
