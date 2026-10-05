"""Experimental hybrid BEM: Rust integration, Tinygrad Metal matvecs, host GMRES.

Complex values use separate real/imaginary float32 tensors. Arnoldi and the
small Hessenberg least-squares problem remain on the CPU. No LU fallback.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from .beat.request import arc_points
from .beat.worker import Cancelled
from .config import horn_bem


def gmres_metal(
    matrix, rhs, *, device="METAL", rtol=2e-5, restart=40, maxiter=400, cancel=None
):
    """Right-Jacobi restarted GMRES with an independently checked true residual.

    ``maxiter`` counts Arnoldi steps, not restart cycles. NUMPY selects CPU BLAS
    with the same split-complex matvec and GMRES algorithm for benchmarking.
    CPU selects Tinygrad's CPU runtime for tests. The studio uses METAL.
    """
    started = time.perf_counter()
    a = np.asarray(matrix, dtype=np.complex64)
    b = np.asarray(rhs, dtype=np.complex128)
    n = len(b)
    if a.shape != (n, n) or b.shape != (n,) or n == 0:
        raise ValueError("expected a nonempty square matrix and matching RHS")
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("matrix and RHS must be finite")
    if not 0 < rtol < 1 or restart < 1 or maxiter < 1:
        raise ValueError("invalid GMRES tolerance or iteration limit")
    norm_b = np.linalg.norm(b)
    if norm_b == 0:
        return np.zeros(n, np.complex64), {
            "iterations": 0,
            "relative_residual": 0.0,
            "setup_s": time.perf_counter() - started,
            "matvec_s": 0.0,
            "residual_check_s": 0.0,
            "host_iteration_s": 0.0,
        }
    diagonal = np.diag(a).astype(np.complex128)
    if np.any(np.abs(diagonal) < np.finfo(np.float32).tiny):
        raise RuntimeError("Jacobi preconditioner has a zero diagonal")
    inverse = 1.0 / diagonal
    scaled = (a * inverse[None, :]).astype(np.complex64)
    if not np.isfinite(scaled).all():
        raise RuntimeError("Jacobi-preconditioned matrix exceeds float32 range")
    ar, ai = np.ascontiguousarray(scaled.real), np.ascontiguousarray(scaled.imag)
    if device != "NUMPY":
        from tinygrad import Tensor, TinyJit

        ar = Tensor(ar, device=device).realize()
        ai = Tensor(ai, device=device).realize()

        @TinyJit
        def multiply(v):
            real, imag = ar @ v, ai @ v
            return (
                (real[:, 0] - imag[:, 1])
                .stack(real[:, 1] + imag[:, 0], dim=1)
                .realize()
            )

    matvec_s = 0.0
    residual_check_s = 0.0

    def matvec(v):
        nonlocal matvec_s
        if cancel is not None and cancel.is_set():
            raise Cancelled("cancelled")
        t = time.perf_counter()
        split = np.stack((v.real, v.imag), axis=1).astype(np.float32)
        if device == "NUMPY":
            real, imag = ar @ split, ai @ split
            out = np.stack((real[:, 0] - imag[:, 1], real[:, 1] + imag[:, 0]), axis=1)
        else:
            out = multiply(Tensor(split, device=device)).numpy()
        matvec_s += time.perf_counter() - t
        return out[:, 0].astype(np.float64) + 1j * out[:, 1].astype(np.float64)

    y = np.zeros(n, np.complex128)
    residual = b.copy()
    steps = 0
    relative = float("inf")
    # Use float64 host arithmetic for residual validation, not the GPU's
    # float32 matvec or the Hessenberg residual estimate.
    reference = a.astype(np.complex128)
    setup_s = time.perf_counter() - started
    while steps < maxiter:
        beta = np.linalg.norm(residual)
        m = min(restart, maxiter - steps, n)
        basis = np.zeros((n, m + 1), np.complex128)
        h = np.zeros((m + 1, m), np.complex128)
        basis[:, 0] = residual / beta
        target = np.zeros(m + 1, np.complex128)
        target[0] = beta
        for j in range(m):
            w = matvec(basis[:, j])
            # Two projection passes guard against loss of orthogonality.
            for _ in range(2):
                projection = basis[:, : j + 1].conj().T @ w
                h[: j + 1, j] += projection
                w -= basis[:, : j + 1] @ projection
            h[j + 1, j] = np.linalg.norm(w)
            breakdown = abs(h[j + 1, j]) < 1e-12
            if not breakdown:
                basis[:, j + 1] = w / h[j + 1, j]
            steps += 1
            coefficients = np.linalg.lstsq(
                h[: j + 2, : j + 1], target[: j + 2], rcond=None
            )[0]
            estimate = np.linalg.norm(
                target[: j + 2] - h[: j + 2, : j + 1] @ coefficients
            )
            if estimate <= rtol * norm_b or breakdown or j == m - 1:
                candidate = y + basis[:, : j + 1] @ coefficients
                pressure = inverse * candidate
                # Check the actual float32 pressure sent back to Rust.
                pressure = pressure.astype(np.complex64)
                t = time.perf_counter()
                residual = b - reference @ pressure.astype(np.complex128)
                relative = float(np.linalg.norm(residual) / norm_b)
                residual_check_s += time.perf_counter() - t
                if np.isfinite(relative) and relative <= rtol:
                    return pressure, {
                        "iterations": steps,
                        "relative_residual": relative,
                        "setup_s": setup_s,
                        "matvec_s": matvec_s,
                        "residual_check_s": residual_check_s,
                        "host_iteration_s": time.perf_counter()
                        - started
                        - setup_s
                        - matvec_s
                        - residual_check_s,
                    }
                y = pressure.astype(np.complex128) / inverse
                break
    raise RuntimeError(
        f"{device} GMRES did not converge after {steps} iterations (relative residual {relative:.3g})"
    )


class TinygradBem:
    name = "tinygrad-metal"
    # Separate from Rust's family: don't accidentally reuse a CPU LU result.
    family = "tinygrad-metal-v1"
    label = "Tinygrad Metal (experimental hybrid)"
    kind = "local"
    auto_start = False

    def __init__(self, *, device="METAL"):
        if device not in ("METAL", "NUMPY"):
            raise ValueError("backend device must be METAL or NUMPY")
        self.device = device
        if device == "NUMPY":
            self.name = "numpy-gmres"
            self.family = "numpy-gmres-v1"
            self.label = "CPU BLAS GMRES (benchmark)"

    def available(self):
        if self.device == "NUMPY":
            return horn_bem() is not None
        return (
            sys.platform == "darwin"
            and importlib.util.find_spec("tinygrad") is not None
            and horn_bem() is not None
        )

    def status(self):
        return {
            "name": self.name,
            "family": self.family,
            "label": self.label,
            "kind": self.kind,
            "state": "ready" if self.available() else "unavailable",
            "message": f"Experimental: Rust assembly + {self.device} matvecs, CPU Arnoldi; no LU fallback"
            if self.available()
            else "Requires macOS, Python [tinygrad] extra, and the worktree horn-bem build",
        }

    def start(self, warm_mesh=None):
        if not self.available():
            raise RuntimeError(self.status()["message"])
        if self.device == "NUMPY":
            return
        from tinygrad import Tensor

        Tensor([1.0], device="METAL").realize()

    def solve(self, bem, spec, on_result, cancel=None):
        self.start()
        mesh = bem["mesh"]
        angles, hpts, vpts = arc_points(spec.distance_m, spec.step_deg)
        verts = np.asarray(mesh["vertices"], float) * 1e-3 - [0, 0, bem["depth"] / 1000]
        problem = {
            "mesh": {
                "vertices": verts.tolist(),
                "triangles": mesh["triangles"],
                "tags": mesh["tags"],
            },
            "velocities": {"2": [1.0, 0.0]},
            "observation_points": np.vstack([hpts, vpts]).tolist(),
            "frequencies": list(spec.frequencies_hz),
            "options": {
                "symmetry": {"off": "Off", "x": "X", "xy": "XY"}[mesh["symmetry"]],
                "precision": "f32",
            },
        }
        # Bound dense matrices before allocating host/GPU copies. Larger
        # designs should use the established Rust or cloud backend for now.
        if len(mesh["triangles"]) > 4096:
            raise ValueError(
                "Experimental Metal backend supports at most 4096 unknowns"
            )
        t0 = time.monotonic()
        solved = 0
        with (
            tempfile.TemporaryDirectory(prefix="waveopt-metal-") as directory,
            tempfile.TemporaryFile(mode="w+t") as stderr,
        ):
            proc = subprocess.Popen(
                [horn_bem(), "-", "--tensor-worker", directory],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
            )
            finished = threading.Event()

            def watch_cancel():
                while not finished.wait(0.1):
                    if cancel is not None and cancel.is_set():
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                        return

            watcher = threading.Thread(target=watch_cancel, daemon=True)
            watcher.start()
            try:
                proc.stdin.write(json.dumps(problem) + "\n")
                proc.stdin.flush()
                for line in proc.stdout:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled("cancelled")
                    msg = json.loads(line)
                    if "error" in msg:
                        raise RuntimeError(msg["error"])
                    if msg.get("type") == "system":
                        n = msg["n"]
                        if not 0 < n <= 4096:
                            raise ValueError("invalid external system size")
                        a = np.fromfile(
                            Path(directory) / "matrix.bin", dtype="<c8"
                        ).reshape((n, n), order="F")
                        b = np.fromfile(Path(directory) / "rhs.bin", dtype="<c8")
                        started = time.monotonic()
                        p, diagnostics = gmres_metal(
                            a, b, device=self.device, cancel=cancel
                        )
                        solve_s = time.monotonic() - started
                        p.astype("<c8").tofile(Path(directory) / "pressure.bin")
                        proc.stdin.write(json.dumps({"solve_s": solve_s}) + "\n")
                        proc.stdin.flush()
                    else:
                        p = np.asarray(msg["pressure_at_points"], float)
                        p = p[:, 0] + 1j * p[:, 1]
                        z = msg["impedance_by_tag"].get("2")
                        solved += 1
                        on_result(
                            {
                                "freq": msg["frequency_hz"],
                                "h": p[: len(angles)],
                                "v": p[len(angles) :],
                                "z": complex(*z) if z else complex("nan"),
                                "elapsed_s": time.monotonic() - t0,
                                "timings": msg["timings"],
                                "iterative": diagnostics,
                            }
                        )
                rc = proc.wait()
                if cancel is not None and cancel.is_set():
                    raise Cancelled("cancelled")
                if rc != 0:
                    stderr.seek(0)
                    raise RuntimeError(
                        f"horn-bem tensor worker exited {rc}: {stderr.read()[-1000:]}"
                    )
                if solved != len(spec.frequencies_hz):
                    raise RuntimeError(
                        "tensor worker ended before all frequencies were solved"
                    )
            finally:
                finished.set()
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
                proc.stdin.close()
                proc.stdout.close()
                watcher.join()
        return {
            "solved": solved,
            "elapsed_s": time.monotonic() - t0,
            "layout": {"angles_deg": angles.tolist(), "n_arc": len(angles)},
        }
