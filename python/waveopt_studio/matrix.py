"""Reference matrix: simulate every reference horn and compare runs.

    python -m waveopt_studio matrix                      # run, compare with the latest run
    python -m waveopt_studio matrix --baseline <label>   # compare with a given run
    python -m waveopt_studio matrix --list               # stored runs
    python -m waveopt_studio matrix --report <label>     # re-render a stored run

Used to check solver changes: every run rebuilds horn-bem (rust backend),
bypasses the job cache, records the solver binary and git commit, and is stored as JSON + Markdown in
runs/matrix/ and (with a blob token) in the private store under
waveopt/matrix/, so runs from other machines can serve as baselines. The
report flags horns whose mesh changed, so geometry changes are not
mistaken for solver changes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from . import blob, references
from .config import ROOT, RUNS_DIR, horn_bem
from .jobs import TIERS, JobManager

log = logging.getLogger(__name__)

MATRIX_DIR = RUNS_DIR / "matrix"
BLOB_MATRIX = "waveopt/matrix/"
BW_AT = (1000.0, 2000.0, 4000.0, 8000.0, 16000.0)


# ------------------------------------------------------------------ running
def _git() -> dict:
    def run(*args):
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    return {"commit": run("rev-parse", "--short", "HEAD"), "branch": run("rev-parse", "--abbrev-ref", "HEAD"), "dirty": bool(run("status", "--porcelain", "--untracked-files=no"))}


def _file_info(path: str | None) -> dict | None:
    if not path or not Path(path).exists():
        return None
    p = Path(path)
    return {"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16], "mtime": dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}


def _build_rust(progress) -> None:
    """Rebuild horn-bem so the run uses the current solver source."""
    import shutil

    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    if not Path(cargo).exists():
        progress("cargo not found; using the existing horn-bem binary")
        return
    progress("building horn-bem (cargo build --release -p horn-bem) …")
    r = subprocess.run([cargo, "build", "--release", "-p", "horn-bem"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"horn-bem build failed:\n{r.stderr[-2000:]}")


def _backend(name: str):
    if name == "rust":
        from .rust_bem import RustBem

        return RustBem(), _file_info(horn_bem())
    if name == "beat-cpu":
        from .solvers import LocalBeat

        try:
            from importlib.metadata import version

            info = {"beat_engine": version("beat-engine")}
        except Exception:  # pragma: no cover - optional
            info = None
        return LocalBeat(), info
    raise ValueError(f"unknown backend {name}")


def _summary(ref: dict, a: dict, solve_s, triangles) -> dict:
    f = np.asarray(a["freqs"])
    di = np.asarray(a["spin"]["spdi"])
    band = (f >= 2000) & (f <= 10000)
    return {
        "name": ref["name"],
        "mount": (ref.get("mount") or {}).get("mode", "free"),
        "throat_mm": round(2 * float(ref["throat_radius"]), 1),
        "size_mm": ref.get("size_mm"),
        "body_sha256": ref.get("sha256", "")[:16],
        "triangles": triangles,
        "solve_s": None if solve_s is None else round(float(solve_s), 1),
        "score": a["score"],
        "verdict": a["verdict"],
        "subscores": {k: round(v, 3) for k, v in a["subscores"].items()},
        "freqs": [round(x, 1) for x in a["freqs"]],
        "beamwidth_h": [round(x, 1) for x in a["beamwidth_h"]],
        "beamwidth_v": [round(x, 1) for x in a["beamwidth_v"]],
        "spdi": [round(x, 2) for x in a["spin"]["spdi"]],
        "di_2_10k_db": round(float(di[band].mean()), 2) if band.any() else None,
        "median_bw": [round(x, 1) for x in a["median_beamwidth"]],
        "pattern_control_hz": [round(x) for x in a["pattern_control_hz"]],
        "lobing_db": round(a["lobing_db"], 2),
        "onaxis_dip_db": round(a["onaxis_dip_db"], 2),
    }


def run(
    tier: str = "quick",
    backend: str = "rust",
    ids: list[str] | None = None,
    label: str | None = None,
    remesh: bool = False,
    use_cache: bool = False,
    build: bool = True,
    progress=print,
) -> dict:
    """Simulate the catalog (or `ids`) and return the run record."""
    if tier not in TIERS:
        raise ValueError(f"unknown tier {tier}")
    cat = references.catalog(refresh=True)
    if not cat:
        raise SystemExit("reference catalog is empty: set WAVEOPT_BLOB_TOKEN (or a local references/manifest.json)")
    ids = ids or list(cat)
    missing = [i for i in ids if i not in cat]
    if missing:
        raise SystemExit(f"unknown reference ids: {', '.join(missing)}")
    if backend == "rust" and build:
        _build_rust(progress)
    be, solver = _backend(backend)
    git = _git()
    created = dt.datetime.now().astimezone()
    label = label or f"{created:%Y%m%d-%H%M}-{git['commit'] or 'nogit'}{'-dirty' if git['dirty'] else ''}-{backend}-{tier}"
    if remesh:
        for rid in ids:
            for p in references.CACHE_DIR.glob(f"{rid}-{TIERS[tier]['mesh']}-*.json"):
                p.unlink()
    record = {
        "format": 1,
        "label": label,
        "created": created.isoformat(timespec="seconds"),
        "git": git,
        "tier": tier,
        "backend": backend,
        "backend_label": be.label,
        "solver": solver,
        "results": {},
        "failed": {},
    }
    # A fresh job cache unless asked otherwise: results must come from this solver build.
    with tempfile.TemporaryDirectory() as tmp:
        mgr = JobManager({backend: be}, cache_dir=None if use_cache else Path(tmp))
        t_all = time.time()
        for i, rid in enumerate(ids, 1):
            ref = cat[rid]
            progress(f"[{i}/{len(ids)}] {ref['name']} …")
            t0 = time.time()
            job = mgr.submit({"reference": rid, "name": ref["name"]}, tier, backend, supersede=False)
            while job.state not in ("done", "error", "cancelled"):
                time.sleep(0.5)
            if job.state != "done":
                progress(f"    failed: {job.error}")
                record["failed"][rid] = job.error or job.state
                continue
            ev = {e["type"]: e for e in job.events}
            solve_s = ev.get("analysis", {}).get("solve_s") if job.cached else time.time() - t0
            tris = (ev.get("mesh", {}).get("summary") or {}).get("triangles")
            r = record["results"][rid] = _summary(ref, job.analysis, solve_s, tris)
            progress(f"    score {r['score']} ({r['verdict']}), {tris} tris, {r['solve_s']} s")
        record["wall_s"] = round(time.time() - t_all, 1)
    getattr(be, "terminate", lambda: None)()
    return record


# ------------------------------------------------------------------ storage
def save(record: dict, upload: bool = True, baseline: dict | None = None) -> Path:
    MATRIX_DIR.mkdir(parents=True, exist_ok=True)
    path = MATRIX_DIR / f"{record['label']}.json"
    path.write_text(json.dumps(record))
    md = report(record, baseline)
    path.with_suffix(".md").write_text(md)
    try:
        from .gallery import build

        build(record, path.with_suffix(".html"), progress=lambda *_: None)
    except Exception as exc:  # the gallery is a convenience; never lose the run
        log.warning("gallery failed: %s", exc)
    if upload and blob.token():
        try:
            blob.put(f"{BLOB_MATRIX}{record['label']}.json", json.dumps(record).encode(), "application/json")
            blob.put(f"{BLOB_MATRIX}{record['label']}.md", md.encode(), "text/markdown")
        except blob.BlobError as exc:
            log.warning("matrix upload failed: %s", exc)
    return path


def list_runs() -> list[dict]:
    """Stored runs, local and in the blob store, oldest first."""
    runs: dict[str, dict] = {}
    for p in MATRIX_DIR.glob("*.json"):
        try:
            r = json.loads(p.read_text())
            runs[r["label"]] = {k: r.get(k) for k in ("label", "created", "tier", "backend", "git")} | {"where": "local"}
        except (OSError, ValueError, KeyError):
            continue
    if blob.token():
        try:
            for b in blob.list_blobs(BLOB_MATRIX):
                if b["pathname"].endswith(".json"):
                    lab = b["pathname"][len(BLOB_MATRIX) : -5]
                    runs.setdefault(lab, {"label": lab, "created": b.get("uploadedAt"), "where": "blob"})
        except blob.BlobError as exc:
            log.warning("could not list blob runs: %s", exc)
    return sorted(runs.values(), key=lambda r: r.get("created") or "")


def load(label: str) -> dict:
    p = MATRIX_DIR / f"{label}.json"
    if p.exists():
        return json.loads(p.read_text())
    data = json.loads(blob.get(f"{BLOB_MATRIX}{label}.json"))
    MATRIX_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data))
    return data


def resolve_baseline(spec: str | None, record: dict | None = None) -> dict | None:
    """`none`, a label, or `latest` (newest stored run of the same tier)."""
    if not spec or spec == "none":
        return None
    if spec != "latest":
        return load(spec)
    current = record["label"] if record else None
    for r in reversed(list_runs()):
        if r["label"] == current:
            continue
        cand = load(r["label"])
        if record is None or cand.get("tier") == record.get("tier"):
            return cand
    return None


# ------------------------------------------------------------------ report
def _interp(f, y, at):
    return float(np.interp(np.log(at), np.log(f), y))


def _fmt_delta(x, base, nd=1, pct=False):
    if base is None or x is None:
        return ""
    d = (x - base) / base * 100 if pct else x - base
    if abs(d) < 0.5 * 10**-nd:
        return " (=)"
    return f" ({d:+.{0 if pct else nd}f}{'%' if pct else ''})"


def report(record: dict, baseline: dict | None = None) -> str:
    res, base = record["results"], (baseline or {}).get("results", {})
    solver = record.get("solver") or {}
    lines = [
        f"# Reference matrix: {record['label']}",
        "",
        f"- {record['created']} · git `{record['git'].get('commit')}`{' (dirty)' if record['git'].get('dirty') else ''} on `{record['git'].get('branch')}`",
        f"- Backend **{record['backend_label']}**, tier **{record['tier']}** ({TIERS[record['tier']]['label']})"
        + (f", solver `{solver.get('sha256')}` built {solver.get('mtime')}" if solver.get("sha256") else ""),
        f"- {len(res)} horns, {len(record['failed'])} failed, wall time {record.get('wall_s', 0) / 60:.1f} min",
    ]
    if baseline:
        bs = baseline.get("solver") or {}
        lines.append(f"- Baseline **{baseline['label']}** (git `{baseline['git'].get('commit')}`, {baseline['backend_label']}{', solver `' + bs['sha256'] + '`' if bs.get('sha256') else ''})")
    lines.append("")

    if baseline:
        common = [k for k in res if k in base]
        same_mesh = [k for k in common if res[k]["body_sha256"] == base[k]["body_sha256"] and res[k]["triangles"] == base[k]["triangles"]]
        if common:
            ds = {k: res[k]["score"] - base[k]["score"] for k in common}
            worst = max(ds, key=lambda k: abs(ds[k]))
            bw_dev, di_dev = [], []
            for k in common:
                a, b = res[k], base[k]
                if a["freqs"] == b["freqs"]:
                    for key in ("beamwidth_h", "beamwidth_v"):
                        d = np.abs(np.minimum(a[key], 360) - np.minimum(b[key], 360))
                        j = int(np.argmax(d))
                        bw_dev.append((float(d[j]), k, a["freqs"][j], key[-1].upper()))
                    di_dev.append((float(np.max(np.abs(np.subtract(a["spdi"], b["spdi"])))), k))
            t_a = sum(res[k]["solve_s"] or 0 for k in same_mesh)
            t_b = sum(base[k]["solve_s"] or 0 for k in same_mesh)
            lines += ["## Change vs baseline", "", "| | |", "|---|---|"]
            lines.append(f"| Score Δ (mean abs / max) | {np.mean(np.abs(list(ds.values()))):.2f} / {ds[worst]:+.1f} ({res[worst]['name']}) |")
            if bw_dev:
                m = max(bw_dev)
                lines.append(f"| Max beamwidth Δ | {m[0]:.1f}° ({res[m[1]]['name']}, {m[3]} at {m[2]:.0f} Hz) |")
                d = max(di_dev)
                lines.append(f"| Max sound-power DI Δ | {d[0]:.2f} dB ({res[d[1]]['name']}) |")
            if t_a and t_b:
                lines.append(f"| Solve time (same meshes) | {t_a / 60:.1f} min vs {t_b / 60:.1f} min ({t_b / t_a:.2f}× speed) |")
            changed = sorted(set(common) - set(same_mesh))
            if changed:
                lines.append(f"| Mesh changed (Δ not solver-only) | {', '.join(res[k]['name'] for k in changed)} |")
            only = sorted(set(res) ^ set(base))
            if only:
                lines.append(f"| Not in both runs | {', '.join(only)} |")
            lines.append("")

    lines += [
        "## Results",
        "",
        "Beamwidth is −6 dB, horizontal/vertical, in degrees. DI is the sound-power DI averaged over 2–10 kHz. Values in brackets are changes vs the baseline.",
        "",
        "| Horn | Mount | Throat | Score | Verdict | BW 1k | 2k | 4k | 8k | 16k | DI dB | Lobing dB | Tris | Solve s |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for k, r in sorted(res.items(), key=lambda kv: -kv[1]["score"]):
        b = base.get(k)
        f = r["freqs"]
        bws = []
        for at in BW_AT:
            h, v = _interp(f, r["beamwidth_h"], at), _interp(f, r["beamwidth_v"], at)
            cell = f"{h:.0f}/{v:.0f}"
            if b:
                bh, bv = _interp(b["freqs"], b["beamwidth_h"], at), _interp(b["freqs"], b["beamwidth_v"], at)
                if abs(h - bh) >= 1 or abs(v - bv) >= 1:
                    cell += f" ({h - bh:+.0f}/{v - bv:+.0f})"
            bws.append(cell)
        mesh_flag = " ⚠" if b and (b["body_sha256"] != r["body_sha256"] or b["triangles"] != r["triangles"]) else ""
        lines.append(
            "| "
            + " | ".join(
                [
                    r["name"],
                    r["mount"],
                    f"{r['throat_mm']:.0f}",
                    f"{r['score']:.1f}{_fmt_delta(r['score'], b and b['score'])}",
                    r["verdict"],
                    *bws,
                    f"{r['di_2_10k_db']:.1f}{_fmt_delta(r['di_2_10k_db'], b and b['di_2_10k_db'])}" if r["di_2_10k_db"] is not None else "",
                    f"{r['lobing_db']:.2f}",
                    f"{r['triangles']}{mesh_flag}",
                    f"{r['solve_s']}{_fmt_delta(r['solve_s'], b and b['solve_s'], pct=True)}" if r["solve_s"] is not None else "",
                ]
            )
            + " |"
        )
    if record["failed"]:
        lines += ["", "## Failed", ""] + [f"- `{k}`: {v}" for k, v in record["failed"].items()]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ CLI
def cli(args) -> None:
    if args.list:
        for r in list_runs():
            g = r.get("git") or {}
            print(f"{r['label']:55s} {r.get('created') or '':26s} {r.get('backend') or '':9s} {r.get('tier') or '':6s} {g.get('commit') or '':8s} {r['where']}")
        return
    if args.gallery:
        from .gallery import build

        out = build(load(args.gallery), MATRIX_DIR / f"{args.gallery}.html")
        print(f"wrote {out}")
        return
    if args.report:
        record = load(args.report)
        baseline = resolve_baseline(args.baseline, record)
        print(report(record, baseline))
        return
    record = run(args.tier, args.backend, args.only, args.label, args.remesh, args.cached, build=not args.no_build)
    baseline = resolve_baseline(args.baseline, record)
    path = save(record, upload=not args.no_upload, baseline=baseline)
    print()
    print(path.with_suffix(".md").read_text())
    print(f"saved {path}, {path.with_suffix('.md')} and {path.with_suffix('.html')}" + ("" if args.no_upload or not blob.token() else f" (and {BLOB_MATRIX}{record['label']}.*)"))


def add_parser(sub) -> None:
    s = sub.add_parser("matrix", help="simulate every reference horn and compare with a previous run")
    s.add_argument("--tier", default="quick", choices=list(TIERS))
    s.add_argument("--backend", default="rust", choices=["rust", "beat-cpu"])
    s.add_argument("--only", nargs="*", help="reference ids (default: the whole catalog)")
    s.add_argument("--label", help="run name (default: date-commit-backend-tier)")
    s.add_argument("--baseline", default="latest", help="label, 'latest' (newest run of the same tier) or 'none'")
    s.add_argument("--remesh", action="store_true", help="rebuild the reference meshes too (when the mesher changed)")
    s.add_argument("--no-build", action="store_true", help="don't rebuild horn-bem first (rust backend)")
    s.add_argument("--cached", action="store_true", help="reuse cached job results (NOT for solver changes)")
    s.add_argument("--no-upload", action="store_true", help="keep the run local (default: also store it in the blob store)")
    s.add_argument("--list", action="store_true", help="list stored runs")
    s.add_argument("--gallery", metavar="LABEL", help="write the HTML gallery (3D model + score per horn) of a stored run")
    s.add_argument("--report", metavar="LABEL", help="print the report of a stored run (vs --baseline)")
    s.set_defaults(fn=cli)
