"""Ocarina BEM spike: passive Helmholtz resonance of the reference STL per fingering.

Plugs closed finger holes (and optionally the windway) with manifold3d,
remeshes isotropically, drives a small patch on the inner back wall (tag 2)
and finds f0 where Im(1/Z) crosses zero. JSON lines on stdout.

Example:
  python scripts/dev/ocarina_spike.py --edges 4 3 --fingerings 0 7
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from waveopt_studio.beat.request import SolveSpec  # noqa: E402
from waveopt_studio.meshops import _remesh  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

STL = ROOT / ".context/attachments/iHGO3u/OCARINA_C-maj_7h_BB.stl"
C = 343.2  # m/s at 20 °C

# Hand-measured from sections of the reference (mm). Front face: outer y=11.87, inner y=8.27.
# Order = opening order for the linear C-major chart (smallest conductance step first is F,
# but the instrument opens holes cumulatively; this order reproduces C D E F G A B C).
HOLES = [  # (x, z, d)
    (-73.9, 13.4, 3.39),  # D
    (-57.4, 9.4, 4.28),  # E
    (-40.9, 5.3, 3.21),  # F
    (-90.4, 17.4, 5.80),  # G
    (-88.9, -10.8, 6.60),  # A
    (-105.9, -10.8, 7.49),  # B
    (-122.9, -10.8, 5.53),  # C6
]
NOTES = ["C5", "D5", "E5", "F5", "G5", "A5", "B5", "C6"]
WINDOW = (-104.3, 21.1)  # back face, outer y=-12.27, inner y=-8.27
DRIVE = (-60.0, -8.27, -2.0)  # inner back wall, clear of holes and window
DRIVE_R = 5.0
OBS = [[-80.0, 0.0, 5.0], [-60.0, 0.0, 0.0], [-110.0, 0.0, 0.0]]


def midi_hz(note: str) -> float:
    names = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    n = names[note[0]] + 12 * (int(note[-1]) + 1)
    return 440.0 * 2 ** ((n - 69) / 12)


def to_manifold(v, f):
    import manifold3d as m3d

    return m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(v, np.float32), tri_verts=np.asarray(f, np.uint32)))


def cyl_y(x, z, r, y0, y1):
    import manifold3d as m3d

    c = m3d.Manifold.cylinder(y1 - y0, r, r, 48)  # along +z
    return c.rotate([-90.0, 0.0, 0.0]).translate([x, y0, z])  # +z -> +y


def box(lo, hi):
    import manifold3d as m3d

    return m3d.Manifold.cube(list(np.subtract(hi, lo)), False).translate(list(lo))


def build(open_holes: int, plug_windway: bool, plug_window: bool = False):
    import trimesh

    src = trimesh.load(STL)
    body = to_manifold(src.vertices, src.faces)
    plugs = [cyl_y(x, z, d / 2 + 0.4, 7.9, 12.2) for i, (x, z, d) in enumerate(HOLES) if i >= open_holes]
    if plug_windway:
        plugs.append(box((-127.0, -6.5, 35.5), (-111.0, -0.5, 36.5)))
    if plug_window:
        plugs.append(cyl_y(WINDOW[0], WINDOW[1], 7.5, -12.6, -7.9))
    for p in plugs:
        body = body + p
    mesh = body.to_mesh()
    return np.asarray(mesh.vert_properties[:, :3], float), np.asarray(mesh.tri_verts, np.int64), body.genus()


def cavity_volume_cm3() -> float:
    """Plug every opening; the cavity becomes an inward-facing shell with negative volume."""
    v, f, _ = build(0, True, True)
    vols = [p.volume() for p in to_manifold(v, f).decompose()]
    return -min(vols) / 1000.0 if min(vols) < 0 else float("nan")


def tag_faces(v, f):
    c = v[f].mean(axis=1)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    d = np.linalg.norm((c - np.array(DRIVE))[:, [0, 2]], axis=1)
    drive = (d < DRIVE_R) & (np.abs(c[:, 1] - DRIVE[1]) < 0.3) & (n[:, 1] > 0.9)
    tags = np.ones(len(f), np.int64)
    tags[drive] = 2
    return tags


def fit_f0(rows):
    """Zero of Im(Y) with Y = 1/Z, by linear interpolation between the bracketing samples."""
    rows = sorted(rows)
    y = [(f, (1 / z).imag) for f, z in rows]
    for (f1, y1), (f2, y2) in zip(y, y[1:]):
        if y1 > 0 >= y2 or y1 < 0 <= y2:
            return f1 + (f2 - f1) * y1 / (y1 - y2)
    return float("nan")


def solve(v, f, tags, freqs, precision):
    mesh = {
        "mesh": {"vertices": v.tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": "off"},
        "depth": 0.0,
    }
    out = []
    spec = SolveSpec(frequencies_hz=list(freqs), extra_points_m=(np.asarray(OBS) * 1e-3).tolist())
    summary = RustBem(precision=precision).solve(mesh, spec, out.append)
    return [(r["freq"], r["z"], np.abs(r["extra"])) for r in out], summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--edges", type=float, nargs="+", default=[4.0, 3.0])
    ap.add_argument("--fingerings", type=int, nargs="+", default=[0, 7], help="number of open holes (linear chart)")
    ap.add_argument("--plug-windway", action="store_true")
    ap.add_argument("--precision", choices=["f32", "f64"], default="f64")
    ap.add_argument("--fmin", type=float, default=300)
    ap.add_argument("--fmax", type=float, default=2000)
    ap.add_argument("--n", type=int, default=25)
    ap.add_argument("--refine", type=int, default=6, help="extra frequencies around the first-pass f0")
    args = ap.parse_args()

    print(json.dumps({"type": "cavity", "volume_cm3": cavity_volume_cm3()}), flush=True)
    freqs = np.geomspace(args.fmin, args.fmax, args.n)
    for k in args.fingerings:
        for edge in args.edges:
            v, f, genus = build(k, args.plug_windway)
            v, f = _remesh(v, f, edge)
            tags = tag_faces(v, f)
            t0 = time.time()
            rows, _ = solve(v, f, tags, freqs, args.precision)
            f0 = fit_f0([(fr, z) for fr, z, _ in rows])
            if args.refine and math.isfinite(f0):
                extra = f0 * np.linspace(0.97, 1.03, args.refine)
                more, _ = solve(v, f, tags, extra, args.precision)
                rows += more
                f0 = fit_f0([(fr, z) for fr, z, _ in rows])
            pk = max(rows, key=lambda r: r[2][0])
            target = midi_hz(NOTES[k])
            print(
                json.dumps(
                    {
                        "type": "fingering",
                        "open": k,
                        "note": NOTES[k],
                        "target_hz": round(target, 1),
                        "edge_mm": edge,
                        "unknowns": int(len(f)),
                        "drive_tris": int((tags == 2).sum()),
                        "genus": genus,
                        "plug_windway": args.plug_windway,
                        "f0_imY_hz": round(f0, 1),
                        "f_peak_cavity_hz": round(pk[0], 1),
                        "cents_vs_target": round(1200 * math.log2(f0 / target), 1) if math.isfinite(f0) else None,
                        "elapsed_s": round(time.time() - t0, 1),
                        "s_per_freq": round((time.time() - t0) / len(rows), 2),
                    }
                ),
                flush=True,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
