#!/usr/bin/env python3
"""{{title}}: <one sentence on the question this study answers>.

    python3 tools/acoustic-probes/studies/{{name}}/study.py            # from the repository root

Reads rows that `acoustic-probes` wrote under runs/probes/{{slug}}/ and writes its tables there too.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # tools/acoustic-probes, for the `probes` library
from probes import paths  # noqa: E402

OUT = paths.RUNS / "{{slug}}"  # results stay under the git-ignored runs/probes/


def main():
    text = json.loads((HERE / "text.json").read_text())
    print(text["head"][0])
    print("results:", OUT)


if __name__ == "__main__":
    main()
