"""Cabinet panel vibration: thin wrapper around `horn-cli box vibration`.

The solver is the Rust crate `horn-fem` (the same code runs in the browser
via wasm). `validate` asks the CLI to check and normalise the structure
settings; `run` streams its NDJSON progress to `emit` and kills it on
cancel. The original Python implementation lives on in `vibro_reference`
as the parity reference.

`structural_metric` is the enclosure search's panel figure (enclosure
search M6): the walls' radiated-power proxy relative to the direct sound,
from one quick uniform-pressure run (`SEARCH_STRUCTURE`).
"""

from __future__ import annotations

import copy
import json
import math
import subprocess
import threading
import time
from functools import lru_cache

from .beat.worker import Cancelled
from .config import horn_cli

VERSION = 3

#: horn-fem settings of the search's structural screen: coarse mesh, the
#: lumped (uniform) box pressure, no wall radiation BEM, no unbraced run and
#: no velocity field. They override the design's own `structure` settings;
#: its braces, shelves, materials and panels are kept.
SEARCH_STRUCTURE = {
    "divisions": 10,
    "modes": 48,
    "pressure": "uniform",
    "f_min": 60.0,
    "f_max": 1000.0,
    "n_freqs": 24,
    "radiation": False,
    "compare_unbraced": False,
    "field": False,
}

#: Band (Hz) of `panel_rad_rel_db`.
METRIC_BAND_HZ = (100.0, 1000.0)
BAND_EDGE_REL = 1e-9  # band edges include sweep points within this relative distance

#: Air density and speed of sound of horn-lem (`horn_lem::RHO`, `C`).
RHO = 1.21
C = 343.0
P_REF = 20e-6


def _check(design: dict) -> dict:
    proc = subprocess.run(
        [horn_cli(), "box", "vibration", "-", "--check"],
        input=json.dumps(design),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        lines = proc.stderr.strip().splitlines()
        raise ValueError(lines[-1] if lines else "horn-cli vibration check failed")
    return json.loads(proc.stdout)


def validate(design: dict) -> dict:
    """Normalised `design.structure` settings; ValueError on any problem."""
    if not isinstance(design, dict):
        raise ValueError("vibration analysis requires an enclosure design")
    result = _check(design)
    if result["errors"]:
        raise ValueError("; ".join(result["errors"]))
    return result["structure"]


@lru_cache(maxsize=1)
def materials() -> list[dict]:
    proc = subprocess.run([horn_cli(), "box", "materials"], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "horn-cli box materials failed")
    return json.loads(proc.stdout)


def run(design: dict, emit, cancel: threading.Event | None = None, radiation_backend=None) -> dict:
    """Solve every variant, forwarding `status` / `freq` events to `emit`.

    Wall radiation runs inside horn-cli (horn-bem); `radiation_backend` is
    accepted for API compatibility and ignored.
    """
    proc = subprocess.Popen(
        [horn_cli(), "box", "vibration", "-", "--progress"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin and proc.stdout and proc.stderr

    def killer():
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.kill()
                return
            time.sleep(0.1)

    threading.Thread(target=killer, daemon=True).start()
    try:
        proc.stdin.write(json.dumps(design))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    analysis = None
    for line in proc.stdout:
        if not line.strip():
            continue
        msg = json.loads(line)
        kind = msg.pop("type")
        if kind == "analysis":
            analysis = msg["analysis"]
        else:
            emit(kind, **msg)
    rc = proc.wait()
    if cancel is not None and cancel.is_set():
        raise Cancelled("cancelled")
    if rc != 0 or analysis is None:
        lines = proc.stderr.read().strip().splitlines()
        message = lines[-1] if lines else f"horn-cli exited {rc}"
        raise ValueError(message.removeprefix("Error: "))
    return analysis


def structural_metric(design: dict, settings: dict | None = None, band_hz: tuple[float, float] = METRIC_BAND_HZ, cancel: threading.Event | None = None) -> dict:
    """Panel radiation relative to the direct sound, in dB:

        panel_rad_rel_db = 10·log10(⟨radiated_power_proxy_w⟩ / ⟨P_direct⟩)

    with ⟨·⟩ the mean over the sweep frequencies inside `band_hz`
    (100–1000 Hz, both edges included to a relative 1e-9, so a sweep end
    point an ulp past 1000 Hz still counts), the walls' proxy ρc·Σ A|v|² from horn-fem and
    `P_direct = p²·2πr²/(ρc)`, the half-space power of the lumped on-axis
    pressure p at `sim.distance` (`lem.spl`, solved in half space on the same
    frequencies whatever `sim.space` says). Lower is better; the scorer's
    `structure` term reads it (`enclosure_score`, ramp −30 → −12 dB).

    horn-fem runs with `SEARCH_STRUCTURE` (then `settings`) over the design's
    `structure`. Returns the figure, the same ratio per wall
    (`wall_rad_rel_db`), the sweep frequencies it averaged
    (`band_frequencies_hz`), the curves it came from and the seconds each solve
    took.
    """
    from . import geometry

    d = copy.deepcopy(design)
    st = {**(d.get("structure") or {}), **SEARCH_STRUCTURE, **(settings or {})}
    d["structure"] = st
    t0 = time.perf_counter()
    analysis = run(d, lambda *a, **k: None, cancel)
    fem_s = time.perf_counter() - t0
    v = analysis["variants"]["braced"]
    freqs = v["frequencies_hz"]
    prad = v["radiated_power_proxy_w"]
    ld = copy.deepcopy(design)
    ld.pop("structure", None)
    sim = ld.setdefault("sim", {})
    sim.update(f_lo=float(st["f_min"]), f_hi=float(st["f_max"]), n=int(st["n_freqs"]), space="half")
    t1 = time.perf_counter()
    lem = geometry.lem_solve(ld)
    lem_s = time.perf_counter() - t1
    if len(lem["freqs"]) != len(freqs) or any(abs(a / b - 1.0) > 1e-9 for a, b in zip(lem["freqs"], freqs)):
        raise ValueError("lumped and structural sweeps disagree")
    r = float(sim.get("distance", 1.0))
    direct = [(P_REF * 10.0 ** (spl / 20.0)) ** 2 * 2.0 * math.pi * r * r / (RHO * C) for spl in lem["spl"]]
    lo, hi = band_hz
    # Relative edge tolerance: horn-fem's geometric sweep lands its end
    # points an ulp off (60·(1000/60) = 1000.0000000000001), which a strict
    # comparison would drop from the band.
    idx = [i for i, f in enumerate(freqs) if lo * (1.0 - BAND_EDGE_REL) <= f <= hi * (1.0 + BAND_EDGE_REL)]
    if not idx:
        raise ValueError(f"no structural frequencies inside {lo:g}–{hi:g} Hz")
    num = sum(prad[i] for i in idx) / len(idx)
    den = sum(direct[i] for i in idx) / len(idx)
    rel = 10.0 * math.log10(max(num, 1e-300) / den)
    walls = {p["name"]: 10.0 * math.log10(max(sum(p["radiated_power_proxy_w"][i] for i in idx) / len(idx), 1e-300) / den) for p in v["panels"]}
    return {
        "panel_rad_rel_db": rel,
        "wall_rad_rel_db": walls,
        "band_hz": [lo, hi],
        "band_frequencies_hz": [freqs[i] for i in idx],
        "frequencies_hz": freqs,
        "radiated_power_proxy_w": prad,
        "direct_power_w": direct,
        "brace_mass_kg": v["brace_mass_kg"],
        "brace_volume_l": v["brace_volume_l"],
        "structural_dofs": v["structural_dofs"],
        "settings": {k: st[k] for k in SEARCH_STRUCTURE},
        "seconds": {"fem": fem_s, "lem": lem_s},
    }
