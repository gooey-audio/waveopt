"""The driver data comes from the speakers driver library, through a generated snapshot."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from probes import drivers, midnet as mn  # noqa: E402

ENTRY = {
    "schema": 1,
    "slug": "maker-m4-8",
    "manufacturer": "Maker",
    "model": "M4-8",
    "type": "midrange",
    "nominal_ohms": 8,
    "size_in": 4,
    "ts": {"Fs_hz": 100, "Re_ohm": 5.6, "Le_mH": 0.3, "Qms": 5.0, "Qes": 0.6, "Qts": 0.54, "Vas_l": 2.3, "Sd_cm2": 55, "Xmax_mm": 3, "BL_Tm": None, "Mms_g": None, "Cms_mm_per_N": None, "Rms_kg_s": None, "sensitivity_db_2v83": 88, "power_w_rms": 30},
    "sources": [{"url": "https://example.com/m4.pdf", "title": "data sheet", "retrieved": "2026-12-31"}],
    "mechanical": {"frame_mm": 105, "frame_shape": "round", "depth_mm": 55, "cutout_mm": None, "closed_back": None, "notes": ""},
    "builds": [],
    "studies": ["waveopt: a study"],
}


class Flat(unittest.TestCase):
    def test_a_library_entry_becomes_a_record_the_network_reads(self):
        rec = drivers.flat(drivers.snapshot([ENTRY])[0])
        self.assertEqual(rec["name"], "Maker M4-8")
        self.assertEqual(rec["source"], "https://example.com/m4.pdf")
        self.assertEqual((rec["frame_mm"], rec["depth_mm"], rec["nominal_ohm"]), (105, 55, 8))
        d = mn.Driver.from_dict(rec)
        self.assertAlmostEqual(d.fs, 100, places=6)
        self.assertAlmostEqual(d.qes, 0.6, places=6)

    def test_an_unpublished_value_is_left_out_not_zero(self):
        rec = drivers.flat(drivers.snapshot([ENTRY])[0])
        for key in ("bl_tm", "mms_g", "cms_mm_per_n", "rms_kg_s", "closed_back", "cutout_mm"):
            self.assertNotIn(key, rec)

    def test_scope_follows_the_studies_list(self):
        self.assertTrue(drivers.in_scope(ENTRY, "waveopt"))
        self.assertFalse(drivers.in_scope({**ENTRY, "studies": []}, "waveopt"))
        self.assertTrue(drivers.in_scope({**ENTRY, "studies": []}, None))


class Sync(unittest.TestCase):
    def test_sync_writes_what_check_accepts_and_check_sees_a_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "drivers"
            (lib / "maker-m4-8").mkdir(parents=True)
            (lib / "maker-m4-8" / "driver.json").write_text(json.dumps(ENTRY))
            lock = Path(tmp) / "lock.json"
            drivers.sync(lib, lock)
            self.assertEqual(drivers.check(lib, lock), [])
            (lib / "maker-m4-8" / "driver.json").write_text(json.dumps({**ENTRY, "size_in": 5}))
            self.assertEqual(drivers.check(lib, lock), ["maker-m4-8: differs from the library"])

    def test_a_slug_must_match_its_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "other").mkdir()
            (Path(tmp) / "other" / "driver.json").write_text(json.dumps(ENTRY))
            with self.assertRaises(ValueError):
                drivers.read_library(Path(tmp))


class Snapshot(unittest.TestCase):
    def test_every_name_of_an_earlier_result_still_loads(self):
        loaded = mn.load_drivers()
        for slug, name in drivers.names().items():
            self.assertIn(name, loaded, slug)
        self.assertTrue(loaded["Generic 4 in midrange"].placeholder)

    def test_the_snapshot_names_the_library_commit(self):
        self.assertRegex(drivers.library_commit() or "", r"^[0-9a-f]{40}$")

    def test_the_whole_library_loads_where_the_network_can_model_it(self):
        everything = mn.load_drivers(scope=None)
        self.assertGreater(len(everything), len(mn.load_drivers()))


if __name__ == "__main__":
    unittest.main()
