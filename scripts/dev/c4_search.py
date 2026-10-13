"""Search for waveguides whose four quadrants are identical (one mold, cast 4x).

A body cut on the x = 0 and y = 0 planes gives four identical quadrants when
the shape is invariant under a 90-degree rotation about the horn axis (C4).
Every design here is built to be C4:

- square rim (width == height), coverage mode auto, term_s_hv = 0
- crease layers: `signed` with harmonic % 4 == 0, `peaks` with harmonic % 2 == 0
  (crease twist keeps C4, it only drops the mirror planes)
- flute count % 4 == 0
- faceplate holes % 4 == 0, 4 driver bolts at 45 deg (fits 2-bolt drivers on the diagonal)

Each family fixes the look (rim, crease pattern, flute count, twist sense)
and searches acoustic and detail parameters within ranges: random samples,
then a coordinate search on the Quick tier, then the best candidates are
re-scored on the Full tier.

    python/.venv/bin/python scripts/dev/c4_search.py --family A B --threads 4 --out runs/c4
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import time
from pathlib import Path

from waveopt_studio import geometry
from waveopt_studio.explore import get, put
from waveopt_studio.jobs import JobManager
from waveopt_studio.rust_bem import RustBem

ROOT = Path(__file__).resolve().parents[2]

BASE = {
    "throat": {"diameter": 25.4, "angle_deg": 0},
    "rim": {"shape": "superellipse", "width": 214, "height": 214, "corner_radius": 0, "exponent": 12},
    "depth": 72,
    "profile": {
        "coverage_mode": "auto", "coverage_h_deg": 100, "coverage_v_deg": 100, "guide_fraction": 0.92,
        "os_k": 0.3, "term_s": 0.4, "term_s_hv": 0.0, "term_n": 4.7, "term_q": 0.995,
    },
    "creases": [],
    "crease_twist_deg": 0,
    "morph": {"fixed_part": 0, "rate": 2},
    "flutes": {"count": 16, "depth": 2.0, "sharpness": 2, "start": 0, "end": 0.92, "phase_deg": 0},
    # Concrete: thicker plate and walls than a print.
    "faceplate": {"margin": 18, "thickness": 12, "corner_radius": 12, "hole_count": 8, "hole_diameter": 5.5, "hole_inset": 9, "countersink": True},
    "mount": {"mode": "baffle", "baffle_width": 288, "baffle_height": 318, "box_depth": 240, "edge_radius": 12, "axis_offset_y": 0},
    "print": {
        "wall": 12, "rear_thickness": 20, "ledge": "flat",
        "driver": {"bolt_count": 4, "bolt_circle": 76.0, "hole_diameter": 8, "hole_depth": 14, "angle_deg": 45},
        "bed": [256, 256, 256],
    },
}

# Acoustic knobs shared by every family: (path, lo, hi, step).
COMMON = [
    ("rim.width", 196, 232, 8),
    ("depth", 58, 92, 8),
    ("profile.guide_fraction", 0.80, 0.98, 0.04),
    ("profile.os_k", 0.2, 1.6, 0.3),
    ("profile.term_s", 0.15, 0.85, 0.12),
    ("profile.term_n", 2.5, 8.0, 1.0),
    ("morph.rate", 1.0, 4.0, 0.6),
]

FAMILIES: dict[str, dict] = {
    "A": {
        "name": "Square Twister",
        "blurb": "Mr Twister on a square rim: four signed creases spiralling 25-60 deg, 16 flutes.",
        "set": {"rim.shape": "superellipse", "rim.exponent": 12, "flutes.count": 16,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -2, "sharpness": 11, "phase_deg": 21}],
                "crease_twist_deg": 43},
        "knobs": [("creases.0.amplitude_deg", -5, -1, 1), ("creases.0.sharpness", 3, 14, 3),
                  ("crease_twist_deg", 25, 60, 10), ("flutes.depth", 1.2, 3.2, 0.5)],
    },
    "B": {
        "name": "Round Vortex",
        "blurb": "Circular mouth, four soft creases twisting up to 90 deg, 24 fine flutes.",
        "set": {"rim.shape": "oval", "flutes.count": 24,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -4, "sharpness": 4, "phase_deg": 0}],
                "crease_twist_deg": 60},
        "knobs": [("creases.0.amplitude_deg", -7, -2, 1), ("creases.0.sharpness", 1.5, 8, 2),
                  ("crease_twist_deg", 35, 90, 12), ("flutes.depth", 0.8, 2.4, 0.4)],
    },
    "C": {
        "name": "Squircle Petal",
        "blurb": "Squircle mouth with four sharp diagonal creases into the corners and 12 broad flutes.",
        "set": {"rim.shape": "superellipse", "rim.exponent": 4, "flutes.count": 12, "flutes.phase_deg": 15,
                "creases": [{"kind": "peaks", "harmonic": 2, "amplitude_deg": -5, "sharpness": 8, "phase_deg": 45}]},
        "knobs": [("rim.exponent", 3, 6, 1), ("creases.0.amplitude_deg", -9, -2, 1.5),
                  ("creases.0.sharpness", 3, 14, 3), ("flutes.depth", 1.5, 3.5, 0.5)],
    },
    "D": {
        "name": "Octastar",
        "blurb": "Eight signed creases (four on the axes, four on the diagonals) under 32 fine flutes.",
        "set": {"rim.shape": "superellipse", "rim.exponent": 6, "flutes.count": 32,
                "creases": [{"kind": "signed", "harmonic": 8, "amplitude_deg": -2.5, "sharpness": 5, "phase_deg": 0}]},
        "knobs": [("rim.exponent", 4, 10, 2), ("creases.0.amplitude_deg", -4.5, -1, 1),
                  ("creases.0.sharpness", 2, 10, 2), ("flutes.depth", 0.6, 1.8, 0.3)],
    },
    "E": {
        "name": "Fluted Box",
        "blurb": "Plain rounded-square mouth, no creases: 20 deep scalloped flutes do all the work.",
        "set": {"rim.shape": "rectangle", "rim.corner_radius": 28, "flutes.count": 20, "flutes.phase_deg": 9, "creases": []},
        "knobs": [("rim.corner_radius", 12, 48, 8), ("flutes.depth", 1.8, 4.2, 0.5),
                  ("flutes.sharpness", 1.2, 3.5, 0.6), ("flutes.end", 0.8, 0.96, 0.04)],
    },
    "F": {
        "name": "Cross Ribs",
        "blurb": "Tight-cornered square, eight crease lines on axes and diagonals, eight wide flutes.",
        "set": {"rim.shape": "rectangle", "rim.corner_radius": 12, "flutes.count": 8, "flutes.sharpness": 1.5, "flutes.phase_deg": 22.5,
                "creases": [{"kind": "peaks", "harmonic": 4, "amplitude_deg": -3, "sharpness": 10, "phase_deg": 0}]},
        "knobs": [("rim.corner_radius", 6, 24, 6), ("creases.0.amplitude_deg", -6, -1, 1),
                  ("creases.0.sharpness", 4, 16, 3), ("flutes.depth", 2.0, 5.0, 0.6)],
    },
    "G": {
        "name": "Spiral Eight",
        "blurb": "Circular mouth with eight gently spiralling creases and 16 flutes.",
        "set": {"rim.shape": "oval", "flutes.count": 16, "flutes.phase_deg": 11.25,
                "creases": [{"kind": "signed", "harmonic": 8, "amplitude_deg": -2, "sharpness": 4, "phase_deg": 0}],
                "crease_twist_deg": 30},
        "knobs": [("creases.0.amplitude_deg", -4, -1, 0.75), ("creases.0.sharpness", 1.5, 8, 2),
                  ("crease_twist_deg", 15, 45, 8), ("flutes.depth", 0.8, 2.6, 0.4)],
    },
    "H": {
        "name": "Rounded Diamond",
        "blurb": "Diamond-leaning superellipse (corners on the axes), four ridges into the points, 12 flutes.",
        "set": {"rim.shape": "superellipse", "rim.exponent": 1.7, "flutes.count": 12, "flutes.phase_deg": 15,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": 3, "sharpness": 4, "phase_deg": 0}]},
        "knobs": [("rim.exponent", 1.4, 1.8, 0.15), ("rim.width", 220, 250, 8), ("creases.0.amplitude_deg", 0, 6, 1.5),
                  ("creases.0.sharpness", 1.5, 8, 2), ("flutes.depth", 1.2, 3.2, 0.5)],
    },
    "I": {
        "name": "Counter Pinwheel",
        "blurb": "Rounded square with outward creases twisting the opposite way, 28 fine flutes.",
        "set": {"rim.shape": "rectangle", "rim.corner_radius": 26, "flutes.count": 28,
                "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": 2.5, "sharpness": 6, "phase_deg": 45}],
                "crease_twist_deg": -40},
        "knobs": [("rim.corner_radius", 14, 40, 8), ("creases.0.amplitude_deg", 1, 5, 1),
                  ("creases.0.sharpness", 2, 12, 3), ("crease_twist_deg", -65, -20, 10), ("flutes.depth", 0.6, 1.8, 0.3)],
    },
    "J": {
        "name": "Lotus",
        "blurb": "Near-round mouth, eight petal creases between the axes and eight raised flute ribs.",
        "set": {"rim.shape": "superellipse", "rim.exponent": 2.6, "flutes.count": 8, "flutes.phase_deg": 0,
                "creases": [{"kind": "peaks", "harmonic": 4, "amplitude_deg": -4, "sharpness": 6, "phase_deg": 22.5}],
                "flutes.depth": 2.0, "flutes.sharpness": 3},
        "knobs": [("rim.exponent", 2.2, 3.4, 0.4), ("creases.0.amplitude_deg", -7, -1.5, 1.5),
                  ("creases.0.sharpness", 2, 12, 3), ("flutes.depth", 1.0, 3.0, 0.5)],
    },
}


def c4_problems(d: dict) -> list[str]:
    """Parameter-level C4 check (the exported solids are also checked numerically)."""
    errs = []
    if abs(d["rim"]["width"] - d["rim"]["height"]) > 1e-9:
        errs.append("rim is not square")
    if d["profile"]["coverage_mode"] != "auto" and d["profile"]["coverage_h_deg"] != d["profile"]["coverage_v_deg"]:
        errs.append("manual coverage H != V")
    if d["profile"].get("term_s_hv", 0) != 0:
        errs.append("term_s_hv breaks C4")
    for i, c in enumerate(d["creases"]):
        m = c["harmonic"] * (2 if c["kind"] == "peaks" else 1)
        if c["amplitude_deg"] != 0 and m % 4:
            errs.append(f"crease {i} period is not a quarter turn")
    if d["flutes"]["count"] % 4 and d["flutes"]["depth"] != 0:
        errs.append("flute count % 4 != 0")
    if d["faceplate"]["hole_count"] % 4:
        errs.append("faceplate holes % 4 != 0")
    drv = d["print"]["driver"]
    if drv["bolt_count"] % 4:
        errs.append("driver bolts % 4 != 0")
    if d["mount"].get("axis_offset_y", 0):
        errs.append("axis offset")
    return errs


def build(fam: dict, values: dict[str, float]) -> dict:
    d = copy.deepcopy(BASE)
    for k, v in fam["set"].items():
        if k == "creases":
            d["creases"] = copy.deepcopy(v)
        else:
            put(d, k, copy.deepcopy(v))
    for k, v in values.items():
        put(d, k, round(float(v), 4))
    d["rim"]["height"] = d["rim"]["width"]
    # Rounded-rectangle plates put holes 5-8 of 8 on the seams; 12 keeps them all off.
    if d["rim"]["shape"] == "rectangle":
        d["faceplate"]["hole_count"] = 12
    # Keep the flush box around the plate (the plate is acoustically flush).
    plate = d["rim"]["width"] + 2 * d["faceplate"]["margin"]
    d["mount"]["baffle_width"] = max(288, plate + 30)
    d["mount"]["baffle_height"] = max(318, plate + 30)
    assert not c4_problems(d), c4_problems(d)
    return d


def knobs(fam: dict) -> list[tuple[str, float, float, float]]:
    own = {k[0] for k in fam["knobs"]}
    return [k for k in COMMON if k[0] not in own] + fam["knobs"]


def seed_values(fam: dict) -> dict[str, float]:
    d = build(fam, {})
    return {p: min(hi, max(lo, get(d, p))) for p, lo, hi, _ in knobs(fam)}


def printable(d: dict) -> tuple[bool, dict]:
    """Instant checks: castable (no pinch, some draft), crease radius for concrete."""
    c = geometry.check(d)
    bad = [f for f in c["findings"] if f["level"] in ("error", "warn") and f["code"] not in ("bed", "sharp_crease")]
    ok = not bad and c.get("min_flare_slope", 0) >= 0.03 and c.get("min_crease_radius_mm", 99) >= 3.0
    return ok, c


class Search:
    def __init__(self, key: str, threads: int, out: Path, budget: int, target: float, seed: int):
        self.key = key
        self.fam = FAMILIES[key]
        self.mgr = JobManager({"rust": RustBem(threads=threads)})
        self.out = out
        self.budget = budget
        self.target = target
        self.rng = random.Random(seed)
        self.log: list[dict] = []
        self.evals = 0

    def score(self, values: dict, tier: str = "quick") -> float | None:
        d = build(self.fam, values)
        ok, chk = printable(d)
        if not ok:
            self.log.append({"values": values, "tier": tier, "score": None, "reason": [f["code"] for f in chk["findings"] if f["level"] != "info"] or "draft/crease"})
            return None
        job = self.mgr.submit(d, tier, "rust", supersede=False)
        while job.state not in ("done", "error", "cancelled"):
            time.sleep(0.1)
        if tier == "quick":
            self.evals += 1  # cached solves count too, so restarts keep the budget
        if job.state != "done":
            self.log.append({"values": values, "tier": tier, "score": None, "reason": job.error})
            return None
        s = float(job.analysis["score"])
        self.log.append({"values": values, "tier": tier, "score": s, "sub": job.analysis["subscores"]})
        print(f"[{self.key}] {tier:5s} {s:5.1f}  evals={self.evals}  {short(values)}", flush=True)
        return s

    def run(self) -> dict:
        ks = knobs(self.fam)
        cur = seed_values(self.fam)
        cur_s = self.score(cur) or -1
        # Random exploration around the family.
        for _ in range(8):
            v = {p: round(self.rng.uniform(lo, hi), 3) for p, lo, hi, _ in ks}
            s = self.score(v)
            if s is not None and s > cur_s:
                cur, cur_s = v, s
        steps = {p: st for p, _, _, st in ks}
        rounds = 0
        while self.evals < self.budget:
            improved = False
            order = list(ks)
            self.rng.shuffle(order)
            for p, lo, hi, _ in order:
                if self.evals >= self.budget:
                    break
                for sign in (1, -1):
                    v = dict(cur)
                    v[p] = round(min(hi, max(lo, cur[p] + sign * steps[p])), 4)
                    if v[p] == cur[p]:
                        continue
                    s = self.score(v)
                    if s is not None and s > cur_s + 0.2:
                        cur, cur_s, improved = v, s, True
                        break
            rounds += 1
            if cur_s >= self.target and rounds >= 2:
                break
            if not improved:
                steps = {p: 0.5 * st for p, st in steps.items()}
                if rounds >= 4 and cur_s >= self.target:
                    break
        # Full-tier confirmation of the best distinct quick candidates.
        ranked = sorted((e for e in self.log if e["tier"] == "quick" and e["score"] is not None), key=lambda e: -e["score"])
        finalists, seen = [], set()
        for e in ranked:
            k = json.dumps(e["values"], sort_keys=True)
            if k not in seen:
                seen.add(k)
                finalists.append(e)
            if len(finalists) == 2:
                break
        best = None
        for e in finalists:
            fs = self.score(e["values"], "full")
            if fs is not None and (best is None or fs > best["full"]):
                best = {"values": e["values"], "quick": e["score"], "full": fs}
        result = {"key": self.key, **{k: self.fam[k] for k in ("name", "blurb")}, "best": best,
                  "design": build(self.fam, best["values"]) if best else None, "evals": self.evals, "log": self.log}
        if result["design"]:
            result["design"]["name"] = f"C4 · {self.fam['name']}"
        (self.out / f"{self.key}.json").write_text(json.dumps(result, indent=1))
        return result


def short(v: dict) -> str:
    return " ".join(f"{p.split('.')[-1][:6]}={x:g}" for p, x in v.items())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", nargs="+", default=list(FAMILIES))
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--budget", type=int, default=45, help="new quick-tier solves per family")
    ap.add_argument("--twisted-budget", type=int, default=30)
    ap.add_argument("--target", type=float, default=84.0, help="quick score to stop at")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=str(ROOT / "runs" / "c4"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for k in a.family:
        # Twisted families need the full BEM model (~10x the solve time).
        budget = min(a.budget, a.twisted_budget) if FAMILIES[k]["set"].get("crease_twist_deg") else a.budget
        r = Search(k, a.threads, out, budget, a.target, a.seed + ord(k)).run()
        b = r["best"]
        print(f"== {k} {r['name']}: quick {b and b['quick']} full {b and b['full']} ({r['evals']} solves)", flush=True)


if __name__ == "__main__":
    main()
