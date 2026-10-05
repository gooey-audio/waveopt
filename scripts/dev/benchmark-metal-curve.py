"""Uncached mesh-size sweep: Rust LU, CPU BLAS GMRES, and Tinygrad Metal GMRES."""

import argparse
import json
import os
import statistics
import time

import numpy as np
from waveopt_studio import geometry
from waveopt_studio.beat.request import SolveSpec
from waveopt_studio.jobs import TIERS, progressive_order
from waveopt_studio.rust_bem import RustBem
from waveopt_studio.tinygrad_bem import TinygradBem


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default="Tritonia-like")
    parser.add_argument(
        "--scales",
        nargs="+",
        type=float,
        default=[1.1, 0.78, 0.625, 0.475, 0.47, 0.375],
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--frequencies", nargs="+", type=float)
    args = parser.parse_args()
    if args.repeats < 1 or any(not np.isfinite(s) or s <= 0 for s in args.scales):
        parser.error("repeats and mesh scales must be positive")
    design = next(
        (p for p in geometry.presets() if p["name"].startswith(args.preset)), None
    )
    if design is None:
        parser.error("unknown preset")
    frequencies = args.frequencies or TIERS["full"]["freqs"]
    spec = SolveSpec(
        frequencies_hz=[frequencies[i] for i in progressive_order(len(frequencies))]
    )
    backends = {
        "rust-lu": RustBem(),
        "cpu-gmres": TinygradBem(device="NUMPY"),
        "metal-gmres": TinygradBem(),
    }
    print(
        json.dumps(
            {
                "type": "config",
                "preset": design["name"],
                "frequencies": spec.frequencies_hz,
                "repeats": args.repeats,
                "numpy_version": np.__version__,
                "blas": np.show_config(mode="dicts")["Build Dependencies"]["blas"],
                "thread_environment": {
                    k: os.environ.get(k)
                    for k in [
                        "RAYON_NUM_THREADS",
                        "VECLIB_MAXIMUM_THREADS",
                        "OMP_NUM_THREADS",
                        "OPENBLAS_NUM_THREADS",
                    ]
                },
                "timing": "uncached outer wall time including preparation, subprocess, transport and field; excludes meshing and validation",
                "gmres": "same split-complex float32 matvec, Jacobi, host Arnoldi and true residual check; CPU uses NumPy BLAS",
            }
        ),
        flush=True,
    )
    for scale in args.scales:
        bem = geometry.bem_mesh(design, "quick", [s * scale for s in [5, 11, 24, 45]])
        n = len(bem["mesh"]["triangles"])
        if n > 4096:
            parser.error(
                f"scale {scale} produces {n} unknowns, above the prototype limit"
            )
        measurements = []
        for run in range(args.repeats):
            names = list(backends)
            order = names[run % 3 :] + names[: run % 3]
            results, wall = {}, {}
            for name in order:
                results[name] = []
                t = time.perf_counter()
                backends[name].solve(bem, spec, results[name].append)
                wall[name] = time.perf_counter() - t
            record = {
                "type": "run",
                "scale": scale,
                "unknowns": n,
                "run": run + 1,
                "order": order,
                "wall_s": wall,
                "stages": {},
            }
            for name, values in results.items():
                if len(values) != len(frequencies):
                    raise RuntimeError(f"{name} returned an incomplete sweep")
                errors_p, errors_z = [], []
                for reference, actual in zip(results["rust-lu"], values, strict=True):
                    assert reference["freq"] == actual["freq"]
                    cp = np.concatenate([reference["h"], reference["v"]])
                    gp = np.concatenate([actual["h"], actual["v"]])
                    if (
                        not np.isfinite(cp).all()
                        or not np.isfinite(gp).all()
                        or not np.isfinite(reference["z"])
                        or not np.isfinite(actual["z"])
                        or np.linalg.norm(cp) == 0
                        or abs(reference["z"]) == 0
                    ):
                        raise RuntimeError(
                            f"{name} has invalid acoustic output at N={n}"
                        )
                    errors_p.append(float(np.linalg.norm(gp - cp) / np.linalg.norm(cp)))
                    errors_z.append(
                        float(abs(actual["z"] - reference["z"]) / abs(reference["z"]))
                    )
                stages = {
                    key: sum(r["timings"][key] for r in values)
                    for key in [
                        "assembly_s",
                        "rhs_s",
                        "lu_s",
                        "solve_s",
                        "field_s",
                        "total_s",
                    ]
                }
                stages.update(
                    max_pressure_error=max(errors_p), max_impedance_error=max(errors_z)
                )
                if name != "rust-lu":
                    for key in [
                        "setup_s",
                        "matvec_s",
                        "host_iteration_s",
                        "residual_check_s",
                    ]:
                        stages[key] = sum(r["iterative"][key] for r in values)
                    stages["exchange_and_other_s"] = stages["total_s"] - sum(
                        stages[key]
                        for key in ["assembly_s", "rhs_s", "solve_s", "field_s"]
                    )
                    stages["iterations"] = [
                        r["iterative"]["iterations"] for r in values
                    ]
                    stages["max_residual"] = max(
                        r["iterative"]["relative_residual"] for r in values
                    )
                record["stages"][name] = stages
                if max(errors_p + errors_z) > 1e-3:
                    raise RuntimeError(f"{name} acoustic error exceeds 0.1% at N={n}")
            measurements.append(record)
            print(json.dumps(record), flush=True)
        median = {
            name: statistics.median(r["wall_s"][name] for r in measurements)
            for name in backends
        }
        print(
            json.dumps(
                {
                    "type": "summary",
                    "scale": scale,
                    "unknowns": n,
                    "median_wall_s": median,
                    "metal_over_lu": median["metal-gmres"] / median["rust-lu"],
                    "metal_over_cpu_gmres": median["metal-gmres"] / median["cpu-gmres"],
                    "median_stage_s": {
                        name: {
                            key: statistics.median(
                                r["stages"][name][key] for r in measurements
                            )
                            for key in measurements[0]["stages"][name]
                            if key not in ["iterations"]
                        }
                        for name in backends
                    },
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
