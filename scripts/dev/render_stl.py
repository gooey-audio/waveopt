"""Quick matplotlib render of STL files for visual checks (dev only)."""
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from mpl_toolkits.mplot3d.art3d import Poly3DCollection


def render(path, out, elev=25, azim=-60, edges=True, clip_x=None):
    m = trimesh.load(path, force="mesh")
    tris = m.vertices[m.faces]
    if clip_x is not None:
        keep = tris[:, :, 0].mean(axis=1) <= clip_x
        tris = tris[keep]
        normals = m.face_normals[keep]
    else:
        normals = m.face_normals
    light = np.array([0.3, -0.5, 0.8])
    light /= np.linalg.norm(light)
    shade = 0.35 + 0.65 * np.clip(normals @ light, 0, 1)
    colors = np.c_[shade * 0.75, shade * 0.8, shade * 0.9, np.ones_like(shade)]
    fig = plt.figure(figsize=(9, 8))
    ax = fig.add_subplot(111, projection="3d")
    pc = Poly3DCollection(tris, facecolors=colors, edgecolors=(0, 0, 0, 0.25) if edges else "none", linewidths=0.2)
    ax.add_collection3d(pc)
    lo, hi = m.vertices.min(0), m.vertices.max(0)
    c = (lo + hi) / 2
    r = (hi - lo).max() / 2
    ax.set_xlim(c[0] - r, c[0] + r)
    ax.set_ylim(c[1] - r, c[1] + r)
    ax.set_zlim(c[2] - r, c[2] + r)
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()
    plt.tight_layout()
    plt.savefig(out, dpi=110)
    print(out, len(tris), "triangles")


if __name__ == "__main__":
    args = sys.argv[1:]
    render(args[0], args[1], *(float(a) for a in args[2:4]), clip_x=float(args[4]) if len(args) > 4 else None)
