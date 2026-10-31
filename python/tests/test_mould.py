"""TPU casting mould (waveopt_studio.mould, twin of api/_lib/mould.ts)."""

import io
import zipfile

import pytest

from waveopt_studio import geometry, mould


def _preset(prefix: str) -> dict:
    return next(p for p in geometry.presets() if p["name"].startswith(prefix))


def test_mould_fills_the_envelope_and_releases():
    # ES-800-like: deep and plain, every piece slides straight off on the y seam.
    built = mould.build_mould(_preset("ES-800"))
    parts, cast, envelope, rep = built["parts"], built["cast"], built["envelope"], built["report"]
    assert [n for n, _ in parts] == ["core", "half-R", "half-L"]
    assert built["seam"] == "y"
    for name, m in parts:
        assert "NoError" in str(m.status()), name
        assert rep["pieces"][name] == 1, name
        assert not rep["release"][name]["locked"], name

    # No two solids overlap, and together they fill the envelope less only the
    # bolt holes, nut pockets and vents.
    solids = [m for _, m in parts] + [cast]
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            assert (a ^ b).volume() < 1
    filled = solids[0] + solids[1] + solids[2] + solids[3]
    voids = envelope.volume() - filled.volume()
    assert 0 < voids < 0.01 * envelope.volume()

    assert abs(rep["concrete"]["volume_cm3"] - cast.volume() / 1000) < 1e-6
    assert rep["bolts"]["seam"]["count"] >= 4
    assert len(rep["holes_drill"]) == 4  # the driver inserts open on the rear face


def test_mould_casts_holes_vents_and_flags_undercuts():
    flat = mould.build_mould(_preset("Tritonia-like"))["report"]
    assert flat["holes_cast"] == 8
    assert flat["pour"]["vents"] > 4
    assert flat["pieces"]["core"] == 1  # pins fused to the slab

    # A dome tweeter's pocket is wider than the bore: the core cannot come out.
    dome = mould.build_mould(_preset("Dome tweeter"))["report"]
    assert dome["release"]["core"]["locked"]
    assert dome["release"]["core"]["undercut_cm3_per_mm"] > 1


def test_export_mould_zip():
    data, rep = mould.export_mould(_preset("Compact XS"), stem="xs")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = sorted(zf.namelist())
        assert names == sorted([f"xs-mould-{n}.stl" for n in ("core", "half-L", "half-R")] + ["xs-mould-README.txt"])
        assert "M5" in zf.read("xs-mould-README.txt").decode()
    for n in ("core", "half-L", "half-R"):
        assert rep["parts"][n]["valid"] and rep["parts"][n]["fits_bed"], n
    assert rep["split"] == 2


QUADS = [f"core-{i}" for i in range(1, 5)] + [f"quad-{i}" for i in range(1, 5)]
SIGNS = [(1, 1), (-1, 1), (-1, -1), (1, -1)]


def test_quadrant_mould_fills_the_envelope_and_releases():
    # The same ES-800-like body cut on both seams: four core quarters and four
    # shell quadrants, each one piece, each held down by two of its own bolts.
    built = mould.build_mould(_preset("ES-800"), split=4)
    parts, cast, envelope, rep = built["parts"], built["cast"], built["envelope"], built["report"]
    assert [n for n, _ in parts] == QUADS
    assert built["seam"] == "xy" and rep["split"] == 4
    for name, m in parts:
        assert "NoError" in str(m.status()), name
        assert rep["pieces"][name] == 1, name
        assert not rep["release"][name]["locked"], name

    solids = [m for _, m in parts] + [cast]
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            assert (a ^ b).volume() < 1
    filled = solids[0]
    for m in solids[1:]:
        filled = filled + m
    voids = envelope.volume() - filled.volume()
    assert 0 < voids < 0.01 * envelope.volume()

    assert rep["bolts"]["seam"]["count"] >= 8
    assert rep["bolts"]["base"]["count"] == 8
    for sx, sy in SIGNS:
        assert sum(1 for x, y in rep["bolts"]["base"]["sites"] if x * sx > 0 and y * sy > 0) == 2
    for i, (sx, sy) in enumerate(SIGNS):
        r = rep["release"][f"quad-{i + 1}"]
        assert r["pull"][0] * sx + r["pull"][1] * sy > 0  # outward
        assert r["overlap_5mm_cm3"] <= min(r["pulls_tried"].values()) + 1e-3
        assert rep["release"][f"core-{i + 1}"]["pull"] == [0.0, 0.0, 1.0]
    assert len(rep["holes_drill"]) == 4


def test_quadrants_fit_smaller_beds():
    # SEOS-like at the default 256 mm bed: the halves are too big, the quadrants fit.
    design = _preset("Elliptical shallow")
    design = {**design, "print": {**design["print"], "bed": [256, 256, 256]}}
    _, halves = mould.export_mould(design, stem="s")
    _, quads = mould.export_mould(design, stem="s", split=4)
    assert not all(p["fits_bed"] for p in halves["parts"].values())
    assert all(p["fits_bed"] and p["valid"] for p in quads["parts"].values())
    side = lambda rep: max(max(p["size_mm"][:2]) for p in rep["parts"].values())  # noqa: E731
    assert side(quads) < 0.75 * side(halves)


def test_quadrant_print_poses_need_no_supports():
    # Quadrants print rear face down: the cavity opens upward, the ears and seams
    # are vertical walls and the lip sits on a 45° collar. The only flat ceilings
    # left are the two nut wells under the lip (and the slab pockets on the core).
    import numpy as np

    built = mould.build_mould(_preset("Compact XS"), split=4)
    for name, m in built["parts"]:
        mesh = mould._print_pose(name, m, built["seam"]).to_mesh()
        v = np.asarray(mesh.vert_properties)[:, :3]
        t = np.asarray(mesh.tri_verts)
        a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        cross = np.cross(b - a, c - a)
        length = np.linalg.norm(cross, axis=1)
        nz = np.divide(cross[:, 2], length, out=np.zeros(len(t)), where=length > 1e-12)
        above = (a[:, 2] + b[:, 2] + c[:, 2]) / 3 > 0.5
        assert 0.5 * length[above & (nz < -0.999)].sum() < 500, name  # mm²


def test_export_quadrant_mould_zip():
    data, rep = mould.export_mould(_preset("Compact XS"), stem="xs", split=4)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert sorted(zf.namelist()) == sorted([f"xs-mould-{n}.stl" for n in QUADS] + ["xs-mould-README.txt"])
        text = zf.read("xs-mould-README.txt").decode()
    assert "(quadrants)" in text and "M5" in text and "quad-1 diagonal (+x +y)" in text
    for n in QUADS:
        assert rep["parts"][n]["valid"] and rep["parts"][n]["fits_bed"], n


def test_rolled_lip_has_no_mould():
    # The mould parts on the flat faceplate front.
    with pytest.raises(geometry.GeometryError, match="flat faceplate"):
        mould.build_mould(_preset("Free-standing round"))
