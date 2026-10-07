"""Three-level Rust BEM refinement study; JSON lines on stdout, no result cache.

Example: python scripts/dev/bem_convergence.py --preset 'Round OS' --check
Passing tolerances is evidence only for the sampled meshes, fields and frequencies,
not a validated frequency ceiling. Fixed velocity retains source-area changes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.beat.request import SolveSpec  # noqa: E402
from waveopt_studio.metrics import beamwidth, normalized, spl  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402


def compare(coarse: dict, fine: dict, angles: np.ndarray) -> dict:
    if coarse["freq"] != fine["freq"]:
        raise ValueError("frequency mismatch")
    a = np.concatenate([coarse["h"], coarse["v"]])
    b = np.concatenate([fine["h"], fine["v"]])
    if a.shape != b.shape or a.shape != (2 * len(angles),):
        raise ValueError("unexpected observation layout")
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("nonfinite field pressure")
    za, zb = coarse["z"], fine["z"]
    if not np.isfinite([za, zb]).all() or abs(zb) == 0 or np.linalg.norm(b) == 0:
        raise ValueError("invalid reference impedance or pressure")
    widths = {}
    for plane in ("h", "v"):
        ca = normalized(spl(np.asarray([coarse[plane]])), angles)[0]
        cb = normalized(spl(np.asarray([fine[plane]])), angles)[0]
        widths[plane] = float(abs(beamwidth(ca, angles) - beamwidth(cb, angles)))
    return {
        "frequency_hz": coarse["freq"],
        "complex_pressure_relative_l2": float(
            np.linalg.norm(a - b) / np.linalg.norm(b)
        ),
        "complex_impedance_relative_error": float(abs(za - zb) / abs(zb)),
        "beamwidth_change_deg": widths,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preset", default="Round OS", help="unique preset name prefix"
    )
    parser.add_argument("--design", help="design JSON path (overrides --preset)")
    parser.add_argument("--tier", choices=["quick", "full"], default="full")
    parser.add_argument("--scales", type=float, nargs="+", default=[1.0, 0.8, 0.64])
    parser.add_argument(
        "--frequencies", type=float, nargs="+", default=[2000, 8000, 16000, 20000]
    )
    parser.add_argument("--precision", choices=["f32", "f64"], default="f64")
    parser.add_argument("--max-unknowns", type=int, default=8000)
    parser.add_argument("--pressure-tolerance", type=float, default=0.02)
    parser.add_argument("--impedance-tolerance", type=float, default=0.02)
    parser.add_argument("--beamwidth-tolerance-deg", type=float, default=2.0)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when any refinement step exceeds tolerances",
    )
    args = parser.parse_args()
    scales = np.asarray(args.scales)
    freqs = np.asarray(args.frequencies)
    tolerances = [
        args.pressure_tolerance,
        args.impedance_tolerance,
        args.beamwidth_tolerance_deg,
    ]
    if (
        len(scales) < 3
        or not np.isfinite(scales).all()
        or np.any(scales <= 0)
        or np.any(np.diff(scales) >= 0)
    ):
        parser.error(
            "provide at least three finite, positive, strictly decreasing scales"
        )
    if (
        not np.isfinite(freqs).all()
        or np.any(freqs <= 0)
        or len(set(freqs)) != len(freqs)
    ):
        parser.error("frequencies must be finite, positive and unique")
    if (
        args.max_unknowns < 1
        or not np.isfinite(tolerances).all()
        or min(tolerances) <= 0
    ):
        parser.error("resource limit and tolerances must be positive and finite")
    matches = [d for d in geometry.presets() if d["name"].startswith(args.preset)]
    if args.design:
        matches = [json.loads(Path(args.design).read_text())]
    if len(matches) != 1:
        parser.error("preset prefix must match exactly one design")
    design = matches[0]
    base = geometry.bem_mesh(design, args.tier)
    sizes = [base["sizing"][key] for key in ("throat", "mouth", "baffle", "rear")]
    backend = RustBem(precision=args.precision)
    previous = None
    passed = True
    for scale in scales:
        mesh = geometry.bem_mesh(design, args.tier, [float(scale * s) for s in sizes])
        n = len(mesh["mesh"]["triangles"])
        if n > args.max_unknowns:
            raise RuntimeError(
                f"{n} unknowns exceeds limit {args.max_unknowns}; no convergence conclusion"
            )
        verts = np.asarray(mesh["mesh"]["vertices"])
        tris = verts[np.asarray(mesh["mesh"]["triangles"])]
        areas = (
            np.linalg.norm(
                np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1
            )
            / 2
        )
        factor = {"off": 1, "x": 2, "xy": 4}[mesh["mesh"]["symmetry"]]
        source_area = float(
            areas[np.asarray(mesh["mesh"]["tags"]) == 2].sum() * factor * 1e-6
        )
        results = []
        summary = backend.solve(
            mesh, SolveSpec(frequencies_hz=args.frequencies), results.append
        )
        if len(results) != len(freqs) or sorted(r["freq"] for r in results) != sorted(
            freqs
        ):
            raise ValueError("incomplete or unexpected frequency results")
        results.sort(key=lambda r: r["freq"])
        angles = np.asarray(summary["layout"]["angles_deg"])
        for result in results:
            compare(result, result, angles)  # Validate even the first mesh's output.
        print(
            json.dumps(
                {
                    "type": "mesh",
                    "design": design["name"],
                    "tier": args.tier,
                    "scale": float(scale),
                    "unknowns": n,
                    "precision": args.precision,
                    "source_area_m2": source_area,
                    "elapsed_s": summary["elapsed_s"],
                },
                allow_nan=False,
            ),
            flush=True,
        )
        if previous is not None:
            old_scale, old_n, old_results = previous
            if n <= old_n:
                raise ValueError("refinement did not increase unknown count")
            for coarse, fine in zip(old_results, results):
                delta = compare(coarse, fine, angles)
                ok = (
                    delta["complex_pressure_relative_l2"] <= args.pressure_tolerance
                    and delta["complex_impedance_relative_error"]
                    <= args.impedance_tolerance
                    and max(delta["beamwidth_change_deg"].values())
                    <= args.beamwidth_tolerance_deg
                )
                passed &= ok
                print(
                    json.dumps(
                        {
                            "type": "refinement",
                            "from_scale": old_scale,
                            "to_scale": float(scale),
                            **delta,
                            "within_tolerances": ok,
                        },
                        allow_nan=False,
                    ),
                    flush=True,
                )
        previous = (float(scale), n, results)
    print(
        json.dumps(
            {
                "type": "summary",
                "within_tolerances": passed,
                "note": "Sampled refinement comparison, not proof of full-band convergence.",
            }
        )
    )
    return int(args.check and not passed)


if __name__ == "__main__":
    sys.exit(main())
