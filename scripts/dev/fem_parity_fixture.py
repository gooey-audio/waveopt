"""Write the horn-fem parity fixtures (input designs) under
python/tests/fixtures/vibration/: presets × uniform/coupled × braced /
unbraced × edge supports, on coarse meshes so the dense Python reference
stays quick. Run from the repo root with the studio venv:

    python/.venv/bin/python scripts/dev/fem_parity_fixture.py
"""

import json
from pathlib import Path

from waveopt_studio import geometry

OUT = Path(__file__).resolve().parents[2] / "python" / "tests" / "fixtures" / "vibration"
CASES = [
    ("closed_uniform", 1, "uniform", True, "clamped", 8),
    ("closed_coupled", 1, "coupled", True, "elastic", 8),
    ("vented_uniform", 0, "uniform", False, "simply_supported", 6),
    ("vented_coupled", 0, "coupled", True, "clamped", 8),
    ("pr_uniform", 2, "uniform", True, "elastic", 6),
    ("pr_coupled", 2, "coupled", False, "clamped", 6),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    presets = geometry.enclosure_presets()
    for name, preset, pressure, braced, support, divisions in CASES:
        d = presets[preset]
        d["structure"] = {
            "divisions": divisions,
            "modes": 32,
            "n_freqs": 16,
            "f_max": 800,
            "pressure": pressure,
            "support": support,
            "braces": [{"axis": "x", "u": 0.45, "v": 0.5}] if braced else [],
        }
        (OUT / f"{name}.json").write_text(json.dumps(d, indent=1) + "\n")
        print(name)


if __name__ == "__main__":
    main()
