"""Rectangular MITC4 Mindlin plates, with consistent mass (SI units).

Each node has transverse displacement and two slopes. Bending uses 2x2
quadrature; the transverse shear is tied at edge midpoints to avoid locking.
This is a panel-bending model, not a six-DOF shell/whole-cabinet model.
"""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.linalg import eigh


def shape(x, y, a, b):
    signs = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]])
    sx, sy = signs.T
    n = (1 + sx * x) * (1 + sy * y) / 4
    dx = sx * (1 + sy * y) / (2 * a)
    dy = sy * (1 + sx * x) / (2 * b)
    return n, dx, dy


def element(a, b, t, young, poisson, density):
    """12x12 stiffness, mass and unit-pressure nodal force for a rectangle."""
    d = (
        young
        * t**3
        / (12 * (1 - poisson**2))
        * np.array([[1, poisson, 0], [poisson, 1, 0], [0, 0, (1 - poisson) / 2]])
    )
    shear = (5 / 6) * young / (2 * (1 + poisson)) * t
    k, m, force = np.zeros((12, 12)), np.zeros((12, 12)), np.zeros(12)

    def shear_row(x, y, axis):
        n, dx, dy = shape(x, y, a, b)
        row = np.zeros(12)
        row[::3] = dx if axis == 0 else dy
        row[1 + axis :: 3] = -n
        return row

    for x in (-1 / np.sqrt(3), 1 / np.sqrt(3)):
        for y in (-1 / np.sqrt(3), 1 / np.sqrt(3)):
            n, dx, dy = shape(x, y, a, b)
            bend = np.zeros((3, 12))
            bend[0, 1::3], bend[1, 2::3] = dx, dy
            bend[2, 1::3], bend[2, 2::3] = dy, dx
            bs = np.vstack(
                [
                    (1 - y) / 2 * shear_row(0, -1, 0)
                    + (1 + y) / 2 * shear_row(0, 1, 0),
                    (1 - x) / 2 * shear_row(-1, 0, 1)
                    + (1 + x) / 2 * shear_row(1, 0, 1),
                ]
            )
            weight = a * b / 4
            k += (bend.T @ d @ bend + shear * (bs.T @ bs)) * weight
            for offset, inertia in (
                (0, density * t),
                (1, density * t**3 / 12),
                (2, density * t**3 / 12),
            ):
                m[offset::3, offset::3] += np.outer(n, n) * inertia * weight
            force[::3] += n * weight
    return k, m, force


class Panel:
    def __init__(self, name, origin, u, v, normal, a, b, n, holes=()):
        self.name, self.a, self.b, self.n = name, a, b, n
        self.normal = np.asarray(normal, float)
        self.origin, self.u, self.v = (np.asarray(x, float) for x in (origin, u, v))
        self.xy = np.array(
            [(x, y) for y in np.linspace(0, b, n + 1) for x in np.linspace(0, a, n + 1)]
        )
        self.xyz = self.origin + self.xy[:, :1] * self.u + self.xy[:, 1:] * self.v
        self.quads = np.array(
            [
                [
                    j * (n + 1) + i,
                    j * (n + 1) + i + 1,
                    (j + 1) * (n + 1) + i + 1,
                    (j + 1) * (n + 1) + i,
                ]
                for j in range(n)
                for i in range(n)
            ]
        )
        centres = self.xy[self.quads].mean(axis=1)
        self.tags = np.full(len(self.quads), 3, int)
        for cx, cy, rx, ry, tag, kind in holes:
            offset = (centres - [cx, cy]) / [rx, ry]
            mask = (
                (offset**2).sum(axis=1) < 1
                if kind == "round"
                else np.max(np.abs(offset), axis=1) < 1
            )
            self.tags[mask] = tag
        self.active = self.tags == 3
        self.edge = np.any(np.isclose(self.xy, 0) | np.isclose(self.xy, [a, b]), axis=1)
        self.offset = 0

    def weights(self, x, y):
        """Bilinear interpolation at a panel point; no nearest-node snapping."""
        i = min(int(x / self.a * self.n), self.n - 1)
        j = min(int(y / self.b * self.n), self.n - 1)
        q = j * self.n + i
        if not self.active[q]:
            raise ValueError(f"brace endpoint intersects an opening in {self.name}")
        xi, eta = 2 * (x / self.a * self.n - i) - 1, 2 * (y / self.b * self.n - j) - 1
        return self.quads[q], shape(xi, eta, self.a / self.n, self.b / self.n)[0]

    def mount_weights(self, tag):
        """Distribute basket mass/load onto the cutout's structural perimeter."""
        solid = set(self.quads[self.active].ravel())
        rim = sorted(set(self.quads[self.tags == tag].ravel()) & solid)
        if not rim:
            raise ValueError(
                f"{self.name} radiator opening is unresolved; increase mesh divisions"
            )
        w = np.zeros(len(self.xy))
        w[rim] = 1 / len(rim)
        return w


class Assembly:
    def __init__(
        self, panels, material, thickness, support, joint_stiffness, driver_mass
    ):
        self.panels = panels
        self.thickness = thickness
        self.material = material
        self.ndof = sum(3 * len(p.xy) for p in panels)
        rows, cols, kvals, mvals = [], [], [], []
        self.pressure = np.zeros(self.ndof)
        self.mount = np.zeros(self.ndof)
        self.area = np.zeros(self.ndof // 3)
        fixed, off = [], 0
        for panel in panels:
            panel.offset = off
            ke, me, fe = element(
                panel.a / panel.n,
                panel.b / panel.n,
                thickness,
                material.young_pa,
                material.poisson,
                material.density_kg_m3,
            )
            used = set()
            for quad in panel.quads[panel.active]:
                ids = (off + quad[:, None] * 3 + np.arange(3)).ravel()
                used.update(quad)
                rows.extend(np.repeat(ids, 12))
                cols.extend(np.tile(ids, 12))
                kvals.extend(ke.ravel())
                mvals.extend(me.ravel())
                self.pressure[ids] += fe
            for node in range(len(panel.xy)):
                if node not in used or (panel.edge[node] and support == "clamped"):
                    fixed.extend(off + 3 * node + np.arange(3))
                elif panel.edge[node]:
                    fixed.append(off + 3 * node)
                    # Rotation springs along the perimeter, N m / rad / m.
                    x, y = panel.xy[node]
                    length = (
                        panel.b / panel.n
                        if np.isclose(x, 0) or np.isclose(x, panel.a)
                        else 0
                    )
                    length += (
                        panel.a / panel.n
                        if np.isclose(y, 0) or np.isclose(y, panel.b)
                        else 0
                    )
                    if (np.isclose(x, 0) or np.isclose(x, panel.a)) and (
                        np.isclose(y, 0) or np.isclose(y, panel.b)
                    ):
                        length *= 0.5
                    if support == "elastic":
                        for d in (off + 3 * node + 1, off + 3 * node + 2):
                            rows.append(d)
                            cols.append(d)
                            kvals.append(joint_stiffness * length)
                            mvals.append(0)
            if panel.name == "front":
                mount = panel.mount_weights(10)
                self.mount[off : off + 3 * len(mount) : 3] = mount
                for node in np.flatnonzero(mount):
                    d = off + 3 * node
                    rows.append(d)
                    cols.append(d)
                    kvals.append(0)
                    mvals.append(driver_mass * mount[node])
            off += 3 * len(panel.xy)
        self.area[:] = self.pressure[::3]
        self.k = sparse.coo_matrix(
            (kvals, (rows, cols)), shape=(self.ndof, self.ndof)
        ).tocsc()
        self.m = sparse.coo_matrix(
            (mvals, (rows, cols)), shape=(self.ndof, self.ndof)
        ).tocsc()
        self.free = np.setdiff1d(np.arange(self.ndof), fixed)
        self.brace_mass = self.brace_volume = 0.0

    def add_brace(self, panel1, panel2, x, y, area, length, young, density):
        vectors = []
        for panel in (panel1, panel2):
            nodes, weights = panel.weights(x, y)
            vector = np.zeros(self.ndof)
            vector[panel.offset + 3 * nodes] = weights
            vectors.append(sparse.csc_matrix(vector[:, None]))
        # Opposing outward normals: extension = w_left + w_right.
        a, b = vectors
        extension = a + b
        self.k += (young * area / length) * (extension @ extension.T)
        mass = density * area * length
        # Consistent axial-bar mass in outward-facing local coordinates.
        self.m += mass / 6 * (2 * a @ a.T + 2 * b @ b.T - a @ b.T - b @ a.T)
        self.brace_mass += mass
        self.brace_volume += area * length

    def modes(self, count):
        """Lowest modes by a dense generalised eigensolve.

        A single-vector Lanczos (`eigsh(sigma=0, v0=ones)`) finds only one
        vector of each repeated eigenvalue, and mirror-identical walls make
        every wall mode a pair, so the reference stays dense (and slow).
        A repeated eigenvalue cut by the truncation is kept whole (as in
        horn-fem): part of a degenerate pair makes the modal sum depend on
        which eigenspace vectors the solver returned.
        """
        k = self.k[self.free][:, self.free].toarray()
        m = self.m[self.free][:, self.free].toarray()
        count = min(count, len(self.free) - 2)
        want = min(count + 8, len(self.free) - 2)
        values, vectors = eigh(k, m, subset_by_index=[0, want - 1])
        while count < want and values[count] - values[count - 1] <= 1e-6 * values[count]:
            count += 1
        values, vectors = values[:count], vectors[:, :count]
        if np.any(values <= 0):
            raise ValueError("structural mesh has an unconstrained mechanism")
        full = np.zeros((self.ndof, len(values)))
        full[self.free] = vectors
        return np.sqrt(values) / (2 * np.pi), full
