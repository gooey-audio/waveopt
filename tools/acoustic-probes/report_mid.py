#!/usr/bin/env python3
"""Design report of the mid-entry study: reads runs/probes/mid/, writes one HTML page.

    python3 tools/acoustic-probes/report_mid.py [--out runs/probes/mid/report.html] [--only design|response|why|options|trust] [--numbers]

The designs are re-evaluated here from the final real-geometry rows
(`runs/probes/mid/final/`), so the charts show solved numbers, not the search's
predictions. Trend charts come from the two studies' own tables
(`design/map.json`, `hf/summary.json`). Texts are in `report-mid-text.json`;
`--numbers` prints every number they quote.
"""

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

import midnet as mn  # noqa: E402
import study_design as sd  # noqa: E402
import study_hf as hf  # noqa: E402
from report import SCRIPT, STYLE, W, Frame, esc, figure, fmt_tick, hz, nice_ticks, scatter_chart, table  # noqa: E402

MID = ROOT / "runs" / "probes" / "mid"
FINAL = MID / "final"
C1, C2, C3, C4 = "var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)"
BORE = {"d0": "No bore (as solved)", "d14": "Bore shortened to 6 mm", "d26": "Bore as printed, 18 mm", "rhoc": "Absorbing throat"}

# The designs solved on real geometry with their true chambers. `cand` is the entry of candidates.json,
# `plane` the principal plane the drivers sit in, `fc` the crossover the report evaluates.
DESIGNS = {
    "A": {"cand": "A", "plane": "h", "fc": 900.0, "real": ("alt.jsonl", "A-thin"), "dense": ("a-dense.jsonl", "A-thin"), "dense_base": ("a-dense.jsonl", "base-w40"), "patch": ("a-patch.jsonl", "A-patch"),
          "conv": {"std": ("a-conv-std.jsonl", "A-thin"), "h22": ("a-conv-h22.jsonl", "A-thin-h22"), "fine": ("a-conv-fine2.jsonl", "A-12-12"), "base": ("a-conv-std.jsonl", "base-w40"), "base_fine": ("a-conv-fine.jsonl", "base-w40")}},
    "R1": {"cand": "R1", "plane": "v", "fc": 1000.0, "real": ("f1.jsonl", "R1-thin"), "dense": ("dense.jsonl", "R1-thin"), "dense_base": ("dense.jsonl", "base-w40"), "patch": ("f1.jsonl", "R1-patch"),
           "conv": {"std": ("conv-std.jsonl", "R1-thin"), "h22": ("conv-h22.jsonl", "R1-thin-h22"), "fine": ("conv-fine.jsonl", "R1-thin"), "base": ("conv-std.jsonl", "base-w40"), "base_fine": ("conv-fine.jsonl", "base-w40")}},
}
LEAD, COMPACT = "A", "R1"

EXTRA_STYLE = """
.probe h3{font:600 14px/1.3 var(--font-sans,system-ui);margin:22px 0 6px;color:var(--ink)}
.probe ul{font:14px/1.5 var(--font-sans,system-ui);margin:0 0 12px;padding-left:20px;color:var(--ink2);max-width:66ch}
.probe li{margin:0 0 4px}
.probe li b{color:var(--ink);font-weight:600}
.probe a{color:var(--c1)}
.probe table{margin-bottom:16px}
.probe td.l,.probe th.l{text-align:left}
.probe td{vertical-align:top}
.head h1{font:600 21px/1.25 var(--font-sans,system-ui);margin:0 0 4px;color:var(--ink)}
.head p{font:13px/1.5 var(--font-sans,system-ui);margin:0 0 24px;color:var(--ink2)}
"""


# ---------------------------------------------------------------- data
_ROWS = {}


def rows_by_id(path):
    path = str(path)
    if path not in _ROWS:
        _ROWS[path] = {r["id"]: r for r in mn.load_rows(path)}
    return _ROWS[path]


def row_of(ref):
    return rows_by_id(FINAL / ref[0])[ref[1]]


def merge(a, b):
    """Two rows of the same job solved on different frequency grids, as one row."""
    pick = sorted([(f, 0, i) for i, f in enumerate(a["freqs"])] + [(f, 1, i) for i, f in enumerate(b["freqs"])])
    src = (a, b)
    out = json.loads(json.dumps(a))
    out["freqs"] = [p[0] for p in pick]
    for d in a["field"]:
        for pl in ("h", "v"):
            out["field"][d][pl] = [src[s]["field"][d][pl][i] for _, s, i in pick]
    for x in a["z"]:
        for y in a["z"][x]:
            out["z"][x][y] = [src[s]["z"][x][y][i] for _, s, i in pick]
    for d in a.get("power", {}):
        out["power"][d] = [src[s]["power"][d][i] for _, s, i in pick]
    return out


def band(f, y, lo, hi):
    return [v for x, v in zip(f, y) if lo <= x <= hi]


def at(f, y, x):
    i = min(range(len(f)), key=lambda k: abs(math.log(f[k] / x)))
    return y[i]


def port_null(pre, term):
    """First null of the ports' own on-axis response through the horn (no driver) above 1.1 kHz, for a throat
    termination: (frequency, depth below the 0.7 to 1.2 kHz mean)."""
    y = pre.y(term)
    lev = []
    for i, f in enumerate(pre.f):
        g = pre.hm[i] - pre.ht[i] * y[i] * pre.ztm[i] / (1 + pre.ztt[i] * y[i])
        lev.append(mn.db(abs(g) / (mn.RHO * f / pre.tp.radius)))
    ref = sum(band(pre.f, lev, 700, 1200)) / len(band(pre.f, lev, 700, 1200))
    idx = [i for i, f in enumerate(pre.f) if 1100 <= f <= 5000]
    for i in idx[1:-1]:
        if lev[i] < lev[i - 1] and lev[i] <= lev[i + 1] and lev[i] < ref - 8:
            return pre.f[i], lev[i] - ref
    i = min(idx, key=lambda k: lev[k])
    return pre.f[i], lev[i] - ref


def design_data(key, cands, drivers, full=True):
    """One design on real geometry: the two-ports, the branches and the system under each throat termination."""
    cfg = DESIGNS[key]
    c = cands[cfg["cand"]]
    drv = drivers[c["driver"]]
    f1 = rows_by_id(FINAL / "f1.jsonl")
    real_row, base_row = merge(row_of(cfg["real"]), row_of(cfg["dense"])), merge(f1["base-w40"], row_of(cfg["dense_base"]))
    real, base = mn.TwoPort(real_row), mn.TwoPort(base_row)
    patch_src = mn.TwoPort(row_of(cfg["patch"]))
    patch = mn.resample(patch_src, freqs=real.freqs)
    br_real = mn.MidBranch(drv, n_drivers=2, vb=c["vb_m3"])
    br_l = mn.MidBranch(drv, n_drivers=c["n_drivers"], vb=c["vb_m3"], vfc=c["vfc_m3"], duct_len=c["duct_len_m"], end_len=c["end_len_m"], r_extra=c["r_extra_pa_s_m3"])
    fc = cfg["fc"]
    d = {"key": key, "cfg": cfg, "c": c, "driver": drv, "fc": fc, "real": real, "base": base, "patch": patch, "real_row": real_row, "base_row": base_row, "br_real": br_real, "br_l": br_l}
    d["ev_real"] = {t: sd.full_eval(real, br_real, fc, t, per_octave=None, throat_tp=real, baseline_tp=base) for t in sd.TERMS}
    d["ev_lump"] = {t: sd.full_eval(patch, br_l, fc, t, per_octave=None) for t in sd.TERMS}
    d["hf"] = hf.measures(real_row, base_row, extra=mn.solve(real, br_real, u_throat=1.0))
    # What sits behind the throat plane: the sum, the cut and the midrange's reflection null against bore length.
    d["bore"] = []
    pre = sd.Pre(patch_src, 48)
    for mm_ in (0, 14, 26, 32, 38, 44):
        t = f"d{mm_}"
        e9 = sd.full_eval(real, br_real, 900.0, t, per_octave=None, throat_tp=real, baseline_tp=base)
        e10 = sd.full_eval(real, br_real, 1000.0, t, per_octave=None, throat_tp=real, baseline_tp=base)
        null_hz, null_db = port_null(pre, t)
        d["bore"].append({"mm": mm_, "err900": e9["err_db"], "err1000": e10["err_db"], "thr": e9["thr_min_db"], "loss900": -e9["sum_loss_band_db"], "loss1000": -e10["sum_loss_band_db"], "null_hz": null_hz, "null_db": null_db,
                          "max900": e9["max_spl_db"], "sens900": e9["eff_sens_db"]})
    if not full:
        return d
    # What the ports take from the compression driver, bore as printed: narrow and third-octave smoothed.
    term = sd.termination("d26", real.throat_area)
    thr = mn.solve(real, br_real, u_throat=1.0, termination=term)
    ref = mn.solve(base, None, u_throat=1.0, termination=term)
    pw, pb = [abs(x) ** 2 for x in thr.axis()], [abs(x) ** 2 for x in ref.axis()]
    sw, sb = hf.smooth(real.freqs, pw), hf.smooth(real.freqs, pb)
    d["thr_narrow"] = [10 * math.log10(a / b) for a, b in zip(pw, pb)]
    d["thr_smooth"] = [10 * math.log10(a / b) for a, b in zip(sw, sb)]
    ev = d["ev_real"]["d26"]
    ang = ev["angles"]
    d["bw_sum"] = [[mn.beamwidth(ev[k][i], ang) for i in range(len(real.freqs))] for k in ("sum_h_db", "sum_v_db")]
    d["bw_ref"] = [[mn.beamwidth([mn.db(abs(x)) for x in ref.p[pl][i]], ang) for i in range(len(real.freqs))] for pl in ("h", "v")]
    # The midrange way alone.
    d["sens_real"] = [mn.spl_db(p, real.radius) for p in mn.solve(real, br_real, v_mid=2.83).axis()]
    d["sens_lump"] = [mn.spl_db(p, patch.radius) for p in mn.solve(patch, br_l, v_mid=2.83).axis()]
    ref_tp, ref_br = mn.baffle_reference(br_l, real.freqs)
    d["sens_baffle"] = [mn.spl_db(p, ref_tp.radius) for p in mn.solve(ref_tp, ref_br, v_mid=2.83).axis()]
    d["limit"] = mn.max_spl(patch, br_l)
    wd = mn.way_delays(patch, br_l, termination=term)
    idx = [k for k, x in enumerate(real.freqs) if 0.8 * fc <= x <= 1.25 * fc]
    d["lag_mm"] = sum(wd["mid"][k] - wd["throat"][k] for k in idx) / len(idx) * 1e3
    fine = mn.resample(patch_src, 24)
    d["hd"] = {}
    for n in (2, 3):
        rt, rb = mn.baffle_reference(br_l, fine.freqs, n=n)
        r = mn.harmonic_change(fine, br_l, rt, rb, n=n)
        d["hd"][n] = (r["freqs"], r["delta_db"])
    # Mesh checks.
    cv = cfg["conv"]

    def curves(row, b):
        tp, bt = mn.TwoPort(row), mn.TwoPort(b)
        return mn.solve(tp, br_real, v_mid=2.83).axis_db(), mn.throat_change(tp, br_real, baseline=bt)["axis_db"], mn.solve(bt, None, u_throat=1.0).axis_db()

    std, h22, fin, b0, b1 = row_of(cv["std"]), row_of(cv["h22"]), row_of(cv["fine"]), row_of(cv["base"]), row_of(cv["base_fine"])
    d["conv"] = {"f": std["freqs"], "std": curves(std, b0), "h22": curves(h22, b0), "fine": curves(fin, b1), "areas": (std["port_area_m2"] / 2 * 1e4, fin["port_area_m2"] / 2 * 1e4),
                 "n": (std["unknowns"], h22["unknowns"], fin["unknowns"]), "nb": (b0["unknowns"], b1["unknowns"])}
    return d


def load_all():
    drivers = mn.load_drivers()
    d = {"drivers": drivers}
    d["cands"] = json.loads((MID / "design" / "candidates.json").read_text())["candidates"]
    d["map"] = json.loads((MID / "design" / "map.json").read_text())
    d["robust"] = json.loads((MID / "design" / "robust.json").read_text())
    d["hfs"] = json.loads((MID / "hf" / "summary.json").read_text())
    d["horn"] = json.loads((MID / "horn.json").read_text())
    d["confirm"] = json.loads((MID / "design" / "confirm-summary.json").read_text())
    d["lead"] = design_data(LEAD, d["cands"], drivers)
    d["compact"] = design_data(COMPACT, d["cands"], drivers, full=False)
    # The higher-crossover alternative, undamped, on the 64-point grid.
    cb = d["cands"]["B"]
    tp = mn.TwoPort(rows_by_id(FINAL / "alt.jsonl")["B-thin"])
    b64 = mn.TwoPort(rows_by_id(FINAL / "f1.jsonl")["base-w40"])
    br = mn.MidBranch(drivers[cb["driver"]], n_drivers=2, vb=cb["vb_m3"])
    d["b"] = {t: sd.full_eval(tp, br, cb["fc_hz"], t, per_octave=None, throat_tp=tp, baseline_tp=b64) for t in ("d0", "d14", "d26")}
    d["b_hf"] = hf.measures(rows_by_id(FINAL / "alt.jsonl")["B-thin"], rows_by_id(FINAL / "f1.jsonl")["base-w40"], extra=mn.solve(tp, br, u_throat=1.0))
    # The reflection null of every 12 × 12 port position on the top wall, found the same way as in the bore table.
    maprows = rows_by_id(MID / "design" / "map1.jsonl")
    d["nulls"] = []
    for rid in sorted((r for r in maprows if r.startswith("a90-") and r.endswith("-12x12")), key=lambda r: maprows[r]["ports"]["x"]):
        pr = sd.Pre(mn.TwoPort(maprows[rid]), 48)
        d["nulls"].append({"x": maprows[rid]["ports"]["x"], **{t: port_null(pr, t)[0] for t in ("d0", "d14", "d26")}})
    ledger = {}
    for line in (MID / "cpu-ledger.jsonl").read_text().splitlines():
        v = json.loads(line)
        a = ledger.setdefault(v["study"], [0, 0.0])
        a[0] += 1
        a[1] += v["core_seconds"]
    d["ledger"] = ledger
    return d


# ---------------------------------------------------------------- charts
_CLIP = [0]


def lines(title, sub, series, xlabel, unit, yrange, xticks, height=250, xlog=True, zero=None, xunit="Hz", dots=False):
    """series: [(name, colour, xs, ys)], all on the same xs. Curves are clipped to the frame, not clamped."""
    xs = series[0][2]
    f = Frame(xs[0], xs[-1], yrange[0], yrange[1], height, xlog=xlog)
    ax, _ = f.axes(xticks, nice_ticks(*yrange), xlabel, unit, xfmt=hz if xlog else fmt_tick, zero=zero)
    _CLIP[0] += 1
    cid = f"clip{_CLIP[0]}"
    o = [f'<clipPath id="{cid}"><rect x="{f.l}" y="{f.t}" width="{f.r-f.l}" height="{f.b-f.t}"/></clipPath>', ax]
    lo, hi = yrange[0] - 5 * (yrange[1] - yrange[0]), yrange[1] + 5 * (yrange[1] - yrange[0])
    for name, colour, x, y in series:
        pts = " ".join(f"{f.px(a):.1f},{f.py(min(max(b, lo), hi)):.1f}" for a, b in zip(x, y))
        o.append(f'<polyline clip-path="url(#{cid})" points="{pts}" fill="none" stroke="{colour}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
        if dots:
            for a, b in zip(x, y):
                if yrange[0] <= b <= yrange[1]:
                    o.append(f'<circle cx="{f.px(a):.1f}" cy="{f.py(b):.1f}" r="3" fill="{colour}" stroke="var(--surf)" stroke-width="1"/>')
    o.append(f'<line class="cross" x1="0" x2="0" y1="{f.t}" y2="{f.b}" stroke="var(--ink2)" stroke-width="1" style="display:none"/>')
    o.append(f'<rect x="{f.l}" y="{f.t}" width="{f.r-f.l}" height="{f.b-f.t}" fill="transparent"/>')
    meta = f.meta("line", unit=unit, xfmt=f"% {xunit}", series=[{"name": n, "color": c, "x": [round(v, 1) for v in x], "y": [round(v, 2) for v in y]} for n, c, x, y in series])
    legend = [(n, c, False) for n, c, _, _ in series] if len(series) > 1 else []
    return figure(title, sub, legend, "".join(o), meta, height)


def line_chart(title, sub, series, xlabel, unit, yrange, xticks, height=250, zero=None):
    return lines(title, sub, series, xlabel, unit, yrange, xticks, height, True, zero)


def xy_chart(title, sub, series, xlabel, unit, yrange, xticks, height=250, xunit="mm", zero=None):
    return lines(title, sub, series, xlabel, unit, yrange, xticks, height, False, zero, xunit, dots=True)


def cut(f, ys, lo, hi):
    keep = [i for i, x in enumerate(f) if lo <= x <= hi]
    return [f[i] for i in keep], [[y[i] for i in keep] for y in ys]


def html_table(head, rows, left=1):
    """Cells are HTML already. The first `left` columns are left-aligned."""
    h = "".join(f'<th{" class=l" if i < left else ""}>{c}</th>' for i, c in enumerate(head))
    b = "".join("<tr>" + "".join(f'<td{" class=l" if i < left else ""}>{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def hole_mm(tp):
    return 2 * math.sqrt(tp.port_area_one / math.pi) * 1e3


def short(drv):
    return drv.name.split()[-1]


def drawing(d, horn):
    """Half section in the plane the drivers sit in: horn, bore, compression driver, pad, port and midrange driver."""
    pk, plane = d["c"]["packaging"], d["cfg"]["plane"]
    wall = [tuple(p) for p in horn["wall_" + plane]]
    al = math.radians(pk["pad_angle_deg_from_axis"])
    u, n = (math.cos(al), math.sin(al)), (-math.sin(al), math.cos(al))
    zc, rc, frame, depth = pk["cone_centre_z_mm_from_throat"], pk["cone_centre_r_mm_from_axis"], pk["frame_mm"], pk["depth_mm"]
    zp = pk["port_z_mm_from_throat"]
    rw = sd.wall_at(wall, zp)
    duct = d["c"]["duct_len_m"] * 1e3
    gap0 = -((zp - zc) * n[0] + (rw - rc) * n[1])
    # The pad is raised until the duct has its design length.
    zc, rc = zc + (duct - gap0) * n[0], rc + (duct - gap0) * n[1]
    pt = lambda a, b: (zc + a * u[0] + b * n[0], rc + a * u[1] + b * n[1])  # noqa: E731  along the pad, out from it
    sp = (zp - zc) * u[0] + (rw - rc) * u[1]
    cone_r = math.sqrt(d["driver"].sd / math.pi) * 1e3
    hole = 0.5 * hole_mm(d["real"])
    r_top = max(wall[-1][1] + 16, pt(0.5 * frame, 0)[1], pt(-0.3 * frame, depth)[1], pt(0.3 * frame, depth)[1]) + 6
    zmin, zmax, rmin = -88.0, 112.0, -22.0
    s = min(3.3, (W - 32) / (zmax - zmin), 620 / (r_top - rmin))
    height = int((r_top - rmin) * s) + 8
    X = lambda z: 16 + (z - zmin) * s  # noqa: E731
    Y = lambda r: 4 + (r_top - r) * s  # noqa: E731
    P = lambda pts: " ".join(f"{X(z):.1f},{Y(r):.1f}" for z, r in pts)  # noqa: E731
    outer = sorted([tuple(p) for p in horn["outer_" + plane] if not (abs(p[0] - wall[-1][0]) < 1e-6 and abs(p[1] - wall[-1][1]) < 1e-6) and p[1] > 30], key=lambda p: (-p[0], -p[1]))
    body = [(-18.0, 12.7), (0.0, 12.7)] + wall + outer + [(-18.0, 12.7)]
    o = [f'<polygon points="{P(body)}" fill="var(--ink2)" fill-opacity="0.16" stroke="var(--ink2)" stroke-width="1"/>']
    # The pad block: between the inner wall and the pad plane, under the frame.
    z_a, z_b = pt(-0.5 * frame, 0)[0], pt(0.5 * frame, 0)[0]
    block = [pt(-0.5 * frame, 0), pt(0.5 * frame, 0)] + [(z, r) for z, r in reversed([w for w in wall if z_a <= w[0] <= z_b])]
    o.append(f'<polygon points="{P(block)}" fill="{C3}" fill-opacity="0.28" stroke="{C3}" stroke-width="1"/>')
    port = [(zp - hole * u[0], rw - hole * u[1]), (zp + hole * u[0], rw + hole * u[1]), (zp + hole * u[0] + duct * n[0], rw + hole * u[1] + duct * n[1]), (zp - hole * u[0] + duct * n[0], rw - hole * u[1] + duct * n[1])]
    o.append(f'<polygon points="{P(port)}" fill="var(--surf)" stroke="var(--ink)" stroke-width="1.2"/>')
    # Midrange driver: flange on the pad, basket tapering to the magnet; the cone 3 mm off the pad.
    o.append(f'<polygon points="{P([pt(-0.4 * frame, 0), pt(0.4 * frame, 0), pt(0.3 * frame, depth), pt(-0.3 * frame, depth)])}" fill="{C1}" fill-opacity="0.18" stroke="{C1}" stroke-width="1.5"/>')
    o.append(f'<polyline points="{P([pt(-0.5 * frame, 0), pt(0.5 * frame, 0)])}" fill="none" stroke="{C1}" stroke-width="3" stroke-linecap="round"/>')
    o.append(f'<polyline points="{P([pt(-cone_r, 3), pt(cone_r, 3)])}" fill="none" stroke="{C1}" stroke-width="1.5" stroke-dasharray="4 3"/>')
    # Compression driver and the axis.
    o.append(f'<rect x="{X(-80):.1f}" y="{Y(60):.1f}" width="{62 * s:.1f}" height="{60 * s:.1f}" fill="none" stroke="var(--ink2)" stroke-width="1.5"/>')
    o.append(f'<line x1="{X(zmin):.1f}" x2="{X(zmax):.1f}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="var(--ink2)" stroke-width="1" stroke-dasharray="10 3 2 3"/>')
    yd = Y(-9)
    for za, zb, text in ((-18, 0, "18"), (0, zp, f"{zp:.0f} mm to the port")):
        o.append(f'<line x1="{X(za):.1f}" x2="{X(zb):.1f}" y1="{yd:.1f}" y2="{yd:.1f}" stroke="var(--ink)" stroke-width="1"/>')
        for z in (za, zb):
            o.append(f'<line x1="{X(z):.1f}" x2="{X(z):.1f}" y1="{yd-4:.1f}" y2="{yd+4:.1f}" stroke="var(--ink)" stroke-width="1"/>')
        o.append(f'<text x="{(X(za)+X(zb))/2:.1f}" y="{yd+15:.1f}" text-anchor="middle" class="lab">{esc(text)}</text>')
    o.append(f'<line x1="{X(zp):.1f}" x2="{X(zp):.1f}" y1="{Y(rw):.1f}" y2="{yd:.1f}" stroke="var(--ink2)" stroke-width="1" stroke-dasharray="2 3"/>')
    o.append(f'<line x1="{X(0):.1f}" x2="{X(0):.1f}" y1="{Y(12.7):.1f}" y2="{yd:.1f}" stroke="var(--ink2)" stroke-width="1" stroke-dasharray="2 3"/>')

    def label(z, r, text, anchor="start", dx=0, dy=0):
        o.append(f'<text x="{X(z)+dx:.1f}" y="{Y(r)+dy:.1f}" text-anchor="{anchor}" class="lab" stroke="var(--surf)" stroke-width="3" paint-order="stroke">{esc(text)}</text>')

    def leader(a, b):
        o.append(f'<line x1="{X(a[0]):.1f}" y1="{Y(a[1]):.1f}" x2="{X(b[0]):.1f}" y2="{Y(b[1]):.1f}" stroke="var(--ink2)" stroke-width="1"/>')

    label(-49, 30, "DE250-8", "middle")
    label(-9, 12.7, "bore", "middle", dy=-5)
    m = pt(0, 0.60 * depth)
    label(m[0], m[1], short(d["driver"]), "middle", dy=-4)
    label(m[0], m[1], "cone 3 mm off the pad", "middle", dy=11)
    # Labels for the port and the pad sit in the air inside the horn, with leaders.
    a1 = (zp + 9, 0.72 * rw)
    leader((zp + 1.5, rw - 1.5), a1)
    label(a1[0] + 1, a1[1], f"{2 * hole:.0f} mm port, {duct:.0f} mm long", "start", dy=4)
    blk = pt(0.40 * frame, -3.0)
    a2 = (blk[0] + 7, sd.wall_at(wall, blk[0] + 7) - 16)
    leader(blk, a2)
    label(a2[0] + 1, a2[1], f"pad block, flat at {pk['pad_angle_deg_from_axis']:.0f}°", "start", dy=4)
    label(wall[-1][0] - 2, 0.16 * wall[-1][1], "mouth", "end", dy=4)
    label(8, 0, "axis: the other half mirrors this one", "start", dy=-5)
    name = "Horizontal plane (a side wall)" if plane == "h" else "Vertical plane (the top wall)"
    return (
        f'<figure><figcaption>Half section through the horn where a midrange sits</figcaption><div class="sub">{name}, to scale. Grey: the horn as printed, with its 18 mm bore. '
        f"Yellow: the pad block under the driver; it replaces the present outer shell there. The driver's basket overlaps the rim of the rear plate, which needs a flat on each midrange side.</div>"
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-label="Half section of the recommended build">{"".join(o)}</svg></figure>'
    )


# ---------------------------------------------------------------- sections
def design_section(g, text):
    d = g["lead"]
    f = d["real"].freqs
    ev, lu = d["ev_real"], d["ev_lump"]
    c, pk, fc = d["c"], d["c"]["packaging"], d["fc"]
    side = d["cfg"]["plane"] == "h"
    o = [drawing(d, g["horn"])]
    raised = c["duct_len_m"] * 1e3 - pk["duct_at_port_min_mm"]
    o.append("<h3>What to build</h3>")
    o.append(html_table(["Part", "Value"], left=2, rows=[
        ["Midrange drivers", f"2 × {esc(d['driver'].name)} (8 Ω), in parallel, one on each {'side wall' if side else 'of the top and bottom walls'}"],
        ["Rear cup", f"{c['vb_m3'] * 1e3:.1f} l sealed, each"],
        ["Port", f"one per driver, {hole_mm(d['real']):.0f} mm round ({d['real'].port_area_one * 1e4:.1f} cm²), centre {pk['port_z_mm_from_throat']:.0f} mm from the throat plane along the axis, on the wall's centre line"],
        ["Duct through the wall", f"{c['duct_len_m'] * 1e3:.0f} mm, straight"],
        ["Front chamber", f"{d['real'].chamber_volume * 1e6:.0f} cm³ each: a 3 mm gap under the whole cone, so the cone's cavity needs a shaped filler"],
        ["Pad", f"flat, {pk['pad_angle_deg_from_axis']:.0f}° to the axis, raised {raised:.0f} mm off the closest fit so the duct is {c['duct_len_m'] * 1e3:.0f} mm long; cone centre about {pk['cone_centre_z_mm_from_throat'] - raised * math.sin(math.radians(pk['pad_angle_deg_from_axis'])):.0f} mm from the throat plane and "
                f"{pk['cone_centre_r_mm_from_axis'] + raised * math.cos(math.radians(pk['pad_angle_deg_from_axis'])):.0f} mm from the axis"],
        ["Crossover", f"fourth-order Linkwitz–Riley at {fc:.0f} Hz, midrange high-passed at 500 Hz, compression driver delayed by {d['lag_mm']:.0f} mm ({d['lag_mm'] / 343:.2f} ms)"],
        ["Compression driver", f"B&amp;C DE250-8 on the horn as printed; its two bolts on the {'vertical' if side else 'horizontal'} axis, clear of the midranges"],
    ]))
    hb = d["hf"]["bands"]
    lim = d["limit"]["limit"]
    o.append("<h3>Predicted performance</h3>")
    o.append(html_table(["Quantity", "Real-geometry solve", "Network model"], [
        ["Sum within, 500 Hz to 4.5 kHz: bore as printed", f"{ev['d26']['err_db']:.1f} dB", f"{lu['d26']['err_db']:.1f} dB"],
        ["Same: bore shortened to 6 mm / no bore / absorbing throat", f"{ev['d14']['err_db']:.1f} / {ev['d0']['err_db']:.1f} / {ev['rhoc']['err_db']:.1f} dB", f"{lu['d14']['err_db']:.1f} / {lu['d0']['err_db']:.1f} / {lu['rhoc']['err_db']:.1f} dB"],
        ["Deepest cut in the compression driver's response, to 4.5 kHz", f"{ev['d26']['thr_min_db']:.1f} dB at {ev['d26']['thr_min_hz'] / 1000:.2f} kHz", f"{lu['d26']['thr_min_db']:.1f} dB"],
        ["Same response, third-octave average: 4 to 8 kHz / 8 to 12 kHz", f"{hb['4-8k']['axis_smooth_max']:.1f} / {hb['8-12k']['axis_smooth_max']:.1f} dB", "not covered"],
        ["Loss of the sum off axis, inside ±50° × ±35°", f"{-ev['d26']['sum_loss_band_db']:.1f} dB", f"{-lu['d26']['sum_loss_band_db']:.1f} dB"],
        [f"Beamwidth at {fc:.0f} Hz, H × V: midrange / compression driver", f"{ev['d26']['bw_mid_fc'][0]:.0f}° × {ev['d26']['bw_mid_fc'][1]:.0f}° / {ev['d26']['bw_throat_fc'][0]:.0f}° × {ev['d26']['bw_throat_fc'][1]:.0f}°", ""],
        ["Sensitivity after equalising (2.83 V, 1 m)", f"{ev['d26']['eff_sens_db']:.0f} dB", f"{lu['d26']['eff_sens_db']:.0f} dB"],
        ["Equaliser range across the midrange band", f"{ev['d26']['tilt_db']:.1f} dB", f"{lu['d26']['tilt_db']:.1f} dB"],
        ["Highest system level with the midrange high-passed at 500 Hz", f"{ev['d26']['max_spl_db']:.0f} dB", f"{lu['d26']['max_spl_db']:.0f} dB"],
        ["Highest sine level the port allows (17 m/s) at 500 Hz / 700 Hz / 1 kHz", "", f"{at(f, lim, 500):.0f} / {at(f, lim, 700):.0f} / {at(f, lim, 1000):.0f} dB"],
        ["What the horn adds over a flat baffle at 500 Hz / 640 Hz / 900 Hz", f"{at(f, d['sens_real'], 500) - at(f, d['sens_baffle'], 500):+.0f} / {at(f, d['sens_real'], 640) - at(f, d['sens_baffle'], 640):+.0f} / {at(f, d['sens_real'], 900) - at(f, d['sens_baffle'], 900):+.0f} dB", ""],
        ["At 100 dB: cone travel / port velocity", "", f"{lu['d26']['x_peak_mm_at_level']:.2f} mm peak / {lu['d26']['v_port_at_level']:.1f} m/s"],
    ]))
    f3, h3 = d["hd"][3]
    f2, h2 = d["hd"][2]
    o.append(f'<p class="note">Driver harmonics against the same drivers on a flat baffle, first-order network model: the third changes by {at(f3, h3, 500):+.0f} dB at 500 Hz, {at(f3, h3, 640):+.0f} dB at 640 Hz and {at(f3, h3, 800):+.0f} dB at 800 Hz; '
             f"the second by {at(f2, h2, 500):+.0f}, {at(f2, h2, 640):+.0f} and {at(f2, h2, 800):+.0f} dB. Most of it is the chamber and port filtering out harmonics that land above the midrange's corner.</p>")
    return "".join(o)


def response_section(g, text):
    d = g["lead"]
    f = d["real"].freqs
    ev, fc = d["ev_real"], d["fc"]
    o = []
    ticks = [500, 1000, 2000, 5000, 10000]
    fs, (mid, thr, tot) = cut(f, [ev["d26"]["mid_db"], ev["d26"]["throat_db"], ev["d26"]["sum_db"]], 300, 12000)
    o.append(line_chart("The two ways and their sum, on axis", f"Bore as printed, equalised crossover at {fc:.0f} Hz, set to 100 dB at 1 m.",
                        [("Sum", C1, fs, tot), ("Midrange way", C2, fs, mid), ("Compression driver way", C3, fs, thr)], "Frequency (Hz)", "dB", (70, 106), ticks, height=250))
    fs, devs = cut(f, [ev[t]["dev_db"] for t in ("d26", "d14", "d0")], 300, 12000)
    o.append(line_chart("How far the sum is from flat", "The three lines differ only in what sits behind the throat plane.",
                        [(BORE["d26"], C1, fs, devs[0]), (BORE["d14"], C2, fs, devs[1]), (BORE["d0"], C3, fs, devs[2])], "Frequency (Hz)", "dB", (-4, 4), ticks, height=220, zero=0))
    fs, (nar, smo) = cut(f, [d["thr_narrow"], d["thr_smooth"]], 500, 12000)
    o.append(line_chart("What the ports take from the compression driver", "Its on-axis response with the midranges in place and passive, against the unported horn. Bore as printed.",
                        [("At each solved frequency", C1, fs, nar), ("Third-octave average", C2, fs, smo)], "Frequency (Hz)", "dB", (-3, 3), ticks, height=210, zero=0))
    fs, bws = cut(f, d["bw_sum"] + d["bw_ref"], 400, 12000)
    o.append(line_chart("Beamwidth through the crossover", "−6 dB width of the summed system against the horn alone driven from the throat. Below the crossover the midrange inherits the horn's pattern.",
                        [("System, horizontal", C1, fs, bws[0]), ("Horn alone, horizontal", C3, fs, bws[2]), ("System, vertical", C2, fs, bws[1]), ("Horn alone, vertical", C4, fs, bws[3])], "Frequency (Hz)", "°", (40, 190), ticks, height=240))
    fs, (sr, sl, sb, lim) = cut(f, [d["sens_real"], d["sens_lump"], d["sens_baffle"], d["limit"]["limit"]], 250, 2400)
    o.append(line_chart("The midrange way before equalising", "Both drivers at 2.83 V, on axis at 1 m, and the highest sine level the port (17 m/s), the cone's travel and the rated power allow.",
                        [("Through the horn, real geometry", C1, fs, sr), ("Through the horn, network model", C2, fs, sl), ("Same drivers on a flat baffle", C3, fs, sb), ("Level limit", C4, fs, lim)], "Frequency (Hz)", "dB", (80, 130), [300, 500, 1000, 2000], height=250))
    return "".join(o)


def why_section(g, text):
    m = g["map"]
    o = []
    sel = lambda rows: sorted([r for r in rows if r["fc"] == 1000.0 and r["term"] == "d26" and r["r_units"] == 0.0], key=lambda r: r["x"])  # noqa: E731
    top, side = sel(m["position_top"]), sel(m["position_side"])
    xs = [r["x"] for r in top]
    xt = [14, 22, 30, 40, 48, 58]
    o.append("<h3>1. A port near the throat cuts a notch in the compression driver</h3>" + text.get("why_1", ""))
    o.append(xy_chart("Deepest cut in the compression driver's response against port distance", "Network model, two 3FE22, undamped ports of 0.9 to 1.6 cm² (2.3 cm² at most on the sides), 3 mm chambers, bore as printed.",
                      [("Ports in the top and bottom walls", C1, xs, [r["thr_min_db"] for r in top]), ("Ports in the side walls", C2, xs, [r["thr_min_db"] for r in side])], "Port centre, distance from the throat along the axis (mm)", "dB", (-10, 0), xt, height=200, zero=0))
    ps = [r for r in m["port_size"] if r["layout"] == "top x26" and r["r_units"] == 0.0]
    o.append(table(["Port area, each (26 mm from the throat)", "Cut in the compression driver", "Highest midrange level", "Limited by"],
                   [[f"{r['port_cm2']:.2f} cm²", f"{r['thr_min_db']:.1f} dB at {r['thr_min_hz'] / 1000:.1f} kHz", f"{r['max_spl_db']:.0f} dB", {"port": "port velocity", "power": "rated power", "xmax": "cone travel"}[r["max_spl_by"]]] for r in ps]))
    hb = sorted([r for r in m["horn_by_port"] if r["angle"] == 90.0 and r["row"].endswith("12x12")], key=lambda r: r["x"])
    xs = [r["x"] for r in hb]
    o.append("<h3>2. The bore behind the throat sets how high the midrange can go</h3>" + text.get("why_2", ""))
    o.append(xy_chart("Where the midrange's reflection null falls", "The ports' own response through the horn, top and bottom walls, no driver. The compression driver's internal volume is counted as 8 mm of bore. A value of 5,000 means 5 kHz or higher.",
                      [(BORE["d26"], C1, xs, [r["d26"] for r in g["nulls"]]), (BORE["d14"], C2, xs, [r["d14"] for r in g["nulls"]]), (BORE["d0"], C3, xs, [r["d0"] for r in g["nulls"]])],
                      "Port centre, distance from the throat along the axis (mm)", "Hz", (1000, 5000), xt, height=200))
    o.append(xy_chart("What the horn adds to the ports", "Level of the ports over 0.7 to 1.2 kHz and at 500 Hz, against the same volume velocity in a flat wall. Bore as printed.",
                      [("0.7 to 1.2 kHz", C1, xs, [r["d26"]["gain_db"] for r in hb]), ("500 Hz", C2, xs, [r["gain_500_db"] for r in hb])], "Port centre, distance from the throat along the axis (mm)", "dB", (0, 12), xt, height=170))
    o.append("<h3>3. Above 4 kHz the cost follows distance and area</h3>" + text.get("why_3", ""))
    groups = [("Up to 1.6 cm² each", C2, [], 4), ("1.6 to 3.3 cm²", C1, [], 4), ("Over 3.3 cm²", C3, [], 4)]
    for cse in g["hfs"]["cases"]:
        a = cse["port_area_each_cm2"]
        grp = groups[0] if a <= 1.6 else groups[1] if a <= 3.3 else groups[2]
        y = cse["bands"]["4-8k"]["axis_smooth_max"]
        grp[2].append((round(cse["throat_distance_mm"], 1), round(y, 2), f"{cse['wall']} wall, {cse['n_ports']} × {a:.2f} cm² at {cse['x_mm']:.0f} mm",
                       [("4 to 8 kHz", f"{y:.2f} dB"), ("8 to 12 kHz", f"{cse['bands']['8-12k']['axis_smooth_max']:.2f} dB"), ("duct", f"{cse['duct_mm']:.0f} mm"), ("chamber", f"{cse['chamber_volume_cm3']:.1f} cm³")]))
    pts = []
    for key, name in (("lead", "Recommended design"), ("compact", "Compact alternative")):
        d = g[key]
        p = d["c"]["job"]["ports"]
        y, y2 = d["hf"]["bands"]["4-8k"]["axis_smooth_max"], d["hf"]["bands"]["8-12k"]["axis_smooth_max"]
        pts.append((round(hf.throat_distance(p["x"], p["angle_deg"], str(MID / "horn.json")), 1), round(y, 2), name, [("4 to 8 kHz", f"{y:.2f} dB"), ("8 to 12 kHz", f"{y2:.2f} dB")]))
    groups.append(("The two designs for the printed horn", C4, pts, 6))
    o.append(scatter_chart("Change in the compression driver's response, 4 to 8 kHz", "46 real-port solves with the cone at rest, and the two designs with their drivers attached. Largest third-octave change on axis against the unported horn.",
                           groups, "Straight-line distance from the throat centre to the port (mm)", "dB", (20, 125), (0, 4.2), height=230))
    return "".join(o)


def options_section(g, text):
    cands = g["cands"]
    lead, comp, b = g["lead"], g["compact"], g["b"]
    cf = g["confirm"]
    worst = lambda k: cands[k]["headline_worst_over_terminations"]  # noqa: E731

    def bores(d):
        return " / ".join(f"{d['ev_real'][t]['err_db']:.1f}" for t in ("d26", "d14", "d0")) + " dB"

    def longb(d):
        return f"up to {max(x['err900'] for x in d['bore'] if x['mm'] >= 32):.1f} dB"

    def desc(d, where):
        p = d["c"]["job"]["ports"]
        return f"two {esc(short(d['driver']))}, {where}, {hole_mm(d['real']):.0f} mm ports at {p['x']:.0f} mm"

    rows = [
        [f"<b>Recommended</b>: {desc(lead, 'side walls')}", f"{lead['fc']:.0f} Hz", bores(lead), longb(lead), f"{lead['ev_real']['d26']['max_spl_db']:.0f} dB", f"{lead['ev_real']['d26']['eff_sens_db']:.0f} dB", "two pads; 127 mm drivers"],
        [f"<b>Compact</b>: {desc(comp, 'top and bottom')}", "0.9 to 1.0 kHz", bores(comp), longb(comp), f"{comp['ev_real']['d26']['max_spl_db']:.0f} dB", f"{comp['ev_real']['d26']['eff_sens_db']:.0f} dB", "two pads; 106 mm drivers"],
        ["<b>Higher crossover</b>: two 3FE22, top and bottom, 11 mm ports at 35 mm", "1.1 to 1.25 kHz", " / ".join(f"{b[t]['err_db']:.1f}" for t in ("d26", "d14", "d0")) + " dB without mesh", "", f"{b['d26']['max_spl_db']:.0f} dB", f"{worst('B')['eff_sens_db']:.0f} dB with mesh",
         f"damping mesh in each port (in no solve; the network model then gives {worst('B')['err_db']:.1f} dB)"],
        ["<b>1.6 kHz</b>: two SB65WBAC25-4, top and bottom, 11 mm ports at 26 mm", "1.6 kHz", f"{cf['C4-top26-SB65']['sys_d14']['real']['err_db']:.1f} dB without mesh, deeper chamber, 6 mm bore", "", f"{worst('C')['max_spl_db']:.0f} dB", f"{worst('C')['eff_sens_db']:.0f} dB",
         "mesh and the bore shortened to 6 mm (network model: 1.0 dB; 2.9 dB as printed)"],
    ]
    o = [html_table(["Design", "Crossover", "Sum within: bore 18 / 6 / 0 mm", "Same, if the driver acts like 14 to 26 mm more bore", "Highest level", "Sensitivity", "Needs"], rows), text.get("options_note", "")]
    name = {"nominal": "As designed", "duct 7.8": "Duct 7.8 mm instead of 14 mm", "chamber -20%": "Chamber 20 % smaller", "chamber +20%": "Chamber 20 % larger", "gap 4.7 mm": "4.7 mm gap under the cone", "end -3 mm": "Port 3 mm shorter acoustically",
            "end +3 mm": "Port 3 mm longer acoustically", "port x 40": "Port at 40 mm", "port x 48": "Port at 48 mm", "port x 58": "Port at 58 mm", "port x 68": "Port at 68 mm", "port x 63, 1.75 cm2": "15 mm port at 63 mm", "fc 900": "Crossover at 900 Hz",
            "fc 1100": "Crossover at 1.1 kHz", "fc 1250": "Crossover at 1.25 kHz", "3FE25": "FaitalPRO 3FE25 instead", "10F/8424": "Scan-Speak 10F/8424 instead", "SB12MNRX2": "SB Acoustics SB12MNRX2-25-4 instead", "4FE32": "FaitalPRO 4FE32 instead"}
    o.append("<h3>What moves the recommended design</h3>" + text.get("options_robust", ""))
    o.append(table(["Variant (network model at 1.0 kHz, worst of four throat terminations)", "Sum within", "Cut in the compression driver", "Loss of the sum off axis", "Highest level"],
                   [[name.get(v["variant"], v["variant"]), f"{v['err']:.2f} dB", f"{v['thr']:.2f} dB", f"{-v['loss']:.1f} dB", f"{v['spl']:.0f} dB"] for v in g["robust"][DESIGNS[LEAD]["cand"]]]))
    o.append(text.get("options_published", ""))
    return "".join(o)


def trust_section(g, text):
    d = g["lead"]
    f = d["real"].freqs
    o = []
    fs, (sr, sl) = cut(f, [d["sens_real"], d["sens_lump"]], 200, 5000)
    o.append(line_chart("Network model against the real-geometry solve: the midrange way", "Recommended design, both drivers at 2.83 V. The real mesh holds the duct and the 3 mm chamber under the full cone; it has no losses, so its resonance is sharper.",
                        [("Real geometry", C1, fs, sr), ("Network model on the patch solve", C2, fs, sl)], "Frequency (Hz)", "dB", (80, 120), [200, 500, 1000, 2000, 5000], height=190))
    fs, (tr, tl) = cut(f, [d["ev_real"]["d26"]["thr_change_axis_db"], d["ev_lump"]["d26"]["thr_change_axis_db"]], 300, 4500)
    o.append(line_chart("Network model against the real-geometry solve: the compression driver", "Change in its on-axis response caused by the passive midranges, bore as printed. Above 4.5 kHz the network model says nothing.",
                        [("Real geometry", C1, fs, tr), ("Network model on the patch solve", C2, fs, tl)], "Frequency (Hz)", "dB", (-3, 3), [500, 1000, 2000, 4000], height=170, zero=0))
    o.append("<h3>What sits behind the throat plane</h3>" + text.get("trust_bore", ""))
    o.append(table(["Closed length behind the throat plane", "Midrange's reflection null", "Sum within, crossover 900 Hz", "Sum within, 1.0 kHz", "Cut in the compression driver", "Off-axis loss, 900 Hz / 1.0 kHz"],
                   [[f"{b['mm']} mm", f"{b['null_hz'] / 1000:.2f} kHz", f"{b['err900']:.1f} dB", f"{b['err1000']:.1f} dB", f"{b['thr']:.1f} dB", f"{b['loss900']:.1f} / {b['loss1000']:.1f} dB"] for b in d["bore"]]))
    cv = d["conv"]
    fc_, (m0, t0, b0), (m1, t1, _), (m2, t2, b2) = cv["f"], cv["std"], cv["h22"], cv["fine"]
    lo = [i for i, x in enumerate(fc_) if x <= 1300]
    hi = [i for i, x in enumerate(fc_) if 2000 <= x <= 4500]
    top = [i for i, x in enumerate(fc_) if x > 4500]
    mx = lambda a, b, idx: max(abs(a[i] - b[i]) for i in idx)  # noqa: E731
    o.append("<h3>Mesh checks on the recommended design</h3>" + text.get("trust_mesh", ""))
    o.append(table(["Change", "Unknowns", "Midrange way, to 1.3 kHz", "Compression driver, to 1.3 kHz", "Compression driver, 2 to 4.5 kHz", "Compression driver, above 4.5 kHz"], [
        ["Cavity elements 3.0 → 2.2 mm", f"{cv['n'][0]} → {cv['n'][1]}", f"{mx(m0, m1, lo):.2f} dB", f"{mx(t0, t1, lo):.2f} dB", f"{mx(t0, t1, hi):.2f} dB", f"{mx(t0, t1, top):.2f} dB"],
        [f"Whole mesh 4.5/9 → 3.6/7.2 mm (port {cv['areas'][0]:.2f} → {cv['areas'][1]:.2f} cm²)", f"{cv['n'][0]} → {cv['n'][2]}", f"{mx(m0, m2, lo):.2f} dB", f"{mx(t0, t2, lo):.2f} dB", f"{mx(t0, t2, hi):.2f} dB", f"{mx(t0, t2, top):.2f} dB"],
        ["Unported horn, same refinement", f"{cv['nb'][0]} → {cv['nb'][1]}", "", f"{mx(b0, b2, lo):.2f} dB", f"{mx(b0, b2, hi):.2f} dB", f"{mx(b0, b2, top):.2f} dB"],
    ]))
    lg = g["ledger"]
    label = {"dev": "Tool checks", "dev-threads": "Tool checks", "dev-realgeo": "Real-port mesher checks", "design": "Design search", "hf": "High-frequency study", "final": "Final checks of the candidates"}
    agg = {}
    for k, (n, s) in lg.items():
        a = agg.setdefault(label.get(k, k), [0, 0.0])
        a[0] += n
        a[1] += s
    tot_n, tot_s = sum(a[0] for a in agg.values()), sum(a[1] for a in agg.values())
    o.append("<h3>Compute</h3>")
    o.append(table(["Stage", "Solves", "Core-minutes"], [[k, str(n), f"{s / 60:.1f}"] for k, (n, s) in agg.items()] + [["Total (budget 90)", str(tot_n), f"{tot_s / 60:.1f}"]]))
    return "".join(o)


def headline(g):
    """The numbers the texts quote."""
    out = {}
    for key in ("lead", "compact"):
        d = g[key]
        ev, lu, hb = d["ev_real"], d["ev_lump"], d["hf"]["bands"]
        h = {
            "design": d["c"]["title"], "fc": d["fc"],
            "port_each_cm2": round(d["real"].port_area_one * 1e4, 2), "hole_mm": round(hole_mm(d["real"]), 1), "cone_each_cm2": round(d["real"].mid_area / 2 * 1e4, 1), "chamber_cm3": round(d["real"].chamber_volume * 1e6, 1),
            "sum_within_real_db": {t: round(ev[t]["err_db"], 2) for t in sd.TERMS},
            "sum_within_network_db": {t: round(lu[t]["err_db"], 2) for t in sd.TERMS},
            "throat_cut_real_db_hz": {t: [round(ev[t]["thr_min_db"], 2), round(ev[t]["thr_min_hz"])] for t in sd.TERMS},
            "offaxis_loss_real_db": {t: round(-ev[t]["sum_loss_band_db"], 2) for t in sd.TERMS},
            "hf_smooth_axis_4_8_and_8_12_db": [round(hb["4-8k"]["axis_smooth_max"], 2), round(hb["8-12k"]["axis_smooth_max"], 2)],
            "hf_window_mean_db": [round(hb["4-8k"]["window_mean_smooth_max"], 2), round(hb["8-12k"]["window_mean_smooth_max"], 2)],
            "hf_narrow_axis_max_4_12_db": round(hb["4-12k"]["axis_narrow_max"], 2),
            "sens_db": round(ev["d26"]["eff_sens_db"], 1), "max_spl_real_db": round(ev["d26"]["max_spl_db"], 1), "max_spl_network_db": round(lu["d26"]["max_spl_db"], 1), "tilt_db": round(ev["d26"]["tilt_db"], 1),
            "bw_fc_mid_throat": [[round(x) for x in ev["d26"]["bw_mid_fc"]], [round(x) for x in ev["d26"]["bw_throat_fc"]]],
            "bw_hi_mid_throat": [[round(x) for x in ev["d26"]["bw_mid_hi"]], [round(x) for x in ev["d26"]["bw_throat_hi"]]],
            "bore_sweep": [{k: round(v, 2) for k, v in b.items()} for b in d["bore"]],
        }
        if key == "lead":
            f = d["real"].freqs
            cv = d["conv"]
            h.update({
                "lag_mm": round(d["lag_mm"], 1),
                "gain_vs_baffle_db": {str(x): round(at(f, d["sens_real"], x) - at(f, d["sens_baffle"], x), 1) for x in (400, 500, 640, 800, 900, 1000)},
                "sens_raw_real_db": {str(x): round(at(f, d["sens_real"], x), 1) for x in (300, 500, 700, 900)},
                "limit_db": {str(x): round(at(f, d["limit"]["limit"], x), 1) for x in (400, 500, 700, 1000)},
                "hd3_db": {str(x): round(at(*d["hd"][3], x), 1) for x in (500, 640, 800)},
                "hd2_db": {str(x): round(at(*d["hd"][2], x), 1) for x in (500, 640, 800)},
                "conv_areas": cv["areas"], "conv_n": cv["n"],
            })
        out[key] = h
    out["B_real"] = {t: [round(g["b"][t]["err_db"], 2), round(g["b"][t]["thr_min_db"], 2)] for t in ("d0", "d14", "d26")}
    out["B_hf"] = [round(g["b_hf"]["bands"]["4-8k"]["axis_smooth_max"], 2), round(g["b_hf"]["bands"]["8-12k"]["axis_smooth_max"], 2)]
    out["nulls"] = g["nulls"]
    tot = [sum(a[0] for a in g["ledger"].values()), sum(a[1] for a in g["ledger"].values())]
    out["ledger"] = {"solves": tot[0], "core_minutes": round(tot[1] / 60, 1)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--text", default=str(HERE / "report-mid-text.json"))
    ap.add_argument("--only", default=None, help="one section: design | response | why | options | trust")
    ap.add_argument("--numbers", action="store_true", help="print the numbers the texts quote")
    a = ap.parse_args()
    text = json.loads(Path(a.text).read_text()) if Path(a.text).exists() else {}
    g = load_all()
    parts = []
    if not a.only and "head" in text:
        parts.append(f'<div class="head"><h1>{esc(text["head"][0])}</h1>{text["head"][1]}</div>')
    for key, fn in (("design", design_section), ("response", response_section), ("why", why_section), ("options", options_section), ("trust", trust_section)):
        if a.only and a.only != key:
            continue
        title, lead = text.get(key, [key, ""])
        parts.append(f'<section class="probe"><h2>{esc(title)}</h2>{lead}{fn(g, text)}{text.get(key + "_after", "")}</section>')
    page = f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Mid-entry design</title><style>{STYLE}{EXTRA_STYLE}</style></head><body>' + "".join(parts) + f"<script>{SCRIPT}</script></body></html>"
    out = Path(a.out or MID / ("report.html" if not a.only else f"report-{a.only}.html"))
    out.write_text(page)
    print(out, len(page))
    if a.numbers:
        print(json.dumps(headline(g), indent=1))


if __name__ == "__main__":
    main()
