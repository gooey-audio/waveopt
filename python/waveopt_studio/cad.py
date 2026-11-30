"""Experimental CAD builds: a Replicad part script built by the gooey-3d engine.

The local studio builds any script it is given: it runs on your own machine, like the scripts
you run with `gooey-3d cad build` yourself. Builds go to one warm `gooey-3d cad serve` process
(the protocol the hosted Modal API uses), so a rebuild skips the worker's start-up and
OpenCascade init. Every build has its own temporary directory, removed afterwards, and a
wall-clock limit enforced by `cad serve` itself and again here.

Request and response shapes are shared with the hosted adapter (api/cad/build.ts); see
docs/cad.md.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .config import ROOT

# The engine this experiment is pinned to (docs/cad.md). Builds report what actually ran.
PINNED_ENGINE = "gooey-cad 0.3.0 (worker protocol 1)"
TEMPLATE_DIR = ROOT / "cad" / "templates"
BUILD_TIMEOUT_S = 60
SLACK_S = 15
MAX_SOURCE_BYTES = 512 * 1024


def gooey_3d() -> str | None:
    env = os.environ.get("WAVEOPT_GOOEY_3D")
    if env:
        return shutil.which(env)  # a path or a command name; None when it is not executable
    return shutil.which("gooey-3d")


def enabled() -> bool:
    """The local default is on; WAVEOPT_CAD=0 switches the experiment off."""
    return os.environ.get("WAVEOPT_CAD", "1").lower() not in ("0", "false", "off", "no")


_version: str | None = None


def engine_version() -> str | None:
    """The `gooey-cad ...` line of `gooey-3d --version`, or None without a usable engine."""
    global _version
    if _version is not None:
        return _version or None
    exe = gooey_3d()
    if not exe:
        _version = ""
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        _version = ""
        return None
    lines = [l.strip() for l in out.splitlines()]
    cad = next((l for l in lines if l.startswith("gooey-cad")), "")
    head = lines[0] if lines else ""
    _version = f"{head} / {cad}" if cad else ""
    return _version or None


def status() -> tuple[bool, str]:
    """(available, note) for /api/health."""
    if not enabled():
        return False, "CAD builds are switched off on this server (WAVEOPT_CAD=0)"
    if not gooey_3d():
        return False, "gooey-3d is not installed (see docs/cad.md); set WAVEOPT_GOOEY_3D to its path"
    if not engine_version():
        return False, "gooey-3d has no `cad` engine (gooey-cad); install a full build with gooey-cad-worker"
    return True, ""


class _Server:
    """One `gooey-3d cad serve` process; the lock gives one caller at a time."""

    def __init__(self, exe: str):
        self.exe = exe
        self.proc: subprocess.Popen | None = None
        self.lines: queue.Queue = queue.Queue()
        self.next_id = 0
        self.lock = threading.Lock()

    def _start(self) -> None:
        self.proc = subprocess.Popen(
            [self.exe, "cad", "serve", "--timeout", str(BUILD_TIMEOUT_S)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.lines = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self.lines), daemon=True).start()

    @staticmethod
    def _read(proc, lines) -> None:
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        if self.proc:
            self.proc.wait()
        self.proc = None

    def request(self, req: dict, timeout: float) -> dict:
        if self.proc is None or self.proc.poll() is not None:
            self._start()
        self.next_id += 1
        rid = self.next_id
        try:
            self.proc.stdin.write(json.dumps({**req, "id": rid}) + "\n")
            self.proc.stdin.flush()
        except OSError as e:
            self.stop()
            return _err("crash", f"gooey-3d cad serve: {e}")
        deadline = time.monotonic() + timeout
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                self.stop()
                return _err("timeout", f"build exceeded {timeout:g} s")
            if line is None:
                code = self.proc.wait() if self.proc else None
                self.stop()
                return _err("crash", f"gooey-3d cad serve exited {code}")
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and msg.get("id") == rid:
                return msg


def _err(kind: str, message: str, line=None, column=None) -> dict:
    return {"ok": False, "error": {"kind": kind, "message": message, "line": line, "column": column}}


_server: _Server | None = None
_server_lock = threading.Lock()


def _get_server() -> _Server:
    global _server
    with _server_lock:
        if _server is None:
            exe = gooey_3d()
            if not exe:
                raise RuntimeError("gooey-3d is not installed")
            _server = _Server(exe)
        return _server


def shutdown() -> None:
    if _server:
        _server.stop()


def template_source(template: str) -> str:
    """A server-owned template by id (`waveopt-round`)."""
    if not template.replace("-", "").isalnum():
        raise ValueError(f"unknown CAD template {template!r}")
    path = TEMPLATE_DIR / f"{template}.js"
    if not path.is_file():
        raise ValueError(f"unknown CAD template {template!r}")
    return path.read_text()


def build(req: dict) -> dict:
    """Build one revision. `req`: {source | template, params?, step?, revision?, filename?}.

    Always returns a JSON-able dict with `ok`; HTTP-level failures are for malformed requests.
    """
    t0 = time.time()
    source = req.get("source")
    if source is None and req.get("template"):
        source = template_source(str(req["template"]))
    if not isinstance(source, str) or not source.strip():
        raise ValueError("`source` (the part script) or `template` is required")
    if len(source.encode()) > MAX_SOURCE_BYTES:
        raise ValueError(f"part script over {MAX_SOURCE_BYTES // 1024} KB")
    params = req.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("`params` must be an object")
    step = bool(req.get("step"))
    base = {
        "revision": req.get("revision"),
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "params": params,
        "step_requested": step,
        "engine": engine_version(),
        "pinned_engine": PINNED_ENGINE,
        "adapter": "local",
    }
    work = Path(tempfile.mkdtemp(prefix="waveopt-cad-"))
    try:
        src = work / "part.js"
        src.write_text(source)
        # Strings, as `--set k=v` sends them: the worker reads each as its default's type.
        sets = {k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}
        server = _get_server()
        with server.lock:
            res = server.request(
                {"op": "build", "script": str(src), "params": sets, "out": str(work / "out"), "step": step},
                BUILD_TIMEOUT_S + SLACK_S,
            )
        seconds = round(time.time() - t0, 3)
        if not res.get("ok"):
            err = res.get("error") or {"kind": "worker", "message": "build failed"}
            # Script paths in messages are the private temp dir: show the script's own name.
            if isinstance(err.get("message"), str):
                err["message"] = err["message"].replace(str(src), "part.js").replace(str(work), ".")
            err.pop("file", None)
            return {**base, "ok": False, "error": err, "seconds": seconds}
        outputs = res.get("outputs") or {}
        stl = Path(outputs["stl"])
        step_path = Path(outputs["step"]) if outputs.get("step") else None
        report = res.get("report") or {}
        return {
            **base,
            "ok": True,
            "report": report,
            "stl_b64": base64.b64encode(stl.read_bytes()).decode(),
            "step_b64": base64.b64encode(step_path.read_bytes()).decode() if step and step_path and step_path.exists() else None,
            "seconds": seconds,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
