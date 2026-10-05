"""Warm BEAT Engine worker (one Julia process per backend, kept alive).

BEAT's compiled-system worker JIT-compiles on every process start, so the
studio keeps a single warm process and runs a warm-up solve on a small
symmetric horn mesh right after start-up.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .request import SolveSpec, build_request, decode_array

log = logging.getLogger(__name__)


class SolverUnavailable(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


def parse_result(result: dict, layout: dict) -> dict:
    """Split a BEAT frequency result into H/V arcs and impedance."""
    out = {"freq": float(result["freq_hz"])}
    n = layout["n_arc"]
    for q in result["quantities"]:
        arr = decode_array(q)
        if q["quantity"] == "exterior_pressure":
            p = arr.reshape(-1)  # one excitation
            out["h"] = p[:n].astype(np.complex128)
            out["v"] = p[n : 2 * n].astype(np.complex128)
            if layout.get("n_extra"):
                out["extra"] = p[2 * n :].astype(np.complex128)
        elif q["quantity"] == "radiation_impedance":
            out["z"] = complex(arr.reshape(-1)[0])
    diag = result.get("diagnostics") or {}
    timings = {k: v for k, v in diag.items() if "time" in k or k.endswith("_s")}
    out["timings"] = timings
    return out


class BeatWorker:
    """Manages one warm EngineWorker for a backend ("cpu" or "cuda")."""

    def __init__(self, backend: str = "cpu", threads: int | None = None, julia: str | None = None):
        self.backend = backend
        self.threads = threads
        self.julia = julia
        self.state = "cold"  # cold | starting | warming | ready | error | unavailable
        self.message = ""
        self.started_at: float | None = None
        self.ready_at: float | None = None
        self._worker = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # -- lifecycle -----------------------------------------------------
    def available(self) -> bool:
        try:
            import beat_engine  # noqa: F401
        except ImportError:
            return False
        from ..config import julia

        return (self.julia or julia()) is not None

    def status(self) -> dict:
        return {
            "backend": self.backend,
            "state": self.state,
            "message": self.message,
            "uptime_s": None if self.ready_at is None else round(time.time() - self.ready_at),
        }

    def start(self, warm_mesh: dict | None = None) -> None:
        """Start the Julia worker (and warm-up solve) in the background."""
        with self._lock:
            if self.state in ("starting", "warming", "ready"):
                return
            if not self.available():
                self.state = "unavailable"
                self.message = "beat-engine or Julia not installed (scripts/setup-local.sh)"
                return
            self.state = "starting"
            self.message = "Starting Julia worker…"
            self.started_at = time.time()
            self._thread = threading.Thread(target=self._boot, args=(warm_mesh,), daemon=True)
            self._thread.start()

    def _make_worker(self):
        from beat_engine import EngineWorker, engine_paths

        from ..config import julia, julia_threads

        paths = engine_paths(self.backend)
        env = dict(os.environ)
        env.setdefault("JULIA_CPU_TARGET", "generic")
        return EngineWorker(
            julia_executable=self.julia or julia() or "julia",
            solver_script=paths.system_solver,
            julia_project=paths.project,
            julia_threads=self.threads or julia_threads(),
            environment=env,
            backend_label=f"BEAT {self.backend}",
            startup_timeout_s=900.0,
        )

    def _boot(self, warm_mesh: dict | None) -> None:
        try:
            worker = self._make_worker()
            worker.ensure_started(status_callback=self._status)
            self._worker = worker
            self.state = "warming"
            self.message = "Compiling solver kernels (first solve)…"
            if warm_mesh is not None:
                spec = SolveSpec(frequencies_hz=[2000.0], symmetry=warm_mesh["mesh"]["symmetry"], backend=self.backend, step_deg=30.0)
                self._solve_mesh(warm_mesh, spec, lambda r: None, None)
            self.state = "ready"
            self.ready_at = time.time()
            self.message = f"Ready (warm-up {self.ready_at - (self.started_at or self.ready_at):.0f} s)"
        except Exception as exc:  # pragma: no cover - environment dependent
            log.exception("BEAT worker failed to start")
            self.state = "error"
            self.message = str(exc)[-500:]

    def _status(self, msg: str) -> None:
        if self.state in ("starting", "warming"):
            self.message = msg[-200:]

    def wait_ready(self, timeout: float = 1800.0) -> None:
        t0 = time.time()
        while self.state in ("starting", "warming", "cold"):
            if self.state == "cold":
                self.start()
            if time.time() - t0 > timeout:
                raise SolverUnavailable("BEAT worker start-up timed out")
            time.sleep(0.25)
        if self.state != "ready":
            raise SolverUnavailable(f"BEAT worker is {self.state}: {self.message}")

    def terminate(self) -> None:
        if self._worker is not None:
            self._worker.terminate()
        self._worker = None
        self.state = "cold"

    # -- solving -------------------------------------------------------
    def solve(
        self,
        bem: dict,
        spec: SolveSpec,
        on_result: Callable[[dict], None],
        cancel: threading.Event | None = None,
    ) -> dict:
        """Solve all frequencies of `spec` for a `horn-cli wg bem` payload.

        Calls `on_result(parsed)` per frequency. Returns a summary dict.
        """
        self.wait_ready()
        return self._solve_mesh(bem, spec, on_result, cancel)

    def _solve_mesh(self, bem: dict, spec: SolveSpec, on_result, cancel) -> dict:
        mesh = bem["mesh"]
        spec.translation_m = (0.0, 0.0, -bem["depth"] / 1000.0)  # mouth plane at z = 0
        with tempfile.TemporaryDirectory(prefix="waveopt-cancel-") as tmp:
            cancel_path = str(Path(tmp) / "cancel")
            request, layout = build_request(mesh["vertices"], mesh["triangles"], mesh["tags"], spec, cancel_path=cancel_path)
            watcher_stop = threading.Event()

            def watch():
                while not watcher_stop.wait(0.2):
                    if cancel is not None and cancel.is_set():
                        Path(cancel_path).write_text("cancel")
                        return

            th = threading.Thread(target=watch, daemon=True)
            th.start()
            t0 = time.time()
            n = 0
            try:
                events = self._worker.submit(request)
                try:
                    for ev in events:
                        kind = ev.get("type")
                        if kind == "result":
                            n += 1
                            parsed = parse_result(ev["result"], layout)
                            parsed["elapsed_s"] = time.time() - t0
                            on_result(parsed)
                        elif kind == "failed":
                            raise RuntimeError(ev.get("error", "BEAT solve failed"))
                        elif kind == "cancelled":
                            raise Cancelled("cancelled")
                        elif kind == "status":
                            pass
                finally:
                    close = getattr(events, "close", None)
                    if close:
                        close()
            finally:
                watcher_stop.set()
            return {"solved": n, "elapsed_s": time.time() - t0, "layout": layout}
