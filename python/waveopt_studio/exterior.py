"""Full-body, prescribed-velocity transfer columns for pre-tagged exteriors."""

from __future__ import annotations

import argparse
import json
import threading
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .beat.request import PHASOR, RHO, C, SolveSpec, arc_points
from .case import load_case
from .config import RUNS_DIR, horn_bem
from .labelled_exterior import labelled_exterior
from .rust_bem import RustBem

CACHE = RUNS_DIR / "cache" / "exterior"
LOCK = threading.Lock()
GRID = [2.0, 1.1, 2.5]


def encode(z):
    a = np.asarray(z)
    return np.stack([a.real, a.imag], axis=-1).tolist()


def decode(pairs):
    a = np.asarray(pairs)
    return a[..., 0] + 1j * a[..., 1]


def observers(origin_mm, frame=None):
    angles, h, v = arc_points(1.0, 1.0)
    arcs = np.stack([h, v])
    if frame is not None:
        arcs = arcs @ np.asarray(frame)
    points = np.array([arcs * r for r in GRID]) + np.asarray(origin_mm) * 0.001
    return angles, points


def settings(body, origin_mm=None):
    if origin_mm is None:
        origin_mm = body.get("case", {}).get("observation", {}).get("origin_mm", (0, 0, 0))
    exe = horn_bem()
    if not exe:
        raise RuntimeError("Build horn-bem with cargo build --release --locked -p horn-bem")
    if np.shape(origin_mm) != (3,) or not np.isfinite(origin_mm).all():
        raise ValueError("Expected a finite observation origin in mm")
    angles, _ = observers(origin_mm)
    config = {
        "schema": 1,
        "mesh_sha256": sha256(json.dumps(body["mesh"]).encode()).hexdigest(),
        "sources": body["sources"],
        "backend": "horn-bem",
        "binary_sha256": sha256(Path(exe).read_bytes()).hexdigest(),
        "precision": "F64",
        "symmetry": "off",
        "rho": RHO,
        "c": C,
        "phasor": PHASOR,
        "origin_mm": [x or 0 for x in origin_mm],
        "distances_m": GRID,
        "planes": ["XZ", "YZ"],
        "angles_deg": angles.tolist(),
    }
    config.update(case=body["case"], frame=body["frame"], msh_sha256=body["sha256"])
    return config


def _solve(body, config, freq, verify):
    if body["mesh"]["symmetry"] != "off" or config["backend"] != "horn-bem":
        raise ValueError("Only full-body native horn-bem is supported")
    if not np.isfinite(freq) or freq <= 0:
        raise ValueError("Expected a positive frequency")
    sources = body["sources"]
    groups = [s["tags"] for s in sources]
    tags = [t for group in groups for t in group]
    # Contiguous blocks in excitation order keep the original Gmsh tags in
    # the solver. Sum both driven and receiving patch forces for grouped Za.
    starts = np.cumsum([0] + [len(g) for g in groups[:-1]])
    area = np.array([s["area_m2"] for s in sources])
    _, points = observers(config["origin_mm"], config.get("frame"))
    spec = SolveSpec([freq], velocities={}, step_deg=180, extra_points_m=points.reshape(-1, 3).tolist())
    solver = RustBem(precision="F64")
    rows = []
    solver.solve(body, spec, rows.append, basis_tags=tags)
    if [r["drive_tag"] for r in rows] != tags or any(r["freq"] != freq or not set(tags) <= r["force_by_tag"].keys() for r in rows):
        raise RuntimeError("Incomplete native pressure or force columns")
    pressure = np.array([r["extra"] for r in rows]).reshape(len(tags), *points.shape[:-1])
    force = np.array([[r["force_by_tag"][t] for r in rows] for t in tags])
    if len(tags) != len(groups):
        pressure = np.add.reduceat(pressure, starts, axis=0)
        force = np.add.reduceat(np.add.reduceat(force, starts, axis=1), starts, axis=0)
    za = force / np.outer(area, area)
    scale = np.maximum(abs(za), abs(za.T))
    relative = abs(za - za.T) / np.maximum(scale, max(1e-30, scale.max() * 1e-12))
    row = {
        "hz": freq,
        "pressure_pa_per_m_s": encode(pressure),
        "force_n_per_m_s": encode(force),
        "za_pa_s_m3": encode(za),
        "reciprocity_relative": relative.tolist(),
        "elements_per_wavelength": C * 1000 / freq / max(body["max_edges_mm"].values()),
    }
    if verify:
        weights = np.array([(1 + 0.1j * (i + 1)) * (-0.7j) ** (i % 5) for i in range(len(sources))])
        spec.velocities = {t: weight for group, weight in zip(groups, weights) for t in group}
        direct = []
        solver.solve(body, spec, direct.append)
        actual = direct[0]["extra"]
        predicted = weights @ pressure.reshape(len(groups), -1)
        error = float(abs(predicted - actual).max() / max(abs(actual).max(), 1e-30))
        direct_force = np.array([sum(direct[0]["force_by_tag"][t] for t in group) for group in groups])
        force_error = float(abs(force @ weights - direct_force).max() / max(abs(direct_force).max(), 1e-30))
        if not (error < 1e-5 and force_error < 1e-5):
            raise RuntimeError(f"Direct mix check failed: pressure {error}, force {force_error}")
        row.update(direct_error=error, direct_force_error=force_error, direct_velocity_m_s=encode(weights))
    return row


def basis(body, frequencies, origin_mm=None, *, verify=False, matrix_mb=1024):
    if not np.isfinite(matrix_mb) or matrix_mb < 0:
        raise ValueError("Expected a finite matrix budget in MB")
    config = settings(body, origin_mm)
    if body["matrix_bytes"] > matrix_mb * 1e6:
        raise ValueError(f"One dense matrix exceeds {matrix_mb} MB before LU. Use a coarser mesh or a larger CLI budget.")
    rows = []
    CACHE.mkdir(parents=True, exist_ok=True)
    with LOCK:
        for f in frequencies:
            freq = float(f)
            key = sha256(json.dumps([config, freq], sort_keys=True, allow_nan=False).encode()).hexdigest()
            path = CACHE / f"{key}.json"
            row = json.loads(path.read_text()) if path.exists() else None
            if row is None or (verify and "direct_force_error" not in row):
                row = _solve(body, config, freq, verify)
                data = json.dumps(row, allow_nan=False)
                with NamedTemporaryFile("w", dir=CACHE, delete=False) as tmp:
                    tmp.write(data)
                Path(tmp.name).replace(path)
            rows.append(row)
    return {
        "settings": config,
        "rows": rows,
        "limits": {k: body[k] for k in ("unknowns", "max_edges_mm", "matrix_bytes", "cabinet_depth_mm")},
    }


class Drive(BaseModel):
    """Uniform prescribed outward velocity, using the same keys as Studio."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    input: tuple[float, float] = (1, 0)
    gain: float = Field(default=0, ge=-300, le=120)
    phaseDeg: float = 0
    delayMs: float = 0
    inverted: bool = False
    muted: bool = False
    filter: dict[float, tuple[float, float]] = Field(default_factory=dict)

    def velocity(self, hz: float) -> complex:
        if self.muted:
            return 0j
        phase = np.deg2rad(self.phaseDeg) - 2 * np.pi * hz * self.delayMs / 1000
        gain = 10 ** (self.gain / 20) * (-1 if self.inverted else 1)
        return complex(*self.input) * complex(*self.filter.get(hz, (1, 0))) * gain * np.exp(1j * phase)


def drive_program(ids, drives):
    if drives is None:
        drives = {name: {} for name in ids}
    if not isinstance(drives, dict) or drives.keys() - set(ids):
        raise ValueError(f"Expected drive map keyed by excitation IDs {ids}")
    return [Drive.model_validate(drives.get(name, {"muted": True})) for name in ids]


class Mixer:
    """Decode once per geometry, then evaluate any number of drive candidates."""

    def __init__(self, fields):
        self.ids = [s["id"] for s in fields["settings"]["sources"]]
        self.rows = [(r["hz"], decode(r["pressure_pa_per_m_s"]), decode(r["force_n_per_m_s"])) for r in fields["rows"]]

    def combine(self, drives=None):
        """Yield frequency, complex drive vector, pressure grid and patch forces."""
        program = drive_program(self.ids, drives)
        for hz, columns, force in self.rows:
            w = np.asarray([d.velocity(hz) for d in program])
            yield hz, w, np.einsum("i,i...->...", w, columns), force @ w


def metrics(pressure, distance_index=0):
    """2 m by default. Absolute centre and listening-window extrema, in dB."""
    levels = 20 * np.log10(np.maximum(np.abs(pressure[distance_index]), 1e-12))
    centre = float(levels[0, 180])
    out = {"centre_db_re_pa": centre}
    for name, plane, width in zip(("horizontal", "vertical"), levels, (45, 30)):
        window = plane[180 - width : 181 + width]
        out[name] = {
            "peak_db": float(window.max() - centre),
            "dip_db": float(window.min() - centre),
            "dip_deg": int(window.argmin()) - width,
            "span_db": float(np.ptp(window)),
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="a .waveopt file next to its .msh, or an exported fields.json")
    parser.add_argument("--hz", nargs="+", type=float)
    parser.add_argument("--drives", type=Path, help="Studio drive JSON, default all +1 m/s")
    parser.add_argument("--matrix-mb", type=float, default=1024)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    drives = json.loads(args.drives.read_text()) if args.drives else None
    if args.case.suffix == ".json":
        if args.verify or args.hz:
            parser.error("An offline remix uses the stored frequencies. Use a .waveopt case for --verify or --hz")
        fields = json.loads(args.case.read_text())
        if drives is None:
            drives = fields.get("drives")
    else:
        if not args.hz:
            parser.error("--hz is required for a .waveopt case")
        body = labelled_exterior(load_case(args.case))
        drive_program([s["id"] for s in body["sources"]], drives)
        fields = basis(body, args.hz, verify=args.verify, matrix_mb=args.matrix_mb)
    fields["drives"] = drives
    fields["mix"] = []
    for hz, weights, pressure, force in Mixer(fields).combine(drives):
        stats = metrics(pressure)
        fields["mix"].append(
            {"hz": hz, "velocity_m_s": encode(weights), "pressure_pa": encode(pressure), "force_n": encode(force), "metrics_2m": stats}
        )
        print(json.dumps({"hz": hz, **stats}, allow_nan=False))
    args.out.write_text(json.dumps(fields, allow_nan=False))


if __name__ == "__main__":
    main()
