"""horn-bem vs ABEC on Batík's published R-OSSE waveguide (dev tool).

Re-solves the paper's sample waveguide (R = 130 mm, rev7 p.7) and compares it
with the ABEC results digitized by `rosse_digitize.py`
(docs/validation/rosse/abec_r130.csv):

- model A/B: `rosse_model.bem_body`, which mimics the ABEC setup (5 mm wall,
  spherical-cap source). A uses h = min(6 mm, λ/6) per frequency and B scales
  that by 0.75, so the A–B change shows how much is discretization error.
- import: the printable shell STL through the studio import pipeline
  (`imports.save`, mount free, then `references.bem_mesh`, Full tier), the way
  a user would simulate a downloaded model. The studio adds its 50 mm driver
  plug and a flat throat source.

Polars are normalized to 10°, as in the paper, and taken at 2 m from the
frontmost point (the studio convention). The paper does not give ABEC's polar
distance or origin, and at 2 m that changes the off-axis curves by up to
~0.6 dB, so model B is also solved in the far field (50 m), which is the
convention-free comparison and the one `--check` uses. Writes plots and summary.json to docs/validation/rosse/ and caches raw
solves in .context/rosse/.

    WAVEOPT_HORN_BEM=target/release/horn-bem \
    python/.venv/bin/python scripts/dev/rosse_vs_abec.py [--check] [--skip-import] [--fresh]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".context" / "rosse"
OUT = ROOT / "docs" / "validation" / "rosse"
os.environ.setdefault("WAVEOPT_RUNS", str(WORK / "runs"))
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rosse_model as rm  # noqa: E402
from waveopt_studio.beat.request import SolveSpec  # noqa: E402
from waveopt_studio.metrics import RHO_C, spl  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402

C = 343.0
FREQS = [round(1000 * 2 ** (k / 6), 1) for k in range(-14, 27)]  # 1/6 octave, 200 Hz–20 kHz
FREQS = [f for f in FREQS if 199 <= f <= 20200]
STEP = 1.0
BANDS = [(200, 1000), (1000, 5000), (5000, 10000), (10000, 20000)]
# Screening tolerances for --check (see SOURCE.md). Up to 10 kHz.
TOL = {"polar_rms_db": 1.0, "isobar_deg": 5.0, "z": 0.05}


def mesh_h(f: float, scale: float) -> float:
    return round(scale * min(6.0, C / f * 1000.0 / 6.0), 2)


def solve(bem: dict, freqs: list[float], distance: float = 2.0) -> list[dict]:
    out: list[dict] = []
    RustBem(precision="f64").solve(bem, SolveSpec(frequencies_hz=freqs, symmetry=bem["mesh"]["symmetry"], step_deg=STEP, distance_m=distance), out.append)
    return sorted(out, key=lambda r: r["freq"])


def pack(r: dict, area_m2: float, tris: int) -> dict:
    return {"freq": r["freq"], "h": [[c.real, c.imag] for c in r["h"]], "v": [[c.real, c.imag] for c in r["v"]],
            "z": [r["z"].real / (RHO_C * area_m2), r["z"].imag / (RHO_C * area_m2)], "tris": tris}


def run_model(scale: float, cache: Path, fresh: bool, distance: float = 2.0) -> list[dict]:
    if cache.exists() and not fresh:
        return json.loads(cache.read_text())
    groups = defaultdict(list)
    for f in FREQS:
        groups[mesh_h(f, scale)].append(f)
    rows = []
    for h, fs in sorted(groups.items(), reverse=True):
        bem = rm.bem_body(rm.R130, h)
        t = time.time()
        res = solve(bem, fs, distance)
        n = bem["summary"]["triangles"]
        print(f"  scale {scale}, {distance:g} m: h={h} mm, {n} tris, {len(fs)} freqs ({fs[0]:.0f}–{fs[-1]:.0f} Hz) {time.time() - t:.1f}s", flush=True)
        rows += [pack(r, bem["source_area_mm2"] * 1e-6, n) for r in res]
    rows.sort(key=lambda r: r["freq"])
    cache.write_text(json.dumps(rows))
    return rows


def run_import(cache: Path, fresh: bool) -> tuple[list[dict], dict]:
    if cache.exists() and not fresh:
        d = json.loads(cache.read_text())
        return d["rows"], d["summary"]
    from waveopt_studio import imports, references

    stl = WORK / "rosse_r130.stl"
    rm.print_stl(stl)
    entry = imports.save(stl.read_bytes(), "rosse_r130.stl", name="R-OSSE R130", units="mm", mount="free")
    bem = references.bem_mesh(entry["id"], "full")
    area = np.pi * (bem["throat_radius"] * 1e-3) ** 2
    t = time.time()
    res = solve(bem, FREQS)
    print(f"  import: {bem['summary']['triangles']} tris ({entry.get('symmetry')}), {time.time() - t:.1f}s", flush=True)
    rows = [pack(r, area, bem["summary"]["triangles"]) for r in res]
    summary = {"entry": {k: entry.get(k) for k in ("throat_radius", "symmetry", "plug", "notes")}, "mesh": bem["summary"]}
    cache.write_text(json.dumps({"rows": rows, "summary": summary}))
    return rows, summary


def cplx(a) -> np.ndarray:
    a = np.asarray(a, float)
    return a[..., 0] + 1j * a[..., 1]


def derived(rows: list[dict]) -> dict:
    """Per-frequency curves on the 0..180° half of the horizontal arc."""
    ang = np.arange(-180.0, 180.0 + 0.5 * STEP, STEP)
    half = ang >= 0
    th = ang[half]
    f = np.array([r["freq"] for r in rows])
    sh = np.array([spl(cplx(r["h"])) for r in rows])[:, half]
    sv = np.array([spl(cplx(r["v"])) for r in rows])[:, half]
    i10 = int(np.argmin(abs(th - 10)))
    norm = sh - sh[:, [i10]]
    # Axisymmetric body: the sphere integral reduces to one arc with sin θ weight.
    p2 = np.array([np.abs(cplx(r["h"])) ** 2 for r in rows])[:, half]
    w = np.sin(np.radians(th))
    mean = np.trapezoid(p2 * w, th, axis=1) / np.trapezoid(w, th)
    di = {a: 10 * np.log10(p2[:, int(np.argmin(abs(th - a)))] / mean) for a in (0, 10, 20)}
    iso = {}
    for lvl in (1, 3, 6, 10, 20):
        out = np.full(len(f), np.nan)
        for k, row in enumerate(norm):
            below = np.where((th >= 10) & (row <= -lvl))[0]
            if len(below):
                j = below[0]
                out[k] = np.interp(-lvl, [row[j], row[j - 1]], [th[j], th[j - 1]])
        iso[lvl] = out
    z = np.array([r["z"] for r in rows])
    m = (th <= 90) & (sh > sh[:, :1] - 25)
    hv = np.array([np.sqrt(np.mean((sh[k] - sv[k])[m[k]] ** 2)) for k in range(len(f))])
    return {"f": f, "th": th, "norm": norm, "di": di, "iso": iso, "zre": z[:, 0], "zim": z[:, 1], "hv_rms": hv,
            "tris": np.array([r["tris"] for r in rows])}


def ours(d: dict, series: str) -> np.ndarray:
    th = d["th"]
    if series.startswith("spl_"):
        a = int(series[4:-3])
        return d["norm"][:, int(np.argmin(abs(th - a)))]
    if series.startswith("isobar_"):
        return d["iso"][int(series.split("_")[1][1:-2])]
    if series.startswith("di_"):
        return d["di"][0 if series == "di_onaxis" else 20]
    return d[{"z_re": "zre", "z_im": "zim"}[series]]


def load_ref() -> dict:
    ref = defaultdict(lambda: ([], []))
    with open(OUT / "abec_r130.csv") as fh:
        for row in csv.DictReader(fh):
            ref[row["series"]][0].append(float(row["freq_hz"]))
            ref[row["series"]][1].append(float(row["value"]))
    return {k: (np.array(a), np.array(b)) for k, (a, b) in ref.items()}


def compare(d: dict, ref: dict) -> dict:
    """ours - ABEC at the reference points, per series and band."""
    out = {}
    lf = np.log10(d["f"])
    for name, (rf, rv) in ref.items():
        y = ours(d, name)
        ok = np.isfinite(y)
        mine = np.interp(np.log10(rf), lf[ok], y[ok], left=np.nan, right=np.nan)
        err = mine - rv
        bands = {}
        for lo, hi in BANDS:
            m = (rf >= lo) & (rf < hi) & np.isfinite(err)
            if m.any():
                bands[f"{lo}-{hi}"] = {"rms": float(np.sqrt(np.mean(err[m] ** 2))), "max": float(np.max(np.abs(err[m]))),
                                       "mean": float(np.mean(err[m])), "n": int(m.sum())}
        out[name] = bands
    return out


def table(results: dict) -> None:
    names = ["spl_0deg", "spl_30deg", "spl_60deg", "isobar_-1dB", "isobar_-3dB", "isobar_-6dB", "isobar_-10dB", "isobar_-20dB",
             "di_onaxis", "di_20deg", "z_re", "z_im"]
    for model, cmp in results.items():
        print(f"\n{model}: ours − ABEC, RMS / max |Δ| per band")
        print(f"{'series':14}" + "".join(f"{f'{lo/1000:g}–{hi/1000:g} kHz':>18}" for lo, hi in BANDS))
        for n in names:
            cells = []
            for lo, hi in BANDS:
                b = cmp.get(n, {}).get(f"{lo}-{hi}")
                cells.append(f"{b['rms']:7.2f} / {b['max']:5.2f}  " if b else f"{'–':>18}")
            print(f"{n:14}" + "".join(f"{c:>18}" for c in cells))


INK, GRID = "#0b0b0b", "#e4e3df"
# Model A is in the tables only; it sits on top of model B at plot scale.
SERIES = {"model B (0.75 h), 2 m": "#2a78d6", "model B, far field": "#eb6834", "studio import, 2 m": "#1baf7a"}


def plot(curves: dict, ref: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 9, "axes.edgecolor": "#8a8984", "axes.labelcolor": "#52514e", "xtick.color": "#52514e",
                         "ytick.color": "#52514e", "axes.spines.top": False, "axes.spines.right": False})
    fig, axs = plt.subplots(2, 2, figsize=(12, 8.5), constrained_layout=True)
    panels = [
        (axs[0, 0], ["spl_0deg", "spl_30deg", "spl_60deg"], "SPL at 0 / 30 / 60°, normalized to 10° (dB)", ("0°", "30°", "60°")),
        (axs[0, 1], ["isobar_-1dB", "isobar_-3dB", "isobar_-6dB", "isobar_-10dB", "isobar_-20dB"], "Isobars: angle where SPL is −1/−3/−6/−10/−20 dB re 10° (deg)",
         ("−1", "−3", "−6", "−10", "−20")),
        (axs[1, 0], ["di_onaxis", "di_20deg"], "Directivity index, on-axis and 20° (dB)", ("on-axis", "20°")),
        (axs[1, 1], ["z_re", "z_im"], "Normalized throat impedance Z / (ρc·S)", ("Re", "Im")),
    ]
    for ax, names, title, labels in panels:
        for name, label in zip(names, labels):
            rf, rv = ref[name]
            ax.plot(rf, rv, color=INK, lw=3.2, alpha=0.25, solid_capstyle="round", zorder=1)
            for model, d in curves.items():
                if model not in SERIES:
                    continue
                y = ours(d, name)
                ax.plot(d["f"], y, color=SERIES[model], lw=1.4, zorder=2)
            ax.annotate(label, (rf[-1], rv[-1]), xytext=(4, 0), textcoords="offset points", va="center", fontsize=8, color="#52514e")
        ax.set_xscale("log")
        ax.set_xlim(200, 23000)
        ax.set_xticks([200, 500, 1000, 2000, 5000, 10000, 20000], ["200", "500", "1k", "2k", "5k", "10k", "20k"])
        ax.grid(True, color=GRID, lw=0.6)
        ax.set_title(title, loc="left", fontsize=10, color=INK)
        ax.set_xlabel("Frequency (Hz)")
    axs[0, 1].set_ylim(0, 92)
    handles = [plt.Line2D([], [], color=INK, lw=3.2, alpha=0.25, label="ABEC (Batík 2022, digitized)")]
    handles += [plt.Line2D([], [], color=c, lw=1.4, label=f"horn-bem · {m}") for m, c in SERIES.items() if m in curves]
    fig.legend(handles=handles, loc="outside upper center", ncol=4, frameon=False)
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 if far-field model B misses the screening tolerances up to 10 kHz")
    ap.add_argument("--skip-import", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="ignore cached solves")
    args = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    ref = load_ref()
    print("solving…", flush=True)
    curves = {"model A, 2 m": derived(run_model(1.0, WORK / "solve_A.json", args.fresh)),
              "model B (0.75 h), 2 m": derived(run_model(0.75, WORK / "solve_B.json", args.fresh)),
              "model B, far field": derived(run_model(0.75, WORK / "solve_B_far.json", args.fresh, 50.0))}
    import_summary = None
    if not args.skip_import:
        rows, import_summary = run_import(WORK / "solve_import.json", args.fresh)
        curves["studio import, 2 m"] = derived(rows)
    results = {m: compare(d, ref) for m, d in curves.items()}
    table(results)

    # Distance check: 10 m vs 2 m on model A, normalized curves.
    far_cache = WORK / "solve_far.json"
    probe = [1000.0, 4000.0, 10000.0]
    if far_cache.exists() and not args.fresh:
        far = json.loads(far_cache.read_text())
    else:
        far = {}
        for f in probe:
            bem = rm.bem_body(rm.R130, mesh_h(f, 1.0))
            near, distant = solve(bem, [f], 2.0)[0], solve(bem, [f], 10.0)[0]
            dn, dd = derived([pack(near, 1, 0)]), derived([pack(distant, 1, 0)])
            m = dn["th"] <= 90
            far[str(f)] = float(np.max(np.abs(dn["norm"][0, m] - dd["norm"][0, m])))
        far_cache.write_text(json.dumps(far))
    print("\n10 m vs 2 m, max |Δ| of 10°-normalized polar 0–90° (model A): " + ", ".join(f"{float(k) / 1000:g} kHz {v:.2f} dB" for k, v in far.items()))
    a, b = curves["model A, 2 m"], curves["model B (0.75 h), 2 m"]
    ab_polar = np.max(np.abs(a["norm"][:, a["th"] <= 90] - b["norm"][:, b["th"] <= 90]), axis=1)
    print("A vs B, max |Δ| of normalized polar 0–90° per freq: " + ", ".join(f"{f / 1000:g}k {v:.2f}" for f, v in zip(a["f"], ab_polar) if f >= 4000))
    print("H vs V arc RMS (axisymmetric, should be 0), model B: " + ", ".join(f"{f / 1000:g}k {v:.2f}" for f, v in zip(b["f"], b["hv_rms"]) if f >= 4000))

    plot(curves, ref, OUT / "rosse_vs_abec.png")
    summary = {"reference": "Batík, R-OSSE Acoustic Waveguide rev7 (2022), ABEC; digitized", "frequencies_hz": FREQS,
               "errors": results, "distance_check_db": far, "import": import_summary,
               "model_A_vs_B_max_polar_db": dict(zip(map(str, a["f"]), ab_polar.round(3).tolist())),
               "hv_rms_db_model_B": dict(zip(map(str, b["f"]), b["hv_rms"].round(3).tolist())),
               "mesh_triangles": {m: dict(zip(map(str, d["f"]), d["tris"].tolist())) for m, d in curves.items()}}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1))
    print(f"\nwrote {OUT / 'rosse_vs_abec.png'} and summary.json")

    if args.check:
        bad = []
        for name, bands in results["model B, far field"].items():
            for band, e in bands.items():
                if int(band.split("-")[1]) > 10000:
                    continue
                tol = TOL["polar_rms_db"] if name.startswith(("spl_", "di_")) else TOL["isobar_deg"] if name.startswith("isobar") else TOL["z"]
                if e["rms"] > tol:
                    bad.append(f"{name} {band}: RMS {e['rms']:.2f} > {tol}")
        print("check: " + ("PASS" if not bad else "FAIL\n  " + "\n  ".join(bad)))
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
