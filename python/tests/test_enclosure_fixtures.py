"""Lumped model against user-provided exports (VituixCAD / WinISD).

Drop pairs into tests/fixtures/enclosure/: `<name>.json` (an enclosure
design, plus an optional "_fixture" block) and `<name>.csv` (or .txt)
exported from the other tool for the same driver and box. See
docs/enclosure.md for the columns. Skipped while the folder is empty.
"""

import csv
import json
import re
from pathlib import Path

import numpy as np
import pytest

from waveopt_studio import geometry

FIXTURES = Path(__file__).parent / "fixtures" / "enclosure"

ALIASES = {
    "freq": ("freq", "frequency", "f", "hz", "freq (hz)", "frequency (hz)"),
    "spl": ("spl", "spl (db)", "spl db", "spl_db", "transfer function magnitude", "magnitude"),
    "z": ("z", "impedance", "|z|", "z (ohm)", "impedance (ohm)", "z_mag", "zmag"),
    "x": ("excursion", "x", "cone excursion", "excursion (mm)", "x (mm)", "excursion_mm"),
}


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", h.strip().strip('"').lower())


def read_export(path: Path) -> dict[str, np.ndarray]:
    """Columns by role from a CSV/TSV/whitespace export with a header row."""
    text = path.read_text(errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "*", ";"))]
    dialect = csv.Sniffer().sniff(lines[0], delimiters=",;\t ") if lines else csv.excel
    rows = list(csv.reader(lines, dialect))
    rows = [[c for c in r if c.strip() != ""] for r in rows]
    head = [_norm(h) for h in rows[0]]
    cols = {}
    for role, names in ALIASES.items():
        for i, h in enumerate(head):
            if h in names or h.split(" (")[0] in names:
                cols[role] = i
                break
    if "freq" not in cols:
        cols["freq"] = 0
    data = np.array([[float(c.replace(",", ".")) if ";" in dialect.delimiter else float(c) for c in r] for r in rows[1:] if r], float)
    return {role: data[:, i] for role, i in cols.items()}


def cases():
    if not FIXTURES.exists():
        return []
    out = []
    for js in sorted(FIXTURES.glob("*.json")):
        for ext in (".csv", ".txt", ".tsv"):
            if js.with_suffix(ext).exists():
                out.append(pytest.param(js, js.with_suffix(ext), id=js.stem))
    return out


CASES = cases()


@pytest.mark.skipif(not CASES, reason="no exports in tests/fixtures/enclosure/ yet")
@pytest.mark.parametrize("design_path,export_path", CASES)
def test_matches_export(design_path, export_path):
    design = json.loads(design_path.read_text())
    fx = design.pop("_fixture", {})
    ref = read_export(export_path)
    f = ref["freq"]
    lo, hi = fx.get("f_lo", max(f.min(), 10.0)), fx.get("f_hi", min(f.max(), 500.0))
    design.setdefault("sim", {}).update({"f_lo": float(lo), "f_hi": float(hi), "n": 400})
    r = geometry.lem_solve(design)
    ff = np.asarray(r["freqs"])
    sel = (f >= lo) & (f <= hi)
    interp = lambda y: np.interp(np.log(f[sel]), np.log(ff), np.asarray(y))
    if "spl" in ref:
        got = interp(r["spl"]) + fx.get("spl_offset_db", 0.0)
        want = ref["spl"][sel]
        if fx.get("normalize_spl"):
            got, want = got - got.max(), want - want.max()
        err = np.abs(got - want)
        assert err.max() < fx.get("spl_tol_db", 0.3), f"SPL off by {err.max():.2f} dB at {f[sel][err.argmax()]:.1f} Hz"
    if "z" in ref:
        rel = np.abs(interp(r["z_mag"]) / ref["z"][sel] - 1)
        assert rel.max() < fx.get("z_tol", 0.02), f"|Z| off by {100 * rel.max():.1f}% at {f[sel][rel.argmax()]:.1f} Hz"
    if "x" in ref and fx.get("check_excursion", True):
        rel = np.abs(interp(r["excursion_mm"]) / ref["x"][sel] - 1)
        assert rel.max() < fx.get("x_tol", 0.03), f"excursion off by {100 * rel.max():.1f}% at {f[sel][rel.argmax()]:.1f} Hz"


def test_reader_handles_tab_and_comma(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("Freq (Hz)\tSPL (dB)\tImpedance (ohm)\n10\t70\t7.1\n20\t80\t9.5\n")
    d = read_export(p)
    assert d["freq"].tolist() == [10, 20] and d["spl"].tolist() == [70, 80] and d["z"].tolist() == [7.1, 9.5]
    q = tmp_path / "b.csv"
    q.write_text("frequency,spl,z\n10,70,7.1\n")
    assert read_export(q)["z"].tolist() == [7.1]
