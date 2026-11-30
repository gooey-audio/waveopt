"""The /presets page's precomputed scores (web/public/presets/scores.json) must match the current presets.

Each row stores a hash of its preset design plus the score and mesh versions, so this fails when a preset is added,
removed, reordered or edited, or when the score or mesher version moves, without rerunning
`scripts/dev/preset_scores.py`.
"""

import json
from pathlib import Path

from waveopt_studio import geometry
from waveopt_studio.jobs import MESH_VERSION, METRICS_VERSION

SCORES = Path(__file__).resolve().parents[2] / "web" / "public" / "presets" / "scores.json"
RERUN = "stale: rerun python/.venv/bin/python scripts/dev/preset_scores.py"


def test_preset_scores_cover_every_preset_in_order():
    rows = json.loads(SCORES.read_text())["presets"]
    assert [r["name"] for r in rows] == [d["name"] for d in geometry.presets()], RERUN


def test_preset_scores_match_the_current_designs():
    rows = {r["name"]: r for r in json.loads(SCORES.read_text())["presets"]}
    stale = [d["name"] for d in geometry.presets()
             if rows.get(d["name"], {}).get("hash") != geometry.design_hash(d, METRICS_VERSION, MESH_VERSION)]
    assert not stale, f"{RERUN} ({', '.join(stale)})"


def test_every_preset_has_scores_and_a_thumbnail():
    for r in json.loads(SCORES.read_text())["presets"]:
        for tier in ("quick", "full"):
            # Lens presets are listed unscored unless the script ran with --lens.
            assert "score" in r[tier] or (r["lens"] and "skipped" in r[tier]), f"{r['name']} {tier}: {r[tier].get('error')}"
        assert (SCORES.parent / r["thumb"]).is_file(), r["thumb"]
