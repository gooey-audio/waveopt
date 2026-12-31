"""Emit JSONL listening-window metrics for a grid of two-drive mixes on one or more bodies."""

import argparse
import json
from itertools import product
from pathlib import Path

from waveopt_studio.case import load_case
from waveopt_studio.exterior import Mixer, basis, metrics
from waveopt_studio.labelled_exterior import labelled_exterior


def sweep(fields, a, b, gains, delays, phases):
    mixer = Mixer(fields)
    if a == b or not {a, b}.issubset(mixer.ids):
        raise ValueError(f"Choose two distinct IDs from {mixer.ids}")
    # Each candidate uses the same full-body fields. All other patches stay rigid.
    for gain, delay, phase in product(gains, delays, phases):
        drives = {a: {}, b: {"gain": gain, "delayMs": delay, "phaseDeg": phase}}
        for hz, _, pressure, _ in mixer.combine(drives):
            yield {"drives": drives, "hz": hz, **metrics(pressure)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+", help=".waveopt cases or saved fields.json files")
    parser.add_argument("--pair", nargs=2, required=True)
    parser.add_argument("--hz", type=float, nargs="+", help="Required for new BEM solves")
    parser.add_argument("--gain", type=float, nargs="+", default=[0])
    parser.add_argument("--delay-ms", type=float, nargs="+", default=[0])
    parser.add_argument("--phase", type=float, nargs="+", default=[0, 180])
    parser.add_argument("--matrix-mb", type=float, default=1024)
    args = parser.parse_args()
    for path in args.inputs:
        if path.suffix == ".json":
            fields = json.loads(path.read_text())
            if args.hz and set(args.hz) != {row["hz"] for row in fields["rows"]}:
                parser.error(f"{path} does not contain exactly the requested frequencies")
        else:
            if not args.hz:
                parser.error("Pass --hz for new cases")
            fields = basis(labelled_exterior(load_case(path)), args.hz, matrix_mb=args.matrix_mb)
        for row in sweep(fields, *args.pair, args.gain, args.delay_ms, args.phase):
            print(json.dumps({"input": str(path), "mesh": fields["settings"]["mesh_sha256"], **row}, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
