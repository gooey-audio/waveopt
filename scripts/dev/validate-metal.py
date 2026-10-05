"""Compare the experimental Metal backend against Rust LU on the same mesh."""

import argparse
import json

import numpy as np
from waveopt_studio import geometry
from waveopt_studio.beat.request import SolveSpec
from waveopt_studio.rust_bem import RustBem
from waveopt_studio.tinygrad_bem import TinygradBem


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default="Tritonia-like")
    parser.add_argument("--tier", choices=["quick", "full"], default="quick")
    parser.add_argument(
        "--frequencies", nargs="+", type=float, default=[400, 1000, 8000, 16000]
    )
    args = parser.parse_args()
    design = next(
        (p for p in geometry.presets() if p["name"].startswith(args.preset)), None
    )
    if design is None:
        parser.error("unknown preset")
    bem = geometry.bem_mesh(design, args.tier)
    spec = SolveSpec(frequencies_hz=args.frequencies)
    reference, metal = [], []
    cpu_summary = RustBem().solve(bem, spec, reference.append)
    gpu_summary = TinygradBem().solve(bem, spec, metal.append)
    print(
        json.dumps(
            {
                "preset": design["name"],
                "tier": args.tier,
                "unknowns": len(bem["mesh"]["triangles"]),
                "rust_elapsed_s": cpu_summary["elapsed_s"],
                "metal_elapsed_s": gpu_summary["elapsed_s"],
                "note": "Metal timing includes JIT, transfers, Rust CPU assembly, host Arnoldi, and field evaluation",
            }
        ),
        flush=True,
    )
    for cpu, gpu in zip(reference, metal, strict=True):
        cp = np.concatenate([cpu["h"], cpu["v"]])
        gp = np.concatenate([gpu["h"], gpu["v"]])
        pressure_error = float(np.linalg.norm(gp - cp) / np.linalg.norm(cp))
        impedance_error = float(abs(gpu["z"] - cpu["z"]) / abs(cpu["z"]))
        print(
            json.dumps(
                {
                    "frequency_hz": gpu["freq"],
                    "pressure_relative_error": pressure_error,
                    "impedance_relative_error": impedance_error,
                    **gpu["iterative"],
                    "rust_timings": cpu["timings"],
                    "metal_timings": gpu["timings"],
                }
            ),
            flush=True,
        )
        if max(pressure_error, impedance_error) > 1e-3:
            raise SystemExit("Acoustic validation failed: relative error exceeds 0.1%")


if __name__ == "__main__":
    main()
