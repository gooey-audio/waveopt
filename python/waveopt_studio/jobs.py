"""Simulation jobs: design → BEM mesh (horn-cli) → solver backend → metrics.

Jobs stream progress events (one per solved frequency) so the UI can fill
in plots while the solve runs. Results are cached on disk by a hash of the
design, tier and solver.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from . import geometry, metrics
from .beat.request import C, TAG_NAMES, SolveSpec
from .config import RUNS_DIR

log = logging.getLogger(__name__)

METRICS_VERSION = 5
MESH_VERSION = 3  # symmetry detection and actual per-tag edge diagnostics


def tier_frequencies(lo: float, hi: float, n: int) -> list[float]:
    return [float(f) for f in np.geomspace(lo, hi, n)]


TIERS: dict[str, dict] = {
    "quick": {"mesh": "quick", "freqs": tier_frequencies(400, 16000, 16), "step": 5.0, "label": "Quick (16 freqs to 16 kHz)"},
    "full": {"mesh": "full", "freqs": tier_frequencies(250, 20000, 32), "step": 5.0, "label": "Full (32 freqs to 20 kHz)"},
    # Mesh-refinement check (about 2× the Full triangles); not offered in the UI.
    "fine": {"mesh": "full", "sizes": [2.0, 4.5, 10.0, 22.0], "freqs": tier_frequencies(250, 20000, 32), "step": 5.0, "label": "Fine (refined mesh check)", "hidden": True},
}


def mesh_resolution(summary: dict, max_frequency_hz: float) -> dict:
    """Conservative longest-edge guideline, not a validated accuracy ceiling."""
    tags = []
    for tag, edge_mm in sorted(summary["max_edge_mm_by_tag"].items(), key=lambda item: int(item[0])):
        edge_m = edge_mm / 1000.0
        guideline_hz = C / (6 * edge_m)
        tags.append({
            "tag": int(tag),
            "name": TAG_NAMES.get(int(tag), f"tag{tag}"),
            "max_edge_mm": edge_mm,
            "elements_per_wavelength": C / (max_frequency_hz * edge_m),
            "kh": 2 * np.pi * max_frequency_hz * edge_m / C,
            "guideline_frequency_hz": guideline_hz,
            "underresolved": max_frequency_hz > guideline_hz,
        })
    coarse = [t["name"] for t in tags if t["underresolved"]]
    warning = None
    if coarse:
        warning = (
            f"Mesh underresolved at {max_frequency_hz:g} Hz on {', '.join(coarse)} "
            "relative to the conservative 6 elements/wavelength guideline (actual longest triangle edges). "
            "This is a guideline, not a validated accuracy ceiling. "
            "Accurate quadrature does not ensure discretization accuracy; plots and scores need "
            "mesh-convergence checks. Requested frequencies are unchanged."
        )
    return {
        "max_frequency_hz": max_frequency_hz,
        "sound_speed_m_s": C,
        "guideline_elements_per_wavelength": 6,
        "tags": tags,
        "underresolved": bool(coarse),
        "warning": warning,
    }


def progressive_order(n: int) -> list[int]:
    """Endpoints first, then a van der Corput refinement of the interior."""
    if n <= 2:
        return list(range(n))
    order = [0, n - 1]
    seen = set(order)
    k = 1
    while len(order) < n:
        # base-2 radical inverse of k
        x, denom, kk = 0.0, 1.0, k
        while kk:
            denom *= 2
            x += (kk & 1) / denom
            kk >>= 1
        i = int(round(x * (n - 1)))
        if i not in seen:
            seen.add(i)
            order.append(i)
        k += 1
        if k > 64 * n:
            order += [i for i in range(n) if i not in seen]
            break
    return order


class Backend(Protocol):
    name: str
    label: str

    def status(self) -> dict: ...

    def start(self, warm_mesh: dict | None = None) -> None: ...

    def solve(self, bem: dict, spec: SolveSpec, on_result, cancel: threading.Event | None = None) -> dict: ...


@dataclass
class Job:
    id: str
    design: dict
    tier: str
    backend: str
    key: str
    state: str = "queued"  # queued | meshing | solving | done | error | cancelled
    created: float = field(default_factory=time.time)
    events: list[dict] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    analysis: dict | None = None
    error: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    cached: bool = False

    def emit(self, kind: str, **payload) -> None:
        payload["type"] = kind
        payload["seq"] = len(self.events)
        payload["t"] = round(time.time() - self.created, 2)
        self.events.append(payload)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "state": self.state,
            "tier": self.tier,
            "backend": self.backend,
            "cached": self.cached,
            "error": self.error,
            "n_results": len(self.results),
            "score": None if self.analysis is None else self.analysis.get("score"),
        }


def _encode_complex(a) -> list:
    a = np.asarray(a)
    return np.stack([a.real, a.imag], axis=-1).round(9).tolist()


def _decode_complex(a) -> np.ndarray:
    arr = np.asarray(a, dtype=float)
    return arr[..., 0] + 1j * arr[..., 1]


class JobManager:
    def __init__(self, backends: dict[str, Backend], cache_dir: Path | None = None):
        self.backends = backends
        self.jobs: dict[str, Job] = {}
        self.cache_dir = cache_dir or (RUNS_DIR / "cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._queues: dict[str, queue.Queue] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    # -- public API ------------------------------------------------------
    def submit(self, design: dict, tier: str, backend: str, supersede: bool = True) -> Job:
        if tier not in TIERS:
            raise ValueError(f"unknown tier {tier}")
        if backend not in self.backends:
            raise ValueError(f"unknown backend {backend}")
        family = getattr(self.backends[backend], "family", backend)
        key = geometry.design_hash(design, tier, family, METRICS_VERSION, MESH_VERSION, TIERS[tier])
        job = Job(id=uuid.uuid4().hex[:12], design=design, tier=tier, backend=backend, key=key)
        with self._lock:
            if supersede:
                for other in self.jobs.values():
                    if other.backend == backend and other.state in ("queued", "meshing", "solving"):
                        other.cancel.set()
            self.jobs[job.id] = job
        if self._load_cache(job):
            return job
        self._queue(backend).put(job)
        job.emit("status", stage="queued", message="Waiting for the solver…")
        return job

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job is None:
            return False
        job.cancel.set()
        return True

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    # -- internals -------------------------------------------------------
    def _queue(self, backend: str) -> queue.Queue:
        with self._lock:
            if backend not in self._queues:
                q: queue.Queue = queue.Queue()
                self._queues[backend] = q
                t = threading.Thread(target=self._run_queue, args=(backend, q), daemon=True)
                self._threads[backend] = t
                t.start()
            return self._queues[backend]

    def _run_queue(self, backend: str, q: queue.Queue) -> None:
        while True:
            job: Job = q.get()
            try:
                self._run(job)
            except Exception as exc:  # pragma: no cover - defensive
                log.exception("job failed")
                job.state = "error"
                job.error = str(exc)
                job.emit("error", message=str(exc))

    def _run(self, job: Job) -> None:
        if job.cancel.is_set():
            job.state = "cancelled"
            job.emit("cancelled")
            return
        tier = TIERS[job.tier]
        job.state = "meshing"
        job.emit("status", stage="meshing", message="Meshing BEM body…")
        bem = geometry.bem_mesh(job.design, tier["mesh"], tier.get("sizes"))
        bem["summary"]["resolution"] = mesh_resolution(bem["summary"], max(tier["freqs"]))
        job.emit("mesh", summary=bem["summary"], sizing=bem["sizing"])
        backend = self.backends[job.backend]
        freqs = tier["freqs"]
        ordered = [freqs[i] for i in progressive_order(len(freqs))]
        spec = SolveSpec(frequencies_hz=ordered, symmetry=bem["mesh"]["symmetry"], step_deg=tier["step"])
        job.state = "solving"
        st = backend.status()
        if st.get("state") != "ready":
            job.emit("status", stage="warming", message=f"Solver is starting: {st.get('message', '')}")
            backend.start()
        job.emit("status", stage="solving", message=f"Solving {len(freqs)} frequencies on {backend.label}…")
        throat_area = np.pi * (bem["throat_radius"] / 1000.0) ** 2
        angles = None

        def on_result(r: dict) -> None:
            nonlocal angles
            job.results.append(r)
            spl_h = metrics.spl(r["h"]).round(2).tolist()
            spl_v = metrics.spl(r["v"]).round(2).tolist()
            z = r.get("z")
            job.emit(
                "freq",
                freq=r["freq"],
                spl_h=spl_h,
                spl_v=spl_v,
                z_norm=None if z is None else [z.real / (metrics.RHO_C * throat_area), z.imag / (metrics.RHO_C * throat_area)],
                done=len(job.results),
                total=len(freqs),
                elapsed_s=round(r.get("elapsed_s", 0.0), 2),
            )

        try:
            summary = backend.solve(bem, spec, on_result, job.cancel)
        except Exception:
            if job.cancel.is_set():
                job.state = "cancelled"
                job.emit("cancelled")
                return
            raise
        if job.cancel.is_set() and len(job.results) < len(freqs):
            job.state = "cancelled"
            job.emit("cancelled")
            return
        angles = np.asarray(summary["layout"]["angles_deg"], float)
        job.analysis = self._analyze(job.results, angles, throat_area, bem["summary"]["resolution"])
        self._save_cache(job, angles, throat_area, bem["summary"], summary["elapsed_s"])
        job.emit("analysis", analysis=job.analysis, solve_s=round(summary["elapsed_s"], 1))
        job.state = "done"
        job.emit("done")

    @staticmethod
    def _analyze(results: list[dict], angles: np.ndarray, throat_area: float, resolution: dict) -> dict:
        p = metrics.Polars(
            np.array([r["freq"] for r in results]),
            angles,
            np.array([r["h"] for r in results]),
            np.array([r["v"] for r in results]),
            np.array([r.get("z", np.nan) for r in results], dtype=complex),
            throat_area,
        )
        analysis = metrics.analyze(p)
        analysis["mesh_resolution"] = resolution
        if resolution["warning"]:
            analysis["notes_bad"].insert(0, resolution["warning"])
        return analysis

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _save_cache(self, job: Job, angles, throat_area, mesh_summary, solve_s) -> None:
        data = {
            "design": job.design,
            "tier": job.tier,
            "backend": job.backend,
            "angles": angles.tolist(),
            "throat_area": throat_area,
            "mesh": mesh_summary,
            "solve_s": solve_s,
            "results": [
                {"freq": r["freq"], "h": _encode_complex(r["h"]), "v": _encode_complex(r["v"]), "z": _encode_complex(r.get("z", 0j))}
                for r in job.results
            ],
        }
        try:
            self._cache_path(job.key).write_text(json.dumps(data))
        except OSError:  # pragma: no cover
            log.warning("could not write cache")

    def _load_cache(self, job: Job) -> bool:
        path = self._cache_path(job.key)
        if not path.exists():
            return False
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return False
        job.cached = True
        job.emit("mesh", summary=data.get("mesh"), sizing=None)
        throat_area = data["throat_area"]
        for r in data["results"]:
            rr = {"freq": r["freq"], "h": _decode_complex(r["h"]), "v": _decode_complex(r["v"]), "z": complex(*r["z"])}
            job.results.append(rr)
            job.emit(
                "freq",
                freq=rr["freq"],
                spl_h=metrics.spl(rr["h"]).round(2).tolist(),
                spl_v=metrics.spl(rr["v"]).round(2).tolist(),
                z_norm=[rr["z"].real / (metrics.RHO_C * throat_area), rr["z"].imag / (metrics.RHO_C * throat_area)],
                done=len(job.results),
                total=len(data["results"]),
                elapsed_s=0.0,
            )
        job.analysis = self._analyze(job.results, np.asarray(data["angles"]), throat_area, data["mesh"]["resolution"])
        job.emit("analysis", analysis=job.analysis, solve_s=data.get("solve_s"), cached=True)
        job.state = "done"
        job.emit("done")
        return True
