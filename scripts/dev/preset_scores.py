#!/usr/bin/env python3
"""Precompute every built-in waveguide preset's BEM score for the /presets page.

Solves each preset (horn-cli `wg presets`, UI order) at the Quick and Full tiers with the native horn-bem solver
and the studio score (metrics.py), and renders a thumbnail of its printable body. Lens presets are slow (tens of
minutes and several GB each), so they are listed unscored unless --lens is given; they then use the lens tiers, as the
studio does. Writes

    web/public/presets/scores.json     one row per preset: scores, sub-scores, beamwidth curves, design, hash; a
                                       phase plug preset also gets `plug_off` (the same design with the plug off)
                                       and on-axis and Re(Z) curves for both
    web/public/presets/thumbs/H.webp   thumbnail of the preset with hash H

Solves are cached by design hash under runs/preset-scores, so a rerun only solves what changed. Rerun after
changing a preset, the geometry, the mesher or the score; python/tests/test_preset_scores.py fails
while the published scores are stale. From the repository root, with the studio venv and release binaries:

    cargo build --release -p horn-cli -p horn-bem
    python/.venv/bin/python scripts/dev/preset_scores.py [--threads N] [--lens]
"""

from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

WAVEOPT = Path(__file__).resolve().parents[2]
OUT = WAVEOPT / "web" / "public" / "presets"
os.environ.setdefault("WAVEOPT_HORN_CLI", str(WAVEOPT / "target" / "release" / "horn-cli"))
os.environ.setdefault("WAVEOPT_HORN_BEM", str(WAVEOPT / "target" / "release" / "horn-bem"))
os.environ.setdefault("WAVEOPT_RUNS", str(WAVEOPT / "runs" / "preset-scores" / "runs"))
sys.path.insert(0, str(WAVEOPT / "python"))
sys.path.insert(0, str(WAVEOPT / "scripts" / "search"))

from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.jobs import MESH_VERSION, METRICS_VERSION, TIERS, JobManager  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

THUMB = 160  # px (shown at 80 CSS px)


def preset_hash(design: dict) -> str:
    """Changes whenever the preset, the mesher or the score changes (the test compares it)."""
    return geometry.design_hash(design, METRICS_VERSION, MESH_VERSION)


def tiers_for(design: dict) -> dict[str, str]:
    lens = bool((design.get("lens") or {}).get("enabled"))
    return {"quick": "lens-quick" if lens else "quick", "full": "lens-full" if lens else "full"}


def has_plug(design: dict) -> bool:
    return bool((design.get("phase_plug") or {}).get("enabled"))


def without_plug(design: dict) -> dict:
    d = json.loads(json.dumps(design))
    d["phase_plug"]["enabled"] = False
    return d


def solve(mgr: JobManager, design: dict, tier: str, curves: bool = False) -> dict:
    """One tier's score and beamwidth; `curves` adds the on-axis response and Re(Z) (phase plug comparisons)."""
    t0 = time.time()
    job = mgr.submit(design, tier, "rust", supersede=False)
    while job.state not in ("done", "error", "cancelled"):
        time.sleep(0.2)
    if job.state != "done":
        return {"tier": tier, "error": job.error or job.state}
    a = job.analysis
    mesh = next((e for e in job.events if e.get("type") == "mesh"), {}).get("summary") or {}
    return {
        "tier": tier,
        "score": a["score"],
        "verdict": a["verdict"],
        "subscores": {k: round(v, 3) for k, v in a["subscores"].items()},
        "median_beamwidth": [round(v, 1) for v in a["median_beamwidth"]],
        "freqs": [round(f, 1) for f in a["freqs"]],
        "beamwidth_h": [round(v, 1) for v in a["beamwidth_h"]],
        "beamwidth_v": [round(v, 1) for v in a["beamwidth_v"]],
        "notes_good": a["notes_good"],
        "notes_bad": a["notes_bad"],
        "triangles": mesh.get("triangles"),
        "symmetry": mesh.get("symmetry"),
        "elapsed_s": round(time.time() - t0, 1),
    } | ({
        "on_axis": [round(v, 2) for v in a["spin"]["on_axis"]],
        "impedance_re": [round(v, 3) for v in a["impedance_norm"]["re"]],
    } if curves else {})


def thumbnail(design: dict) -> bytes:
    from PIL import Image

    from library import render

    buf = io.BytesIO()
    Image.open(io.BytesIO(render(design, THUMB))).save(buf, "WEBP", quality=82, method=6)
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--lens", action="store_true", help="also solve the lens presets (slow)")
    args = ap.parse_args()

    mgr = JobManager({"rust": RustBem(threads=args.threads)}, cache_dir=WAVEOPT / "runs" / "preset-scores" / "jobs")
    (OUT / "thumbs").mkdir(parents=True, exist_ok=True)

    rows = []
    for i, d in enumerate(geometry.presets()):
        h = preset_hash(d)
        t = tiers_for(d)
        skip = "lens presets take tens of minutes to solve; simulate it in the studio" if t["full"] != "full" and not args.lens else None
        row = {
            "index": i,
            "name": d["name"],
            "hash": h,
            "driver": d["print"]["driver"]["kind"],
            "mount": d["mount"]["mode"],
            "shape": d["rim"]["shape"],
            "rim_mm": [round(d["rim"]["width"], 1), round(d["rim"]["height"], 1)],
            "depth_mm": round(d["depth"], 1),
            "throat": [round(d["throat"]["diameter"], 1), round(d["throat"]["angle_deg"], 1)],
            "lens": t["full"] != "full",
            "quick": solve(mgr, d, t["quick"], has_plug(d)) if skip is None else {"tier": t["quick"], "skipped": skip},
            "full": solve(mgr, d, t["full"], has_plug(d)) if skip is None else {"tier": t["full"], "skipped": skip},
            "thumb": f"thumbs/{h}.webp",
            "design": d,
        }
        if has_plug(d) and skip is None:
            # The same design with the plug switched off, for the page's with/without comparison.
            off = without_plug(d)
            row["plug_off"] = {"quick": solve(mgr, off, t["quick"], True), "full": solve(mgr, off, t["full"], True)}
        (OUT / row["thumb"]).write_bytes(thumbnail(d))
        q, f = row["quick"], row["full"]
        print(f"{i:2d} {d['name'][:44]:44} quick {q.get('score', q.get('error', 'skip'))!s:>6}  full {f.get('score', f.get('error', 'skip'))!s:>6}"
              f"  ({f.get('elapsed_s', 0)} s)", flush=True)
        rows.append(row)

    keep = {r["thumb"] for r in rows}
    for f in (OUT / "thumbs").glob("*.webp"):
        if f"thumbs/{f.name}" not in keep:
            f.unlink()

    head = subprocess.run(["git", "-C", str(WAVEOPT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    record = {
        "generated": datetime.date.today().isoformat(),
        "waveopt_commit": head.stdout.strip(),
        "backend": "horn-bem (native Rust collocation Burton-Miller, f32)",
        "tiers": {k: TIERS[k]["label"] for k in ("quick", "full", "lens-quick", "lens-full")},
        "metrics_version": METRICS_VERSION,
        "mesh_version": MESH_VERSION,
        "presets": rows,
    }
    (OUT / "scores.json").write_text(json.dumps(record, separators=(",", ":")) + "\n")
    print(f"wrote {OUT / 'scores.json'} ({len(rows)} presets)")


if __name__ == "__main__":
    main()
