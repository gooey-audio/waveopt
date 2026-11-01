"""Cabinet panel vibration: thin wrapper around `horn-cli box vibration`.

The solver is the Rust crate `horn-fem` (the same code runs in the browser
via wasm). `validate` asks the CLI to check and normalise the structure
settings; `run` streams its NDJSON progress to `emit` and kills it on
cancel. The original Python implementation lives on in `vibro_reference`
as the parity reference.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from functools import lru_cache

from .beat.worker import Cancelled
from .config import horn_cli

VERSION = 2


def _check(design: dict) -> dict:
    proc = subprocess.run(
        [horn_cli(), "box", "vibration", "-", "--check"],
        input=json.dumps(design),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        lines = proc.stderr.strip().splitlines()
        raise ValueError(lines[-1] if lines else "horn-cli vibration check failed")
    return json.loads(proc.stdout)


def validate(design: dict) -> dict:
    """Normalised `design.structure` settings; ValueError on any problem."""
    if not isinstance(design, dict):
        raise ValueError("vibration analysis requires an enclosure design")
    result = _check(design)
    if result["errors"]:
        raise ValueError("; ".join(result["errors"]))
    return result["structure"]


@lru_cache(maxsize=1)
def materials() -> list[dict]:
    proc = subprocess.run([horn_cli(), "box", "materials"], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "horn-cli box materials failed")
    return json.loads(proc.stdout)


def run(design: dict, emit, cancel: threading.Event | None = None, radiation_backend=None) -> dict:
    """Solve every variant, forwarding `status` / `freq` events to `emit`.

    Wall radiation runs inside horn-cli (horn-bem); `radiation_backend` is
    accepted for API compatibility and ignored.
    """
    proc = subprocess.Popen(
        [horn_cli(), "box", "vibration", "-", "--progress"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin and proc.stdout and proc.stderr

    def killer():
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.kill()
                return
            time.sleep(0.1)

    threading.Thread(target=killer, daemon=True).start()
    try:
        proc.stdin.write(json.dumps(design))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    analysis = None
    for line in proc.stdout:
        if not line.strip():
            continue
        msg = json.loads(line)
        kind = msg.pop("type")
        if kind == "analysis":
            analysis = msg["analysis"]
        else:
            emit(kind, **msg)
    rc = proc.wait()
    if cancel is not None and cancel.is_set():
        raise Cancelled("cancelled")
    if rc != 0 or analysis is None:
        lines = proc.stderr.read().strip().splitlines()
        message = lines[-1] if lines else f"horn-cli exited {rc}"
        raise ValueError(message.removeprefix("Error: "))
    return analysis
