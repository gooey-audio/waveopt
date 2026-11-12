"""R-OSSE waveguide (Batík, "R-OSSE Acoustic Waveguide", rev7, 2022) as BEM
meshes and STL, for the ABEC comparison in `rosse_vs_abec.py` (dev tool).

The profile is the paper's closed form (p.4). Coordinates follow the studio:
mm, axis +Z towards the mouth, throat plane at z = 0, X horizontal, Y vertical.

Two bodies are built, both revolved from a meridian polyline:

- `bem_body` mimics the paper's ABEC model: a free-standing shell with a
  5 mm wall, driven by a pulsating spherical cap that spans the throat
  opening angle a0. ABEC's rear closure is not described; here a 10 mm deep
  flat-backed boss of radius r0 + wall sits behind the cap (a thinner back
  would put two surfaces closer than an element apart).
- `print_stl` is the same shell with an open throat bore, i.e. the part a
  user would print and import; the studio adds the driver plug and source.

    python/.venv/bin/python scripts/dev/rosse_model.py   # writes .context/rosse/
"""

from __future__ import annotations

from math import ceil, pi
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SOURCE_TAG, HORN_TAG, OUTER_TAG = 2, 1, 5

# Paper p.7: the 1" sample waveguide (R = 260 is the Figs 13–16 variant).
R130 = {"R": 130.0, "r0": 12.7, "a0": 7.5, "a": 39.0, "k": 1.8, "r": 0.3, "b": 0.3, "m": 0.8, "q": 3.7}
WALL = 5.0
BACK = 10.0


def rosse_profile(p: dict, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Axial distance x(t) and radius y(t), mm, 0 <= t <= 1 (paper p.4)."""
    R, r0, k, r, b, m, q = (p[n] for n in ("R", "r0", "k", "r", "b", "m", "q"))
    a, a0 = np.radians(p["a"]), np.radians(p["a0"])
    c1 = (k * r0) ** 2
    c2 = 2 * k * r0 * np.tan(a0)
    c3 = np.tan(a) ** 2
    L = (np.sqrt(c2**2 - 4 * c3 * (c1 - (R + r0 * (k - 1)) ** 2)) - c2) / (2 * c3)
    x = L * (np.sqrt(r**2 + m**2) - np.sqrt(r**2 + (t - m) ** 2)) + b * L * (np.sqrt(r**2 + (1 - m) ** 2) - np.sqrt(r**2 + m**2)) * t**2
    y = (1 - t**q) * (np.sqrt(c1 + c2 * L * t + c3 * L**2 * t**2) + r0 * (1 - k)) + t**q * (R + L * (1 - np.sqrt(1 + c3 * (t - 1) ** 2)))
    return x, y


def _resample(pts: np.ndarray, h: float) -> np.ndarray:
    """Points along a polyline at near-uniform arc spacing <= h (ends kept)."""
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    n = max(1, ceil(s[-1] / h))
    u = np.linspace(0.0, s[-1], n + 1)
    return np.stack([np.interp(u, s, pts[:, 0]), np.interp(u, s, pts[:, 1])], axis=1)


def meridian(p: dict, h: float, *, source: bool = True, wall: float = WALL, back: float = BACK, outer_scale: float = 1.0):
    """Closed meridian (z, r) from the axis round to the axis (or, without a
    source, from the bore lip round to the bore lip), with a tag per segment
    (segment i joins node i and i+1)."""
    t = np.linspace(0.0, 1.0, 4001)
    x, y = rosse_profile(p, t)
    inner = np.stack([x, y], axis=1)
    tan = np.gradient(inner, axis=0)
    tan /= np.linalg.norm(tan, axis=1, keepdims=True)
    nrm = np.stack([-tan[:, 1], tan[:, 0]], axis=1)  # into the wall
    outer = inner + wall * nrm
    # Lip: half circle from the inner end to the outer end, bulging along the tangent.
    c, th = inner[-1] + 0.5 * wall * nrm[-1], np.linspace(0, pi, 61)[1:-1]
    lip = c - 0.5 * wall * (np.cos(th)[:, None] * nrm[-1] - np.sin(th)[:, None] * tan[-1])
    pieces = []
    if source:
        a0 = np.radians(p["a0"])
        rho = p["r0"] / np.sin(a0)
        zc = -p["r0"] / np.tan(a0)
        ph = np.linspace(0.0, a0, 200)
        pieces.append((np.stack([zc + rho * np.cos(ph), rho * np.sin(ph)], axis=1), SOURCE_TAG, h))
    pieces.append((inner, HORN_TAG, h))
    pieces.append((np.vstack([inner[-1], lip, outer[-1]]), OUTER_TAG, h))
    ro = outer[0]
    if source:
        zb = ro[0] - back
        rear = np.array([ro, [zb, ro[1]], [zb, 0.0]])
    else:
        rear = np.array([ro, inner[0]])  # flat annulus closing the wall at the bore
    pieces.append((np.vstack([outer[::-1], rear[1:]]), OUTER_TAG, h * outer_scale))
    nodes, seg_tags = [], []
    for pts, tag, hh in pieces:
        q = _resample(pts, hh)
        nodes.extend(q[1:] if nodes else q)
        seg_tags.extend([tag] * (len(q) - 1))
    return np.array(nodes), np.array(seg_tags)


def revolve(nodes: np.ndarray, seg_tags: np.ndarray, h: float, quarter: bool, closed_loop: bool = False):
    """Revolve a meridian about Z. Ring sizes follow the local radius so
    elements stay near h; adjacent rings are zipped by angle. `quarter`
    builds x >= 0, y >= 0 only (open on the symmetry planes)."""
    span = pi / 2 if quarter else 2 * pi
    verts, rings = [], []
    for z, r in nodes:
        if r < 1e-9:
            rings.append([len(verts)])
            verts.append((0.0, 0.0, z))
            continue
        n = max(1, ceil(r * span / h)) if quarter else 4 * max(1, ceil(r * pi / 2 / h))
        ang = np.linspace(0.0, span, n + 1)
        if not quarter:
            ang = ang[:-1]
        idx = list(range(len(verts), len(verts) + len(ang)))
        verts.extend((r * np.cos(a), r * np.sin(a), z) for a in ang)
        rings.append(idx)
    verts = np.array(verts)
    tris, tags = [], []
    pairs = list(zip(range(len(rings) - 1), range(1, len(rings))))
    seg = list(seg_tags)
    if closed_loop:
        pairs.append((len(rings) - 1, 0))
        seg = seg + [seg_tags[-1]]
    for (i, j), tag in zip(pairs, seg):
        A, B = rings[i], rings[j]
        out = _zip(A, B, quarter)
        tris.extend(out)
        tags.extend([tag] * len(out))
    return verts, np.array(tris, np.int64), np.array(tags, np.int64)


def _zip(A: list[int], B: list[int], quarter: bool) -> list[tuple[int, int, int]]:
    """Triangles between ring A and ring B (both ordered by angle)."""
    def frac(n, k):
        return k / (n - 1 if quarter else n)
    if len(A) == 1 or len(B) == 1:
        ring, apex, flip = (B, A[0], False) if len(A) == 1 else (A, B[0], True)
        m = len(ring)
        out = []
        for k in range(m - 1 if quarter else m):
            a, b = ring[k], ring[(k + 1) % m]
            out.append((apex, b, a) if not flip else (apex, a, b))
        return out
    na, nb = len(A), len(B)
    ea, eb = (na - 1, nb - 1) if quarter else (na, nb)
    i = j = 0
    out = []
    while i < ea or j < eb:
        if j >= eb or (i < ea and frac(na, i + 1) <= frac(nb, j + 1)):
            out.append((A[i], A[(i + 1) % na], B[j % nb]))
            i += 1
        else:
            out.append((A[i % na], B[(j + 1) % nb], B[j]))
            j += 1
    return out


def bem_body(p: dict = R130, h: float = 4.0, outer_scale: float = 1.0) -> dict:
    """BEM payload (same shape as `references.bem_mesh`), XY quarter, mm."""
    nodes, seg = meridian(p, h, outer_scale=outer_scale)
    fv, ff, _ = revolve(nodes, seg, h, quarter=False)
    v, f, tags = revolve(nodes, seg, h, quarter=True)
    if _signed_volume(fv, ff) < 0:
        f = f[:, ::-1]
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    src = tags == SOURCE_TAG
    assert (n[src, 2] > 0).all(), "source normals must face the mouth"
    e = np.stack([np.linalg.norm(v[f[:, k]] - v[f[:, (k + 1) % 3]], axis=1) for k in range(3)], axis=1).max(axis=1)
    a0 = np.radians(p["a0"])
    rho = p["r0"] / np.sin(a0)
    return {
        "units": "mm",
        "depth": float(v[:, 2].max()),
        "throat_radius": p["r0"],
        "source_area_mm2": 2 * pi * rho**2 * (1 - np.cos(a0)),
        "summary": {"symmetry": "xy", "triangles": len(f), "max_edge_mm": round(float(e.max()), 3),
                    "max_edge_mm_by_tag": {str(t): round(float(e[tags == t].max()), 3) for t in np.unique(tags)}},
        "mesh": {"vertices": v.tolist(), "triangles": f.tolist(), "tags": tags.tolist(), "symmetry": "xy"},
    }


def _signed_volume(v, f) -> float:
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def print_stl(path: Path, p: dict = R130, h: float = 1.5) -> None:
    """Watertight printable shell with an open throat bore."""
    import trimesh

    nodes, seg = meridian(p, h, source=False)
    v, f, _ = revolve(nodes, seg, h, quarter=False, closed_loop=True)
    # The loop's first and last nodes coincide (bore lip): merge them.
    t = trimesh.Trimesh(v, f, process=True)
    t.merge_vertices(digits_vertex=6)
    t.update_faces(t.nondegenerate_faces())
    t.remove_unreferenced_vertices()
    if t.volume < 0:
        t.invert()
    assert t.is_watertight, "print shell is not watertight"
    t.export(path)


if __name__ == "__main__":
    out = ROOT / ".context" / "rosse"
    out.mkdir(parents=True, exist_ok=True)
    x, y = rosse_profile(R130, np.linspace(0, 1, 2001))
    print(f"R-OSSE R130: depth {x.max():.2f} mm (mouth plane {x[-1]:.2f}), throat r {y[0]:.2f}, mouth r {y[-1]:.2f}")
    for h in (6.0, 4.0, 3.0):
        b = bem_body(R130, h)
        print(f"h={h}: {b['summary']}")
    print_stl(out / "rosse_r130.stl")
    print(f"wrote {out / 'rosse_r130.stl'}")
