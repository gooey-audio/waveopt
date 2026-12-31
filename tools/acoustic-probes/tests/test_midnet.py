#!/usr/bin/env python3
"""Tests of midnet against cases with known answers.

    python3 -m unittest discover -s tests      (from tools/acoustic-probes)
"""

import cmath
import math
import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/acoustic-probes

from probes import midnet as mn  # noqa: E402
from probes import paths  # noqa: E402
from probes.midnet import C0, RHO, Driver, MidBranch, TwoPort  # noqa: E402

SAMPLE = str(paths.MID / "dev" / "sample.jsonl")


def generic(le=0.3e-3) -> Driver:
    return Driver(name="generic", re=5.6, le=le, bl=5.5, mms=5.5e-3, cms=0.45e-3, rms=0.6, sd=55e-4, xmax=3e-3, pe=30.0)


def bare(driver, **kw) -> MidBranch:
    """The driver with nothing in front of it: no chamber, no duct."""
    return MidBranch(driver=driver, vfc=0.0, duct_len=0.0, end_len=0.0, loss_scale=0.0, **kw)


class SpecialFunctions(unittest.TestCase):
    def test_bessel_and_struve(self):
        # Abramowitz & Stegun tables.
        self.assertAlmostEqual(mn.bessel_j1(1.0), 0.4400505857, places=9)
        self.assertAlmostEqual(mn.bessel_j1(5.0), -0.3275791376, places=9)
        # Struve H1 against its integral form, (2x/π) ∫ cos²φ sin(x sin φ) dφ over 0..π/2 (Simpson).
        for x in (0.3, 1.0, 5.0, 12.0, 24.0):
            n = 4000
            h = 0.5 * math.pi / n
            g = lambda phi: math.cos(phi) ** 2 * math.sin(x * math.sin(phi))  # noqa: E731
            integral = h / 3 * (g(0) + g(0.5 * math.pi) + sum((4 if k % 2 else 2) * g(k * h) for k in range(1, n)))
            self.assertAlmostEqual(mn.struve_h1(x), 2 * x / math.pi * integral, places=6, msg=f"x = {x}")
        self.assertAlmostEqual(mn.struve_h1(1.0), 0.1984573362, places=8)

    def test_piston_impedance_limits(self):
        # Low ka: mass 8ρa³/3 and resistance ρc S (ka)²/2, as acoustic impedances.
        sd = 55e-4
        a = math.sqrt(sd / math.pi)
        f = 20.0
        tp = TwoPort(mn.piston_row(sd, [f]))
        z = tp.z["mid"]["mid"][0]
        w, ka = 2 * math.pi * f, 2 * math.pi * f / C0 * a
        self.assertAlmostEqual(z.imag / (w * 8 * RHO * a**3 / 3 / sd**2), 1.0, places=3)
        self.assertAlmostEqual(z.real / (RHO * C0 / sd * ka * ka / 2), 1.0, places=3)


class DriverData(unittest.TestCase):
    def test_small_signal_round_trip(self):
        d = generic()
        e = Driver.from_ts("copy", d.fs, d.qms, d.qes, d.vas, d.sd, d.re, d.le)
        for k in ("bl", "mms", "cms", "rms"):
            self.assertAlmostEqual(getattr(e, k) / getattr(d, k), 1.0, places=12)

    def test_from_dict_units_and_derivation(self):
        d = generic()
        full = Driver.from_dict({"name": "a", "re_ohm": 5.6, "le_mh": 0.3, "bl_tm": 5.5, "mms_g": 5.5, "cms_mm_per_n": 0.45, "rms_kg_s": 0.6, "sd_cm2": 55, "xmax_mm": 3, "pe_w": 30, "frame_mm": 105})
        self.assertAlmostEqual(full.mms, 5.5e-3)
        self.assertAlmostEqual(full.cms, 0.45e-3)
        self.assertAlmostEqual(full.sd, 55e-4)
        self.assertAlmostEqual(full.xmax, 3e-3)
        self.assertEqual(full.extra, {"frame_mm": 105})
        ts = Driver.from_dict({"name": "b", "Re": 5.6, "Sd": 55, "Fs": d.fs, "Qms": d.qms, "Qes": d.qes, "Vas": d.vas * 1e3})
        for k in ("bl", "mms", "cms", "rms"):
            self.assertAlmostEqual(getattr(ts, k) / getattr(d, k), 1.0, places=9)

    def test_database_loads(self):
        drivers = mn.load_drivers()
        self.assertTrue(drivers)
        self.assertTrue(all(d.sd > 0 and d.mms > 0 for d in drivers.values()))


class ClosedBox(unittest.TestCase):
    """A driver in a sealed box, flush in an infinite baffle: the textbook second-order high-pass."""

    def setUp(self):
        self.d = generic(le=0.0)
        self.vb = 1.0e-3
        self.freqs = mn.geomspace(40.0, 2000.0, 1200)
        self.tp = TwoPort(mn.piston_row(self.d.sd, self.freqs))
        self.br = bare(self.d, vb=self.vb)
        alpha = self.d.vas / self.vb
        self.fc = self.d.fs * math.sqrt(1 + alpha)
        self.qtc = self.d.qts * math.sqrt(1 + alpha)
        # Mass-controlled level at 1 V: ρ Sd Bl / (2π r Re Mms).
        self.p_ref = RHO * self.d.sd * self.d.bl / (2 * math.pi * self.tp.radius * self.d.re * self.d.mms)

    def test_resonance(self):
        sol = mn.solve(self.tp, self.br, v_mid=1.0)
        i = max(range(len(self.freqs)), key=lambda j: abs(sol.z_in[j]))
        self.assertAlmostEqual(self.freqs[i] / self.fc, 1.0, delta=0.006)

    def test_q(self):
        # |G(fc)| = Qtc for a second-order high-pass.
        sol = mn.solve(self.tp, self.br, v_mid=1.0)
        p_fc = mn.interp_logf(self.freqs, [abs(p) for p in sol.axis()], self.fc)
        self.assertAlmostEqual(p_fc / self.p_ref / self.qtc, 1.0, delta=0.015)

    def test_passband_sensitivity(self):
        sol = mn.solve(self.tp, self.br, v_mid=2.83)
        for mult in (2.0, 3.0, 5.0):
            f = mult * self.fc
            s = 1j * mult
            g = abs(s * s / (s * s + s / self.qtc + 1))
            expect = mn.spl_db(2.83 * self.p_ref * g, self.tp.radius)
            got = mn.interp_logf(self.freqs, sol.axis_db(), f)
            self.assertAlmostEqual(got, expect, delta=0.15, msg=f"at {f:.0f} Hz")
        # The usual data-sheet figure: 20 log10(ρ Sd Bl 2.83 / (2π Re Mms) / 20 µPa) at 1 m.
        textbook = 20 * math.log10(RHO * self.d.sd * self.d.bl * 2.83 / (2 * math.pi * self.d.re * self.d.mms) / 20e-6)
        self.assertAlmostEqual(mn.interp_logf(self.freqs, sol.axis_db(), 6 * self.fc), textbook, delta=0.3)

    def test_excursion_below_resonance(self):
        # Far below resonance the cone sits on the combined stiffness: x = Bl V / (Re K_total).
        freqs = [5.0]
        tp = TwoPort(mn.piston_row(self.d.sd, freqs))
        sol = mn.solve(tp, self.br, v_mid=1.0)
        k_total = 1 / self.d.cms + RHO * C0 * C0 * self.d.sd**2 / self.vb
        self.assertAlmostEqual(abs(sol.x_cone[0]) / (self.d.bl / (self.d.re * k_total)), 1.0, delta=0.01)

    def test_two_drivers_add_six_db(self):
        tp2 = TwoPort(mn.piston_row(self.d.sd, self.freqs, n=2))
        one = mn.solve(self.tp, self.br, v_mid=1.0).axis_db()
        two = mn.solve(tp2, replace(self.br, n_drivers=2), v_mid=1.0).axis_db()
        i = len(self.freqs) // 2
        self.assertAlmostEqual(two[i] - one[i], 6.02, delta=0.01)


class ChamberAndDuct(unittest.TestCase):
    def setUp(self):
        self.d = generic()
        self.s_port = 7.5e-4
        self.freqs = mn.geomspace(300.0, 3000.0, 1500)
        self.tp = TwoPort(mn.piston_row(self.s_port, self.freqs))

    def test_helmholtz_resonance(self):
        vfc, length = 50e-6, 0.020
        br = MidBranch(driver=self.d, vfc=vfc, duct_len=length, confined=False, loss_scale=0.0)
        a = math.sqrt(self.s_port / math.pi)
        # Chamber-side correction 0.85 a (set here), radiation side 8a/(3π) (from the piston impedance).
        l_eff = length + 0.85 * a + 8 * a / (3 * math.pi)
        expect = C0 / (2 * math.pi) * math.sqrt(self.s_port / (vfc * l_eff))
        sol = mn.solve(self.tp, br, v_mid=1.0)
        ratio = [abs(sol.u_mid[i] / sol.u_cone[i]) for i in range(len(self.freqs))]
        i = max(range(len(ratio)), key=ratio.__getitem__)
        self.assertGreater(ratio[i], 5.0)
        self.assertAlmostEqual(self.freqs[i] / expect, 1.0, delta=0.01)
        # Well below resonance the chamber is stiff and the port carries the cone's flow.
        self.assertAlmostEqual(ratio[0], 1.0 / (1 - (self.freqs[0] / expect) ** 2), delta=0.01)

    def test_no_chamber_no_duct(self):
        br = MidBranch(driver=self.d, vfc=1e-12, duct_len=0.0, end_len=0.0, loss_scale=0.0)
        sol = mn.solve(self.tp, br, v_mid=1.0)
        for i in range(0, len(self.freqs), 50):
            self.assertLess(abs(sol.u_mid[i] / sol.u_cone[i] - 1), 1e-6)
            self.assertLess(abs(sol.p_chamber[i] / sol.p_mid[i] - 1), 1e-9)

    def test_confined_end_correction_shrinks(self):
        free = MidBranch(driver=self.d, confined=False).end_correction(self.tp)
        tight = MidBranch(driver=self.d, confined=True).end_correction(self.tp)
        self.assertAlmostEqual(free, 0.85 * math.sqrt(self.s_port / math.pi))
        self.assertTrue(0 < tight < free)
        self.assertEqual(MidBranch(driver=self.d, end_len=0.004).end_correction(self.tp), 0.004)

    def test_real_rows_skip_the_lumped_chamber(self):
        row = mn.piston_row(self.d.sd, self.freqs[::100])
        row["geometry"] = "real"
        tp = TwoPort(row)
        with_chamber = mn.solve(tp, MidBranch(driver=self.d, vfc=80e-6, duct_len=0.03), v_mid=1.0)
        without = mn.solve(tp, bare(self.d), v_mid=1.0)
        for a, b, uc, um in zip(with_chamber.axis(), without.axis(), with_chamber.u_cone, with_chamber.u_mid):
            self.assertLess(abs(a / b - 1), 1e-12)
            self.assertLess(abs(uc / um - 1), 1e-12)


class ThroatTermination(unittest.TestCase):
    """A lossless tube between the midrange surface and the throat."""

    def setUp(self):
        self.area, self.length = 5e-4, 0.10
        self.freqs = mn.geomspace(200.0, 1500.0, 40)  # clear of kL = π at 1715 Hz
        self.tp = TwoPort(mn.tube_row(self.area, self.length, self.freqs))
        self.z0 = RHO * C0 / self.area
        self.br = bare(generic())

    def test_matched_throat_removes_the_reflection(self):
        for z in mn.port_load(self.tp, "rhoc"):
            self.assertLess(abs(z / self.z0 - 1), 1e-9)
        sol = mn.solve(self.tp, self.br, v_mid=1.0, termination="rhoc")
        for i in range(len(self.freqs)):
            self.assertLess(abs(sol.p_mid[i] / sol.u_mid[i] / self.z0 - 1), 1e-9)
            # Lossless tube: what goes in at the port is absorbed at the throat, after the tube's travel time.
            p_in = (sol.p_mid[i] * sol.u_mid[i].conjugate()).real
            p_out = abs(sol.p_throat[i]) ** 2 / self.z0
            self.assertAlmostEqual(p_out / p_in, 1.0, places=9)
            kl = 2 * math.pi * self.freqs[i] / C0 * self.length
            self.assertLess(abs(sol.p_throat[i] / sol.p_mid[i] - cmath.exp(-1j * kl)), 1e-9)

    def test_rigid_throat_reflects(self):
        load = mn.port_load(self.tp, "rigid")
        for i, z in enumerate(load):
            kl = 2 * math.pi * self.freqs[i] / C0 * self.length
            self.assertLess(abs(z.real), 1e-6 * self.z0)
            self.assertAlmostEqual(z.imag / (-self.z0 / math.tan(kl)), 1.0, places=9)
        mags = [abs(z) for z in load]
        self.assertGreater(max(mags) / min(mags), 10.0)

    def test_supplied_impedance_forms_agree(self):
        a = mn.port_load(self.tp, self.z0)
        b = mn.port_load(self.tp, [self.z0] * len(self.freqs))
        c = mn.port_load(self.tp, lambda f: self.z0)
        d = mn.port_load(self.tp, "rhoc")
        for i in range(len(self.freqs)):
            self.assertLess(abs(a[i] - d[i]) + abs(b[i] - d[i]) + abs(c[i] - d[i]), 1e-6 * self.z0)

    def test_throat_source_into_a_blocked_port(self):
        # Rigid cone, no chamber: the port carries nothing and the throat sees the closed tube.
        heavy = replace(generic(), mms=1e6)
        sol = mn.solve(self.tp, MidBranch(driver=heavy, vfc=1e-15, duct_len=0.01, loss_scale=0.0), u_throat=1.0)
        for i in range(len(self.freqs)):
            kl = 2 * math.pi * self.freqs[i] / C0 * self.length
            self.assertLess(abs(sol.u_mid[i]), 1e-6)
            self.assertAlmostEqual((sol.p_throat[i] / (-1j * self.z0 / math.tan(kl))).real, 1.0, places=6)


class PowerBalance(unittest.TestCase):
    def test_electrical_power_equals_losses_plus_radiation(self):
        d = generic()
        freqs = mn.geomspace(100.0, 4000.0, 40)
        tp = TwoPort(mn.piston_row(7.5e-4, freqs, n=2))
        br = MidBranch(driver=d, vb=0.6e-3, vfc=40e-6, duct_len=0.012, rg=0.2, r_extra=5e3)
        sol = mn.solve(tp, br, v_mid=2.0)
        n = br.drivers(tp)
        self.assertEqual(n, 2)
        for i in range(len(freqs)):
            e = br.elements(tp, i)
            p_in = n * (2.0 * sol.current[i].conjugate()).real
            copper = n * abs(sol.current[i]) ** 2 * (d.re + br.rg)
            suspension = n * d.rms * abs(sol.v_cone[i]) ** 2
            duct = e["z_duct"].real * abs(sol.u_mid[i]) ** 2
            radiated = (sol.p_mid[i] * sol.u_mid[i].conjugate()).real
            self.assertGreater(radiated, 0.0)
            self.assertAlmostEqual((copper + suspension + duct + radiated) / p_in, 1.0, places=9)

    def test_passive_branch_only_absorbs(self):
        # Throat driving a tube with the passive branch at the far end: the branch takes power, never gives it.
        tp = TwoPort(mn.tube_row(5e-4, 0.10, mn.geomspace(200.0, 1500.0, 25)))
        br = MidBranch(driver=generic(), vb=0.6e-3, vfc=40e-6, duct_len=0.012)
        for amp in ("short", "open"):
            sol = mn.solve(tp, br, u_throat=1.0, amp=amp)
            for i in range(len(tp.freqs)):
                into_air = (sol.p_mid[i] * sol.u_mid[i].conjugate()).real
                self.assertLessEqual(into_air, 1e-9)
                self.assertAlmostEqual((sol.p_throat[i] * sol.u_throat[i].conjugate()).real, -into_air, delta=1e-6 * abs(into_air) + 1e-12)


class Crossover(unittest.TestCase):
    def test_linkwitz_riley_sums_flat(self):
        for order in (2, 4, 6, 8):
            for f in mn.geomspace(100.0, 10000.0, 31):
                s = mn.lr_lowpass(f, 1000.0, order) + mn.lr_highpass(f, 1000.0, order)
                self.assertAlmostEqual(abs(s), 1.0, places=12)
            self.assertAlmostEqual(abs(mn.lr_lowpass(1000.0, 1000.0, order)), 0.5, places=12)

    def synthetic(self, delay_s, vb=1e-3):
        """A midrange piston and a 'throat' that radiates the same pattern, half as loud and `delay_s` later."""
        d = generic()
        freqs = mn.geomspace(200.0, 5000.0, 60)
        row = mn.piston_row(d.sd, freqs)
        row["field"]["throat"] = {pl: [[0.5 * p * cmath.exp(-2j * math.pi * f * delay_s) / (2j * math.pi * f) for p in fr] for fr, f in zip(row["field"]["mid"][pl], freqs)] for pl in ("h", "v")}
        return TwoPort(row), bare(d, vb=vb)

    def test_equalised_crossover_is_flat_and_finds_the_delay(self):
        tp, br = self.synthetic(1e-4)
        xo = mn.crossover(tp, br, 1000.0, mode="target", level_db=95.0, max_boost_db=80.0)
        for i, f in enumerate(tp.freqs):
            self.assertAlmostEqual(xo["sum_db"][i], 95.0, delta=1e-6, msg=f"{f:.0f} Hz")
        self.assertEqual(xo["capped"], [])
        self.assertAlmostEqual(xo["ripple_db"], 0.0, delta=1e-6)
        # The throat is 0.1 ms late, so the midrange is the one delayed: negative by the convention.
        self.assertAlmostEqual(xo["delay_ms"], -0.1, delta=0.005)
        # Same pattern from both ways: nothing lost off axis.
        self.assertAlmostEqual(xo["sum_loss_fc_db"], 0.0, delta=1e-6)

    def test_boost_cap_bites(self):
        # A box small enough to put the resonance at 456 Hz: the low end wants about 14 dB of boost.
        tp, br = self.synthetic(0.0, vb=0.1e-3)
        xo = mn.crossover(tp, br, 1000.0, mode="target", level_db=95.0, f_low=None, max_boost_db=3.0)
        self.assertTrue(any(name == "mid" for name, _ in xo["capped"]))
        self.assertLessEqual(xo["mid_boost_db"], 3.0 + 1e-9)
        self.assertGreater(xo["ripple_db"], -1e-9)
        self.assertLess(min(xo["sum_db"]), 95.0 - 1.0)  # the low end is left short

    def test_plain_crossover_finds_delay_and_polarity(self):
        tp, br = self.synthetic(1e-4)
        xo = mn.crossover(tp, br, 1000.0, mode="plain", level_db=95.0, f_low=None)
        self.assertEqual(xo["polarity"], 1)
        self.assertAlmostEqual(xo["delay_ms"], -0.1, delta=0.05)
        self.assertLess(xo["ripple_db"], 1.0)

    def test_excursion_at_level_matches_at_level(self):
        tp, br = self.synthetic(0.0)
        xo = mn.crossover(tp, br, 2000.0, mode="target", level_db=95.0, max_boost_db=80.0)
        need = mn.at_level(tp, br, 95.0)
        i = min(range(len(tp.freqs)), key=lambda j: abs(tp.freqs[j] - 500.0))
        lp = abs(mn.lr_lowpass(tp.freqs[i], 2000.0, 4))
        self.assertAlmostEqual(xo["x_peak"][i] / (need["x_peak"][i] * lp), 1.0, places=9)


class Derived(unittest.TestCase):
    def test_beamwidth(self):
        angles = [0, 10, 20, 30, 40]
        self.assertAlmostEqual(mn.beamwidth([0, -1, -3, -9, -20], angles), 50.0)
        self.assertEqual(mn.beamwidth([0, -1, -2, -3, -4], angles), 180.0)

    def test_delay_distance_of_a_shifted_point_source(self):
        freqs = mn.geomspace(200.0, 5000.0, 30)
        radius, back = 2.0, 0.07
        p = [cmath.exp(-2j * math.pi * f / C0 * (radius + back)) for f in freqs]
        for d in mn.delay_distance(p, freqs, radius):
            self.assertAlmostEqual(d, back, places=9)

    def test_limits(self):
        d = replace(generic(), pe=300.0)
        freqs = mn.geomspace(100.0, 2000.0, 30)
        tp = TwoPort(mn.piston_row(d.sd, freqs))
        br = bare(d, vb=1e-3)
        lim = mn.max_spl(tp, br)
        need = mn.at_level(tp, br, 100.0)
        for i in range(len(freqs)):
            # At the excursion limit the cone moves exactly Xmax.
            scale = 10 ** ((lim["xmax"][i] - 100.0) / 20.0)
            self.assertAlmostEqual(need["x_peak"][i] * scale / d.xmax, 1.0, places=9)
            self.assertLessEqual(lim["limit"][i], min(lim["xmax"][i], lim["port"][i], lim["power"][i]) + 1e-9)
        self.assertEqual(lim["limited_by"][0], "xmax")  # low frequencies run out of travel first

    def test_usable_band_walks_out_from_the_peak(self):
        freqs = mn.geomspace(100.0, 6400.0, 61)
        # A band-pass that is still rising through the reference band: the lower −6 dB point lies inside it.
        level = [-12.0 * abs(math.log2(f / 1000.0)) for f in freqs]
        lo, hi = mn.usable_band(freqs, level, ref=(500.0, 1000.0), drop=6.0)
        mean = mn.band_mean(freqs, level, 500.0, 1000.0)
        self.assertAlmostEqual(math.log2(lo / 1000.0), (mean - 6.0) / 12.0, delta=0.02)
        self.assertAlmostEqual(math.log2(hi / 1000.0), -(mean - 6.0) / 12.0, delta=0.02)

    def test_way_delays(self):
        d = generic(le=0.0)
        vb = 1e-3
        freqs = mn.geomspace(200.0, 800.0, 200)
        tp = TwoPort(mn.piston_row(d.sd, freqs))
        w = mn.way_delays(tp, bare(d, vb=vb))
        # A piston at the origin: its own transfer has no delay.
        self.assertTrue(all(abs(x) < 1e-9 for x in w["mid_acoustic"]))
        # The driver adds the group delay of its second-order high-pass: (1/ω0Q)(1 + w²)/((1 − w²)² + w²/Q²).
        fc = d.fs * math.sqrt(1 + d.vas / vb)
        q = d.qts * math.sqrt(1 + d.vas / vb)
        for i in range(5, len(freqs) - 5, 20):
            x = freqs[i] / fc
            tau = (1 + x * x) / ((1 - x * x) ** 2 + x * x / (q * q)) / (2 * math.pi * fc * q)
            # The piston's radiation resistance, growing with frequency, shifts the small delays up high a little.
            self.assertAlmostEqual(w["mid"][i], tau * C0, delta=max(0.03 * tau * C0, 0.002), msg=f"{freqs[i]:.0f} Hz")

    def test_harmonic_change_is_zero_against_itself(self):
        d = generic()
        freqs = mn.geomspace(100.0, 4000.0, 30)
        tp = TwoPort(mn.piston_row(d.sd, freqs))
        br = bare(d, vb=1e-3)
        h = mn.harmonic_change(tp, br, tp, br, 3)
        self.assertTrue(h["freqs"] and max(h["freqs"]) <= 4000.0 / 3 + 1e-6)
        self.assertTrue(all(abs(x) < 1e-9 for x in h["delta_db"]))

    def test_unported_row(self):
        row = mn.piston_row(55e-4, [500.0, 1000.0])
        none = {k: v for k, v in row.items() if k not in ("field", "z")}
        none.update({"geometry": "none", "n_ports": 0, "port_area_m2": 0.0, "mid_area_m2": 0.0, "field": {"throat": row["field"]["mid"]}, "z": {"throat": {"throat": row["z"]["mid"]["mid"]}}})
        tp = TwoPort(none)
        self.assertFalse(tp.has_mid)
        sol = mn.solve(tp, bare(generic()), u_throat=2.0)
        self.assertAlmostEqual(abs(sol.axis()[0] / (2.0 * tp.h["throat"]["h"][0][0])), 1.0, places=12)
        self.assertEqual(sol.u_mid, [0j, 0j])


class Resampling(unittest.TestCase):
    def test_piston_between_the_solved_frequencies(self):
        sd = 55e-4
        coarse = TwoPort(mn.piston_row(sd, mn.geomspace(200.0, 5000.0, 30)))
        fine = mn.resample(coarse, per_octave=24.0)
        exact = TwoPort(mn.piston_row(sd, fine.freqs))
        self.assertGreater(len(fine.freqs), 100)
        for i in range(len(fine.freqs)):
            self.assertLess(abs(fine.z["mid"]["mid"][i] / exact.z["mid"]["mid"][i] - 1), 1e-2)
            for a in (0, 6, 12):  # 0°, 30°, 60°
                self.assertLess(abs(fine.h["mid"]["h"][i][a] - exact.h["mid"]["h"][i][a]) / abs(exact.h["mid"]["h"][i][0]), 1e-2)

    def test_solved_frequencies_are_kept(self):
        coarse = TwoPort(mn.piston_row(55e-4, mn.geomspace(200.0, 5000.0, 30)))
        same = mn.resample(coarse, freqs=coarse.freqs)
        for i in range(len(coarse.freqs)):
            self.assertLess(abs(same.z["mid"]["mid"][i] / coarse.z["mid"]["mid"][i] - 1), 1e-12)
            self.assertLess(abs(same.h["mid"]["v"][i][3] / coarse.h["mid"]["v"][i][3] - 1), 1e-12)

    def test_branch_resonances(self):
        # Chamber, duct and a rigid cone on a piston load: the notch is the Helmholtz resonance of the duct
        # alone, the corner the one with the radiation mass added.
        d = replace(generic(), mms=1e6)
        s_port, vfc, length = 7.5e-4, 50e-6, 0.020
        a = math.sqrt(s_port / math.pi)
        tp = TwoPort(mn.piston_row(s_port, mn.geomspace(300.0, 3000.0, 600)))
        br = MidBranch(driver=d, vfc=vfc, duct_len=length, confined=False, loss_scale=0.0)
        res = mn.branch_resonances(tp, br)
        notch = C0 / (2 * math.pi) * math.sqrt(s_port / (vfc * (length + 0.85 * a)))
        corner = C0 / (2 * math.pi) * math.sqrt(s_port / (vfc * (length + 0.85 * a + 8 * a / (3 * math.pi))))
        self.assertEqual(len(res["branch_hz"]), 1)
        self.assertAlmostEqual(res["branch_hz"][0] / notch, 1.0, delta=0.005)
        self.assertAlmostEqual(res["corner_hz"][0] / corner, 1.0, delta=0.01)
        zb = mn.branch_impedance(tp, br)
        i = min(range(len(tp.freqs)), key=lambda j: abs(zb[j]))
        self.assertAlmostEqual(tp.freqs[i] / notch, 1.0, delta=0.005)


@unittest.skipUnless(os.path.exists(SAMPLE), "no solver sample at runs/probes/mid/dev/sample.jsonl")
class SolverSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = mn.load_rows(SAMPLE)
        cls.tps = [TwoPort(r) for r in cls.rows]

    def test_reciprocity(self):
        for tp in self.tps:
            err = sorted(abs(a - b) / abs(a) for a, b in zip(tp.z["throat"]["mid"], tp.z["mid"]["throat"]))
            self.assertLess(err[len(err) // 2], 0.03, tp.id)

    def test_power_is_half_the_real_part_of_the_self_impedance(self):
        for row, tp in zip(self.rows, self.tps):
            for name in ("mid", "throat"):
                for w, z in zip(row["power"][name], tp.z[name][name]):
                    self.assertAlmostEqual(w / (0.5 * z.real), 1.0, places=6)
                    self.assertGreater(z.real, 0.0)

    def test_passive_two_port(self):
        # A passive two-port's resistance matrix is positive semi-definite: no drive combination makes power.
        for tp in self.tps:
            for i in range(len(tp.freqs)):
                rtt, rmm = tp.z["throat"]["throat"][i].real, tp.z["mid"]["mid"][i].real
                rx = 0.5 * (tp.z["throat"]["mid"][i] + tp.z["mid"]["throat"][i]).real
                self.assertGreaterEqual(rtt * rmm - rx * rx, -0.05 * rtt * rmm, f"{tp.id} at {tp.freqs[i]:.0f} Hz")

    def test_blocked_port_leaves_the_throat_alone(self):
        heavy = replace(generic(), mms=1e6)
        for tp in self.tps:
            tc = mn.throat_change(tp, MidBranch(driver=heavy, vfc=1e-15, duct_len=0.012))
            self.assertLess(max(abs(x) for x in tc["axis_db"] + tc["worst_db"]), 1e-4)

    def test_power_balance_with_the_horn(self):
        d = generic()
        tp = self.tps[0]
        br = MidBranch(driver=d, vb=0.6e-3, vfc=40e-6, duct_len=0.012)
        n = br.drivers(tp)
        for term in ("rigid", "rhoc"):
            sol = mn.solve(tp, br, v_mid=2.83, termination=term)
            for i in range(len(tp.freqs)):
                e = br.elements(tp, i)
                p_in = n * (2.83 * sol.current[i].conjugate()).real
                lost = n * abs(sol.current[i]) ** 2 * d.re + n * d.rms * abs(sol.v_cone[i]) ** 2 + e["z_duct"].real * abs(sol.u_mid[i]) ** 2
                to_air = (sol.p_mid[i] * sol.u_mid[i].conjugate()).real + (sol.p_throat[i] * sol.u_throat[i].conjugate()).real
                absorbed = abs(sol.p_throat[i]) ** 2 * (tp.throat_area / (RHO * C0)) if term == "rhoc" else 0.0
                self.assertAlmostEqual((lost + to_air + absorbed) / p_in, 1.0, places=9)
                self.assertGreater(to_air, 0.0)

    def test_resampled_notch_is_where_the_branch_resonates(self):
        tp = mn.resample(self.tps[0], per_octave=48.0)
        br = MidBranch(driver=generic(), vb=0.6e-3, vfc=40e-6, duct_len=0.012)
        res = mn.branch_resonances(tp, br)
        # Two series resonances: the driver in its 0.6 L box (207 Hz) and the duct against the chamber.
        self.assertEqual(len(res["branch_hz"]), 2)
        d = generic()
        self.assertAlmostEqual(res["branch_hz"][0] / (d.fs * math.sqrt(1 + d.vas / 0.6e-3)), 1.0, delta=0.03)
        tc = mn.throat_change(tp, br)
        i = min(range(len(tp.freqs)), key=lambda j: tc["axis_db"][j])
        self.assertLess(tc["axis_db"][i], -10.0)
        # For this chamber and duct the notch sits between the midrange's corner and the branch's own resonance.
        self.assertLess(res["corner_hz"][-1], tp.freqs[i])
        self.assertLess(tp.freqs[i], res["branch_hz"][-1] * 1.02)

    def test_summary_runs(self):
        d = generic()
        for tp in self.tps:
            s = mn.summarize(tp, MidBranch(driver=d, vb=0.6e-3, vfc=40e-6, duct_len=0.012))
            self.assertTrue(all(math.isfinite(v) for v in s.values() if isinstance(v, float)), s)


if __name__ == "__main__":
    unittest.main(verbosity=1)
