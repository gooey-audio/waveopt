"""Build BEAT compiled-system requests for a radiating waveguide body.

Mesh conventions (from horn-cli `wg bem`): millimetres, triangles wound
counter-clockwise seen from the air (normals out of the solid), tag 2 is
the throat source disk (unit normal velocity), every other tag is rigid.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

import numpy as np

SOURCE_TAG = 2
TAG_NAMES = {1: "horn", 2: "source", 3: "enclosure", 4: "front", 5: "outer"}
RHO = 1.21
C = 343.0
PHASOR = "exp(+i omega t)"


def _pack(array: np.ndarray, dtype: str) -> dict:
    arr = np.ascontiguousarray(array, dtype=np.dtype(dtype))
    return {
        "dtype": dtype,
        "shape": list(arr.shape),
        "data": base64.b64encode(arr.tobytes()).decode("ascii"),
    }


def pack_mesh(vertices, triangles, tags) -> dict:
    """BEAT packed in-memory mesh (schema 1)."""
    v = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    t = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    g = np.asarray(tags, dtype=np.int64).reshape(-1)
    used = sorted(set(int(x) for x in np.unique(g)))
    names = {TAG_NAMES.get(tag, f"tag{tag}"): [tag, 2] for tag in used}
    return {
        "schema_version": 1,
        "points": _pack(v, "<f8"),
        "cells": [{"type": "triangle", "connectivity": _pack(t, "<i8"), "physical_tags": _pack(g, "<i8")}],
        "physical_names": names,
    }


def arc_points(distance_m: float, step_deg: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Horizontal (XZ) and vertical (YZ) observation arcs, -180..180 deg."""
    angles = np.arange(-180.0, 180.0 + 0.5 * step_deg, step_deg)
    rad = np.deg2rad(angles)
    zeros = np.zeros_like(rad)
    horizontal = distance_m * np.column_stack([np.sin(rad), zeros, np.cos(rad)])
    vertical = distance_m * np.column_stack([zeros, np.sin(rad), np.cos(rad)])
    return angles, horizontal, vertical


@dataclass
class SolveSpec:
    frequencies_hz: list[float]
    symmetry: str = "off"
    distance_m: float = 2.0
    step_deg: float = 5.0
    backend: str = "cpu"
    precision: str = "float32"
    quadrature_order: int = 4
    singular_order: int = 4
    scale_to_m: float = 1e-3
    translation_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    extra_points_m: list[list[float]] = field(default_factory=list)
    extra_options: dict = field(default_factory=dict)


def build_request(vertices, triangles, tags, spec: SolveSpec, *, cancel_path: str | None = None) -> tuple[dict, dict]:
    """Return (request, layout) where layout describes the observation points."""
    angles, horizontal, vertical = arc_points(spec.distance_m, spec.step_deg)
    points = np.vstack([horizontal, vertical] + ([np.asarray(spec.extra_points_m, float)] if spec.extra_points_m else []))
    tags_arr = np.asarray(tags)
    if not np.any(tags_arr == SOURCE_TAG):
        raise ValueError("mesh has no source (tag 2) triangles")
    compiled = {
        "id": "system:waveopt",
        "name": "WaveOpt waveguide",
        "contract_version": 1,
        "meshes": [
            {
                "id": "mesh:body",
                "name": "Body",
                "file": "",
                "mesh_data": pack_mesh(vertices, triangles, tags),
                "purpose": "bem_surface",
                "scale_to_m": float(spec.scale_to_m),
                "translation_m": [float(x) for x in spec.translation_m],
            }
        ],
        "regions": [
            {
                "id": "region:air",
                "name": "Air",
                "kind": "unbounded_air",
                "mesh_ids": ["mesh:body"],
                "volume_groups": [],
                "sound_speed_m_per_s": C,
                "density_kg_per_m3": RHO,
                "loss_model": {},
            }
        ],
        "boundaries": [
            {
                "id": "boundary:source",
                "name": "Throat source",
                "kind": "moving",
                "region_id": "region:air",
                "group": {"mesh_id": "mesh:body", "dimension": 2, "tag": SOURCE_TAG, "name": "source"},
                "parameters": {},
            }
        ],
        "interfaces": [],
        "components": [
            {
                "id": "component:source",
                "name": "Throat source",
                "kind": "ideal_velocity_source",
                "boundary_ids": ["boundary:source"],
                "parameters": {},
            }
        ],
        "excitation_ports": [
            {"id": "excitation:source", "name": "Throat", "component_id": "component:source", "kind": "normal_velocity"}
        ],
    }
    options = {
        "precision": spec.precision,
        "bem_backend": spec.backend,
        "symmetry": spec.symmetry,
        "quadrature_order": spec.quadrature_order,
        "singular_order": spec.singular_order,
        "validation_diagnostics": False,
        "cache_frequency_invariant": True,
        "static_condensation": False,
        "phasor_convention": PHASOR,
    }
    options.update(spec.extra_options)
    request = {
        "schema_version": 1,
        "compiled_system": compiled,
        "frequencies_hz": [float(f) for f in spec.frequencies_hz],
        "excitation_port_ids": ["excitation:source"],
        "outputs": [
            {"id": "pressure", "quantity": "exterior_pressure", "target_ids": [], "options": {"points_m": points.tolist()}},
            {"id": "impedance", "quantity": "radiation_impedance", "target_ids": ["component:source"], "options": {}},
        ],
        "solver_options": options,
    }
    if cancel_path:
        request["cancel_path"] = cancel_path
    layout = {
        "angles_deg": angles.tolist(),
        "n_arc": len(angles),
        "n_extra": len(spec.extra_points_m),
        "distance_m": spec.distance_m,
    }
    return request, layout


def decode_array(q: dict) -> np.ndarray:
    """Decode a BEAT result-v2 typed array (base64, little-endian, C order)."""
    v = q["values"] if "values" in q else q
    dtype = np.dtype(v["dtype"]).newbyteorder("<")
    data = base64.b64decode(v["content_base64"])
    shape = v.get("shape")
    arr = np.frombuffer(data, dtype=dtype)
    return arr.reshape(shape) if shape else arr
