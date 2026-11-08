"""Waveguide search specs (scripts/search/specs) and the findings library renderer."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

SEARCH = Path(__file__).resolve().parents[2] / "scripts" / "search"
sys.path.insert(0, str(SEARCH))

from specs import wgs2, wgs3  # noqa: E402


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


# ---------------------------------------------------------------- ebs1 (enclosure search, M8)

from specs import ebs1  # noqa: E402

ROOT = SEARCH.parents[1]
RELEASE = ROOT / "target" / "release"


def ebs1_values(fam, **over):
    vals = mid_values(ebs1, "w2", fam)
    if "port_y_u" in vals:
        vals["port_y_u"] = 0.15  # a rear port at mid height would meet the middle tie brace
    vals.update(over)
    return vals


def ebs1_valid(fam, vals):
    from waveopt_studio import geometry, vibroacoustics

    d = ebs1.build_design("w2", fam, vals)
    assert geometry.enclosure_check(d) == [], fam
    assert ebs1.reasons("w2", d, vals) == [], fam
    st = {**(d.get("structure") or {}), **vibroacoustics.SEARCH_STRUCTURE}
    vibroacoustics.validate({**d, "structure": st})
    return d


@pytest.mark.parametrize("fam", list(ebs1.FAMILIES))
def test_ebs1_mid_designs_sync_validate_and_solve(fam):
    from waveopt_studio import enclosure_score, geometry

    vals = ebs1_values(fam)
    d = ebs1_valid(fam, vals)
    c, b = d["cabinet"], d["box"]
    assert (c["width"], c["height"], c["depth"]) == pytest.approx((260.0, 825.0, 335.0))
    assert b["type"] == ("closed" if fam == "C2" else "vented") and b["vb"] >= ebs1.MIN_VB_L
    # Synced: a second sync changes nothing, and the vented port length comes from Fb.
    again = geometry.enclosure_sync(d)
    assert again["box"]["vb"] == pytest.approx(b["vb"], rel=1e-12)
    if b["type"] == "vented":
        assert b["fb"] is None and b["port"]["length"] <= c["depth"] - 2 * c["wall"] - ebs1.INNER_DEPTH_MARGIN
    top = 0.5 * c["height"] - vals["driver_top"]
    assert [s["y"] for s in d["drivers"]] == pytest.approx([top, top - vals["driver_gap"]])
    assert [s["x"] for s in d["drivers"]] == [0.0, 0.0]
    lem = geometry.lem_solve(d, nonlinear={"drive_v": ebs1.NL_DRIVE_V})
    assert lem["derived"]["n_drivers"] == 2 and len(lem["drivers"]) == 2
    assert lem["nonlinear"]["drive_v"] == ebs1.NL_DRIVE_V
    sc = enclosure_score.score_lem(lem, design=d, scorer=ebs1.SCORER, target=ebs1.TARGET, drive_v=ebs1.NL_DRIVE_V)
    assert sc["score"] is not None and sc["figures"]["target_error_db"] is not None
    assert set(sc["scores"]) == {"flat", "preference"}


@pytest.mark.parametrize("fam", list(ebs1.FAMILIES))
def test_ebs1_categorical_ends(fam):
    from waveopt_studio.explore import get

    names = [k for k, _, _ in ebs1.COMMON_KNOBS + ebs1.FAMILIES[fam]["knobs"] if k in ebs1.CATEGORICAL]
    assert names
    for name in names:
        opts = ebs1.CATEGORICAL[name]
        for u, want in ((0.0, opts[0]), (0.999, opts[-1])):
            # A deeper box than the mid point, so one 70 mm port tuned to 38 Hz fits too.
            d = ebs1_valid(fam, ebs1_values(fam, **{name: u, "cabinet.depth": 400.0}))
            if name == "bracing.count":
                got = len((d.get("structure") or {}).get("braces") or [])
            else:
                got = get(d, name)
            assert got == want, (fam, name, u)


def test_ebs1_lowpass_is_on_slot_1_of_the_2p5_way_only():
    lo = ebs1.build_design("w2", "V25", ebs1_values("V25", lp_fc_oct=0.0))
    hi = ebs1.build_design("w2", "V25", ebs1_values("V25", lp_fc_oct=2.0))
    mid = ebs1.build_design("w2", "V25", ebs1_values("V25"))
    for d, fc in ((lo, 150.0), (mid, 300.0), (hi, 600.0)):
        assert d["drivers"][0]["filter"] == {"kind": "none"}
        assert d["drivers"][1]["filter"] == {"kind": "lowpass", "fc": pytest.approx(fc), "order": 2}
        assert d["wiring"] == "parallel"
    for fam in ("V2P", "C2"):
        d = ebs1.build_design("w2", fam, ebs1_values(fam))
        assert [s["filter"] for s in d["drivers"]] == [{"kind": "none"}, {"kind": "none"}]


def test_ebs1_bracing_count_zero_writes_no_structure():
    from waveopt_studio import bracing

    none = ebs1.build_design("w2", "C2", ebs1_values("C2", **{"bracing.count": 0.0}))
    two = ebs1.build_design("w2", "C2", ebs1_values("C2", **{"bracing.count": 0.999, "bracing.section_mm": 40.0}))
    assert "structure" not in none
    assert two["structure"]["shelves"] == []
    assert [(b["axis"], b["width_mm"]) for b in two["structure"]["braces"]] == [("x", 40.0), ("x", 40.0)]
    # One volume rule: the braces come off the net volume (bracing.apply).
    extra = bracing.displacement_l(two, {"kind": "ties_x", "count": 2, "section_mm": 40.0})
    assert extra == pytest.approx(2 * 40.0 * 40.0 * (260.0 - 36.0) * 1e-6)
    assert two["box"]["displacement"] - none["box"]["displacement"] == pytest.approx(extra)
    assert none["box"]["vb"] - two["box"]["vb"] == pytest.approx(extra)


def test_ebs1_rejections():
    vals = ebs1_values("V2P")
    # H/W >= 2 never binds inside the ebs1 ranges (650 / 320 = 2.03); it guards wider boxes.
    wide = {**vals, "cabinet.height": 650.0, "cabinet.width": 340.0}
    assert any(r.startswith("shape:") for r in ebs1.reasons("w2", ebs1.build_design("w2", "V2P", wide), wide))
    # Vb >= 15 L does not bind either: the smallest ebs1 box nets about 20 L.
    small = {**vals, "cabinet.width": 200.0, "cabinet.height": 650.0, "cabinet.depth": 190.0}
    assert any(r.startswith("volume:") for r in ebs1.reasons("w2", ebs1.build_design("w2", "C2", small), small))
    # A low tuning with a big port needs a tube longer than the box is deep.
    long = {**vals, "box.fb": 28.0, "port_d": 100.0, "box.port.count": 0.999, "cabinet.depth": 250.0}
    assert any(r.startswith("port:") for r in ebs1.reasons("w2", ebs1.build_design("w2", "V2P", long), long))
    # A woofer pushed into the top wall is moved by sync: rejected, not silently clamped.
    high = {**vals, "driver_top": 60.0}
    assert any(r.startswith("driver:") for r in ebs1.reasons("w2", ebs1.build_design("w2", "V2P", high), high))
    # A rear port at mid height meets the middle tie brace.
    clash = {**vals, "port_y_u": 0.5, "box.port.position": 0.999, "bracing.count": 0.5}
    assert any(r.startswith("bracing:") for r in ebs1.reasons("w2", ebs1.build_design("w2", "V2P", clash), clash))


def _ebs(out, *args, **env):
    import os
    import subprocess

    full = {**os.environ, "EBS_OUT": str(out), "EBS_ALLOW_DIRTY": "1", "EBS_N_VALID": "3", "EBS_N_BEM": "1",
            "EBS_LOCAL_BUDGET": "2", "EBS_N_SELECT": "3", **env}
    p = subprocess.run([sys.executable, str(SEARCH / "enclosure_search.py"), *args, "--spec", "ebs1"], env=full,
                       capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
    return p.stdout


needs_release = pytest.mark.skipif(not ((RELEASE / "horn-cli").exists() and (RELEASE / "horn-bem").exists()),
                                   reason="needs the release horn-cli and horn-bem (provenance hashes them)")


@needs_release
def test_ebs1_dry_run_end_to_end_and_seed_determinism(tmp_path):
    import json
    import struct

    _ebs(tmp_path / "a", "sample", "--dry-run")
    _ebs(tmp_path / "b", "all", "--dry-run")
    res = tmp_path / "b" / "results" / "w2"
    # Seed determinism: the same draws in a separate run.
    a = json.loads((tmp_path / "a" / "results" / "w2" / "samples.json").read_text())
    b = json.loads((res / "samples.json").read_text())
    assert a == b
    seeds = [b["families"][f]["seed"] for f in ebs1.BUILDS["w2"]["families"]]
    assert len(set(seeds)) == 3
    assert all(f["n_valid"] == 3 for f in b["families"].values())
    units = [r["unit"] for f in b["families"].values() for r in f["draws"]]
    assert len({tuple(u) for u in units}) == len(units)
    for name in ("screen.json", "bem.json", "localsearch.json", "finalists.json", "selection.json"):
        assert (res / name).exists(), name
    assert json.loads((res / "bem.json").read_text())["tier"] == "dry-run(lf-screen)"
    fin = json.loads((res / "finalists.json").read_text())
    assert fin["tier"] == "dry-run(lf-full)" and all("error" not in f for f in fin["finalists"])
    sel = json.loads((res / "selection.json").read_text())["selected"]
    assert 1 <= len(sel) <= 3 and [x["rank"] for x in sel] == list(range(1, len(sel) + 1))
    for x in sel:
        folder = tmp_path / "b" / "candidates" / "w2" / f"{x['rank']}-{x['id']}"
        d = json.loads((folder / "design.json").read_text())
        assert d["kind"] == "enclosure" and len(d["drivers"]) == 2
        stl = (folder / "cabinet.stl").read_bytes()
        assert len(stl) == 84 + 50 * struct.unpack_from("<I", stl, 80)[0] and len(stl) > 84
        sheet = (folder / "build-sheet.md").read_text()
        for word in ("## Cut list", "Vb (net)", "| Fb |", "F3 (lumped", "## Bracing", "baffle (front)"):
            assert word in sheet, word
        assert ("## Port" in sheet) == (d["box"]["type"] == "vented")
