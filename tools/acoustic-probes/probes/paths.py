"""Where things live. Every path constant of the library is here.

Results stay under the git-ignored `runs/probes/`; nothing in this tree is written by a solve.
"""

from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent  # tools/acoustic-probes
ROOT = TOOL.parent.parent  # the repository
DATA = TOOL / "data"
DRIVERS = DATA / "drivers.json"
STUDIES = TOOL / "studies"
TEMPLATE = STUDIES / "_template"
RUNS = ROOT / "runs" / "probes"
MID = RUNS / "mid"  # the mid-entry studies' results
HORN_CLI = ROOT / "target" / "release" / "horn-cli"
