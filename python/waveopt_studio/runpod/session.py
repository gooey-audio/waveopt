"""RunPod GPU backend: launches a pod running BEAT CUDA and proxies solves.

Lifecycle: stopped → provisioning (pod requested) → booting (container
starting) → installing (first boot only: Julia + CUDA onto the network
volume) → warming (GPU kernels compiling) → ready. The pod terminates
itself when idle (and the local server stops it too), so a forgotten
session costs at most `idle_minutes` of GPU time.
"""

from __future__ import annotations

import base64
import gzip
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from ..beat.request import SolveSpec, build_request
from ..beat.worker import Cancelled, SolverUnavailable, parse_result
from ..config import RUNS_DIR
from .client import GPU_PRIORITY, PREFIX, RunPodClient, RunPodError, pick_datacenter

log = logging.getLogger(__name__)

STATE_FILE = RUNS_DIR / "cloud" / "state.json"
WORKER_SRC = Path(__file__).with_name("pod_worker.py")


@dataclass
class CloudConfig:
    image: str = "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04"
    gpus: list[str] = field(default_factory=lambda: list(GPU_PRIORITY))
    volume_gb: int = 40
    container_gb: int = 30
    idle_minutes: float = float(os.environ.get("WAVEOPT_CLOUD_IDLE_MINUTES", "12"))
    max_hours: float = float(os.environ.get("WAVEOPT_CLOUD_MAX_HOURS", "3"))
    min_balance: float = float(os.environ.get("WAVEOPT_CLOUD_MIN_BALANCE", "5"))
    beat_version: str = os.environ.get("WAVEOPT_BEAT_VERSION", "0.2.0")
    datacenter: str | None = os.environ.get("WAVEOPT_CLOUD_DATACENTER") or None
    allowed_cuda: list[str] = field(default_factory=lambda: ["13.0", "12.9", "12.8"])
    # Warm BEAT workers on the pod; >1 runs small solves concurrently.
    pod_workers: int = int(os.environ.get("WAVEOPT_POD_WORKERS", "1"))
    # Attach the shared install-cache volume. Without it the pod installs from
    # scratch (about 5 min) but may land in any datacenter.
    use_volume: bool = True


@dataclass
class CloudState:
    volume_id: str | None = None
    datacenter: str | None = None
    pod_id: str | None = None
    token: str | None = None
    started_at: float | None = None
    cost_per_hr: float | None = None
    gpu: str | None = None
    history: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path = STATE_FILE) -> "CloudState":
        try:
            st = cls(**json.loads(path.read_text()))
        except (OSError, json.JSONDecodeError, TypeError):
            st = cls()
        st._path = path
        return st

    def save(self) -> None:
        path = getattr(self, "_path", STATE_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))


def worker_payload() -> str:
    return base64.b64encode(gzip.compress(WORKER_SRC.read_bytes())).decode()


class CloudBackend:
    name = "beat-cloud"
    family = "beat"
    label = "BEAT · RunPod GPU"
    kind = "cloud"
    auto_start = False

    def __init__(self, client: RunPodClient, config: CloudConfig | None = None, instance: str | None = None, idle_watch: bool = True):
        """`instance` names an extra, independent pod (own state file and pod
        name), so several can run at once; None is the studio's single pod."""
        self.client = client
        self.cfg = config or CloudConfig()
        self.instance = instance
        self.pod_name = f"{PREFIX}{instance}" if instance else f"{PREFIX}beat-gpu"
        state_file = STATE_FILE.with_name(f"state-{instance}.json") if instance else STATE_FILE
        self.st = CloudState.load(state_file)
        self.state = "stopped"
        self.message = ""
        self.health: dict = {}
        self.last_used = time.time()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.http = httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0))
        if self.st.pod_id:
            # Re-attach to a pod left running by a previous server process.
            self.state = "booting"
            self.message = f"Re-attaching to pod {self.st.pod_id}"
            self._spawn(self._wait_ready)
        if idle_watch:
            threading.Thread(target=self._idle_watch, daemon=True).start()

    @classmethod
    def from_env(cls) -> "CloudBackend":
        return cls(RunPodClient())

    # ---------------------------------------------------------------- info
    @property
    def url(self) -> str | None:
        return f"https://{self.st.pod_id}-8000.proxy.runpod.net" if self.st.pod_id else None

    def status(self) -> dict:
        spent = 0.0
        if self.st.started_at and self.st.cost_per_hr:
            spent = (time.time() - self.st.started_at) / 3600 * self.st.cost_per_hr
        return {
            "name": self.name,
            "label": self.label,
            "family": self.family,
            "kind": self.kind,
            "state": self.state,
            "message": self.message,
            "pod_id": self.st.pod_id,
            "gpu": self.st.gpu or self.health.get("gpu"),
            "cost_per_hr": self.st.cost_per_hr,
            "spent": spent,
            "idle_minutes": self.cfg.idle_minutes,
            "log": self.health.get("log", [])[-5:],
        }

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.st.token}"}

    def _spawn(self, fn) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=fn, daemon=True)
            self._thread.start()

    # ----------------------------------------------------------- lifecycle
    def start(self, warm_mesh: dict | None = None) -> None:
        if self.state in ("provisioning", "booting", "installing", "warming", "ready"):
            return
        self.state = "provisioning"
        self.message = "Checking account"
        self._spawn(self._launch)

    def _launch(self) -> None:
        try:
            bal = self.client.balance()
            if bal < self.cfg.min_balance:
                raise RunPodError(f"RunPod balance ${bal:.2f} is below the ${self.cfg.min_balance:.0f} safety minimum")
            if self.cfg.use_volume:
                self._ensure_volume()
            self.message = f"Requesting a GPU in {self.st.datacenter if self.cfg.use_volume else 'any datacenter'}"
            self.st.token = secrets.token_urlsafe(24)
            spec = {
                "name": self.pod_name,
                "imageName": self.cfg.image,
                "computeType": "GPU",
                "gpuTypeIds": self.cfg.gpus,
                "gpuTypePriority": "custom",
                "gpuCount": 1,
                "cloudType": "SECURE",
                "networkVolumeId": self.st.volume_id,
                "volumeMountPath": "/workspace",
                "dataCenterIds": [self.st.datacenter],
                "containerDiskInGb": self.cfg.container_gb,
                "ports": ["8000/http"],
                "allowedCudaVersions": self.cfg.allowed_cuda,
                "minRAMPerGPU": 24,
                "env": {
                    "WAVEOPT_TOKEN": self.st.token,
                    "WAVEOPT_WORKER_B64": worker_payload(),
                    "WAVEOPT_IDLE_MINUTES": str(self.cfg.idle_minutes + 3),
                    "WAVEOPT_MAX_HOURS": str(self.cfg.max_hours),
                    "WAVEOPT_BEAT_VERSION": self.cfg.beat_version,
                    "WAVEOPT_RUNPOD_KEY": self.client.api_key,
                    "WAVEOPT_POD_WORKERS": str(self.cfg.pod_workers),
                },
                "dockerStartCmd": [
                    "bash",
                    "-c",
                    'mkdir -p /workspace/waveopt /opt/waveopt && echo "$WAVEOPT_WORKER_B64" | base64 -d | gunzip > /opt/waveopt/pod_worker.py && exec python3 -u /opt/waveopt/pod_worker.py',
                ],
            }
            if not self.cfg.use_volume:
                for k in ("networkVolumeId", "volumeMountPath", "dataCenterIds"):
                    spec.pop(k)
            pod = self.client.create_pod(spec)
            self.st.pod_id = pod["id"]
            self.st.started_at = time.time()
            self.st.cost_per_hr = pod.get("costPerHr") or pod.get("adjustedCostPerHr")
            gpu = pod.get("gpu") or {}
            self.st.gpu = gpu.get("displayName") or gpu.get("id")
            self.st.history.append({"pod": pod["id"], "start": time.time(), "gpu": self.st.gpu, "cost_per_hr": self.st.cost_per_hr})
            self.st.save()
            self.state = "booting"
            self.message = f"Pod {pod['id']} ({self.st.gpu or 'GPU'}) starting"
            self._wait_ready()
        except Exception as exc:
            log.exception("cloud launch failed")
            self.state = "error"
            self.message = str(exc)[-300:]

    def _ensure_volume(self) -> None:
        vols = {v["id"]: v for v in self.client.volumes()}
        if self.st.volume_id in vols:
            self.st.datacenter = vols[self.st.volume_id]["dataCenterId"]
            return
        existing = [v for v in vols.values() if v.get("name") == f"{PREFIX}beat"]
        if existing:
            self.st.volume_id, self.st.datacenter = existing[0]["id"], existing[0]["dataCenterId"]
        else:
            dc = self.cfg.datacenter or pick_datacenter(self.client.datacenters(), self.cfg.gpus)
            self.message = f"Creating {self.cfg.volume_gb} GB network volume in {dc}"
            vol = self.client.create_volume(f"{PREFIX}beat", self.cfg.volume_gb, dc)
            self.st.volume_id, self.st.datacenter = vol["id"], dc
        self.st.save()

    def _wait_ready(self) -> None:
        t0 = time.time()
        while self.st.pod_id:
            try:
                pod = self.client.pod(self.st.pod_id)
            except RunPodError as exc:
                self.message = str(exc)[:200]
                time.sleep(5)
                continue
            if pod is None or pod.get("desiredStatus") in ("TERMINATED", "EXITED"):
                self._forget("pod is gone")
                return
            try:
                r = self.http.get(f"{self.url}/health", timeout=10)
                if r.status_code == 200:
                    self.health = r.json()
                    self.st.gpu = self.st.gpu or self.health.get("gpu")
                    hs = self.health.get("state")
                    self.state = {"installing": "installing", "starting": "warming", "warming": "warming", "ready": "ready", "error": "error"}.get(hs, "booting")
                    self.message = self.health.get("message", "")
                    if hs == "ready":
                        self.last_used = time.time()
                        return
                    if hs == "error":
                        return
                else:
                    self.state, self.message = "booting", f"Container starting ({int(time.time() - t0)} s)"
            except httpx.HTTPError:
                self.state, self.message = "booting", f"Container starting ({int(time.time() - t0)} s)"
            time.sleep(4)

    def _forget(self, why: str) -> None:
        if self.st.pod_id:
            for h in self.st.history:
                if h.get("pod") == self.st.pod_id and "end" not in h:
                    h["end"] = time.time()
        self.st.pod_id = None
        self.st.token = None
        self.st.started_at = None
        self.st.save()
        self.state = "stopped"
        self.message = why

    def stop(self) -> None:
        pod_id = self.st.pod_id
        if pod_id:
            try:
                self.client.delete_pod(pod_id)
            except RunPodError as exc:
                log.warning("delete pod failed: %s", exc)
        self._forget("stopped")

    def shutdown(self) -> None:
        """Server shutdown: leave a warm pod running so a restarted server can
        re-attach; the pod deletes itself after its idle timeout."""
        log.info("leaving pod %s running (self-terminates when idle)", self.st.pod_id)

    def _idle_watch(self) -> None:
        while True:
            time.sleep(30)
            if self.state == "ready" and time.time() - self.last_used > self.cfg.idle_minutes * 60:
                log.info("cloud backend idle for %.0f min; stopping pod", self.cfg.idle_minutes)
                self.stop()
                self.message = f"Stopped after {self.cfg.idle_minutes:.0f} idle minutes"

    def wait_ready(self, timeout: float = 3600.0) -> None:
        if self.state in ("stopped", "error"):
            self.start()
        t0 = time.time()
        while self.state not in ("ready",):
            if self.state == "error":
                raise SolverUnavailable(f"cloud GPU error: {self.message}")
            if time.time() - t0 > timeout:
                raise SolverUnavailable("cloud GPU start-up timed out")
            time.sleep(1.0)

    # --------------------------------------------------------------- solve
    def solve(self, bem: dict, spec: SolveSpec, on_result, cancel: threading.Event | None = None) -> dict:
        self.wait_ready()
        self.last_used = time.time()
        mesh = bem["mesh"]
        spec.backend = "cuda"
        spec.translation_m = (0.0, 0.0, -bem["depth"] / 1000.0)
        request, layout = build_request(mesh["vertices"], mesh["triangles"], mesh["tags"], spec)
        t0 = time.time()
        r = self.http.post(f"{self.url}/solve", json={"request": request}, headers=self._headers(), timeout=120)
        r.raise_for_status()
        jid = r.json()["job"]
        after, n = -1, 0
        cancelled_sent = False
        while True:
            if cancel is not None and cancel.is_set() and not cancelled_sent:
                self.http.delete(f"{self.url}/jobs/{jid}", headers=self._headers())
                cancelled_sent = True
            if not self.st.pod_id:
                raise SolverUnavailable("pod stopped")
            try:
                resp = self.http.get(f"{self.url}/jobs/{jid}", params={"after": after, "wait": 20}, headers=self._headers(), timeout=60)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                log.warning("poll failed: %s", exc)
                time.sleep(2)
                continue
            data = resp.json()
            for ev in data["events"]:
                after += 1
                kind = ev.get("type")
                if kind == "result":
                    n += 1
                    parsed = parse_result(ev["result"], layout)
                    parsed["elapsed_s"] = time.time() - t0
                    on_result(parsed)
                elif kind == "failed":
                    raise RuntimeError(ev.get("error", "cloud solve failed"))
                elif kind == "cancelled":
                    raise Cancelled("cancelled")
            self.last_used = time.time()
            if data["state"] in ("done", "error") and not data["events"]:
                break
        return {"solved": n, "elapsed_s": time.time() - t0, "layout": layout}

    def teardown(self) -> None:
        """Stop the pod and delete the network volume (removes the install cache)."""
        self.stop()
        if self.st.volume_id:
            self.client.delete_volume(self.st.volume_id)
            self.st.volume_id = None
            self.st.datacenter = None
            self.st.save()
