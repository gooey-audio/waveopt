#!/usr/bin/env python3
"""Enclosure search: cabinets, ports, driver layouts and bracing for multi-driver loudspeakers.

The enclosure counterpart of waveguide_search.py (docs/enclosure-search-plan.md, M8). A spec in
scripts/search/specs/<name>.py (ebs1: two RS180-8 in a floorstander) names the builds, the families, the knobs and the
rejection rules. Stages, each resumable (BEM solves are cached by radiation geometry in <out>/.cache/jobs, structural
figures by design in <out>/.cache/structure):

    enclosure_search.py bench                    time one lumped+NL solve, one FEM, one BEM at each tier
    enclosure_search.py sample  [--build w2]     Latin hypercube until N_VALID valid designs per family
    enclosure_search.py screen  [--family ...]   lumped + nonlinear proxy + FEM structural figure, both scorers
    enclosure_search.py bem     [--limit N]      the top N_BEM per family at SCREEN_TIER (horn-bem)
    enclosure_search.py localsearch              coordinate search on the BEM tier from both ends of each family
    enclosure_search.py rescore                  RESCORE_TIER for the start and best of every local-search run
    enclosure_search.py select                   Pareto front over OBJECTIVES, N_SELECT candidates
    enclosure_search.py export                   design.json, cabinet STL and build-sheet.md per candidate
    enclosure_search.py findings [--run-id ID]   publish the run to the hosted /findings explorer (M9)

`all` runs sample to export; `findings` is run on its own, as it writes into web/public/findings (EBS_FINDINGS
overrides the folder, e.g. for tests). It publishes whatever stages exist: a run stopped after `screen` or `bem`
shows its points without a shortlist. `--dry-run` replaces every BEM solve by the lumped evaluator (for tests and smoke runs;
its results say so in their `tier`). Budgets can be lowered with EBS_N_VALID, EBS_N_BEM, EBS_LOCAL_BUDGET and
EBS_N_SELECT.

From the repository root, with the studio venv (scripts/setup-local.sh) and release binaries:
    cargo build --release -p horn-cli -p horn-bem
    EBS_OUT=runs/enclosure-search/<run> python/.venv/bin/python scripts/search/enclosure_search.py all --spec ebs1
"""

from __future__ import annotations

import argparse
import copy
import importlib
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
from common import dump, load, log  # noqa: E402

WAVEOPT = common.WAVEOPT
HERE = common.run_dir("EBS_OUT", "enclosure-search")
common.setup_env(HERE)

from waveopt_studio import enclosure_score, geometry, metrics, vibroacoustics  # noqa: E402
from waveopt_studio.jobs import TIERS  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

RESULTS = HERE / "results"
CANDIDATES = HERE / "candidates"
FINDINGS = Path(os.environ.get("EBS_FINDINGS", common.FINDINGS)).resolve()  # the explorer's published data
SEED = 20261108
THREADS = int(os.environ.get("EBS_THREADS", os.cpu_count() or 4))
BACKEND = "rust"  # horn-bem only: BEAT has no per-tag forces, so it cannot build the coupling matrix

# ---------------------------------------------------------------- spec
_pre = argparse.ArgumentParser(add_help=False)
_pre.add_argument("--spec", default=os.environ.get("EBS_SPEC", "ebs1"))
_pre.add_argument("--dry-run", action="store_true")
_pre_args = _pre.parse_known_args()[0]
SPEC_NAME = _pre_args.spec
DRY_RUN = _pre_args.dry_run or bool(os.environ.get("EBS_DRY_RUN"))
S = importlib.import_module(f"specs.{SPEC_NAME}")

BUILDS, FAMILIES, COMMON_KNOBS = S.BUILDS, S.FAMILIES, S.COMMON_KNOBS
N_VALID = int(os.environ.get("EBS_N_VALID", S.N_VALID))
N_BEM = int(os.environ.get("EBS_N_BEM", S.N_BEM))
LOCAL_BUDGET = int(os.environ.get("EBS_LOCAL_BUDGET", S.LOCAL_BUDGET))
N_SELECT = int(os.environ.get("EBS_N_SELECT", S.N_SELECT))
MAX_PER_FAMILY = S.MAX_PER_FAMILY
LOCAL_STEP, LOCAL_MIN_STEP = 0.12, 0.02  # unit-cube coordinate steps (as the waveguide search)
TRADE = float(getattr(S, "TRADE", 1.0))  # units of the max objective worth one unit of the min objective


def objective_keys(objectives) -> tuple[str, str]:
    """(key to minimise, key to maximise) of a spec's two OBJECTIVES."""
    dirs = {d: k for k, d in objectives}
    if len(objectives) != 2 or set(dirs) != {"min", "max"}:
        raise ValueError("OBJECTIVES must be one (key, 'min') and one (key, 'max')")
    return dirs["min"], dirs["max"]


KEY_MIN, KEY_MAX = objective_keys(S.OBJECTIVES)


def fams(build: str) -> list[str]:
    return BUILDS[build]["families"]


def knobs_for(build: str, fam: str) -> list[tuple[str, float, float]]:
    return COMMON_KNOBS + BUILDS[build]["knobs"] + FAMILIES[fam]["knobs"]


def tier_name(tier: str) -> str:
    """The tier a stage records: the BEM tier, or `dry-run(<tier>)` when the lumped evaluator stands in."""
    return f"dry-run({tier})" if DRY_RUN else tier


# ---------------------------------------------------------------- validity

def fem_design(d: dict) -> dict:
    """The design as the structural screen runs it: the search's FEM settings over its `structure`."""
    st = {**(d.get("structure") or {}), **vibroacoustics.SEARCH_STRUCTURE, **(S.STRUCTURE.get("settings") or {})}
    return {**d, "structure": st}


def design_and_reasons(build: str, fam: str, values: dict[str, float]) -> tuple[dict, list[str]]:
    """Synced design (S.build_design) and its rejection reasons: `horn-cli box check`, then the spec's `reasons()`,
    then horn-fem's check of the structural screen (braces that do not fit, openings that overlap). Each reason
    starts with its kind and a colon."""
    try:
        d = S.build_design(build, fam, values)
    except Exception as exc:  # noqa: BLE001
        return {"kind": "enclosure", "name": ""}, [f"build: {exc}"]
    try:
        errs = geometry.enclosure_check(d)
    except Exception as exc:  # noqa: BLE001
        return d, [f"check: {exc}"]
    if errs:
        return d, [f"check: {e}" for e in errs]
    reasons = S.reasons(build, d, values)
    if reasons:
        return d, reasons
    try:
        vibroacoustics.validate(fem_design(d))
    except ValueError as exc:
        return d, [f"fem: {exc}"]
    return d, []


def design_summary(d: dict) -> dict:
    """The design fields a sample row keeps for the rejection statistics and the explorer."""
    b, c = d.get("box") or {}, d.get("cabinet") or {}
    port = b.get("port") or {}
    return {"type": b.get("type"), "vb_l": b.get("vb"), "fill": b.get("fill"),
            "size_mm": [c.get("width"), c.get("height"), c.get("depth")],
            "port": ({"count": port.get("count"), "diameter_mm": (port.get("shape") or {}).get("diameter"),
                      "length_mm": port.get("length"), "position": port.get("position")}
                     if b.get("type") == "vented" else None),
            "braces": len((d.get("structure") or {}).get("braces") or [])}


def sample_draw(build: str, fam: str, idx: int, vals: dict[str, float]) -> tuple[dict, list[str], dict]:
    """common.lhs_sample's validity: design, rejection reasons and the kept summary of draw `idx`."""
    d, reasons = design_and_reasons(build, fam, vals)
    d["name"] = f"{build}-{fam}-{idx:03d}"
    return d, reasons, {"summary": design_summary(d)}


# ---------------------------------------------------------------- evaluation

def _physical(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "name"}


def structure_metric(d: dict) -> dict:
    """vibroacoustics.structural_metric of the design (cached on disk by design, without its name)."""
    key = geometry.design_hash(_physical(d), "structure", vibroacoustics.VERSION, vibroacoustics.SEARCH_STRUCTURE,
                               S.STRUCTURE)
    path = HERE / ".cache" / "structure" / f"{key}.json"
    hit = load(path)
    if hit is not None:
        return {**hit, "cached": True}
    m = vibroacoustics.structural_metric(d, S.STRUCTURE.get("settings") or None)
    keep = {"panel_rad_rel_db": m["panel_rad_rel_db"], "wall_rad_rel_db": m["wall_rad_rel_db"],
            "brace_mass_kg": m.get("brace_mass_kg"), "brace_volume_l": m.get("brace_volume_l"),
            "structural_dofs": m.get("structural_dofs"), "seconds": m.get("seconds")}
    dump(path, keep)
    return {**keep, "cached": False}


DERIVED_KEYS = ("vb_eff", "fb", "fc", "qtc", "f3", "f6", "f10", "port_length", "port_velocity_peak_ms",
                "excursion_peak_mm", "max_spl_passband_db", "sensitivity_2v83_db", "z_min", "n_drivers")


def nonlinear_summary(nl: dict | None) -> dict | None:
    if not nl:
        return None

    def peak(key):
        vals = [x for x in nl.get(key) or [] if x is not None and math.isfinite(x)]
        return max(vals) if vals else None
    return {"drive_v": nl.get("drive_v"), "freqs_hz": nl.get("freqs_hz") or nl.get("freqs"),
            "thd_max_pct": peak("thd_pct"), "h2_max_pct": peak("h2_pct"), "h3_max_pct": peak("h3_pct"),
            "compression_max_db": peak("compression_db"), "port_compression_max_db": peak("port_compression_db"),
            "chuffing_risk": any(bool(x) for x in nl.get("chuffing_risk") or [])}


def score_record(d: dict, lem: dict, structure: dict, polars: metrics.Polars | None = None,
                 curves: bool = False) -> dict:
    """Both scorers on a horn-lem response (`S.SCORER` is the headline), with the objectives at the top level.
    Raises RuntimeError when the design cannot be scored."""
    sc = enclosure_score.score_lem(lem, design=d, scorer=S.SCORER, target=S.TARGET, polars=polars,
                                   drive_v=S.NL_DRIVE_V, structure=structure)
    figs = sc["figures"]
    rec = {"score": sc["score"], "score_pref": sc["scores"]["preference"]["score"], "verdict": sc["verdict"],
           "target_error_db": figs.get("target_error_db"), "scores": sc["scores"], "subscores": sc["subscores"],
           "figures": figs, "derived": {k: lem["derived"].get(k) for k in DERIVED_KEYS},
           "nonlinear": nonlinear_summary(lem.get("nonlinear")),
           "structure": {k: structure.get(k) for k in ("panel_rad_rel_db", "wall_rad_rel_db", "brace_mass_kg")},
           "notes_bad": sc["notes_bad"]}
    if rec.get(KEY_MIN) is None or rec.get(KEY_MAX) is None:
        raise RuntimeError(f"not scored: {'; '.join(sc['notes_bad']) or 'no objective'}")
    if curves:
        c = sc["curves"]
        rec["curves"] = {k: c[k] for k in ("freqs", "spl_axis", "target_db", "gd_ms", "gd_threshold_ms") if k in c}
        rec["curves"]["sweep"] = sweep_curves(d, lem)
    return rec


def sweep_curves(d: dict, lem: dict) -> dict:
    """The horn-lem sweep the explorer draws (M9), on the design's sweep grid: the lumped half-space SPL, the BEM SPL
    where the radiation load covers it (else None), the lumped group delay, each driver's cone excursion with its
    Xmax, and the port air velocity of a vented box. Excursion and port velocity are scaled linearly from the sweep
    voltage to NL_DRIVE_V, the drive of the nonlinearity proxy, whose own points (`nl`) sit at the same drive."""
    scale = S.NL_DRIVE_V / float((d.get("sim") or {}).get("voltage") or S.DRIVE_V)
    vented = (d.get("box") or {}).get("type") == "vented"
    drivers = lem.get("drivers") or [{"excursion_mm": lem.get("excursion_mm")}]
    dsi = lem.get("drivers_si") or [lem.get("driver_si") or {}]

    def scaled(v):
        return None if v is None else [None if x is None else x * scale for x in v]
    nl = lem.get("nonlinear")
    bem = lem.get("spl_bem")
    return _r({
        "freqs": lem["freqs"], "spl": lem["spl"], "spl_bem": bem if bem and any(x is not None for x in bem) else None,
        "gd_ms": lem.get("group_delay_ms"), "drive_v": S.NL_DRIVE_V,
        "excursion_mm": [scaled(r.get("excursion_mm")) for r in drivers],
        "xmax_mm": [float(x.get("xmax") or 0.0) * 1e3 for x in dsi],
        "port_velocity_ms": scaled(lem.get("port_velocity_ms")) if vented else None,
        "nl": ({"freqs": nl.get("freqs"), "excursion_mm": nl.get("excursion_mm"), "thd_pct": nl.get("thd_pct"),
                "port_velocity_ms": nl.get("port_velocity_ms") if vented else None} if nl else None),
    })


def evaluate_lumped(d: dict, curves: bool = False) -> dict:
    """The screen: lumped solve with the nonlinearity proxy at NL_DRIVE_V, the FEM structural figure, both scorers."""
    t0 = time.perf_counter()
    lem = geometry.lem_solve(d, nonlinear={"drive_v": S.NL_DRIVE_V})
    t1 = time.perf_counter()
    st = structure_metric(d)
    t2 = time.perf_counter()
    rec = score_record(d, lem, st, curves=curves)
    rec["tier"] = "lumped"
    rec["timing_s"] = {"lumped_nl": round(t1 - t0, 3), "fem": round(t2 - t1, 3), "fem_cached": st["cached"],
                       "score": round(time.perf_counter() - t2, 3)}
    return rec


def bem_polars(analysis: dict) -> metrics.Polars | None:
    """Orbits for the scorer's spinorama from a BEM job's normalised polar (dB re on axis). The scorer only uses
    the orbit curves relative to on axis, so magnitudes without phase give the same PIR and SP offsets."""
    pol = analysis.get("polar")
    if not pol or len(pol.get("freqs") or []) < 2:
        return None
    mag = lambda db: 10.0 ** (np.asarray(db, float) / 20.0)  # noqa: E731
    return metrics.Polars(np.asarray(pol["freqs"], float), np.asarray(pol["angles"], float), mag(pol["h_db"]),
                          mag(pol["v_db"]))


def _solver_factory(backend: str):
    if backend != BACKEND:
        raise ValueError(f"the enclosure search solves with horn-bem ({BACKEND}) only, not {backend}")
    return RustBem(threads=THREADS)


SOLVER = common.Solver(HERE / ".cache" / "jobs", _solver_factory)


def evaluate_bem(d: dict, tier: str, solver: common.Solver | None = None, polars: bool = False) -> dict:
    """A BEM tier: the cabinet radiation (one horn-bem solve per cone and port group, cached by geometry), then the
    lumped model on that load with the nonlinearity proxy, the BEM orbits and the FEM figure, both scorers.
    The record's curves gain the job's DI and, with `polars` (the rescore tier), its normalised H/V polars.
    In a dry run the lumped evaluator stands in."""
    if DRY_RUN:
        rec = evaluate_lumped(d, curves=True)
        rec["tier"] = tier_name(tier)
        return rec
    res = (solver or SOLVER).solve(d, tier, BACKEND)
    a = res["analysis"]
    t0 = time.perf_counter()
    lem = geometry.lem_solve(d, a["load"], nonlinear={"drive_v": S.NL_DRIVE_V})
    rec = score_record(d, lem, structure_metric(d), bem_polars(a), curves=True)
    rec["tier"] = tier
    rec["bem"] = {k: a.get(k) for k in ("baffle_step_db", "baffle_step_hz", "f3_bem", "bass_level_4pi_db",
                                        "max_spl_bem_db", "di_1k_db")}
    rec["curves"]["di"] = _r(a.get("di"), 2)
    if polars:
        rec["curves"]["polar"] = _r(a.get("polar"), 2)
    summary = (res.get("mesh_event") or {}).get("summary") or {}
    rec["mesh"] = {"triangles": summary.get("triangles"), "symmetry": summary.get("symmetry")}
    rec["timing_s"] = {"bem": res["elapsed_s"], "cached": res["cached"], "rescore": round(time.perf_counter() - t0, 3)}
    return rec


# ---------------------------------------------------------------- reproducibility and io

def provenance() -> dict:
    backend = "dry-run (lumped evaluator)" if DRY_RUN else BACKEND
    return {**common.provenance((S.SCREEN_TIER, S.RESCORE_TIER), backend, threads=THREADS, tier_table=TIERS),
            "spec": S.ID, "scorer": S.SCORER, "target": S.TARGET, "nl_drive_v": S.NL_DRIVE_V}


def check_pin() -> None:
    common.check_pin(provenance(), "EBS_ALLOW_DIRTY")


def rpath(build: str, name: str) -> Path:
    return common.rpath(RESULTS, build, name)


def selected_samples(build: str) -> dict[str, list[dict]]:
    s = load(rpath(build, "samples.json"))
    if s is None:
        sys.exit(f"run `sample --build {build}` first")
    return {fam: [r for r in s["families"][fam]["draws"] if r.get("selected")] for fam in fams(build)
            if fam in s["families"]}


def all_designs(build: str) -> dict[str, dict]:
    """Every evaluated design by id: the selected samples plus every local-search point."""
    designs = {r["id"]: r["design"] for rs in selected_samples(build).values() for r in rs}
    for runs in load(rpath(build, "localsearch.json"), {"families": {}})["families"].values():
        for run in runs:
            designs.update({e["id"]: e["design"] for e in run["evals"]})
    return designs


def _fresh(path: Path, tier: str, default: dict) -> dict:
    """A stage file, started again when it holds results of another tier (e.g. a dry run)."""
    out = load(path, default)
    if out.get("tier") != tier:
        if out.get("results") or out.get("families") or out.get("finalists"):
            log(f"{path.name} holds {out.get('tier')} results, not {tier}: starting it again")
        out = default
    return out


# ---------------------------------------------------------------- stages

def mid_values(build: str, fam: str) -> dict[str, float]:
    return {k: lo + 0.5 * (hi - lo) for k, lo, hi in knobs_for(build, fam)}


def bench_design(build: str) -> dict:
    """The first valid design of the build's first family along a fixed sequence (the mid point first)."""
    fam = fams(build)[0]
    ks = knobs_for(build, fam)
    rng = np.random.default_rng(SEED)
    for k in range(200):
        vals = mid_values(build, fam) if k == 0 else common.unit_values(ks, rng.random(len(ks)))
        d, reasons = design_and_reasons(build, fam, vals)
        if not reasons:
            d["name"] = f"{build}-{fam}-bench"
            return d
    raise RuntimeError(f"no valid {fam} design found for the bench")


def stage_bench(build: str, tiers: list[str] | None = None) -> None:
    """Times one lumped + nonlinear solve, one structural FEM and one BEM solve per tier (in a fresh job cache, so
    the times are real), and the stage budget they imply. Writes results/bench.json."""
    d = bench_design(build)
    tiers = tiers if tiers is not None else [S.SCREEN_TIER, S.RESCORE_TIER]
    out = {"build": build, "design": d, "nl_drive_v": S.NL_DRIVE_V, "threads": THREADS, "dry_run": DRY_RUN}
    t0 = time.perf_counter()
    lem = geometry.lem_solve(d, nonlinear={"drive_v": S.NL_DRIVE_V})
    out["lumped_nl_s"] = round(time.perf_counter() - t0, 3)
    out["nl_steps"] = sum(lem["nonlinear"].get("steps") or []) if lem.get("nonlinear") else None
    t0 = time.perf_counter()
    m = vibroacoustics.structural_metric(d, S.STRUCTURE.get("settings") or None)
    out["fem_s"] = round(time.perf_counter() - t0, 3)
    out["fem"] = {"panel_rad_rel_db": m["panel_rad_rel_db"], "structural_dofs": m.get("structural_dofs")}
    log(f"[bench] lumped+NL {out['lumped_nl_s']} s, FEM {out['fem_s']} s")
    out["tiers"] = {}
    if not DRY_RUN:
        with tempfile.TemporaryDirectory() as tmp:
            solver = common.Solver(Path(tmp), _solver_factory)
            for tier in tiers:
                rec = evaluate_bem(d, tier, solver)
                out["tiers"][tier] = {"solve_s": rec["timing_s"]["bem"], "triangles": rec["mesh"]["triangles"],
                                      "symmetry": rec["mesh"]["symmetry"], "n_freqs": len(TIERS[tier]["freqs"]),
                                      "score": rec["score"], KEY_MIN: rec[KEY_MIN]}
                log(f"[bench] {tier}: {rec['timing_s']['bem']} s ({rec['mesh']['triangles']} triangles)")
                dump(RESULTS / "bench.json", out)  # a long tier interrupted later keeps the ones before it
    n_fam = len(fams(build))
    screen_s = out["lumped_nl_s"] + out["fem_s"]
    est = {"screen": {"solves": n_fam * N_VALID, "each_s": round(screen_s, 2)}}
    if S.SCREEN_TIER in out["tiers"]:
        t = out["tiers"][S.SCREEN_TIER]["solve_s"]
        est["bem"] = {"solves": n_fam * N_BEM, "each_s": t}
        est["localsearch"] = {"solves": n_fam * 2 * LOCAL_BUDGET, "each_s": t}
    if S.RESCORE_TIER in out["tiers"]:
        est["rescore"] = {"solves": n_fam * 4, "each_s": out["tiers"][S.RESCORE_TIER]["solve_s"]}
    for v in est.values():
        v["total_h"] = round(v["solves"] * v["each_s"] / 3600.0, 2)
    out["estimate"] = est
    out["estimate_total_h"] = round(sum(v["total_h"] for v in est.values()), 2)
    out["provenance"] = provenance()
    dump(RESULTS / "bench.json", out)
    log(f"[bench] estimate {out['estimate_total_h']} h: " + ", ".join(f"{k} {v['total_h']} h" for k, v in est.items()))


def sample_family(build: str, fam: str, n_valid: int | None = None) -> dict:
    """common.lhs_sample of one family with its fixed seed."""
    fi = fams(build).index(fam)
    seed = SEED + 1000 * S.seed_offset(build) + fi
    ks = knobs_for(build, fam)
    res = common.lhs_sample(ks, n_valid or N_VALID, seed,
                            lambda idx, vals: sample_draw(build, fam, idx, vals))
    return {"name": FAMILIES[fam]["name"], "seed": seed, "knobs": ks, **res}


def stage_sample(build: str, families: list[str] | None = None) -> None:
    path = rpath(build, "samples.json")
    out = load(path, {"build": build, "seed": SEED, "n_valid_target": N_VALID, "families": {}})
    for fam in families or fams(build):
        res = sample_family(build, fam)
        out["families"][fam] = res
        log(f"[{build}] {fam}: {res['n_valid']} valid of {res['n_drawn']} drawn; "
            f"rejections {res['rejections_by_reason']}")
        dump(path, out)


def stage_screen(build: str, families: list[str] | None = None) -> None:
    path = rpath(build, "screen.json")
    screen = load(path, {"build": build, "tier": "lumped", "results": {}})
    samples = selected_samples(build)
    for fam in families or fams(build):
        for r in samples.get(fam, []):
            if r["id"] in screen["results"] and "error" not in screen["results"][r["id"]]:
                continue
            try:
                rec = evaluate_lumped(r["design"])
                screen["results"][r["id"]] = {"family": fam, "origin": "sample", **rec}
                log(f"[{build}] {r['id']} screen {rec['score']:5.1f} pref {rec['score_pref']:5.1f} "
                    f"err {rec['target_error_db']:.2f} dB ({sum(v for k, v in rec['timing_s'].items() if k != 'fem_cached'):.2f}s)")
            except Exception as exc:  # noqa: BLE001
                screen["results"][r["id"]] = {"family": fam, "origin": "sample", "error": str(exc)}
                log(f"[{build}] {r['id']} ERROR {exc}")
            dump(path, screen)
    screen["provenance"] = provenance()
    dump(path, screen)


def _took(rec: dict) -> str:
    t = rec.get("timing_s") or {}
    return f" {t['bem']}s{' cached' if t.get('cached') else ''}" if "bem" in t else ""


def rank_rows(rows: list[tuple[str, dict]], n: int) -> list[str]:
    """Ids of the `n` best rows of one family: Pareto members over OBJECTIVES first, then by utility."""
    ok = [{"id": i, "family": "x", KEY_MIN: r[KEY_MIN], KEY_MAX: r[KEY_MAX]} for i, r in rows if "error" not in r]
    if not ok:
        return []
    chosen = common.select_by_utility(ok, lambda f: f[KEY_MIN], lambda f: f[KEY_MAX], n, n)
    return [f["id"] for f in chosen]


def stage_bem(build: str, families: list[str] | None = None, limit: int | None = None) -> None:
    """The top N_BEM screened designs per family at SCREEN_TIER. `limit` caps the new BEM solves of this call."""
    screen = load(rpath(build, "screen.json"))
    if screen is None:
        sys.exit(f"run `screen --build {build}` first")
    designs = all_designs(build)
    path = rpath(build, "bem.json")
    tier = tier_name(S.SCREEN_TIER)
    bem = _fresh(path, tier, {"build": build, "tier": tier, "results": {}})
    solved = 0
    for fam in families or fams(build):
        rows = [(i, r) for i, r in screen["results"].items() if r["family"] == fam]
        for sid in rank_rows(rows, N_BEM):
            if sid in bem["results"] and "error" not in bem["results"][sid]:
                continue
            if limit is not None and solved >= limit:
                log(f"[{build}] bem: stopping at --limit {limit}")
                bem["provenance"] = provenance()
                dump(path, bem)
                return
            solved += 1
            try:
                rec = evaluate_bem(designs[sid], S.SCREEN_TIER)
                bem["results"][sid] = {"family": fam, "origin": "sample",
                                       "screen": {KEY_MIN: screen["results"][sid][KEY_MIN],
                                                  KEY_MAX: screen["results"][sid][KEY_MAX]}, **rec}
                log(f"[{build}] {sid} {tier} {rec['score']:5.1f} pref {rec['score_pref']:5.1f} "
                    f"err {rec['target_error_db']:.2f} dB (screen {screen['results'][sid]['score']:5.1f}){_took(rec)}")
            except Exception as exc:  # noqa: BLE001
                bem["results"][sid] = {"family": fam, "origin": "sample", "error": str(exc)}
                log(f"[{build}] {sid} {tier} ERROR {exc}")
            dump(path, bem)
    bem["provenance"] = provenance()
    dump(path, bem)


def ends_for(rows: list[tuple[str, dict]]) -> list[tuple[str, str]]:
    """Two start points per family: the KEY_MIN-leaning and the KEY_MAX-leaning ends of its trade-off."""
    ok = [(i, r) for i, r in rows if "error" not in r]
    if not ok:
        return []
    vmax = np.array([r[KEY_MAX] for _, r in ok])
    vmin = np.array([r[KEY_MIN] for _, r in ok])
    med_max, med_min = float(np.median(vmax)), float(np.median(vmin))
    a = min((x for x in ok if x[1][KEY_MAX] >= med_max), key=lambda x: x[1][KEY_MIN])
    b = max((x for x in ok if x[1][KEY_MIN] <= med_min), key=lambda x: x[1][KEY_MAX])
    picks = [(a[0], f"{KEY_MIN}-leaning: least {KEY_MIN} among designs at or above the family median {KEY_MAX}")]
    if b[0] != a[0]:
        picks.append((b[0], f"{KEY_MAX}-leaning: best {KEY_MAX} among designs at or below the family median {KEY_MIN}"))
    else:
        order = np.argsort((-vmax).argsort().argsort() + vmin.argsort().argsort())
        for j in order:
            if ok[j][0] != a[0]:
                picks.append((ok[j][0], f"{KEY_MAX}-leaning runner-up by summed ranks (both ends picked the same design)"))
                break
    return picks


def run_objective(kind: str, med_min: float, med_max: float):
    """Lower is better. The KEY_MIN-leaning run minimises KEY_MIN plus 1/TRADE per unit of KEY_MAX below the family
    median; the KEY_MAX-leaning run maximises KEY_MAX less TRADE per unit of KEY_MIN above the family median."""
    def objective(rec: dict) -> float:
        if kind == "min":
            return rec[KEY_MIN] + max(0.0, med_max - rec[KEY_MAX]) / TRADE
        return -(rec[KEY_MAX] - TRADE * max(0.0, rec[KEY_MIN] - med_min))
    return objective


def stage_localsearch(build: str, families: list[str] | None = None) -> None:
    """common.coordinate_search on SCREEN_TIER from both ends of every family's BEM results; LOCAL_BUDGET solves per
    run; invalid steps are recorded and cost no solve."""
    path_bem = rpath(build, "bem.json")
    tier = tier_name(S.SCREEN_TIER)
    bem = load(path_bem)
    if bem is None or bem.get("tier") != tier:
        sys.exit(f"run `bem --build {build}`{' --dry-run' if DRY_RUN else ''} first")
    samples = selected_samples(build)
    path = rpath(build, "localsearch.json")
    out = _fresh(path, tier, {"build": build, "tier": tier, "budget_per_run": LOCAL_BUDGET, "families": {}})
    for fam in families or fams(build):
        fi = fams(build).index(fam)
        if out["families"].get(fam) and all(r.get("complete") for r in out["families"][fam]):
            continue
        # Starts and medians from the sampled designs only (an interrupted run leaves local-search points in bem.json).
        rows = [(i, r) for i, r in bem["results"].items()
                if r["family"] == fam and r.get("origin") == "sample" and "error" not in r]
        if not rows:
            log(f"[{build}] local {fam}: no BEM results, skipped")
            continue
        med_max = float(np.median([r[KEY_MAX] for _, r in rows]))
        med_min = float(np.median([r[KEY_MIN] for _, r in rows]))
        ks = knobs_for(build, fam)
        by_id = {r["id"]: r for r in samples[fam]}
        runs = []
        for tag, (sid, why) in zip("ab", ends_for(rows)):
            kind = "min" if why.startswith(KEY_MIN) else "max"
            objective = run_objective(kind, med_min, med_max)

            def evaluate(idx: int, u: list[float], j: int, step: float, fam=fam, tag=tag, kind=kind) -> dict:
                vals = common.unit_values(ks, u)
                d, reasons = design_and_reasons(build, fam, vals)
                d["name"] = f"{build}-{fam}-L{tag}{idx:03d}"
                ev = {"id": d["name"], "unit": [round(x, 6) for x in u], "knob": ks[j][0], "step": round(step, 4),
                      "values": {k: round(v, 5) for k, v in vals.items()}, "design": d, "rejected": reasons}
                if reasons:
                    return ev
                try:
                    rec = evaluate_bem(d, S.SCREEN_TIER)
                except Exception as exc:  # noqa: BLE001
                    ev["error"] = str(exc)
                    return ev
                ev.update({KEY_MIN: rec[KEY_MIN], KEY_MAX: rec[KEY_MAX]})
                bem["results"][d["name"]] = {"family": fam, "origin": f"local-{kind}", **rec}
                return ev

            def on_eval(ev: dict, best: float) -> None:
                log(f"[{build}] {ev['id']} {ev['knob']} {ev['step']:+.3f}: {KEY_MAX} {ev[KEY_MAX]:5.1f} "
                    f"{KEY_MIN} {ev[KEY_MIN]:.3f} obj {ev['objective']:.4f} (best {best:.4f})")

            start_obj = objective(bem["results"][sid])
            run = {"start": sid, "kind": kind, "why": why, f"median_{KEY_MAX}": med_max, f"median_{KEY_MIN}": med_min,
                   "start_objective": start_obj, "best": sid, "best_objective": start_obj, "evals": [], "rejected": 0}
            rng = random.Random(SEED + 1000 * S.seed_offset(build) + 100 * fi + (0 if tag == "a" else 1))
            res = common.coordinate_search(by_id[sid]["unit"], ks, objective, LOCAL_BUDGET, evaluate, rng,
                                           LOCAL_STEP, LOCAL_MIN_STEP, start_objective=start_obj, on_eval=on_eval)
            run["evals"], run["rejected"], run["solves"] = res["evals"], res["rejected"], res["solves"]
            if res["best"] is not None:
                run["best"], run["best_objective"] = res["best"], res["best_objective"]
            run["complete"] = True
            runs.append(run)
            out["families"][fam] = runs
            dump(path, out)
            dump(path_bem, bem)
            log(f"[{build}] local {fam} {kind}: {sid} {start_obj:.4f} -> {run['best']} {run['best_objective']:.4f} "
                f"({res['solves']} solves, {res['rejected']} rejected)")
    out["provenance"] = provenance()
    dump(path, out)


def finalists(build: str, fam: str, bem: dict) -> list[tuple[str, str]]:
    """The start and the best of every local-search run of the family (the BEM ends without a local search)."""
    ls = load(rpath(build, "localsearch.json"), {"families": {}})["families"].get(fam)
    if not ls:
        return ends_for([(i, r) for i, r in bem["results"].items() if r["family"] == fam and r.get("origin") == "sample"])
    picks: list[tuple[str, str]] = []
    for run in ls:
        for sid, why in ((run["best"], f"{run['kind']}-leaning local-search best from {run['start']}"),
                         (run["start"], f"start of the {run['kind']}-leaning local search ({run['why']})")):
            if sid not in [p[0] for p in picks]:
                picks.append((sid, why))
    return picks


def stage_rescore(build: str, families: list[str] | None = None) -> None:
    bem = load(rpath(build, "bem.json"))
    if bem is None:
        sys.exit(f"run `bem --build {build}` first")
    designs = all_designs(build)
    path = rpath(build, "finalists.json")
    tier = tier_name(S.RESCORE_TIER)
    fin = _fresh(path, tier, {"build": build, "tier": tier, "finalists": []})
    done = {f["id"]: f for f in fin["finalists"] if "error" not in f}
    out = []
    for fam in families or fams(build):
        for sid, why in finalists(build, fam, bem):
            if sid in done:
                out.append({**done[sid], "why": why})
                continue
            b = bem["results"].get(sid, {})
            try:
                rec = evaluate_bem(designs[sid], S.RESCORE_TIER, polars=True)
                row = {"id": sid, "family": fam, "why": why, "screen_tier": {KEY_MIN: b.get(KEY_MIN), KEY_MAX: b.get(KEY_MAX)},
                       "full": rec}
                log(f"[{build}] {sid} {tier} {rec['score']:5.1f} err {rec['target_error_db']:.2f} dB{_took(rec)}")
            except Exception as exc:  # noqa: BLE001
                row = {"id": sid, "family": fam, "why": why, "error": str(exc)}
                log(f"[{build}] {sid} {tier} ERROR {exc}")
            out.append(row)
            fin["finalists"] = out + [f for f in fin["finalists"] if f["id"] not in {o["id"] for o in out}]
            dump(path, fin)
    fin["finalists"] = out
    fin["provenance"] = provenance()
    dump(path, fin)


def stage_select(build: str) -> None:
    data = load(rpath(build, "finalists.json"))
    if data is None:
        sys.exit(f"run `rescore --build {build}` first")
    fin = [f for f in data["finalists"] if "error" not in f]
    if not fin:
        sys.exit(f"[{build}] no rescored finalists to select from")
    chosen = common.select_by_utility(fin, lambda f: f["full"][KEY_MIN], lambda f: f["full"][KEY_MAX], N_SELECT,
                                      MAX_PER_FAMILY)
    row = lambda f: {"id": f["id"], "family": f["family"], "pareto": f["pareto"], "utility": f["utility"],  # noqa: E731
                     KEY_MIN: f["full"][KEY_MIN], KEY_MAX: f["full"][KEY_MAX],
                     "score_pref": f["full"]["score_pref"], "verdict": f["full"]["verdict"]}
    sel = [{"rank": k, **row(f)} for k, f in enumerate(chosen, 1)]
    dump(rpath(build, "selection.json"), {
        "build": build, "tier": data["tier"], "objectives": [list(o) for o in S.OBJECTIVES],
        "rule": f"Pareto front over {data['tier']} ({KEY_MIN} to minimise, {KEY_MAX} to maximise) of the {len(fin)} "
                f"finalists (the start and the best of both local-search runs per family); {N_SELECT} candidates, at "
                f"most {MAX_PER_FAMILY} per family, Pareto members first, then by utility = normalised {KEY_MAX} - "
                f"normalised {KEY_MIN}. Ranked by utility.",
        "finalists": [row(f) for f in fin], "selected": sel})
    for x in sel:
        log(f"[{build}] #{x['rank']} {x['id']} {KEY_MAX} {x[KEY_MAX]} {KEY_MIN} {x[KEY_MIN]:.2f} pareto {x['pareto']}")


# ---------------------------------------------------------------- export

def cut_list(d: dict) -> list[tuple[str, int, float, float, float]]:
    """(part, count, length, width, thickness) in mm for a butt-jointed box: front and rear panels full size,
    sides between them, top and bottom between the sides; tie braces between the side walls."""
    c = d["cabinet"]
    w, h, dp, t = c["width"], c["height"], c["depth"], c["wall"]
    parts = [("baffle (front)", 1, h, w, t), ("rear panel", 1, h, w, t), ("side", 2, h, dp - 2 * t, t),
             ("top / bottom", 2, w - 2 * t, dp - 2 * t, t)]
    for k, br in enumerate((d.get("structure") or {}).get("braces") or []):
        span = {"x": w - 2 * t, "y": h - 2 * t, "z": dp - 2 * t}[br["axis"]]
        parts.append((f"tie brace {k + 1} ({br['axis']})", 1, span, br["width_mm"], br["depth_mm"]))
    for k, sh in enumerate((d.get("structure") or {}).get("shelves") or []):
        parts.append((f"shelf {k + 1} (window {sh['window']['width']:g} x {sh['window']['height']:g})", 1, w - 2 * t,
                      dp - 2 * t, sh["thickness_mm"]))
    return parts


def lp2_values(re_ohm: float, fc_hz: float) -> tuple[float, float]:
    """(L in H, C in F) of a 2nd-order Butterworth low-pass (series L, shunt C) into a resistive load Re:
    L = sqrt(2) Re / w0 and C = 1 / (sqrt(2) Re w0), which gives Q = Re sqrt(C / L) = 1/sqrt(2) and -3 dB at fc."""
    w0 = 2.0 * math.pi * fc_hz
    return math.sqrt(2.0) * re_ohm / w0, 1.0 / (math.sqrt(2.0) * re_ohm * w0)


def build_sheet(sid: str, rank: int, d: dict, rec: dict, tier: str) -> str:
    """Markdown build sheet: summary figures, cut list, driver and port positions, port, braces, filter."""
    c, b = d["cabinet"], d["box"]
    der, bem = rec.get("derived") or {}, rec.get("bem") or {}
    fmt = lambda v, nd=1, unit="": "-" if v is None else f"{v:.{nd}f}{unit}"  # noqa: E731
    top = 0.5 * c["height"]
    gross = (c["width"] - 2 * c["wall"]) * (c["height"] - 2 * c["wall"]) * (c["depth"] - 2 * c["wall"]) * 1e-6
    lines = [f"# {sid} (#{rank}) build sheet", "",
             f"Spec `{S.ID}` · {S.TITLE}", "",
             f"Scored at {tier}: {S.SCORER} score {fmt(rec.get('score'))} ({rec.get('verdict')}), preference proxy "
             f"{fmt(rec.get('score_pref'))}, target error {fmt(rec.get('target_error_db'), 2, ' dB')}.", "",
             "## Box", "",
             "| | |", "|---|---|",
             f"| Type | {b['type']}, {d.get('wiring', 'parallel')} wiring |",
             f"| Outside (W x H x D) | {c['width']:.0f} x {c['height']:.0f} x {c['depth']:.0f} mm, "
             f"{c['wall']:.0f} mm MDF, edge radius {c['edge_radius']:.0f} mm |",
             f"| Vb (net) | {b['vb']:.1f} L (inside {gross:.1f} L less {b['displacement']:.2f} L drivers and braces"
             f"{' and the ports' if b['type'] == 'vented' else ''}) |",
             f"| Fill | {b['fill']} |",
             f"| Fb | {fmt(der.get('fb'), 1, ' Hz') if b['type'] == 'vented' else '- (closed; Fc ' + fmt(der.get('fc'), 1, ' Hz') + ')'} |",
             f"| F3 (lumped, half space) | {fmt(der.get('f3'), 1, ' Hz')} |",
             f"| F3 (BEM, free space) | {fmt(bem.get('f3_bem'), 1, ' Hz')} |",
             f"| Max SPL (passband) | {fmt(der.get('max_spl_passband_db'), 1, ' dB')} |", "",
             "## Cut list", "", "| Part | Qty | Length (mm) | Width (mm) | Thickness (mm) |", "|---|---|---|---|---|"]
    lines += [f"| {p} | {n} | {ln:.0f} | {wd:.0f} | {th:.0f} |" for p, n, ln, wd, th in cut_list(d)]
    lines += ["", "The edge radius is routed on the outer edges after assembly.", "", "## Drivers", "",
              "| Slot | Driver | Centre from top (mm) | x (mm) | Polarity | Filter |", "|---|---|---|---|---|---|"]
    for k, s in enumerate(d["drivers"]):
        f = s["filter"]
        filt = "none" if f["kind"] == "none" else (
            f"low-pass order {f['order']} at {f['fc']:.0f} Hz" if f["kind"] == "lowpass"
            else f"series inductor {f.get('l_mh')} mH")
        lines.append(f"| {k + 1} | {s['driver'].get('preset') or 'custom'} | {top - s['y']:.0f} | {s['x']:.0f} | "
                     f"{s['polarity']} | {filt} |")
    lines += ["", "Cut-out diameters and mounting depth from the driver datasheet."]
    for k, s in enumerate(d["drivers"]):
        f = s["filter"]
        if f["kind"] == "lowpass" and f["order"] == 2:
            re_ = s["driver"]["re"]
            l_h, c_f = lp2_values(re_, f["fc"])
            lines.append(f"Slot {k + 1} low-pass starting values (2nd-order Butterworth into Re = {re_:g} ohm, no "
                         f"impedance compensation): L = {l_h * 1e3:.2f} mH, C = {c_f * 1e6:.0f} uF.")
    if b["type"] == "vented":
        p = b["port"]
        lines += ["", "## Port", "",
                  f"{p['count']} x round tube, inner diameter {p['shape']['diameter']:.0f} mm, length "
                  f"{p['length']:.0f} mm, ends {p['ends'].replace('_', ' ')}, on the {p['position']} panel; row "
                  f"centre {top - c['port_y']:.0f} mm from the top, x {c['port_x']:.0f} mm (pitch "
                  f"{1.25 * p['shape']['diameter']:.0f} mm). Tuned to Fb {fmt(der.get('fb'), 1, ' Hz')}; peak port "
                  f"velocity {fmt(der.get('port_velocity_peak_ms'), 1, ' m/s')} at {S.DRIVE_V:g} V."]
    braces = (d.get("structure") or {}).get("braces") or []
    lines += ["", "## Bracing", ""]
    if braces:
        inner_h = c["height"] - 2 * c["wall"]
        for k, br in enumerate(braces):
            lines.append(f"- tie brace {k + 1}: {br['width_mm']:.0f} x {br['depth_mm']:.0f} mm, axis {br['axis']}, "
                         f"{inner_h * (1 - br['u']) + c['wall']:.0f} mm below the top outside, at "
                         f"{100 * br['v']:.0f} % of the inner depth")
    else:
        lines.append("none")
    st = rec.get("structure") or {}
    nl = rec.get("nonlinear") or {}
    lines += ["", "## Figures", "",
              f"- panel radiation re direct sound (100-1000 Hz, FEM screen): {fmt(st.get('panel_rad_rel_db'), 1, ' dB')}",
              f"- nonlinearity proxy at {S.NL_DRIVE_V:g} V: THD max {fmt(nl.get('thd_max_pct'), 2, ' %')}, "
              f"compression max {fmt(nl.get('compression_max_db'), 2, ' dB')}",
              f"- sensitivity {fmt(der.get('sensitivity_2v83_db'), 1, ' dB')} at 2.83 V, |Z| min "
              f"{fmt(der.get('z_min'), 1, ' ohm')}", ""]
    return "\n".join(lines)


def write_cabinet_stl(d: dict, path: Path) -> None:
    """The cabinet preview mesh as STL (`horn-cli box preview --stl`)."""
    from waveopt_studio.config import horn_cli

    proc = subprocess.run([horn_cli(), "box", "preview", "-", "--stl", str(path)], input=json.dumps(d),
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "box preview failed")


def stage_export(build: str) -> None:
    sel = load(rpath(build, "selection.json"))
    if sel is None:
        sys.exit(f"run `select --build {build}` first")
    fin = {f["id"]: f for f in load(rpath(build, "finalists.json"))["finalists"] if "error" not in f}
    designs = all_designs(build)
    out = {"build": build, "candidates": []}
    for x in sel["selected"]:
        sid, d, rec = x["id"], designs[x["id"]], fin[x["id"]]["full"]
        folder = CANDIDATES / build / f"{x['rank']}-{sid}"
        folder.mkdir(parents=True, exist_ok=True)
        dump(folder / "design.json", d)
        write_cabinet_stl(d, folder / "cabinet.stl")
        (folder / "build-sheet.md").write_text(build_sheet(sid, x["rank"], d, rec, sel["tier"]))
        out["candidates"].append({"rank": x["rank"], "id": sid, "folder": str(folder.relative_to(HERE)),
                                  "files": ["design.json", "cabinet.stl", "build-sheet.md"]})
        log(f"[{build}] exported #{x['rank']} {sid} -> {folder}")
    out["provenance"] = provenance()
    dump(CANDIDATES / build / "export.json", out)


# ---------------------------------------------------------------- findings (hosted explorer data, M9)

POINT_EVERY = 4  # sweep points a points-file curve keeps (every 4th of sim.n = 200: 50 per curve)
FULL_KEYS = ("tier", "score", "score_pref", "target_error_db", "verdict", "scores", "subscores", "figures", "derived",
             "bem", "curves", "notes_good", "notes_bad", "mesh")


def _r(x, nd: int = 3):
    """Round floats recursively (non-finite to None) so the published JSON stays small and strict."""
    if isinstance(x, float):
        return round(x, nd) if math.isfinite(x) else None
    if isinstance(x, list):
        return [_r(v, nd) for v in x]
    if isinstance(x, dict):
        return {k: _r(v, nd) for k, v in x.items()}
    return x


def _compact(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False))


def search_meta() -> dict:
    """What the search was asked and allowed to do: the spec's SEARCH (question, constraints, limitations, tags) plus
    the target, scorer, objectives, knob ranges and budget it ran with. Published as run.json `search` and, through
    common.index_entry, in index.json."""
    m = copy.deepcopy(getattr(S, "SEARCH", {}))
    m["spec"] = S.ID
    m.setdefault("dates", [time.strftime("%Y-%m-%d")])
    m["targets"] = copy.deepcopy(S.TARGET)
    m["scorer"], m["objectives"] = S.SCORER, [list(o) for o in S.OBJECTIVES]
    m["builds"] = {b: {"title": BUILDS[b]["title"], "families": fams(b),
                       "common_knobs": [list(k) for k in COMMON_KNOBS + BUILDS[b]["knobs"]],
                       "family_knobs": {f: [list(k) for k in FAMILIES[f]["knobs"]] for f in fams(b)}}
                   for b in BUILDS}
    m.setdefault("budget", {})
    m["budget"].update({
        "samples_per_family": N_VALID, "bem_per_family": N_BEM, "local_solves_per_run": LOCAL_BUDGET,
        "candidates": N_SELECT, "max_per_family": MAX_PER_FAMILY, "screen_tier": "lumped",
        "bem_tier": S.SCREEN_TIER, "rescore_tier": S.RESCORE_TIER, "nl_drive_v": S.NL_DRIVE_V,
        "tiers": {k: {"freqs": len(TIERS[k]["freqs"]), "to_hz": round(max(TIERS[k]["freqs"]))}
                  for k in (S.SCREEN_TIER, S.RESCORE_TIER)}})
    return m


def point_curves(rec: dict, d: dict) -> dict:
    """`freqs, spl, spl_bem, gd` of a points-file entry, every POINT_EVERY-th sweep point: the record's sweep curves
    (BEM-tier records), else a lumped solve of the design (screen records keep no curves). A BEM-tier record from
    before M9 has the scored curve but no sweep: its `spl_axis` (the BEM response) stands in for spl_bem,
    interpolated in log f onto the sweep and None outside it."""
    cv = rec.get("curves") or {}
    sw = cv.get("sweep")
    if sw is None:
        lem = geometry.lem_solve(d)
        sw = {"freqs": lem["freqs"], "spl": lem["spl"], "spl_bem": None, "gd_ms": lem.get("group_delay_ms")}
        bem_tier = rec.get("tier") not in (None, "lumped") and not str(rec.get("tier")).startswith("dry-run")
        if bem_tier and len(cv.get("freqs") or []) >= 2 and len(cv.get("spl_axis") or []) == len(cv["freqs"]):
            lf, lc = np.log(np.asarray(sw["freqs"], float)), np.log(np.asarray(cv["freqs"], float))
            y = np.interp(lf, lc, np.asarray(cv["spl_axis"], float))
            sw["spl_bem"] = [float(v) if lc[0] <= x <= lc[-1] else None for x, v in zip(lf, y)]
    k = slice(None, None, POINT_EVERY)
    bem = sw.get("spl_bem")
    return {"freqs": sw["freqs"][k], "spl": sw["spl"][k], "spl_bem": bem[k] if bem else None,
            "gd": (sw.get("gd_ms") or [])[k]}


def point_row(pid: str, rec: dict, d: dict, screen: dict | None = None) -> dict:
    """One design of <build>-points.json at the highest tier it reached (`screen`: its lumped screen, for BEM-tier
    rows). `obj` is (KEY_MIN, KEY_MAX), the explorer's scatter axes."""
    der, b = rec.get("derived") or {}, d.get("box") or {}
    vented = b.get("type") == "vented"
    row = {"id": pid, "family": rec["family"], "origin": rec.get("origin", "sample"), "tier": rec["tier"],
           "obj": [rec[KEY_MIN], rec[KEY_MAX]], "score": rec["score"], "score_pref": rec.get("score_pref"),
           "err": rec.get("target_error_db"), "f3": der.get("f3"), "f3_bem": (rec.get("bem") or {}).get("f3_bem"),
           "vb": b.get("vb"), "fb": der.get("fb") if vented else None,
           "n_drivers": len(d.get("drivers") or []) or 1, "box_type": b.get("type"),
           "port_count": (b.get("port") or {}).get("count", 1) if vented else 0,
           "braces": len((d.get("structure") or {}).get("braces") or []),
           **point_curves(rec, d), "subscores": rec.get("subscores"), "design": d}
    if screen is not None and "error" not in screen:
        row["screen"] = {"score": screen.get("score"), "target_error_db": screen.get("target_error_db")}
    return row


def build_summary(build: str, rank: int, sid: str, d: dict, rec: dict, tier: str) -> dict:
    """The candidate's build sheet for the explorer: the cut list and LP2 starting values (the same functions as
    `export`), the exported folder if `export` ran, and the build-sheet markdown (the exported file, else built
    now)."""
    folder = CANDIDATES / build / f"{rank}-{sid}"
    sheet = folder / "build-sheet.md"
    lowpass = []
    for k, s in enumerate(d["drivers"]):
        f = s["filter"]
        if f["kind"] == "lowpass" and f.get("order") == 2:
            l_h, c_f = lp2_values(s["driver"]["re"], f["fc"])
            lowpass.append({"slot": k + 1, "fc": f["fc"], "l_mh": l_h * 1e3, "c_uf": c_f * 1e6})
    return {"folder": str(folder.relative_to(HERE)) if folder.exists() else None,
            "files": sorted(x.name for x in folder.iterdir()) if folder.exists() else [],
            "markdown": sheet.read_text() if sheet.exists() else build_sheet(sid, rank, d, rec, tier),
            "cut_list": [list(x) for x in cut_list(d)], "lowpass": lowpass}


def findings_build(build: str) -> tuple[dict, list[dict]] | None:
    """run.json `builds[build]` and the points of one build, from whatever stages exist (None before `screen`)."""
    screen = load(rpath(build, "screen.json"))
    if screen is None:
        return None
    bem = load(rpath(build, "bem.json"), {"results": {}, "tier": tier_name(S.SCREEN_TIER)})
    fin_data = load(rpath(build, "finalists.json"), {"finalists": [], "tier": tier_name(S.RESCORE_TIER)})
    sel = load(rpath(build, "selection.json"))
    lsearch = load(rpath(build, "localsearch.json"), {"families": {}})["families"]
    sdata = load(rpath(build, "samples.json"), {"families": {}})
    designs = all_designs(build)
    fin = {f["id"]: f for f in fin_data["finalists"] if "error" not in f}
    points = []
    for pid, r in screen["results"].items():
        if "error" in r or pid not in designs or (pid in bem["results"] and "error" not in bem["results"][pid]):
            continue
        points.append(point_row(pid, r, designs[pid]))
    for pid, r in bem["results"].items():
        if "error" not in r and pid in designs:
            points.append(point_row(pid, r, designs[pid], screen["results"].get(pid)))
    sel_rows = {x["id"]: x for x in (sel or {}).get("finalists", [])}
    cands = []
    for x in (sel or {}).get("selected", []):
        f, d = fin[x["id"]], designs[x["id"]]
        full = f["full"]
        sc, bm = screen["results"].get(x["id"]), bem["results"].get(x["id"])
        cands.append({
            **x, "obj": [full[KEY_MIN], full[KEY_MAX]], "why": f["why"], "design": d,
            "screen": ({"score": sc["score"], "target_error_db": sc["target_error_db"]}
                       if sc and "error" not in sc else None),
            "bem": ({"tier": bm["tier"], "score": bm["score"], "target_error_db": bm["target_error_db"]}
                    if bm and "error" not in bm else None),
            "full": {k: full[k] for k in FULL_KEYS if k in full}, "structure": full.get("structure"),
            "nonlinear": full.get("nonlinear"),
            "export": build_summary(build, x["rank"], x["id"], d, full, fin_data["tier"])})
    finalists = [{"id": f["id"], "family": f["family"], "why": f["why"], "pareto": sel_rows.get(f["id"], {}).get("pareto"),
                  "utility": sel_rows.get(f["id"], {}).get("utility"), "obj": [f["full"][KEY_MIN], f["full"][KEY_MAX]],
                  "full": {k: f["full"].get(k) for k in ("score", "score_pref", "target_error_db", "verdict")}}
                 for f in fin.values()]
    out = {
        "title": BUILDS[build]["title"], "assumptions": BUILDS[build].get("assumptions", []),
        "rule": sel["rule"] if sel else "No shortlist yet: the run stopped before `select`.",
        "tiers": {"screen": screen.get("tier", "lumped"), "bem": bem.get("tier"), "rescore": fin_data.get("tier")},
        "candidates": cands, "finalists": finalists, "points": f"{build}-points.json", "n_points": len(points),
        "localsearch": {fam: [{k: r.get(k) for k in ("start", "kind", "best", "start_objective", "best_objective",
                                                      "solves", "rejected")} for r in runs]
                        for fam, runs in lsearch.items()},
        "sampling": {fam: {"drawn": f["n_drawn"], "valid": f["n_valid"], "rejections": f["rejections_by_reason"]}
                     for fam, f in sdata["families"].items() if fam in fams(build)},
        "provenance": screen.get("provenance"),
    }
    return out, points


def stage_findings(run_id: str, title: str | None = None, notes: list[str] | None = None) -> None:
    """Publish the run for the hosted explorer (`kind: "enclosure"`): <FINDINGS>/<run_id>/run.json, one points file
    per build, the run's index.json entry and its library rows and cabinet thumbnails. Every solved design is
    included, so any point opens in /studio?mode=enclosure."""
    import library

    out = FINDINGS / run_id
    out.mkdir(parents=True, exist_ok=True)
    run = {"id": run_id, "kind": "enclosure", "title": title or S.TITLE, "generated": time.strftime("%Y-%m-%d"),
           "spec": S.ID, "scorer": S.SCORER, "target": copy.deepcopy(S.TARGET),
           "objectives": [list(o) for o in S.OBJECTIVES], "trade": TRADE, "drive_v": S.DRIVE_V,
           "nl_drive_v": S.NL_DRIVE_V,
           "weights": {"flat": dict(enclosure_score.FLAT_WEIGHTS), "preference": dict(enclosure_score.PREF_WEIGHTS)},
           "families": {k: {"name": v["name"], "blurb": v["blurb"]} for k, v in FAMILIES.items()},
           "builds": {}, "notes": list(notes or []), "search": search_meta()}
    for build in BUILDS:
        res = findings_build(build)
        if res is None:
            continue
        b, points = res
        prov = b.pop("provenance")
        run.setdefault("provenance", prov)
        _compact(out / b["points"], _r(points))
        run["builds"][build] = _r(b)
    if not run["builds"]:
        sys.exit("nothing to publish: run `sample` and `screen` first")
    if any(str(t).startswith("dry-run") for b in run["builds"].values() for t in b["tiers"].values()):
        run["notes"].insert(0, "Dry run: the lumped evaluator stood in for every BEM solve, so no score here is a "
                               "BEM result.")
    _compact(out / "run.json", run)
    common.publish_index(run, FINDINGS)
    library.build_library(run_id, findings=FINDINGS)
    log(f"wrote {out} (" + ", ".join(f"{k}: {v['n_points']} points, {len(v['candidates'])} candidates"
                                    for k, v in run["builds"].items()) + ")")


# ---------------------------------------------------------------- main

STAGES = ["sample", "screen", "bem", "localsearch", "rescore", "select", "export"]


def main(argv: list[str] | None = None) -> None:
    global DRY_RUN
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stages", nargs="+", choices=["bench", *STAGES, "findings", "all"], metavar="stage",
                    help="bench, " + ", ".join(STAGES) + ", findings or all (several run in order)")
    ap.add_argument("--spec", default=SPEC_NAME, help="search problem: scripts/search/specs/<spec>.py (ebs1)")
    ap.add_argument("--dry-run", action="store_true", default=DRY_RUN,
                    help="lumped evaluator instead of BEM (tests and smoke runs)")
    ap.add_argument("--build", nargs="+", default=list(BUILDS), choices=list(BUILDS))
    ap.add_argument("--family", nargs="+", choices=list(FAMILIES))
    ap.add_argument("--limit", type=int, help="bem: at most this many new BEM solves")
    ap.add_argument("--bench-tiers", nargs="*", choices=sorted(TIERS), help="bench: BEM tiers to time "
                    "(default SCREEN_TIER and RESCORE_TIER)")
    ap.add_argument("--run-id", default=os.environ.get("EBS_RUN_ID", S.ID), help="findings: run folder name")
    ap.add_argument("--title", default=None, help="findings: run title (default the spec's TITLE)")
    ap.add_argument("--note", action="append", default=[], help="findings: note shown above the run (repeatable)")
    a = ap.parse_args(argv)
    if a.spec != SPEC_NAME:
        sys.exit("--spec is read before the arguments; pass it on the command line or as EBS_SPEC")
    DRY_RUN = a.dry_run
    stages = [s for st in a.stages for s in (STAGES if st == "all" else [st])]
    if not DRY_RUN and any(st != "findings" for st in stages):
        check_pin()
    for st in stages:
        if st == "findings":
            stage_findings(a.run_id, a.title, a.note)
            continue
        for b in a.build:
            fam = [f for f in (a.family or fams(b)) if f in fams(b)]
            if st == "bench":
                stage_bench(b, a.bench_tiers)
            elif st == "sample":
                stage_sample(b, fam)
            elif st == "screen":
                stage_screen(b, fam)
            elif st == "bem":
                stage_bem(b, fam, a.limit)
            elif st == "localsearch":
                stage_localsearch(b, fam)
            elif st == "rescore":
                stage_rescore(b, fam)
            elif st == "select":
                stage_select(b)
            elif st == "export":
                stage_export(b)


if __name__ == "__main__":
    main()
