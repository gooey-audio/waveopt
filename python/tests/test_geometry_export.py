import copy
import struct

import numpy as np
import pytest

from waveopt_studio import export, geometry


def preset(name_prefix):
    return next(p for p in geometry.presets() if p["name"].startswith(name_prefix))


def test_presets_and_check():
    ps = geometry.presets()
    assert len(ps) >= 6
    rep = geometry.check(ps[0])
    assert rep["symmetry"] in ("xy", "x", "off")


@pytest.mark.parametrize("name", ["Tritonia", "Round", "Six-petal", "Vortex", "Dome tweeter", "Free-standing round"])
def test_stl_export_is_watertight_with_holes(name):
    d = preset(name)
    data, rep = export.export_stl(d, tier="quick")
    n = struct.unpack("<I", data[80:84])[0]
    assert len(data) == 84 + 50 * n
    assert rep["watertight"]
    # Driver + faceplate holes add one handle each to the throat-bore torus
    # (blind holes don't change genus).
    # A rolled lip has no faceplate, so no faceplate holes.
    n_through = 0 if d["faceplate"].get("style") == "roundover" else d["faceplate"]["hole_count"]
    assert rep["genus"] == 1 + n_through
    assert rep["final_volume_cm3"] < rep["volume_cm3"]


def test_bem_mesh_payload():
    d = preset("Tritonia")
    bem = geometry.bem_mesh(d, "quick")
    assert bem["summary"]["closed"]
    assert bem["mesh"]["symmetry"] == "xy"
    tags = np.asarray(bem["mesh"]["tags"])
    assert (tags == 2).sum() > 0


def test_dome_tweeter_mount_payloads():
    d = preset("Dome tweeter")
    tw = d["print"]["tweeter"]
    bem = geometry.bem_mesh(d, "quick")
    assert bem["summary"]["closed"]
    assert bem["source_radius"] == pytest.approx(tw["dome_diameter"] / 2)
    pb = geometry.print_body(d, "quick")
    assert sum(1 for h in pb["holes"] if h["kind"] == "tweeter") == tw["screw_count"]
    assert not any(h["kind"] == "driver" for h in pb["holes"])
    rep = pb["report"]
    assert rep["size_mm"][2] == pytest.approx(d["depth"] + tw["pocket_depth"] + tw["land"])


@pytest.mark.parametrize("kind", ["flat", "plinth", "legs"])
@pytest.mark.parametrize("name", ["Tritonia-like", "Round OS", "Vortex", "Dome tweeter", "Free-standing round"])
def test_base_keeps_the_body_one_void_free_piece(name, kind):
    # Without faceplate holes the print body is a torus (the bore; the
    # driver holes are blind): genus 1. A base that trapped air, tunnelled
    # under the body or broke off a piece would change that.
    d = copy.deepcopy(preset(name))
    d["faceplate"]["hole_count"] = 0
    d["print"]["base"] = {"kind": kind}
    solid, pb = export.build_solid(d)
    assert pb["report"]["base"] == kind
    assert (kind == "legs") == bool(pb["cuts"])
    assert solid.genus() == 1
    assert len(solid.decompose()) == 1
    # The underside reaches the floor: the faceplate's bottom edge, or the
    # rolled lip's lowest point.
    lo = solid.bounding_box()[1]
    if d["faceplate"].get("style") == "roundover":
        # The lip's mesh sits a chord's sag inside its analytic extent.
        plate_bottom, tol = -geometry.check(d)["plate_size_mm"][1] / 2, 0.05
    else:
        plate_bottom, tol = min(v[1] for v in pb["mesh"]["vertices"] if abs(v[2] - d["depth"]) < 1e-6), 1e-3
    assert lo <= plate_bottom + tol


@pytest.mark.parametrize("name", ["Tritonia-like", "Round OS", "Biradial · box"])
def test_box_is_one_solid_block(name):
    d = copy.deepcopy(preset(name))
    d["print"]["base"] = {**d["print"].get("base", {}), "kind": "box"}
    solid, pb = export.build_solid(d)
    assert pb["report"]["watertight"]
    assert not any(h["kind"] == "faceplate" for h in pb["holes"])
    assert len(solid.decompose()) == 1
    assert solid.genus() == 1  # the bore; driver holes are blind
    lo, hi = np.asarray(solid.bounding_box()[:3]), np.asarray(solid.bounding_box()[3:])
    assert lo[1] == pytest.approx(-pb["report"]["axis_height_mm"], abs=1e-3)
    assert hi[2] == pytest.approx(d["depth"], abs=1e-3)


def test_stand_kit_zip_has_a_drilled_stand_on_the_bed():
    import io
    import zipfile

    d = copy.deepcopy(preset("Round deep · cradle stand"))
    data, rep = export.export_stl(d, tier="quick", stem="s")
    files = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert sorted(files) == ["s-stand.stl", "s.stl"]
    st = rep["extras"]["stand"]
    screws = d["print"]["base"].get("stand", {}).get("screw_count", 2)
    assert st["pieces"] == 1 and st["genus"] == screws
    pb = geometry.print_body(d, "quick")
    solid = export.build_part(pb["parts"][0])
    assert solid.bounding_box()[2] == pytest.approx(0.0, abs=1e-3)
    # Standing on the bed it is as tall as the saddle needs (axis height minus the driver radius plus the lip).
    assert st["size_mm"][2] < rep["axis_height_mm"]


def test_brackets_kit_has_drawings():
    import io
    import zipfile

    d = copy.deepcopy(preset("Tritonia-like"))
    d["print"]["base"] = {"kind": "brackets"}
    data, rep = export.export_stl(d, tier="quick", stem="b")
    z = zipfile.ZipFile(io.BytesIO(data))
    assert sorted(z.namelist()) == ["b-brackets.dxf", "b-brackets.svg", "b.stl"]
    assert z.read("b-brackets.svg").startswith(b"<svg")
    assert len(rep["extras"]["brackets"]["patterns"]) == 2


def test_slim_shell_body_rear_is_the_driver_boss():
    d = copy.deepcopy(preset("Tritonia-like"))
    drv = d["print"]["driver"]
    assert d["print"]["max_overhang_deg"] == 90 and drv["bolt_count"] == 4 and drv["angle_deg"] == 45
    boss = drv["bolt_circle"] + drv["hole_diameter"] + 2 * d["print"]["wall"]
    rep = geometry.print_body(d)["report"]
    assert all(abs(w - boss) < 1.0 for w in rep["rear_footprint_mm"])
    d["print"]["max_overhang_deg"] = 45
    assert geometry.print_body(d)["report"]["volume_cm3"] > rep["volume_cm3"]
