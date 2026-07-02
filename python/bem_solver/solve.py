#!/usr/bin/env python3
"""
BEM++ Acoustic Solver for Horn/Waveguide Simulation.

This script receives a mesh (STL/OBJ) and simulation parameters via stdin JSON,
solves the Helmholtz equation for acoustic radiation, and returns polar response
data via stdout JSON.

The solver supports multiple backends:
  - bempp-cl: Full boundary element method (recommended, GPU-accelerated)
  - scipy: Analytical piston-in-baffle approximation (fallback)

Usage:
  python3 solve.py < input.json > output.json
  python3 solve.py --version
"""

import sys
import json
import math
import os

VERSION = "0.1.0"

# --- Configuration ---

# Try to import optional backends
HAS_BEMPP = False
HAS_NUMPY = False
HAS_TRIMESH = False
HAS_MESHIO = False

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    pass

try:
    import trimesh
    HAS_TRIMESH = True
except ImportError:
    pass

try:
    import meshio as mio
    HAS_MESHIO = True
except ImportError:
    pass

# bempp-cl is the modern maintained version
# https://bempp.com
try:
    import bempp.api  # noqa: F401
    HAS_BEMPP = True
except ImportError:
    pass

# --- Wave Physics ---

def wavelength(frequency, speed_of_sound=343.0):
    """Wavelength in meters."""
    return speed_of_sound / frequency


def wavenumber(frequency, speed_of_sound=343.0):
    """Wave number k = 2π/λ."""
    return 2.0 * math.pi * frequency / speed_of_sound


def mesh_size_requirement(max_frequency, speed_of_sound=343.0, elements_per_wavelength=6):
    """Recommended maximum element size for a given frequency."""
    min_wavelength = speed_of_sound / max_frequency
    return min_wavelength / elements_per_wavelength


# --- Mesh Loading ---

def load_mesh(mesh_path):
    """Load a mesh from STL or OBJ file.

    Returns (vertices, faces) where:
      - vertices: (N, 3) array of float
      - faces: (M, 3) array of int indices
    """
    ext = os.path.splitext(mesh_path)[1].lower()

    if not os.path.exists(mesh_path):
        raise FileNotFoundError(f"Mesh file not found: {mesh_path}")

    if HAS_TRIMESH:
        mesh = trimesh.load(mesh_path)
        if isinstance(mesh, trimesh.Scene):
            # Combine all geometries
            mesh = trimesh.util.concatenate(
                [g for g in mesh.geometry.values() if isinstance(g, trimesh.Trimesh)]
            )
        return np.array(mesh.vertices, dtype=np.float64), np.array(mesh.faces, dtype=np.int32)
    elif HAS_MESHIO:
        mesh = mio.read(mesh_path)
        points = mesh.points
        # Get triangle cells
        for cell_block in mesh.cells:
            if cell_block.type == "triangle":
                return (
                    np.array(points, dtype=np.float64),
                    np.array(cell_block.data, dtype=np.int32),
                )
        raise ValueError("No triangle elements found in mesh")
    else:
        # Fallback: parse STL binary manually
        if ext == '.stl':
            return _parse_stl_binary(mesh_path)
        raise RuntimeError(
            "No mesh loading library available. Install 'trimesh' or 'meshio'."
        )


def _parse_stl_binary(path):
    """Minimal binary STL parser (fallback)."""
    import struct

    with open(path, 'rb') as f:
        header = f.read(80)
        count = struct.unpack('<I', f.read(4))[0]

        vertices = []
        faces = []
        vert_map = {}
        vi = 0

        for _ in range(count):
            f.read(12)  # normal
            tri_verts = []
            for _ in range(3):
                x, y, z = struct.unpack('<3f', f.read(12))
                key = (round(x, 8), round(y, 8), round(z, 8))
                if key not in vert_map:
                    vert_map[key] = vi
                    vertices.append([x, y, z])
                    vi += 1
                tri_verts.append(vert_map[key])
            faces.append(tri_verts)
            f.read(2)  # attribute

        return np.array(vertices, dtype=np.float64), np.array(faces, dtype=np.int32)


# --- Analytical Solver (Piston in Infinite Baffle) ---

def _bessel_j1(x):
    """Bessel function J1 approximation."""
    if abs(x) < 1e-6:
        return x / 2.0
    if x < 0:
        return -_bessel_j1(-x)
    return math.sqrt(2.0 / (math.pi * x)) * math.cos(x - 3.0 * math.pi / 4.0)


def piston_in_baffle_spl(frequency, angle_rad, piston_radius, distance,
                         speed_of_sound=343.0, density=1.21):
    """
    Compute SPL for a circular piston in an infinite baffle.

    This is the classical Rayleigh integral solution.

    Args:
        frequency: Hz
        angle_rad: Off-axis angle in radians (0 = on-axis)
        piston_radius: Piston radius in meters
        distance: Measurement distance in meters
        speed_of_sound: m/s
        density: Air density kg/m³

    Returns:
        SPL in dB (referenced to 20 µPa at 1m for 1 m/s piston velocity)
    """
    if frequency <= 0:
        return 0.0

    k = wavenumber(frequency, speed_of_sound)
    ka = k * piston_radius
    sin_theta = math.sin(angle_rad)

    # Directivity factor: 2 * J1(ka * sin(theta)) / (ka * sin(theta))
    if abs(sin_theta) < 1e-10:
        directivity = 1.0
    else:
        arg = ka * sin_theta
        if abs(arg) < 1e-10:
            directivity = 1.0
        else:
            directivity = abs(2.0 * _bessel_j1(arg) / arg)

    # Pressure magnitude for a piston (on-axis, far-field approximation)
    # p = (rho * c * k * a² * v0) / (2 * r)
    # Using v0 = 1 m/s as reference
    rho_c = density * speed_of_sound
    area = math.pi * piston_radius * piston_radius
    p_mag = rho_c * k * area / (2.0 * math.pi * distance)

    p_angle = p_mag * directivity

    # Convert to SPL (reference: 20 µPa)
    p_ref = 20e-6
    if p_angle > 0:
        spl = 20.0 * math.log10(p_angle / p_ref)
    else:
        spl = 0.0

    return spl


def analytical_polar_response(mesh_path, frequencies, speed_of_sound):
    """
    Compute polar response using analytical piston-in-baffle model.
    """
    # Load mesh to extract throat radius estimate
    try:
        vertices, _ = load_mesh(mesh_path)

        # Find approximate throat: find minimum radius near x=0
        min_x = np.min(vertices[:, 0])
        max_x = np.max(vertices[:, 0])

        # Get throat vertices (near min_x - within first 5% of horn length)
        horn_length = max_x - min_x
        throat_threshold = min_x + horn_length * 0.05
        throat_mask = vertices[:, 0] <= throat_threshold
        if np.any(throat_mask):
            throat_radii = np.sqrt(
                vertices[throat_mask, 1] ** 2 + vertices[throat_mask, 2] ** 2
            )
            throat_radius = float(np.mean(throat_radii))
        else:
            throat_radius = 0.0127  # default 1"

        # Mouth radius (max radius near max_x)
        mouth_threshold = max_x - horn_length * 0.05
        mouth_mask = vertices[:, 0] >= mouth_threshold
        if np.any(mouth_mask):
            mouth_radii = np.sqrt(
                vertices[mouth_mask, 1] ** 2 + vertices[mouth_mask, 2] ** 2
            )
            mouth_radius = float(np.mean(mouth_radii))
        else:
            mouth_radius = 0.15

    except Exception:
        throat_radius = 0.0127
        mouth_radius = 0.15

    # Measurement distance (far field approximation)
    # Far field if r > 2D²/λ where D = 2*mouth_radius
    max_freq = max(frequencies) if frequencies else 16000.0
    min_wavelength = speed_of_sound / max_freq
    far_field_min = 2.0 * (2.0 * mouth_radius) ** 2 / min_wavelength
    distance = max(2.0, far_field_min * 1.5)

    # Compute on-axis SPL
    on_axis_spl = []
    for f in frequencies:
        spl = piston_in_baffle_spl(
            f, 0.0, throat_radius, distance, speed_of_sound
        )
        on_axis_spl.append(spl)

    # Compute polar response
    polar_response = []
    angles_deg = list(range(-90, 95, 5))

    for f in frequencies:
        spl_db = []
        for ang in angles_deg:
            ang_rad = math.radians(ang)
            spl = piston_in_baffle_spl(
                f, ang_rad, throat_radius, distance, speed_of_sound
            )
            spl_db.append(spl)
        polar_response.append({
            "frequency": f,
            "angles_deg": angles_deg,
            "spl_db": spl_db,
        })

    return {
        "frequencies": frequencies,
        "on_axis_spl": on_axis_spl,
        "polar_response": polar_response,
        "mesh_path": mesh_path,
        "warnings": [
            "Using analytical piston-in-baffle model (not full BEM).",
            "Install bempp-cl for full boundary element simulation.",
            f"Estimated throat radius: {throat_radius*1000:.1f} mm",
            f"Estimated mouth radius: {mouth_radius*1000:.1f} mm",
            f"Measurement distance: {distance:.2f} m (far-field)",
        ],
    }


# --- BEM++ Solver (when available) ---

def bempp_helmholtz_solve(mesh_path, frequencies, speed_of_sound):
    """Full BEM++ Helmholtz exterior radiation solve.

    This is the preferred solver when bempp-cl is installed.
    """
    if not HAS_BEMPP:
        return analytical_polar_response(mesh_path, frequencies, speed_of_sound)

    import bempp.api
    import numpy as np

    # Load mesh
    vertices, faces = load_mesh(mesh_path)

    # Create BEM++ grid
    grid = bempp.api.grid_from_element_data(
        vertices.T, faces.T
    )

    # Define function spaces
    space = bempp.api.function_space(grid, "DP", 0)  # Discontinuous piecewise constant

    on_axis_spl = []
    polar_response = []

    # Measurement setup
    distance = 2.0  # 2 meters
    angles_deg = list(range(-90, 95, 5))

    for frequency in frequencies:
        k = wavenumber(frequency, speed_of_sound)

        # Helmholtz boundary operators
        identity = bempp.api.operators.boundary.sparse.identity(
            space, space, space
        )
        dlp = bempp.api.operators.boundary.helmholtz.double_layer(
            space, space, space, k
        )
        hyp = bempp.api.operators.boundary.helmholtz.hypersingular(
            space, space, space, k
        )

        # Combined operator (Burton-Miller formulation for exterior problems)
        alpha = 1.0 / k
        lhs = 0.5 * identity + dlp - alpha * hyp

        # Incident field (plane wave from throat)
        @bempp.api.real_callable
        def incident_field(x, n, domain_index, result):
            result[0] = np.exp(1j * k * x[0])

        rhs = incident_field

        # Solve
        dirichlet_data, info = bempp.api.linalg.gmres(lhs, rhs, tol=1e-5)

        # Evaluate at field points
        n_angles = len(angles_deg)
        angles_rad = np.radians(np.array(angles_deg))

        spl_at_angles = []

        for i, ang in enumerate(angles_rad):
            # Field point in polar coordinates
            x_field = np.array([
                [distance * np.cos(ang)],
                [distance * np.sin(ang)],
                [0.0],
            ])

            # Potential operator for exterior evaluation
            slp_pot = bempp.api.operators.potential.helmholtz.single_layer(
                space, x_field, k
            )
            dlp_pot = bempp.api.operators.potential.helmholtz.double_layer(
                space, x_field, k
            )

            p_field = slp_pot * dirichlet_data  # Simplified

            # Compute SPL
            p_rms = np.abs(p_field[0, 0])
            p_ref = 20e-6
            if p_rms > 0:
                spl = 20.0 * np.log10(p_rms / p_ref)
            else:
                spl = 0.0
            spl_at_angles.append(float(spl))

        on_axis_spl.append(spl_at_angles[angles_deg.index(0)] if 0 in angles_deg else 0.0)
        polar_response.append({
            "frequency": frequency,
            "angles_deg": angles_deg,
            "spl_db": spl_at_angles,
        })

    return {
        "frequencies": frequencies,
        "on_axis_spl": on_axis_spl,
        "polar_response": polar_response,
        "mesh_path": mesh_path,
        "warnings": ["BEM++ solution completed."],
    }


# --- Main ---

def main():
    if "--version" in sys.argv:
        print(VERSION)
        return

    # Read input JSON from stdin
    input_data = json.load(sys.stdin)

    mesh_path = input_data["mesh_path"]
    frequencies = input_data["frequencies"]
    speed_of_sound = input_data.get("speed_of_sound", 343.0)

    # Choose solver backend
    if HAS_BEMPP:
        result = bempp_helmholtz_solve(mesh_path, frequencies, speed_of_sound)
    else:
        result = analytical_polar_response(mesh_path, frequencies, speed_of_sound)

    # Write output to stdout
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.flush()


if __name__ == "__main__":
    main()
