#!/usr/bin/env python3
"""Report of {{title}}.

    python3 tools/acoustic-probes/studies/{{name}}/report.py            # from the repository root
    python3 tools/acoustic-probes/studies/{{name}}/report.py --strict   # fail if a check finds a problem

Writes runs/probes/{{slug}}/report.html (whole, standalone), one page per group of sections that fits the
chat's frame, and report.pages.json, which lists the pages with their heights. See `probes/reportkit.py`.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # tools/acoustic-probes, for the `probes` library
from probes import paths  # noqa: E402
from probes.charts import clip_line_chart  # noqa: E402
from probes.reportkit import Report  # noqa: E402

OUT = paths.RUNS / "{{slug}}"


def results(s):
    """One section. Each `add`, `table` or `text` is a block; pages break between blocks."""
    freqs = [200 * 25 ** (k / 29) for k in range(30)]  # 200 Hz to 5 kHz
    curve = [0.0 for _ in freqs]  # replace with numbers read from OUT
    s.add(clip_line_chart("What was measured", "What the curve is, and under which conditions.", [("Series", "var(--c1)", freqs, curve)], "Frequency (Hz)", "dB", (-6, 6), [200, 500, 1000, 2000, 5000], zero=0))
    s.report.value("worst_db", max(abs(v) for v in curve))  # text.json quotes it as {worst_db:.1f}
    s.text("results_after")


def main():
    rep = Report(HERE, out=OUT)  # texts from text.json beside this file
    results(rep.section("results"))
    rep.cli()


if __name__ == "__main__":
    main()
