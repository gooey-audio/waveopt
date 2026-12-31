#!/usr/bin/env python3
"""Other midrange drivers in the recommended mid-entry design, without new solves.

The horn, the ports (two on the side walls, 48 mm from the throat), the ducts and the crossover stay as
solved for the report; only the driver in the network changes.

  real    the real-geometry solve of the design: 14 mm duct and a 3 mm chamber under a 56 cm² cone.
          Right for 4 in drivers; for other cone areas the chamber in the mesh is the wrong size.
  lumped  the patch solve plus a modelled duct and a 3 mm chamber under this driver's own cone.
          Any size, but it is the network model alone (it read 0.2 to 0.3 dB kinder than the real
          geometry on the original design).

    python3 tools/acoustic-probes/studies/2026-12-29-driver-swap/study.py [--extra more-drivers.json] [--fc 900] [--out swap.json]
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # tools/acoustic-probes, for the `probes` library
from probes import midnet as mn  # noqa: E402
from probes import midruns as rm  # noqa: E402
from probes import midsystem as sd  # noqa: E402
from probes.paths import DRIVERS  # noqa: E402

TERMS = ("d0", "d14", "d26", "rhoc")
GAP = 3e-3  # chamber depth under the cone (m)


def raw_drivers(path):
    data = json.load(open(path))
    return {d["name"]: d for d in (data["drivers"] if isinstance(data, dict) else data)}


def score(tp, br, fc, **kw):
    """Worst case over the four throat terminations, levels with the bore as printed."""
    ev = {t: sd.full_eval(tp, br, fc, t, per_octave=None, **kw) for t in TERMS}
    e = ev["d26"]
    return {
        "err_db": max(v["err_db"] for v in ev.values()),
        "err_d26_db": e["err_db"],
        "thr_db": min(v["thr_min_db"] for v in ev.values()),
        "thr_hz": min(ev.values(), key=lambda v: v["thr_min_db"])["thr_min_hz"],
        "loss_db": -min(v["sum_loss_band_db"] for v in ev.values()),
        "sens_db": e["eff_sens_db"],
        "eq_db": e["tilt_db"],
        "max_db": e["max_spl_db"],
        "max_by": e["max_spl_by"],
        "max_xmax_db": e["max_xmax_db"],
        "max_port_db": e["max_port_db"],
        "max_power_db": e["max_power_db"],
        "volts_100": e["volts_max_at_level"],
        "x_100_mm": e["x_peak_mm_at_level"],
        "z_min_ohm": e["z_in_min_ohm"],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extra", action="append", default=[], help="more drivers, same schema as drivers.json")
    ap.add_argument("--fc", type=float, default=900.0)
    ap.add_argument("--vb", type=float, help="rear cup per driver, litres (default by cone area)")
    ap.add_argument("--out")
    args = ap.parse_args()

    drivers = mn.load_drivers()
    raw = raw_drivers(DRIVERS)
    for p in args.extra:
        drivers.update(mn.load_drivers(p))
        raw.update(raw_drivers(p))

    cfg = rm.DESIGNS["A"]
    c = json.load(open(rm.MID / "design" / "candidates.json"))["candidates"][cfg["cand"]]
    f1 = rm.rows_by_id(rm.FINAL / "f1.jsonl")
    real = mn.TwoPort(rm.merge(rm.row_of(cfg["real"]), rm.row_of(cfg["dense"])))
    base = mn.TwoPort(rm.merge(f1["base-w40"], rm.row_of(cfg["dense_base"])))
    patch = mn.resample(mn.TwoPort(rm.row_of(cfg["patch"])), freqs=real.freqs)
    cone_mesh = real.mid_area / 2

    rows = []
    for name, d in drivers.items():
        if d.placeholder:
            continue
        vb = args.vb * 1e-3 if args.vb else sd.default_vb(d)
        r = {"name": name, "sd_cm2": d.sd * 1e4, "bl": d.bl, "qes": d.qes, "fs": d.fs, "mms_g": d.mms * 1e3, "vb_l": vb * 1e3,
             "nominal_ohm": raw[name].get("nominal_ohm"), "frame_mm": raw[name].get("frame_mm"), "depth_mm": raw[name].get("depth_mm"), "closed_back": raw[name].get("closed_back"),
             "fits_mesh": abs(d.sd / cone_mesh - 1) <= 0.15}
        # In its rear cup: resonance and Q, which set how far down the midrange reaches.
        k_box = mn.RHO * mn.C0**2 * d.sd**2 / vb
        fb = math.sqrt((1 / d.cms + k_box) / d.mms) / (2 * math.pi)
        r["f_box"] = fb
        r["q_box"] = d.qts * fb / d.fs
        r["real"] = score(real, mn.MidBranch(d, n_drivers=2, vb=vb), args.fc, throat_tp=real, baseline_tp=base)
        r["lumped"] = score(patch, mn.MidBranch(d, n_drivers=2, vb=vb, vfc=GAP * d.sd, duct_len=c["duct_len_m"], end_len=c["end_len_m"]), args.fc)
        rows.append(r)

    rows.sort(key=lambda r: (not r["fits_mesh"], r["real" if r["fits_mesh"] else "lumped"]["err_db"]))
    hdr = f"{'driver':36s} {'Sd':>4s} {'Bl':>5s} {'Qes':>5s} {'fbox':>5s} {'Qbox':>5s} | {'sum±':>5s} {'cut':>6s} {'@Hz':>5s} {'loss':>5s} {'sens':>6s} {'EQ':>5s} {'max':>6s} {'by':>5s} {'V@100':>6s} {'Zmin':>5s}"
    for kind in ("real", "lumped"):
        print(f"\n{kind} geometry, crossover {args.fc:.0f} Hz" + ("  (* cone area within 15 % of the meshed cone)" if kind == "real" else "  (3 mm chamber under each driver's own cone)"))
        print(hdr)
        for r in rows:
            s = r[kind]
            star = "*" if r["fits_mesh"] else " "
            print(f"{(star + r['name'])[:36]:36s} {r['sd_cm2']:4.0f} {r['bl']:5.1f} {r['qes']:5.2f} {r['f_box']:5.0f} {r['q_box']:5.2f} | {s['err_db']:5.2f} {s['thr_db']:6.2f} {s['thr_hz']:5.0f} {s['loss_db']:5.2f} {s['sens_db']:6.1f} {s['eq_db']:5.1f} {s['max_db']:6.1f} {s['max_by']:>5s} {s['volts_100']:6.2f} {s['z_min_ohm']:5.1f}")
    if args.out:
        json.dump({"fc_hz": args.fc, "note": "worst case over rigid, 14 mm, 26 mm and absorbing throat; levels with the 26 mm bore", "rows": rows}, open(args.out, "w"), indent=1)
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
