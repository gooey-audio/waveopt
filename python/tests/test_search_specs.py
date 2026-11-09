"""Waveguide search specs (scripts/search/specs) and the findings library renderer."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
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
    # A tuning that box sync cannot reach leaves `box.fb` set and no port length.
    lost = {**vals, "box.fb": 28.0, "port_d": 100.0, "box.port.count": 0.999, "cabinet.depth": 250.0}
    d = ebs1.build_design("w2", "V2P", lost)
    assert d["box"]["fb"] == 28.0 and d["box"]["port"]["length"] is None
    assert "port: Fb 28.0 Hz cannot be reached in this box" in ebs1.reasons("w2", d, lost)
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


def test_ebs1_port_length_rule_and_its_boundary():
    # One 80 mm port tuned to 40 Hz in a 250 mm deep box: sync gives a 186 mm tube, but the inner depth is
    # 250 - 2 x 18 = 214 mm and the port must end 30 mm short of the opposite wall (184 mm).
    vals = ebs1_values("V2P", **{"box.fb": 40.0, "port_d": 80.0, "box.port.count": 0.0, "cabinet.depth": 250.0})
    d = ebs1.build_design("w2", "V2P", vals)
    from waveopt_studio import geometry

    assert geometry.enclosure_check(d) == []  # box check accepts it: only the spec rule rejects it
    assert d["box"]["port"]["count"] == 1 and d["box"]["port"]["length"] == pytest.approx(186.2, abs=0.1)
    assert ebs1.reasons("w2", d, vals) == ["port: 186 mm long, more than the inner depth 214 mm - 30 mm"]
    # The limit itself: a tube exactly at inner depth - margin passes, a hair longer is rejected.
    limit = 250.0 - 2 * ebs1.WALL - ebs1.INNER_DEPTH_MARGIN
    assert limit == 184.0
    at = {**d, "box": {**d["box"], "port": {**d["box"]["port"], "length": limit}}}
    over = {**d, "box": {**d["box"], "port": {**d["box"]["port"], "length": limit + 0.01}}}
    assert ebs1.reasons("w2", at, vals) == []
    assert ebs1.reasons("w2", over, vals) == ["port: 184 mm long, more than the inner depth 214 mm - 30 mm"]
    # A lower-velocity port at 36 Hz is short enough (178.5 mm) and valid.
    ok = ebs1_values("V2P", **{"box.fb": 36.0, "port_d": 70.0, "box.port.count": 0.0, "cabinet.depth": 250.0})
    d_ok = ebs1.build_design("w2", "V2P", ok)
    assert d_ok["box"]["port"]["length"] < limit and ebs1.reasons("w2", d_ok, ok) == []


def _clash_design(position, length, port_y, braces, diameter=60.0):
    # 825 x 335 mm outside, 18 mm walls: inner height 789 mm, inner depth 299 mm.
    return {"cabinet": {"height": 825.0, "depth": 335.0, "wall": 18.0, "port_y": port_y},
            "box": {"port": {"position": position, "length": length, "shape": {"kind": "round", "diameter": diameter}}},
            "structure": {"braces": braces}}


def _brace(u=0.5, v=0.5, axis="x", size=30.0):
    return {"axis": axis, "u": u, "v": v, "width_mm": size, "depth_mm": size}


def test_ebs1_brace_port_clash_geometry():
    clash = ebs1._brace_port_clashes
    mid = _brace()  # y = 0, near face 0.5 x 299 - 15 = 134.5 mm from either panel
    assert clash(_clash_design("rear", 140.0, 0.0, [mid])) == ["bracing: tie brace 1 at y 0 mm crosses the port tube"]
    # Reach: a tube ending exactly at the brace's near face does not cross it.
    assert clash(_clash_design("rear", 134.5, 0.0, [mid])) == []
    assert len(clash(_clash_design("rear", 134.6, 0.0, [mid]))) == 1
    # Height: the tube (radius 30) and the brace (half width 15) touch at 45 mm apart, overlap below it.
    assert clash(_clash_design("rear", 200.0, 45.0, [mid])) == []
    assert clash(_clash_design("rear", 200.0, -44.9, [mid])) != []
    # A brace well away from the port row, and a brace on another axis, never clash.
    assert clash(_clash_design("rear", 280.0, 0.0, [_brace(u=0.2), _brace(axis="y")])) == []
    # The panel matters: a brace at a quarter depth is 74.75 - 15 mm from the baffle but 224.25 - 15 mm from the rear.
    near_front = _brace(v=0.25)
    assert clash(_clash_design("front", 100.0, 0.0, [near_front])) != []
    assert clash(_clash_design("rear", 100.0, 0.0, [near_front])) == []
    # Brace numbering follows the list; a design without structure has nothing to clash.
    two = clash(_clash_design("rear", 140.0, 0.0, [_brace(u=0.2), mid]))
    assert two == ["bracing: tie brace 2 at y 0 mm crosses the port tube"]
    assert clash({**_clash_design("rear", 280.0, 0.0, []), "structure": None}) == []


# ---------------------------------------------------------------- enclosure_search.py helpers (M8)

@pytest.fixture(scope="module")
def es(tmp_path_factory):
    """scripts/search/enclosure_search.py imported with its run folder in a temp dir and the process env restored
    afterwards (setup_env sets defaults for the studio's binary and run paths)."""
    import importlib
    import os

    import waveopt_studio.config  # noqa: F401  (freeze the studio's RUNS_DIR before setup_env touches the env)

    saved = dict(os.environ)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sys, "argv", ["enclosure_search.py", "--spec", "ebs1"])
        for k in ("EBS_SPEC", "EBS_DRY_RUN", "EBS_N_VALID", "EBS_N_BEM", "EBS_LOCAL_BUDGET", "EBS_N_SELECT"):
            mp.delenv(k, raising=False)
        mp.setenv("EBS_OUT", str(tmp_path_factory.mktemp("ebs-out")))
        try:
            mod = importlib.import_module("enclosure_search")
        finally:
            os.environ.clear()
            os.environ.update(saved)
    assert (mod.KEY_MIN, mod.KEY_MAX, mod.TRADE) == ("target_error_db", "score", 6.0)
    return mod


def test_lp2_values_are_a_butterworth_into_re(es):
    l_h, c_f = es.lp2_values(6.4, 300.0)
    assert l_h == pytest.approx(4.8017e-3, rel=1e-4) and c_f == pytest.approx(58.615e-6, rel=1e-4)
    # Series L, shunt C across R: H(s) = 1 / (LC s^2 + (L/R) s + 1). Q = R sqrt(C/L), -3.01 dB at fc.
    for re_, fc in ((6.4, 300.0), (3.2, 150.0), (8.0, 600.0)):
        l_h, c_f = es.lp2_values(re_, fc)
        s = 2j * np.pi * fc
        h = 1.0 / (l_h * c_f * s * s + l_h / re_ * s + 1.0)
        assert 20 * np.log10(abs(h)) == pytest.approx(-10 * np.log10(2.0), abs=1e-9)
        assert re_ * np.sqrt(c_f / l_h) == pytest.approx(2 ** -0.5, rel=1e-12)
        assert 1.0 / (2 * np.pi * np.sqrt(l_h * c_f)) == pytest.approx(fc, rel=1e-12)


def test_cut_list_panels_make_up_the_shell(es):
    d = ebs1.build_design("w2", "C2", ebs1_values("C2", **{"bracing.count": 0.0}))
    parts = es.cut_list(d)
    assert parts == [("baffle (front)", 1, 825.0, 260.0, 18.0), ("rear panel", 1, 825.0, 260.0, 18.0),
                     ("side", 2, 825.0, 299.0, 18.0), ("top / bottom", 2, 224.0, 299.0, 18.0)]
    shell = 260.0 * 825.0 * 335.0 - 224.0 * 789.0 * 299.0
    assert shell == 19_013_436.0
    assert sum(n * ln * wd * th for _, n, ln, wd, th in parts) == pytest.approx(shell, rel=1e-12)
    # Tie braces run between the side walls; shelves fill the inner width and depth.
    braced = ebs1.build_design("w2", "C2", ebs1_values("C2", **{"bracing.count": 0.999, "bracing.section_mm": 40.0}))
    assert es.cut_list(braced)[4:] == [("tie brace 1 (x)", 1, 224.0, 40.0, 40.0),
                                       ("tie brace 2 (x)", 1, 224.0, 40.0, 40.0)]
    spans = {**d, "structure": {"braces": [_brace(axis="y"), _brace(axis="z")],
                                "shelves": [{"window": {"width": 100.0, "height": 80.0}, "thickness_mm": 18.0}]}}
    assert es.cut_list(spans)[4:] == [("tie brace 1 (y)", 1, 789.0, 30.0, 30.0),
                                      ("tie brace 2 (z)", 1, 299.0, 30.0, 30.0),
                                      ("shelf 1 (window 100 x 80)", 1, 224.0, 299.0, 18.0)]


def _sheet_rec():
    return {"score": 70.0, "verdict": "good", "score_pref": 72.0, "target_error_db": 1.234,
            "derived": {"fb": 38.0, "fc": None, "f3": 41.2, "port_velocity_peak_ms": 9.5, "max_spl_passband_db": 104.0},
            "bem": {"f3_bem": 47.0}, "structure": {"panel_rad_rel_db": -20.0}, "nonlinear": {}}


def test_build_sheet_values(es):
    vals = ebs1_values("V25", **{"bracing.count": 0.999})
    d = ebs1.build_design("w2", "V25", vals)
    sheet = es.build_sheet("w2-V25-1", 1, d, _sheet_rec(), "lf-full").splitlines()
    # 2nd-order low-pass at 300 Hz on slot 2 into the RS180-8's Re 6.4 ohm: L 4.80 mH, C 58.6 uF.
    lp = [ln for ln in sheet if "low-pass starting values" in ln]
    assert lp == ["Slot 2 low-pass starting values (2nd-order Butterworth into Re = 6.4 ohm, no impedance "
                  "compensation): L = 4.80 mH, C = 59 uF."]
    assert "| 2 | Dayton Audio RS180-8 | 345 | 0 | normal | low-pass order 2 at 300 Hz |" in sheet
    # Driver centres from the outer top are the knob values (130 mm, then 215 mm lower).
    assert "| 1 | Dayton Audio RS180-8 | 130 | 0 | normal | none |" in sheet
    # Net volume: inside 224 x 789 x 299 mm = 52.8 L.
    assert any(ln.startswith(f"| Vb (net) | {d['box']['vb']:.1f} L (inside 52.8 L less 1.65 L") for ln in sheet)
    assert "| Fb | 38.0 Hz |" in sheet and "| F3 (BEM, free space) | 47.0 Hz |" in sheet
    assert "| top / bottom | 2 | 224 | 299 | 18 |" in sheet and "| tie brace 2 (x) | 1 | 224 | 30 | 30 |" in sheet
    # Braces at a third and two thirds of the inner height: 789 x 2/3 + 18 = 544 mm and 789/3 + 18 = 281 mm.
    assert [ln for ln in sheet if ln.startswith("- tie brace")] == [
        "- tie brace 1: 30 x 30 mm, axis x, 544 mm below the top outside, at 50 % of the inner depth",
        "- tie brace 2: 30 x 30 mm, axis x, 281 mm below the top outside, at 50 % of the inner depth"]
    # Port row centre from the top: 412.5 mm (half height) less port_y.
    port = next(ln for ln in sheet if ln.startswith("2 x round tube"))
    assert f"row centre {412.5 - d['cabinet']['port_y']:.0f} mm from the top" in port
    assert f"length {d['box']['port']['length']:.0f} mm" in port
    # No low-pass line without a low-pass.
    v2p = ebs1.build_design("w2", "V2P", ebs1_values("V2P"))
    assert "low-pass" not in es.build_sheet("w2-V2P-1", 1, v2p, _sheet_rec(), "lf-full")


def test_bem_polars_round_trips_the_scorers_spin_offsets(es):
    from waveopt_studio import metrics

    assert es.bem_polars({}) is None
    assert es.bem_polars({"polar": {"freqs": [100.0], "angles": [0.0], "h_db": [[0.0]], "v_db": [[0.0]]}}) is None
    p = es.bem_polars({"polar": {"freqs": [100.0, 200.0], "angles": [0.0, 30.0],
                                 "h_db": [[0.0, -6.0206], [0.0, -20.0]], "v_db": [[0.0, 0.0], [0.0, -40.0]]}})
    assert p.h == pytest.approx(np.array([[1.0, 0.5], [1.0, 0.1]]), rel=1e-5)
    assert p.v == pytest.approx(np.array([[1.0, 1.0], [1.0, 0.01]]), rel=1e-12)
    # Complex orbits -> the job's normalised dB polar (enclosure_metrics) -> rebuilt magnitudes: the scorer's PIR and
    # SP offsets from on axis are unchanged (enclosure_score._spin_on_dense uses only those).
    rng = np.random.default_rng(3)
    freqs, angles = np.geomspace(50.0, 2000.0, 12), np.arange(-180.0, 181.0, 10.0)
    ph, pv = [rng.uniform(0.2, 2.0, (12, 37)) * np.exp(1j * rng.uniform(0, 6.3, (12, 37))) for _ in range(2)]
    i0 = int(np.argmin(np.abs(angles)))
    pv[:, i0] = ph[:, i0]  # both orbits pass through the same on-axis point
    norm = lambda q: 20 * np.log10(np.abs(q) / np.abs(q[:, [i0]]))  # noqa: E731
    rebuilt = es.bem_polars({"polar": {"freqs": freqs.tolist(), "angles": angles.tolist(), "h_db": norm(ph).tolist(),
                                       "v_db": norm(pv).tolist()}})
    a, b = metrics.spinorama(metrics.Polars(freqs, angles, ph, pv)), metrics.spinorama(rebuilt)
    for key in ("pir", "sound_power", "listening_window", "early_reflections"):
        assert b[key] - b["on_axis"] == pytest.approx(a[key] - a["on_axis"], abs=1e-9), key
    assert b["on_axis"] == pytest.approx(metrics.spl(np.ones(12)), abs=1e-12)  # 0 dB re on axis = unit pressure


def test_run_objective_trades_at_the_family_median(es):
    # TRADE 6: six score points are worth one dB of target error. Medians: 1.0 dB, 70 points.
    lo, hi = es.run_objective("min", 1.0, 70.0), es.run_objective("max", 1.0, 70.0)
    assert lo({"target_error_db": 0.8, "score": 75.0}) == pytest.approx(0.8)  # above the median score: no penalty
    assert lo({"target_error_db": 0.8, "score": 64.0}) == pytest.approx(0.8 + 1.0)  # 6 points short = 1 dB
    assert lo({"target_error_db": 0.8, "score": 70.0}) == pytest.approx(0.8)
    assert hi({"target_error_db": 0.9, "score": 80.0}) == pytest.approx(-80.0)  # below the median error: no penalty
    assert hi({"target_error_db": 1.5, "score": 80.0}) == pytest.approx(-(80.0 - 3.0))  # 0.5 dB over = 3 points
    assert hi({"target_error_db": 1.0, "score": 80.0}) == pytest.approx(-80.0)
    # Lower is better for both: the run would step from the first design to the second.
    assert lo({"target_error_db": 0.9, "score": 72.0}) < lo({"target_error_db": 0.7, "score": 58.0})
    assert hi({"target_error_db": 1.1, "score": 84.0}) < hi({"target_error_db": 0.6, "score": 79.0})


def _ends_row(err, score):
    return {"target_error_db": err, "score": score}


def test_ends_for_picks_both_ends_of_the_family(es):
    assert es.ends_for([]) == [] and es.ends_for([("x", {"error": "boom"})]) == []
    rows = [("A", _ends_row(0.5, 70.0)), ("B", _ends_row(0.8, 85.0)), ("C", _ends_row(1.0, 90.0)),
            ("D", _ends_row(0.6, 80.0)), ("E", _ends_row(1.2, 60.0)), ("bad", {"error": "solve failed"})]
    # Medians (errors left out): score 80, error 0.8. Least error with score >= 80 is D; best score with error
    # <= 0.8 is B.
    assert [i for i, _ in es.ends_for(rows)] == ["D", "B"]
    # One design wins both ends: the second start is the runner-up by summed ranks (W: 2nd + 3rd).
    dom = [("X", _ends_row(0.5, 90.0)), ("Y", _ends_row(0.8, 70.0)), ("Z", _ends_row(1.0, 80.0)),
           ("W", _ends_row(0.6, 75.0))]
    picks = es.ends_for(dom)
    assert [i for i, _ in picks] == ["X", "W"] and "runner-up" in picks[1][1]
    assert [i for i, _ in es.ends_for([("solo", _ends_row(1.0, 70.0))])] == ["solo"]  # one start, not two


# ---------------------------------------------------------------- findings and explorer for enclosure runs (M9)

def _two_woofer_preset():
    from waveopt_studio import geometry

    return next(p for p in geometry.enclosure_presets() if len(p.get("drivers") or []) == 2)


@needs_release
def test_cabinet_preview_and_library_thumbnail_of_the_two_woofer_preset():
    from PIL import Image

    import library
    from waveopt_studio import geometry

    d = _two_woofer_preset()
    prev = geometry.cabinet_preview(d)
    m = prev["mesh"]
    v = np.asarray(m["vertices"])
    assert prev["units"] == "mm" and len(m["tags"]) == len(m["triangles"])
    assert {6, 7} <= set(m["tags"])  # cones and ports
    c = d["cabinet"]
    assert np.allclose(v.max(axis=0)[:2], [c["width"] / 2, c["height"] / 2])
    assert v[:, 2].min() == pytest.approx(-c["depth"]) and v[:, 2].max() < 1.0  # baffle at z = 0, facing +z
    assert len([r for r in prev["radiators"] if r["role"] == "cone"]) == 2
    with pytest.raises(geometry.GeometryError):
        geometry.cabinet_preview(wgs3.build_design("fs", "EOP", mid_values(wgs3, "fs", "EOP")))

    im = Image.open(io.BytesIO(library.render(d, 64))).convert("RGBA")
    assert im.size == (64, 64) and im.getchannel("A").getpixel((0, 0)) == 0
    px = np.asarray(im)
    opaque = px[..., 3] == 255
    assert 0.1 < opaque.mean() < 0.9
    # The cones keep the studio's blue on the MDF body: blue-dominant opaque pixels exist.
    blue = opaque & (px[..., 2].astype(int) > px[..., 0].astype(int) + 60)
    assert blue.sum() > 10
    # A mesh getter replaces the default mesh: a single front-facing triangle (drawn as a waveguide body; the
    # enclosure renderer keeps only the outer shell of a closed box).
    tri = {"vertices": [[0, 0, 0], [100, 0, 0], [0, 100, 0]], "triangles": [[0, 1, 2]]}
    one = np.asarray(Image.open(io.BytesIO(library.render({}, 32, mesh_of=lambda _d: tri))))
    assert 0 < (one[..., 3] > 0).mean() < 0.7


def test_waveguide_library_rows_are_unchanged(tmp_path):
    """library.py takes its columns from the run kind; a waveguide run keeps the published columns and rows."""
    import json

    import library

    src = SEARCH.parents[1] / "web" / "public" / "findings" / "wgs3"
    run = json.loads((src / "run.json").read_text())
    pts = json.loads((src / "fs-points.json").read_text())
    lib = json.loads((src / "library.json").read_text())
    rows = {r[0]: r for r in lib["rows"]}
    full = {f["id"]: f["full"] for f in run["builds"]["fs"]["finalists"]}
    picks = [p for p in pts if p["id"] in full][:2] + [p for p in pts if p["id"] not in full][:2]
    for p in picks:
        assert library._waveguide_row("fs", p, full.get(p["id"])) == rows[p["id"]][:-2]
    assert library.kind_of(run) == "waveguide" and library.COLUMNS_BY_KIND["waveguide"] == lib["columns"]
    assert "kind" not in lib


@needs_release
def test_ebs1_findings_publish_a_dry_run(tmp_path):
    import json

    pub = tmp_path / "findings"
    _ebs(tmp_path / "run", "all", "--dry-run")
    out = _ebs(tmp_path / "run", "findings", "--dry-run", "--run-id", "ebs1-test", "--note", "test note",
               EBS_FINDINGS=str(pub))
    assert "ebs1-test" in out
    run = json.loads((pub / "ebs1-test" / "run.json").read_text())
    assert run["kind"] == "enclosure" and run["spec"] == "ebs1" and run["scorer"] == "flat"
    assert run["objectives"] == [["target_error_db", "min"], ["score", "max"]]
    assert run["target"]["band_hz"] == [30.0, 1500.0] and run["weights"]["flat"]["target_error"] == 30
    assert run["notes"][0].startswith("Dry run") and run["notes"][1] == "test note"
    assert run["search"]["budget"]["samples_per_family"] == 3 and run["search"]["targets"]["f3_hz"] == 38.0
    b = run["builds"]["w2"]
    assert b["tiers"] == {"screen": "lumped", "bem": "dry-run(lf-screen)", "rescore": "dry-run(lf-full)"}
    assert set(b["sampling"]) == {"V2P", "V25", "C2"} and set(b["localsearch"]) == {"V2P", "V25", "C2"}
    # Candidates: the plan's run.json shape, ranked, with the build sheet of the exported folder.
    sel = json.loads((tmp_path / "run" / "results" / "w2" / "selection.json").read_text())["selected"]
    assert [c["id"] for c in b["candidates"]] == [x["id"] for x in sel]
    for c in b["candidates"]:
        assert c["obj"] == [c["target_error_db"], c["score"]]
        assert {"score", "scores", "subscores", "figures", "curves"} <= set(c["full"])
        assert set(c["full"]["scores"]) == {"flat", "preference"}
        sw = c["full"]["curves"]["sweep"]
        assert len(sw["excursion_mm"]) == 2 and sw["xmax_mm"] == [6.0, 6.0] and sw["drive_v"] == 12.0
        assert (sw["port_velocity_ms"] is not None) == (c["design"]["box"]["type"] == "vented")
        assert c["nonlinear"]["drive_v"] == 12.0 and "panel_rad_rel_db" in c["structure"]
        ex = c["export"]
        assert ex["folder"] == f"candidates/w2/{c['rank']}-{c['id']}"
        assert ex["files"] == ["build-sheet.md", "cabinet.stl", "design.json"]
        assert ex["markdown"] == (tmp_path / "run" / ex["folder"] / "build-sheet.md").read_text()
        assert ex["cut_list"][0][0] == "baffle (front)"
        assert len(ex["lowpass"]) == (1 if c["family"] == "V25" else 0)
    # Points: every sampled and local-search design once, at its highest tier.
    pts = json.loads((pub / "ebs1-test" / "w2-points.json").read_text())
    ids = [p["id"] for p in pts]
    assert len(ids) == len(set(ids)) == b["n_points"]
    keys = {"id", "family", "origin", "score", "score_pref", "err", "f3", "vb", "fb", "n_drivers", "box_type",
            "port_count", "braces", "freqs", "spl", "spl_bem", "gd", "subscores", "design"}
    for p in pts:
        assert keys <= set(p) and p["obj"] == [p["err"], p["score"]] and p["n_drivers"] == 2
        assert len(p["freqs"]) == len(p["spl"]) == len(p["gd"]) == 50
        assert p["spl_bem"] is None  # a dry run has no BEM response
        assert (p["fb"] is None) == (p["box_type"] == "closed") and p["design"]["kind"] == "enclosure"
        # A sampled design at the BEM tier keeps its lumped screen; local-search steps were never screened.
        assert ("screen" in p) == (p["tier"] != "lumped" and p["origin"] == "sample")
    assert {p["tier"] for p in pts} == {"lumped", "dry-run(lf-screen)"}
    assert {p["origin"] for p in pts} >= {"sample", "local-min"}
    # index.json carries the kind; library.json has the enclosure columns, one row and one tile per point.
    entry = next(e for e in json.loads((pub / "index.json").read_text())["runs"] if e["id"] == "ebs1-test")
    assert entry["kind"] == "enclosure" and entry["n_designs"] == len(pts)
    assert entry["builds_detail"]["w2"]["best"] == b["candidates"][0]["id"]
    lib = json.loads((pub / "ebs1-test" / "library.json").read_text())
    assert lib["kind"] == "enclosure" and lib["columns"][:5] == ["id", "build", "family", "origin", "tier"]
    assert len(lib["rows"]) == len(pts) and all(r[-2] == 0 for r in lib["rows"]) and not lib["failures"]
    assert lib["candidates"]["w2"] == [c["id"] for c in b["candidates"]]
    assert (pub / "ebs1-test" / "thumbs" / "w2-0.webp").exists()


def _sweep_lem(vented=True):
    f = [20.0, 40.0, 80.0]
    return {"freqs": f, "spl": [80.0, 90.0, 91.0], "spl_bem": [None, None, None], "group_delay_ms": [9.0, 5.0, 2.0],
            "drivers": [{"excursion_mm": [2.0, 1.0, 0.5]}, {"excursion_mm": [1.0, 0.5, None]}],
            "drivers_si": [{"xmax": 0.006}, {"xmax": 0.004}], "port_velocity_ms": [1.0, 2.0, 0.5],
            "nonlinear": {"freqs": [26.6], "excursion_mm": [7.5], "thd_pct": [12.0], "port_velocity_ms": [13.0]}}


def test_sweep_curves_scale_to_the_nonlinear_drive(es):
    d = {"sim": {"voltage": 2.0}, "box": {"type": "vented"}}
    sw = es.sweep_curves(d, _sweep_lem())  # NL_DRIVE_V 12 V over a 2 V sweep: x 6
    assert sw["excursion_mm"] == [[12.0, 6.0, 3.0], [6.0, 3.0, None]] and sw["port_velocity_ms"] == [6.0, 12.0, 3.0]
    assert sw["xmax_mm"] == [6.0, 4.0] and sw["drive_v"] == 12.0 and sw["spl_bem"] is None
    assert sw["nl"] == {"freqs": [26.6], "excursion_mm": [7.5], "thd_pct": [12.0], "port_velocity_ms": [13.0]}
    lem = _sweep_lem() | {"spl_bem": [None, 85.0, 86.0]}
    closed = es.sweep_curves({"sim": {"voltage": 2.0}, "box": {"type": "closed"}}, lem)
    assert closed["port_velocity_ms"] is None and closed["nl"]["port_velocity_ms"] is None
    assert closed["spl_bem"] == [None, 85.0, 86.0] and closed["gd_ms"] == [9.0, 5.0, 2.0]


def test_point_curves_thin_the_sweep_and_fill_spl_bem_from_older_records(es):
    f = [10.0 * 2 ** (k / 4) for k in range(12)]
    sweep = {"freqs": f, "spl": list(range(12)), "spl_bem": list(range(100, 112)), "gd_ms": [1.0] * 12}
    pc = es.point_curves({"curves": {"sweep": sweep}}, {})
    assert pc["freqs"] == f[::4] and pc["spl"] == [0, 4, 8] and pc["spl_bem"] == [100, 104, 108]
    # A BEM-tier record from before M9 (no sweep): the scored BEM curve is interpolated in log f onto the lumped
    # sweep, None outside it.
    d = _two_woofer_preset()
    from waveopt_studio import geometry

    lem = geometry.lem_solve(d)
    old = {"tier": "lf-screen", "curves": {"freqs": [100.0, 400.0], "spl_axis": [80.0, 90.0]}}
    pc = es.point_curves(old, d)
    k = slice(None, None, es.POINT_EVERY)
    assert pc["freqs"] == lem["freqs"][k] and pc["spl"] == lem["spl"][k]
    for fr, y in zip(pc["freqs"], pc["spl_bem"]):
        if 100.0 <= fr <= 400.0:
            assert y == pytest.approx(80.0 + 10.0 * np.log(fr / 100.0) / np.log(4.0))
        else:
            assert y is None
    assert es.point_curves({"tier": "lumped"}, d)["spl_bem"] is None


def test_point_row_fields(es):
    d = {"kind": "enclosure", "drivers": [{}, {}], "box": {"type": "vented", "vb": 50.0, "port": {"count": 2}},
         "structure": {"braces": [{}]}}
    sweep = {"freqs": [20.0], "spl": [90.0], "spl_bem": None, "gd_ms": [3.0]}
    rec = {"family": "V2P", "origin": "local-min", "tier": "lf-screen", "score": 60.0, "score_pref": 55.0,
           "target_error_db": 2.0, "derived": {"f3": 35.0, "fb": 38.0}, "bem": {"f3_bem": 41.0},
           "subscores": {"ripple": 0.5}, "curves": {"sweep": sweep}}
    p = es.point_row("x", rec, d, {"score": 80.0, "target_error_db": 0.8})
    assert p["obj"] == [2.0, 60.0] and p["err"] == 2.0 and p["origin"] == "local-min" and p["tier"] == "lf-screen"
    assert (p["f3"], p["f3_bem"], p["vb"], p["fb"]) == (35.0, 41.0, 50.0, 38.0)
    assert (p["n_drivers"], p["box_type"], p["port_count"], p["braces"]) == (2, "vented", 2, 1)
    assert p["screen"] == {"score": 80.0, "target_error_db": 0.8} and p["gd"] == [3.0]
    closed = es.point_row("y", rec | {"origin": "sample"}, d | {"box": {"type": "closed", "vb": 30.0}})
    assert closed["fb"] is None and closed["port_count"] == 0 and "screen" not in closed
    errored = es.point_row("z", rec | {"origin": "sample"}, d, {"error": "solve failed"})
    assert "screen" not in errored  # an errored screen record has no score to show
