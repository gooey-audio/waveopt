"""Paths and environment for WaveOpt Studio."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON_DIR = ROOT / "python"
WEB_DIST = ROOT / "web" / "dist"
RUNS_DIR = Path(os.environ.get("WAVEOPT_RUNS", ROOT / "runs"))
DESIGNS_DIR = Path(os.environ.get("WAVEOPT_DESIGNS", ROOT / "designs"))


def horn_cli() -> str:
    """Path to the horn-cli binary (release build preferred)."""
    env = os.environ.get("WAVEOPT_HORN_CLI")
    if env:
        return env
    for profile in ("release", "debug"):
        p = ROOT / "target" / profile / "horn-cli"
        if p.exists():
            return str(p)
    found = shutil.which("horn-cli")
    if found:
        return found
    raise FileNotFoundError("horn-cli not built; run `cargo build --release -p horn-cli`")


def horn_bem() -> str | None:
    env = os.environ.get("WAVEOPT_HORN_BEM")
    if env:
        return env
    for profile in ("release", "debug"):
        p = ROOT / "target" / profile / "horn-bem"
        if p.exists():
            return str(p)
    return shutil.which("horn-bem")


def julia() -> str | None:
    env = os.environ.get("WAVEOPT_JULIA")
    if env:
        return env
    for cand in (Path.home() / ".local" / "bin" / "julia",):
        if cand.exists():
            return str(cand)
    return shutil.which("julia")


def julia_threads() -> int:
    return int(os.environ.get("WAVEOPT_JULIA_THREADS", max(1, (os.cpu_count() or 2))))
