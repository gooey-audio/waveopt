"""Fabrication exchange. All part files share the horn mouth datum and use mm."""

import csv

import ezdxf
import numpy as np
import shapely as sh
import trimesh
from shapes import GAP, complete, geometry, rim, runs, vertical, whole

H = 32


def plans(spec):
    """Neutral surface contours (x, developed distance)."""
    family, deg, L, n, _p, W, r = spec[:7]
    if vertical(spec):
        for x, z, a, length in runs(spec):
            for sign in (1, -1):
                yield (
                    sh.box(-W / 2, 0, W / 2, length),
                    f"{sign * np.degrees(a):+.2f} deg from +Z",
                )
        return
    x = np.linspace(0, r, 9)
    u = x / r
    profile = (np.sqrt(0.45**2 + u * u) - 0.45) / (np.sqrt(1 + 0.45**2) - 0.45)
    for i in range(n):
        remark = f"{deg} deg from +Z"
        s = 21 + (L - 21) * profile
        if family == "Fold":
            s = 21 + (L - 21) * u**1.65
            remark = f"mitre at s={L / 2:g}, +/-{deg} degrees"
        if family == "Bow":
            remark = f"form on R={L / (np.radians(deg) * 0.82):.2f} center radius"
        if family == "Plume":
            s = 22 + (L - 22) * profile ** (1.55 - 0.95 * abs(2 * i / (n - 1) - 1))
        line = list(zip(x, s)) + ([(W / 2, 28)] if r < W / 2 else [])
        yield (
            sh.Polygon(
                [(-W / 2, 0), (W / 2, 0), *line[::-1], *[(-a, b) for a, b in line[1:]]]
            ),
            remark,
        )


def frame_parts(spec):
    fan = vertical(spec)
    bound, marks = rim(spec, H)
    if fan:

        def across(p):
            return sh.Polygon([(-x, z) for x, z in p.exterior.coords])

        bound = sh.union(bound, across(bound))
        marks.extend([across(m) for m in marks])
    else:
        # Cheek stays clear of the faceplate edge radius by mounting cleats inboard.
        assert spec[5] / 2 < 290
    return bound, marks


def mounts(spec):
    # (frame drill coordinate, baffle hole on the right/top half).
    if vertical(spec):
        return [((a, 17), (a, spec[5] / 2 + 12 + 17)) for a in (-105, 105)]
    n, p = spec[3:5]
    delta = round(np.tan(np.radians(spec[1])) * 10)
    return [
        ((a, 17), (spec[5] / 2 - 17, a))
        for a in (-(n - 2) * p / 2 + delta, (n - 2) * p / 2 + delta)
    ]


def extruded(poly, depth):
    return trimesh.creation.extrude_polygon(poly, depth, engine="triangle")


def frames(spec):
    bound, _ = frame_parts(spec)
    fan = vertical(spec)
    for sign in [-1, 1]:
        part = extruded(bound, 12)
        a, b, c = part.vertices.T.copy()
        d = sign * (c + spec[5] / 2)
        part.vertices = np.column_stack([a, d, b] if fan else [d, a, b])
        if part.volume < 0:
            part.invert()
        yield part


def hardware(spec):
    fan = vertical(spec)
    face = spec[5] / 2 + (12 if fan else 0)
    for (u, z), _ in mounts(spec):
        for sign in (-1, 1):
            angle = extruded(
                sh.Polygon([(0, 0), (26, 0), (26, 3), (3, 3), (3, 26), (0, 26)]), 16
            )
            a, b, c = angle.vertices.T.copy()
            d = sign * (face + (a if fan else -a))
            angle.vertices = np.column_stack(
                [u + c - 8, d, b] if fan else [d, u + c - 8, b]
            )
            if angle.volume < 0:
                angle.invert()
            yield angle


def blades(spec):
    for q in geometry(spec, H):
        m = complete(q, int(vertical(spec)))
        yield m
        if vertical(spec):
            other = m.copy()
            other.apply_scale([-1, 1, 1])
            yield other


def drawings(base, spec):
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    for layer, color in [
        ("CUT6", 5),
        ("CUT12", 3),
        ("LAYOUT", 2),
        ("MITRE", 1),
        ("DRILL", 6),
    ]:
        doc.layers.add(layer, color=color)
    space = doc.modelspace()

    def poly(p, layer, x, y):
        space.add_lwpolyline(
            [(a + x, b + y) for a, b in p.exterior.coords[:-1]],
            close=True,
            dxfattribs={"layer": layer},
        )

    bom = []

    def item(label, p, t, x, y, remark):
        poly(p, "CUT" + str(t), x, y)
        l, b, r, h = p.bounds
        space.add_text(label, height=6, dxfattribs={"layer": "LAYOUT"}).set_placement(
            (l + x, b + y - 11)
        )
        bom.append([label, t, round(r - l, 2), round(h - b, 2), remark])

    bound, marks = frame_parts(spec)
    dx = -bound.bounds[0]
    step = bound.bounds[3] + 28
    for j in range(2):
        item(f"Frame {j + 1}", bound, 12, dx, j * step, "mirror inside faces")
        for m in marks:
            poly(m, "LAYOUT", dx, j * step)
        for (u, z), _ in mounts(spec):
            assert bound.contains(sh.Point(u, z).buffer(4))
            if not vertical(spec):
                # Actual contact footprint of inboard cleats, inside the cheeks.
                assert not any(m.intersects(sh.box(u - 8, 4, u + 8, 26)) for m in marks)
            space.add_circle(
                (dx + u, z + j * step), 2.75, dxfattribs={"layer": "DRILL"}
            )
    y = 2 * step
    for j, (p, remark) in enumerate(plans(spec)):
        offset = (j % 2) * (spec[5] + 30) + spec[5] / 2
        item(f"Blade {j + 1:02}", p, 6, offset, y, remark)
        if spec[0] == "Fold":
            z = spec[2] / 2
            lines = p.intersection(sh.LineString([(-500, z), (500, z)]))
            for ln in sh.get_parts(lines):
                space.add_line(
                    (offset + ln.bounds[0], y + z),
                    (offset + ln.bounds[2], y + z),
                    dxfattribs={"layer": "MITRE"},
                )
        if j % 2:
            y += spec[2] + 28
    doc.saveas(base / "patterns.dxf")
    assert not ezdxf.readfile(base / "patterns.dxf").audit().has_errors
    with (base / "cut-list.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["piece", "stock_mm", "width_mm", "developed_extent_mm", "note"])
        w.writerows(bom)
        w.writerow(
            [
                "cleats x4",
                3,
                16,
                26,
                "26x26 equal angle, 5.5 holes at 17 from heel, centered across 16",
            ]
        )


def export(root, spec):
    base = root / spec[0]
    parts = base / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    m = whole(spec, H)
    file = base / "cassette.stl"
    m.export(file)
    re = trimesh.load_mesh(file)
    assert (
        re.is_volume
        and re.body_count == 1
        and re.nondegenerate_faces(height=1.0e-5).all()
    )
    total = 0
    for name, objs in [
        ("Blade", blades(spec)),
        ("Frame", frames(spec)),
        ("Cleat", hardware(spec)),
    ]:
        for j, part in enumerate(objs):
            assert part.is_volume
            if name != "Cleat":
                total += part.volume
            f = parts / f"{name}-{j + 1:02}.stl"
            part.export(f)
            assert trimesh.load_mesh(f).is_volume
    assert abs(total / m.volume - 1) < 0.00001, (total, m.volume)
    drawings(base, spec)
    print(spec, m.bounds, round(total / 1e6, 3))


def brackets(spec):
    # Removable U-free cantilevers, one at each post pair end.
    for y, d in [(-150, -1), (190 if spec[0] == "Fold" else 215, 1)]:
        for x in (-227, 227):
            m = extruded(
                sh.Polygon([(0, 0), (30, 0), (30, 4), (4, 4), (4, 100), (0, 100)]), 24
            )
            a, b, c = m.vertices.T.copy()
            m.vertices = np.column_stack([x + c - 12, y + d * a, b])
            if m.volume < 0:
                m.invert()
            yield m


def tie_export(root, spec):
    from spines import posts, union

    name, deg, L, _n, _p, W = spec
    base = root / name
    parts = base / "parts"
    parts.mkdir(exist_ok=True, parents=True)
    m = union(spec, H)
    m.export(base / "cassette.stl")
    loaded = trimesh.load_mesh(base / "cassette.stl")
    assert loaded.is_volume and loaded.body_count == 1
    sticks = list(posts(spec, H))
    blanks = [complete(q, 0) for q in geometry(spec, H)]
    cut = [trimesh.boolean.difference([b, *sticks], engine="manifold") for b in blanks]
    for typ, items in [("Post", sticks), ("Blade", cut), ("Cleat", brackets(spec))]:
        for i, part in enumerate(items):
            path = parts / f"{typ}-{i + 1:02}.stl"
            part.export(path)
            check = trimesh.load_mesh(path)
            assert check.is_volume and check.body_count == 1
            if typ == "Blade":
                assert check.euler_number == -6
    assert np.isclose(sum(a.volume for a in sticks + cut), m.volume, rtol=0.0001)
    doc = ezdxf.new("R2010", units=ezdxf.units.MM)
    for layer, color in [("CUT6", 5), ("LAYOUT", 2), ("MITRE", 1), ("POST_REF", 6)]:
        doc.layers.add(layer, color=color)
    space = doc.modelspace()
    bom = []
    for i, (poly, remark) in enumerate(plans((*spec, W / 2))):
        dx = (i % 2) * (W + 28) + W / 2
        dy = (i // 2) * (L + 28)
        label = f"Blade {i + 1:02}"
        space.add_lwpolyline(
            [(a + dx, b + dy) for a, b in poly.exterior.coords[:-1]],
            close=True,
            dxfattribs={"layer": "CUT6"},
        )
        space.add_text(label, height=6, dxfattribs={"layer": "LAYOUT"}).set_placement(
            (dx - 40, dy - 11)
        )
        bom.append([label, 6, W, L, remark])
        if name == "Fold":
            lines = poly.intersection(sh.LineString([(-W, L / 2), (W, L / 2)]))
            for ln in sh.get_parts(lines):
                space.add_line(
                    (dx + ln.bounds[0], dy + L / 2),
                    (dx + ln.bounds[2], dy + L / 2),
                    dxfattribs={"layer": "MITRE"},
                )
        for x in (-227, 227):
            for z in (34, 86):
                a = np.radians(deg)
                if name == "Bow":
                    R = L / (a * 0.82)
                    s = R * (a - np.arcsin(np.sin(a) - (z - GAP) / R))
                else:
                    s = (z - GAP) / np.cos(a)
                # Mark center only. Ports must be guided along global Y after forming.
                assert poly.contains(sh.Point(x, s))
                space.add_circle(
                    (dx + x, dy + s), 1.5, dxfattribs={"layer": "POST_REF"}
                )
    doc.saveas(base / "patterns.dxf")
    assert not ezdxf.readfile(base / "patterns.dxf").audit().has_errors
    with (base / "cut-list.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["piece", "stock_mm", "width_mm", "developed_extent_mm", "note"])
        w.writerows(bom)
        w.writerow(
            [
                "posts x4",
                8,
                8,
                340 if name == "Fold" else 365,
                "square bar, axial M4 taps at both ends",
            ]
        )
        w.writerow(
            [
                "cleats x4",
                4,
                24,
                100,
                "100x30 unequal angle, mounting layout in build notes",
            ]
        )
    print(name, m.bounds, m.volume)


TIES = [
    ("Plume", 39, 150, 6, 46, 500),
    ("Fold", 39, 150, 6, 46, 500),
    ("Bow", 48, 165, 6, 46, 500),
]
