"""Stale statements about the enclosure solver (docs/enclosure-search-plan.md, M10).

Before the enclosure search, the docs and code said in many places that the lumped model, the
BEM job or horn-fem handles "one driver", and that `enclosure_metrics.analyze` returns
"score: None". Both have since changed, so this test greps the docs and the code that describes
the solver for those phrases and allows only the hits listed below, matched by file and text
(not by line number). The plan itself is excluded, because its Context records what existed
on 2026-11-08 and quotes this command; so are this file (it holds the phrases) and the
virtualenv and bytecode folders. A new allowlist entry needs a one-line reason.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PATTERNS = ("one driver", "score: None")
SEARCHED = ("docs", "crates/horn-fem", "python")
EXCLUDE_FILES = ("enclosure-search-plan.md", "test_docs_stale.py")
EXCLUDE_DIRS = ("__pycache__", ".venv")

# (path from the repository root, text on the line, reason it is not stale)
ALLOWED = (
    ("python/waveopt_studio/vibro_reference.py", "tie braces and one driver",
     "the Python reference model's own scope, not a statement about the enclosure solver"),
    ("python/waveopt_studio/jobs.py", "driven together as one driver",
     "the uploads note: cones of an upload on one slot are driven together (kept by M3)"),
    ("python/tests/test_enclosure_jobs.py", "driven together as one driver",
     "the test that pins the uploads note above"),
)


def grep_hits() -> list[tuple[str, str]]:
    """(path, line text) of every match, as `grep -rnI` finds them."""
    cmd = ["grep", "-rnI"]
    for p in PATTERNS:
        cmd += ["-e", p]
    cmd += [f"--exclude={f}" for f in EXCLUDE_FILES]
    cmd += [f"--exclude-dir={d}" for d in EXCLUDE_DIRS]
    cmd += list(SEARCHED)
    res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    assert res.returncode in (0, 1), res.stderr  # 1 = no match
    hits = []
    for line in res.stdout.splitlines():
        path, _lineno, text = line.split(":", 2)
        hits.append((path, text))
    return hits


def allowed(path: str, text: str) -> bool:
    return any(path == p and t in text for p, t, _why in ALLOWED)


@pytest.mark.skipif(shutil.which("grep") is None, reason="needs grep")
def test_no_stale_one_driver_or_score_none_statements():
    hits = grep_hits()
    stale = [f"{p}: {t.strip()}" for p, t in hits if not allowed(p, t)]
    assert not stale, "stale statements (reword them, or allow them below with a reason):\n" + "\n".join(stale)
    # Keep the allowlist exact: an entry that no longer matches should go.
    unused = [f"{p}: {t}" for p, t, _ in ALLOWED if not any(hp == p and t in ht for hp, ht in hits)]
    assert not unused, "allowlist entries with no match (remove them):\n" + "\n".join(unused)


def test_every_allowlist_entry_has_a_reason():
    for path, text, why in ALLOWED:
        assert (ROOT / path).is_file(), path
        assert text and why.strip(), path
