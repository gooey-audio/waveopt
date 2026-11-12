import numpy as np

from waveopt_studio.metrics import Polars, analyze, beam_edges, beamwidth, control_band, rebound_db, sound_power_weights


ANG = np.arange(-180.0, 180.1, 5.0)
FREQS = np.geomspace(500, 16000, 24)


def gaussian_polar(bw_deg):
    # −6 dB at ±bw/2 in amplitude: 20log10(exp(-a²/2s²)) = −6 at a = bw/2
    s = (bw_deg / 2) / np.sqrt(2 * 6 / (20 * np.log10(np.e)))
    return np.exp(-(ANG**2) / (2 * s * s)) + 1e-3


def make(bw_h_fn, bw_v_fn, ripple=None):
    h = np.array([gaussian_polar(bw_h_fn(f)) for f in FREQS], dtype=complex)
    v = np.array([gaussian_polar(bw_v_fn(f)) for f in FREQS], dtype=complex)
    if ripple is not None:
        h = h * ripple[None, :]
        v = v * ripple[None, :]
    area = np.pi * 0.0127**2
    z = np.full(len(FREQS), 1.21 * 343 * area, dtype=complex)
    return Polars(FREQS, ANG, h, v, z, area)


def test_beamwidth_of_gaussian():
    from waveopt_studio.metrics import normalized, spl

    row = normalized(spl(gaussian_polar(90)[None, :]), ANG)[0]
    assert abs(beamwidth(row, ANG) - 90) < 2


def test_constant_directivity_scores_high():
    res = analyze(make(lambda f: 90, lambda f: 60))
    assert res["score"] > 80, res["subscores"]
    assert abs(res["median_beamwidth"][0] - 90) < 3
    assert res["pattern_control_hz"][0] == FREQS[0]


def test_beaming_and_lobing_score_low():
    # Narrowing with frequency (no pattern control) plus off-axis lobes.
    lobes = 1 + 1.5 * np.exp(-(((np.abs(ANG) - 40) / 6) ** 2))
    res = analyze(make(lambda f: 180 * (500 / f) ** 0.5 + 10, lambda f: 120 * (500 / f) ** 0.5 + 10, lobes))
    # Synthetic data has perfect impedance/DI smoothness (30 free points), so
    # judge the directivity parts and the overall gap to a constant-directivity horn.
    assert res["score"] < 60, res["subscores"]
    assert res["subscores"]["pattern_control"] < 0.5 and res["subscores"]["constant_directivity"] < 0.2
    assert res["lobing_db"] > 1.0
    good = analyze(make(lambda f: 90, lambda f: 60))
    assert good["score"] - res["score"] > 30


def test_control_band_detects_low_frequency_widening():
    bw = np.where(FREQS < 1500, 160.0, 90.0)
    fc, med = control_band(FREQS, bw)
    assert 1400 < fc < 2000 and abs(med - 90) < 1e-9


def test_rebound_detects_lobe():
    row = np.where(np.abs(ANG) < 30, -0.1 * np.abs(ANG), -8.0)
    row = np.where((np.abs(ANG) >= 30) & (np.abs(ANG) < 40), -1.0, row)
    assert rebound_db(row, ANG) >= 1.4


def test_sound_power_weights_sum_to_two():
    th = np.arange(0, 181, 10.0)
    assert abs(sound_power_weights(th, 10.0).sum() - 2.0) < 1e-9


def test_beam_edges_find_an_aimed_beam():
    from waveopt_studio.metrics import normalized, spl

    # A 70° beam aimed 15° down (negative angles on the vertical arc).
    aimed = np.array([gaussian_polar(70)[np.argmin(np.abs(ANG - (a + 15)))] if abs(a + 15) <= 180 else 1e-3 for a in ANG])
    row = normalized(spl(aimed[None, :]), ANG)[0]
    down, up = beam_edges(row, ANG)
    assert down < 0 < up
    assert abs(0.5 * (down + up) + 15) < 2.5
    assert abs((up - down) - beamwidth(row, ANG)) < 1e-9
    sym = normalized(spl(gaussian_polar(60)[None, :]), ANG)[0]
    d0, u0 = beam_edges(sym, ANG)
    assert abs(d0 + u0) < 1e-9


def test_analyze_reports_vertical_edges():
    res = analyze(make(lambda f: 90, lambda f: 60))
    down, up = res["median_beam_edges_v"]
    assert abs(down + 30) < 2 and abs(up - 30) < 2
    assert len(res["beam_edges_v"]) == len(FREQS)
