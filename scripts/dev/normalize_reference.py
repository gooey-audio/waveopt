"""Convert downloaded horn/waveguide STLs into the reference standard format
and (optionally) upload them to the private blob store.

Standard format (see python/waveopt_studio/references.py): one closed STL of
the whole horn, mm, throat centre at the origin, throat plane z = 0, +Z to
the mouth, X horizontal, Y vertical.

    python/.venv/bin/python scripts/dev/normalize_reference.py soma-sb26-4in \
        "4 vB_nops.stl" --units in --mount baffle --name "..." --upload
    python/.venv/bin/python scripts/dev/normalize_reference.py my-lip-horn lip.stl \
        --frame x,z,-y --align-x center --align-y max --mirror y \
        --throat-z 0 --throat-d 25.4 --symmetry xy --name "..." --upload

`--frame` maps studio X,Y,Z to source axes (e.g. `x,z,-y`). Parts and the
bodies inside a file are unioned. X/Y are centred on the throat bore by
default, and the throat plane is the narrowest bore section in the rear
half (`--throat-z` overrides). `--mount baffle` (flush waveguides) keeps
only the solid under the front-visible surface, plugging screw holes, since
the box covers the back. Writes references/<id>/body.stl (gitignored) and
prints the manifest entry; `--upload` stores body + originals under
waveopt/references/<id>/ and merges the entry into manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from waveopt_studio import blob  # noqa: E402
from waveopt_studio.references import BLOB_PREFIX  # noqa: E402

UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}


def load_parts(paths: list[Path], scale: float, largest: bool = False, allow_open: bool = False) -> trimesh.Trimesh:
    """Load, clean and union the input files and the bodies inside them."""
    import manifold3d as m3d

    bodies, open_bodies = [], []
    for p in paths:
        t = trimesh.load(p, force="mesh")
        t.apply_scale(scale)
        t.merge_vertices(digits_vertex=3)
        t.update_faces(t.area_faces > 1e-6)  # CAD exports carry zero-area slivers
        t.remove_unreferenced_vertices()
        t.merge_vertices(digits_vertex=3)
        parts = t.split(only_watertight=False)
        if largest:
            parts = [max(parts, key=lambda b: len(b.faces))]
        for b in parts:
            if len(b.faces) < 0.005 * len(t.faces):
                continue  # stray slivers / fragments
            if not b.is_watertight:
                trimesh.repair.fill_holes(b)
            if b.is_watertight:
                if b.volume < 0:
                    b.invert()
                bodies.append(b)
            elif allow_open:
                open_bodies.append(b)
            else:
                raise SystemExit(f"{p.name}: not watertight after cleanup")
    if len(bodies) > 1:
        ms = [m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(b.vertices, np.float32), tri_verts=np.asarray(b.faces, np.uint32))) for b in bodies]
        m = m3d.Manifold.batch_boolean(ms, m3d.OpType.Add).to_mesh()
        bodies = [trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))]
    return trimesh.util.concatenate(bodies + open_bodies)


def reframe(t: trimesh.Trimesh, frame: str) -> trimesh.Trimesh:
    idx = {"x": 0, "y": 1, "z": 2}
    M = np.zeros((4, 4))
    M[3, 3] = 1.0
    for row, ax in enumerate(frame.split(",")):
        ax = ax.strip()
        sign = -1.0 if ax.startswith("-") else 1.0
        M[row, idx[ax.lstrip("+-")]] = sign
    if np.linalg.det(M[:3, :3]) < 0:
        raise SystemExit(f"--frame {frame} is a reflection; flip one axis sign")
    return t.copy().apply_transform(M)


def bore(t: trimesh.Trimesh, z: float, at=(0.0, 0.0)) -> tuple[np.ndarray, float] | None:
    """Centre and equivalent radius of the section hole at height z that
    contains the point `at` (the horn axis)."""
    from shapely.geometry import Point, Polygon

    sec = t.section(plane_origin=(0, 0, z), plane_normal=(0, 0, 1))
    if sec is None:
        return None
    planar, _ = sec.to_2D(to_2D=np.eye(4))  # keep world XY
    for poly in planar.polygons_full:
        for ring in poly.interiors:
            h = Polygon(ring)
            if h.contains(Point(*at)):
                return np.array([h.centroid.x, h.centroid.y]), float(np.sqrt(h.area / np.pi))
    return None


def find_throat(t: trimesh.Trimesh, at, step: float = 0.25) -> float:
    """Height of the narrowest bore section in the rear half (lowest one on
    ties): rear recesses for the driver sit below it."""
    lo, hi = t.bounds
    best = None
    for z in np.arange(lo[2] + step, lo[2] + 0.5 * (hi[2] - lo[2]), step):
        b = bore(t, z, at)
        if b is not None and (best is None or b[1] < best[1] - 0.05):
            best = (z, b[1])
    if best is None:
        raise SystemExit("no throat bore found along the axis; check --frame / --throat-z")
    return best[0] - lo[2]


def fill_back(t: trimesh.Trimesh, base: float = -5.0, cell: float = 0.4) -> trimesh.Trimesh:
    """Solid under the front-visible surface, from z = base up: what a
    flush-mounted part presents to the room. Hidden back structure (ribs,
    pockets, screw bosses) goes away; the open bore floor is z = 0."""
    import manifold3d as m3d
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union

    lo, hi = t.bounds
    cell = max(cell, (hi[:2] - lo[:2]).max() / 700)
    xs = np.arange(lo[0] - cell, hi[0] + 2 * cell, cell)
    ys = np.arange(lo[1] - cell, hi[1] + 2 * cell, cell)
    h = np.full((len(ys), len(xs)), -np.inf)
    tri = t.vertices[t.faces]
    for a, b, c in tri[t.face_normals[:, 2] > 1e-6]:  # z-buffer of front-facing triangles
        x0, x1 = np.searchsorted(xs, [min(a[0], b[0], c[0]), max(a[0], b[0], c[0])])
        y0, y1 = np.searchsorted(ys, [min(a[1], b[1], c[1]), max(a[1], b[1], c[1])])
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(xs[x0:x1], ys[y0:y1])
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            continue
        l1 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / d
        l2 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / d
        l3 = 1 - l1 - l2
        inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
        z = l1 * a[2] + l2 * b[2] + l3 * c[2]
        sub = h[y0:y1, x0:x1]
        np.maximum(sub, np.where(inside, z, -np.inf), out=sub)
    # Through-holes other than the bore (screw holes) are plugged at the
    # height around them, as the screws would; the open bore floor is z = 0.
    from scipy import ndimage

    lab, n_lab = ndimage.label(~np.isfinite(h))
    bore_lab = lab[np.searchsorted(ys, 0.0), np.searchsorted(xs, 0.0)]
    for k in range(1, n_lab + 1):
        if k == bore_lab:
            continue
        region = lab == k
        ring = ndimage.binary_dilation(region, iterations=2) & ~region & np.isfinite(h)
        if ring.any() and not (region[0].any() or region[-1].any() or region[:, 0].any() or region[:, -1].any()):
            h[region] = h[ring].max()
    h = np.maximum(np.where(np.isfinite(h), h, 0.0), 0.0)
    # Closed heightfield block over the grid, cut to the part's outline.
    ny, nx = h.shape
    gx, gy = np.meshgrid(xs, ys)
    top = np.c_[gx.ravel(), gy.ravel(), h.ravel()]
    bot = np.c_[gx.ravel(), gy.ravel(), np.full(h.size, base)]
    idx = np.arange(h.size).reshape(ny, nx)
    q = np.c_[idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()]
    faces = [np.c_[q[:, 0], q[:, 1], q[:, 2]], np.c_[q[:, 0], q[:, 2], q[:, 3]]]
    n = h.size
    faces += [np.c_[q[:, 0], q[:, 2], q[:, 1]] + n, np.c_[q[:, 0], q[:, 3], q[:, 2]] + n]
    ring = np.r_[idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]]
    for i in range(len(ring)):
        p0, p1 = ring[i], ring[(i + 1) % len(ring)]
        faces += [np.array([[p0, p1 + n, p1], [p0, p0 + n, p1 + n]])]
    block = m3d.Manifold(m3d.Mesh(vert_properties=np.r_[top, bot].astype(np.float32), tri_verts=np.concatenate(faces).astype(np.uint32)))
    if block.status() != m3d.Error.NoError or block.volume() <= 0:
        block = m3d.Manifold(m3d.Mesh(vert_properties=np.r_[top, bot].astype(np.float32), tri_verts=np.concatenate(faces)[:, ::-1].astype(np.uint32)))
    tri2 = tri[:, :, :2]
    e1, e2 = tri2[:, 1] - tri2[:, 0], tri2[:, 2] - tri2[:, 0]
    keep = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1e-6
    sil = unary_union([Polygon(p) for p in tri2[keep]])
    sil = orient(Polygon(max(getattr(sil, "geoms", [sil]), key=lambda g: g.area).exterior))
    prism = m3d.CrossSection([np.asarray(sil.exterior.coords)[:-1]]).extrude(hi[2] - base + 2.0).translate((0.0, 0.0, base - 1.0))
    m = (block ^ prism).to_mesh()
    return decimate(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))


def decimate(v, f, faces: int = 80000) -> trimesh.Trimesh:
    """Quadric decimation of the dense heightfield solid (flat areas collapse,
    curvature is kept), staying closed and manifold."""
    import pymeshlab as ml

    for target in (faces, 2 * faces, 4 * faces):
        if len(f) <= target:
            break
        ms = ml.MeshSet()
        ms.add_mesh(ml.Mesh(np.asarray(v, float), np.asarray(f, np.int32)))
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=target, planarquadric=True, preservetopology=True, qualitythr=0.3, autoclean=True)
        m = ms.current_mesh()
        t = trimesh.Trimesh(m.vertex_matrix(), m.face_matrix(), process=False)
        if t.is_watertight and t.is_winding_consistent:
            return t
    return trimesh.Trimesh(v, f, process=False)


def symmetric(t: trimesh.Trimesh, axis: int) -> float:
    """95th-percentile distance (mm) between the mesh and its mirror image."""
    pts = t.sample(4000, seed=1)
    pts[:, axis] *= -1
    _, d, _ = trimesh.proximity.closest_point(t, pts)
    return float(np.percentile(d, 95))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("id")
    ap.add_argument("inputs", nargs="+", type=Path, help="STL file(s); several are unioned")
    ap.add_argument("--units", default="mm", choices=list(UNITS))
    ap.add_argument("--frame", default="x,y,z")
    ap.add_argument("--align-x", default="throat", choices=["throat", "center", "min", "max", "none"])
    ap.add_argument("--align-y", default="throat", choices=["throat", "center", "min", "max", "none"])
    ap.add_argument("--throat-z", default="auto", help="source plane height above the rearmost point (mm), or auto: narrowest bore")
    ap.add_argument("--swap-xy", action="store_true", help="rotate 90° about the axis (X must be the horizontal)")
    ap.add_argument("--fill-back", action="store_true", help="replace the part by the solid under its front-visible surface (implied by --mount baffle; repairs broken free-standing meshes at the cost of the rear shape)")
    ap.add_argument("--largest", action="store_true", help="keep only the largest connected body")
    ap.add_argument("--mount", default="free", choices=["free", "baffle"], help="free-standing with a driver plug, or flush in a box baffle")
    ap.add_argument("--baffle", type=float, nargs=3, metavar=("W", "H", "D"), help="box size (mm); default max(260×320, flange + 60) × 240")
    ap.add_argument("--mirror", choices=["x", "y"], help="union with the mirror image about this plane (half models)")
    ap.add_argument("--throat-d", type=float, help="throat diameter (mm); measured if omitted")
    ap.add_argument("--symmetry", default="auto", choices=["auto", "xy", "x", "off"])
    ap.add_argument("--sym-tol", type=float, default=1.0, help="mm; asymmetry allowed for auto symmetry")
    ap.add_argument("--plug-r", type=float, help="driver plug radius (mm); default max(50, throat+10)")
    ap.add_argument("--plug-len", type=float, default=60.0)
    for k in ("name", "description", "author", "source-url", "license"):
        ap.add_argument(f"--{k}", default="")
    ap.add_argument("--upload", action="store_true")
    a = ap.parse_args()

    # A flush part only needs its front-visible surface (see fill_back).
    t = reframe(load_parts(a.inputs, UNITS[a.units], a.largest, allow_open=a.mount == "baffle" or a.fill_back), a.frame)
    if a.swap_xy:
        t.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (0, 0, 1)))
    lo, hi = t.bounds
    shift = np.zeros(3)
    for ax, how in ((0, a.align_x), (1, a.align_y)):
        shift[ax] = {"center": -0.5 * (lo[ax] + hi[ax]), "min": -lo[ax], "max": -hi[ax]}.get(how, 0.0)
    t.apply_translation(shift)
    if a.mirror:
        import manifold3d as m3d

        ax = {"x": 0, "y": 1}[a.mirror]
        m = m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(t.vertices, np.float32), tri_verts=np.asarray(t.faces, np.uint32)))
        m = (m + m.mirror(tuple(1.0 if i == ax else 0.0 for i in range(3)))).to_mesh()
        t = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))
    lo, hi = t.bounds
    axis_xy = (0.5 * (lo[0] + hi[0]) if a.align_x == "throat" else 0.0, 0.5 * (lo[1] + hi[1]) if a.align_y == "throat" else 0.0)
    throat_z = find_throat(t, axis_xy) if a.throat_z == "auto" else float(a.throat_z)
    z0 = lo[2] + throat_z
    hole = bore(t, z0 + 0.05, axis_xy)
    shift = np.array([0.0, 0.0, -z0])
    for ax, how in ((0, a.align_x), (1, a.align_y)):
        if how == "throat":
            if hole is None:
                raise SystemExit(f"no throat bore {throat_z:.1f} mm above the rear; use --align-x/y and --throat-d")
            shift[ax] = -hole[0][ax]
    t.apply_translation(shift)
    hole = bore(t, 0.05)
    if a.mount == "baffle" or a.fill_back:
        t = fill_back(t)
    if not t.is_watertight:
        raise SystemExit("normalized body is not watertight")
    throat_r = a.throat_d / 2 if a.throat_d else (hole[1] if hole else None)
    if throat_r is None:
        raise SystemExit("could not measure the throat; pass --throat-d")
    asym = {ax: symmetric(t, i) for i, ax in enumerate("xy")}
    sym = a.symmetry
    if sym == "auto":
        sym = "xy" if max(asym.values()) <= a.sym_tol else "x" if asym["x"] <= a.sym_tol else "off"

    lo, hi = t.bounds
    if a.mount == "baffle":
        w, h, d = a.baffle or (max(260.0, hi[0] - lo[0] + 60.0), max(320.0, hi[1] - lo[1] + 60.0), 240.0)
        mount = {"mode": "baffle", "width": round(w, 1), "height": round(h, 1), "depth": round(d, 1), "edge_radius": 12.0}
    else:
        mount = {"mode": "free"}

    out_dir = ROOT / "references" / a.id
    out_dir.mkdir(parents=True, exist_ok=True)
    data = t.export(file_type="stl")
    (out_dir / "body.stl").write_bytes(data)
    lo, hi = t.bounds
    entry = {
        "id": a.id,
        "name": a.name or a.id,
        "description": a.description,
        "author": a.author,
        "source_url": a.source_url,
        "license": a.license,
        "file": f"{a.id}/body.stl",
        "sha256": hashlib.sha256(data).hexdigest(),
        "throat_radius": round(throat_r, 2),
        "symmetry": sym,
        "plug": {"radius": a.plug_r or max(50.0, throat_r + 10.0), "length": a.plug_len},
        "mount": mount,
        "size_mm": [round(float(x), 1) for x in hi - lo],
        "asymmetry_mm": {k: round(v, 2) for k, v in asym.items()},
        "sources": [p.name for p in a.inputs],
    }
    print(json.dumps(entry, indent=2))
    if hole is not None and a.throat_d and abs(hole[1] - throat_r) > 1.0:
        print(f"note: measured bore radius at z=0.5 is {hole[1]:.1f} mm", file=sys.stderr)

    if a.upload:
        blob.put(BLOB_PREFIX + entry["file"], data, "model/stl")
        for p in a.inputs:
            blob.put(f"{BLOB_PREFIX}{a.id}/source/{p.name}", p.read_bytes(), "model/stl")
        try:
            manifest = json.loads(blob.get(BLOB_PREFIX + "manifest.json", fresh=True))
        except FileNotFoundError:
            manifest = {"format": 1, "references": []}
        refs = [r for r in manifest["references"] if r["id"] != a.id] + [entry]
        manifest["references"] = sorted(refs, key=lambda r: r["name"].lower())
        blob.put(BLOB_PREFIX + "manifest.json", json.dumps(manifest, indent=2).encode(), "application/json")
        print(f"uploaded {BLOB_PREFIX}{a.id}/ and updated manifest ({len(refs)} references)", file=sys.stderr)


if __name__ == "__main__":
    main()
