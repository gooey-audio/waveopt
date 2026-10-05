"""Benchmark solver backends on presets: python scripts/dev/bench_solvers.py <backend> [tier ...]"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.jobs import TIERS, JobManager  # noqa: E402


def make_backend(name):
    if name == "beat-cpu":
        from waveopt_studio.solvers import LocalBeat

        return LocalBeat()
    if name == "beat-cloud":
        from waveopt_studio.runpod.session import CloudBackend

        return CloudBackend.from_env()
    if name == "rust":
        from waveopt_studio.rust_bem import RustBem

        return RustBem()
    raise SystemExit(f"unknown backend {name}")


def main():
    name = sys.argv[1]
    tiers = sys.argv[2:] or ["quick", "full"]
    presets = [p for p in geometry.presets() if p["name"].split()[0] in ("Tritonia-like", "Round", "Six-petal", "Vortex")]
    be = make_backend(name)
    be.start()
    t0 = time.time()
    be.wait_ready() if hasattr(be, "wait_ready") else None
    print(f"{name}: ready after {time.time() - t0:.1f} s", flush=True)
    mgr = JobManager({name: be}, cache_dir=Path("/tmp/bench-cache-" + name))
    rows = []
    for tier in tiers:
        for d in presets:
            job = mgr.submit(d, tier, name, supersede=False)
            while job.state not in ("done", "error", "cancelled"):
                time.sleep(0.2)
            mesh = next(e for e in job.events if e["type"] == "mesh")["summary"]
            an = next((e for e in job.events if e["type"] == "analysis"), None)
            row = {
                "backend": name, "tier": tier, "design": d["name"], "triangles": mesh["triangles"], "symmetry": mesh["symmetry"],
                "freqs": len(TIERS[tier]["freqs"]), "solve_s": an and an["solve_s"], "score": job.analysis and job.analysis["score"], "state": job.state,
                "error": job.error,
            }
            rows.append(row)
            print(json.dumps(row), flush=True)
    Path(f"/tmp/bench-{name}.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
