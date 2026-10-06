#!/usr/bin/env python3
"""WaveOpt BEAT GPU worker for a RunPod pod (Python standard library only).

Shipped to the pod as a base64 env var and started by the pod's start
command. On first boot it installs Julia, beat-engine and the CUDA runtime
onto the network volume (idempotent); afterwards it keeps one warm BEAT
CUDA worker (or WAVEOPT_POD_WORKERS of them, which run solves concurrently
on the one GPU) and serves solve requests over HTTP:

  GET    /health                 public status (state, message, GPU, log tail)
  POST   /solve                  {"request": <BEAT request>} -> {"job": id}
  GET    /jobs/<id>?after=n&wait=s   long-poll events after sequence n
  DELETE /jobs/<id>              cancel
  POST   /shutdown               terminate this pod

All but /health need `Authorization: Bearer $WAVEOPT_TOKEN`. The pod deletes
itself after WAVEOPT_IDLE_MINUTES without authenticated requests or after
WAVEOPT_MAX_HOURS of uptime.
"""

from __future__ import annotations

import collections
import queue
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Network volume (persistent, slow for many small files) and local disk (fast).
HOME = Path(os.environ.get("WAVEOPT_HOME", "/workspace/waveopt"))
LOCAL = Path(os.environ.get("WAVEOPT_LOCAL", "/opt/waveopt"))
TOKEN = os.environ.get("WAVEOPT_TOKEN", "")
BEAT_VERSION = os.environ.get("WAVEOPT_BEAT_VERSION", "0.2.0")
JULIA_VERSION = os.environ.get("WAVEOPT_JULIA_VERSION", "1.12.6")
CUDA_RUNTIME = os.environ.get("WAVEOPT_CUDA_RUNTIME", "12.8")
IDLE_MINUTES = float(os.environ.get("WAVEOPT_IDLE_MINUTES", "15"))
MAX_HOURS = float(os.environ.get("WAVEOPT_MAX_HOURS", "3"))
PORT = int(os.environ.get("WAVEOPT_PORT", "8000"))
# Small (Quick-tier) solves leave the GPU mostly idle; several warm workers
# run them concurrently. Each is a separate Julia process.
N_WORKERS = max(1, int(os.environ.get("WAVEOPT_POD_WORKERS", "1")))
POD_ID = os.environ.get("RUNPOD_POD_ID", "")
API_KEY = os.environ.get("WAVEOPT_RUNPOD_KEY") or os.environ.get("RUNPOD_API_KEY", "")

INSTALL_KEY = f"beat{BEAT_VERSION}-julia{JULIA_VERSION}-cuda{CUDA_RUNTIME}"
JULIA_DIR = LOCAL / f"julia-{JULIA_VERSION}"
PYLIB = LOCAL / f"pylib-beat-{BEAT_VERSION}"
DEPOT = LOCAL / "julia-depot"
MARKER = LOCAL / f"ready-{INSTALL_KEY}"
CACHE = HOME / f"install-{INSTALL_KEY}.tar"
WHEEL = f"https://github.com/JWSound/BEAT_Engine/releases/download/v{BEAT_VERSION}/beat_engine-{BEAT_VERSION}-py3-none-any.whl"

STATE = {
    "state": "installing",
    "message": "Booting",
    "gpu": "",
    "boot": time.time(),
    "last_activity": time.time(),
    "install_s": None,
    "warmup_s": None,
}
LOG: collections.deque = collections.deque(maxlen=60)
JOBS: dict[str, dict] = {}
WORKERS: list = []
FREE: "queue.Queue" = None  # type: ignore[assignment]  # idle workers
BUSY = [0]
BUSY_LOCK = threading.Lock()


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    LOG.append(line)
    print(line, flush=True)


def set_state(state: str, message: str) -> None:
    STATE["state"] = state
    STATE["message"] = message
    log(f"{state}: {message}")


def julia_env() -> dict:
    env = dict(os.environ)
    env["JULIA_DEPOT_PATH"] = str(DEPOT)
    env["JULIA_CPU_TARGET"] = "generic"
    env["PATH"] = f"{JULIA_DIR / 'bin'}:{env.get('PATH', '')}"
    env["PYTHONPATH"] = f"{PYLIB}:{env.get('PYTHONPATH', '')}"
    env.setdefault("JULIA_NUM_PRECOMPILE_TASKS", str(os.cpu_count() or 4))
    return env


def run(cmd: list[str], msg: str) -> None:
    set_state("installing", msg)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=julia_env())
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            LOG.append(line[-300:])
    if proc.wait() != 0:
        raise RuntimeError(f"step failed ({msg}); see log")


def install() -> None:
    """Install onto local disk; cache the whole install as one tarball on the
    network volume so later boots restore it with a single sequential read."""
    t0 = time.time()
    HOME.mkdir(parents=True, exist_ok=True)
    LOCAL.mkdir(parents=True, exist_ok=True)
    if not MARKER.exists() and CACHE.exists():
        set_state("installing", f"Restoring cached install ({CACHE.stat().st_size / 1e9:.1f} GB)")
        run(["tar", "--no-same-owner", "-xf", str(CACHE), "-C", "/"], "Restoring cached install from the network volume")
    if not MARKER.exists():
        fresh_install()
        set_state("installing", "Saving install cache to the network volume")
        tmp = CACHE.with_suffix(".partial")
        run(["tar", "-cf", str(tmp), "-C", "/", str(LOCAL).lstrip("/")], "Saving install cache to the network volume")
        tmp.rename(CACHE)
    STATE["install_s"] = round(time.time() - t0, 1)


def fresh_install() -> None:
    if not (JULIA_DIR / ".complete").exists():
        minor = JULIA_VERSION.rsplit(".", 1)[0]
        url = f"https://julialang-s3.julialang.org/bin/linux/x64/{minor}/julia-{JULIA_VERSION}-linux-x86_64.tar.gz"
        tmp = LOCAL / "julia.tgz"
        set_state("installing", f"Downloading Julia {JULIA_VERSION}")
        urllib.request.urlretrieve(url, tmp)
        shutil.rmtree(JULIA_DIR, ignore_errors=True)
        JULIA_DIR.mkdir(parents=True, exist_ok=True)
        run(["tar", "--no-same-owner", "-xzf", str(tmp), "-C", str(JULIA_DIR), "--strip-components=1"], "Unpacking Julia")
        tmp.unlink(missing_ok=True)
        (JULIA_DIR / ".complete").write_text(time.ctime())
    if not (PYLIB / ".complete").exists():
        shutil.rmtree(PYLIB, ignore_errors=True)
        run([sys.executable, "-m", "pip", "install", "--no-cache-dir", "--target", str(PYLIB), WHEEL], f"Installing beat-engine {BEAT_VERSION}")
        (PYLIB / ".complete").write_text(time.ctime())
    run([sys.executable, "-m", "beat_engine", "instantiate", "--backend", "cuda"], "Instantiating BEAT CUDA environment (first boot only, several minutes)")
    project = subprocess.check_output(
        [sys.executable, "-c", "from beat_engine import engine_paths; print(engine_paths('cuda').project)"], env=julia_env(), text=True
    ).strip()
    julia = str(JULIA_DIR / "bin" / "julia")
    run([julia, f"--project={project}", "--startup-file=no", "-e", f'using Pkg; Pkg.instantiate(); using CUDA; CUDA.set_runtime_version!(v"{CUDA_RUNTIME}")'], f"Pinning CUDA runtime {CUDA_RUNTIME}")
    run([julia, f"--project={project}", "--startup-file=no", "-e", "using CUDA, CUDSS; CUDA.precompile_runtime()"], "Precompiling CUDA runtime")
    MARKER.write_text(time.ctime())


def octa_sphere(level: int = 3, radius: float = 0.1):
    """Subdivided octahedron sphere (vertices on the symmetry planes)."""
    verts = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]
    faces = [[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]]
    for _ in range(level):
        cache: dict = {}
        new = []

        def mid(a, b):
            key = (min(a, b), max(a, b))
            if key not in cache:
                p = [(verts[a][k] + verts[b][k]) / 2 for k in range(3)]
                n = sum(c * c for c in p) ** 0.5
                verts.append([c / n for c in p])
                cache[key] = len(verts) - 1
            return cache[key]

        for a, b, c in faces:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            new += [[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]]
        faces = new
    return [[c * radius for c in v] for v in verts], faces


def warmup_request() -> dict:
    import base64
    import struct

    v, f = octa_sphere()
    pts = base64.b64encode(struct.pack(f"<{3 * len(v)}d", *[c for p in v for c in p])).decode()
    con = base64.b64encode(struct.pack(f"<{3 * len(f)}q", *[i for t in f for i in t])).decode()
    tags = base64.b64encode(struct.pack(f"<{len(f)}q", *([2] * len(f)))).decode()
    mesh = {
        "schema_version": 1,
        "points": {"dtype": "<f8", "shape": [len(v), 3], "data": pts},
        "cells": [{"type": "triangle", "connectivity": {"dtype": "<i8", "shape": [len(f), 3], "data": con}, "physical_tags": {"dtype": "<i8", "shape": [len(f)], "data": tags}}],
        "physical_names": {"source": [2, 2]},
    }
    return {
        "schema_version": 1,
        "compiled_system": {
            "id": "system:warmup", "name": "warmup", "contract_version": 1,
            "meshes": [{"id": "mesh:body", "name": "Body", "file": "", "mesh_data": mesh, "purpose": "bem_surface", "scale_to_m": 1.0, "translation_m": [0, 0, 0]}],
            "regions": [{"id": "region:air", "name": "Air", "kind": "unbounded_air", "mesh_ids": ["mesh:body"], "volume_groups": [], "sound_speed_m_per_s": 343.0, "density_kg_per_m3": 1.21, "loss_model": {}}],
            "boundaries": [{"id": "boundary:source", "name": "Source", "kind": "moving", "region_id": "region:air", "group": {"mesh_id": "mesh:body", "dimension": 2, "tag": 2, "name": "source"}, "parameters": {}}],
            "interfaces": [],
            "components": [{"id": "component:source", "name": "Source", "kind": "ideal_velocity_source", "boundary_ids": ["boundary:source"], "parameters": {}}],
            "excitation_ports": [{"id": "excitation:source", "name": "Source", "component_id": "component:source", "kind": "normal_velocity"}],
        },
        "frequencies_hz": [1000.0],
        "excitation_port_ids": ["excitation:source"],
        "outputs": [
            {"id": "pressure", "quantity": "exterior_pressure", "target_ids": [], "options": {"points_m": [[0, 0, 2.0]]}},
            {"id": "impedance", "quantity": "radiation_impedance", "target_ids": ["component:source"], "options": {}},
        ],
        "solver_options": {"precision": "float32", "bem_backend": "cuda", "symmetry": "off", "quadrature_order": 4, "singular_order": 4, "validation_diagnostics": False, "cache_frequency_invariant": True, "static_condensation": False, "phasor_convention": "exp(+i omega t)"},
    }


def _engine(EngineWorker, paths, threads: int):
    return EngineWorker(
        julia_executable=str(JULIA_DIR / "bin" / "julia"),
        solver_script=paths.system_solver,
        julia_project=paths.project,
        julia_threads=threads,
        environment=julia_env(),
        backend_label="BEAT CUDA",
        startup_timeout_s=1800.0,
    )


def _start_one(w) -> None:
    w.ensure_started(status_callback=lambda m: LOG.append(m[-300:]))
    info = w.worker_info or {}
    cuda = (info.get("backends") or {}).get("cuda", {})
    if not cuda.get("available"):
        raise RuntimeError(f"CUDA backend unavailable: {cuda.get('reason')}")
    for ev in w.submit(warmup_request()):
        if ev.get("type") == "failed":
            raise RuntimeError(ev.get("error", "warm-up failed"))


def start_engine() -> None:
    global FREE
    sys.path.insert(0, str(PYLIB))
    os.environ.update({k: v for k, v in julia_env().items() if k in ("JULIA_DEPOT_PATH", "JULIA_CPU_TARGET", "PATH")})
    from beat_engine import EngineWorker, engine_paths

    paths = engine_paths("cuda")
    threads = max(1, (os.cpu_count() or 4) // N_WORKERS)
    set_state("starting", f"Starting {N_WORKERS} Julia + CUDA worker(s), {threads} threads each")
    t0 = time.time()
    first = _engine(EngineWorker, paths, threads)
    set_state("warming", "Compiling GPU kernels (warm-up solve)")
    _start_one(first)  # the first start populates compile caches for the rest
    started = [first]
    errors: list = []

    def extra() -> None:
        try:
            w = _engine(EngineWorker, paths, threads)
            _start_one(w)
            started.append(w)
        except Exception as exc:  # keep serving with fewer workers
            errors.append(str(exc))

    ts = [threading.Thread(target=extra, daemon=True) for _ in range(N_WORKERS - 1)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    if errors:
        log(f"{len(errors)} extra worker(s) failed: {errors[0][-200:]}")
    WORKERS[:] = started
    FREE = queue.Queue()
    for w in started:
        FREE.put(w)
    STATE["workers"] = len(started)
    STATE["warmup_s"] = round(time.time() - t0, 1)
    set_state("ready", f"Ready (install {STATE['install_s']} s, warm-up {STATE['warmup_s']} s, {len(started)} worker(s))")


def gpu_name() -> str:
    try:
        return subprocess.check_output(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"], text=True).strip()
    except Exception:
        return "unknown"


def boot() -> None:
    STATE["gpu"] = gpu_name()
    try:
        install()
        # Remove leftovers of older on-volume layouts (non-blocking).
        threading.Thread(target=lambda: [shutil.rmtree(p, ignore_errors=True) for p in list(HOME.glob("julia-*")) + list(HOME.glob("pylib-*"))], daemon=True).start()
        start_engine()
    except Exception as exc:
        traceback.print_exc()
        set_state("error", str(exc)[-400:])


def self_terminate(reason: str) -> None:
    log(f"Self-terminating: {reason}")
    if POD_ID and API_KEY:
        req = urllib.request.Request(f"https://rest.runpod.io/v1/pods/{POD_ID}", method="DELETE", headers={"Authorization": f"Bearer {API_KEY}"})
        try:
            urllib.request.urlopen(req, timeout=20)
        except Exception as exc:
            log(f"DELETE failed: {exc}")
    time.sleep(5)
    os._exit(0)


def watchdog() -> None:
    while True:
        time.sleep(20)
        now = time.time()
        busy = BUSY[0] > 0
        if not busy and STATE["state"] in ("ready", "error") and now - STATE["last_activity"] > IDLE_MINUTES * 60:
            self_terminate(f"idle for {IDLE_MINUTES} min")
        if now - STATE["boot"] > MAX_HOURS * 3600:
            self_terminate(f"max session {MAX_HOURS} h reached")


def run_job(job: dict) -> None:
    if STATE["state"] != "ready" or FREE is None:
        job["events"].append({"type": "failed", "error": f"worker not ready: {STATE['state']}"})
        job["state"] = "error"
        job.pop("request", None)
        job["done_at"] = time.time()
        return
    worker = FREE.get()
    with BUSY_LOCK:
        BUSY[0] += 1
    job["state"] = "running"
    try:
        req = job["request"]
        req["cancel_path"] = job["cancel_path"]
        for ev in worker.submit(req):
            kind = ev.get("type")
            if kind in ("result", "completed", "failed", "cancelled"):
                job["events"].append(ev)
            STATE["last_activity"] = time.time()
        job["state"] = "done"
    except Exception as exc:
        job["events"].append({"type": "failed", "error": str(exc)})
        job["state"] = "error"
    finally:
        with BUSY_LOCK:
            BUSY[0] -= 1
        FREE.put(worker)
        job.pop("request", None)
        job["done_at"] = time.time()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _json(self, code: int, obj) -> None:
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _auth(self) -> bool:
        if not TOKEN or self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._json(401, {"error": "unauthorized"})
            return False
        STATE["last_activity"] = time.time()
        return True

    def do_GET(self):
        path, _, query = self.path.partition("?")
        params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        if path == "/health":
            return self._json(200, {**STATE, "uptime_s": round(time.time() - STATE["boot"]), "idle_s": round(time.time() - STATE["last_activity"]), "log": list(LOG)[-12:], "beat": BEAT_VERSION})
        if path.startswith("/jobs/"):
            if not self._auth():
                return
            job = JOBS.get(path.split("/")[2])
            if job is None:
                return self._json(404, {"error": "unknown job"})
            after = int(params.get("after", "-1"))
            wait = min(float(params.get("wait", "20")), 50.0)
            t0 = time.time()
            while len(job["events"]) <= after + 1 and job["state"] in ("queued", "running") and time.time() - t0 < wait:
                time.sleep(0.1)
            evs = job["events"][after + 1 :]
            return self._json(200, {"state": job["state"], "events": evs, "next": after + len(evs)})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._auth():
            return
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/solve":
            jid = uuid.uuid4().hex[:12]
            cancel = Path(tempfile.gettempdir()) / f"waveopt-cancel-{jid}"
            job = {"id": jid, "state": "queued", "events": [], "request": body["request"], "cancel_path": str(cancel), "created": time.time()}
            JOBS[jid] = job
            for old in [k for k, j in JOBS.items() if j.get("done_at") and time.time() - j["done_at"] > 900]:
                JOBS.pop(old, None)
            threading.Thread(target=run_job, args=(job,), daemon=True).start()
            return self._json(200, {"job": jid})
        if self.path == "/shutdown":
            self._json(200, {"ok": True})
            threading.Thread(target=self_terminate, args=("shutdown requested",), daemon=True).start()
            return
        self._json(404, {"error": "not found"})

    def do_DELETE(self):
        if not self._auth():
            return
        if self.path.startswith("/jobs/"):
            job = JOBS.get(self.path.split("/")[2])
            if job:
                Path(job["cancel_path"]).write_text("cancel")
            return self._json(200, {"ok": bool(job)})
        self._json(404, {"error": "not found"})


def main() -> None:
    if not TOKEN:
        print("WAVEOPT_TOKEN is required", file=sys.stderr)
        sys.exit(2)
    shutil.which("nvidia-smi")
    threading.Thread(target=boot, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    log(f"listening on :{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
