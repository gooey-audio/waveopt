"""Opt-in, uncached Rust/Metal BEM benchmark; no Studio backend registration.

Build the bench_ffi example with --features benchmark in an isolated Cargo target.
Use a separate Python environment with a pinned PyTorch nightly and NumPy.
The C ABI shares host arrays in-process; device copies remain explicitly timed.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from waveopt_studio import geometry
from waveopt_studio.beat.request import arc_points
from waveopt_studio.config import horn_cli
from waveopt_studio.metrics import Polars, analyze


def emit(record):
    print(json.dumps(record, allow_nan=False), flush=True)


class Bridge:
    def __init__(self, library):
        self.sizes = {}
        self.lib = ctypes.CDLL(str(library))
        self.lib.waveopt_bench_create.argtypes = [ctypes.c_char_p]
        self.lib.waveopt_bench_create.restype = ctypes.c_void_p
        self.lib.waveopt_bench_destroy.argtypes = [ctypes.c_void_p]
        self.lib.waveopt_bench_destroy.restype = None
        self.lib.waveopt_bench_error.argtypes = []
        self.lib.waveopt_bench_error.restype = ctypes.c_char_p
        self.lib.waveopt_bench_free_string.argtypes = [ctypes.c_void_p]
        self.lib.waveopt_bench_free_string.restype = None
        self.lib.waveopt_bench_run.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        self.lib.waveopt_bench_run.restype = ctypes.c_void_p

    def create(self, problem):
        handle = self.lib.waveopt_bench_create(json.dumps(problem).encode())
        if not handle:
            raise RuntimeError(self.lib.waveopt_bench_error().decode())
        self.sizes[handle] = len(problem["mesh"]["triangles"])
        return handle

    def destroy(self, handle):
        self.sizes.pop(handle)
        self.lib.waveopt_bench_destroy(handle)

    def run(self, handle, action, frequencies, a=None, b=None, p=None):
        n, batch = self.sizes[handle], len(frequencies)
        required = {
            "assemble": (a, b),
            "lu": (a, b, p),
            "evaluate": (p,),
            "reference": (),
        }
        if action not in required or any(arr is None for arr in required[action]):
            raise ValueError("unknown action or missing FFI buffers")
        for array, shape in ((a, (batch, n, n)), (b, (batch, n)), (p, (batch, n))):
            if array is not None and array.shape != shape:
                raise ValueError("incorrect FFI buffer shape")
        for array in (a, b, p):
            if array is not None and (
                array.dtype != np.complex64
                or not array.flags.c_contiguous
                or not array.flags.writeable
                or not array.flags.aligned
            ):
                raise ValueError(
                    "FFI arrays must be aligned writable contiguous complex64"
                )
        arrays = [arr for arr in (a, b, p) if arr is not None]
        if any(
            np.shares_memory(arr, other)
            for i, arr in enumerate(arrays)
            for other in arrays[i + 1 :]
        ):
            raise ValueError("FFI arrays must not overlap")
        request = json.dumps({"action": action, "frequencies": frequencies}).encode()
        pointer = self.lib.waveopt_bench_run(
            handle,
            request,
            *[None if arr is None else arr.ctypes.data for arr in (a, b, p)],
        )
        if not pointer:
            raise RuntimeError(self.lib.waveopt_bench_error().decode())
        try:
            return json.loads(ctypes.string_at(pointer))
        finally:
            self.lib.waveopt_bench_free_string(pointer)


def complex_values(values):
    values = np.asarray(values, dtype=np.float64)
    if values.ndim < 1 or values.shape[-1] != 2:
        raise ValueError("unexpected complex output layout")
    return values[..., 0] + 1j * values[..., 1]


def relative_error(actual, reference):
    if actual.shape != reference.shape or not np.isfinite(actual).all():
        raise ValueError("invalid output shape or nonfinite values")
    norm = np.linalg.norm(reference)
    if not np.isfinite(reference).all() or norm == 0:
        raise ValueError("invalid or zero reference")
    return float(np.linalg.norm(actual - reference) / norm)


def residuals(a, b, p):
    # Accumulate in complex128, in row blocks to avoid a second dense f64 matrix.
    errors = []
    for matrix, rhs, pressure in zip(a, b, p, strict=True):
        pressure = pressure.astype(np.complex128)
        residual = rhs.astype(np.complex128)
        for start in range(0, len(rhs), 128):
            stop = min(start + 128, len(rhs))
            residual[start:stop] -= matrix[start:stop].astype(np.complex128) @ pressure
        norm = np.linalg.norm(rhs.astype(np.complex128))
        if norm == 0 or not np.isfinite(norm) or not np.isfinite(residual).all():
            raise ValueError("invalid residual or zero RHS")
        errors.append(float(np.linalg.norm(residual) / norm))
    return errors


def compare_results(actual, reference, frequencies=None, observation_count=None):
    if len(actual) != len(reference) or not actual:
        raise ValueError("incomplete sweep")
    pressure, impedance = [], []
    for results in (actual, reference):
        if frequencies is not None:
            returned = [r["frequency_hz"] for r in results]
            if len(returned) != len(frequencies) or not np.allclose(
                returned, frequencies, rtol=1e-12, atol=0
            ):
                raise ValueError("incomplete or unexpected frequency sequence")
        if observation_count is not None and any(
            complex_values(r["pressure_at_points"]).shape != (observation_count,)
            for r in results
        ):
            raise ValueError("unexpected observation count")
    for result, ref in zip(actual, reference, strict=True):
        if result["frequency_hz"] != ref["frequency_hz"]:
            raise ValueError("frequency mismatch")
        pressure.append(
            relative_error(
                complex_values(result["pressure_at_points"]),
                complex_values(ref["pressure_at_points"]),
            )
        )
        impedance.append(
            relative_error(
                complex_values(result["impedance_by_tag"]["2"]),
                complex_values(ref["impedance_by_tag"]["2"]),
            )
        )
    return {"max_pressure_error": max(pressure), "max_impedance_error": max(impedance)}


def score(results, angles, area):
    frequencies = np.array([r["frequency_hz"] for r in results])
    if np.count_nonzero((frequencies >= 1000) & (frequencies <= 16000)) < 5:
        return None
    pressure = complex_values([r["pressure_at_points"] for r in results])
    polars = Polars(
        np.array([r["frequency_hz"] for r in results]),
        angles,
        pressure[:, : len(angles)],
        pressure[:, len(angles) :],
        complex_values([r["impedance_by_tag"]["2"] for r in results]),
        area,
    )
    value = analyze(polars)["score"]
    return value if np.isfinite(value) else None


def metal_solve(torch, a, b):
    torch.mps.synchronize()
    started = time.perf_counter()
    matrix = torch.from_numpy(a).to("mps")
    rhs = torch.from_numpy(b[..., None]).to("mps")
    torch.mps.synchronize()
    copied = time.perf_counter()
    lu, pivots, info = torch.linalg.lu_factor_ex(matrix, check_errors=False)
    torch.mps.synchronize()
    factored = time.perf_counter()
    x = torch.linalg.lu_solve(lu, pivots, rhs)
    torch.mps.synchronize()
    solved = time.perf_counter()
    memory = {
        "sampled_mps_allocated_bytes": torch.mps.current_allocated_memory(),
        "sampled_mps_driver_bytes": torch.mps.driver_allocated_memory(),
    }
    pressure = x.cpu().numpy()[..., 0].copy()
    status = info.cpu().numpy().tolist()
    torch.mps.synchronize()
    finished = time.perf_counter()
    if any(status) or not np.isfinite(pressure).all():
        raise RuntimeError(f"Metal LU failed: info={status}")
    return pressure, {
        "upload_s": copied - started,
        "lu_s": factored - copied,
        "backsolve_s": solved - factored,
        "readback_status_s": finished - solved,
        "wall_s": finished - started,
        "info": status,
        **memory,
    }


def make_problem(bem):
    mesh = bem["mesh"]
    vertices = np.asarray(mesh["vertices"], float) * 1e-3
    vertices -= [0, 0, bem["depth"] / 1000]
    angles, h, v = arc_points(2.0, 5.0)
    triangles = vertices[np.asarray(mesh["triangles"])]
    areas = (
        np.linalg.norm(
            np.cross(
                triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
            ),
            axis=1,
        )
        / 2
    )
    area = float(areas[np.asarray(mesh["tags"]) == 2].sum())
    area *= {"off": 1, "x": 2, "xy": 4}[mesh["symmetry"]]
    return (
        {
            "mesh": {
                "vertices": vertices.tolist(),
                "triangles": mesh["triangles"],
                "tags": mesh["tags"],
            },
            "velocities": {"2": [1.0, 0.0]},
            "observation_points": np.vstack([h, v]).tolist(),
            "options": {
                "symmetry": {"off": "Off", "x": "X", "xy": "XY"}[mesh["symmetry"]],
                "precision": "f32",
                "compute_surface_pressure": True,
            },
        },
        angles,
        area,
    )


def kernel_benchmark(
    bridge, torch, problem, frequencies, batches, repeats, context, memory_gib
):
    n = context["unknowns"]
    handle = bridge.create(problem)
    try:
        for batch in batches:
            if batch > len(frequencies):
                emit({"type": "skip", **context, "batch": batch, "reason": "fewer distinct frequencies than batch"})
                continue
            if not fits_memory(n, batch, memory_gib):
                emit(
                    {
                        "type": "skip",
                        **context,
                        "batch": batch,
                        "reason": "memory budget",
                    }
                )
                continue
            indices = [len(frequencies) - 1] if batch == 1 else np.linspace(0, len(frequencies) - 1, batch, dtype=int)
            freqs = [frequencies[i] for i in indices]
            a, b = (
                np.empty((batch, n, n), np.complex64),
                np.empty((batch, n), np.complex64),
            )
            assembly = bridge.run(handle, "assemble", freqs, a, b)
            native = np.empty_like(b)
            records = []
            for repeat in range(repeats + 1):
                order = ["rust", "metal"] if repeat % 2 == 0 else ["metal", "rust"]
                measurements = {}
                for backend in order:
                    started = time.perf_counter()
                    if backend == "rust":
                        stages = bridge.run(handle, "lu", freqs, a, b, native)
                        measurements[backend] = {
                            "wall_s": time.perf_counter() - started,
                            "stages": stages,
                        }
                    else:
                        pressure, measurements[backend] = metal_solve(torch, a, b)
                        measurements[backend]["staged_wall_s"] = measurements[backend][
                            "wall_s"
                        ]
                        measurements[backend]["wall_s"] = time.perf_counter() - started
                error = relative_error(pressure, native)
                residual = max(residuals(a, b, pressure))
                native_residual = max(residuals(a, b, native))
                record = {
                    "type": "kernel",
                    **context,
                    "batch": batch,
                    "frequencies": freqs,
                    "repeat": repeat,
                    "warm": repeat > 0,
                    "order": order,
                    "measurements": measurements,
                    "max_residual": residual,
                    "native_max_residual": native_residual,
                    "surface_pressure_error": error,
                    "process_peak_rss_bytes": resource.getrusage(
                        resource.RUSAGE_SELF
                    ).ru_maxrss,
                }
                emit(record)
                if max(residual, native_residual) > 2e-5 or error > 1e-3:
                    raise RuntimeError(
                        "Metal solve failed numerical acceptance thresholds"
                    )
                if repeat:
                    records.append(record)
            medians = {
                name: statistics.median(
                    r["measurements"][name]["wall_s"] for r in records
                )
                for name in ("rust", "metal")
            }
            emit(
                {
                    "type": "kernel_summary",
                    **context,
                    "batch": batch,
                    "median_wall_s": medians,
                    "speedup": medians["rust"] / medians["metal"],
                    "assembly": assembly,
                }
            )
            del a, b, native, pressure
            torch.mps.empty_cache()
    finally:
        bridge.destroy(handle)


def fits_memory(n, batch, memory_gib):
    # Host input, device input/factors/workspaces/copies plus assembly scratch.
    return (6 * batch + 2) * 8 * n * n <= memory_gib * 1024**3


def sweep_benchmark(
    bridge,
    torch,
    problem,
    frequencies,
    batches,
    repeats,
    context,
    memory_gib,
    angles,
    area,
):
    n = context["unknowns"]
    names = ["rust"] + [
        f"metal-{b}"
        for b in batches
        if fits_memory(n, min(b, len(frequencies)), memory_gib)
    ]
    records = []
    for repeat in range(repeats + 1):
        order = names[repeat % len(names) :] + names[: repeat % len(names)]
        measurements, results = {}, {}
        for name in order:
            started = time.perf_counter()
            handle = bridge.create(problem)
            diagnostics = []
            audit_s = 0.0
            try:
                if name == "rust":
                    results[name] = bridge.run(handle, "reference", frequencies)[
                        "results"
                    ]
                else:
                    results[name] = []
                    batch = int(name.split("-")[1])
                    for start in range(0, len(frequencies), batch):
                        freqs = frequencies[start : start + batch]
                        a = np.empty((len(freqs), n, n), np.complex64)
                        b = np.empty((len(freqs), n), np.complex64)
                        assembly = bridge.run(handle, "assemble", freqs, a, b)
                        pressure, timing = metal_solve(torch, a, b)
                        results[name].extend(
                            bridge.run(handle, "evaluate", freqs, p=pressure)["results"]
                        )
                        audit_start = time.perf_counter()
                        residual = max(residuals(a, b, pressure))
                        audit_s += time.perf_counter() - audit_start
                        if residual > 2e-5:
                            raise RuntimeError(
                                f"Metal residual {residual} exceeds tolerance"
                            )
                        diagnostics.append(
                            {
                                "frequencies": freqs,
                                "assembly": assembly,
                                "solve": timing,
                                "max_residual": residual,
                            }
                        )
                        del a, b, pressure
            finally:
                bridge.destroy(handle)
            wall = time.perf_counter() - started
            measurements[name] = {
                "wall_s": wall - audit_s,
                "wall_with_residual_audit_s": wall,
                "residual_audit_s": audit_s,
                "batches": diagnostics,
            }
            torch.mps.empty_cache()
        for name in names:
            errors = compare_results(
                results[name], results["rust"], frequencies, 2 * len(angles)
            )
            measurements[name].update(errors)
            if max(errors.values()) > 1e-3:
                raise RuntimeError(f"{name}: acoustic disagreement exceeds 0.1%")
            measurements[name]["score"] = score(results[name], angles, area)
            if measurements[name]["score"] is None:
                measurements[name]["score_note"] = (
                    "Insufficient scoring-band samples or nonfinite score"
                )
        record = {
            "type": "sweep",
            **context,
            "repeat": repeat,
            "warm": repeat > 0,
            "order": order,
            "measurements": measurements,
            "process_peak_rss_bytes": resource.getrusage(
                resource.RUSAGE_SELF
            ).ru_maxrss,
        }
        emit(record)
        if repeat:
            records.append(record)
    medians = {
        name: statistics.median(r["measurements"][name]["wall_s"] for r in records)
        for name in names
    }
    audited = {
        name: statistics.median(
            r["measurements"][name]["wall_with_residual_audit_s"] for r in records
        )
        for name in names
    }
    emit(
        {
            "type": "sweep_summary",
            **context,
            "median_wall_s": medians,
            "median_wall_with_residual_audit_s": audited,
            "speedup": {name: medians["rust"] / medians[name] for name in names},
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--library",
        type=Path,
        default=ROOT / "target/torch-metal-bench/release/examples/libbench_ffi.dylib",
    )
    parser.add_argument("--preset", default="Tritonia-like")
    parser.add_argument("--tier", choices=["quick", "full"], default="full")
    parser.add_argument("--scales", nargs="+", type=float, default=[1.0])
    parser.add_argument("--frequencies", nargs="+", type=float)
    parser.add_argument("--batches", nargs="+", type=int, default=[1, 4, 8])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--mode", choices=["kernel", "sweep", "both"], default="both")
    parser.add_argument("--max-unknowns", type=int, default=11000)
    parser.add_argument("--memory-gib", type=float, default=8.0)
    args = parser.parse_args()
    frequencies = args.frequencies or np.geomspace(250, 20000, 32).tolist()
    values = [*args.scales, *frequencies, args.memory_gib]
    if (
        not np.isfinite(values).all()
        or min(values) <= 0
        or args.repeats < 1
        or min(args.batches) < 1
        or args.max_unknowns < 1
    ):
        parser.error(
            "sizes, frequencies, repeats and budgets must be finite and positive"
        )
    if len(set(frequencies)) != len(frequencies) or len(set(args.batches)) != len(
        args.batches
    ):
        parser.error("frequencies and batches must be unique")
    if os.environ.get("PYTORCH_ENABLE_MPS_FALLBACK") == "1":
        parser.error(
            "disable PYTORCH_ENABLE_MPS_FALLBACK: this benchmark must not fall back to CPU"
        )
    import_started = time.perf_counter()
    import torch

    import_s = time.perf_counter() - import_started
    if not torch.backends.mps.is_available():
        parser.error("Metal is unavailable")
    # Tiny solve verifies actual complex LU support; version strings are insufficient.
    smoke_a = np.eye(8, dtype=np.complex64)[None] * (2 + 1j)
    smoke_b = np.ones((1, 8), np.complex64)
    smoke_p, smoke_timing = metal_solve(torch, smoke_a, smoke_b)
    if max(residuals(smoke_a, smoke_b, smoke_p)) > 2e-5:
        raise RuntimeError("Metal complex LU smoke test failed")
    emit(
        {
            "type": "config",
            "torch": torch.__version__,
            "torch_git": torch.version.git_version,
            "numpy": np.__version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "torch_import_s": import_s,
            "first_metal_smoke": smoke_timing,
            "recommended_mps_memory_bytes": torch.mps.recommended_max_memory(),
            "frequencies": frequencies,
            "batches": args.batches,
            "repeats": args.repeats,
            "memory_gib": args.memory_gib,
            "library": str(args.library),
            "binary_sha256": {
                str(binary): hashlib.sha256(binary.read_bytes()).hexdigest()
                for binary in (args.library, Path(horn_cli()))
            },
            "hardware": subprocess.check_output(
                ["sysctl", "machdep.cpu.brand_string", "hw.memsize"], text=True
            ).strip(),
            "mode": args.mode,
            "scales": args.scales,
            "acceptance": {"relative_residual": 2e-5, "relative_acoustic_error": 1e-3},
            "thread_environment": {
                k: os.environ.get(k)
                for k in (
                    "RAYON_NUM_THREADS",
                    "VECLIB_MAXIMUM_THREADS",
                    "OMP_NUM_THREADS",
                )
            },
            "timing": "in-process uncached; sweep includes preparation, assembly, copies, solve, field and JSON; excludes meshing, scoring and residual audit (also reported included); repeat 0 is excluded warm-up, not cold process or necessarily first shape use; GPU memory is sampled, RSS is process lifetime peak",
        }
    )
    bridge = Bridge(args.library)
    matches = [d for d in geometry.presets() if d["name"].startswith(args.preset)]
    if len(matches) != 1:
        parser.error("preset prefix must match exactly one design")
    design = matches[0]
    base = geometry.bem_mesh(design, args.tier)
    sizes = [base["sizing"][k] for k in ("throat", "mouth", "baffle", "rear")]
    for scale in args.scales:
        bem = geometry.bem_mesh(design, args.tier, [s * scale for s in sizes])
        n = len(bem["mesh"]["triangles"])
        context = {
            "preset": design["name"],
            "tier": args.tier,
            "scale": scale,
            "unknowns": n,
        }
        if n > args.max_unknowns or not fits_memory(n, 1, args.memory_gib):
            emit(
                {"type": "skip", **context, "reason": "unknown count or memory budget"}
            )
            continue
        problem, angles, area = make_problem(bem)
        if args.mode in ("kernel", "both"):
            kernel_benchmark(
                bridge,
                torch,
                problem,
                frequencies,
                args.batches,
                args.repeats,
                context,
                args.memory_gib,
            )
        if args.mode in ("sweep", "both"):
            sweep_benchmark(
                bridge,
                torch,
                problem,
                frequencies,
                args.batches,
                args.repeats,
                context,
                args.memory_gib,
                angles,
                area,
            )


if __name__ == "__main__":
    main()
