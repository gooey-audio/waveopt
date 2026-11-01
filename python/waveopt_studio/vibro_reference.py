"""Reference (Python) cabinet panel FEM, axial tie braces, and a coupled
rectangular acoustic cavity.

The studio runs the Rust port (`crates/horn-fem`, via `horn-cli box
vibration` or wasm in the browser); this module is kept to check it
(`tests/test_fem_parity.py`). It covers the original feature set: one
isotropic material, one wall thickness, tie braces and one driver.

All phasors are RMS, exp(+jωt). The optional cavity model couples air, wall
displacement, driver electrical/mechanical impedance and port/PR impedance.
Exterior radiation is a one-way BEM postprocess (no exterior fluid loading).
"""

from __future__ import annotations

import copy
import itertools
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.linalg import solve

from . import geometry
from .beat.request import RHO, C, SolveSpec
from .beat.worker import Cancelled
from .plate_fem import Assembly, Panel, shape

VERSION = 1


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Material(Model):
    young_pa: float = Field(default=3e9, ge=1e8, le=3e11)
    poisson: float = Field(default=0.3, ge=0.05, le=0.45)
    density_kg_m3: float = Field(default=750, ge=100, le=20000)
    loss_factor: float = Field(default=0.04, ge=0.001, le=0.5)


class Brace(Model):
    axis: Literal["x", "y", "z"] = "x"
    # Fractions of the two perpendicular interior spans, measured from minima.
    u: float = Field(default=0.5, ge=0.05, le=0.95)
    v: float = Field(default=0.5, ge=0.05, le=0.95)
    width_mm: float = Field(default=25, ge=5, le=100)
    depth_mm: float = Field(default=25, ge=5, le=100)
    joint_stiffness_n_m: float = Field(default=1e8, ge=1e3, le=1e12)


class Settings(Model):
    material: Material = Field(default_factory=Material)
    support: Literal["clamped", "simply_supported", "elastic"] = "clamped"
    edge_rotation_stiffness: float = Field(default=1000, ge=0, le=1e8)
    driver_mass_kg: float = Field(default=1.5, ge=0, le=50)
    braces: list[Brace] = Field(default_factory=list, max_length=12)
    divisions: int = Field(default=10, ge=6, le=18)
    modes: int = Field(default=64, ge=12, le=160)
    pressure: Literal["uniform", "coupled"] = "uniform"
    cavity_order: int = Field(default=3, ge=0, le=4)
    cavity_loss_factor: float = Field(default=0.04, ge=0.005, le=0.5)
    f_min: float = Field(default=20, ge=5, le=2000)
    f_max: float = Field(default=1000, ge=10, le=3000)
    n_freqs: int = Field(default=64, ge=8, le=256)
    radiation: bool = False
    compare_unbraced: bool = True

    @model_validator(mode="after")
    def frequency_order(self):
        if self.f_max <= self.f_min:
            raise ValueError("f_max must exceed f_min")
        return self


def validate(design):
    if not geometry.is_enclosure(design):
        raise ValueError("vibration analysis requires an enclosure design")
    if design.get("cabinet", {}).get("source", "parametric") != "parametric":
        raise ValueError(
            "vibration analysis currently supports rectangular parametric cabinets only"
        )
    if design.get("box", {}).get("type") == "infinite_baffle":
        raise ValueError(
            "vibration analysis requires a closed, vented or passive-radiator cabinet"
        )
    s = Settings.model_validate(design.get("structure") or {})
    c = design.get("cabinet", {})
    dims = np.array([c.get(k, 0) for k in ("width", "height", "depth")], float) * 0.001
    t = float(c.get("wall", 18)) * 0.001
    if (
        not np.all(np.isfinite(dims))
        or not np.isfinite(t)
        or not (0.003 <= t <= 0.1)
        or np.any(dims <= 2 * t + 0.03)
        or np.any(dims > 3)
    ):
        raise ValueError(
            "cabinet needs finite dimensions up to 3000 mm and 3–100 mm walls, with at least 30 mm clear interior spans"
        )
    if t / min(dims - 2 * t) > 0.2:
        raise ValueError(
            "wall thickness exceeds 20% of the panel span; use a solid-element model"
        )
    for key in ("driver_x", "driver_y", "port_x", "port_y"):
        if not np.isfinite(c.get(key, 0)):
            raise ValueError(f"cabinet.{key} must be finite")
    box = design.get("box", {})
    if box.get("type") == "vented" and box.get("port", {}).get("count", 1) != 1:
        raise ValueError("vibration analysis currently supports one port")
    if box.get("type") == "passive_radiator" and box.get("pr", {}).get("count", 1) != 1:
        raise ValueError("vibration analysis currently supports one passive radiator")
    return s


def build(design, s):
    c, box = design["cabinet"], design["box"]
    t = c.get("wall", 18) * 0.001
    w, h, d = np.array([c[k] for k in ("width", "height", "depth")]) * 0.001 - 2 * t
    rad = np.sqrt(design["driver"]["sd"] * 1e-4 / np.pi)
    driver_hole = (
        w / 2 + c.get("driver_x", 0) * 0.001,
        h / 2 + c.get("driver_y", 0) * 0.001,
        rad,
        rad,
        10,
        "round",
    )
    holes = {"front": [driver_hole], "rear": []}
    if box["type"] in ("vented", "passive_radiator"):
        port = box.get("port", {})
        if box["type"] == "passive_radiator":
            rx = ry = np.sqrt(box["pr"]["sp"] * 1e-4 / np.pi)
            kind = "round"
        else:
            sh = port["shape"]
            kind = sh["kind"]
            rx, ry = (
                (sh["diameter"] * 0.0005,) * 2
                if kind == "round"
                else (sh["width"] * 0.0005, sh["height"] * 0.0005)
            )
        holes["rear" if port.get("position") == "rear" else "front"].append(
            (
                w / 2 + c.get("port_x", 0) * 0.001,
                h / 2 + c.get("port_y", 0) * 0.001,
                rx,
                ry,
                20,
                kind,
            )
        )
    for face, face_holes in holes.items():
        for x, y, rx, ry, _, _ in face_holes:
            if not (rx < x < w - rx and ry < y < h - ry):
                raise ValueError(
                    f"radiator must fit inside the supported span of the {face} panel"
                )
        if len(face_holes) == 2:
            a, b = face_holes
            if abs(a[0] - b[0]) < a[2] + b[2] and abs(a[1] - b[1]) < a[3] + b[3]:
                raise ValueError("radiator bounding boxes overlap on the front panel")
    # Coordinates: baffle outer face z=0; inside front z=-t, rear z=-d-t.
    panels = [
        Panel(
            "front",
            [-w / 2, -h / 2, -t],
            [1, 0, 0],
            [0, 1, 0],
            [0, 0, 1],
            w,
            h,
            s.divisions,
            holes["front"],
        ),
        Panel(
            "rear",
            [-w / 2, -h / 2, -d - t],
            [1, 0, 0],
            [0, 1, 0],
            [0, 0, -1],
            w,
            h,
            s.divisions,
            holes["rear"],
        ),
        Panel(
            "left",
            [-w / 2, -h / 2, -d - t],
            [0, 1, 0],
            [0, 0, 1],
            [-1, 0, 0],
            h,
            d,
            s.divisions,
        ),
        Panel(
            "right",
            [w / 2, -h / 2, -d - t],
            [0, 1, 0],
            [0, 0, 1],
            [1, 0, 0],
            h,
            d,
            s.divisions,
        ),
        Panel(
            "bottom",
            [-w / 2, -h / 2, -d - t],
            [1, 0, 0],
            [0, 0, 1],
            [0, -1, 0],
            w,
            d,
            s.divisions,
        ),
        Panel(
            "top",
            [-w / 2, h / 2, -d - t],
            [1, 0, 0],
            [0, 0, 1],
            [0, 1, 0],
            w,
            d,
            s.divisions,
        ),
    ]
    assembly = Assembly(
        panels, s.material, t, s.support, s.edge_rotation_stiffness, s.driver_mass_kg
    )
    pairs = {"x": (2, 3, w), "y": (4, 5, h), "z": (0, 1, d)}
    seen = []
    for brace in s.braces:
        i, j, length = pairs[brace.axis]
        panel = panels[i]
        x, y = brace.u * panel.a, brace.v * panel.b
        # Prevent duplicate/overlapping parallel bars and edge overhangs.
        width, depth = brace.width_mm * 0.001, brace.depth_mm * 0.001
        if min(x, panel.a - x) <= width / 2 or min(y, panel.b - y) <= depth / 2:
            raise ValueError("brace cross-section extends beyond a panel")
        for axis, bx, by, bw, bd in seen:
            if (
                axis == brace.axis
                and abs(x - bx) < (width + bw) / 2
                and abs(y - by) < (depth + bd) / 2
            ):
                raise ValueError("parallel braces overlap")
        seen.append((brace.axis, x, y, width, depth))
        for p in (panels[i], panels[j]):
            for xx in (x - width / 2, x, x + width / 2):
                for yy in (y - depth / 2, y, y + depth / 2):
                    p.weights(xx, yy)
        area = width * depth
        # Two identical adhesive joints in series with the axial bar.
        kbar = s.material.young_pa * area / length
        effective_young = (
            (1 / (1 / kbar + 2 / brace.joint_stiffness_n_m)) * length / area
        )
        assembly.add_brace(
            panels[i],
            panels[j],
            x,
            y,
            area,
            length,
            effective_young,
            s.material.density_kg_m3,
        )
    return assembly, np.array([w, h, d]), holes


def acoustic_basis(points, dims, t, indices):
    xyz = (np.asarray(points) + [dims[0] / 2, dims[1] / 2, dims[2] + t]) / dims
    return np.prod(
        np.cos(np.pi * xyz[:, None, :] * indices[None, :, :])
        * np.where(indices[None, :, :] == 0, 1, np.sqrt(2)),
        axis=2,
    )


def cavity(assembly, dims, holes, order):
    indices = np.array(list(itertools.product(range(order + 1), repeat=3)))
    omega = C * np.pi * np.linalg.norm(indices / dims, axis=1)
    perm = np.argsort(omega, kind="stable")
    indices, omega = indices[perm], omega[perm]
    # Integrate pressure shape functions against panel FE basis with 2x2 Gauss.
    coupling = np.zeros((len(indices), assembly.ndof))
    sources = np.zeros((len(indices), 3))
    sources[0, 2] = 1  # leakage is the spatially uniform lumped branch
    for panel in assembly.panels:
        for quad, active in zip(panel.quads, panel.active):
            if not active:
                continue
            for x in (-1 / np.sqrt(3), 1 / np.sqrt(3)):
                for y in (-1 / np.sqrt(3), 1 / np.sqrt(3)):
                    n = shape(x, y, panel.a / panel.n, panel.b / panel.n)[0]
                    psi = acoustic_basis(
                        [n @ panel.xyz[quad]], dims, assembly.thickness, indices
                    )[0]
                    coupling[:, panel.offset + 3 * quad] += (
                        np.outer(psi, n) * panel.a * panel.b / (4 * panel.n**2)
                    )
        # Average cavity modes over the actual circular/rectangular apertures.
        for cx, cy, rx, ry, tag, kind in holes.get(panel.name, []):
            if kind == "round":
                radius = np.sqrt((np.arange(8) + 0.5) / 8)
                angle = 2 * np.pi * (np.arange(24) + 0.5) / 24
                xy = np.array(
                    [
                        [cx + rx * r * np.cos(a), cy + ry * r * np.sin(a)]
                        for r in radius
                        for a in angle
                    ]
                )
            else:
                xy = np.array(
                    [
                        [cx + rx * x, cy + ry * y]
                        for x in np.linspace(-0.9, 0.9, 10)
                        for y in np.linspace(-0.9, 0.9, 10)
                    ]
                )
            points = panel.origin + xy[:, :1] * panel.u + xy[:, 1:] * panel.v
            sources[:, 0 if tag == 10 else 1] = acoustic_basis(
                points, dims, assembly.thickness, indices
            ).mean(axis=0)
    return omega, coupling, sources


def coupled_response(
    w,
    structural_diagonal,
    b,
    mount,
    acoustic_omega,
    sources,
    coefficients,
    loss,
    volume,
):
    """Solve wall modes and cavity coefficients simultaneously; Q includes cone/port/leak.

    p = T (A Q + jω B q), Q = Qfree + Y Aᵀ p,
    Ds q = Bᵀ p + mount (F0 + R Qdriver).
    Uniform-mode T is -Zbox, matching the existing lumped circuit exactly.
    """
    zc, admittance, free_flow, f0, reaction = coefficients
    denom = acoustic_omega**2 - w * w + 1j * loss * w * acoustic_omega
    transfer = -1j * w * RHO * C * C / (volume * denom)
    transfer[0] = -zc
    y = np.diag(admittance)
    q0 = np.array([free_flow, 0, 0])
    drive_pressure_force = np.outer(mount, reaction * admittance[0] * sources[:, 0])
    lhs = np.block(
        [
            [np.diag(structural_diagonal), -b.T - drive_pressure_force],
            [
                -transfer[:, None] * 1j * w * b,
                np.eye(len(transfer)) - transfer[:, None] * (sources @ y @ sources.T),
            ],
        ]
    )
    rhs = np.r_[mount * (f0 + reaction * free_flow), transfer * (sources @ q0)]
    result = solve(lhs, rhs, check_finite=False)
    q, p = result[: len(mount)], result[len(mount) :]
    flow = q0 + admittance * (sources.T @ p)
    return q, p, flow


def circuit_coefficients(lem, index, voltage):
    f = lem["freqs"][index]
    w = 2 * np.pi * f
    jw = 1j * w
    driver, coupling = lem["driver_si"], lem["coupling"]
    bx = coupling["box_model"]
    ze = complex(*coupling["ze"][index])
    suspension = driver["rms"] + 1 / (jw * driver["cms"])
    zm = suspension + jw * coupling["moving_mass_kg"] + driver["bl"] ** 2 / ze
    free_flow = driver["sd"] * driver["bl"] * voltage / (ze * zm)
    yp = 0j
    if bx["port"] is not None:
        port = bx["port"]
        zp = port["rap"] + jw * port["map"]
        if port["cap"] is not None:
            zp += 1 / (jw * port["cap"])
        yp = 1 / zp
    y = np.array(
        [driver["sd"] ** 2 / zm, yp, 0 if bx["ral"] is None else 1 / bx["ral"]], complex
    )
    return (
        bx["rab"] + 1 / (jw * bx["cab"]),
        y,
        free_flow,
        -driver["bl"] * voltage / ze,
        (driver["bl"] ** 2 / ze + suspension) / driver["sd"],
    )


def cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled("cancelled")


def solve_variant(design, settings, lem, progress, cancel):
    assembly, dims, holes = build(design, settings)
    cancelled(cancel)
    frequencies, modes = assembly.modes(settings.modes)
    cancelled(cancel)
    ac_omega, coupling, sources = cavity(
        assembly,
        dims,
        holes,
        settings.cavity_order if settings.pressure == "coupled" else 0,
    )
    b = coupling @ modes
    mount = assembly.mount @ modes
    eigenvalues = (2 * np.pi * frequencies) ** 2
    pressures, flows, velocities, rms, maximum, accelerations = [], [], [], [], [], []
    for i, freq in enumerate(lem["freqs"]):
        cancelled(cancel)
        w = 2 * np.pi * freq
        diag = eigenvalues * (1 + 1j * settings.material.loss_factor) - w * w
        coefficients = circuit_coefficients(lem, i, design["sim"]["voltage"])
        if settings.pressure == "coupled":
            q, p, flow = coupled_response(
                w,
                diag,
                b,
                mount,
                ac_omega,
                sources,
                coefficients,
                settings.cavity_loss_factor,
                lem["coupling"]["box_model"]["vb_eff"],
            )
        else:
            pb = complex(*lem["box_pressure_pa"][i])
            ud = complex(*lem["ud"][i])
            force = coefficients[3] + coefficients[4] * ud
            q = (b[0] * pb + mount * force) / diag
            p = np.array([pb])
            flow = np.array([ud, complex(*lem["up"][i]), 0j])
        displacement = (modes @ q)[::3]
        velocity = 1j * w * displacement
        velocities.append(velocity)
        pressures.append(p)
        flows.append(flow)
        rms.append(
            float(
                np.sqrt(
                    np.sum(assembly.area * np.abs(velocity) ** 2) / sum(assembly.area)
                )
                * 1000
            )
        )
        maximum.append(float(np.max(np.abs(displacement)) * np.sqrt(2) * 1000))
        accelerations.append(float(np.max(np.abs(velocity)) * w * np.sqrt(2)))
        progress(i + 1, len(lem["freqs"]))
    notes = [
        "Panel-bending FEM with supported edges; excludes whole-cabinet rocking, in-plane motion and flexible corner translation.",
        "Isotropic material; plywood grain/lamination and measured joint/damping properties need a more detailed model.",
        "Openings use a stepped mesh. Braces are axial bars with compliant end joints; brace bending, port ducts and internal partitions are not meshed.",
        "Driver opening uses the effective piston area, which may differ from the actual baffle cutout. Mass and load are distributed over its perimeter.",
        "Driver basket loading includes motor and suspension reactions; driver motion is relative to a fixed basket approximation.",
        "Net box volume is used as entered; subtract brace/driver/port displacement yourself. Comparing braces holds net volume fixed.",
    ]
    if settings.pressure == "uniform":
        notes.append(
            f"Uniform pressure is a low-frequency approximation; the first rectangular cavity mode is {C / (2 * max(dims)):.0f} Hz. Wall motion does not reload the circuit in this mode."
        )
    else:
        notes.append(
            "Coupled rectangular cavity modes reload the driver and port and include wall feedback. Filling uses effective volume; brace scattering and distributed absorption are omitted."
        )
    if frequencies[-1] < 1.5 * settings.f_max:
        notes.append(
            f"Highest retained structural mode is {frequencies[-1]:.0f} Hz; increase mode count and compare convergence for this sweep."
        )
    if design["cabinet"].get("edge_radius", 0):
        notes.append(
            "Rounded cabinet edges are approximated as square edges in this analysis."
        )
    geom_volume = float(np.prod(dims)) * 1000
    if abs(geom_volume - design["box"]["vb"]) / geom_volume > 0.1:
        notes.append(
            f"Geometric air volume is {geom_volume:.2f} L, versus {design['box']['vb']:.2f} L entered. Cavity wavelengths use geometry; compliance uses entered effective volume."
        )
    visual_modes = modes[::3, :12]
    visual_modes = visual_modes / np.maximum(
        np.max(np.abs(visual_modes), axis=0), 1e-30
    )
    panel_views = []
    for panel in assembly.panels:
        start = panel.offset // 3
        panel_views.append(
            {
                "name": panel.name,
                "width_mm": panel.a * 1000,
                "height_mm": panel.b * 1000,
                "divisions": panel.n,
                "tags": panel.tags.tolist(),
                "mode_shapes": visual_modes[start : start + len(panel.xy)].T.tolist(),
            }
        )
    result = {
        "frequencies_hz": lem["freqs"],
        "mode_frequencies_hz": frequencies.tolist(),
        "panel_velocity_rms_mm_s": rms,
        "peak_displacement_mm": maximum,
        "peak_acceleration_m_s2": accelerations,
        "box_pressure_pa": np.abs(np.asarray(pressures)[:, 0]).tolist(),
        "brace_mass_kg": assembly.brace_mass,
        "brace_volume_l": assembly.brace_volume * 1000,
        "geometric_volume_l": geom_volume,
        "panels": panel_views,
        "warnings": notes,
        "structural_dofs": len(assembly.free),
        "cavity_modes": len(ac_omega),
        "cone_volume_velocity": np.stack(
            [np.asarray(flows)[:, 0].real, np.asarray(flows)[:, 0].imag], axis=-1
        ).tolist(),
    }
    return result, assembly, np.asarray(velocities)


def radiation_mesh(assembly, dims_outer):
    """Closed exterior mesh with matching panel interpolation; normals into air."""
    # Weld shared edge vertices so horn-bem sees a watertight body.
    vertices, triangles, tags, rows, lookup = [], [], [], [], {}
    inner = np.asarray(dims_outer) - 2 * assembly.thickness
    for panel in assembly.panels:
        xyz = panel.xyz.copy()
        xyz[:, 2] += dims_outer[2] / 2
        xyz *= np.asarray(dims_outer) / inner
        xyz[:, 2] -= dims_outer[2] / 2
        ids = []
        for point in xyz:
            key = tuple(np.round(point, 10))
            if key not in lookup:
                lookup[key] = len(vertices)
                vertices.append(point.tolist())
            ids.append(lookup[key])
        for quad, tag in zip(panel.quads, panel.tags):
            for local in ((0, 1, 2), (0, 2, 3)):
                nodes = quad[list(local)]
                tri = [ids[i] for i in nodes]
                p0, p1, p2 = np.asarray(vertices)[tri]
                if np.dot(np.cross(p1 - p0, p2 - p0), panel.normal) < 0:
                    tri = tri[::-1]
                triangles.append(tri)
                tags.append(int(tag))
                row = np.zeros(assembly.ndof // 3)
                if tag == 3:
                    row[panel.offset // 3 + nodes] = 1 / 3
                rows.append(row)
    return {
        "vertices": (np.array(vertices) * 1000).tolist(),
        "triangles": triangles,
        "tags": tags,
        "symmetry": "off",
    }, np.asarray(rows)


def run(design, emit, cancel=None, radiation_backend=None):
    s = validate(design)
    d = copy.deepcopy(design)
    d.setdefault("sim", {}).update(f_lo=s.f_min, f_hi=s.f_max, n=s.n_freqs)
    emit("status", message="Solving driver circuit…")
    lem = geometry.lem_solve(d)
    if not lem.get("coupling"):
        raise ValueError("rebuild horn-cli to enable structural circuit coupling")
    # Preserve Rust defaults in partial input designs.
    d["sim"].setdefault("voltage", 2.83)
    d["sim"].setdefault("distance", 1.0)
    variants = [("braced", s)]
    if s.braces and s.compare_unbraced:
        variants.append(("unbraced", s.model_copy(update={"braces": []})))
    output = {
        "kind": "vibroacoustic",
        "design": d,
        "settings": s.model_dump(),
        "variants": {},
        "version": VERSION,
    }
    for label, settings in variants:
        cancelled(cancel)
        emit("status", message=f"Assembling {label} panel modes…")
        result, assembly, velocities = solve_variant(
            d,
            settings,
            lem,
            lambda i, n, label=label: emit(
                "freq", stage=label, done=i, total=n, freq=lem["freqs"][i - 1]
            ),
            cancel,
        )
        if s.radiation:
            if radiation_backend is None:
                raise ValueError("wall radiation requires the local horn-bem backend")
            emit("status", message=f"Calculating {label} wall radiation…")
            dims = (
                np.array([d["cabinet"][k] for k in ("width", "height", "depth")])
                * 0.001
            )
            mesh, mapping = radiation_mesh(assembly, dims)
            bem = {"mesh": mesh, "depth": 0}
            spec = SolveSpec(
                frequencies_hz=lem["freqs"],
                distance_m=d["sim"]["distance"],
                step_deg=30,
                velocities={},
                element_velocities_by_frequency=velocities @ mapping.T,
            )
            pressures = []

            def receive(r, pressures=pressures, label=label):
                cancelled(cancel)
                pressures.append(float(abs(r["h"][6])))  # zero degrees for a 30° arc
                emit(
                    "freq",
                    stage=f"{label} radiation",
                    done=len(pressures),
                    total=len(lem["freqs"]),
                    freq=r["freq"],
                )

            radiation_backend.solve(bem, spec, receive, cancel)
            if len(pressures) != len(lem["freqs"]):
                raise ValueError("BEM returned an incomplete radiation sweep")
            result["wall_spl_db"] = (
                20 * np.log10(np.maximum(pressures, 1e-20) / 2e-5)
            ).tolist()
            result["warnings"].append(
                "Wall-only exterior SPL in free space; exterior fluid loading is not fed back into structural response. Radiation mesh needs a separate convergence check."
            )
        output["variants"][label] = result
    cancelled(cancel)
    return output
