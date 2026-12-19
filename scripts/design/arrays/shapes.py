"""Ruled surfaces of large loudspeaker lens cassettes. Mouth plane z = 0."""

import itertools

import numpy as np
import trimesh
from bench import SIZES, body

T = 6.0
GAP = 13.0


def bridge(a, b):
    i = j = 0
    while i < len(a) - 1 or j < len(b) - 1:
        if j == len(b) - 1 or (
            i < len(a) - 1 and (i + 0.5) / (len(a) - 1) < (j + 0.5) / (len(b) - 1)
        ):
            yield a[i], b[j], a[i + 1]
            i += 1
        else:
            yield a[i], b[j], b[j + 1]
            j += 1


def plate(xs, lengths, breaks, surface, h):
    """Mesh both skins on identical station grids. Omit the x=0 cut."""
    v = []
    triangles = []
    last = None
    old_ss, old_end = [], 0.0
    for x, end in zip(xs, lengths):
        stops = [0] + [s for s in breaks if 1.0e-6 < s < end - 1.0e-6] + [end]
        ss = [0.0]
        for a, b in itertools.pairwise(stops):
            ss.extend(np.linspace(a, b, max(1, round((b - a) / h)) + 1)[1:])
        now = []
        for sign in [-1, 1]:
            now.append(np.arange(len(v), len(v) + len(ss)))
            v.extend(surface(x, s, sign * T / 2) for s in ss)
        if last is not None:
            for side in [0, 1]:
                segments = [(last[side], now[side])]
                if breaks and min(end, old_end) >= breaks[0] - 1e-6:
                    ia = np.argmin(abs(np.array(old_ss) - breaks[0]))
                    ib = np.argmin(abs(np.array(ss) - breaks[0]))
                    segments = [
                        (last[side][: ia + 1], now[side][: ib + 1]),
                        (last[side][ia:], now[side][ib:]),
                    ]
                for left, right in segments:
                    for tri in bridge(left, right):
                        triangles.append(tri if side == 0 else tri[::-1])
            for i in [0, -1]:
                for tri in bridge([last[0][i], last[1][i]], [now[0][i], now[1][i]]):
                    triangles.append(tri if i == -1 else tri[::-1])
        last = now
        old_ss, old_end = ss, end
    triangles.extend(bridge(*last))
    return np.array(v), np.array(triangles)


def mirror(q, axis):
    v, f = q
    w = v.copy()
    w[:, axis] *= -1
    return np.vstack([v, w]), np.vstack([f, f[:, ::-1] + len(v)])


def complete(q, axis):
    m = trimesh.Trimesh(*mirror(q, axis))
    if m.volume < 0:
        m.invert()
    assert m.is_volume
    return m


def vertical(spec):
    return spec[0] in ["Fan", "Cascade"]


def runs(spec):
    name, deg, L, n, pitch, _W = spec[:6]
    for k in range(n // 2):
        a = np.radians(deg) * (k + 0.5) / (n / 2 - 0.5)
        x = pitch * (k + 0.5)
        if name == "Fan":
            yield x, GAP, a, L
        else:
            lead = a * spec[6] / 100
            yield x, GAP, lead, L * 0.45
            yield (
                x + (L * 0.45 + (spec[7] if len(spec) > 7 else 18)) * np.sin(lead),
                GAP + (L * 0.45 + (spec[7] if len(spec) > 7 else 18)) * np.cos(lead),
                a,
                L * 0.55,
            )


def geometry(spec, h):
    # family, tilt, outer developed length, count, pitch, width
    family, deg, L, n, pitch, W = spec[:6]
    slim = len(spec) > 6
    angle = np.radians(deg)
    sa, ca = np.sin(angle), np.cos(angle)
    if family == "Tandem":
        # Two disconnected vane packs joined by the side frames. Air gap between stages.
        for stage in [0, 1]:
            sub = ("Stage", deg, L * 0.5, n, pitch, W, spec[6])
            for v, f in geometry(sub, h):
                if stage:
                    v[:, 1] = sa * L * 0.5 - v[:, 1]
                    v[:, 2] += ca * L * 0.5 + 17
                    f = f[:, ::-1]
                yield v, f
        return
    if vertical(spec):
        for x0, z0, a, length in runs(spec):

            def fan(y, s, t, x0=x0, a=a, z0=z0):
                return (
                    x0 + s * np.sin(a) + t * np.cos(a),
                    y,
                    z0 + s * np.cos(a) - t * np.sin(a),
                )

            ys = np.linspace(0, W / 2, round(W / 2 / h) + 1)
            yield plate(ys, np.full_like(ys, length), [], fan, h)
        return
    # Use a fixed polygon for both mesh refinement and fabrication.
    X = W / 2
    cuts = np.linspace(0, X, 9)
    if family == "Crest":
        cuts = np.array([0, X * 0.21, X * 0.43, X * 0.7, X])
    u = cuts / X
    profile = (np.sqrt(0.45**2 + u**2) - 0.45) / (np.sqrt(1 + 0.45**2) - 0.45)
    if family == "Crest":
        profile = np.minimum(u / 0.70, 1)
    if family == "Ray":
        profile = 0.60 * profile + 0.40 * u
    if family == "Fold":
        profile = u**1.65
    for k in range(n):
        y0 = pitch * (k - (n - 1) / 2)
        lengths = 21 + (L - 21) * profile
        if family == "Plume":
            lengths = 22 + (L - 22) * profile ** (
                1.55 - 0.95 * abs(2 * k / (n - 1) - 1)
            )
        if slim:
            reach = spec[6]
            xx = np.r_[cuts * reach / X, X]
            lengths = np.r_[lengths, 28.0]
        else:
            xx = cuts

        def skin(x, s, t, y0=y0):
            dy = 0
            if family == "Crest":
                dy = 0.26 * (X - x)
            if family == "Ray":
                dy = 0.17 * (X - x)
                t *= np.sqrt(1 + (0.17 * ca) ** 2)
            if family == "Bow":
                R = L / (angle * 0.82)
                b = angle - s / R
                return (
                    x,
                    y0 + R * (np.cos(b) - ca) + t * np.cos(b),
                    GAP + R * (sa - np.sin(b)) - t * np.sin(b),
                )
            if family == "Fold":
                a = L * 0.5
                return x, y0 + sa * (a - abs(s - a)) + t / ca, GAP + ca * s
            return x, y0 + dy + sa * s + t * ca, GAP + ca * s - t * sa

        breaks = [L * 0.5] if family == "Fold" else []
        xs = [0.0]
        for x0, x1, l0, l1 in zip(xx, xx[1:], lengths, lengths[1:]):
            xs.extend(
                np.linspace(x0, x1, max(1, round(np.hypot(x1 - x0, l1 - l0) / h)) + 1)[
                    1:
                ]
            )
        if breaks:
            for i in range(1, len(xx)):
                if (lengths[i] - L / 2) * (lengths[i - 1] - L / 2) < 0:
                    xs.append(
                        xx[i - 1]
                        + (xx[i] - xx[i - 1])
                        * (L / 2 - lengths[i - 1])
                        / (lengths[i] - lengths[i - 1])
                    )
            xs = sorted(set(xs))
        yield plate(xs, np.interp(xs, xx, lengths), breaks, skin, h)


def attach(spec, tier, framed=False):
    b = body(tier)
    m = b["mesh"]
    v, f, t = map(np.array, [m["vertices"], m["triangles"], m["tags"]])
    fan = vertical(spec)
    if not fan:
        v, f = mirror((v, f), 1)
        half = trimesh.Trimesh(v, f)
        v, f = half.vertices, half.faces
        t = np.tile(t, 2)
        m["symmetry"] = "x"
    h = SIZES[tier][-1]
    for p, faces in [cassette(spec, h)] if framed else geometry(spec, h):
        if fan and not framed:
            faces = faces[:, ::-1]
        f = np.vstack([f, faces + len(v)])
        v = np.vstack([v, p])
        t = np.r_[t, np.full(len(faces), 31)]
    m.update(vertices=v.tolist(), triangles=f.tolist(), tags=t.tolist())
    return b


def rim(spec, h):
    """One rigid end frame, section in (y,z) or (x,z)."""
    import shapely as sh

    fan = vertical(spec)
    W = spec[5]
    axis = int(fan)
    outlines = []
    for v, f in geometry(spec, h):
        edge = v[np.isclose(v[:, axis], W / 2)][:, [1 - axis, 2]]
        u, l = np.split(edge, 2)
        outlines.append(sh.Polygon(np.vstack([u, l[::-1]])))
    span = sh.union_all(outlines)
    assert span.is_valid and abs(span.area - sum(o.area for o in outlines)) < 1.0e-4
    a, _b, c, d = span.bounds
    lo = 0 if fan else 5 * np.floor((a - 14) / 5)
    hi = 5 * np.ceil((c + 14) / 5)
    top = 5 * np.ceil((d + 10) / 5)
    # Rectangular stock with a clipped leading edge.
    corner = 10
    corners = [(lo, 4), (hi, 4), (hi, top - corner), (hi - corner, top)]
    corners += [(0, top)] if fan else [(lo + corner, top), (lo, top - corner)]
    bound = sh.Polygon(corners)
    if fan and len(spec) > 6:
        fingers = [o.buffer(6, join_style="mitre") for o in outlines]
        if spec[0] == "Cascade":
            segments = list(runs(spec))
            fingers = []
            for lead, exit_ in zip(segments[::2], segments[1::2]):
                x, z, a, L = exit_
                path = sh.LineString(
                    [lead[:2], (x, z), (x + L * np.sin(a), z + L * np.cos(a))]
                )
                fingers.append(path.buffer(9, cap_style="square", join_style="mitre"))
        rail = sh.box(0, 4, 5 * np.ceil((spec[4] * (spec[3] - 1) / 2 + 35) / 5), 30)
        bound = sh.orient_polygons(
            (sh.union_all([rail, *fingers]) & sh.box(0, 4, 1000, 1000)).simplify(0.01)
        )
        assert bound.geom_type == "Polygon" and not bound.interiors
    assert bound.contains(span)
    return bound, outlines


def cassette(spec, h):
    """One matched boundary including 12 mm end cheeks. Delete buried blade ends."""
    import shapely as sh
    import triangle

    fan = vertical(spec)
    axis = int(fan)
    X = spec[5] / 2
    bound, outlines = rim(spec, h)
    outer = sh.segmentize(bound, h).exterior
    chunks = []
    for p, faces in geometry(spec, h):
        faces = faces[~np.all(np.isclose(p[faces, axis], X), axis=1)]
        chunks.append((p, faces[:, ::-1] if fan else faces))

    def xyz(q, r):
        return np.insert(q, axis, r, axis=1)

    contour = np.array(outer.coords[:-1])
    for inner in [True, False]:
        pts, lines, holes = [], [], []
        for ring in [outer] + ([o.exterior for o in outlines] if inner else []):
            first = len(pts)
            pts.extend(ring.coords[:-1])
            lines.extend((i, i + 1) for i in range(first, len(pts) - 1))
            lines.append((len(pts) - 1, first))
            if first:
                holes.append(sh.Polygon(ring).representative_point().coords[0])
        data = {"vertices": pts, "segments": lines}
        if holes:
            data["holes"] = holes
        # No additional edge nodes permitted on the shared blade/cheek seams.
        r = triangle.triangulate(data, f"pYYQa{0.50 * h * h:.4f}")
        tris = r["triangles"]
        chunks.append(
            (
                xyz(r["vertices"], X if inner else X + 12),
                tris[:, ::-1] if inner != fan else tris,
            )
        )
    m = len(contour)
    side = []
    for i in range(m):
        j = (i + 1) % m
        if fan and max(contour[i, 0], contour[j, 0]) == 0:
            continue
        side.extend([(i, j, j + m), (i, j + m, i + m)])
    faces = np.array(side)
    chunks.append(
        (
            np.vstack([xyz(contour, X), xyz(contour, X + 12)]),
            faces[:, ::-1] if fan else faces,
        )
    )
    v, f = [], []
    for p, t in chunks:
        f.extend(t + len(v))
        v.extend(p)
    q = trimesh.Trimesh(v, f)
    return q.vertices, q.faces


def whole(spec, h):
    q = mirror(cassette(spec, h), 0)
    if vertical(spec):
        q = mirror(q, 1)
    m = trimesh.Trimesh(*q)
    assert m.is_volume and m.body_count == 1, (
        m.is_winding_consistent,
        m.is_watertight,
        m.volume,
    )
    return m
