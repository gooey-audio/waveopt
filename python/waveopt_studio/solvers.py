"""Solver backends available to the studio."""

from __future__ import annotations

from .beat.worker import BeatWorker


class LocalBeat(BeatWorker):
    """BEAT Engine on this machine's CPU (warm Julia process)."""

    name = "beat-cpu"
    family = "beat"
    label = "BEAT · local CPU (reference)"

    def __init__(self, threads: int | None = None):
        super().__init__("cpu", threads=threads)

    def status(self) -> dict:
        st = super().status()
        st.update(name=self.name, label=self.label, family=self.family, kind="local")
        return st
