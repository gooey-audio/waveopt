#!/usr/bin/env python3
"""Second design search for the mid-entry horn: a lumped compression driver behind the throat (probes/cdterm.py),
drivers that can be bought, the rear-plate bore as a design variable, and horn variants.

Stage 1 scores every patch row × driver × duct × chamber gap × bore × crossover on axis (midsystem.score_net)
under four compression-driver draws; stage 2 re-scores the best at every angle (full_eval) under more draws.
No solves: it reads rows that `acoustic-probes mid` already wrote.

    python3 tools/acoustic-probes/studies/2026-12-29-mid-entry-2/search.py stage1     # runs/probes/mid/search2/stage1.json
    python3 tools/acoustic-probes/studies/2026-12-29-mid-entry-2/search.py stage2     # every angle; `stage2 0/2` runs one share of the rows
    python3 tools/acoustic-probes/studies/2026-12-29-mid-entry-2/search.py confirm    # finalists on their real-geometry rows: search2/confirm.json
    python3 tools/acoustic-probes/studies/2026-12-29-mid-entry-2/search.py summary | summary2
"""
import glob
import json
import math
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # tools/acoustic-probes, for the `probes` library
from probes import cdterm  # noqa: E402
from probes import midnet as mn  # noqa: E402
from probes import midruns as rm  # noqa: E402
from probes import midsystem as sd  # noqa: E402
from probes import portcost as hf  # noqa: E402
from probes.paths import MID  # noqa: E402

OUT = MID / "search2"
END_SCALE = 0.30  # calibrated in the first study
DRIVERS = ["LaVoce FSN041.00", "FaitalPRO 4FE44", "B&C Speakers 4NDF34", "LaVoce WSN041.00", "FaitalPRO 3FE22", "FaitalPRO 3FE25"]
DUCTS = (8e-3, 11e-3, 14e-3)
GAPS = (3e-3, 5e-3)
BORES = (18e-3, 6e-3)
FCS = (900.0, 1000.0, 1100.0, 1200.0, 1300.0, 1400.0)
VARIANTS = ("base", "ta8", "ta16", "k04", "k15", "d130", "s125", "s150")


def rows():
    """id -> (two-port, horn variant). Base-horn rows of the first study plus every horn variant's rows."""
    out = {}
    for p in sorted(glob.glob(str(MID / "design" / "map*.jsonl"))):
        for rid, tp in mn.load_twoports(p).items():
            if tp.geometry == "patch":
                out[f"base:{rid}"] = (tp, "base")
    for v in VARIANTS:
        for rid, tp in mn.load_twoports(str(MID / "horns" / f"{v}.jsonl")).items():
            if tp.geometry == "patch":
                out[f"{v}:{rid}"] = (tp, v)
    return out


def cd_draws(n_pick=4):
    """Compression-driver draws spanning the ensemble: nominal, then the 10th and 90th percentile of the
    equivalent closed length at 1.1 kHz, then the least damped (largest reflection)."""
    area = cdterm.THROAT_AREA
    ens = cdterm.ensemble(48)
    key = lambda cd: cdterm.equivalent_length(cd.termination(area)(1100.0), 1100.0, area)  # noqa: E731
    by_len = sorted(ens, key=key)
    refl = lambda cd: abs(cdterm.reflection(cd.termination(area)(1100.0), area))  # noqa: E731
    picks = [("nom", cdterm.nominal()), ("short", by_len[len(ens) // 10]), ("long", by_len[-1 - len(ens) // 10]), ("stiff", max(ens, key=refl))]
    return picks[:n_pick]


def hf_cost(area_cm2, x, angle, variant):
    """The first study's fit for what real ports take from the compression driver above 4 kHz (dB, third octave)."""
    d = hf.throat_distance(x, angle, horn=str(MID / "horns" / f"horn-{variant}.json"))
    return 41.5 * area_cm2**0.83 * d**-1.29 if d == d else float("nan")


def stage1():
    OUT.mkdir(parents=True, exist_ok=True)
    drivers = mn.load_drivers()
    picks = cd_draws()
    res = []
    t0 = time.time()
    allrows = rows()
    for k, (rid, (tp, variant)) in enumerate(allrows.items()):
        pre = sd.Pre(tp, 24.0)
        area = tp.throat_area
        for bore in BORES:
            for name, cd in picks:
                pre._y[f"{name}{bore * 1e3:.0f}"] = mn.termination_admittance(pre.tp, replace(cd, bore_len=bore).termination(area))
        a_cm2 = tp.port_area * 1e4
        hfc = hf_cost(a_cm2, tp.ports["x"], tp.ports["angle_deg"], variant)
        for dn in DRIVERS:
            d = drivers[dn]
            for duct in DUCTS:
                for gap in GAPS:
                    br = sd.make_branch(d, tp, gap, duct, vb=sd.default_vb(d), end_scale=END_SCALE)
                    for bore in BORES:
                        nets = {name: sd.axis_network(pre, br, f"{name}{bore * 1e3:.0f}") for name, _ in picks}
                        for fc in FCS:
                            ms = [sd.score_net(pre, br, nets[name], fc) for name, _ in picks]
                            res.append({
                                "row": rid, "variant": variant, "x": tp.ports["x"], "angle": tp.ports["angle_deg"], "n_ports": tp.n_ports, "area_cm2": a_cm2, "hf_cost_db": hfc,
                                "driver": dn, "duct_mm": duct * 1e3, "gap_mm": gap * 1e3, "bore_mm": bore * 1e3, "fc": fc,
                                "err": max(m["err_db"] for m in ms), "err_nom": ms[0]["err_db"], "cut": min(m["thr_min_db"] for m in ms), "cut_hz": ms[0]["thr_min_hz"],
                                "max_spl": min(m["max_spl_db"] for m in ms), "max_by": ms[0]["max_spl_by"], "sens": ms[0]["eff_sens_db"], "tilt": ms[0]["tilt_db"],
                            })
        print(f"{k + 1}/{len(allrows)} {rid} {time.time() - t0:.0f}s", flush=True)
    json.dump({"draws": [n for n, _ in picks], "rows": res}, open(OUT / "stage1.json", "w"))
    print("wrote", OUT / "stage1.json", len(res))


def feasible(r, err=1.25, cut=-1.5, hfc=1.0):
    return r["err"] <= err and r["cut"] >= cut and (r["hf_cost_db"] != r["hf_cost_db"] or r["hf_cost_db"] <= hfc)


def summary():
    d = json.load(open(OUT / "stage1.json"))["rows"]
    ok = [r for r in d if feasible(r)]
    print(len(d), "designs,", len(ok), "feasible (worst sum within 1.25 dB, cut above -1.5 dB, HF cost under 1 dB)")
    best = {}
    for r in ok:
        k = (r["variant"], r["angle"], r["bore_mm"])
        s = (r["fc"], r["max_spl"])
        if k not in best or s > best[k][0]:
            best[k] = (s, r)
    print(f"{'horn':6s} {'ang':>4s} {'bore':>4s} | {'fc':>5s} {'x':>4s} {'area':>5s} {'driver':22s} {'duct':>4s} {'gap':>3s} | {'err':>5s} {'cut':>6s} {'hf':>5s} {'max':>6s} {'sens':>6s}")
    for k in sorted(best):
        r = best[k][1]
        print(f"{k[0]:6s} {k[1]:4.0f} {k[2]:4.0f} | {r['fc']:5.0f} {r['x']:4.0f} {r['area_cm2']:5.2f} {r['driver'][:22]:22s} {r['duct_mm']:4.0f} {r['gap_mm']:3.0f} | {r['err']:5.2f} {r['cut']:6.2f} {r['hf_cost_db']:5.2f} {r['max_spl']:6.1f} {r['sens']:6.1f}")


def stage2(part=None):
    """Every row x driver x drivers per port x duct x gap x bore x crossover at every angle (full_eval), worst
    over three compression-driver draws. `part` = "i/n" runs one share of the rows."""
    OUT.mkdir(parents=True, exist_ok=True)
    drivers = mn.load_drivers()
    picks = [p for p in cd_draws() if p[0] in ("nom", "long", "stiff")]
    allrows = list(rows().items())
    if part:
        i, n = (int(v) for v in part.split("/"))
        allrows = allrows[i::n]
    res = []
    t0 = time.time()
    names = ["LaVoce FSN041.00", "FaitalPRO 4FE44", "B&C Speakers 4NDF34", "FaitalPRO 3FE22"]
    for k, (rid, (tp, variant)) in enumerate(allrows):
        area = tp.throat_area
        horn = json.load(open(MID / "horns" / f"horn-{variant}.json"))
        ang, x = tp.ports["angle_deg"], tp.ports["x"]
        a_cm2 = tp.port_area * 1e4
        hfc = hf_cost(a_cm2, x, ang, variant)
        r_wall = sd.wall_at(sd.wall_profile(horn, ang), x)
        nds = (tp.n_ports,) if tp.n_ports == 2 else (2, 4)
        for nd in nds:
            # Two drivers on four ports: each driver spans the pair either side of its wall's centre line.
            off = 0.0
            if nd == 2 and tp.n_ports == 4:
                off = r_wall * math.sin(math.radians(min(ang, 90 - ang))) * 1e-3
            for dn in names:
                d = drivers[dn]
                if nd == 2 and tp.n_ports == 4 and off > d.radius - 8e-3:
                    continue  # the ports would not sit under the cone
                for duct in (8e-3, 14e-3):
                    for gap in GAPS:
                        br = sd.make_branch(d, tp, gap, duct, vb=sd.default_vb(d), end_scale=END_SCALE, n_drivers=nd, offset=off)
                        for bore in BORES:
                            terms = [replace(cd, bore_len=bore) for _, cd in picks]
                            for fc in (900.0, 1000.0, 1100.0, 1200.0, 1300.0, 1400.0):
                                ev = [cdterm.full_eval(tp, br, fc, t, per_octave=16.0) for t in terms]
                                res.append({
                                    "row": rid, "variant": variant, "x": x, "angle": ang, "n_ports": tp.n_ports, "n_drivers": nd, "area_cm2": a_cm2, "hf_cost_db": hfc, "r_wall_mm": r_wall,
                                    "driver": dn, "duct_mm": duct * 1e3, "gap_mm": gap * 1e3, "bore_mm": bore * 1e3, "fc": fc,
                                    "err": max(e["err_db"] for e in ev), "loss": -min(e["sum_loss_band_db"] for e in ev), "cut": min(e["thr_min_db"] for e in ev),
                                    "err_nom": ev[0]["err_db"], "loss_nom": -ev[0]["sum_loss_band_db"], "max_spl": min(e["max_spl_db"] for e in ev), "max_by": ev[0]["max_spl_by"],
                                    "sens": ev[0]["eff_sens_db"], "tilt": ev[0]["tilt_db"],
                                })
        print(f"{k + 1}/{len(allrows)} {rid} {time.time() - t0:.0f}s", flush=True)
    name = "stage2.json" if not part else f"stage2-{part.replace('/', 'of')}.json"
    json.dump({"draws": [n for n, _ in picks], "rows": res}, open(OUT / name, "w"))
    print("wrote", OUT / name, len(res))


def load2():
    d = []
    for p in sorted(glob.glob(str(OUT / "stage2-*of2.json"))) or [str(OUT / "stage2.json")]:
        d += json.load(open(p))["rows"]
    return d


def ok2(r, err=1.25, loss=1.0, cut=-1.5, hfc=1.0):
    return r["err"] <= err and r["loss"] <= loss and r["cut"] >= cut and (r["hf_cost_db"] != r["hf_cost_db"] or r["hf_cost_db"] <= hfc)


def summary2(variants=("base",), drivers=None):
    d = [r for r in load2() if r["variant"] in variants and (drivers is None or r["driver"] in drivers)]
    good = [r for r in d if ok2(r)]
    print(len(d), "designs,", len(good), "pass: sum within 1.25 dB, off-axis loss under 1 dB, cut above -1.5 dB, HF cost under 1 dB; worst of three compression drivers")
    best = {}
    for r in good:
        k = (r["variant"], r["angle"], r["n_drivers"], r["bore_mm"])
        s = (r["fc"], r["max_spl"] - r["err"])
        if k not in best or s > best[k][0]:
            best[k] = (s, r)
    print(f"{'horn':6s} {'ang':>4s} {'drv':>3s} {'bore':>4s} | {'fc':>5s} {'x':>4s} {'area':>5s} {'driver':20s} {'duct':>4s} {'gap':>3s} | {'err':>5s} {'loss':>5s} {'cut':>6s} {'hf':>5s} {'max':>6s} {'sens':>6s} {'tilt':>5s}")
    for k in sorted(best):
        r = best[k][1]
        print(f"{k[0]:6s} {k[1]:4.0f} {k[2]:3d} {k[3]:4.0f} | {r['fc']:5.0f} {r['x']:4.0f} {r['area_cm2']:5.2f} {r['driver'][:20]:20s} {r['duct_mm']:4.0f} {r['gap_mm']:3.0f} | {r['err']:5.2f} {r['loss']:5.2f} {r['cut']:6.2f} {r['hf_cost_db']:5.2f} {r['max_spl']:6.1f} {r['sens']:6.1f} {r['tilt']:5.1f}")
    return best


# --------------------------------------------------------------------------- real-geometry confirmation
REAL = {
    "A48": {"title": "Ports 48 mm from the throat", "main": ("final/alt.jsonl", "A-thin"), "dense": ("final/a-dense.jsonl", "A-thin"), "dense_base": ("final/a-dense.jsonl", "base-w40"), "patch": "base:a0-x48-10x10"},
    "S44": {"title": "Ports 44 mm from the throat", "main": ("round2/rows.jsonl", "S44-thin"), "dense": ("round2/dense.jsonl", "S44-thin"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": None},
    "S40": {"title": "Ports 40 mm from the throat", "main": ("round2/rows.jsonl", "S40-thin"), "dense": ("round2/dense.jsonl", "S40-thin"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": "base:a0-x40-10x10"},
    "S40d8": {"title": "Ports 40 mm from the throat, 8 mm ducts", "main": ("round2/rows.jsonl", "S40-d8"), "dense": ("round2/dense.jsonl", "S40-d8"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": "base:a0-x40-10x10"},
    "S40d18": {"title": "Ports 40 mm from the throat, 18 mm ducts", "main": ("round2/rows-b.jsonl", "S40-d18"), "dense": ("round2/dense-b.jsonl", "S40-d18"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": "base:a0-x40-10x10"},
    "S40d18g2": {"title": "Ports 40 mm, 18 mm ducts, 2 mm chambers", "main": ("round2/rows-b.jsonl", "S40-d18g2"), "dense": ("round2/dense-b.jsonl", "S40-d18g2"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": "base:a0-x40-10x10"},
    "S40g2": {"title": "Ports 40 mm, 14 mm ducts, 2 mm chambers", "main": ("round2/rows-g.jsonl", "S40-g2"), "dense": ("round2/dense-g.jsonl", "S40-g2"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": "base:a0-x40-10x10"},
    "P25": {"title": "Two ports per driver, 40 mm from the throat", "main": ("round2/rows-p.jsonl", "P25-thin"), "dense": ("round2/dense-p.jsonl", "P25-thin"), "dense_base": ("round2/dense.jsonl", "base-w40"), "patch": None},
}


def real_pair(key):
    """The real-geometry two-port of a confirmed layout and its unported baseline, both on the merged grid."""
    cfg = REAL[key]
    row = lambda ref: rm.rows_by_id(MID / ref[0])[ref[1]]  # noqa: E731
    real_row = rm.merge(row(cfg["main"]), row(cfg["dense"]))
    base_row = rm.merge(rm.rows_by_id(MID / "final" / "f1.jsonl")["base-w40"], row(cfg["dense_base"]))
    return real_row, base_row


def confirm(keys=None, n=24, drivers=("LaVoce FSN041.00", "FaitalPRO 4FE44", "B&C Speakers 4NDF34"), fcs=(900.0, 1000.0, 1100.0, 1200.0, 1300.0, 1400.0), bores=(18e-3, 6e-3)):
    """Each confirmed layout on its real-geometry solve, over `n` compression-driver draws."""
    OUT.mkdir(parents=True, exist_ok=True)
    drv = mn.load_drivers()
    cds = cdterm.ensemble(n)
    out = {}
    for key in keys or [k for k in REAL if (MID / REAL[k]["main"][0]).exists()]:
        try:
            real_row, base_row = real_pair(key)
        except KeyError:
            continue
        real, base = mn.TwoPort(real_row), mn.TwoPort(base_row)
        res = {"title": REAL[key]["title"], "port_area_one_cm2": real.port_area_one * 1e4, "cases": []}
        for dn in drivers:
            br = mn.MidBranch(drv[dn], n_drivers=2, vb=sd.default_vb(drv[dn]))
            m = hf.measures(real_row, base_row, extra=mn.solve(real, br, u_throat=1.0))
            hfb = {k: m["bands"][k]["axis_smooth_max"] for k in ("3-12k", "4-8k", "8-12k")} | {"narrow": m["bands"]["3-12k"]["axis_narrow_min"]}
            for bore in bores:
                ens = [replace(c, bore_len=bore) for c in cds]
                for fc in fcs:
                    ev = [cdterm.full_eval(real, br, fc, c, per_octave=None, throat_tp=real, baseline_tp=base) for c in ens]
                    # Below 3 kHz the network's branch notch decides; above it the lossless cavity rings on single
                    # grid points, which the third-octave figures in `hf` describe instead.
                    f = ev[0]["freqs"]
                    lo = [i for i, x in enumerate(f) if 500.0 <= x <= 3000.0]
                    hi = [i for i, x in enumerate(f) if fc <= x <= 3000.0]
                    err = [max(abs(e["dev_db"][i]) for i in lo) for e in ev]
                    cut = [min(e["thr_change_axis_db"][i] for i in hi) for e in ev]
                    loss = [-e["sum_loss_band_db"] for e in ev]
                    ok = [a <= 1.5 and b <= 1.0 for a, b in zip(err, loss)]
                    i_cut = min(hi, key=lambda i: ev[0]["thr_change_axis_db"][i])
                    res["cases"].append({"driver": dn, "bore_mm": bore * 1e3, "fc": fc, "err": cdterm.stats(err), "cut": cdterm.stats(cut), "loss": cdterm.stats(loss), "pass": sum(ok) / len(ok),
                                         "max_spl": cdterm.pct([e["max_spl_db"] for e in ev], 0.5), "sens": cdterm.pct([e["eff_sens_db"] for e in ev], 0.5), "tilt": cdterm.pct([e["tilt_db"] for e in ev], 0.5),
                                         "cut_hz": f[i_cut], "hf": hfb})
                    c = res["cases"][-1]
                    print(f"{key:8s} {dn.split()[-1]:9s} bore {bore * 1e3:2.0f} fc {fc:5.0f}: err {c['err']['median']:.2f} [{c['err']['p90']:.2f}]  cut {c['cut']['median']:.2f} @ {c['cut_hz']:.0f}  loss {c['loss']['median']:.2f} [{c['loss']['p90']:.2f}]  pass {c['pass']:.2f}  max {c['max_spl']:.1f} sens {c['sens']:.1f} tilt {c['tilt']:.1f}  hf {hfb['3-12k']:.2f} narrow {hfb['narrow']:.2f}", flush=True)
        out[key] = res
    json.dump(out, open(OUT / "confirm.json", "w"), indent=1)
    return out


def tolerance(row, driver, duct_mm, gap_mm, fc, bore_mm=18.0, n=200, seed=20261229):
    """How the numbers move with build and unit tolerances, on the network model: motor strength and moving
    mass +-8 %, suspension +-20 %, coil resistance +-5 %, chamber depth +-0.5 mm, duct +-1 mm, cup +-10 %,
    and a compression driver drawn from the ensemble. Each sample is equalised afresh, as a built unit would be;
    both midranges of a sample are identical."""
    import random

    rng = random.Random(seed)
    tp, _ = rows()[row]
    d0 = mn.load_drivers()[driver]
    cds = cdterm.ensemble(48)
    out = {"err": [], "loss": [], "cut": [], "max": [], "sens": []}
    u = lambda r: 1 + rng.uniform(-r, r)  # noqa: E731
    for _ in range(n):
        d = replace(d0, bl=d0.bl * u(0.08), mms=d0.mms * u(0.08), cms=d0.cms * u(0.20), re=d0.re * u(0.05))
        br = sd.make_branch(d, tp, gap_mm * 1e-3 + rng.uniform(-0.5e-3, 0.5e-3), duct_mm * 1e-3 + rng.uniform(-1e-3, 1e-3), vb=sd.default_vb(d0) * u(0.10), end_scale=END_SCALE)
        e = cdterm.full_eval(tp, br, fc, replace(rng.choice(cds), bore_len=bore_mm * 1e-3), per_octave=24.0)
        out["err"].append(e["err_db"]); out["loss"].append(-e["sum_loss_band_db"]); out["cut"].append(e["thr_min_db"]); out["max"].append(e["max_spl_db"]); out["sens"].append(e["eff_sens_db"])
    return {k: cdterm.stats(v) for k, v in out.items()} | {"n": n}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if cmd == "stage2":
        stage2(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        {"stage1": stage1, "summary": summary, "summary2": summary2, "confirm": confirm}[cmd]()
