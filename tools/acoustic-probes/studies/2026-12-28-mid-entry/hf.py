#!/usr/bin/env python3
"""What real midrange ports cost the compression driver at high frequency.

The network model (`probes/midnet.py`) covers the ports' effect on the throat up to
about 4 kHz. Above that the hole scatters the throat's sound and the duct and
chamber behind it have their own resonances, so this study solves real port
geometry (`acoustic-probes mid` with a "chamber") with the throat driving, and
compares each case with the unported horn on the same mesh, wall and grid.

It is a paired design: one factor changed at a time round a central case
(top and bottom ports of about 2 cm² each, 30 mm from the throat, an 8 mm duct
and a 6 mm deep chamber of about 13 cm² behind each).

    python3 tools/acoustic-probes/studies/2026-12-28-mid-entry/hf.py jobs  [--round 1]      write the job files
    python3 tools/acoustic-probes/studies/2026-12-28-mid-entry/hf.py analyze                runs/probes/mid/hf/summary.json + a table
    python3 tools/acoustic-probes/studies/2026-12-28-mid-entry/hf.py passive                rigid cone against a real driver's passive cone
    python3 tools/acoustic-probes/studies/2026-12-28-mid-entry/hf.py curve A B [...]        the per-frequency curves of named cases

Measures (throat drive, real ports with the cone at rest, against the unported horn):
- narrow: |Δ level| at each solved frequency;
- smoothed: both responses power-averaged over a third octave first, so a
  lossless cavity's needle-thin resonance counts for the energy it moves, not
  its depth;
- on axis, and worst over the coverage window (±50° horizontal, ±35° vertical);
- window mean: the change in the mean power over the window's angles;
- beamwidth: −6 dB width of the third-octave smoothed polar, ported minus unported.
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # tools/acoustic-probes, for the `probes` library
from probes import midnet as mn  # noqa: E402
from probes.portcost import WINDOW, cplx, db10, measures, throat_distance  # noqa: E402

OUT = "runs/probes/mid/hf"


# ---------------------------------------------------------------- jobs

def job(id, angle, x, size, duct, depth, expand, h=0.0):
    length, width = size
    ch = {"duct_mm": duct, "depth_mm": depth, "expand": expand}
    if h:
        ch["h_mm"] = h
    return {"id": id, "origin": "hf", "ports": {"x": x, "length": length, "width": width, "angle_deg": angle}, "chamber": ch}


def round1():
    """One factor at a time round the central case."""
    j = []
    c = dict(angle=90, x=30, size=(14, 14), duct=8, depth=6, expand=6)  # 2.14 cm² each, cone 12.8 cm²
    j.append(job("C", **c))
    # A: hole area, with the cone held near 13 cm² (so the chamber stays the same size)
    for name, size, ex in [("A-1.2", (12, 12), 8), ("A-3.3", (16, 16), 4), ("A-4.0", (18, 18), 3.2), ("A-5.7", (20, 20), 2.3), ("A-7.3", (24, 28), 1.8)]:
        j.append(job(name, 90, 30, size, 8, 6, ex))
    # R: the hole alone, a 5 mm deep recess with nothing behind it
    for name, size in [("R-1.2", (12, 12)), ("R-2.1", (14, 14)), ("R-4.0", (18, 18)), ("R-7.3", (24, 28))]:
        j.append(job(name, 90, 30, size, 3, 2, 1))
    # B: distance from the throat
    for name, x, size in [("B-x20", 20, (14, 14)), ("B-x40", 40, (16, 16)), ("B-x55", 55, (14, 14))]:
        j.append(job(name, 90, x, size, 8, 6, 6))
    # W: which wall, and two ports against four (chamber volume and cone area held about equal in total)
    j.append(job("W-side-2.9", 0, 30, (14, 14), 8, 6, 4.5))
    j.append(job("W-side-1.6", 0, 30, (12, 12), 8, 6, 8))
    j.append(job("W-diag-2.0", 45, 30, (12, 12), 8, 6, 3))  # 4 × 2.04 against A-4.0's 2 × 4.02
    j.append(job("W-diag-0.7", 45, 30, (10, 10), 8, 6, 8))  # 4 × 0.72 against A-1.2's 2 × 1.19
    j.append(job("W40-diag-1.8", 45, 40, (12, 12), 8, 6, 3.5))
    j.append(job("W40-diag-3.1", 45, 40, (14, 14), 8, 6, 2))
    j.append(job("W40-top-4.6", 90, 40, (18, 18), 8, 6, 2.8))
    j.append(job("W40-side-4.6", 0, 40, (16, 16), 8, 6, 2.8))
    # D: duct length
    for name, duct in [("D-14", 14), ("D-20", 20)]:
        j.append(job(name, 90, 30, (14, 14), duct, 6, 6))
    # E: what is behind the hole
    j.append(job("E-blind", 90, 30, (14, 14), 8, 6, 1))  # a straight blind hole 14 mm deep
    j.append(job("E-blind24", 90, 30, (14, 14), 8, 16, 1))  # and one 24 mm deep
    j.append(job("E-x3-d6", 90, 30, (14, 14), 8, 6, 3))
    j.append(job("E-x6-d12", 90, 30, (14, 14), 8, 12, 6))
    j.append(job("E-x6-d3", 90, 30, (14, 14), 8, 3, 6))
    j.append(job("E-x8-D14", 90, 30, (14, 14), 14, 6, 8))  # pairs with D-14; a cone the size of a 2.5 in driver
    # F: a cone the size of a 3 in driver behind a 4 cm² port (pairs with A-4.0)
    j.append(job("F-33", 90, 30, (18, 18), 10, 6, 8))
    # G: slot across the wall against slot along the axis (the square is A-3.3)
    j.append(job("G-across", 90, 30, (12, 24), 8, 6, 4))
    j.append(job("G-along", 90, 30, (24, 12), 8, 6, 4))
    return j


def round2():
    """Follow-ups after round 1, which showed side-wall ports costing about half what top and bottom ports do
    and the cost falling with distance from the throat: fill in the side wall, larger ports further out,
    a chamber as wide as a small cone on the side wall, and a short duct."""
    j = []
    j.append(job("S-5.9", 0, 30, (16, 16), 8, 6, 2.2))  # side-wall area series: 1.6, 2.9 (round 1), 5.9, 8.0
    j.append(job("S-8.0", 0, 30, (20, 20), 8, 6, 1.6))
    j.append(job("S-x20-3.9", 0, 20, (14, 14), 8, 6, 3.3))  # side-wall distance series
    j.append(job("S-x20-1.4", 0, 20, (12, 12), 8, 6, 6))
    j.append(job("S-x40-2.5", 0, 40, (14, 14), 8, 6, 5))
    j.append(job("S-x55-2.2", 0, 55, (14, 14), 8, 6, 6))
    j.append(job("T-x55-5.1", 90, 55, (20, 20), 8, 6, 2.5))  # larger top ports further out
    j.append(job("T-x40-7.3", 90, 40, (24, 28), 8, 6, 1.8))
    j.append(job("Dg-x55-2.7", 45, 55, (14, 14), 8, 6, 2.3))
    j.append(job("S-wide20", 0, 30, (14, 14), 10, 6, 7))  # side port with a chamber as wide as a 2.5 in cone
    j.append(job("K-4", 90, 30, (14, 14), 4, 6, 3))  # short duct; pairs with E-x3-d6 (8 mm)
    return j


def round3():
    """Last cases: the central case with a finer cavity mesh on the full grid, ports far from the throat,
    and four ports close to the side walls."""
    return [job("C-h3.5", 90, 30, (14, 14), 8, 6, 6, h=3.5), job("S-x70-2.0", 0, 70, (14, 14), 8, 6, 6), job("N20-x40-1.6", 20, 40, (12, 12), 8, 6, 4), job("T-x55-1.0", 90, 55, (8, 8), 8, 6, 8)]


def fine():
    """The central top case and the side case again on a finer whole mesh (sizing 3.6,7.2,22,45). The wall mesh
    quantises port area, so the nominal sizes differ: these give 2 × 2.21 cm² (C has 2.14) and 2 × 2.92 cm²
    (W-side-2.9 has 2.87) with the same cone area and chamber volume."""
    return [{"id": "base-fine", "origin": "hf-fine"}, dict(job("C-fine", 90, 30, (12, 16), 8, 6, 6), origin="hf-fine"), dict(job("W-side-2.9-fine", 0, 30, (12, 14), 8, 6, 4.5), origin="hf-fine")]


def write_jobs(args):
    os.makedirs(OUT, exist_ok=True)
    rnd = int(args[args.index("--round") + 1]) if "--round" in args else 1
    jobs = {1: round1, 2: round2, 3: fine, 4: round3}[rnd]()
    path = f"{OUT}/jobs-fine.jsonl" if rnd == 3 else f"{OUT}/jobs-r{3 if rnd == 4 else rnd}.jsonl"
    with open(path, "w") as f:
        for j in jobs:
            f.write(json.dumps(j) + "\n")
    with open(f"{OUT}/jobs-base.jsonl", "w") as f:
        f.write(json.dumps({"id": "base", "origin": "hf"}) + "\n")
    print(f"wrote {len(jobs)} jobs to {path}")


# ---------------------------------------------------------------- measures

def load(paths=None):
    rows = {}
    paths = paths or sorted(os.path.join(OUT, p) for p in os.listdir(OUT) if p.startswith("rows") and p.endswith(".jsonl"))
    for p in paths:
        for r in mn.load_rows(p):
            rows[r["id"]] = r
    return rows


def lumped_resonance(row):
    """Helmholtz estimate for the cavity with the cone at rest: chamber + duct volume as a compliance,
    the duct as a mass with 0.85·a on the chamber side and 0.6·a on the horn side (Hz)."""
    n = row["n_ports"]
    s = row.get("duct_area_m2", 0.0) or row["port_area_m2"] / n
    if not s or not row.get("chamber"):
        return float("nan")
    a = math.sqrt(s / math.pi)
    v = row.get("chamber_volume_m3", 0.0) + 0.5 * row.get("duct_volume_m3", 0.0)
    length = row["chamber"]["duct_mm"] * 1e-3 + (0.6 + 0.85) * a
    if v <= 0:
        return float("nan")
    return mn.C0 / (2 * math.pi) * math.sqrt(s / (v * length)) if hasattr(mn, "C0") else 343.0 / (2 * math.pi) * math.sqrt(s / (v * length))


def describe(row):
    n = row["n_ports"]
    p, ch = row["ports"], row["chamber"]
    return {
        "throat_distance_mm": throat_distance(p["x"], p["angle_deg"]),
        "id": row["id"],
        "wall": {0.0: "side", 90.0: "top", 45.0: "diagonal"}.get(p["angle_deg"], f"{p['angle_deg']:.0f} deg"),
        "angle_deg": p["angle_deg"],
        "x_mm": p["x"],
        "nominal_mm": [p["length"], p["width"]],
        "n_ports": n,
        "port_area_each_cm2": row["port_area_m2"] / n * 1e4,
        "port_area_total_cm2": row["port_area_m2"] * 1e4,
        "wall_fraction": row.get("wall_fraction"),
        "duct_mm": ch["duct_mm"],
        "chamber_depth_mm": ch["depth_mm"],
        "expand": ch["expand"],
        "duct_area_each_cm2": row.get("duct_area_m2", 0.0) * 1e4,
        "cone_area_each_cm2": row.get("cone_area_m2", 0.0) * 1e4,
        "duct_volume_cm3": row.get("duct_volume_m3", 0.0) * 1e6,
        "chamber_volume_cm3": row.get("chamber_volume_m3", 0.0) * 1e6,
        "chamber_width_mm": math.sqrt(row.get("cone_area_m2", 0.0)) * 1e3,
        "helmholtz_estimate_hz": lumped_resonance(row),
        "unknowns": row["unknowns"],
        "core_seconds": row["seconds"] * row["threads"],
    }


def analyze(args):
    rows = load()
    base = rows["base"]
    out = []
    for id, r in rows.items():
        if r["geometry"] != "real" or r["freqs"] != base["freqs"]:
            continue
        rec = describe(r)
        rec.update(measures(r, base))
        # the same against a throat that absorbs what comes back to it (the real driver lies between the two)
        m = measures(r, base, termination="rhoc")
        rec["absorbing_throat"] = {k: m[k] for k in ("axis_narrow_db", "axis_smooth_db", "window_mean_smooth_db", "notch", "bands", "displaced_db_oct")}
        out.append(rec)
    with open(f"{OUT}/summary.json", "w") as f:
        json.dump({"baseline": "base", "window_deg": WINDOW, "note": __doc__.split("Measures")[1], "cases": out}, f)
    out.sort(key=lambda r: (r["wall"], r["x_mm"], r["port_area_each_cm2"], r["id"]))
    print("Throat drive, real ports with the cone at rest, against the unported horn. dB; .s = third-octave smoothed; wm = mean power over the window.")
    print(f"{'id':<14}{'wall':<9}{'x':>3} {'n':>1} {'each':>5} {'duct':>4} {'cone':>5} {'V':>5} | {'cavity resonance, below 6 kHz':^37} | {'4-8 kHz':^29} | {'8-12 kHz':^29} | displaced")
    print(" " * 53 + "|    Hz narrow  ax.s  wm.s  bump(ax/wm) | ax.n  ax.s  wm.s win.s shape | ax.n  ax.s  wm.s win.s shape | <4k  >4k")
    for rec in out:
        n = rec["notch"]
        cells = []
        for k in ("4-8k", "8-12k"):
            b = rec["bands"][k]
            cells.append(f"{b['axis_narrow_max']:5.1f} {b['axis_smooth_max']:5.2f} {b['window_mean_smooth_max']:5.2f} {b['window_smooth_max']:5.2f} {b['shape_smooth_max']:5.2f}")
        d = rec["displaced_db_oct"]
        print(f"{rec['id']:<14}{rec['wall']:<9}{rec['x_mm']:>3.0f} {rec['n_ports']:>1} {rec['port_area_each_cm2']:>5.2f} {rec['duct_mm']:>4.0f} {rec['cone_area_each_cm2']:>5.1f} {rec['chamber_volume_cm3']:>5.1f} | {n['hz']:>5.0f} {n['narrow_db']:>6.1f} {n['smooth_db']:>5.1f} {n['window_mean_smooth_db']:>5.1f}   {n['bump_db']:>4.1f}/{n['bump_window_mean_db']:>4.1f}   | " + " | ".join(cells) + f" | {d['1.25-4k']:4.2f} {d['4-12k']:4.2f}")
    print(f"\n{len(out)} cases; wrote {OUT}/summary.json")


def curve(args):
    """Print the per-frequency curves of named cases."""
    rows = load()
    base = rows["base"]
    f = base["freqs"]
    print("f (Hz)      " + " ".join(f"{x:6.0f}" for x in f))
    for id in args:
        m = measures(rows[id], base)
        print(f"{id:<12}" + " ".join(f"{x:6.1f}" for x in m["axis_narrow_db"]) + "   axis narrow")
        print(f"{'':<12}" + " ".join(f"{x:6.1f}" for x in m["axis_smooth_db"]) + "   axis smoothed")
        print(f"{'':<12}" + " ".join(f"{x:6.1f}" for x in m["window_worst_smooth_db"]) + "   window worst smoothed")
        print(f"{'':<12}" + " ".join(f"{x:6.1f}" for x in m["window_mean_smooth_db"]) + "   window mean smoothed")


def subset(row, step=2):
    """A row on every `step`-th frequency (the finer-mesh check solved half the grid)."""
    r = dict(row)
    r["freqs"] = row["freqs"][::step]
    r["field"] = {d: {pl: v[::step] for pl, v in planes.items()} for d, planes in row["field"].items()}
    r["power"] = {d: v[::step] for d, v in row["power"].items()}
    return r


def fine_check(args):
    """Ported minus unported on the search mesh and on the finer mesh, at the 21 frequencies both solved."""
    rows = load()
    fine_rows = {r["id"]: r for r in mn.load_rows(f"{OUT}/fine.jsonl")}
    base_c, base_f = subset(rows["base"]), fine_rows["base-fine"]
    assert all(abs(a - b) < 1e-6 * a for a, b in zip(base_c["freqs"], base_f["freqs"]))
    base_f = dict(base_f, freqs=base_c["freqs"])
    f = base_c["freqs"]
    # the unported horn itself
    d0 = [db10(abs(cplx(a[0])) ** 2 / abs(cplx(b[0])) ** 2) for a, b in zip(base_f["field"]["throat"]["h"], base_c["field"]["throat"]["h"])]
    print("f (Hz)             " + " ".join(f"{x:6.0f}" for x in f))
    print(f"{'unported fine-coarse':<19}" + " ".join(f"{x:6.2f}" for x in d0))
    out = {"freqs": f, "unported_fine_minus_coarse_db": d0, "pairs": []}
    for coarse_id, fine_id in (("C", "C-fine"), ("W-side-2.9", "W-side-2.9-fine")):
        rc, rf = subset(rows[coarse_id]), dict(fine_rows[fine_id], freqs=f)
        mc, mf = measures(rc, base_c), measures(rf, base_f)
        print(f"\n{coarse_id}: search mesh N {rc['unknowns']}, {rc['port_area_m2'] / rc['n_ports'] * 1e4:.2f} cm² each; finer mesh N {rf['unknowns']}, {rf['port_area_m2'] / rf['n_ports'] * 1e4:.2f} cm² each")
        for key, label in (("axis_narrow_db", "axis narrow"), ("axis_smooth_db", "axis smoothed"), ("window_mean_smooth_db", "window mean sm."), ("window_worst_smooth_db", "window worst sm.")):
            print(f"{label + ' search':<19}" + " ".join(f"{x:6.1f}" for x in mc[key]))
            print(f"{label + ' finer':<19}" + " ".join(f"{x:6.1f}" for x in mf[key]))
        for k in ("4-8k", "8-12k", "3-12k"):
            bc, bf = mc["bands"][k], mf["bands"][k]
            print(f"  {k:<6} axis smoothed max {bc['axis_smooth_max']:.2f} → {bf['axis_smooth_max']:.2f} dB; window worst smoothed {bc['window_smooth_max']:.2f} → {bf['window_smooth_max']:.2f}; window mean {bc['window_mean_smooth_max']:.2f} → {bf['window_mean_smooth_max']:.2f}; axis narrow max {bc['axis_narrow_max']:.1f} → {bf['axis_narrow_max']:.1f}")
        print(f"  notch: search {mc['notch']}\n         finer  {mf['notch']}")
        out["pairs"].append({"search": dict(describe(rows[coarse_id]), **{k: mc[k] for k in ("axis_narrow_db", "axis_smooth_db", "window_mean_smooth_db", "window_worst_smooth_db", "bands", "notch")}), "finer": dict(describe(fine_rows[fine_id]), **{k: mf[k] for k in ("axis_narrow_db", "axis_smooth_db", "window_mean_smooth_db", "window_worst_smooth_db", "bands", "notch")})})
    with open(f"{OUT}/fine-check.json", "w") as fo:
        json.dump(out, fo)
    print(f"\nwrote {OUT}/fine-check.json")


def passive(args):
    """The cone at rest against a real driver's passive cone, throat drive. Each case is paired with the
    driver whose cone area matches the cone in the mesh; amplifier terminals shorted and open."""
    rows = load()
    base = rows["base"]
    drivers = mn.load_drivers()
    pairs = [("E-x8-D14", "SB Acoustics SB65WBAC25-4"), ("S-wide20", "SB Acoustics SB65WBAC25-4"), ("F-33", "FaitalPRO 3FE22")]
    f = base["freqs"]
    res = []
    for id, name in pairs:
        r = rows[id]
        tp = mn.TwoPort(r)
        rigid = measures(r, base)
        print(f"\n{id}: {r['n_ports']} ports of {r['port_area_m2'] / r['n_ports'] * 1e4:.2f} cm², cone {r.get('cone_area_m2', 0) * 1e4:.1f} cm² each; {name}, Sd {drivers[name].sd * 1e4:.0f} cm²")
        print("f (Hz)        " + " ".join(f"{x:6.0f}" for x in f))
        print(f"{'cone at rest':<14}" + " ".join(f"{x:6.1f}" for x in rigid["axis_narrow_db"]))
        rec = {"case": id, "driver": name, "cone_area_ratio": None, "rigid": {k: rigid[k] for k in ("axis_narrow_db", "axis_smooth_db", "notch", "bands")}}
        for amp in ("short", "open"):
            br = mn.MidBranch(drivers[name], vb=0.3e-3)
            rec["cone_area_ratio"] = mn.cone_area_ratio(tp, br)
            sol = mn.solve(tp, br, u_throat=1.0, amp=amp)
            m = measures(r, base, extra=sol)
            print(f"{'passive ' + amp:<14}" + " ".join(f"{x:6.1f}" for x in m["axis_narrow_db"]))
            diff = [abs(a - b) for a, b, g in zip(m["axis_narrow_db"], rigid["axis_narrow_db"], f) if g >= 3000]
            rec[amp] = {k: m[k] for k in ("axis_narrow_db", "axis_smooth_db", "notch", "bands")}
            rec[amp]["max_difference_from_rigid_above_3k_db"] = max(diff)
            print(f"   notch {rigid['notch']['hz']:.0f} Hz {rigid['notch']['narrow_db']:.1f} dB (smoothed {rigid['notch']['smooth_db']:.1f}) at rest → {m['notch']['hz']:.0f} Hz {m['notch']['narrow_db']:.1f} dB (smoothed {m['notch']['smooth_db']:.1f}) {amp}; above 3 kHz the two differ by at most {max(diff):.2f} dB")
        res.append(rec)
    with open(f"{OUT}/passive.json", "w") as fo:
        json.dump({"freqs": f, "rear_box_l": 0.3, "cases": res}, fo)
    print(f"\nwrote {OUT}/passive.json")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "analyze"
    {"jobs": write_jobs, "analyze": analyze, "curve": curve, "passive": passive, "fine": fine_check}[cmd](sys.argv[2:])
