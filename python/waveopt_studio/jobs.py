"""Simulation jobs: design → BEM mesh (horn-cli) → solver backend → metrics.

Jobs stream progress events (one per solved frequency) so the UI can fill
in plots while the solve runs. Results are cached on disk by a hash of the
design, tier and solver.

Enclosure designs run one BEM solve per radiator group (the cones of each
driver slot, `cone0`..`coneN-1`, then the port or passive radiators) on the
cabinet mesh, turn the results into a radiation load (the full matrix of
acoustic impedances between the groups and their on-axis transfers) for the
lumped model and superpose the radiators with the lumped volume velocities
of each slot. Their cache key covers only what the radiation depends on
(cabinet, radiators, distance), so driver and box edits reuse the BEM solve.
The analysis is recomputed from the cached solves every time, so the
`scorer` and `target` of an enclosure job are not part of the key either.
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

from . import enclosure_metrics, enclosure_score, geometry, metrics
from .beat.request import C, SolveSpec, tag_name
from .config import RUNS_DIR

log = logging.getLogger(__name__)

METRICS_VERSION = 8  # enclosure jobs: flat and preference scores
MESH_VERSION = 5  # free-standing waveguides: zero-width flanges and ledges


#: Centre of the observation arcs on the horn axis: the mouth plane or the throat plane (design z = 0).
POLAR_ORIGINS = ("mouth", "throat")


def tier_frequencies(lo: float, hi: float, n: int) -> list[float]:
    return [float(f) for f in np.geomspace(lo, hi, n)]


TIERS: dict[str, dict] = {
    "quick": {"kind": "waveguide", "mesh": "quick", "freqs": tier_frequencies(400, 16000, 16), "step": 5.0, "label": "Quick (16 freqs to 16 kHz)"},
    "full": {"kind": "waveguide", "mesh": "full", "freqs": tier_frequencies(250, 20000, 32), "step": 5.0, "label": "Full (32 freqs to 20 kHz)"},
    # Boundary Lab's default sweep, for point-by-point comparisons.
    "blab": {"kind": "waveguide", "mesh": "full", "freqs": tier_frequencies(200, 20000, 41), "step": 5.0, "label": "Boundary Lab (41 freqs, 200 Hz–20 kHz)"},
    # Lens plates add unknowns over their whole area, so lens tiers stop lower.
    "lens-quick": {"kind": "waveguide", "mesh": "lens-quick", "freqs": tier_frequencies(300, 5000, 16), "step": 5.0, "label": "Lens quick (16 freqs to 5 kHz)", "f_top": 5000.0},
    "lens-full": {"kind": "waveguide", "mesh": "lens-full", "freqs": tier_frequencies(250, 8000, 24), "step": 5.0, "label": "Lens full (24 freqs to 8 kHz)", "f_top": 8000.0},
    "lf-quick": {"kind": "enclosure", "mesh": "lf-quick", "freqs": tier_frequencies(20, 2000, 24), "step": 10.0, "label": "LF quick · 24 freqs to 2 kHz"},
    "lf-full": {"kind": "enclosure", "mesh": "lf-full", "freqs": tier_frequencies(20, 3000, 48), "step": 10.0, "label": "LF full · 48 freqs to 3 kHz"},
    # Search screening (enclosure search): the lf-quick mesh, fewer and lower frequencies.
    "lf-screen": {"kind": "enclosure", "mesh": "lf-quick", "freqs": tier_frequencies(20, 1500, 16), "step": 10.0, "label": "LF screen · 16 freqs to 1.5 kHz"},
}


def mesh_resolution(summary: dict, max_frequency_hz: float) -> dict:
    """Conservative longest-edge guideline, not a validated accuracy ceiling."""
    tags = []
    for tag, edge_mm in sorted(summary["max_edge_mm_by_tag"].items(), key=lambda item: int(item[0])):
        edge_m = edge_mm / 1000.0
        guideline_hz = C / (6 * edge_m)
        tags.append({
            "tag": int(tag),
            "name": tag_name(int(tag)),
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
    mesh_scale: float = 1.0
    polar_origin: str = "mouth"
    state: str = "queued"  # queued | meshing | solving | done | error | cancelled
    created: float = field(default_factory=time.time)
    events: list[dict] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    analysis: dict | None = None
    error: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    cached: bool = False
    scorer: str = "flat"  # enclosure jobs: the headline score
    target: dict | None = None  # enclosure jobs: `enclosure_score.Target` JSON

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
            "mesh_scale": self.mesh_scale,
            "polar_origin": self.polar_origin,
            "backend": self.backend,
            "cached": self.cached,
            "error": self.error,
            "n_results": len(self.results),
            "score": None if self.analysis is None else self.analysis.get("score"),
            "verdict": None if self.analysis is None else self.analysis.get("verdict"),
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
    def submit_vibration(self, design: dict) -> Job:
        from .vibroacoustics import VERSION, validate
        import copy

        settings = validate(design)
        design = copy.deepcopy(design)
        design["structure"] = settings
        key = geometry.design_hash(design, "vibration", VERSION)
        job = Job(id=uuid.uuid4().hex[:12], design=design, tier="vibration", backend="vibration", key=key)
        with self._lock:
            for other in self.jobs.values():
                if other.backend == "vibration" and other.state in ("queued", "meshing", "solving"):
                    other.cancel.set()
            self.jobs[job.id] = job
        job.emit("status", stage="queued", message="Waiting for structural analysis…")
        self._queue("vibration").put(job)
        return job

    def submit(
        self,
        design: dict,
        tier: str,
        backend: str,
        supersede: bool = True,
        mesh_scale: float = 1.0,
        scorer: str = "flat",
        target: dict | None = None,
        polar_origin: str = "mouth",
    ) -> Job:
        if polar_origin not in POLAR_ORIGINS:
            raise ValueError(f"polar_origin must be one of {', '.join(POLAR_ORIGINS)}")
        if tier not in TIERS:
            raise ValueError(f"unknown tier {tier}")
        if scorer not in enclosure_score.SCORERS:
            raise ValueError(f"scorer must be one of {', '.join(enclosure_score.SCORERS)}")
        enclosure_score.Target.from_dict(target)  # ValueError on a bad target
        mesh_scale = geometry.check_mesh_scale(design, mesh_scale)
        if backend not in self.backends:
            raise ValueError(f"unknown backend {backend}")
        kind = geometry.kind_of(design)
        if TIERS[tier].get("kind", "waveguide") != kind:
            raise ValueError(f"tier {tier} is for {TIERS[tier].get('kind')} designs, not {kind}")
        family = getattr(self.backends[backend], "family", backend)
        if kind == "enclosure" and polar_origin != "mouth":
            raise ValueError("polar_origin applies to waveguides only")
        what = radiation_key(design) if kind == "enclosure" else design
        extra = () if mesh_scale == 1.0 else (mesh_scale,)  # keeps existing cache keys valid
        if polar_origin != "mouth":
            extra += (f"polar_origin:{polar_origin}",)
        key = geometry.design_hash(what, tier, family, METRICS_VERSION, MESH_VERSION, TIERS[tier], *extra)
        job = Job(id=uuid.uuid4().hex[:12], design=design, tier=tier, backend=backend, key=key, mesh_scale=mesh_scale, polar_origin=polar_origin, scorer=scorer, target=target)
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
        if job.tier == "vibration":
            from .vibroacoustics import run
            from .beat.worker import Cancelled
            job.state = "solving"
            try:
                path = self._cache_path(job.key)
                data = None
                if path.exists():
                    try:
                        data = json.loads(path.read_text())
                    except (OSError, ValueError):
                        pass
                if data and data.get("kind") == "vibroacoustic":
                    job.analysis = data
                    job.cached = True
                else:
                    job.analysis = run(job.design, job.emit, job.cancel)
                    # A read-only/full cache must not discard a successful solve.
                    encoded = json.dumps(job.analysis, allow_nan=False)
                    try:
                        path.write_text(encoded)
                    except OSError:
                        log.warning("could not write vibration cache")
                if job.cancel.is_set():
                    raise Cancelled("cancelled")
                job.emit("analysis", analysis=job.analysis, cached=job.cached)
                job.state = "done"
                job.emit("done")
            except Cancelled:
                job.state = "cancelled"
                job.emit("cancelled")
            return
        if geometry.is_enclosure(job.design):
            self._run_enclosure(job)
        else:
            self._run_waveguide(job)

    def _run_waveguide(self, job: Job) -> None:
        tier = TIERS[job.tier]
        job.state = "meshing"
        job.emit("status", stage="meshing", message="Meshing BEM body…")
        bem = geometry.bem_mesh(job.design, tier["mesh"], scale=job.mesh_scale)
        bem["summary"]["resolution"] = mesh_resolution(bem["summary"], max(tier["freqs"]))
        job.emit("mesh", summary=bem["summary"], sizing=bem["sizing"])
        too_large = geometry.matrix_too_large(bem["summary"]["triangles"], job.mesh_scale)
        if too_large:
            job.state = "error"
            job.error = too_large
            job.emit("error", message=too_large)
            return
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
        # Impedance is normalised by the driven area: the throat piston, or the dome base.
        throat_area = np.pi * (bem.get("source_radius", bem["throat_radius"]) / 1000.0) ** 2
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
                p_h=_encode_complex(r["h"]),
                p_v=_encode_complex(r["v"]),
                z_norm=None if z is None else [z.real / (metrics.RHO_C * throat_area), z.imag / (metrics.RHO_C * throat_area)],
                done=len(job.results),
                total=len(freqs),
                elapsed_s=round(r.get("elapsed_s", 0.0), 2),
            )

        try:
            # Backends put z = depth at the arc centre, so depth 0 centres the arcs on the throat plane.
            body = {**bem, "depth": 0.0} if job.polar_origin == "throat" else bem
            summary = backend.solve(body, spec, on_result, job.cancel)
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
        job.analysis = self._analyze(job.results, angles, throat_area, bem["summary"]["resolution"], tier.get("f_top", metrics.F_TOP))
        self._save_cache(job, angles, throat_area, bem["summary"], summary["elapsed_s"])
        job.emit("analysis", analysis=job.analysis, solve_s=round(summary["elapsed_s"], 1))
        job.state = "done"
        job.emit("done")

    @staticmethod
    def _analyze(results: list[dict], angles: np.ndarray, throat_area: float, resolution: dict, f_top: float = metrics.F_TOP) -> dict:
        p = metrics.Polars(
            np.array([r["freq"] for r in results]),
            angles,
            np.array([r["h"] for r in results]),
            np.array([r["v"] for r in results]),
            np.array([r.get("z", np.nan) for r in results], dtype=complex),
            throat_area,
        )
        analysis = metrics.analyze(p, f_top)
        analysis["mesh_resolution"] = resolution
        if resolution["warning"]:
            analysis["notes_bad"].insert(0, resolution["warning"])
        return analysis

    # -- enclosures ------------------------------------------------------
    def _run_enclosure(self, job: Job) -> None:
        tier = TIERS[job.tier]
        job.state = "meshing"
        job.emit("status", stage="meshing", message="Meshing the cabinet…")
        bem = geometry.bem_mesh(job.design, tier["mesh"])
        bem["summary"]["resolution"] = mesh_resolution(bem["summary"], max(tier["freqs"]))
        job.emit("mesh", summary=bem["summary"], sizing=bem["sizing"], radiators=bem["radiators"])
        backend = self.backends[job.backend]
        st = backend.status()
        if st.get("state") != "ready":
            job.emit("status", stage="warming", message=f"Solver is starting: {st.get('message', '')}")
            backend.start()
        freqs = tier["freqs"]
        ordered = [freqs[i] for i in progressive_order(len(freqs))]
        groups = _radiator_groups(bem["radiators"])
        distance = float(job.design.get("sim", {}).get("distance", 1.0))
        axis = _axis_point(bem["radiators"], distance)
        total = len(freqs) * len(groups)
        job.state = "solving"
        raw: dict[str, list[dict]] = {}
        t_solve = 0.0
        for role, g in groups.items():
            job.emit("status", stage="solving", message=f"Solving {_group_label(role)} ({len(freqs)} frequencies) on {backend.label}…")
            spec = SolveSpec(
                frequencies_hz=ordered,
                symmetry=bem["mesh"]["symmetry"],
                step_deg=tier["step"],
                distance_m=distance,
                velocities={t: 1.0 for t in g["tags"]},
                extra_points_m=[axis],
            )
            rows: list[dict] = []
            raw[role] = rows

            def on_result(r: dict, role=role, g=g, rows=rows) -> None:
                row = _stage_row(r, g, groups)
                rows.append(row)
                job.results.append(row)
                job.emit(
                    "freq",
                    freq=row["freq"],
                    stage=role,
                    h_axis_db=round(float(20 * np.log10(max(abs(row["h_axis"]), 1e-12) / 20e-6)), 2),
                    za_self=[row["za"][role].real, row["za"][role].imag],
                    done=len(job.results),
                    total=total,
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
            if job.cancel.is_set() and len(rows) < len(freqs):
                job.state = "cancelled"
                job.emit("cancelled")
                return
            t_solve += summary["elapsed_s"]
            angles = np.asarray(summary["layout"]["angles_deg"], float)
        data = {
            "kind": "enclosure",
            "design": job.design,
            "tier": job.tier,
            "backend": job.backend,
            "angles": angles.tolist(),
            "radiators": bem["radiators"],
            "mesh": bem["summary"],
            "distance_m": distance,
            "solve_s": t_solve,
            "stages": {role: [_encode_row(r) for r in sorted(rows, key=lambda r: r["freq"])] for role, rows in raw.items()},
        }
        # Cache the solves first: a failed analysis (e.g. a target band outside
        # the swept range) must not cost the BEM run.
        try:
            self._cache_path(job.key).write_text(json.dumps(data))
        except OSError:  # pragma: no cover
            log.warning("could not write cache")
        job.analysis = self._analyze_enclosure(job.design, data, job.scorer, job.target)
        job.emit("analysis", analysis=job.analysis, solve_s=round(t_solve, 1))
        job.state = "done"
        job.emit("done")

    @staticmethod
    def _analyze_enclosure(design: dict, data: dict, scorer: str = "flat", target: dict | None = None) -> dict:
        stages = {role: [_decode_row(r) for r in rows] for role, rows in data["stages"].items()}
        load = _radiation_load(stages, data["distance_m"])
        lem = geometry.lem_solve(design, load)
        freqs = np.asarray(load["frequencies"])
        # Lumped volume velocities on the BEM grid for the orbit superposition.
        grid = {**design, "sim": {**design.get("sim", {}), "f_lo": float(freqs[0]), "f_hi": float(freqs[-1]), "n": len(freqs)}}
        at = geometry.lem_solve(grid) if len(freqs) >= 8 else None
        angles = np.asarray(data["angles"], float)
        if at is not None:
            # p = Σ_k U_k h_k / A_k + U_p h_port / A_p over the groups.
            ph = pv = 0
            for name, rows in stages.items():
                u = _decode_complex(at["up"] if name == "port" else at["drivers"][_slot_of(name)]["ud"])
                ph = ph + u[:, None] * np.array([r["h"] for r in rows]) / rows[0]["area"]
                pv = pv + u[:, None] * np.array([r["v"] for r in rows]) / rows[0]["area"]
        else:
            ph = pv = np.zeros((0, len(angles)), complex)
            freqs = np.zeros(0)
        analysis = enclosure_metrics.analyze(lem, freqs, angles, ph, pv, design.get("sim", {}).get("space", "half"), design=design, scorer=scorer, target=target)
        analysis["load"] = load
        analysis["lem"] = lem
        analysis["radiators"] = data["radiators"]
        analysis["mesh_resolution"] = data["mesh"].get("resolution")
        res = data["mesh"].get("resolution") or {}
        if res.get("warning"):
            analysis["notes_bad"].insert(0, res["warning"])
        for w in data["mesh"].get("warnings", []):
            analysis["notes_bad"].insert(0, w)
        # Parametric cabinets have one cone per slot; an uploaded model may
        # give several cones the same slot (`driver_index`).
        from . import cabinet

        per_slot: dict[int, int] = {}
        for r in cabinet.radiators(design):
            if r["role"] == "cone":
                per_slot[r.get("slot", 0)] = per_slot.get(r.get("slot", 0), 0) + 1
        if any(n > 1 for n in per_slot.values()):
            analysis["notes_bad"].append("Several cones are placed on one driver slot: they are driven together as one driver whose Sd is the driver's; the BEM spreads its output over all of their areas.")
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
        if data.get("kind") == "enclosure":
            job.emit("mesh", summary=data.get("mesh"), sizing=None, radiators=data.get("radiators"))
            n = sum(len(v) for v in data["stages"].values())
            for role, rows in data["stages"].items():
                for r in rows:
                    job.results.append(r)
                    job.emit("freq", freq=r["freq"], stage=role, done=len(job.results), total=n, elapsed_s=0.0)
            try:
                job.analysis = self._analyze_enclosure(job.design, data, job.scorer, job.target)
            except (geometry.GeometryError, ValueError) as exc:
                job.state = "error"
                job.error = str(exc)
                job.emit("error", message=str(exc))
                return True
            job.emit("analysis", analysis=job.analysis, solve_s=data.get("solve_s"), cached=True)
            job.state = "done"
            job.emit("done")
            return True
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
                p_h=r["h"],
                p_v=r["v"],
                z_norm=[rr["z"].real / (metrics.RHO_C * throat_area), rr["z"].imag / (metrics.RHO_C * throat_area)],
                done=len(job.results),
                total=len(data["results"]),
                elapsed_s=0.0,
            )
        f_top = TIERS.get(job.tier, {}).get("f_top", metrics.F_TOP)
        job.analysis = self._analyze(job.results, np.asarray(data["angles"]), throat_area, data["mesh"]["resolution"], f_top)
        job.emit("analysis", analysis=job.analysis, solve_s=data.get("solve_s"), cached=True)
        job.state = "done"
        job.emit("done")
        return True


# ---------------------------------------------------------------- enclosures
def radiation_key(design: dict) -> dict:
    """The parts of an enclosure design the BEM radiation depends on."""
    from . import cabinet

    c = design.get("cabinet", {})
    geo = {k: c.get(k) for k in ("source", "width", "height", "depth", "edge_radius", "upload")}
    return {"cabinet": geo, "radiators": cabinet.radiators_key(design), "distance": design.get("sim", {}).get("distance", 1.0)}


def _radiator_groups(radiators: list[dict]) -> dict[str, dict]:
    """Radiators driven together per solve, named as in horn-lem's radiation
    matrix: the cones of each driver slot (`cone0`, `cone1`, …), then all
    ports (`port`). A mesh without slots (saved before M3) is one `cone0`."""
    out: dict[str, dict] = {}
    cones = [r for r in radiators if r["role"] == "cone"]
    for k in sorted({int(r.get("slot", 0)) for r in cones}):
        rs = [r for r in cones if int(r.get("slot", 0)) == k]
        out[f"cone{k}"] = {"tags": [r["tag"] for r in rs], "area": float(sum(r["area_m2"] for r in rs))}
    ports = [r for r in radiators if r["role"] == "port"]
    if ports:
        out["port"] = {"tags": [r["tag"] for r in ports], "area": float(sum(r["area_m2"] for r in ports))}
    return out


def _slot_of(name: str) -> int:
    """Driver slot of group `cone<k>`."""
    return int(name[4:])


def _group_label(name: str) -> str:
    return "the port" if name == "port" else f"the cone of driver {_slot_of(name) + 1}"


def _axis_point(radiators: list[dict], distance: float) -> list[float]:
    """Listening point on the axis of slot 0's (first) cone. With several
    drivers the axis stays on cone 0; the matrix's on-axis transfers are
    all taken at this point."""
    cones = [r for r in radiators if r["role"] == "cone"]
    cone = min(cones, key=lambda r: (int(r.get("slot", 0)), r["tag"]))
    c = np.asarray(cone["centre_m"], float)
    n = np.asarray(cone["normal"], float)
    return (c + distance * n / np.linalg.norm(n)).tolist()


def _stage_row(r: dict, g: dict, groups: dict[str, dict]) -> dict:
    """Per-frequency result of one radiator group driven at unit velocity:
    pressures per unit volume velocity and acoustic impedances
    Za_lk = F_l / (A_l A_k) for every group l."""
    area = g["area"]
    force = r.get("force_by_tag") or {}
    za = {}
    for role, gl in groups.items():
        f_l = sum(force.get(t, 0j) for t in gl["tags"]) if force else None
        if f_l is not None and any(t in force for t in gl["tags"]):
            za[role] = complex(f_l) / (gl["area"] * area)
    own = next(k for k, v in groups.items() if v is g)
    if own not in za:  # backends without per-tag forces: mechanical impedance F/v
        za[own] = complex(r.get("z", np.nan)) / (area * area)
    extra = r.get("extra")
    h_axis = complex(extra[0]) / area if extra is not None and len(extra) else complex("nan")
    return {"freq": float(r["freq"]), "h": np.asarray(r["h"]), "v": np.asarray(r["v"]), "h_axis": h_axis, "za": za, "area": area}


def _encode_row(r: dict) -> dict:
    return {
        "freq": r["freq"],
        "area": r["area"],
        "h": _encode_complex(r["h"]),
        "v": _encode_complex(r["v"]),
        "h_axis": [r["h_axis"].real, r["h_axis"].imag],
        "za": {k: [v.real, v.imag] for k, v in r["za"].items()},
    }


def _decode_row(r: dict) -> dict:
    return {
        "freq": r["freq"],
        "area": r["area"],
        "h": _decode_complex(r["h"]),
        "v": _decode_complex(r["v"]),
        "h_axis": complex(*r["h_axis"]),
        "za": {k: complex(*v) for k, v in r["za"].items()},
    }


def _c2(z) -> list[float]:
    return [float(np.real(z)), float(np.imag(z))]


def _radiation_load(stages: dict[str, list[dict]], distance: float) -> dict:
    """Radiation table for `horn-cli box solve --radiation-load`.

    `stages[j]` holds the solves with group j driven: `za[i]` is the
    pressure on group i per unit volume velocity of group j (`Za_ij`) and
    `h_axis` the on-axis transfer of group j. With one cone group the table
    is the grouped one horn-lem has always read. With several it also
    carries the full `matrix` (names `cone0..coneN-1`, `port`), and the
    grouped terms become the load of all cones moving together:
    `za.cone = Σ_kl A_k A_l Za_kl / A²`, `h_axis.cone = Σ_k A_k h_k / A`,
    `cone_port` the area-weighted mean of `Za_kp` and `Za_pk` (A = Σ A_k).
    `reciprocity_max_rel` is the largest |Za_ij − Za_ji| relative to the
    larger of the two (floored at 1 % of √|Za_ii Za_jj|, as horn-lem does),
    or None when no pair has both directions."""
    rows = {name: sorted(rs, key=lambda r: r["freq"]) for name, rs in stages.items()}
    cones = sorted((n for n in rows if n != "port"), key=_slot_of)
    names = cones + (["port"] if "port" in rows else [])
    freqs = [r["freq"] for r in rows[cones[0]]]
    for n in names:
        if [r["freq"] for r in rows[n]] != freqs:
            raise ValueError(f"radiation load: the {n} solve has other frequencies than {cones[0]}")
    nf = len(freqs)
    za = {(i, j): [r["za"][i] for r in rows[j]] for j in names for i in names if all(i in r["za"] for r in rows[j])}
    h = {n: [r["h_axis"] for r in rows[n]] for n in names}
    load: dict = {"frequencies": freqs, "za": {}, "h_axis": {}, "distance_m": distance}
    port = "port" in rows
    if len(cones) == 1:
        c = cones[0]
        load["za"]["cone"] = [_c2(z) for z in za[c, c]]
        load["h_axis"]["cone"] = [_c2(z) for z in h[c]]
        if port:
            load["za"]["port"] = [_c2(z) for z in za["port", "port"]]
            load["h_axis"]["port"] = [_c2(z) for z in h["port"]]
            if ("port", c) in za:
                # Reciprocity: Za_cp = Za_pc; average the two estimates.
                back = za.get((c, "port"), za["port", c])
                load["za"]["cone_port"] = [_c2(0.5 * (a + b)) for a, b in zip(za["port", c], back)]
    else:
        missing = [f"{i}–{j}" for i in names for j in names if (i, j) not in za]
        if missing:
            raise ValueError(
                "several driver slots need the coupling between every pair of radiators, but this backend returned no "
                f"per-radiator forces ({', '.join(missing)}); use horn-bem"
            )
        area = {n: rows[n][0]["area"] for n in names}
        a_tot = sum(area[c] for c in cones)
        load["za"]["cone"] = [_c2(sum(area[k] * area[l] * za[k, l][f] for k in cones for l in cones) / a_tot**2) for f in range(nf)]
        load["h_axis"]["cone"] = [_c2(sum(area[k] * h[k][f] for k in cones) / a_tot) for f in range(nf)]
        if port:
            load["za"]["port"] = [_c2(z) for z in za["port", "port"]]
            load["h_axis"]["port"] = [_c2(z) for z in h["port"]]
            load["za"]["cone_port"] = [
                _c2(0.5 * sum(area[k] * (za["port", k][f] + za[k, "port"][f]) for k in cones) / a_tot) for f in range(nf)
            ]
        load["matrix"] = {
            "names": names,
            "za": [[[_c2(z) for z in za[i, j]] for j in names] for i in names],
            "h_axis": [[_c2(z) for z in h[i]] for i in names],
        }
    worst = None
    for a, i in enumerate(names):
        for j in names[a + 1 :]:
            if (i, j) not in za or (j, i) not in za or (i, i) not in za or (j, j) not in za:
                continue
            for f in range(nf):
                x, y = za[i, j][f], za[j, i][f]
                scale = max(abs(x), abs(y), 0.01 * np.sqrt(abs(za[i, i][f]) * abs(za[j, j][f])))
                rel = float(abs(x - y) / scale) if scale > 0 else 0.0
                worst = rel if worst is None else max(worst, rel)
    load["reciprocity_max_rel"] = worst
    return load
