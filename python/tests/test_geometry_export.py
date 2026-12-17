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


@pytest.mark.parametrize("name", ["Round OS", "C4 · Cross Ribs"])
def test_print_tier_stl_export_is_watertight(name):
    d = preset(name)
    _, coarse = export.export_stl(d, tier="preview")
    data, rep = export.export_stl(d, tier="print")
    assert len(data) == 84 + 50 * struct.unpack("<I", data[80:84])[0]
    assert rep["tier"] == "print" and rep["watertight"]
    assert rep["genus"] == coarse["genus"]
    assert rep["triangles"] > 5 * coarse["triangles"]
    assert rep["final_volume_cm3"] == pytest.approx(coarse["final_volume_cm3"], rel=0.01)


def test_printed_thread_driver_holes():
    d = copy.deepcopy(preset("Tritonia"))
    _, insert = export.export_stl(d, tier="quick")
    d["print"]["driver"]["hole_style"] = "thread"
    data, rep = export.export_stl(d, tier="quick")
    assert rep["watertight"]
    # The threads are blind like the insert holes, so the genus holds.
    assert rep["genus"] == insert["genus"]
    h = next(h for h in geometry.print_body(d, "quick")["holes"] if h["kind"] == "driver")
    major, pitch = h["thread"]
    assert (major, pitch) == pytest.approx((6.3, 1.0))
    height = h["z1"] - h["z0"]
    vol = export._hole_solid(h).volume()
    assert np.pi / 4 * h["diameter"] ** 2 * height < vol < np.pi / 4 * major**2 * height + 20
    # Same right-hand twist as the TypeScript cutter: a quarter pitch up turns
    # the deepest groove +90°.
    thread = export.thread_solid(h["diameter"], major, pitch, 4 * pitch)

    def peak(z):
        pts = np.concatenate([np.asarray(p) for p in thread.slice(z).to_polygons()])
        x, y = pts[np.argmax(np.hypot(pts[:, 0], pts[:, 1]))]
        return np.arctan2(y, x)

    turn = (peak(1.25 * pitch) - peak(pitch) + 3 * np.pi) % (2 * np.pi) - np.pi
    assert turn == pytest.approx(np.pi / 2, abs=0.1)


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


def test_phase_plug_ships_as_its_own_stl_and_shrinks_the_driven_area():
    import io
    import zipfile

    from waveopt_studio import jobs

    d = preset("Dome tweeter round 150 · phase plug")
    data, rep = export.export_stl(d, tier="quick", stem="tw")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert sorted(zf.namelist()) == ["tw-plug.stl", "tw.stl"]
    plug = rep["extras"]["plug"]
    assert plug["genus"] == 0
    pp = d["phase_plug"]
    # Ø16 body standing on the dome, up to its tip 8 mm in front of the throat.
    assert plug["size_mm"][0] == pytest.approx(pp["diameter"], abs=0.5)  # faceted
    tw = d["print"]["tweeter"]
    a, h, rp = 0.5 * tw["dome_diameter"], tw["dome_height"], 0.5 * pp["diameter"]
    rs = (a * a + h * h) / (2 * h)
    z_base = -tw["land"] - tw["dome_recess"] + h - rs + np.sqrt(rs * rs - rp * rp)
    assert plug["size_mm"][2] == pytest.approx(pp["length"] - z_base, abs=1e-3)
    # The throat impedance is normalised by the ring left around the plug.
    bem = geometry.bem_mesh(d, "quick")
    a, rp = bem["source_radius"], 0.5 * pp["diameter"]
    assert jobs.bem_source_area_m2(bem) == pytest.approx(np.pi * (a * a - rp * rp) * 1e-6)
    # Without a plug: the plain dome base, and a single STL.
    plain = preset("Dome tweeter round 150")
    assert "phase_plug" not in plain
    assert jobs.bem_source_area_m2(geometry.bem_mesh(plain, "quick")) == pytest.approx(np.pi * a * a * 1e-6)
    data, rep = export.export_stl(plain, tier="quick")
    assert "extras" not in rep
