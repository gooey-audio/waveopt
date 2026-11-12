"""Suggest tweaks: a short coordinate search on acoustic parameters.

Keeps the look (rim, crease pattern/harmonics, flutes, faceplate) fixed and
nudges profile parameters that mostly affect sound (coverage fit,
termination, throat rounding, morph progression, crease depth). Each
candidate is a Quick-tier BEM job, so this is practical on the GPU backend
(~2–3 s per candidate) and slow on CPU (~20 s per candidate).
"""

from __future__ import annotations

import copy
import threading
import time
import uuid
from dataclasses import dataclass, field

from .jobs import JobManager

# (path, step, min, max)
KNOBS: list[tuple[str, float, float, float]] = [
    ("profile.guide_fraction", 0.06, 0.45, 1.0),
    ("profile.term_s", 0.15, 0.0, 1.6),
    ("profile.term_n", 1.0, 1.5, 10.0),
    ("profile.os_k", 0.4, 0.3, 5.0),
    ("morph.rate", 1.0, 0.8, 10.0),
]
# Driver-dependent: the throat angle must match the compression driver's exit
# angle, so it is only varied when the user opts in.
THROAT_KNOB = ("throat.angle_deg", 4.0, 0.0, 20.0)
MANUAL_KNOBS = [("profile.coverage_h_deg", 6.0, 30.0, 160.0), ("profile.coverage_v_deg", 6.0, 30.0, 160.0)]
# Defined-coverage (Keele) knobs break the top/bottom mirror, so every
# candidate would need the 8× half model: only varied when already in use.
ASYM_KNOBS = [("profile.v_skew_deg", 4.0, -60.0, 60.0), ("profile.h_taper_deg", 6.0, -80.0, 80.0)]


def get(d: dict, path: str):
    for k in path.split("."):
        d = d[int(k)] if isinstance(d, list) else d[k]
    return d


def put(d: dict, path: str, v) -> None:
    keys = path.split(".")
    for k in keys[:-1]:
        d = d[int(k)] if isinstance(d, list) else d[k]
    last = keys[-1]
    if isinstance(d, list):
        d[int(last)] = v
    else:
        d[last] = v


def knobs_for(design: dict, vary_throat: bool = False) -> list[tuple[str, float, float, float]]:
    ks = list(KNOBS) + ([THROAT_KNOB] if vary_throat else [])
    if design.get("profile", {}).get("coverage_mode") == "manual":
        ks = [k for k in ks if k[0] != "profile.guide_fraction"] + MANUAL_KNOBS
        ks += [k for k in ASYM_KNOBS if design["profile"].get(k[0].split(".")[1], 0.0)]
    for i, c in enumerate(design.get("creases", [])):
        amp = abs(c.get("amplitude_deg", 0.0))
        ks.append((f"creases.{i}.amplitude_deg", max(1.0, 0.3 * amp), -30.0, 30.0))
    return ks


@dataclass
class Exploration:
    id: str
    base: dict
    backend: str
    state: str = "running"
    message: str = ""
    evaluated: int = 0
    budget: int = 0
    candidates: list[dict] = field(default_factory=list)  # {design, score, changes}
    best_score: float | None = None
    base_score: float | None = None
    base_full: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    vary_throat: bool = False
    started: float = field(default_factory=time.time)

    def summary(self) -> dict:
        top = sorted(self.candidates, key=lambda c: (-(c.get("full_score") or -1), -c["score"]))[:6]
        return {
            "id": self.id,
            "state": self.state,
            "message": self.message,
            "evaluated": self.evaluated,
            "budget": self.budget,
            "base_score": self.base_score,
            "base_full": self.base_full,
            "best_score": self.best_score,
            "elapsed_s": round(time.time() - self.started, 1),
            "top": top,
        }


class Explorer:
    def __init__(self, manager: JobManager):
        self.manager = manager
        self.runs: dict[str, Exploration] = {}

    def start(self, design: dict, backend: str, rounds: int = 2, vary_throat: bool = False) -> Exploration:
        if "reference" in design:
            raise ValueError("reference horns are fixed geometry; nothing to tweak")
        ex = Exploration(id=uuid.uuid4().hex[:10], base=copy.deepcopy(design), backend=backend)
        ex.vary_throat = vary_throat
        ex.budget = 1 + rounds * 2 * len(knobs_for(design, vary_throat))
        self.runs[ex.id] = ex
        threading.Thread(target=self._run, args=(ex, rounds), daemon=True).start()
        return ex

    def _score(self, ex: Exploration, design: dict, tier: str = "quick") -> float | None:
        job = self.manager.submit(design, tier, ex.backend, supersede=False)
        while job.state not in ("done", "error", "cancelled"):
            if ex.cancel.is_set():
                job.cancel.set()
            time.sleep(0.1)
        ex.evaluated += 1
        if job.state != "done" or job.analysis is None:
            return None
        return float(job.analysis["score"])

    def _run(self, ex: Exploration, rounds: int) -> None:
        try:
            ex.message = "Scoring the current design"
            cur = copy.deepcopy(ex.base)
            cur_score = self._score(ex, cur)
            if cur_score is None:
                raise RuntimeError("baseline simulation failed")
            ex.base_score = ex.best_score = cur_score
            steps = {k[0]: k[1] for k in knobs_for(cur, ex.vary_throat)}
            for r in range(rounds):
                improved = False
                for path, _step, lo, hi in knobs_for(cur, ex.vary_throat):
                    if ex.cancel.is_set():
                        ex.state = "cancelled"
                        return
                    best_local = None
                    for sign in (+1, -1):
                        cand = copy.deepcopy(cur)
                        v0 = get(cand, path)
                        v = min(hi, max(lo, round(v0 + sign * steps[path], 4)))
                        if v == v0:
                            ex.evaluated += 1
                            continue
                        put(cand, path, v)
                        ex.message = f"Round {r + 1}: {path} {v0:g} → {v:g}"
                        s = self._score(ex, cand)
                        if s is None:
                            continue
                        changes = self._diff(ex.base, cand, ex.vary_throat)
                        ex.candidates.append({"design": cand, "score": s, "changes": changes})
                        if s > (best_local[0] if best_local else cur_score) + 0.3:
                            best_local = (s, cand)
                    if best_local:
                        cur_score, cur = best_local
                        ex.best_score = max(ex.best_score or 0, cur_score)
                        improved = True
                if not improved:
                    for k in steps:
                        steps[k] *= 0.5
            # Confirm the best few on the Full tier (denser frequencies catch
            # bumps the 16-frequency Quick sweep can miss); rank by that.
            ex.budget += 4
            ex.message = "Confirming the best variants on the Full tier"
            base_full = self._score(ex, ex.base, "full")
            ex.base_full = base_full
            top = sorted(ex.candidates, key=lambda c: -c["score"])[:3]
            for c in top:
                if ex.cancel.is_set():
                    break
                c["full_score"] = self._score(ex, c["design"], "full")
            ex.state = "done"
            best_full = max((c.get("full_score") or 0 for c in top), default=0)
            ex.message = f"Best {ex.best_score:.0f} quick / {best_full:.0f} full vs {ex.base_score:.0f} / {base_full or 0:.0f} now"
        except Exception as exc:
            ex.state = "error"
            ex.message = str(exc)

    @staticmethod
    def _diff(base: dict, cand: dict, vary_throat: bool = False) -> list[str]:
        out = []
        for path, *_ in knobs_for(base, vary_throat):
            a, b = get(base, path), get(cand, path)
            if abs(a - b) > 1e-9:
                out.append(f"{path.split('.')[-1]} {a:g} → {b:g}")
        return out
