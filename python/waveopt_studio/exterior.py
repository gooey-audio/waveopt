"""Full-body, prescribed-velocity transfer columns for pre-tagged exteriors."""

from __future__ import annotations

import argparse
import json
import threading
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .beat.request import PHASOR, RHO, C, SolveSpec, arc_points
from .config import RUNS_DIR, horn_bem
from .rust_bem import RustBem
from .tagged import exterior

CACHE = RUNS_DIR / "cache" / "exterior"
LOCK = threading.Lock()
GRID = [2.0, 1.1, 2.5]
CUSTOM = {"woofer": 0.1, "port_left": 0.4j, "port_right": -0.2, "hf_left": 1, "hf_right": 0.6 - 0.3j}


def encode(z):
    a = np.asarray(z)
    return np.stack([a.real, a.imag], axis=-1).tolist()


def decode(pairs):
    a = np.asarray(pairs)
    return a[..., 0] + 1j * a[..., 1]


def observers(origin_mm):
    angles, h, v = arc_points(1.0, 1.0)
    points = np.array([np.stack([h, v]) * r for r in GRID]) + np.asarray(origin_mm) * 0.001
    return angles, points


def settings(body, origin_mm=(0, 0, 0)):
    exe = horn_bem()
    if not exe:
        raise RuntimeError("Build horn-bem with cargo build --release --locked -p horn-bem")
    if np.shape(origin_mm) != (3,) or not np.isfinite(origin_mm).all():
        raise ValueError("Expected a finite observation origin in mm")
    angles, _ = observers(origin_mm)
    return dict(
        schema=1,
        stl_sha256=body["sha256"],
        mesh_sha256=sha256(json.dumps(body["mesh"]).encode()).hexdigest(),
        sources=body["sources"],
        edge_mm=body["edge_mm"] or 0,
        backend="horn-bem",
        binary_sha256=sha256(Path(exe).read_bytes()).hexdigest(),
        precision="F64",
        symmetry="off",
        rho=RHO,
        c=C,
        phasor=PHASOR,
        origin_mm=[x or 0 for x in origin_mm],
        distances_m=GRID,
        planes=["XZ", "YZ"],
        angles_deg=angles.tolist(),
    )


def _solve(body, config, freq, verify):
    if body["mesh"]["symmetry"] != "off" or config["backend"] != "horn-bem":
        raise ValueError("Only full-body native horn-bem is supported")
    if not np.isfinite(freq) or freq <= 0:
        raise ValueError("Expected a positive frequency")
    sources = body["sources"]
    tags = [s["tag"] for s in sources]
    area = np.array([s["area_m2"] for s in sources])
    _, points = observers(config["origin_mm"])
    spec = SolveSpec([freq], velocities={}, step_deg=180, extra_points_m=points.reshape(-1, 3).tolist())
    solver = RustBem(precision="F64")
    rows = []
    solver.solve(body, spec, rows.append, basis_tags=tags)
    if [r["drive_tag"] for r in rows] != tags or any(
        r["freq"] != freq or not set(tags) <= r["force_by_tag"].keys() for r in rows
    ):
        raise RuntimeError("Incomplete native pressure or force columns")
    pressure = np.array([r["extra"] for r in rows]).reshape(len(tags), *points.shape[:-1])
    force = np.array([[r["force_by_tag"][t] for r in rows] for t in tags])
    za = force / np.outer(area, area)
    scale = np.maximum(abs(za), abs(za.T))
    relative = abs(za - za.T) / np.maximum(scale, max(1e-30, scale.max() * 1e-12))
    row = dict(
        hz=freq,
        pressure_pa_per_m_s=encode(pressure),
        force_n_per_m_s=encode(force),
        za_pa_s_m3=encode(za),
        reciprocity_relative=relative.tolist(),
        elements_per_wavelength=C * 1000 / freq / max(body["max_edges_mm"].values()),
    )
    if verify:
        weights = np.array([CUSTOM.get(s["id"], 0.2 + 0.3j) for s in sources])
        spec.velocities = dict(zip(tags, weights))
        direct = []
        solver.solve(body, spec, direct.append)
        actual = direct[0]["extra"]
        predicted = weights @ pressure.reshape(len(tags), -1)
        error = float(abs(predicted - actual).max() / max(abs(actual).max(), 1e-30))
        if not error < 1e-5:
            raise RuntimeError(f"Direct mix check failed: {error}")
        row.update(direct_error=error, direct_velocity_m_s=encode(weights))
    return row


def basis(body, frequencies, origin_mm=(0, 0, 0), *, verify=False, matrix_mb=512):
    config = settings(body, origin_mm)
    if body["matrix_bytes"] > matrix_mb * 1e6:
        raise ValueError(
            f"One dense matrix exceeds {matrix_mb} MB before LU. Use the smoke mesh or a larger CLI budget."
        )
    rows = []
    CACHE.mkdir(parents=True, exist_ok=True)
    with LOCK:
        for f in frequencies:
            freq = float(f)
            key = sha256(json.dumps([config, freq], sort_keys=True, allow_nan=False).encode()).hexdigest()
            path = CACHE / f"{key}.json"
            row = json.loads(path.read_text()) if path.exists() else None
            if row is None or (verify and "direct_error" not in row):
                row = _solve(body, config, freq, verify)
                data = json.dumps(row, allow_nan=False)
                with NamedTemporaryFile("w", dir=CACHE, delete=False) as tmp:
                    tmp.write(data)
                Path(tmp.name).replace(path)
            rows.append(row)
    return dict(
        settings=config,
        rows=rows,
        limits={k: body[k] for k in ("unknowns", "max_edges_mm", "matrix_bytes", "cabinet_depth_mm")},
    )


def mixes(sources, row):
    """Reference coherent programs, with no gain compensation."""
    fields = decode(row["pressure_pa_per_m_s"])
    h = {s["id"]: p for s, p in zip(sources, fields, strict=True)}
    out = {}
    if {"hf_left", "hf_right"} <= h.keys():
        lft, right = h["hf_left"], h["hf_right"]
        out.update(hf_sum=lft + right, hf_difference=lft - right)
    if CUSTOM.keys() <= h.keys():
        out["custom"] = sum(h[k] * w for k, w in CUSTOM.items())
    return {k: encode(v) for k, v in out.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stl", type=Path)
    parser.add_argument("--map", type=Path)
    parser.add_argument("--hz", nargs="+", type=float, default=[500, 2600])
    parser.add_argument("--origin-mm", nargs=3, type=float, default=[0, 0, 0])
    parser.add_argument("--edge-mm", type=float, default=0)
    parser.add_argument("--matrix-mb", type=int, default=512)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    meta = json.loads((args.map or args.stl.with_suffix(".sources.json")).read_text())
    body = exterior(args.stl.read_bytes(), meta, args.edge_mm)
    print(body["unknowns"], "unknowns,", body["matrix_bytes"] / 1e6, "MB per dense matrix")
    result = basis(body, args.hz, args.origin_mm, verify=args.verify, matrix_mb=args.matrix_mb)
    result["custom_velocity_m_s"] = {k: encode(z) for k, z in CUSTOM.items()}
    for row in result["rows"]:
        row["mixes_pa"] = mixes(body["sources"], row)
        print(
            row["hz"],
            "Hz, unresolved,",
            round(row["elements_per_wavelength"], 2),
            "elements/wavelength, worst mutual residual",
            np.max(row["reciprocity_relative"]),
            "direct error",
            row.get("direct_error", "unchecked"),
        )
    args.out.write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
