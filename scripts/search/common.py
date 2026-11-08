"""Search machinery shared by the search scripts (waveguide_search.py; enclosure_search.py from M8 on).

Nothing here knows what is being searched. A search script owns its spec, its metrics and its stages, and calls in
for:

- paths and env: `WAVEOPT`, `FINDINGS`, `run_dir()`, `setup_env()`
- io: `log`, `load`, `dump`, `rpath`
- reproducibility: `provenance(tiers, backend)`, `check_pin`
- solving: `Solver`, a cached JobManager per backend from a backend factory (`manager`, `solve`, `_solve`)
- sampling and search: `lhs_sample` (Latin hypercube until enough valid designs), `coordinate_search` (unit-cube
  coordinate descent with halving steps)
- selection: `pareto`, `select_by_utility`
- publishing: `index_entry`, `publish_index` (web/public/findings/index.json)

waveopt_studio is imported lazily, inside the functions that need it, so a script can call `setup_env()` (which sets
the WAVEOPT_* variables the studio reads) before anything imports the studio.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

WAVEOPT = Path(__file__).resolve().parents[2]
FINDINGS = WAVEOPT / "web" / "public" / "findings"

Knob = tuple[str, float, float]

# ---------------------------------------------------------------- paths and env


def run_dir(env: str, default: str) -> Path:
    """Run directory (results/, candidates/ and the solve cache): `$env`, else runs/<default>/latest. Searches write
    under runs/ (gitignored); a findings stage publishes the curated data into web/public/findings."""
    return Path(os.environ.get(env, WAVEOPT / "runs" / default / "latest")).resolve()


def setup_env(here: Path) -> None:
    """Point the studio at the release binaries and a per-run job cache, and put python/ on the path. Call it before
    importing waveopt_studio."""
    os.environ.setdefault("WAVEOPT_HORN_CLI", str(WAVEOPT / "target" / "release" / "horn-cli"))
    os.environ.setdefault("WAVEOPT_HORN_BEM", str(WAVEOPT / "target" / "release" / "horn-bem"))
    os.environ.setdefault("WAVEOPT_RUNS", str(here / ".cache" / "runs"))
    sys.path.insert(0, str(WAVEOPT / "python"))


# ---------------------------------------------------------------- io


def rpath(results: Path, build: str, name: str) -> Path:
    p = results / build / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, allow_nan=False))
    tmp.replace(path)


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ---------------------------------------------------------------- reproducibility

BACKEND_DETAIL = {"rust": "horn-bem (native Rust collocation Burton-Miller), f32"}


def provenance(tiers: Iterable[str], backend: str, backend_detail: str | None = None,
               threads: int | None = None, tier_table: dict | None = None) -> dict:
    """What a result was solved with: WaveOpt commit (and whether the checkout was dirty), binary hashes, backend,
    host and the mesh/frequencies of `tiers` (names in `tier_table`, default jobs.TIERS)."""
    if tier_table is None:
        from waveopt_studio.jobs import TIERS as tier_table

    def sha(p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
    head = subprocess.run(["git", "-C", str(WAVEOPT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(WAVEOPT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    return {"waveopt_commit": head, "dirty": bool(dirty),
            "horn_bem_sha256_16": sha(os.environ["WAVEOPT_HORN_BEM"]),
            "horn_cli_sha256_16": sha(os.environ["WAVEOPT_HORN_CLI"]),
            "backend": backend,
            "backend_detail": backend_detail if backend_detail is not None else BACKEND_DETAIL.get(backend, backend),
            "rust_precision": "f32", "threads": threads if threads is not None else os.cpu_count() or 4,
            "host": f"{platform.machine()} {os.cpu_count()} cpu",
            "tiers": {k: {"mesh": tier_table[k]["mesh"], "freqs_hz": [round(x, 1) for x in tier_table[k]["freqs"]]}
                      for k in tiers}}


def check_pin(prov: dict, allow_env: str = "WGS_ALLOW_DIRTY") -> None:
    """Refuse to search on a dirty checkout: every result records the WaveOpt commit it was solved with."""
    if prov["dirty"] and not os.environ.get(allow_env):
        sys.exit(f"WaveOpt has uncommitted changes; commit them (or set {allow_env}=1) so results are reproducible")


# ---------------------------------------------------------------- solving


class Solver:
    """One cached JobManager per backend. `factory(backend)` builds the backend implementation the first time a
    backend is used; solves are cached by design hash in `cache_dir`. `current` holds the name and tier of the solve
    in flight, for backend wrappers that log repairs."""

    def __init__(self, cache_dir: Path, factory: Callable[[str], Any]):
        self.cache_dir = cache_dir
        self.factory = factory
        self.managers: dict[str, Any] = {}
        self.current: dict = {}

    def manager(self, backend: str):
        if backend not in self.managers:
            from waveopt_studio.jobs import JobManager
            self.managers[backend] = JobManager({backend: self.factory(backend)}, cache_dir=self.cache_dir)
        return self.managers[backend]

    def solve(self, d: dict, tier: str, backend: str, mesh_scale: float = 1.0) -> dict:
        """Solve one design at `tier` and wait for it. Raises RuntimeError on a failed or cancelled job; retries
        (e.g. for cloud GPU stock) are the caller's business."""
        return self._solve(d, tier, backend, mesh_scale)

    def _solve(self, d: dict, tier: str, backend: str, mesh_scale: float = 1.0) -> dict:
        self.current.update(name=d.get("name"), tier=tier)
        t0 = time.time()
        job = self.manager(backend).submit(d, tier, backend, supersede=False, mesh_scale=mesh_scale)
        while job.state not in ("done", "error", "cancelled"):
            time.sleep(0.2)
        if job.state != "done":
            raise RuntimeError(job.error or job.state)
        mesh = next((e for e in job.events if e.get("type") == "mesh"), {})
        return {"analysis": job.analysis, "cached": job.cached, "elapsed_s": round(time.time() - t0, 1),
                "mesh_event": mesh, "backend": backend}


# ---------------------------------------------------------------- sampling and search


def unit_values(knobs: Sequence[Knob], u: Iterable[float]) -> dict[str, float]:
    """Knob values for a point of the unit cube (linear in each knob's [lo, hi])."""
    return {k: lo + float(x) * (hi - lo) for (k, lo, hi), x in zip(knobs, u)}


def lhs_sample(knobs: Sequence[Knob], n_valid: int, seed: int,
               validity: Callable[[int, dict[str, float]], tuple[dict, list[str], dict]],
               max_batches: int = 40) -> dict:
    """Latin hypercube batches of `n_valid` points until `n_valid` of them are valid (at most `max_batches`).

    `validity(index, values)` builds the design for draw `index` and returns `(design, reasons, extra)`: `reasons`
    is empty for a valid design and `extra` is merged into the draw record. The design's "name" is the record id.
    The first `n_valid` valid draws are marked `selected`. Returns `{draws, n_drawn, n_valid,
    rejections_by_reason}`, where reasons are counted by their text before the first ':'.
    """
    from scipy.stats import qmc

    sampler = qmc.LatinHypercube(d=len(knobs), seed=seed)
    draws, valid = [], 0
    for batch in range(max_batches):
        for u in sampler.random(n_valid):
            vals = unit_values(knobs, u)
            d, reasons, extra = validity(len(draws), vals)
            rec = {"id": d["name"], "batch": batch, "unit": [round(float(x), 6) for x in u],
                   "values": {k: round(v, 5) for k, v in vals.items()}, "design": d, "valid": not reasons,
                   "rejected": reasons, **extra}
            if not reasons and valid < n_valid:
                valid += 1
                rec["selected"] = True
            draws.append(rec)
        if valid >= n_valid:
            break
    reasons_count: dict[str, int] = {}
    for r in draws:
        for x in r["rejected"]:
            key = x.split(":")[0]
            reasons_count[key] = reasons_count.get(key, 0) + 1
    return {"draws": draws, "n_drawn": len(draws), "n_valid": valid, "rejections_by_reason": reasons_count}


def coordinate_search(start_unit: Sequence[float], knobs: Sequence[Knob], objective: Callable[[dict], float],
                      budget: int, evaluate: Callable[[int, list[float], int, float], dict], rng,
                      step: float = 0.12, min_step: float = 0.02, start_objective: float = float("inf"),
                      on_eval: Callable[[dict, float], None] | None = None) -> dict:
    """Coordinate search in the unit cube from `start_unit`, minimising `objective`.

    Each pass visits the knobs in random order (`rng`, a random.Random) and tries one step up and one down (random
    order) from the current point, clamped to [0, 1]; the first step that improves the objective by more than 1e-4
    is taken and the pass moves on. Steps start at `step` (fraction of each knob's range) and halve after a pass
    without improvement; the search ends after `budget` solves, `8 * budget` attempts or when the steps fall below
    `min_step`.

    `evaluate(index, unit, j, signed_step)` evaluates one step (knob `j`) and returns its record, which must carry
    "id". A record with a non-empty "rejected" list is invalid and costs no solve; one with "error" failed and costs
    no solve either. Otherwise `objective(record)` is stored as record["objective"] and `on_eval(record, best)` is
    called with the best objective so far. `start_objective` is the objective at `start_unit`.

    Returns `{best, best_unit, best_objective, evals, solves, rejected}`; `best` is the id of the best evaluated
    record, or None if no step improved on the start.
    """
    n = len(knobs)
    cur_u, cur_obj, best = list(start_unit), start_objective, None
    evals: list[dict] = []
    steps = [step] * n
    solves = attempts = rejected = 0
    while solves < budget and attempts < 8 * budget and max(steps) >= min_step:
        improved = False
        for j in rng.sample(range(n), n):
            if solves >= budget:
                break
            for sign in (1, -1) if rng.random() < 0.5 else (-1, 1):
                u = list(cur_u)
                u[j] = min(1.0, max(0.0, u[j] + sign * steps[j]))
                if u[j] == cur_u[j]:
                    continue
                attempts += 1
                ev = evaluate(len(evals), u, j, sign * steps[j])
                evals.append(ev)
                if ev.get("rejected"):
                    rejected += 1
                    continue
                if "error" in ev:
                    continue
                solves += 1
                obj = objective(ev)
                ev["objective"] = obj
                if on_eval is not None:
                    on_eval(ev, cur_obj)
                if obj < cur_obj - 1e-4:
                    cur_u, cur_obj = u, obj
                    best = ev["id"]
                    improved = True
                    break
        if not improved:
            steps = [0.5 * x for x in steps]
    return {"best": best, "best_unit": cur_u, "best_objective": cur_obj, "evals": evals, "solves": solves,
            "rejected": rejected}


# ---------------------------------------------------------------- selection


def pareto(points: list[tuple[float, float]]) -> list[bool]:
    """Non-dominated flags for (first coordinate to minimise, second to maximise)."""
    flags = []
    for i, (c, s) in enumerate(points):
        dom = any((c2 <= c and s2 >= s) and (c2 < c or s2 > s) for j, (c2, s2) in enumerate(points) if j != i)
        flags.append(not dom)
    return flags


def select_by_utility(rows: list[dict], key_min: Callable[[dict], float], key_max: Callable[[dict], float],
                      n_select: int, max_per_family: int) -> list[dict]:
    """Shortlist from `rows` (dicts with a "family"): Pareto members over (key_min, key_max) first, then by utility
    = normalised key_max - normalised key_min, at most `max_per_family` per family and `n_select` in all. Sets
    "pareto" and "utility" on every row (in place) and returns the chosen rows ranked by utility."""
    pts = [(key_min(f), key_max(f)) for f in rows]
    front = pareto(pts)
    c = np.array([p[0] for p in pts])
    s = np.array([p[1] for p in pts])
    util = (s - s.min()) / max(1e-9, np.ptp(s)) - (c - c.min()) / max(1e-9, np.ptp(c))
    for f, on, u in zip(rows, front, util):
        f["pareto"], f["utility"] = bool(on), round(float(u), 4)
    chosen, used = [], {}
    for f in sorted(rows, key=lambda f: (not f["pareto"], -f["utility"])):
        if used.get(f["family"], 0) < max_per_family and len(chosen) < n_select:
            chosen.append(f)
            used[f["family"]] = used.get(f["family"], 0) + 1
    chosen.sort(key=lambda f: -f["utility"])
    return chosen


# ---------------------------------------------------------------- publishing


def index_entry(run: dict) -> dict:
    """The run's entry in findings/index.json. `kind` is the run's `kind`; it is written only when it is not
    "waveguide", so a missing `kind` means a waveguide run (every run published before the enclosure search)."""
    m, prov = run.get("search") or {}, run.get("provenance") or {}
    kind = run.get("kind") or "waveguide"
    entry = {"id": run["id"], "title": run["title"], "generated": run["generated"], "builds": list(run["builds"]),
             "waveopt_commit": prov.get("waveopt_commit"), "backend": prov.get("backend"), "spec": m.get("spec"),
             "question": m.get("question"), "dates": m.get("dates"), "tags": m.get("tags"),
             "n_designs": sum(b.get("n_points", 0) for b in run["builds"].values()),
             "builds_detail": {k: {"title": b["title"], "n_points": b.get("n_points"),
                                   "best": (b.get("candidates") or [{}])[0].get("id")}
                               for k, b in run["builds"].items()},
             "notes": run.get("notes") or [], "constraints": m.get("constraints") or [],
             "limitations": m.get("limitations") or [], "targets": m.get("targets") or run.get("targets"),
             "budget": m.get("budget") or {}}
    if kind != "waveguide":
        entry["kind"] = kind
    return entry


def publish_index(run: dict, findings: Path = FINDINGS) -> None:
    idx_path = findings / "index.json"
    idx = load(idx_path, {"runs": []})
    idx["runs"] = [e for e in idx["runs"] if e["id"] != run["id"]] + [index_entry(run)]
    idx["runs"].sort(key=lambda e: ((e.get("dates") or [e["generated"]])[-1], e["generated"]))
    dump(idx_path, idx)
