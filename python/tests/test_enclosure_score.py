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


def ramp(x, good, bad):
    """`metrics._ramp` written out: 1 at `good`, 0 at `bad`, linear between."""
    return float(np.clip((x - bad) / (good - bad), 0.0, 1.0))


def resonance(f, f0, q):
    """2nd-order band-pass resonance (s/Q)/(s² + s/Q + 1): its envelope
    decays as e^{−ω0·t/2Q}, so −20 dB takes Q·ln10/π cycles."""
    s = 1j * np.asarray(f) / f0
    return (s / q) / (s * s + s / q + 1)


def pole_group_delay_ms(f, poles):
    """Closed-form group delay (ms) of an all-pole response with zeros at
    the origin: Σ σ/((ω − β)² + σ²) over the poles −σ + jβ."""
    w = 2 * np.pi * np.asarray(f)[:, None]
    p = np.asarray(poles)[None, :]
    return 1e3 * np.sum(-p.real / ((w - p.imag) ** 2 + p.real**2), axis=1)


def b4_poles(f3):
    return 2 * np.pi * f3 * np.exp(1j * np.pi * (2 * np.arange(4) + 5) / 8)


def test_decay_cycles_of_a_resonance_match_the_closed_form():
    # Q·ln10/π: 3.665, 7.329, 14.659 cycles. The octave band-pass adds a
    # little at low Q and the reading lands within 0.35 cycles of it.
    for q, tol in ((5.0, 0.35), (10.0, 0.25), (20.0, 0.2)):
        got = es.decay_cycles(F, resonance(F, 50.0, q), 50.0, band_hi=2000.0)
        assert got == pytest.approx(q * math.log(10) / math.pi, abs=tol), q
    # The band-pass's own ringing is the floor: a flat response reads 1.32
    # cycles, below the time-domain ramp's good end (2.5).
    assert es.decay_cycles(F, np.ones_like(F, complex), 50.0, band_hi=2000.0) == pytest.approx(1.32, abs=0.02)
    # It reads the resonance it is pointed at: an octave off it, much less ringing.
    assert es.decay_cycles(F, resonance(F, 50.0, 10.0), 200.0, band_hi=2000.0) < 3.0


def test_group_delay_and_its_excess_match_the_closed_form():
    # B4 at 40 Hz from its poles.
    gd = es.group_delay_ms(F, b4(F, 40.0))
    assert gd == pytest.approx(pole_group_delay_ms(F, b4_poles(40.0)), rel=0.01, abs=0.01)
    # A Q = 4 highpass at 50 Hz: the excess is the largest gd/threshold from
    # F10 up, about Q/π periods near 50 Hz where the threshold is one period.
    q, f0 = 4.0, 50.0
    s = 1j * F / f0
    hp = s * s / (s * s + s / q + 1)
    w0 = 2 * np.pi * f0
    poles = [complex(-w0 / (2 * q), sg * w0 * math.sqrt(1 - 1 / (4 * q * q))) for sg in (1, -1)]
    sc = es.score(es.Context(f=F, p=hp, f_res=f0), "flat")
    fg = sc["figures"]
    ff = np.geomspace(fg["f10_hz"], 2000.0, 20000)
    closed = float(np.max(pole_group_delay_ms(ff, poles) / es.gd_threshold_ms(ff)))
    assert closed == pytest.approx(q / math.pi, rel=0.01)
    assert fg["gd_excess"] == pytest.approx(closed, rel=0.01)
    assert fg["decay_cycles"] == pytest.approx(q * math.log(10) / math.pi, abs=0.4)
    # time_domain = 0.6·ramp(gd_excess, 0.5, 2) + 0.4·ramp(decay_cycles, 2.5, 7).
    # Against the closed forms, within what the two tolerances above allow
    # (0.6·0.01·1.27/1.5 + 0.4·0.4/4.5 ≈ 0.04).
    want = 0.6 * ramp(closed, 0.5, 2.0) + 0.4 * ramp(q * math.log(10) / math.pi, 2.5, 7.0)
    assert sc["subscores"]["time_domain"] == pytest.approx(want, abs=0.04)
    exact = 0.6 * ramp(fg["gd_excess"], 0.5, 2.0) + 0.4 * ramp(fg["decay_cycles"], 2.5, 7.0)
    assert sc["subscores"]["time_domain"] == pytest.approx(exact, abs=1e-4)


def test_extension_mixes_the_three_crossings():
    # B4 at 50 Hz against F3 40, F6 40, F10 30 Hz targets (each ramp ends at 1.8×).
    f3, f6, f10 = 50.0, 50.0 * 3 ** (-1 / 8), 50.0 * 9 ** (-1 / 8)
    sc = es.score(es.Context(f=F, p=b4(F, 50.0), target=es.Target.from_dict({"f6_hz": 40, "f10_hz": 30})), "flat")
    fg = sc["figures"]
    assert [fg["f3_hz"], fg["f6_hz"], fg["f10_hz"]] == pytest.approx([f3, f6, f10], abs=0.1)
    want = 0.5 * ramp(f3, 40, 72) + 0.3 * ramp(f6, 40, 72) + 0.2 * ramp(f10, 30, 54)
    assert sc["subscores"]["extension"] == pytest.approx(want, abs=0.002)
    assert want == pytest.approx(0.7435, abs=1e-4)


def test_ripple_of_a_log_frequency_sine_matches_the_gaussian_attenuation():
    # y = A·sin(2π·log2 f / P): Gaussian smoothing with FWHM 1/N oct scales
    # it by g_N = exp(−2π²σ²/P²), σ = (1/N)/(2√(2 ln 2)). Over whole periods
    # pp = 2A·g_6 (1/6 oct residual) and rough = A·|g_12 − g_3|/√2.
    amp, per = 3.0, 0.5
    fr = np.geomspace(10.0, 8000.0, 800)
    y = amp * np.sin(2 * np.pi * np.log2(fr) / per)
    hi = 80.0 * 2**4.5  # error band 80 Hz (2·f3) to 4.5 oct above: 9 periods
    sc = es.score(es.Context(f=fr, p=10 ** (y / 20) + 0j, target=es.Target.from_dict({"band_hz": [20, hi]})), "flat")

    def g(n):
        sigma = (1 / n) / (2 * math.sqrt(2 * math.log(2)))
        return math.exp(-2 * math.pi**2 * sigma**2 / per**2)

    pp, rough = 2 * amp * g(6), amp * abs(g(12) - g(3)) / math.sqrt(2)
    assert sc["figures"]["ripple_pp_db"] == pytest.approx(pp, rel=0.02)
    assert sc["figures"]["roughness_db"] == pytest.approx(rough, rel=0.01)
    want = math.sqrt(ramp(pp, 1.5, 8.0) * ramp(rough, 0.3, 2.0))
    assert sc["subscores"]["ripple"] == pytest.approx(want, abs=0.005)
    assert want == pytest.approx(0.429, abs=0.001)


def test_headroom_mixes_its_parts_and_renormalises():
    n = len(F)
    kw = dict(
        f=F,
        p=b4(F, 40.0),
        drive_v=2.83,
        excursion_mm=[np.full(n, 2.0)],
        xmax_mm=[2.0],  # margin 0 dB → 0.5
        port_velocity_ms=np.full(n, 11.0),  # → 0.75
        power_w=[np.full(n, 1.25)],
        pe_w=[1.0],  # P/Pe 1.25 → 0.25
        max_spl_db=np.full(n, 98.0),  # 2 dB short of 100 → 0.75
    )
    full = es.score(es.Context(**kw, target=es.Target(max_spl_db=100.0)))
    assert full["subscores"]["headroom"] == pytest.approx(0.4 * 0.5 + 0.25 * 0.75 + 0.15 * 0.25 + 0.2 * 0.75, abs=1e-4)
    # Without a max SPL target its part drops out and the rest renormalise.
    part = es.score(es.Context(**kw))
    assert part["subscores"]["headroom"] == pytest.approx((0.4 * 0.5 + 0.25 * 0.75 + 0.15 * 0.25) / 0.8, abs=1e-4)


def test_f6_sp_and_lfx_without_orbits():
    # Without orbits SP is the on-axis curve: for B4 at 60 Hz (flat from
    # 300 Hz) it first falls 6 dB below that mean at 60·3^(−1/8) Hz.
    sc = es.score(es.Context(f=F, p=b4(F, 60.0)), "preference")
    f6 = 60.0 * 3 ** (-1 / 8)
    assert sc["figures"]["f6_sp_hz"] == pytest.approx(f6, rel=0.005)
    assert sc["figures"]["lfx"] == pytest.approx(math.log10(f6 / 300.0), abs=0.002)
    # lfx ramps log10(f6/300) from log10(30/300) to log10(120/300).
    assert sc["subscores"]["lfx"] == pytest.approx(math.log10(120.0 / f6) / math.log10(4.0), abs=0.003)


def test_summation_gate_scales_the_score_by_its_ramp():
    # summation_db is the median over the error band (80 Hz up here): −13 dB
    # gives ramp(−13, −6, −20) = 0.5. The −40 dB below 80 Hz does not count.
    plain = es.score(es.Context(f=F, p=b4(F, 40.0)))
    gated = es.score(es.Context(f=F, p=b4(F, 40.0), summation_db=np.where(F < 79.0, -40.0, -13.0)))
    assert gated["figures"]["summation_db"] == pytest.approx(-13.0)
    assert gated["figures"]["summation_gate"] == pytest.approx(0.5)
    for name in es.SCORERS:
        assert gated["scores"][name]["score"] == pytest.approx(0.5 * plain["scores"][name]["score"], abs=0.06)
    assert es.score(es.Context(f=F, p=b4(F, 40.0), summation_db=np.full(len(F), -5.0)))["figures"]["summation_gate"] == 1.0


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
    pb = r["p_bem"]
    idx = [i for i, v in enumerate(pb) if v is not None]
    i0 = idx[0]
    # Magnitudes: BEM inside the band, lumped × the edge ratio outside.
    assert abs(ctx.p[i0 + 5]) == pytest.approx(abs(complex(*pb[i0 + 5])))
    pl = np.array([complex(*v) for v in r["p_complex"]])
    assert abs(ctx.p[0]) == pytest.approx(abs(pl[0] * complex(*pb[i0]) / pl[i0]))
    assert es.Context.from_lem(geometry.lem_solve(d), design=d).source == "lumped"


def test_p_without_the_delay_has_the_closed_form_group_delay():
    """A B4 heard 2 m away: lumped `p_complex` = B4·e^{−jωd/c} everywhere and
    BEM `p_bem` = k·B4·e^{−jωd/c} over the middle of the sweep. The scored
    P is k·B4 throughout, so its group delay is B4's closed form (no 5.8 ms
    of flight) and its level is |k| across both edges."""
    dist, k = 2.0, 1.5 * np.exp(0.3j)
    heard = b4(F, 40.0) * np.exp(-2j * np.pi * F * dist / 343.0)
    pair = lambda z: [float(z.real), float(z.imag)]  # noqa: E731
    mid = (F > 60.0) & (F < 600.0)
    lem = {
        "freqs": F.tolist(),
        "p_complex": [pair(z) for z in heard],
        "p_bem": [pair(k * z) if m else None for z, m in zip(heard, mid)],
        "excursion_mm": [1.0] * len(F),
        "power_w": [0.1] * len(F),
    }
    ctx = es.Context.from_lem(lem, design={"sim": {"distance": dist}})
    assert ctx.source == "bem"
    assert np.abs(ctx.p / b4(F, 40.0)) == pytest.approx(np.full(len(F), 1.5), rel=1e-9)
    gd = es.group_delay_ms(F, ctx.p)
    assert gd == pytest.approx(pole_group_delay_ms(F, b4_poles(40.0)), rel=0.01, abs=0.01)
    assert es.group_delay_ms(F, heard)[-1] == pytest.approx(1e3 * dist / 343.0, abs=0.05)  # what was removed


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


def narrow(lo, hi, name="Vented 20 L"):
    d = preset(name)
    d["sim"]["f_lo"], d["sim"]["f_hi"] = lo, hi
    return d


@pytest.mark.parametrize("lo,hi", [(10, 25), (2500, 20000), (200, 260)])
def test_a_sweep_outside_the_default_band_is_unscored_not_an_error(lo, hi, tmp_path, monkeypatch, capsys):
    """Valid sweeps that miss the default 20–3000 Hz band keep their lumped
    result (m03 behaviour) with `score` None and a note; only a band the
    user set is rejected."""
    d = narrow(lo, hi)
    s = es.score_lem(geometry.lem_solve(d), design=d)
    json.dumps(s, allow_nan=False)
    assert s["score"] is None and s["verdict"] == "Unknown" and s["figures"]["scored"] is False
    assert all(v["score"] is None for v in s["scores"].values()) and "band_hz" in s["notes_bad"][0]
    with pytest.raises(es.BandError):
        es.score_lem(geometry.lem_solve(d), design=d, target={"band_hz": [5000, 8000] if hi < 5000 else [20, 100]})
    app = create_app(start_solver=False, backends={"mono": tj.MonopoleBackend()}, cloud=False)
    with TestClient(app) as c:
        r = c.post("/api/box/solve", json={"design": d})
        assert r.status_code == 200 and r.json()["scoring"]["score"] is None and r.json()["derived"]["fs"]
    from waveopt_studio import __main__ as cli

    path = tmp_path / "d.json"
    path.write_text(json.dumps(d))
    cli.main(["box-solve", str(path)])
    assert "Not scored" in capsys.readouterr().out


def test_an_enclosure_job_on_a_sweep_outside_the_default_band_finishes_unscored(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", tj.fake_mesh)
    mgr = jobs.JobManager({"mono": tj.MonopoleBackend()}, cache_dir=tmp_path)
    for _ in range(2):  # a fresh run, then a cache hit
        job = mgr.submit(narrow(10, 25), "lf-quick", "mono")
        tj.wait(job)
        assert job.state == "done", job.error
        assert job.analysis["score"] is None and "baffle_step_db" in job.analysis and "di" in job.analysis
        assert job.summary()["verdict"] == "Unknown"
    assert job.cached



# ------------------------------------------------- nonlinearity proxy (M5)
def test_lem_solve_nonlinear_adds_the_proxy():
    d = preset("Vented 20 L")
    assert "nonlinear" not in geometry.lem_solve(d)
    nl = geometry.lem_solve(d, nonlinear=True)["nonlinear"]
    assert nl["label"] == "nonlinearity proxy" and nl["drive_v"] == pytest.approx(2.83)
    assert len(nl["freqs"]) == 8 and nl["freqs"][-1] == pytest.approx(200.0)
    assert all(np.isfinite(nl[k]).all() for k in ("thd_pct", "h2_pct", "h3_pct", "compression_db", "port_compression_db", "strouhal"))
    # Driver curves symmetric by default except Le: H3 leads at the bottom.
    assert nl["h3_pct"][0] > 10 * nl["h2_pct"][0]
    some = geometry.lem_solve(d, nonlinear={"drive_v": 10.0, "freqs": [40, 80]})["nonlinear"]
    assert some["freqs"] == [40.0, 80.0] and some["drive_v"] == 10.0
    assert some["thd_pct"][0] > nl["thd_pct"][1]
    # With a radiation load the proxy still runs (on the lumped load).
    assert "nonlinear" in geometry.lem_solve(d, tj_load(d), nonlinear=True)
    for bad in ({"drive": 3}, {"freqs": []}, {"drive_v": "x"}, "yes"):
        with pytest.raises(ValueError):
            geometry.lem_solve(d, nonlinear=bad)
    with pytest.raises(geometry.GeometryError, match="within"):
        geometry.lem_solve(d, nonlinear={"freqs": [2.0]})
    # Generic curves can be replaced per driver; a bad ratio fails validation.
    lin = copy.deepcopy(d)
    lin["drivers"][0]["driver"]["nonlinear"] = {"bl_xmax_ratio": 1, "cms_xmax_ratio": 1, "le_xmax_asym": 0, "bl_asym": 0}
    flat = geometry.lem_solve(lin, nonlinear={"drive_v": 0.5})["nonlinear"]
    assert max(flat["h2_pct"]) < 0.01  # only the (odd) port loss is left
    lin["drivers"][0]["driver"]["nonlinear"]["cms_xmax_ratio"] = 2
    with pytest.raises(geometry.GeometryError, match="cms_xmax_ratio"):
        geometry.lem_solve(lin, nonlinear=True)


def tj_load(d):
    """A radiation table from the lumped solve's grid (BEM-like piston)."""
    f = np.geomspace(30, 1500, 12)
    a = math.sqrt(d["drivers"][0]["driver"]["sd"] * 1e-4 / math.pi)
    k = 2 * np.pi * f / 343.0
    za = 1.21 * 343.0 / (np.pi * a * a) * ((k * a) ** 2 / 2 + 1j * 8 * k * a / (3 * np.pi))
    h = 1j * 2 * np.pi * f * 1.21 / (2 * np.pi) * np.exp(-1j * k)
    pair = lambda z: [[float(v.real), float(v.imag)] for v in z]  # noqa: E731
    return {"frequencies": f.tolist(), "za": {"cone": pair(za)}, "h_axis": {"cone": pair(h)}, "distance_m": 1.0}


def test_the_scorer_uses_the_proxy():
    d = preset("Vented 20 L")
    plain = es.score_lem(geometry.lem_solve(d), design=d)
    assert "distortion" not in plain["weights"]
    quiet = es.score_lem(geometry.lem_solve(d, nonlinear={"drive_v": 1.0}), design=d)
    loud = es.score_lem(geometry.lem_solve(d, nonlinear={"drive_v": 20.0}), design=d)
    for s in (quiet, loud):
        for name in es.SCORERS:
            assert "distortion" in s["scores"][name]["weights"]
            assert sum(s["scores"][name]["weights"].values()) == pytest.approx(100.0)
    fq, fl = quiet["figures"], loud["figures"]
    assert fq["nl_drive_v"] == 1.0 and fl["nl_drive_v"] == 20.0
    assert fl["thd_max_pct"] > fq["thd_max_pct"] and fl["compression_db"] > fq["compression_db"]
    assert loud["subscores"]["distortion"] < quiet["subscores"]["distortion"]
    # The distortion subscore is the M4 mix of the THD and compression ramps.
    want = 0.7 * metrics._ramp(fl["thd_max_pct"], 1.0, 10.0) + 0.3 * metrics._ramp(fl["compression_db"], 0.5, 3.0)
    assert loud["subscores"]["distortion"] == pytest.approx(want, abs=1e-4)
    # Compression is read at f_res = max(Fs, Fb) on the proxy's grid.
    nl = geometry.lem_solve(d, nonlinear={"drive_v": 20.0})["nonlinear"]
    f_res = max(geometry.lem_solve(d)["derived"][k] or 0 for k in ("fs", "fc", "fb"))
    assert fl["compression_db"] == pytest.approx(np.interp(np.log(f_res), np.log(nl["freqs"]), nl["compression_db"]), abs=1e-6)
    assert any("THD peaks" in n for n in loud["notes_bad"] + loud["notes_good"])
    assert "port_strouhal_min" in fl and "port_compression_db" in fl


def test_chuffing_risk_is_a_note_and_a_figure():
    d = preset("Vented 20 L")
    d["box"]["port"]["shape"] = {"kind": "round", "diameter": 25}
    d["box"]["port"]["length"] = None
    d["box"]["fb"] = 40.0
    s = es.score_lem(geometry.lem_solve(d, nonlinear={"drive_v": 10.0}), design=d)
    assert s["figures"]["chuffing_risk"] is True and s["figures"]["port_strouhal_min"] < 0.3
    assert any("chuffing risk" in n for n in s["notes_bad"])
    # Unknown or missing values in the proxy do not break the scorer.
    ctx = es.Context(f=F, p=b4(F, 40.0), f_res=40.0, nonlinear={"freqs": [30, 60], "thd_pct": [None, None], "compression_db": [None, 0.2], "strouhal": [None, None]})
    out = es.score(ctx)
    assert "thd_max_pct" not in out["figures"] and out["figures"]["compression_db"] == pytest.approx(0.2)


def test_server_and_cli_take_nonlinear(capsys):
    from waveopt_studio import __main__ as cli

    app = create_app(start_solver=False, backends={"mono": tj.MonopoleBackend()}, cloud=False)
    with TestClient(app) as c:
        d = preset("Closed 10 L")
        r = c.post("/api/box/solve", json={"design": d, "nonlinear": {"drive_v": 5.0}}).json()
        assert r["nonlinear"]["drive_v"] == 5.0 and "distortion" in r["scoring"]["weights"]
        assert "nonlinear" not in c.post("/api/box/solve", json={"design": d}).json()
        assert c.post("/api/box/solve", json={"design": d, "nonlinear": {"drive_v": -1}}).status_code == 422
        assert c.post("/api/box/solve", json={"design": d, "nonlinear": {"bogus": 1}}).status_code == 422
    cli.main(["box-solve", "preset:Vented 20 L", "--drive", "4"])
    out = capsys.readouterr().out
    assert "nonlinearity proxy at 4 V" in out and "THD" in out and "St " in out
