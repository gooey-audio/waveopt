"""Write the fixture web/tests/parity.test.ts checks the in-browser solver against.

Runs preset 0 on the Quick tier through the studio pipeline with the native
Rust backend (horn-cli + horn-bem release builds) and stores the per-frequency
SPL and impedance at full precision next to the Python analysis.

    cargo build --release -p horn-cli -p horn-bem
    python/.venv/bin/python scripts/dev/browser_parity_fixture.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

import numpy as np  # noqa: E402

from waveopt_studio import geometry, metrics  # noqa: E402
from waveopt_studio.jobs import JobManager  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

OUT = ROOT / "web" / "tests" / "fixtures" / "parity_quick.json"


def main() -> None:
    design = geometry.presets()[0]
    with tempfile.TemporaryDirectory() as tmp:
        manager = JobManager({"rust": RustBem()}, cache_dir=Path(tmp))
        job = manager.submit(design, "quick", "rust")
        while job.state not in ("done", "error", "cancelled"):
            time.sleep(0.1)
    if job.state != "done":
        raise SystemExit(f"job {job.state}: {job.error}")
    rows = [
        {
            "freq": r["freq"],
            "spl_h": [round(float(x), 6) for x in metrics.spl(r["h"])],
            "spl_v": [round(float(x), 6) for x in metrics.spl(r["v"])],
            "z": [float(r["z"].real), float(r["z"].imag)],
        }
        for r in job.results
    ]
    mesh = next(e for e in job.events if e["type"] == "mesh")
    bem = geometry.bem_mesh(design, "quick")
    area = float(np.pi * (bem.get("source_radius", bem["throat_radius"]) / 1000.0) ** 2)
    fixture = {"design": design, "tier": "quick", "mesh": mesh["summary"], "throat_area_m2": area, "rows": rows, "analysis": job.analysis}
    OUT.write_text(json.dumps(fixture, allow_nan=False, default=float))
    print(f"wrote {OUT.relative_to(ROOT)} · score {job.analysis['score']}")


if __name__ == "__main__":
    main()
