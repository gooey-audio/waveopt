"""The report kit: texts with bound numbers, pages that fit, and the checks."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from probes import reportkit as rk  # noqa: E402

PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082")


def drawing(height, texts=()):
    """An SVG of the given height with texts at (x, y)."""
    return f'<figure><figcaption>Drawing</figcaption><svg viewBox="0 0 712 {height}">' + "".join(f'<text x="{x}" y="{y}">{t}</text>' for x, y, t in texts) + "</svg></figure>"


def report(tmp, texts, **kw):
    return rk.Report(tmp, out=Path(tmp) / "out", text=texts, **kw)


class Texts(unittest.TestCase):
    def test_a_bound_number_fills_its_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"a": ["Title", "<p>within {err:.1f} dB at {fc} Hz</p>"]})
            rep.values(err=1.2949, fc=1200)
            s = rep.section("a")
            self.assertIn("within 1.3 dB at 1200 Hz", s.blocks[0])
            self.assertEqual(rep.problems, [])

    def test_an_unbound_placeholder_is_a_problem_and_stays_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"a": ["Title", "<p>{missing:.1f} dB</p>"]})
            s = rep.section("a")
            self.assertIn("{missing:.1f}", s.blocks[0])
            self.assertEqual(rep.problems, [("texts", "text 'a' quotes {missing}, which has no value bound")])

    def test_lists_of_texts_are_filled_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"rows": [["Crossover", "{fc_khz:.1f} kHz"]]})
            rep.value("fc_khz", 1.2)
            self.assertEqual(rep.text("rows"), [["Crossover", "1.2 kHz"]])

    def test_a_missing_key_and_an_unused_key_are_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"a": ["Title", ""], "stale": "<p>old</p>"})
            rep.section("a").text("gone")
            rep.write(use_browser=False)
            kinds = [w for _, w in rep.problems]
            self.assertIn("text.json has no 'gone'", kinds)
            self.assertIn("text.json has 'stale', which nothing in the report uses", kinds)


class Pages(unittest.TestCase):
    def build(self, tmp, heights, limit=1000):
        texts = {"head": ["Report", "<p>lead</p>"], **{f"s{i}": [f"Section {i}", ""] for i in range(len(heights))}}
        rep = report(tmp, texts, limit=limit)
        for i, hs in enumerate(heights):
            s = rep.section(f"s{i}")
            for h in hs:
                s.add(drawing(h))
        return rep, rep.write(use_browser=False)

    def test_sections_are_packed_into_pages_under_the_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = self.build(tmp, [[250], [250], [250], [250]])
            self.assertEqual([p["sections"] for p in m["pages"]], [["s0", "s1"], ["s2", "s3"]])
            self.assertTrue(all(p["height"] <= 1000 for p in m["pages"]))
            self.assertEqual(rep.problems, [])
            self.assertTrue(all(Path(p["file"]).exists() for p in m["pages"]))
            self.assertEqual(json.loads((Path(tmp) / "out" / "report.pages.json").read_text())["pages"], m["pages"])

    def test_a_section_taller_than_a_page_breaks_between_blocks_and_repeats_its_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = self.build(tmp, [[500, 500, 500]])
            self.assertEqual(len(m["pages"]), 3)
            self.assertIn("Section 0 (continued)", Path(m["pages"][1]["file"]).read_text())
            self.assertNotIn("(continued)", Path(m["pages"][0]["file"]).read_text())
            self.assertEqual(rep.problems, [])

    def test_a_block_taller_than_a_page_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, _ = self.build(tmp, [[1500]])
            self.assertTrue(any("more than a page" in w for _, w in rep.problems))

    def test_a_heading_stays_with_the_block_after_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"a": ["Title", ""]}, limit=1000)
            s = rep.section("a")
            s.add(drawing(500)).add(drawing(200))
            s.heading("Sub-heading")
            s.add(drawing(300))
            m = rep.write(use_browser=False)
            second = Path(m["pages"][1]["file"]).read_text()
            self.assertIn("<h3>Sub-heading</h3>", second)
            self.assertNotIn("<h3>Sub-heading</h3>", Path(m["pages"][0]["file"]).read_text())

    def test_old_pages_of_the_same_report_are_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.build(tmp, [[300], [300], [300], [300]])
            _, m = self.build(tmp, [[300]])
            self.assertEqual(sorted(p.name for p in (Path(tmp) / "out").glob("report-*.html")), [Path(p["file"]).name for p in m["pages"]])

    def test_the_whole_report_embeds_its_images_and_the_pages_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "shot.png"
            img.write_bytes(PNG)
            rep = report(tmp, {"a": ["Title", ""]})
            rep.section("a").image(img, "A shot").image(Path(tmp) / "none.png", "Missing")
            m = rep.write(use_browser=False)
            self.assertIn("data:image/png;base64,", Path(m["whole"]).read_text())
            self.assertIn(f'src="{img}"', Path(m["pages"][0]["file"]).read_text())
            self.assertTrue(any("none.png does not exist" in w for _, w in rep.problems))


@unittest.skipUnless(rk.browser(), "no headless browser on this machine")
class Measured(unittest.TestCase):
    def test_overlapping_labels_and_a_label_outside_its_drawing_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"a": ["Title", ""]})
            rep.section("a").add(drawing(120, [(40, 40, "Sum"), (44, 44, "Midranges"), (300, 40, "apart"), (700, 80, "runs off the edge")]))
            rep.write()
            found = [w for k, w in rep.problems if k == "labels"]
            self.assertIn("'Drawing': 'Sum' and 'Midranges' overlap", found)
            self.assertIn("'Drawing': 'runs off the edge' is outside the drawing", found)
            self.assertEqual(len(found), 2)

    def test_a_page_height_is_measured(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = report(tmp, {"a": ["Title", ""]})
            rep.section("a").add(drawing(400))
            m = rep.write()
            self.assertTrue(m["pages"][0]["measured"])
            self.assertTrue(400 < m["pages"][0]["height"] < 560, m["pages"][0]["height"])


if __name__ == "__main__":
    unittest.main()
