#!/usr/bin/env python3
"""Waveguide search: rectangular two-half concrete castings for the gooey-audio 002 and 006 builds.

Breadth search over shape families per build with WaveOpt's geometry, a BEM backend (BEAT on a RunPod GPU by
default, or the local Rust horn-bem), local coordinate search, Full-tier rescoring and casting checks. First run:
"Waveguide search 2.0" (2026-10-27/28), run from the speakers repo against a pinned WaveOpt; this is its home now.
Method, results and learnings for the next run: docs/waveguide-search.md. Stages, each resumable (solves are
cached by design hash in <out>/.cache/jobs):

    waveguide_search.py sample  [--build 002 006]   draw 48 valid designs per family (fixed seed)
    waveguide_search.py screen  [--build ...]       Quick-tier BEM of every valid sample
    waveguide_search.py localsearch [--build ...]   coordinate search from both trade-off ends of every family
    waveguide_search.py rescore [--build ...]       Full tier for the start and best of every local-search run
    waveguide_search.py select  [--build ...]       six candidates per build
    waveguide_search.py reference                   earlier C4 Cross Ribs under 002 conditions
    waveguide_search.py crosscheck [--build ...]    local horn-bem vs the search backend; 006 at the real height
    waveguide_search.py refine  [--build ...]       mesh refinement of the strongest candidates
    waveguide_search.py export  [--build ...]       design JSON + full/upper/lower STL + casting checks
    waveguide_search.py findings --run-id ID        data for the hosted /findings explorer (web/public/findings)

From the repository root, with the studio venv (scripts/setup-local.sh) and release binaries:
    cargo build --release -p horn-cli -p horn-bem
    WGS_OUT=runs/waveguide-search/<run> python/.venv/bin/python scripts/search/waveguide_search.py all
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import math
import os
import platform
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

WAVEOPT = Path(__file__).resolve().parents[2]
# Run directory: results/, candidates/ and the solve cache. Searches write under runs/ (gitignored); the findings
# stage publishes the curated data into web/public/findings.
HERE = Path(os.environ.get("WGS_OUT", WAVEOPT / "runs" / "waveguide-search" / "latest")).resolve()
FINDINGS = WAVEOPT / "web" / "public" / "findings"
os.environ.setdefault("WAVEOPT_HORN_CLI", str(WAVEOPT / "target" / "release" / "horn-cli"))
os.environ.setdefault("WAVEOPT_HORN_BEM", str(WAVEOPT / "target" / "release" / "horn-bem"))
os.environ.setdefault("WAVEOPT_RUNS", str(HERE / ".cache" / "runs"))
sys.path.insert(0, str(WAVEOPT / "python"))

from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.jobs import TIERS, JobManager  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

RESULTS = HERE / "results"
CANDIDATES = HERE / "candidates"
SEED = 20261027
THREADS = int(os.environ.get("WGS_THREADS", os.cpu_count() or 4))

# ---------------------------------------------------------------- spec
# The search problem (targets, builds, families, knobs, validity rules and the metadata shown in /findings) lives in
# scripts/search/specs/<name>.py. --spec (or WGS_SPEC) picks it; wgs2 is the first run, wgs3 the free-standing ellipse.
_pre = argparse.ArgumentParser(add_help=False)
_pre.add_argument("--spec", default=os.environ.get("WGS_SPEC", "wgs2"))
SPEC_NAME = _pre.parse_known_args()[0].spec
sys.path.insert(0, str(Path(__file__).resolve().parent))
S = importlib.import_module(f"specs.{SPEC_NAME}")

TARGET_H, TARGET_V, BAND = S.TARGET_H, S.TARGET_V, S.BAND
BUILDS, FAMILIES, COMMON_KNOBS = S.BUILDS, S.FAMILIES, S.COMMON_KNOBS
CATEGORICAL, ORGANIC_FAMILIES = S.CATEGORICAL, S.ORGANIC_FAMILIES
N_VALID, N_SELECT = S.N_VALID, S.N_SELECT
MAX_PER_FAMILY = getattr(S, "MAX_PER_FAMILY", 1)


def fams(build: str) -> list[str]:
    return BUILDS[build]["families"]


def knobs_for(build: str, fam: str) -> list[tuple[str, float, float]]:
    return COMMON_KNOBS + BUILDS[build]["knobs"] + FAMILIES[fam]["knobs"]


def build_design(build: str, fam: str, values: dict[str, float]) -> dict:
    return S.build_design(build, fam, values)


def validity(build: str, d: dict) -> tuple[list[str], dict]:
    """Rejection reasons (empty = geometrically valid) and the instant-check report."""
    try:
        chk = geometry.check(d)
    except Exception as exc:  # noqa: BLE001
        return [f"check failed: {exc}"], {}
    reasons = [f"{f['code']}: {f['message']}" for f in chk["findings"]
               if f["level"] in ("error", "warn") and f["code"] not in S.IGNORE_CHECKS]
    # The WaveOpt `pinch` warning already rejects any narrowing wall (min dr/dz < 0), which is what the bowl needs to
    # release along the axis. No extra draft margin: a 0 deg compression-driver exit has zero slope at the throat by
    # construction, so a positive threshold would only filter on os_k.
    return reasons + S.reasons(build, d, chk), chk


# ---------------------------------------------------------------- metrics

def coverage(analysis: dict) -> dict:
    """Error against the requested H/V coverage over BAND, in octaves (log2 of beamwidth / target)."""
    f = np.asarray(analysis["freqs"])
    m = (f >= BAND[0]) & (f <= BAND[1])
    out = {"band_hz": list(BAND), "target_deg": [TARGET_H, TARGET_V], "n_freqs": int(m.sum())}
    lf = np.log(f[m])
    edges = np.concatenate([[lf[0]], 0.5 * (lf[1:] + lf[:-1]), [lf[-1]]])
    wts = np.diff(edges)
    wts = wts / wts.sum()
    planes = {}
    for key, target in (("h", TARGET_H), ("v", TARGET_V)):
        bw = np.asarray(analysis[f"beamwidth_{key}"])[m]
        e = np.log2(bw / target)
        within = np.abs(bw / target - 1.0) <= 0.2
        planes[key] = {
            "rms_oct": float(np.sqrt((wts * e**2).sum())),
            "mean_oct": float((wts * e).sum()),
            "geo_mean_deg": float(target * 2 ** (wts * e).sum()),
            "min_deg": float(bw.min()),
            "max_deg": float(bw.max()),
            "within_20pct": float((wts * within).sum()),
        }
    out.update(planes)
    out["error_oct"] = float(math.sqrt(0.5 * (planes["h"]["rms_oct"] ** 2 + planes["v"]["rms_oct"] ** 2)))
    unmet = []
    for key, name, target in (("h", "horizontal", TARGET_H), ("v", "vertical", TARGET_V)):
        p = planes[key]
        if p["within_20pct"] < 0.5:
            unmet.append(f"{name} {target:.0f} deg not met: within +/-20% over only {100 * p['within_20pct']:.0f}% of "
                         f"{BAND[0] / 1000:g}-{BAND[1] / 1000:g} kHz (mean {p['geo_mean_deg']:.0f} deg, "
                         f"range {p['min_deg']:.0f}-{p['max_deg']:.0f})")
    out["unmet"] = unmet
    return out


def summarize(analysis: dict, full: bool = False) -> dict:
    keys = ["score", "verdict", "subscores", "median_beamwidth", "pattern_control_hz", "lobing_db", "onaxis_dip_db",
            "freqs", "beamwidth_h", "beamwidth_v", "notes_good", "notes_bad"]
    out = {k: analysis[k] for k in keys}
    if full:
        out.update({k: analysis[k] for k in ("angles", "norm_h", "norm_v", "spin", "impedance_norm")})
    return out


# ---------------------------------------------------------------- solving

# Search backend: BEAT CUDA on a RunPod GPU (owner decision, 2026-10-27) or the local Rust horn-bem.
BACKEND = os.environ.get("WGS_BACKEND", "beat-cloud")
_MGRS: dict[str, JobManager] = {}
_CLOUD = None


def cloud():
    global _CLOUD
    if _CLOUD is None:
        from waveopt_studio.runpod.client import RunPodClient
        from waveopt_studio.runpod.session import CloudBackend, CloudConfig
        client = RunPodClient()
        create = client.create_pod

        def create_pod(spec: dict) -> dict:
            # WaveOpt pins pods to its network volume's datacenter (EU-RO-1). When that has no stock, take a GPU
            # anywhere with a pod-local volume instead (Julia/BEAT reinstall on boot, ~5 min; nothing persists).
            # RunPod's allowedCudaVersions filter matched no host at all on 2026-10-27 (any version), so it is
            # dropped too; the pod worker refuses to go ready unless BEAT's CUDA backend loads on the driver.
            try:
                return create(spec)
            except Exception as exc:  # noqa: BLE001
                if "no instances" not in str(exc):
                    raise
                drop = ("networkVolumeId", "dataCenterIds", "allowedCudaVersions")
                anywhere = {k: v for k, v in spec.items() if k not in drop}
                anywhere["volumeInGb"] = 40
                log("no GPU in the volume's datacenter; requesting one anywhere with a pod-local volume")
                return create(anywhere)

        client.create_pod = create_pod
        _CLOUD = CloudBackend(client, CloudConfig(max_hours=float(os.environ.get("WGS_CLOUD_MAX_HOURS", "8"))))
    return _CLOUD


def unfold(mesh: dict) -> dict:
    """Mirror a quarter (xy) or half (x) BEM body into the full closed body (vertices on the planes are shared)."""
    v = np.asarray(mesh["vertices"], float)
    t = np.asarray(mesh["triangles"], np.int64)
    tags = np.asarray(mesh["tags"])
    signs = {"x": [(1, 1), (-1, 1)], "xy": [(1, 1), (-1, 1), (1, -1), (-1, -1)]}[mesh["symmetry"]]
    vs, ts, gs = [], [], []
    for k, (sx, sy) in enumerate(signs):
        vs.append(v * [sx, sy, 1.0])
        tt = t + k * len(v)
        ts.append(tt if sx * sy > 0 else tt[:, [0, 2, 1]])
        gs.append(tags)
    allv = np.vstack(vs)
    key = np.round(allv, 6)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    tri = inv.reshape(-1)[np.vstack(ts)]
    return {**mesh, "vertices": uniq.tolist(), "triangles": tri.tolist(), "tags": np.concatenate(gs).tolist(),
            "symmetry": "off"}


def clean(mesh: dict) -> tuple[dict, int]:
    """Merge coincident vertices and drop the triangles that collapse. Some WaveOpt free-mount bodies carry a
    duplicated vertex pair at the flange edge with zero-area triangles between them; horn-bem tolerates that,
    BEAT's singular quadrature does not."""
    v = np.asarray(mesh["vertices"], float)
    t = np.asarray(mesh["triangles"], np.int64)
    uniq, first, inv = np.unique(np.round(v, 6), axis=0, return_index=True, return_inverse=True)
    if len(uniq) == len(v):
        return mesh, 0
    inv = inv.reshape(-1)
    tt = inv[t]
    keep = (tt[:, 0] != tt[:, 1]) & (tt[:, 1] != tt[:, 2]) & (tt[:, 0] != tt[:, 2])
    out = {**mesh, "vertices": v[first].tolist(), "triangles": tt[keep].tolist(),
           "tags": np.asarray(mesh["tags"])[keep].tolist()}
    return out, int((~keep).sum())


UNFOLDED = HERE / "results" / "beat-mesh-repairs.json"


class BeatWithUnfold:
    """BEAT 0.2.0 CUDA fails in its singular quadrature (`remap_shared_edge` BoundsError) on meshes with
    degenerate triangles. Meshes are cleaned first (see clean); if BEAT still fails, the design is re-solved as the
    unfolded full model. Every repair is listed in results/beat-mesh-repairs.json."""

    def __init__(self, inner):
        self.inner = inner
        for k in ("name", "family", "label", "kind"):
            setattr(self, k, getattr(inner, k))

    def __getattr__(self, k):
        return getattr(self.inner, k)

    def solve(self, bem, spec, on_result, cancel=None):
        mesh, dropped = clean(bem["mesh"])
        if dropped:
            bem = {**bem, "mesh": mesh}
            done = load(UNFOLDED, [])
            done.append({"name": CURRENT.get("name"), "tier": CURRENT.get("tier"), "repair": "merged duplicate "
                         f"vertices, dropped {dropped} zero-area triangles"})
            dump(UNFOLDED, done)
        try:
            return self.inner.solve(bem, spec, on_result, cancel)
        except RuntimeError as exc:
            if "BoundsError" not in str(exc) or bem["mesh"]["symmetry"] == "off":
                raise
            full = {**bem, "mesh": unfold(bem["mesh"])}
            spec.symmetry = "off"
            done = load(UNFOLDED, [])
            done.append({"name": CURRENT.get("name"), "tier": CURRENT.get("tier"), "repair": "unfolded "
                         f"{bem['mesh']['symmetry']} model to full ({len(full['mesh']['triangles'])} triangles)"})
            dump(UNFOLDED, done)
            log(f"BEAT symmetry bug on {CURRENT.get('name')}; re-solving the unfolded full model")
            return self.inner.solve(full, spec, on_result, cancel)


CURRENT: dict = {}


def manager(backend: str) -> JobManager:
    if backend not in _MGRS:
        impl = BeatWithUnfold(cloud()) if backend == "beat-cloud" else RustBem(threads=THREADS)
        _MGRS[backend] = JobManager({backend: impl}, cache_dir=HERE / ".cache" / "jobs")
    return _MGRS[backend]


def solve(d: dict, tier: str, backend: str | None = None, mesh_scale: float = 1.0) -> dict:
    backend = backend or BACKEND
    for attempt in range(int(os.environ.get("WGS_CLOUD_RETRIES", "60"))):
        try:
            return _solve(d, tier, backend, mesh_scale)
        except RuntimeError as exc:
            # GPU stock comes and goes: wait and ask RunPod again instead of recording a failed sample.
            if backend != "beat-cloud" or ("cloud GPU" not in str(exc) and "instances" not in str(exc)):
                raise
            log(f"cloud unavailable (attempt {attempt + 1}): {str(exc)[:120]}; retrying in 60 s")
            c = cloud()
            transient = any(x in str(exc) for x in ("disconnected", "timed out", "ConnectError", "Temporary"))
            if transient and c.st.pod_id:
                c.state, c.message = "booting", "re-attaching after a network error"
                c._spawn(c._wait_ready)  # keep the pod (and its install); poll it again
            else:
                c.stop()  # deletes a pod that came up broken; nothing to delete if none was created
            time.sleep(60)
    raise RuntimeError("cloud GPU unavailable after retries")


def _solve(d: dict, tier: str, backend: str, mesh_scale: float = 1.0) -> dict:
    CURRENT.update(name=d.get("name"), tier=tier)
    t0 = time.time()
    job = manager(backend).submit(d, tier, backend, supersede=False, mesh_scale=mesh_scale)
    while job.state not in ("done", "error", "cancelled"):
        time.sleep(0.2)
    if job.state != "done":
        raise RuntimeError(job.error or job.state)
    mesh = next((e for e in job.events if e.get("type") == "mesh"), {})
    return {"analysis": job.analysis, "cached": job.cached, "elapsed_s": round(time.time() - t0, 1), "mesh_event": mesh,
            "backend": backend}


def mesh_info(d: dict, tier: str, scale: float = 1.0) -> dict:
    b = geometry.bem_mesh(d, TIERS[tier]["mesh"], scale=scale)
    from waveopt_studio.jobs import mesh_resolution
    res = mesh_resolution(b["summary"], max(TIERS[tier]["freqs"]))
    return {"triangles": len(b["mesh"]["triangles"]), "symmetry": b["mesh"]["symmetry"],
            "max_edge_mm_by_tag": b["summary"]["max_edge_mm_by_tag"], "resolution_warning": res["warning"],
            "guideline_hz_by_tag": {t["name"]: round(t["guideline_frequency_hz"]) for t in res["tags"]}}


def provenance() -> dict:
    def sha(p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
    head = subprocess.run(["git", "-C", str(WAVEOPT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(WAVEOPT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    return {"waveopt_commit": head, "dirty": bool(dirty),
            "horn_bem_sha256_16": sha(os.environ["WAVEOPT_HORN_BEM"]),
            "horn_cli_sha256_16": sha(os.environ["WAVEOPT_HORN_CLI"]),
            "backend": BACKEND,
            "backend_detail": ("BEAT Engine (Galerkin P1/DP0 Burton-Miller, float32) CUDA on a RunPod GPU, "
                               f"beat-engine {os.environ.get('WAVEOPT_BEAT_VERSION', '0.2.0')}"
                               + (f", {_CLOUD.st.gpu}" if _CLOUD is not None and _CLOUD.st.gpu else ""))
            if BACKEND == "beat-cloud" else "horn-bem (native Rust collocation Burton-Miller), f32",
            "rust_precision": "f32", "threads": THREADS, "host": f"{platform.machine()} {os.cpu_count()} cpu",
            "tiers": {k: {"mesh": TIERS[k]["mesh"], "freqs_hz": [round(x, 1) for x in TIERS[k]["freqs"]]}
                      for k in ("quick", "full")}}


def check_pin() -> None:
    """Refuse to search on a dirty checkout: every result records the WaveOpt commit it was solved with."""
    p = provenance()
    if p["dirty"] and not os.environ.get("WGS_ALLOW_DIRTY"):
        sys.exit("WaveOpt has uncommitted changes; commit them (or set WGS_ALLOW_DIRTY=1) so results are reproducible")


# ---------------------------------------------------------------- io

def rpath(build: str, name: str) -> Path:
    p = RESULTS / build / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, allow_nan=False))
    tmp.replace(path)


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ---------------------------------------------------------------- stages

def stage_sample(build: str) -> None:
    from scipy.stats import qmc

    out = {"build": build, "seed": SEED, "n_valid_target": N_VALID, "families": {}}
    for fi, fam in enumerate(fams(build)):
        ks = knobs_for(build, fam)
        seed = SEED + 1000 * S.seed_offset(build) + fi
        sampler = qmc.LatinHypercube(d=len(ks), seed=seed)
        draws, valid = [], 0
        for batch in range(40):
            for u in sampler.random(N_VALID):
                vals = {k: lo + float(x) * (hi - lo) for (k, lo, hi), x in zip(ks, u)}
                d = build_design(build, fam, vals)
                idx = len(draws)
                d["name"] = f"{build}-{fam}-{idx:03d}"
                reasons, chk = validity(build, d)
                rec = {"id": d["name"], "batch": batch, "unit": [round(float(x), 6) for x in u],
                       "values": {k: round(v, 5) for k, v in vals.items()}, "design": d, "valid": not reasons,
                       "rejected": reasons,
                       "check": {k: chk.get(k) for k in ("plate_size_mm", "overall_depth_mm", "min_flare_slope",
                                                          "min_crease_radius_mm", "min_mouth_wall_angle_deg",
                                                          "coverage_deg", "symmetry")}}
                if not reasons and valid < N_VALID:
                    valid += 1
                    rec["selected"] = True
                draws.append(rec)
            if valid >= N_VALID:
                break
        # Hand-picked starting points (S.SEEDS): solved with the samples and used as extra local-search starts.
        for si, seed in enumerate(getattr(S, "SEEDS", {}).get(fam, [])):
            vals = {k: float(seed["values"][k]) for k, _, _ in ks}
            d = build_design(build, fam, vals)
            d["name"] = f"{build}-{fam}-S{si}"
            reasons, chk = validity(build, d)
            draws.append({"id": d["name"], "batch": -1, "seed": seed["why"],
                          "unit": [round((vals[k] - lo) / (hi - lo), 6) for k, lo, hi in ks],
                          "values": {k: round(v, 5) for k, v in vals.items()}, "design": d, "valid": not reasons,
                          "rejected": reasons, "selected": not reasons,
                          "check": {k: chk.get(k) for k in ("plate_size_mm", "overall_depth_mm", "coverage_deg")}})
            log(f"[{build}] {fam}: seed {d['name']} ({seed['why']}) {'valid' if not reasons else reasons}")
        reasons_count: dict[str, int] = {}
        for r in draws:
            for x in r["rejected"]:
                key = x.split(":")[0]
                reasons_count[key] = reasons_count.get(key, 0) + 1
        out["families"][fam] = {"name": FAMILIES[fam]["name"], "seed": seed, "knobs": ks, "draws": draws,
                                "n_drawn": len(draws), "n_valid": valid, "rejections_by_reason": reasons_count}
        log(f"[{build}] {fam}: {valid} valid of {len(draws)} drawn; rejections {reasons_count}")
    dump(rpath(build, "samples.json"), out)


def selected_samples(build: str) -> dict[str, list[dict]]:
    s = load(rpath(build, "samples.json"))
    if s is None:
        sys.exit(f"run `sample --build {build}` first")
    return {fam: [r for r in s["families"][fam]["draws"] if r.get("selected")] for fam in fams(build)}


def all_designs(build: str) -> dict[str, dict]:
    """Every solved design by id: the selected samples plus every local-search point."""
    designs = {r["id"]: r["design"] for rs in selected_samples(build).values() for r in rs}
    for runs in load(rpath(build, "localsearch.json"), {"families": {}})["families"].values():
        for run in runs:
            designs.update({e["id"]: e["design"] for e in run["evals"]})
    return designs


def stage_screen(build: str, families: list[str] | None = None) -> None:
    path = rpath(build, "screen.json")
    screen = load(path, {"build": build, "tier": "quick", "results": {}})
    samples = selected_samples(build)
    for fam in families or fams(build):
        for r in samples[fam]:
            if r["id"] in screen["results"] and "error" not in screen["results"][r["id"]]:
                continue
            try:
                res = solve(r["design"], "quick")
                a = res["analysis"]
                screen["results"][r["id"]] = {"family": fam, **summarize(a), "coverage": coverage(a),
                                              "solve_s": res["elapsed_s"], "cached": res["cached"]}
                log(f"[{build}] {r['id']} quick {a['score']:5.1f} cov {screen['results'][r['id']]['coverage']['error_oct']:.3f} "
                    f"bw {a['median_beamwidth'][0]:.0f}x{a['median_beamwidth'][1]:.0f} ({res['elapsed_s']}s)")
            except Exception as exc:  # noqa: BLE001
                screen["results"][r["id"]] = {"family": fam, "error": str(exc)}
                log(f"[{build}] {r['id']} ERROR {exc}")
            dump(path, screen)
    screen["provenance"] = provenance()
    dump(path, screen)


def finalists_for(rows: list[tuple[str, dict]]) -> list[tuple[str, str]]:
    """Two finalists per family: coverage-leaning and quality-leaning ends of its trade-off."""
    ok = [(i, r) for i, r in rows if "error" not in r]
    if not ok:
        return []
    scores = np.array([r["score"] for _, r in ok])
    covs = np.array([r["coverage"]["error_oct"] for _, r in ok])
    med_s, med_c = float(np.median(scores)), float(np.median(covs))
    a = min((x for x in ok if x[1]["score"] >= med_s), key=lambda x: x[1]["coverage"]["error_oct"])
    b = max((x for x in ok if x[1]["coverage"]["error_oct"] <= med_c), key=lambda x: x[1]["score"])
    picks = [(a[0], "coverage-leaning: least coverage error among samples scoring at or above the family median")]
    if b[0] != a[0]:
        picks.append((b[0], "quality-leaning: best score among samples at or below the family median coverage error"))
    else:
        rank_s = (-scores).argsort().argsort()
        rank_c = covs.argsort().argsort()
        order = np.argsort(rank_s + rank_c)
        for j in order:
            if ok[j][0] != a[0]:
                picks.append((ok[j][0], "runner-up by summed score and coverage ranks (both ends picked the same sample)"))
                break
    return picks


LOCAL_BUDGET = int(os.environ.get("WGS_LOCAL_BUDGET", S.LOCAL_BUDGET))  # Quick BEM solves per local-search run
LOCAL_STEP, LOCAL_MIN_STEP = 0.12, 0.02  # unit-cube coordinate steps


def stage_localsearch(build: str) -> None:
    """Coordinate search in each family's unit cube from both trade-off ends found by screening.

    The coverage-leaning run minimises coverage error + 0.01 oct per score point below the family's median score;
    the quality-leaning run maximises score - 100 points per octave of coverage error above the family's median
    error. Each run gets LOCAL_BUDGET Quick solves; geometrically invalid steps are recorded but cost no solve.
    Steps start at 0.12 of each knob's range and halve after a pass without improvement.
    """
    import random

    screen = load(rpath(build, "screen.json"))
    samples = selected_samples(build)
    path = rpath(build, "localsearch.json")
    out = load(path, {"build": build, "budget_per_run": LOCAL_BUDGET, "families": {}})
    for fi, fam in enumerate(fams(build)):
        if out["families"].get(fam) and all(r.get("complete") for r in out["families"][fam]):
            continue
        rows = [(i, r) for i, r in screen["results"].items() if r["family"] == fam and "error" not in r]
        med_s = float(np.median([r["score"] for _, r in rows]))
        med_c = float(np.median([r["coverage"]["error_oct"] for _, r in rows]))
        ks = knobs_for(build, fam)
        by_id = {r["id"]: r for r in samples[fam]}
        runs = []
        starts = finalists_for([(i, r) for i, r in rows])
        starts += [(r["id"], f"quality-leaning from seed: {r['seed']}") for r in samples[fam]
                   if r.get("seed") and r["id"] in screen["results"] and "error" not in screen["results"][r["id"]]
                   and r["id"] not in [s for s, _ in starts]]
        for ti, (tag, (sid, why)) in enumerate(zip("abcdef", starts)):
            kind = "coverage" if why.startswith("coverage") else "quality"

            def objective(score: float, cov: float) -> float:  # lower is better
                if kind == "coverage":
                    return cov + 0.01 * max(0.0, med_s - score)
                return -(score - 100.0 * max(0.0, cov - med_c))

            start = screen["results"][sid]
            cur_u = list(by_id[sid]["unit"])
            cur_obj = objective(start["score"], start["coverage"]["error_oct"])
            run = {"start": sid, "kind": kind, "why": why, "median_score": med_s, "median_coverage_oct": med_c,
                   "start_objective": cur_obj, "best": sid, "best_objective": cur_obj, "evals": [], "rejected": 0}
            rng = random.Random(SEED + 1000 * S.seed_offset(build) + 100 * fi + ti)
            steps = [LOCAL_STEP] * len(ks)
            solves = attempts = 0
            while solves < LOCAL_BUDGET and attempts < 8 * LOCAL_BUDGET and max(steps) >= LOCAL_MIN_STEP:
                improved = False
                for j in rng.sample(range(len(ks)), len(ks)):
                    if solves >= LOCAL_BUDGET:
                        break
                    for sign in (1, -1) if rng.random() < 0.5 else (-1, 1):
                        u = list(cur_u)
                        u[j] = min(1.0, max(0.0, u[j] + sign * steps[j]))
                        if u[j] == cur_u[j]:
                            continue
                        attempts += 1
                        vals = {k: lo + x * (hi - lo) for (k, lo, hi), x in zip(ks, u)}
                        d = build_design(build, fam, vals)
                        d["name"] = f"{build}-{fam}-L{tag}{len(run['evals']):03d}"
                        reasons, _ = validity(build, d)
                        ev = {"id": d["name"], "unit": [round(x, 6) for x in u], "knob": ks[j][0],
                              "step": round(sign * steps[j], 4), "values": {k: round(v, 5) for k, v in vals.items()},
                              "design": d, "rejected": reasons}
                        run["evals"].append(ev)
                        if reasons:
                            run["rejected"] += 1
                            continue
                        try:
                            a = solve(d, "quick")["analysis"]
                        except Exception as exc:  # noqa: BLE001
                            ev["error"] = str(exc)
                            continue
                        solves += 1
                        cov = coverage(a)
                        ev.update(score=a["score"], coverage_error_oct=cov["error_oct"])
                        screen["results"][d["name"]] = {"family": fam, "origin": f"local-{kind}", **summarize(a),
                                                        "coverage": cov}
                        obj = objective(a["score"], cov["error_oct"])
                        ev["objective"] = obj
                        log(f"[{build}] {d['name']} {ks[j][0]} {sign * steps[j]:+.3f}: {a['score']:5.1f} "
                            f"cov {cov['error_oct']:.3f} obj {obj:.4f} (best {cur_obj:.4f})")
                        if obj < cur_obj - 1e-4:
                            cur_u, cur_obj = u, obj
                            run["best"], run["best_objective"] = d["name"], obj
                            improved = True
                            break
                if not improved:
                    steps = [0.5 * x for x in steps]
            run["solves"], run["complete"] = solves, True
            runs.append(run)
            out["families"][fam] = runs
            dump(path, out)
            dump(rpath(build, "screen.json"), screen)
            log(f"[{build}] local {fam} {kind}: {sid} {run['start_objective']:.4f} -> {run['best']} "
                f"{run['best_objective']:.4f} ({solves} solves, {run['rejected']} rejected)")
    out["provenance"] = provenance()
    dump(path, out)


def finalists_after_local(build: str, fam: str, screen: dict) -> list[tuple[str, str]]:
    ls = load(rpath(build, "localsearch.json"), {"families": {}})["families"].get(fam)
    if not ls:
        rows = [(i, r) for i, r in screen["results"].items() if r["family"] == fam and not r.get("origin")]
        return finalists_for(rows)
    picks = []
    for run in ls:
        # Both ends of every run: the local-search best and its starting sample. The search optimises a Quick-tier
        # objective, so the Full tier decides; the start is kept so refinement can never lose a strong design.
        for sid, why in ((run["best"], f"{run['kind']}-leaning local-search best from {run['start']}"),
                         (run["start"], f"start of the {run['kind']}-leaning local search ({run['why']})")):
            if sid not in [p[0] for p in picks]:
                picks.append((sid, why))
    return picks


def stage_rescore(build: str) -> None:
    screen = load(rpath(build, "screen.json"))
    designs = all_designs(build)
    path = rpath(build, "finalists.json")
    fin = load(path, {"build": build, "tier": "full", "finalists": []})
    done = {f["id"]: f for f in fin["finalists"] if "error" not in f}
    out = []
    for fam in fams(build):
        for sid, why in finalists_after_local(build, fam, screen):
            if sid in done:
                out.append({**done[sid], "why": why})
                continue
            d = designs[sid]
            try:
                res = solve(d, "full")
                a = res["analysis"]
                rec = {"id": sid, "family": fam, "why": why, "quick": {"score": screen["results"][sid]["score"],
                       "coverage_error_oct": screen["results"][sid]["coverage"]["error_oct"]},
                       "full": {**summarize(a, full=True), "coverage": coverage(a)}, "solve_s": res["elapsed_s"],
                       "mesh": mesh_info(d, "full")}
                log(f"[{build}] {sid} FULL {a['score']:5.1f} cov {rec['full']['coverage']['error_oct']:.3f} ({res['elapsed_s']}s)")
            except Exception as exc:  # noqa: BLE001
                rec = {"id": sid, "family": fam, "why": why, "error": str(exc)}
                log(f"[{build}] {sid} FULL ERROR {exc}")
            out.append(rec)
            fin["finalists"] = out + [f for f in fin["finalists"] if f["id"] not in {o["id"] for o in out}]
            dump(path, fin)
    fin["finalists"] = out
    fin["provenance"] = provenance()
    dump(path, fin)


def pareto(points: list[tuple[float, float]]) -> list[bool]:
    """Non-dominated flags for (coverage error to minimise, score to maximise)."""
    flags = []
    for i, (c, s) in enumerate(points):
        dom = any((c2 <= c and s2 >= s) and (c2 < c or s2 > s) for j, (c2, s2) in enumerate(points) if j != i)
        flags.append(not dom)
    return flags


def stage_select(build: str) -> None:
    fin = [f for f in load(rpath(build, "finalists.json"))["finalists"] if "error" not in f]
    pts = [(f["full"]["coverage"]["error_oct"], f["full"]["score"]) for f in fin]
    front = pareto(pts)
    c = np.array([p[0] for p in pts])
    s = np.array([p[1] for p in pts])
    util = (s - s.min()) / max(1e-9, np.ptp(s)) - (c - c.min()) / max(1e-9, np.ptp(c))
    for f, on, u in zip(fin, front, util):
        f["pareto"], f["utility"] = bool(on), round(float(u), 4)
    chosen, used = [], {}
    for f in sorted(fin, key=lambda f: (not f["pareto"], -f["utility"])):
        if used.get(f["family"], 0) < MAX_PER_FAMILY and len(chosen) < N_SELECT:
            chosen.append(f)
            used[f["family"]] = used.get(f["family"], 0) + 1
    chosen.sort(key=lambda f: -f["utility"])
    sel = []
    for rank, f in enumerate(chosen, 1):
        sel.append({"rank": rank, "id": f["id"], "family": f["family"], "pareto": f["pareto"], "utility": f["utility"],
                    "score": f["full"]["score"], "coverage_error_oct": f["full"]["coverage"]["error_oct"],
                    "unmet": f["full"]["coverage"]["unmet"]})
    dump(rpath(build, "selection.json"), {
        "build": build,
        "rule": f"Pareto front over Full-tier (coverage error, score) of the {len(fin)} finalists (the start and the "
                f"best of both local-search runs per family); {N_SELECT} candidates, at most {MAX_PER_FAMILY} per family (shape "
                f"diversity), Pareto members "
                "first, then by utility = normalised score - normalised coverage error. Ranked by utility.",
        "finalists": [{"id": f["id"], "family": f["family"], "pareto": f["pareto"], "utility": f["utility"],
                       "score": f["full"]["score"], "coverage_error_oct": f["full"]["coverage"]["error_oct"]} for f in fin],
        "selected": sel})
    for x in sel:
        log(f"[{build}] #{x['rank']} {x['id']} score {x['score']} cov {x['coverage_error_oct']:.3f} pareto {x['pareto']}")


def stage_reference() -> None:
    src = WAVEOPT / "examples" / "designs" / "c4-cross-ribs.json"
    hist = json.loads(src.read_text())
    match = copy.deepcopy(hist)
    match["name"] = "C4 Cross Ribs (002 conditions: free-standing, DE250 throat)"
    match["mount"]["mode"] = "free"
    out = {"source": str(src.relative_to(WAVEOPT)), "note": "Historical design unchanged except the mount. Its 266.6 mm "
           "square casting is outside this study's bounds; it is a compression-driver reference, not a candidate.",
           "design_historical": hist, "design_matching": match, "runs": {}}
    for label, d in (("matching", match), ("historical_conditions", hist)):
        for tier in ("quick", "full"):
            res = solve(d, tier)
            a = res["analysis"]
            out["runs"][f"{label}_{tier}"] = {**summarize(a, full=(tier == "full")), "coverage": coverage(a),
                                             "mesh": mesh_info(d, tier)}
            log(f"[ref] {label} {tier}: {a['score']} cov {coverage(a)['error_oct']:.3f}")
    out["provenance"] = provenance()
    dump(RESULTS / "reference-cross-ribs.json", out)


def stage_crosscheck(build: str) -> None:
    """Selected candidates at the Full tier: local Rust horn-bem vs the search backend (BEAT), or, when the search
    already ran on horn-bem, a finer BEM mesh (S.FINE_SCALE); 006 also at the real tweeter height."""
    sel = load(rpath(build, "selection.json"))["selected"]
    designs = all_designs(build)
    path = rpath(build, "crosscheck.json")
    out = load(path, {"build": build, "runs": {}})
    for x in sel:
        d = designs[x["id"]]
        runs = out["runs"].setdefault(x["id"], {})
        fine = getattr(S, "FINE_SCALE", 0.75)
        todo = [("rust_full", d, "full", "rust", 1.0)] if BACKEND != "rust" else [("fine_full", d, "full", "rust", fine)]
        if BUILDS[build].get("real_axis_offset_y"):
            real = copy.deepcopy(d)
            real["mount"]["axis_offset_y"] = BUILDS[build]["real_axis_offset_y"]
            todo.append(("real_position_full", real, "full", BACKEND, 1.0))
        for key, dd, tier, backend, scale in todo:
            if key in runs and "error" not in runs[key]:
                continue
            try:
                res = solve(dd, tier, backend, scale)
                a = res["analysis"]
                runs[key] = {"backend": backend, "axis_offset_y": dd["mount"]["axis_offset_y"], "mesh_scale": scale,
                             **summarize(a, full=True), "coverage": coverage(a), "mesh": mesh_info(dd, tier, scale),
                             "solve_s": res["elapsed_s"]}
                log(f"[{build}] crosscheck {x['id']} {key}: {a['score']} cov {runs[key]['coverage']['error_oct']:.3f} "
                    f"(search {x['score']} / {x['coverage_error_oct']:.3f}) {res['elapsed_s']}s")
            except Exception as exc:  # noqa: BLE001
                runs[key] = {"backend": backend, "error": str(exc)}
                log(f"[{build}] crosscheck {x['id']} {key} ERROR {exc}")
            dump(path, out)
    out["provenance"] = provenance()
    dump(path, out)


def stage_frontpair(build: str) -> None:
    """Front-style A/B: every selected candidate re-solved at the Full tier with the other front (flange <-> rolled
    lip, S.flip_front), the rest of the horn unchanged. Shows how much the front itself moves the free-standing BEM."""
    if not hasattr(S, "flip_front"):
        return
    sel = load(rpath(build, "selection.json"))["selected"]
    designs = all_designs(build)
    path = rpath(build, "frontpair.json")
    out = load(path, {"build": build, "runs": {}})
    for x in sel:
        if x["id"] in out["runs"] and "error" not in out["runs"][x["id"]]:
            continue
        d = designs[x["id"]]
        alt = S.flip_front(d)
        alt["name"] = f"{d['name']}-alt"
        reasons, chk = validity(build, alt)
        try:
            a = solve(alt, "full")["analysis"]
            out["runs"][x["id"]] = {"front": d["faceplate"]["style"], "alt_front": alt["faceplate"]["style"],
                                    "alt_design": alt, "alt_rejected": reasons, "score": x["score"],
                                    "coverage_error_oct": x["coverage_error_oct"], "alt": {**summarize(a),
                                    "coverage": coverage(a)}, "alt_plate_mm": chk.get("plate_size_mm")}
            log(f"[{build}] frontpair {x['id']} {d['faceplate']['style']} {x['score']:.1f}/{x['coverage_error_oct']:.3f}"
                f" -> {alt['faceplate']['style']} {a['score']:.1f}/{coverage(a)['error_oct']:.3f}")
        except Exception as exc:  # noqa: BLE001
            out["runs"][x["id"]] = {"error": str(exc)}
        dump(path, out)
    out["provenance"] = provenance()
    dump(path, out)


def stage_refine(build: str) -> None:
    """Mesh refinement of the strongest two candidates, plus the strongest two organic ones if not among them."""
    allsel = load(rpath(build, "selection.json"))["selected"]
    sel = allsel[:2] + [x for x in allsel[2:] if x["family"] in ORGANIC_FAMILIES][:max(0, 2 - sum(
        x["family"] in ORGANIC_FAMILIES for x in allsel[:2]))]
    designs = all_designs(build)
    script = WAVEOPT / "scripts" / "dev" / "bem_convergence.py"
    out = load(rpath(build, "refinement.json"), {"build": build, "runs": {}})
    for x in sel:
        if x["id"] in out["runs"] and out["runs"][x["id"]].get("complete"):
            continue
        d = designs[x["id"]]
        tier, scales = "full", [1.0, 0.8, 0.64]
        tri = mesh_info(d, tier)["triangles"]
        if tri * 2.45 > 9000:
            scales = [1.0, 0.9, 0.8] if tri * 1.6 <= 9000 else scales
            tier = "full" if tri * 1.6 <= 9000 else "quick"
        dpath = HERE / ".cache" / f"refine-{x['id']}.json"
        dpath.write_text(json.dumps(d))
        cmd = [sys.executable, str(script), "--design", str(dpath), "--tier", tier, "--scales", *map(str, scales),
               "--frequencies", "2000", "4000", "8000", "16000", "20000", "--max-unknowns", "9000"]
        log(f"[{build}] refine {x['id']} tier {tier} scales {scales} ({tri} tris at 1.0)")
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True)
        lines = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
        out["runs"][x["id"]] = {"tier": tier, "scales": scales, "frequencies_hz": [2000, 4000, 8000, 16000, 20000],
                                "tolerances": {"pressure_l2": 0.02, "impedance": 0.02, "beamwidth_deg": 2.0},
                                "lines": lines, "returncode": p.returncode, "stderr": p.stderr[-800:],
                                "elapsed_s": round(time.time() - t0), "complete": p.returncode == 0}
        dump(rpath(build, "refinement.json"), out)
        log(f"[{build}] refine {x['id']} rc {p.returncode} in {time.time() - t0:.0f}s")
    out["provenance"] = provenance()
    dump(rpath(build, "refinement.json"), out)


# ---------------------------------------------------------------- export

def write_stl(solid, path: Path, name: str) -> None:
    mesh = solid.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    tri = v[np.asarray(mesh.tri_verts)]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    n /= np.where(ln > 0, ln, 1)[:, None]
    rec = np.zeros(len(tri), dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"], rec["v"] = n, tri
    path.write_bytes(name.encode()[:80].ljust(80, b" ") + struct.pack("<I", len(rec)) + rec.tobytes())


def read_stl(path: Path):
    from manifold3d import Manifold, Mesh
    data = path.read_bytes()
    count = struct.unpack_from("<I", data, 80)[0]
    rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84,
                        count=count)
    verts, inv = np.unique(rec["v"].reshape(-1, 3), axis=0, return_inverse=True)
    m = Mesh(np.ascontiguousarray(verts, dtype=np.float32), np.ascontiguousarray(inv.reshape(-1, 3), dtype=np.uint32))
    return Manifold(m)


def export_candidate(build: str, rank: int, sid: str, d: dict, folder: Path) -> dict:
    """Positive casting (no holes), split on the horizontal plane through the throat (y = 0)."""
    from manifold3d import Manifold

    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / ".raw.stl"
    p = subprocess.run([os.environ["WAVEOPT_HORN_CLI"], "wg", "print", "-", "--tier", "preview", "--stl", str(raw),
                        "--no-mesh"], input=json.dumps(d), capture_output=True, text=True, check=True)
    report = json.loads(p.stdout)
    # WaveOpt frame: throat z = 0, mouth z = depth, +Y up. Shift so the rear face sits on z = 0.
    full = read_stl(raw).translate([0.0, 0.0, d["depth"] - report["report"]["size_mm"][2]])
    raw.unlink()
    lo, hi = np.array(full.bounding_box()[:3]), np.array(full.bounding_box()[3:])
    full = full.translate([0.0, 0.0, -lo[2]])
    upper = full.trim_by_plane([0.0, 1.0, 0.0], 0.0)
    lower = full.trim_by_plane([0.0, -1.0, 0.0], 0.0)
    vol = full.volume()

    def sym_diff(a, b):
        return (a - b).volume() + (b - a).volume()

    def bbox(m):
        b = m.bounding_box()
        return [round(b[3] - b[0], 2), round(b[4] - b[1], 2), round(b[5] - b[2], 2)]

    rot_lower = lower.rotate([0.0, 0.0, 180.0])
    seam_u = upper.trim_by_plane([0.0, -1.0, 0.0], -1e-3)  # sliver just above the seam
    seam_l = lower.trim_by_plane([0.0, 1.0, 0.0], -1e-3)
    size = bbox(full)
    checks = {
        "size_mm": size,
        "watertight": {k: m.status().name == "NoError" and not m.is_empty() for k, m in
                       (("full", full), ("upper", upper), ("lower", lower))},
        "genus": {"full": full.genus(), "upper": upper.genus(), "lower": lower.genus()},
        "components": {"full": len(full.decompose()), "upper": len(upper.decompose()), "lower": len(lower.decompose())},
        "volume_cm3": {"full": round(vol / 1000, 2), "upper": round(upper.volume() / 1000, 2),
                       "lower": round(lower.volume() / 1000, 2)},
        "reassembly_rel": sym_diff(upper + lower, full) / vol,
        "volume_balance_rel": abs(upper.volume() + lower.volume() - vol) / vol,
        "seam_area_mm2": {"upper": round(seam_u.volume() / 1e-3, 1), "lower": round(seam_l.volume() / 1e-3, 1)},
        "c2_halves_mismatch_rel": sym_diff(rot_lower, upper) / upper.volume(),
        "half_size_mm": {"upper": bbox(upper), "lower": bbox(lower)},
        "est_concrete_kg": round(vol / 1e6 * 2.3, 2),
        "stl_tier": "preview (2.5-10 mm targets); regenerate masters at the WaveOpt `print` tier from design.json",
    }
    checks["seam_match_rel"] = abs(checks["seam_area_mm2"]["upper"] - checks["seam_area_mm2"]["lower"]) / max(
        1.0, checks["seam_area_mm2"]["upper"])
    tp = d["faceplate"]["thickness"]
    body = full.trim_by_plane([0.0, 0.0, -1.0], -(size[2] - tp - 0.01))
    checks["rear_body_mm"] = bbox(body)[:2]
    checks["flange_thickness_mm"] = tp
    spec = S.casting_checks(build, d, size, checks["rear_body_mm"])
    spec_ok = spec.pop("ok")
    checks.update(spec)
    checks["ok"] = bool(spec_ok and all(checks["watertight"].values())
                        and checks["components"] == {"full": 1, "upper": 1, "lower": 1}
                        and checks["reassembly_rel"] < 1e-4 and checks["seam_match_rel"] < 1e-3
                        and checks["c2_halves_mismatch_rel"] < 0.01)
    tag = f"{build} #{rank} {sid}"
    write_stl(full, folder / "full.stl", f"{tag} full casting mm")
    write_stl(upper, folder / "upper.stl", f"{tag} upper half mm")
    write_stl(lower, folder / "lower.stl", f"{tag} lower half mm")
    design = copy.deepcopy(d)
    design["name"] = f"{S.ID.upper()} {build} #{rank} {FAMILIES[d['name'].split('-')[1]]['name']} ({sid})"
    (folder / "design.json").write_text(json.dumps(design, indent=1))
    (folder / "checks.json").write_text(json.dumps(checks, indent=1))
    return checks


def stage_export(build: str) -> None:
    import shutil

    sel = load(rpath(build, "selection.json"))["selected"]
    for old in CANDIDATES.glob(f"{build}-*"):  # selections change between runs; keep only the current set
        shutil.rmtree(old)
    designs = all_designs(build)
    for x in sel:
        folder = CANDIDATES / f"{build}-{x['rank']}-{x['family'].lower()}"
        c = export_candidate(build, x["rank"], x["id"], designs[x["id"]], folder)
        log(f"[{build}] export {folder.name}: ok={c['ok']} size {c['size_mm']} reassembly {c['reassembly_rel']:.2e} "
            f"c2 {c['c2_halves_mismatch_rel']:.2e} comps {c['components']}")


# ---------------------------------------------------------------- findings (hosted explorer data)

def _r(x, nd: int = 3):
    """Round floats recursively so the published JSON stays small."""
    if isinstance(x, float):
        return round(x, nd) if math.isfinite(x) else None
    if isinstance(x, list):
        return [_r(v, nd) for v in x]
    if isinstance(x, dict):
        return {k: _r(v, nd) for k, v in x.items()}
    return x


def _curves(a: dict, polars: bool = False) -> dict:
    keys = ["score", "verdict", "subscores", "median_beamwidth", "pattern_control_hz", "lobing_db", "freqs",
            "beamwidth_h", "beamwidth_v", "coverage", "notes_good", "notes_bad"]
    if polars:
        keys += ["angles", "norm_h", "norm_v"]
    return {k: a[k] for k in keys if k in a}


def _frontpair(r: dict | None) -> dict | None:
    if not r or "error" in r:
        return None
    return {k: r[k] for k in ("front", "alt_front", "score", "coverage_error_oct", "alt_rejected", "alt_plate_mm")} | {
        "alt": _curves(r["alt"]), "alt_design": r["alt_design"]}


def _compact(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False))


def stage_findings(run_id: str, title: str | None = None, notes: list[str] | None = None) -> None:
    """Publish a run for the hosted explorer: <FINDINGS>/<run_id>/run.json plus one points file per build, and the
    run list in <FINDINGS>/index.json. Every solved design is included so any point opens in the studio."""
    out = FINDINGS / run_id
    out.mkdir(parents=True, exist_ok=True)
    run = {"id": run_id, "title": title or f"Waveguide search · {run_id}", "generated": time.strftime("%Y-%m-%d"),
           "targets": {"h_deg": TARGET_H, "v_deg": TARGET_V, "band_hz": list(BAND)}, "bounds": getattr(S, "BOUNDS", None),
           "families": {k: {"name": v["name"], "blurb": v["blurb"]} for k, v in FAMILIES.items()}, "builds": {},
           "notes": notes or [], "spec": S.ID, "search": search_meta()}
    for build in BUILDS:
        if not rpath(build, "selection.json").exists():
            continue
        screen = load(rpath(build, "screen.json"))
        fin = {f["id"]: f for f in load(rpath(build, "finalists.json"))["finalists"] if "error" not in f}
        sel = load(rpath(build, "selection.json"))
        ref = load(rpath(build, "refinement.json"), {"runs": {}})
        xc = load(rpath(build, "crosscheck.json"), {"runs": {}})
        fpair = load(rpath(build, "frontpair.json"), {"runs": {}})
        lsearch = load(rpath(build, "localsearch.json"), {"families": {}})["families"]
        sdata = load(rpath(build, "samples.json"))
        designs = all_designs(build)
        run.setdefault("provenance", screen.get("provenance"))
        cands = []
        for x in sel["selected"]:
            f = fin[x["id"]]
            folder = CANDIDATES / f"{build}-{x['rank']}-{x['family'].lower()}"
            checks = load(folder / "checks.json", {})
            cands.append({**x, "design": designs[x["id"]], "why": f["why"], "quick": f["quick"],
                          "full": _curves(f["full"], polars=True), "mesh": f["mesh"], "checks": checks,
                          "refinement": ref["runs"].get(x["id"]),
                          "frontpair": _frontpair(fpair["runs"].get(x["id"])),
                          "crosscheck": {k: _curves(v) | {"backend": v.get("backend"), "axis_offset_y": v.get("axis_offset_y"),
                                                         "mesh_scale": v.get("mesh_scale", 1.0)}
                                         for k, v in xc["runs"].get(x["id"], {}).items() if "error" not in v}})
        finalists = [{"id": f["id"], "family": f["family"], "why": f["why"], "pareto": s.get("pareto"),
                      "utility": s.get("utility"), "quick": f["quick"], "full": _curves(f["full"])}
                     for f in fin.values() for s in [next((y for y in sel["finalists"] if y["id"] == f["id"]), {})]]
        origin = {}
        for fam, runs in lsearch.items():
            for r in runs:
                for e in r["evals"]:
                    origin[e["id"]] = f"local-{r['kind']}"
        points = []
        for pid, r in screen["results"].items():
            if "error" in r or pid not in designs:
                continue
            cov = r["coverage"]
            points.append({"id": pid, "family": r["family"], "origin": origin.get(pid, "sample"), "score": r["score"],
                           "cov": cov["error_oct"], "bw": r["median_beamwidth"],
                           "geo": [cov["h"]["geo_mean_deg"], cov["v"]["geo_mean_deg"]], "freqs": r["freqs"],
                           "beamwidth_h": r["beamwidth_h"], "beamwidth_v": r["beamwidth_v"],
                           "subscores": r["subscores"], "design": designs[pid]})
        _compact(out / f"{build}-points.json", _r(points))
        fronts = {}
        for p in points:
            fronts.setdefault(p["design"]["faceplate"].get("style", "flange"), []).append(p)
        front_stats = {k: {"n": len(v), "median_score": float(np.median([p["score"] for p in v])),
                           "median_cov": float(np.median([p["cov"] for p in v])),
                           "best_score": max(p["score"] for p in v), "best_cov": min(p["cov"] for p in v)}
                       for k, v in fronts.items()}
        run["builds"][build] = _r({
            "title": BUILDS[build]["title"], "assumptions": BUILDS[build]["assumptions"],
            "depth_cap": BUILDS[build].get("depth_cap"), "rule": sel["rule"], "candidates": cands,
            "finalists": finalists, "points": f"{build}-points.json", "n_points": len(points),
            "localsearch": {fam: [{k: r[k] for k in ("start", "kind", "best", "start_objective", "best_objective",
                                                     "solves", "rejected")} for r in runs]
                            for fam, runs in lsearch.items()},
            "sampling": {fam: {"drawn": sdata["families"][fam]["n_drawn"], "valid": sdata["families"][fam]["n_valid"],
                               "rejections": sdata["families"][fam]["rejections_by_reason"]} for fam in fams(build)},
            "mesh_repairs": len([x for x in load(UNFOLDED, []) if str(x.get("name", "")).startswith(build)]),
            "front_stats": front_stats,
        })
    refp = RESULTS / "reference-cross-ribs.json"
    if refp.exists():
        r = load(refp)
        run["reference"] = _r({"note": r["note"], "design": r["design_matching"],
                               "runs": {k: _curves(v) | {"mesh": v.get("mesh")} for k, v in r["runs"].items()}})
    _compact(out / "run.json", run)
    publish_index(run)
    import library

    library.build_library(run_id)
    counts = ", ".join(f"{b}: {v['n_points']} points" for b, v in run["builds"].items())
    log(f"wrote findings/{run_id} ({counts})")


def search_meta() -> dict:
    """What the search was asked and allowed to do: the spec's constraints and limitations plus the knob ranges,
    budget and targets it actually ran with. Published as run.json `search`."""
    m = copy.deepcopy(S.SEARCH)
    m["spec"] = S.ID
    m.setdefault("dates", [time.strftime("%Y-%m-%d")])
    m["targets"] = {"h_deg": TARGET_H, "v_deg": TARGET_V, "band_hz": list(BAND)}
    m["builds"] = {b: {"title": BUILDS[b]["title"], "families": fams(b),
                       "common_knobs": [list(k) for k in COMMON_KNOBS + BUILDS[b]["knobs"]],
                       "family_knobs": {f: [list(k) for k in FAMILIES[f]["knobs"]] for f in fams(b)}}
                   for b in BUILDS}
    m.setdefault("budget", {})
    m["budget"].update({"samples_per_family": N_VALID, "local_solves_per_run": LOCAL_BUDGET, "candidates": N_SELECT,
                        "max_per_family": MAX_PER_FAMILY, "screen_tier": "quick", "rescore_tier": "full",
                        "tiers": {k: {"freqs": len(TIERS[k]["freqs"]), "to_hz": round(max(TIERS[k]["freqs"]))}
                                  for k in ("quick", "full")}})
    if getattr(S, "FINE_SCALE", None):
        m["budget"]["fine_mesh_scale"] = S.FINE_SCALE
    return m


def index_entry(run: dict) -> dict:
    m, prov = run.get("search") or {}, run.get("provenance") or {}
    return {"id": run["id"], "title": run["title"], "generated": run["generated"], "builds": list(run["builds"]),
            "waveopt_commit": prov.get("waveopt_commit"), "backend": prov.get("backend"), "spec": m.get("spec"),
            "question": m.get("question"), "dates": m.get("dates"), "tags": m.get("tags"),
            "n_designs": sum(b.get("n_points", 0) for b in run["builds"].values()),
            "builds_detail": {k: {"title": b["title"], "n_points": b.get("n_points"),
                                  "best": (b.get("candidates") or [{}])[0].get("id")} for k, b in run["builds"].items()},
            "notes": run.get("notes") or [], "constraints": m.get("constraints") or [],
            "limitations": m.get("limitations") or [], "targets": m.get("targets") or run.get("targets"),
            "budget": m.get("budget") or {}}


def publish_index(run: dict) -> None:
    idx_path = FINDINGS / "index.json"
    idx = load(idx_path, {"runs": []})
    idx["runs"] = [e for e in idx["runs"] if e["id"] != run["id"]] + [index_entry(run)]
    idx["runs"].sort(key=lambda e: ((e.get("dates") or [e["generated"]])[-1], e["generated"]))
    dump(idx_path, idx)


def stage_meta(run_id: str) -> None:
    """(Re)publish the search metadata of an existing findings run from its spec, without its raw results (wgs2's
    live in gooey-audio/speakers#31), then rebuild its library rows and thumbnails."""
    import library

    path = FINDINGS / run_id / "run.json"
    run = load(path)
    run["spec"], run["search"] = S.ID, search_meta()
    _compact(path, run)
    publish_index(run)
    library.build_library(run_id)
    log(f"republished search metadata and library for {run_id}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["sample", "screen", "localsearch", "rescore", "select", "reference",
                                      "crosscheck", "frontpair", "refine", "export", "findings", "meta", "all"])
    ap.add_argument("--spec", default=SPEC_NAME, help="search problem: scripts/search/specs/<spec>.py (wgs2, wgs3)")
    ap.add_argument("--run-id", default=os.environ.get("WGS_RUN_ID", S.ID), help="findings/meta: run folder name")
    ap.add_argument("--title", default=S.TITLE, help="findings: run title")
    ap.add_argument("--note", action="append", default=[], help="findings: note shown above the run (repeatable)")
    ap.add_argument("--build", nargs="+", default=list(BUILDS), choices=list(BUILDS))
    ap.add_argument("--family", nargs="+", choices=list(FAMILIES))
    a = ap.parse_args()
    if a.stage not in ("findings", "meta"):
        check_pin()
    stages = ["sample", "screen", "localsearch", "rescore", "select", "export"] if a.stage == "all" else [a.stage]
    for st in stages:
        if st == "reference":
            stage_reference()
        elif st == "findings":
            stage_findings(a.run_id, a.title, a.note)
        elif st == "meta":
            stage_meta(a.run_id)
        else:
            for b in a.build:
                if st == "screen":
                    stage_screen(b, a.family)
                else:
                    {"sample": stage_sample, "localsearch": stage_localsearch, "rescore": stage_rescore,
                     "select": stage_select, "refine": stage_refine, "crosscheck": stage_crosscheck,
                     "frontpair": stage_frontpair, "export": stage_export}[st](b)
    if a.stage == "all":
        if getattr(S, "REFERENCE", False):
            stage_reference()
        for b in a.build:
            stage_crosscheck(b)
            stage_frontpair(b)
        if _CLOUD is not None:
            _CLOUD.stop()  # GPU work is done; the rest is local
        for b in a.build:
            stage_refine(b)
        stage_findings(a.run_id, a.title, a.note)


if __name__ == "__main__":
    main()
