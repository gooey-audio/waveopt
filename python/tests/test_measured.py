"""Measured polars (REW text exports) against a BEM run."""

import numpy as np
import pytest

from waveopt_studio import measured

REW_HEADER = """* Measurement data measured by REW V5.40
* Source: UMIK-1  Gain: 18dB, 1/1 smoothing
* Format: 1/48 octave, 1-ppo
* Dated: 30-Oct-2026 10:00:00
* Freq(Hz) SPL(dB) Phase(degrees)
"""


def _sim() -> dict:
    """A toy run: a beam that narrows with frequency, sampled like a solve."""
    f = np.geomspace(250, 20000, 32)
    a = np.arange(-180.0, 181.0, 5.0)
    width = np.clip(120.0 * (2000.0 / f) ** 0.3, 40, 180)  # deg, -6 dB full width
    norm = -6.0 * (a[None, :] / (0.5 * width[:, None])) ** 2
    spl = 90.0 + norm
    bw = np.array([measured.metrics.beamwidth(r, a) for r in norm])
    return {"freqs": f.tolist(), "angles": a.tolist(), "spl_h": spl.tolist(), "norm_h": norm.tolist(), "beamwidth_h": bw.tolist()}


def _write(tmp_path, sim: dict, angles, offset=lambda a, f: 0.0):
    f = np.asarray(sim["freqs"])
    a = np.asarray(sim["angles"])
    spl = np.asarray(sim["spl_h"])
    dense = np.geomspace(200, 20000, 1500)
    for ang in angles:
        i = int(np.flatnonzero(a == ang)[0])
        s = np.interp(np.log(dense), np.log(f), spl[:, i]) - 7.0 + offset(ang, dense)  # driver level drops out
        body = "".join(f"{x:.3f} {y:.3f} 0.0\n" for x, y in zip(dense, s))
        (tmp_path / f"h_{ang:+.0f}.txt").write_text(REW_HEADER + body)
    return tmp_path


def test_read_rew_skips_header(tmp_path):
    p = tmp_path / "h_0.txt"
    p.write_text(REW_HEADER + "Freq SPL Phase\n1000.0, 90.5, 12\n2000.0, 91.0, 5\n")
    f, s = measured.read_rew(p)
    assert f.tolist() == [1000.0, 2000.0] and s.tolist() == [90.5, 91.0]


def test_file_names():
    assert measured.FILE_RE.match("h_+30")["angle"] == "+30"
    assert measured.FILE_RE.match("V-20")["plane"] == "V"
    assert measured.FILE_RE.match("h_7.5deg")["angle"] == "7.5"
    assert measured.FILE_RE.match("notes") is None


def test_matches_itself(tmp_path):
    """The run's own polars, one side at 10° steps: ~0 dB error, same beamwidth."""
    sim = _sim()
    meas = measured.load_dir(_write(tmp_path, sim, range(0, 91, 10)))
    r = measured.compare(sim, meas, smooth=0)["planes"]["h"]
    assert r["angles"][0] == -90 and r["angles"][-1] == 90  # mirrored
    assert max(r["rms_db"].values()) < 0.05
    assert r["beamwidth_error_pct_rms"] < 0.5


def test_reports_offset(tmp_path):
    """+1 dB at 30° only shows up as 1 dB RMS at 30°, nowhere else."""
    sim = _sim()
    meas = measured.load_dir(_write(tmp_path, sim, range(0, 91, 10), lambda a, f: 1.0 if a == 30 else 0.0))
    r = measured.compare(sim, meas, smooth=6)["planes"]["h"]
    assert r["rms_db"]["30"] == pytest.approx(1.0, abs=0.1)
    assert r["rms_db"]["60"] < 0.1


def test_run_writes_plot_and_summary(tmp_path):
    import json

    sim = _sim()
    (tmp_path / "run.json").write_text(json.dumps(sim))
    (tmp_path / "meas").mkdir()
    meas = _write(tmp_path / "meas", sim, range(0, 91, 10))
    s =measured.run(tmp_path / "run.json", meas, tmp_path / "cmp.png")
    assert (tmp_path / "cmp.png").stat().st_size > 10_000
    assert json.loads((tmp_path / "cmp.json").read_text()) == s
    assert s["planes"]["h"]["band_hz"][0] >= 1500


def test_needs_on_axis(tmp_path):
    sim = _sim()
    meas = measured.load_dir(_write(tmp_path, sim, [10, 20]))
    with pytest.raises(ValueError, match="0°"):
        measured.compare(sim, meas)
