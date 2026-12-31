"""Checks of the compression-driver termination model against cases with known answers.

    python3 -m unittest discover -s tests      (from tools/acoustic-probes)
"""
import cmath
import math
import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/acoustic-probes

from probes import cdterm as cd  # noqa: E402
from probes import midnet as mn  # noqa: E402
from probes import midsystem as sd  # noqa: E402

AREA = cd.THROAT_AREA
RHO, C0 = mn.RHO, mn.C0


def uniform(**kw):
    """A driver whose whole path has the throat's area and no front chamber: one plain tube up to the diaphragm."""
    d = math.sqrt(4 * AREA / math.pi)
    base = dict(slot_len=10e-3, slot_area=AREA, exit_len=20e-3, exit_d0=d, exit_d1=d, bore_len=18e-3, bore_area=AREA, v_front=0.0)
    base.update(kw)
    return cd.nominal(**base)


class Limits(unittest.TestCase):
    def test_blocked_diaphragm_is_the_closed_tube(self):
        c = uniform()
        ref = sd.tube(48e-3, AREA)
        for f in (200.0, 700.0, 1300.0, 2900.0, 6100.0):
            z = c.z_throat(f, AREA, blocked=True)
            self.assertAlmostEqual(z.real, 0.0, delta=1e-6 * abs(z))
            self.assertAlmostEqual(z.imag / ref(f).imag, 1.0, places=9)
            self.assertAlmostEqual(cd.closed_tube(48e-3, AREA)(f).imag / ref(f).imag, 1.0, places=12)

    def test_heavy_diaphragm_tends_to_blocked(self):
        c = uniform(mms=1e3)
        for f in (500.0, 1500.0):
            self.assertAlmostEqual(abs(c.z_throat(f, AREA) / c.z_throat(f, AREA, blocked=True)), 1.0, places=5)

    def test_closed_tube_reflects_with_phase_of_twice_its_length(self):
        for d in (0.014, 0.026, 0.044):
            z = cd.closed_tube(d, AREA)
            for f in (400.0, 1000.0, 1700.0):
                r = cd.reflection(z(f), AREA)
                self.assertAlmostEqual(abs(r), 1.0, places=9)
                self.assertAlmostEqual(abs(r - cmath.exp(-2j * 2 * math.pi * f / C0 * d)), 0.0, places=9)
                self.assertAlmostEqual(cd.equivalent_length(z(f), f, AREA), d, places=9)

    def test_named_limits(self):
        self.assertEqual(cd.make("rigid", AREA), "rigid")
        self.assertEqual(cd.make("rhoc", AREA), "rhoc")
        self.assertAlmostEqual(cd.make("d26", AREA)(900.0).imag / sd.termination("d26", AREA)(900.0).imag, 1.0, places=12)

    def test_no_bore_no_path_is_the_diaphragm_alone(self):
        c = cd.nominal(slot_len=0.0, exit_len=0.0, bore_len=0.0, v_front=0.0)
        f = 1000.0
        self.assertAlmostEqual(abs(c.z_throat(f) / (c.z_mech(f) / c.sd**2)), 1.0, places=12)


class Physics(unittest.TestCase):
    def test_passive_everywhere(self):
        cases = [cd.nominal(), cd.nominal(rg=1e9), uniform()] + cd.ensemble(12, seed=7)
        for c in cases:
            for amp in ("short", "open"):
                for i in range(200):
                    f = 20.0 * (20000.0 / 20.0) ** (i / 199)
                    z = c.z_throat(f, AREA, amp)
                    self.assertGreaterEqual(z.real, -1e-9 * abs(z), msg=f"{c.name} {amp} {f:.0f} Hz")
                    self.assertLessEqual(abs(cd.reflection(z, AREA)), 1.0 + 1e-9)

    def test_low_frequency_limit_is_the_total_compliance(self):
        for c in (cd.nominal(), uniform(), cd.ensemble(3, seed=3)[2]):
            f = 2.0
            z = c.z_throat(f, AREA)
            want = 1.0 / (1j * 2 * math.pi * f * c.compliance_lf(AREA))
            self.assertAlmostEqual(z.imag / want.imag, 1.0, places=3)
            self.assertLess(abs(z.real), 0.02 * abs(z))

    def test_hand_computed_point(self):
        # No tubes, no chambers, open circuit: Z = (jωM + R + k/(jω)) / Sd² with k = 1/Cms.
        c = cd.CD(mms=1e-3, cms=25e-6, rms=2.0, sd=15e-4, v_rear=math.inf, v_front=0.0, slot_len=0.0, exit_len=0.0, bore_len=0.0)
        f = 1000.0
        w = 2 * math.pi * f
        zm = complex(2.0, w * 1e-3 - 40000.0 / w)  # 2 + j(6.2832 - 6.3662) N·s/m
        self.assertAlmostEqual(zm.imag, -0.0830, places=3)
        z = c.z_throat(f, amp="open")
        self.assertAlmostEqual(z.real, 2.0 / 2.25e-6, delta=1.0)
        self.assertAlmostEqual(z.imag, zm.imag / 2.25e-6, delta=1.0)
        # Amplifier connected, no inductance: the motor adds Bl²/Re = 7.5²/6.3 = 8.929 N·s/m of damping.
        c2 = replace(c, le=0.0)
        self.assertAlmostEqual(c2.z_throat(f).real, (2.0 + 7.5**2 / 6.3) / 2.25e-6, delta=1.0)

    def test_mechanical_resonance(self):
        c = cd.CD(mms=1e-3, cms=25e-6, v_rear=math.inf)
        self.assertAlmostEqual(c.f_mech(), 1.0 / (2 * math.pi * math.sqrt(1e-3 * 25e-6)), places=6)
        # A 10 cm³ rear chamber behind 15 cm²: 1.21·343²·(15e-4)²/10e-6 = 32030 N/m on top of 40000 N/m.
        c = cd.CD(mms=1e-3, cms=25e-6, sd=15e-4, v_rear=10e-6)
        self.assertAlmostEqual(c.k_total(), 40000.0 + 1.21 * 343.0**2 * 2.25e-6 / 10e-6, places=6)

    def test_open_circuit_damps_less(self):
        c = cd.nominal()
        f = c.f_mech()
        self.assertGreater(abs(cd.reflection(c.z_throat(f, AREA, "open"), AREA)), abs(cd.reflection(c.z_throat(f, AREA, "short"), AREA)))


class Use(unittest.TestCase):
    def test_ensemble_is_seeded_and_inside_ranges(self):
        a, b = cd.ensemble(10, seed=5), cd.ensemble(10, seed=5)
        self.assertEqual(a, b)
        self.assertNotEqual(a, cd.ensemble(10, seed=6))
        for c in a:
            for key, (lo, hi, _) in cd.RANGES.items():
                self.assertTrue(lo <= getattr(c, key) <= hi)
            self.assertTrue(cd.plausible(c))
        self.assertEqual(cd.from_dict(cd.asdict(a[0])), a[0])

    def test_termination_admittance_matches(self):
        class Row:
            freqs = [500.0, 1000.0, 2000.0]

        c = cd.nominal()
        y = mn.termination_admittance(Row, c.termination(AREA))
        for f, yi in zip(Row.freqs, y):
            self.assertAlmostEqual(abs(yi * c.z_throat(f, AREA)), 1.0, places=12)


if __name__ == "__main__":
    unittest.main()
