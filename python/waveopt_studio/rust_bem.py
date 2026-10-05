"""Native Rust BEM backend (`horn-bem` CLI, no Julia).

Collocation Burton–Miller with constant elements (see crates/horn-bem).
Same conventions as the BEAT backend: exp(+iωt), normals into the air,
throat tag 2 driven at 1 m/s, mouth plane at z = 0.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time

import numpy as np

from .beat.request import arc_points
from .beat.worker import Cancelled
from .config import horn_bem


class RustBem:
    name = "rust"
    family = "horn-bem"
    label = "horn-bem · Rust, local CPU"
    kind = "local"

    def __init__(self, threads: int | None = None, precision: str = "f32"):
        self.threads = threads
        self.precision = precision

    def available(self) -> bool:
        return horn_bem() is not None

    def status(self) -> dict:
        ok = self.available()
        return {
            "name": self.name,
            "label": self.label,
            "family": self.family,
            "kind": self.kind,
            "state": "ready" if ok else "unavailable",
            "message": "Native Rust BEM (cross-checked against BEAT)" if ok else "build with `cargo build --release -p horn-bem`",
        }

    def start(self, warm_mesh: dict | None = None) -> None:
        pass

    def solve(self, bem: dict, spec, on_result, cancel: threading.Event | None = None) -> dict:
        exe = horn_bem()
        if exe is None:
            raise RuntimeError("horn-bem binary not found")
        mesh = bem["mesh"]
        depth_m = bem["depth"] / 1000.0
        verts = (np.asarray(mesh["vertices"], float) * 1e-3 - np.array([0.0, 0.0, depth_m])).tolist()
        angles, hpts, vpts = arc_points(spec.distance_m, spec.step_deg)
        points = np.vstack([hpts, vpts]).tolist()
        sym = {"off": "Off", "x": "X", "xy": "XY"}[mesh["symmetry"]]
        problem = {
            "mesh": {"vertices": verts, "triangles": mesh["triangles"], "tags": mesh["tags"]},
            "velocities": {"2": [1.0, 0.0]},
            "observation_points": points,
            "frequencies": list(spec.frequencies_hz),
            "options": {"symmetry": sym, "precision": self.precision},
        }
        args = [exe, "-"]
        if self.threads:
            args += ["--threads", str(self.threads)]
        t0 = time.time()
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ))
        assert proc.stdin and proc.stdout
        proc.stdin.write(json.dumps(problem))
        proc.stdin.close()
        n_arc = len(angles)
        n = 0

        def killer():
            while proc.poll() is None:
                if cancel is not None and cancel.is_set():
                    proc.kill()
                    return
                time.sleep(0.2)

        threading.Thread(target=killer, daemon=True).start()
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if "error" in msg:
                raise RuntimeError(f"horn-bem: {msg['error']}")
            p = np.asarray(msg["pressure_at_points"], float)
            p = p[:, 0] + 1j * p[:, 1]
            z = msg["impedance_by_tag"].get("2")
            n += 1
            on_result(
                {
                    "freq": float(msg["frequency_hz"]),
                    "h": p[:n_arc],
                    "v": p[n_arc : 2 * n_arc],
                    "z": complex(z[0], z[1]) if z else complex("nan"),
                    "elapsed_s": time.time() - t0,
                    "timings": msg.get("timings", {}),
                }
            )
        rc = proc.wait()
        if cancel is not None and cancel.is_set():
            raise Cancelled("cancelled")
        if rc != 0:
            raise RuntimeError(f"horn-bem exited {rc}: {proc.stderr.read()[-500:] if proc.stderr else ''}")
        return {"solved": n, "elapsed_s": time.time() - t0, "layout": {"angles_deg": angles.tolist(), "n_arc": n_arc}}
