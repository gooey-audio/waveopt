"""Waveguide search specs (scripts/search/specs) and the findings library renderer."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

SEARCH = Path(__file__).resolve().parents[2] / "scripts" / "search"
sys.path.insert(0, str(SEARCH))

from specs import wgs2, wgs3, wgs4  # noqa: E402


def mid_values(spec, build, fam, **over):
    vals = {k: lo + 0.5 * (hi - lo) for k, lo, hi in spec.COMMON_KNOBS + spec.BUILDS[build]["knobs"]
            + spec.FAMILIES[fam]["knobs"]}
    vals.update(over)
    return vals


def test_wgs3_front_knob_picks_style_and_size():
    flange = wgs3.build_design("fs", "EL", mid_values(wgs3, "fs", "EL", front=0.2, front_size=1.0))
    lip = wgs3.build_design("fs", "EL", mid_values(wgs3, "fs", "EL", front=0.8, front_size=1.0, depth_u=0.0))
    assert flange["faceplate"]["style"] == "flange" and flange["faceplate"]["margin"] == wgs3.MARGIN_RANGE[1]
    assert lip["faceplate"]["style"] == "roundover"
    # WaveOpt allows a lip radius of at most half the depth: the knob is clamped, not rejected.
    assert lip["faceplate"]["lip_radius"] == pytest.approx(min(wgs3.LIP_RANGE[1], 0.5 * lip["depth"]))
    for d in (flange, lip):
        assert d["rim"]["shape"] == "oval" and d["mount"]["mode"] == "free"
        assert d["print"]["base"]["kind"] == "none" and d["print"]["max_overhang_deg"] == 90


def test_wgs3_families_keep_both_mirror_planes():
    for fam in wgs3.FAMILIES:
        d = wgs3.build_design("fs", fam, mid_values(wgs3, "fs", fam))
        assert wgs3.symmetry_problems(d) == [], fam


def test_wgs3_flip_front_round_trips_style():
    d = wgs3.build_design("fs", "EL", mid_values(wgs3, "fs", "EL", front=0.2))
    alt = wgs3.flip_front(d)
    assert alt["faceplate"]["style"] == "roundover" and alt["rim"] == d["rim"] and alt["depth"] == d["depth"]
    assert wgs3.flip_front(alt)["faceplate"]["style"] == "flange"


def test_wgs3_mould_envelope_matches_built_quadrants():
    from waveopt_studio import geometry
    from waveopt_studio.mould import _print_pose, build_mould

    d = wgs3.build_design("fs", "EL", mid_values(wgs3, "fs", "EL", front=0.2, mouth_w=220.0, depth_u=0.1))
    chk = geometry.check(d)
    env = wgs3.mould_envelope(*chk["plate_size_mm"], chk["overall_depth_mm"])
    built = build_mould(d, "preview", split=4)
    for name, m in built["parts"]:
        b = _print_pose(name, m, built["seam"]).bounding_box()
        size = sorted([b[3] - b[0], b[4] - b[1]])
        want = env["core_mm"] if name.startswith("core") else env["quad_mm"]
        assert size[1] <= max(want[:2]) + 0.6, name  # the envelope never under-states a part
        assert b[5] - b[2] <= want[2] + 0.6, name


def test_wgs4_halves_envelope_matches_the_built_mould():
    from waveopt_studio import geometry
    from waveopt_studio.mould import _print_pose, build_mould

    seed = wgs4.SEEDS["EXR"][0]["values"]
    d = wgs4.build_design("fh", "EXR", seed)
    assert d["faceplate"]["style"] == "roundover" and d["faceplate"]["lip_taper_deg"] == 90
    assert d["print"]["driver"]["hole_style"] == "through" and d["print"]["driver"]["hole_depth"] == wgs4.FLANGE
    chk = geometry.check(d)
    env = wgs4.mould_envelope(*chk["plate_size_mm"], chk["overall_depth_mm"])
    assert env["fits"] and wgs4.reasons("fh", d, chk) == []
    built = build_mould(d, "preview", split=2)
    assert built["seam"] == "x"  # across the long axis: the other seam's ears would overrun the bed
    for name, m in built["parts"]:
        b = _print_pose(name, m, built["seam"]).bounding_box()
        want = env["core_mm"] if name == "core" else env["half_mm"]
        assert all(
            a <= w + 0.6 for a, w in zip(sorted([b[3] - b[0], b[4] - b[1]]), sorted(want[:2]))), name
        assert b[5] - b[2] <= want[2] + 0.6, name
    # A mouth too wide for halves is rejected.
    wide = wgs4.build_design("fh", "EXR", {**seed, "mouth_w": 215.0, "aspect": 1.0})
    assert any(r.startswith("mould") for r in wgs4.reasons("fh", wide, geometry.check(wide)))


def test_wgs2_spec_still_rejects_out_of_bounds_plates():
    d = wgs2.build_design("002", "RR", mid_values(wgs2, "002", "RR"))
    ok = {"plate_size_mm": [220.0, 160.0], "overall_depth_mm": 100.0}
    wide = {"plate_size_mm": [260.0, 160.0], "overall_depth_mm": 100.0}
    assert wgs2.reasons("002", d, ok) == []
    assert any(r.startswith("bounds") for r in wgs2.reasons("002", d, wide))


def test_library_thumbnail_is_a_transparent_square_png():
    from PIL import Image

    import library

    d = wgs3.build_design("fs", "EOP", mid_values(wgs3, "fs", "EOP"))
    im = Image.open(io.BytesIO(library.render(d, 64)))
    assert im.size == (64, 64) and im.mode == "RGBA"
    alpha = im.getchannel("A")
    assert alpha.getpixel((0, 0)) == 0 and alpha.getpixel((32, 32)) == 255
