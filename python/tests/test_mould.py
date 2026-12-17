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


def test_halves_take_the_seam_that_fits_the_bed():
    # ES-800-like releases best on the y seam, but its ears then stand out
    # along the long axis (364 mm). On a 330 mm bed only the x seam fits, so
    # the halves split there instead.
    design = _preset("ES-800")
    design["print"]["bed"] = [330, 330, 330]
    built = mould.build_mould(design)
    assert built["seam"] == "x"
    for name, m in built["parts"]:
        b = mould._print_pose(name, m, built["seam"]).bounding_box()
        size = [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
        assert max(size) <= 330, (name, size)


@pytest.mark.parametrize("split", [2, 4])
def test_rolled_lip_parts_at_its_widest_point(split):
    # No flat front to part on: the shell meets the core at the lip's widest
    # point and the core's slab moulds the lip's front.
    built = mould.build_mould(_preset("Free-standing round"), split=split)
    parts, cast, envelope, rep = built["parts"], built["cast"], built["envelope"], built["report"]
    assert len(parts) == (3 if split == 2 else 8)
    for name, m in parts:
        assert rep["pieces"][name] == 1, name
        assert not rep["release"][name]["locked"], name
    z_front = mould._bbox(cast)[1][2]
    lip = rep["parting"]
    assert lip["rolled_lip"] and 1 < lip["below_front_mm"] < 45
    for name, m in parts:
        if not name.startswith("core"):
            assert mould._bbox(m)[1][2] <= lip["z_mm"] + 1e-3, name
    assert abs(lip["z_mm"] + lip["below_front_mm"] - z_front) < 1e-6

    solids = [m for _, m in parts] + [cast]
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            assert (a ^ b).volume() < 1
    filled = solids[0]
    for m in solids[1:]:
        filled = filled + m
    # Bolt holes, nut pockets and the counterbores, deeper through the thick
    # slab, on a small mould.
    assert 0 < envelope.volume() - filled.volume() < 0.02 * envelope.volume()
    assert "widest point" in mould.readme("s", rep)


def test_cradle_stand_gets_a_one_piece_cup():
    # The stand casts upside down in one TPU cup: cup and cast fill the cup's
    # outline to the brim, the cast lifts straight out and the screw holes are
    # cast in. Halves and quadrants both carry it.
    import numpy as np

    from waveopt_studio import export

    design = _preset("Round deep · cradle stand")
    built = mould.build_mould(design)
    assert [n for n, _, _ in built["extras"]] == ["stand"]
    _, cup, cast = built["extras"][0]
    r = built["report"]["extras"]["stand"]
    assert "NoError" in str(cup.status())
    assert r["pieces"] == 1 and not r["release"]["locked"]
    assert r["release"]["overlap_5mm_cm3"] < 1e-3
    assert (cup ^ cast).volume() < 1

    # Nothing but cup and cast inside the cup's outline, up to the brim.
    lo, hi = np.asarray(cup.bounding_box()[:3]), np.asarray(cup.bounding_box()[3:])
    assert lo[2] == pytest.approx(0.0, abs=1e-6)
    assert np.asarray(cast.bounding_box())[5] == pytest.approx(hi[2], abs=1e-6)
    assert np.asarray(cast.bounding_box())[2] == pytest.approx(mould.CUP["floor"], abs=1e-6)
    outer = mould._outline(cast).offset(mould.CUP["wall"], mould._m3d().JoinType.Round).extrude(hi[2])
    assert abs(outer.volume() - (cup + cast).volume()) < 1

    upright = export.build_part(geometry.print_body(design, "preview")["parts"][0])
    assert cast.volume() == pytest.approx(upright.volume(), rel=1e-6)
    screws = design["print"]["base"].get("stand", {}).get("screw_count", 2)
    assert r["holes_cast"] == screws
    assert r["concrete"]["kg"] == pytest.approx(cast.volume() / 1000 * mould.CONCRETE_G_CM3 / 1000)
    assert r["thinnest_mm"] <= r["fill_height_mm"]

    for split, n in ((2, 3), (4, 8)):
        data, rep = mould.export_mould(design, stem="s", split=split)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            assert "s-mould-stand.stl" in zf.namelist()
            assert len(zf.namelist()) == n + 2
            text = zf.read("s-mould-README.txt").decode()
        assert "Cradle stand mould" in text and "s-mould-stand.stl" in text
        assert rep["parts"]["stand"]["valid"] and rep["parts"]["stand"]["fits_bed"]
        assert rep["parts"]["stand"]["genus"] == 0  # pins, no through holes


def test_thin_stand_is_flagged_and_bodies_without_a_stand_have_no_cup():
    import copy

    design = copy.deepcopy(_preset("Round deep · cradle stand"))
    design["print"]["base"].setdefault("stand", {})["foot_thickness"] = 6.0
    r = mould.build_mould(design)["report"]["extras"]["stand"]
    assert r["thin"] and r["thinnest_mm"] == pytest.approx(6.0, abs=0.01)
    assert "Thin concrete" in mould.readme("s", mould.build_mould(design)["report"])

    built = mould.build_mould(_preset("Compact XS"))
    assert built["extras"] == [] and "extras" not in built["report"]


def test_rolled_lip_with_a_stand_exports_the_body_mould_and_the_stand_cup():
    import copy

    design = copy.deepcopy(_preset("Round deep · cradle stand"))
    design["faceplate"]["style"] = "roundover"
    data, rep = mould.export_mould(design, stem="s", split=2)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = sorted(zf.namelist())
        text = zf.read("s-mould-README.txt").decode()
    assert names == sorted(f"s-mould-{n}" for n in ("core.stl", "half-R.stl", "half-L.stl", "stand.stl", "README.txt"))
    assert "widest point" in text and "Cradle stand mould" in text
    assert all(p["valid"] for p in rep["parts"].values())
    assert not any(r["locked"] for r in rep["release"].values())


BOX_PARTS = ["core", "bridge"] + [f"quad-{i}" for i in range(1, 5)]


def _box_design(prefix: str, step: float = 0.0) -> dict:
    """A preset carved into a box, with a front step `step` mm wider all round."""
    import copy

    d = copy.deepcopy(_preset(prefix))
    base = d["print"]["base"]
    base["kind"] = "box"
    d["faceplate"]["style"] = "flange"
    if step:
        w, h = geometry.check(d)["plate_size_mm"]
        base.update(step_width=w + 2 * step, step_height=h + 2 * step, step_depth=6.0, step_corner_radius=8.0)
    return d


def _down_faces_mm2(m) -> float:
    """Area facing straight down above the bed (needs support)."""
    import numpy as np

    mesh = m.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    length = np.linalg.norm(cross, axis=1)
    nz = np.divide(cross[:, 2], length, out=np.zeros(len(t)), where=length > 1e-12)
    above = (a[:, 2] + b[:, 2] + c[:, 2]) / 3 > 0.5
    return float(0.5 * length[above & (nz < -0.999)].sum())


@pytest.mark.parametrize("split", [2, 4])
def test_box_takes_the_open_top_mould(split):
    # A box is a prism: four wall quadrants and a core on a board, a bridge on
    # top (split=4 quarters the core too). Walls, core and cast fill the block
    # up to the fill line less only bolt holes, keys, vents and the groove.
    built = mould.build_mould(_box_design("Biradial · box"), split=split)
    parts, cast, rep = built["parts"], built["cast"], built["report"]
    cores = ["core"] if split == 2 else [f"core-{i}" for i in range(1, 5)]
    assert [n for n, _ in parts] == cores + BOX_PARTS[1:]
    assert rep["split"] == "box" and not rep["box"]["puck"]
    for name, m in parts:
        assert "NoError" in str(m.status()), name
        assert rep["pieces"][name] == 1, name
        assert not rep["release"][name]["locked"], name
    solids = [m for _, m in parts] + [cast]
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            assert (a ^ b).volume() < 1
    lo, hi = mould._bbox(cast)
    elo, ehi = mould._bbox(built["envelope"])
    block = mould._box(elo[0], ehi[0], elo[1], ehi[1], lo[2], hi[2])
    filled = mould._union(solids) ^ block
    assert 0 < block.volume() - filled.volume() < 0.01 * block.volume()
    # The bridge and core stems reach above the fill line, the walls by `lift`.
    assert abs(elo[2] - (lo[2] - mould.BOX["lift"])) < 1e-6
    assert rep["pour"]["fill_height_mm"] == pytest.approx(hi[2] - lo[2])


def test_stepped_dome_box_hangs_the_pocket_puck_from_the_bridge():
    # A dome tweeter's pocket locks a one-piece core (see above); in a box mould
    # the puck rides on the bridge, so everything comes straight off. The
    # step's back is a flat ceiling under the walls: it gets vents.
    import copy

    d = _box_design("Dome tweeter", step=20.0)
    built = mould.build_mould(d)
    rep = built["report"]
    assert rep["box"]["puck"]
    assert not any(r["locked"] for r in rep["release"].values()), rep["release"]
    assert rep["pour"]["vents"] > 4
    names = dict(built["parts"])
    tw = d["print"]["tweeter"]
    r_pocket = (tw["faceplate_diameter"] + 2 * tw["clearance"]) / 2
    blo, bhi = mould._bbox(names["bridge"])
    assert bhi[0] - blo[0] >= 2 * r_pocket - 0.5
    # Without the step only the pocket ceiling, under the puck, is vented.
    flat = mould.build_mould(_box_design("Dome tweeter"))["report"]
    assert 0 < flat["pour"]["vents"] < rep["pour"]["vents"]
    assert flat["pour"]["ceiling_area_cm2"] < rep["pour"]["ceiling_area_cm2"]
    assert copy.deepcopy(d) == d


def test_export_box_mould_zip_prints_without_supports():
    d = _box_design("Dome tweeter", step=20.0)
    data, rep = mould.export_mould(d, stem="b")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert sorted(zf.namelist()) == sorted([f"b-mould-{n}.stl" for n in BOX_PARTS] + ["b-mould-README.txt"])
        text = zf.read("b-mould-README.txt").decode()
    assert "Open-top" in text and "fill line" in text and "puck" in text
    built = mould.build_mould(d)
    for name, m in built["parts"]:
        assert rep["parts"][name]["valid"] and rep["parts"][name]["fits_bed"], name
        assert _down_faces_mm2(mould._print_pose(name, m, built["seam"])) < 500, name


@pytest.mark.parametrize("prefix,step", [("Biradial · box", 0.0), ("Dome tweeter", 20.0)])
def test_box_core_quarters_key_back_into_the_whole_core(prefix, step):
    # split=4 cuts the box mould's core on both seams for small beds. The keyed
    # quarters fill exactly the one-piece core (less only the key clearance),
    # each has a bump and a socket on each of its seam faces, and the walls
    # and bridge are unchanged.
    d = _box_design(prefix, step)
    whole = mould.build_mould(d, split=2)
    quart = mould.build_mould(d, split=4)
    names = [n for n, _ in quart["parts"]]
    assert names == [f"core-{i}" for i in range(1, 5)] + BOX_PARTS[1:]
    rep = quart["report"]
    assert rep["box"]["core_split"] == 4 and whole["report"]["box"]["core_split"] == 1
    assert rep["keys"]["core"] >= 4 and rep["keys"]["core"] % 4 == 0
    core = dict(whole["parts"])["core"]
    cores = [m for n, m in quart["parts"] if n.startswith("core-")]
    for i, m in enumerate(cores):
        assert rep["pieces"][f"core-{i + 1}"] == 1
        assert not rep["release"][f"core-{i + 1}"]["locked"]
        assert (m ^ quart["cast"]).volume() < 1  # the keys stay inside the plug
        for other in cores[i + 1 :]:
            assert (m ^ other).volume() < 1
    joined = mould._union(cores)
    sockets = rep["keys"]["core"] * 4 / 3 * 3.14159 * ((3.3) ** 3 - 3.0**3)
    assert abs(core.volume() - joined.volume()) < sockets + 1
    assert (core - joined).volume() < sockets + 1
    for name in ("bridge", "quad-1"):
        assert abs(dict(whole["parts"])[name].volume() - dict(quart["parts"])[name].volume()) < 1e-6


def _pegged(d: dict) -> dict:
    """The 004 Soma Sonus seat: bare tweeter epoxied on, pegs in its old faceplate holes."""
    d["throat"]["diameter"] = 33.0
    d["print"]["tweeter"].update(
        seat="pegs", land=0.5, lip_height=0.5, lip_diameter=38.1, relief_diameter=76.0, dome_diameter=33.0,
        screw_count=4, screw_circle=52.7, screw_diameter=4.3, screw_depth=5.0, screw_angle_deg=0.0,
    )
    return d


@pytest.mark.parametrize("split", [2, 4])
def test_box_mould_casts_a_pegged_tweeter_seat(split):
    # A pegged tweeter's relief and peg sockets open on the rear face (the
    # free surface): the bridge carries the relief puck and pins that cast
    # the sockets in, so nothing is drilled and every part comes straight off.
    d = _pegged(_box_design("Dome tweeter", step=20.0))
    built = mould.build_mould(d, split=split)
    rep, cast = built["report"], built["cast"]
    assert rep["holes_cast"] == 4 and rep["holes_drill"] == []
    assert not any(r["locked"] for r in rep["release"].values()), rep["release"]
    solids = [m for _, m in built["parts"]] + [cast]
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            assert (a ^ b).volume() < 1
    # The cast is the body less exactly the four sockets.
    from waveopt_studio.export import build_body

    body, _ = build_body(d, "preview")
    socket = 3.14159 * (4.3 / 2) ** 2 * 5.0
    assert abs(body.volume() - cast.volume() - 4 * socket) < 0.05 * 4 * socket
