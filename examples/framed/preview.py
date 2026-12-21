"""Regenerate the interactive Vercel preview from the native, full-body smoke solve.

Run from the repository root with PYTHONPATH=python python3 examples/framed/preview.py.
"""
import gzip
import json
from pathlib import Path

from waveopt_studio.exterior import basis
from waveopt_studio.exterior_api import example

if __name__ == "__main__":
    smoke = example("smoke").body()
    data = basis(smoke, [43, 500, 1500, 2600, 4000, 4650, 4700, 5500, 6000])
    data.update(smoke=smoke, full=example("full").body())
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    Path(__file__).with_name("preview.json.gz").write_bytes(gzip.compress(raw, mtime=0))
