import numpy as np
import pytest
from waveopt_studio.lens_metrics import compare
from waveopt_studio.metrics import Polars


def polar(width, loss=0.0):
    a = np.arange(-180, 181, 5)
    h = 10 ** ((-12 * np.abs(a) / width - loss) / 20)
    return Polars(np.array([4000]), a, h[None, :], h[None, :])


def test_expose_wider_beam_from_center_loss():
    out = compare(polar(90, 3), polar(60), (3000, 5000), 90)
    assert out["mean_widening_deg"] == pytest.approx(30)
    assert out["mean_shoulder_gain_db"] == pytest.approx(0)
    assert out["min_axis_change_db"] == pytest.approx(-3)
    assert out["target_rms_deg"] == pytest.approx(0)
    assert out["vertical_rms_change_deg"] == pytest.approx(30)


def test_requires_paired_samples():
    a, b = polar(90), polar(90)
    with pytest.raises(ValueError, match="no samples"):
        compare(a, b, (5000, 8000), 90)
    b.freqs += 100
    with pytest.raises(ValueError, match="matching"):
        compare(a, b, (3000, 5000), 90)
