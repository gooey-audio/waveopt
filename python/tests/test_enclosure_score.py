"""Enclosure scorers (`enclosure_score`): known answers for every new
equation, the B4/Qtc/polarity rankings, renormalised weights, orbits, and
the wiring into the CLI, the server and enclosure jobs."""

import copy
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from waveopt_studio import enclosure_score as es
from waveopt_studio import geometry, jobs, metrics
from waveopt_studio.server import create_app

sys.path.insert(0, str(Path(__file__).parent))
import test_enclosure_jobs as tj  # noqa: E402  (monopole backend, fake mesh)

VIBRATION = Path(__file__).parent / "fixtures" / "vibration"
F = np.geomspace(10.0, 2000.0, 400)


def preset(name):
    return copy.deepcopy(next(p for p in geometry.enclosure_presets() if p["name"] == name))


def b4(f, f3):
    """4th-order Butterworth highpass with its −3 dB point at f3."""
    s = 1j * np.asarray(f) / f3
    return s**4 / (s**4 + 2.6131259 * s**3 + 3.4142136 * s**2 + 2.6131259 * s + 1)


def closed_with_qtc(qtc):
    """The 10 L closed preset with Vb set for a Qtc (Qtc = Qts·√(1+Vas/Vb)),
    checked against the lumped model's own Qtc."""
    d = preset("Closed 10 L")
    drv = d["drivers"][0]["driver"]
    qts = 1 / (1 / drv["qes"] + 1 / drv["qms"])
    d["box"]["vb"] = drv["vas"] / ((qtc / qts) ** 2 - 1)
    r = geometry.lem_solve(d)
    assert r["derived"]["qtc"] == pytest.approx(qtc, abs=0.06)
    return d, r


# ------------------------------------------------------------ known answers
def test_b4_at_40_hz_hits_the_flat_target():
    s = es.score(es.Context(f=F, p=b4(F, 40.0), f_res=40.0), "flat")
    fg = s["figures"]
    assert fg["error_band_hz"][0] == pytest.approx(80.0)  # above 2·f3
    assert fg["target_error_db"] < 0.3
    assert fg["f3_hz"] == pytest.approx(40.0, abs=1.0)
    # The B4 ratios are the default F6/F10 targets.
    assert fg["f6_hz"] == pytest.approx(40.0 * 3 ** (-1 / 8), abs=0.5)
    assert fg["f10_hz"] == pytest.approx(40.0 * 9 ** (-1 / 8), abs=0.5)
    assert s["score"] >= 80 and s["verdict"] == "Excellent"


def test_irfft_step_of_a_second_order_highpass_matches_the_closed_form():
    fc, q = 50.0, 1 / math.sqrt(2)
    t, imp, step = es.impulse_step(F, es.butterworth_hp2(F, fc), band_hi=2000.0)
    w0 = 2 * math.pi * fc
    a = w0 / (2 * q)
    wd = w0 * math.sqrt(1 - 1 / (4 * q * q))
    closed = np.exp(-a * t) * (np.cos(wd * t) - a / wd * np.sin(wd * t))
    m = (t >= 1e-3) & (t <= 0.3)
    assert np.max(np.abs(step[m] - closed[m])) < 0.02
    # Sampling: Fs = 4·band_hi, N = 8192.
    assert np.diff(t)[0] == pytest.approx(1 / 8000.0)
    assert len(t) == 8192


def test_nbd_of_a_flat_line_is_zero_and_of_a_slope_is_an_eighth_of_it():
    fd = 2.0 ** np.arange(np.log2(20), np.log2(3000), 1 / 480)
    assert es.nbd(fd, np.full_like(fd, 87.0), 100.0, 3000.0) == 0.0
    # A slope of s dB/oct deviates by s·(½ oct)/4 on average in each ½-oct band.
    assert es.nbd(fd, 2.0 * np.log2(fd), 100.0, 3000.0) == pytest.approx(2.0 / 8, rel=0.01)


def test_pref_proxy_hand_case_pins_the_constant_and_lfx_units():
    assert es.olive_pref(0.0, 0.0, 40.0, 1.0) == pytest.approx(12.69 + 2.32 - 4.31 * math.log10(40), abs=1e-12)
    assert es.olive_pref(0.0, 0.0, 40.0, 1.0) == pytest.approx(8.105, abs=0.001)


def test_smoothness_and_tilt_of_a_line():
    fd = 2.0 ** np.arange(np.log2(100), np.log2(3000), 1 / 48)
    sm, slope = es.smoothness(fd, -0.5 * np.log2(fd), 100.0, 3000.0)
    assert sm == pytest.approx(1.0) and slope == pytest.approx(-0.5)
    # The (0.5 dB)² per point floor: a flat line with 0.1 dB of ripple is smooth.
    sm, _ = es.smoothness(fd, 0.1 * np.sin(np.arange(len(fd))), 100.0, 3000.0)
    assert sm > 0.95


def test_group_delay_threshold_values():
    thr = es.gd_threshold_ms(np.array([100.0, 300.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]))
    assert thr == pytest.approx([10.0, 3.333333, 3.2, 2.0, 1.0, 1.5, 2.0, 2.0], rel=1e-5)
    # Log interpolation between table points: √2 kHz is halfway between 2.0 and 1.0 ms.
    assert es.gd_threshold_ms(np.array([1000 * math.sqrt(2)]))[0] == pytest.approx(1.5)


def test_smoothing_keeps_lines_and_widens_with_erb():
    fd = 2.0 ** np.arange(np.log2(20), np.log2(3000), 1 / 48)
    y = 3.0 * np.log2(fd)
    mid = (fd > 100) & (fd < 1000)
    for kind in es.SMOOTHINGS:
        assert es.smooth(fd, y, kind)[mid] == pytest.approx(y[mid], abs=1e-6)
    w = es.smoothing_width_oct(np.array([40.0, 1000.0, 10000.0]), "erb")
    assert w[0] > 1.0 and w[2] == pytest.approx(1 / 6)  # floored at 1/6 oct
    assert es.smoothing_width_oct(np.array([1.0]), "1/20")[0] == pytest.approx(1 / 20)
    # FWHM: a unit impulse smoothed with 1/3 oct falls to half 1/6 oct away.
    imp = np.zeros_like(fd)
    i = int(np.argmin(np.abs(fd - 500)))
    imp[i] = 1.0
    out = es.smooth(fd, imp, "1/3")
    assert out[i + 8] / out[i] == pytest.approx(0.5, rel=1e-6)


def test_weights_renormalise_to_100():
    score, used = es.renormalised({"a": 1.0, "b": 0.5, "c": None}, {"a": 30, "b": 10, "c": 60})
    assert used == {"a": 75.0, "b": 25.0} and score == pytest.approx(87.5)
    d = preset("Vented 20 L")
    r = geometry.lem_solve(d)
    lumped = es.score_lem(r, design=d)
    full = es.score(es.Context.from_lem({**r, "nonlinear": {"thd_pct": [0.5, 2.0], "compression_db": 1.0}}, design=d, structure=-25.0))
    analytic = es.score(es.Context(f=F, p=b4(F, 40.0)))
    for s in (lumped, full, analytic):
        for name in es.SCORERS:
            assert sum(s["scores"][name]["weights"].values()) == pytest.approx(100.0)
    assert set(lumped["weights"]) == set(es.FLAT_WEIGHTS) - {"distortion", "structure"}
    # The flat weights add up to 110; with every term present each is scaled by 100/110.
    assert full["weights"] == pytest.approx({k: v * 100 / 110 for k, v in es.FLAT_WEIGHTS.items()})
    assert sum(es.PREF_WEIGHTS.values()) == 100
    assert full["figures"]["thd_max_pct"] == 2.0 and full["subscores"]["structure"] == pytest.approx(13 / 18, abs=1e-4)
    assert set(analytic["weights"]) == {"target_error", "extension", "ripple", "time_domain"}


def test_headroom_follows_the_drive_level():
    d = preset("Vented 20 L")
    r = geometry.lem_solve(d)
    base = es.score_lem(r, design=d)["figures"]
    double = es.score_lem(r, design=d, drive_v=2 * 2.83)["figures"]
    assert double["x_margin_db"] == pytest.approx(base["x_margin_db"] - 20 * math.log10(2))
    assert double["port_velocity_ms"] == pytest.approx(2 * base["port_velocity_ms"])
    assert double["power_ratio"] == pytest.approx(4 * base["power_ratio"])
    # Without drive_v, V_nl is the voltage that reaches target.max_spl_db.
    want = es.score_lem(r, design=d, target={"max_spl_db": base["level_db"] + 6.0})["figures"]
    passband = want["drive_v"] / 2.83
    assert 1.8 < passband < 2.2
    # A protective highpass cuts the excursion below it.
    hp = es.score_lem(r, design=d, drive_v=12.0, target={"highpass_hz": 30.0})["figures"]
    assert hp["x_margin_db"] > es.score_lem(r, design=d, drive_v=12.0)["figures"]["x_margin_db"]


def test_target_validation():
    t = es.Target.from_dict({"kind": "tilt", "tilt_db_oct": -1.0, "band_hz": [30, 1500], "f3_hz": 38, "max_spl_db": 102})
    assert t.curve(np.array([500.0, 2000.0])) == pytest.approx([1.0, -1.0])
    assert es.Target.from_dict(t.to_dict()) == t
    tab = es.Target.from_dict({"kind": "table", "points": [[100, 0], [1000, -3]]})
    assert tab.curve(np.array([10.0, 316.227766, 5000.0])) == pytest.approx([0.0, -1.5, -3.0])
    w = es.Target.from_dict({"weights": [[100, 200, 3]]}).weight(np.array([50.0, 150.0]))
    assert w.tolist() == [1.0, 3.0]
    for bad in (
        {"f3": 40},
        {"kind": "curve"},
        {"smoothing": "1/7"},
        {"f3_hz": True},
        {"f3_hz": -1},
        {"band_hz": [300, 30]},
        {"kind": "table", "points": [[100, 0]]},
        {"weights": [[100, 50, 1]]},
        {"max_spl_db": float("nan")},
        "flat",
    ):
        with pytest.raises(ValueError):
            es.Target.from_dict(bad)


# ------------------------------------------------------------ rankings
def test_qtc_1_2_scores_below_qtc_0_7_on_both_scorers():
    lo, rlo = closed_with_qtc(0.7)
    hi, rhi = closed_with_qtc(1.2)
    a = es.score_lem(rlo, design=lo)["scores"]
    b = es.score_lem(rhi, design=hi)["scores"]
    for name in es.SCORERS:
        assert b[name]["score"] < a[name]["score"], name


def test_an_inverted_pair_scores_below_30():
    d = preset("2 × RS180 vented")
    d["drivers"][1]["polarity"] = "inverted"
    s = es.score_lem(geometry.lem_solve(d), design=d)
    assert s["scores"]["flat"]["score"] < 30 and s["scores"]["preference"]["score"] < 30
    assert s["figures"]["summation_db"] < -20 and any("polarity" in n for n in s["notes_bad"])
    ok = es.score_lem(geometry.lem_solve(preset("2 × RS180 vented")), design=preset("2 × RS180 vented"))
    assert abs(ok["figures"]["summation_db"]) < 0.5 and ok["figures"]["summation_gate"] == 1.0


def test_preference_runs_with_and_without_orbits():
    f_orb = np.geomspace(20, 2000, 24)
    ang = np.arange(-180.0, 180.0 + 5, 10.0)
    p_axis = b4(f_orb, 40.0)
    # Omni orbits: PIR and SP equal the on-axis curve.
    omni = metrics.Polars(f_orb, ang, np.outer(p_axis, np.ones_like(ang)), np.outer(p_axis, np.ones_like(ang)))
    # A cardioid-ish pattern that narrows with frequency: PIR tilts down.
    beam = (1 + np.cos(np.deg2rad(ang))[None, :]) / 2
    k = np.clip(np.log2(f_orb / 100.0) / np.log2(20), 0, 1)[:, None]
    shaped = p_axis[:, None] * ((1 - k) + k * beam)
    narrow = metrics.Polars(f_orb, ang, shaped, shaped)
    plain = es.score(es.Context(f=F, p=b4(F, 40.0), f_res=40.0), "preference")
    with_omni = es.score(es.Context(f=F, p=b4(F, 40.0), f_res=40.0, polars=omni), "preference")
    with_beam = es.score(es.Context(f=F, p=b4(F, 40.0), f_res=40.0, polars=narrow), "preference")
    assert plain["scorer"] == "preference" and plain["scores"]["preference"]["label"] == "preference proxy"
    assert not plain["figures"]["pir_from_orbits"] and with_omni["figures"]["pir_from_orbits"]
    assert with_omni["figures"]["nbd_pir"] == pytest.approx(plain["figures"]["nbd_pir"], abs=1e-9)
    assert with_omni["figures"]["f6_sp_hz"] == pytest.approx(plain["figures"]["f6_sp_hz"], rel=1e-9)
    # With orbits the PIR is judged against −0.5 dB/oct, without them against the on-axis target.
    assert plain["figures"]["pir_tilt_target_db_oct"] == 0.0 and with_omni["figures"]["pir_tilt_target_db_oct"] == -0.5
    assert with_beam["figures"]["pir_tilt_db_oct"] < -0.5
    for s in (plain, with_omni, with_beam):
        assert 0 <= s["score"] <= 100 and np.isfinite(s["figures"]["pref_proxy"])


def test_p_is_bem_inside_the_band_and_scaled_lumped_outside():
    d = preset("Vented 20 L")
    load = json.loads((tj.FIXTURES / "vented_20_l_monopole.json").read_text())["load"]
    r = geometry.lem_solve(d, load)
    ctx = es.Context.from_lem(r, design=d)
    assert ctx.source == "bem"
    f = np.asarray(r["freqs"])
    undelay = np.exp(2j * np.pi * f / es.C)
    pb = r["p_bem"]
    idx = [i for i, v in enumerate(pb) if v is not None]
    i0 = idx[0]
    assert ctx.p[i0 + 5] == pytest.approx(complex(*pb[i0 + 5]) * undelay[i0 + 5])
    pl = np.array([complex(*v) for v in r["p_complex"]])
    ratio = complex(*pb[i0]) / pl[i0]
    assert ctx.p[0] == pytest.approx(pl[0] * ratio * undelay[0])
    assert es.Context.from_lem(geometry.lem_solve(d), design=d).source == "lumped"


# ------------------------------------------------------------ compatibility
@pytest.mark.parametrize("path", sorted(VIBRATION.glob("*.json")), ids=lambda p: p.stem)
def test_every_vibration_fixture_scores(path):
    d = json.loads(path.read_text())
    s = es.score_lem(geometry.lem_solve(d), design=d)
    json.dumps(s, allow_nan=False)
    assert 0 <= s["score"] <= 100


def test_every_preset_scores_with_finite_json():
    for d in geometry.enclosure_presets():
        for scorer in es.SCORERS:
            s = es.score_lem(geometry.lem_solve(d), design=d, scorer=scorer)
            json.dumps(s, allow_nan=False)
            assert s["scorer"] == scorer and 0 <= s["score"] <= 100, d["name"]
            assert s["score"] == s["scores"][scorer]["score"]
            assert set(s["curves"]) == {"freqs", "spl_axis", "spl_smoothed", "target_db", "gd_ms", "gd_threshold_ms", "impulse", "step"}


# ------------------------------------------------------------ wiring
def test_enclosure_job_analysis_carries_both_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", tj.fake_mesh)
    mgr = jobs.JobManager({"mono": tj.MonopoleBackend()}, cache_dir=tmp_path)
    job = mgr.submit(preset("Vented 20 L"), "lf-quick", "mono", scorer="preference", target={"f3_hz": 38})
    tj.wait(job)
    assert job.state == "done", job.error
    a = job.analysis
    json.dumps(a, allow_nan=False)
    assert a["scorer"] == "preference" and a["score"] == a["scores"]["preference"]["score"]
    assert a["figures"]["source"] == "bem" and a["figures"]["pir_from_orbits"]
    assert a["target"]["f3_hz"] == 38 and a["verdict"] in ("Excellent", "Good", "Fair", "Problematic")
    assert job.summary()["score"] == a["score"] and job.summary()["verdict"] == a["verdict"]
    # The existing figures are still there.
    assert "baffle_step_db" in a and "di" in a and a["lem"]["spl_bem"]
    # A cache hit re-scores with the new job's scorer.
    again = mgr.submit(preset("Vented 20 L"), "lf-quick", "mono", scorer="flat", target={"f3_hz": 38})
    tj.wait(again)
    assert again.cached and again.analysis["scorer"] == "flat" and again.analysis["score"] == a["scores"]["flat"]["score"]
    with pytest.raises(ValueError):
        mgr.submit(preset("Vented 20 L"), "lf-quick", "mono", scorer="loud")
    with pytest.raises(ValueError):
        mgr.submit(preset("Vented 20 L"), "lf-quick", "mono", target={"kind": "curve"})


def test_inverted_slot_job_scores_below_30(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", tj.fake_mesh)
    mgr = jobs.JobManager({"mono": tj.MonopoleBackend()}, cache_dir=tmp_path)
    d = preset("2 × RS180 vented")
    d["drivers"][1]["polarity"] = "inverted"
    job = mgr.submit(d, "lf-quick", "mono")
    tj.wait(job)
    assert job.state == "done", job.error
    assert job.analysis["scores"]["flat"]["score"] < 30 and job.analysis["scores"]["preference"]["score"] < 30


def test_server_box_solve_and_job_submit_take_scorer_and_target(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", tj.fake_mesh)
    app = create_app(start_solver=False, backends={"mono": tj.MonopoleBackend()}, cloud=False)
    with TestClient(app) as c:
        d = preset("Vented 20 L")
        r = c.post("/api/box/solve", json={"design": d, "scorer": "preference", "target": {"f3_hz": 38}}).json()
        assert r["derived"]["fb"] == pytest.approx(40.0)
        assert r["scoring"]["scorer"] == "preference" and r["scoring"]["figures"]["source"] == "lumped"
        assert c.post("/api/box/solve", json={"design": d}).json()["scoring"]["scorer"] == "flat"
        assert c.post("/api/box/solve", json={"design": d, "target": {"smoothing": "1/7"}}).status_code == 422
        assert c.post("/api/box/solve", json={"design": d, "scorer": "loud"}).status_code == 422
        assert c.post("/api/jobs", json={"design": d, "tier": "lf-quick", "backend": "mono", "target": {"bogus": 1}}).status_code == 400
        j = c.post("/api/jobs", json={"design": d, "tier": "lf-quick", "backend": "mono", "scorer": "preference"}).json()
        assert j["state"] in ("queued", "solving", "meshing", "done")


def test_cli_solve_prints_both_scores_for_an_enclosure(tmp_path, monkeypatch, capsys):
    """`python -m waveopt_studio solve` used to stop on `a['verdict']`."""
    from waveopt_studio import __main__ as cli
    from waveopt_studio import rust_bem

    monkeypatch.setattr(geometry, "bem_mesh", tj.fake_mesh)
    monkeypatch.setattr(rust_bem, "RustBem", tj.MonopoleBackend)
    monkeypatch.setattr(jobs, "RUNS_DIR", tmp_path)
    out = tmp_path / "a.json"
    cli.main(["solve", "preset:Vented 20 L", "--tier", "lf-quick", "--scorer", "preference", "--target", '{"f3_hz": 38}', "-o", str(out)])
    text = capsys.readouterr().out
    assert "[preference]" in text and "flat " in text and "preference proxy" in text
    assert json.loads(out.read_text())["scorer"] == "preference"
    cli.main(["box-solve", "preset:Closed 10 L"])
    assert "lumped flat" in capsys.readouterr().out


def test_a_target_band_outside_the_sweep_fails_the_job_but_keeps_the_solves(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", tj.fake_mesh)
    be = tj.MonopoleBackend()
    mgr = jobs.JobManager({"mono": be}, cache_dir=tmp_path)
    job = mgr.submit(preset("Vented 20 L"), "lf-quick", "mono", target={"band_hz": [5000, 8000]})
    tj.wait(job)
    assert job.state == "error" and "band_hz" in job.error
    again = mgr.submit(preset("Vented 20 L"), "lf-quick", "mono")
    tj.wait(again)
    assert again.state == "done" and again.cached and len(be.calls) == 2
    bad = mgr.submit(preset("Vented 20 L"), "lf-quick", "mono", target={"band_hz": [5000, 8000]})
    assert bad.state == "error" and "band_hz" in bad.error
