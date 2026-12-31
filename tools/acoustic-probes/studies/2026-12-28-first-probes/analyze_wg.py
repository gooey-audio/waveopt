#!/usr/bin/env python3
"""Text summary of the waveguide probe: what the sample says about time and level.

    python3 tools/acoustic-probes/studies/2026-12-28-first-probes/analyze_wg.py [runs/probes/wg]
"""
import json
import math
import sys
from pathlib import Path

out = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/probes/wg")
rows = [json.loads(l) for l in (out / "rows.jsonl").read_text().splitlines() if l.strip()]
sample = [r for r in rows if r["origin"] == "sample"]
ref = next((r for r in rows if r["origin"] == "reference"), None)
KNOBS = ["throat.diameter", "throat.angle_deg", "rim.width", "aspect", "rim.exponent", "depth", "guide_fraction", "os_k", "term_s", "term_s_hv", "term_n", "morph.rate"]


def ranks(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    for k, i in enumerate(order):
        r[i] = k
    return r


def spearman(a, b):
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va, vb = sum((x - ma) ** 2 for x in ra), sum((y - mb) ** 2 for y in rb)
    return cov / math.sqrt(va * vb) if va and vb else 0.0


def fit(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sum((a - mx) ** 2 for a in x)
    a = my - b * mx
    res = [c - (a + b * d) for d, c in zip(x, y)]
    return a, b, math.sqrt(sum(r * r for r in res) / n), res


def pct(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))]


def line(r):
    d = r["design"]
    return (
        f'{r["id"]:>10} depth {d["depth"]:5.1f} mouth {d["rim"]["width"]:.0f}×{d["rim"]["height"]:.0f} throat {d["throat"]["diameter"]:.1f}/{d["throat"]["angle_deg"]:.0f}° | score {r["score"]:5.1f} bw {r["beamwidth"][0]:.0f}×{r["beamwidth"][1]:.0f} | '
        f'delay {r["delay_xo_mm"]:6.1f} travel {r["delay_travel_mm"]:5.1f} astig {r["astigmatism_mm"]:5.1f} apex {r["apex_h_mm"]:.0f}/{r["apex_v_mm"]:.0f} | lw {r["gain_lw_xo_db"]:+.1f} on {r["gain_on_xo_db"]:+.1f} power {r["gain_power_xo_db"]:+.1f} hf {r["gain_lw_hf_db"]:+.1f}'
    )


print(f"{len(rows)} designs, {len(sample)} sampled; mean {sum(r['seconds'] for r in rows)/len(rows):.1f} s each, {sum(r['seconds'] for r in rows)/60:.1f} min of solving")
if ref:
    print("reference:", line(ref))

metrics = ["score", "delay_xo_mm", "delay_travel_mm", "astigmatism_mm", "gain_lw_xo_db", "gain_power_xo_db", "gain_lw_hf_db"]
print("\nrank correlation, knob × metric (|ρ| ≥ 0.25 shown)")
print(" " * 16 + "".join(f"{m[:14]:>16}" for m in metrics))
for ki, k in enumerate(KNOBS):
    cells = []
    for m in metrics:
        rho = spearman([r["knobs"][ki] for r in sample], [r[m] for r in sample])
        cells.append(f"{rho:+.2f}" if abs(rho) >= 0.25 else "·")
    print(f"{k:<16}" + "".join(f"{c:>16}" for c in cells))

for m in metrics + ["sphericity"]:
    v = [r[m] for r in sample]
    print(f"{m:<18} min {min(v):7.2f}  p10 {pct(v,0.1):7.2f}  median {pct(v,0.5):7.2f}  p90 {pct(v,0.9):7.2f}  max {max(v):7.2f}")

depth = [r["design"]["depth"] for r in sample]
a, b, rms, _ = fit(depth, [-r["delay_xo_mm"] for r in sample])
print(f"\ndelay position behind the baffle ≈ {a:.1f} mm + {b:.2f} × depth   (rms {rms:.1f} mm)")
a, b, rms, _ = fit(depth, [-r["apex_h_mm"] for r in sample])
print(f"wavefront centre (H) behind the baffle ≈ {a:.1f} mm + {b:.2f} × depth   (rms {rms:.1f} mm)")
a, b, rms, _ = fit(depth, [-r["apex_v_mm"] for r in sample])
print(f"wavefront centre (V) behind the baffle ≈ {a:.1f} mm + {b:.2f} × depth   (rms {rms:.1f} mm)")

good = [r for r in sample if r["score"] >= 60]
x = [math.log2(r["beamwidth"][0] * r["beamwidth"][1]) for r in good]
a, b, rms, res = fit(x, [r["gain_lw_xo_db"] for r in good])
print(f"\n{len(good)} sampled designs score ≥ 60. Crossover-band gain ≈ {a:.1f} {b:+.2f} dB per doubling of H×V beam area (rms {rms:.2f} dB)")
print(f"gain left over at equal beam area: {min(res):+.2f} … {max(res):+.2f} dB")
print("what explains the leftover gain (rank correlation):")
for ki, k in enumerate(KNOBS):
    rho = spearman([r["knobs"][ki] for r in good], res)
    if abs(rho) >= 0.25:
        print(f"  {k:<16} {rho:+.2f}")

for name in ("time", "level"):
    rs = [r for r in rows if r["origin"] == name]
    if rs:
        print(f"\nlocal search '{name}': {len(rs)} solves; last accepted designs")
        for r in rs[-3:]:
            print(line(r))
print("\nbest sampled by score:")
for r in sorted(sample, key=lambda r: -r["score"])[:5]:
    print(line(r))
print("smallest delay travel among score ≥ 75:")
for r in sorted([r for r in sample if r["score"] >= 75], key=lambda r: r["delay_travel_mm"])[:5]:
    print(line(r))
print("largest crossover gain among score ≥ 75 and beam ≥ 100° H:")
for r in sorted([r for r in sample if r["score"] >= 75 and r["beamwidth"][0] >= 100], key=lambda r: -r["gain_lw_xo_db"])[:5]:
    print(line(r))
