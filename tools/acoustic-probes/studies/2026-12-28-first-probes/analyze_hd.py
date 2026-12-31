#!/usr/bin/env python3
"""Text summary of the distortion probe.

    python3 tools/acoustic-probes/studies/2026-12-28-first-probes/analyze_hd.py [runs/probes/hd-dome]
"""
import json
import math
import sys
from pathlib import Path

out = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/probes/hd-dome")
rows = [json.loads(l) for l in (out / "rows.jsonl").read_text().splitlines() if l.strip()]
summary = json.loads((out / "summary.json").read_text()) if (out / "summary.json").exists() else None
sample = [r for r in rows if r["origin"] == "sample"]
ref = next((r for r in rows if r["origin"] == "reference"), None)
beam = 100 if "dome" in out.name else 80
guard = lambda r: max(0, 80 - r["score"]) / 2 + max(0, beam - r["beamwidth"][0]) / 5
E = lambda r: 0.5 * (r["hd2_excursion_db"] + r["hd3_excursion_db"]) + guard(r)
A = lambda r: 20 * math.log10(r["hd2_air_pct"]) + guard(r)


def line(r):
    d = r["design"]
    return (
        f'{r["id"]:>14} depth {d["depth"]:5.1f} mouth {d["rim"]["width"]:.0f}×{d["rim"]["height"]:.0f} | score {r["score"]:5.1f} bw {r["beamwidth"][0]:.0f}×{r["beamwidth"][1]:.0f} | '
        f'gain {r["gain_xo_db"]:+.1f} | driver HD2 {r["hd2_excursion_db"]:+.1f} HD3 {r["hd3_excursion_db"]:+.1f} dB | air {r["hd2_air_pct"]:.3f} % (inside {100*r["air_inside_share"]:.0f} %)'
    )


def pct(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))]


print(f"{out}: {len(rows)} designs, {len(sample)} sampled, {sum(r['seconds'] for r in rows)/60:.1f} min of solving")
if ref:
    print("published:", line(ref), f'| bare source air {ref["hd2_air_bare_pct"]:.3f} %')
for m in ("score", "gain_xo_db", "hd2_excursion_db", "hd3_excursion_db", "hd2_air_pct", "air_inside_share"):
    v = [r[m] for r in sample]
    print(f"{m:<18} min {min(v):7.2f}  p10 {pct(v,0.1):7.2f}  median {pct(v,0.5):7.2f}  p90 {pct(v,0.9):7.2f}  max {max(v):7.2f}")
good = [r for r in sample if r["score"] >= 75]
for m in ("hd3_excursion_db", "hd2_air_pct"):
    v = [r[m] for r in good]
    if v:
        print(f"among the {len(good)} sampled designs scoring ≥ 75: {m} {min(v):.2f} … {max(v):.2f}")
if summary:
    print("\nrank correlation, knob × metric (|ρ| ≥ 0.25)")
    for metric, per in summary["correlation"].items():
        hits = ", ".join(f"{k} {v:+.2f}" for k, v in sorted(per.items(), key=lambda kv: -abs(kv[1])) if abs(v) >= 0.25)
        print(f"  {metric:<18} {hits}")
print("\nbest by driver-distortion objective:")
for r in sorted(rows, key=E)[:4]:
    print(line(r))
print("best by air-distortion objective:")
for r in sorted(rows, key=A)[:4]:
    print(line(r))
print("best sampled by score:")
for r in sorted(sample, key=lambda r: -r["score"])[:4]:
    print(line(r))
