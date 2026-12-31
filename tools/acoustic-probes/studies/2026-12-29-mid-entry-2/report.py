#!/usr/bin/env python3
"""Second report of the mid-entry study: the compression driver modelled, the redesign search, horn variants,
port distortion, 3D mockups and diagrams.

    python3 tools/acoustic-probes/studies/2026-12-29-mid-entry-2/report.py            # runs/probes/mid/report2.html and one page per group
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # tools/acoustic-probes, for the `probes` library
from probes import cdterm, portnl  # noqa: E402
from probes import midnet as mn  # noqa: E402
from probes import midsystem as sd  # noqa: E402
from probes.charts import EXTRA_STYLE, SCRIPT, STYLE, esc, table, xy_chart  # noqa: E402
from probes.charts import clip_line_chart as line_chart  # noqa: E402
from probes.paths import MID  # noqa: E402

import diagrams as dg  # noqa: E402  (this study's own)
import search as s2  # noqa: E402  (this study's own)

C1, C2, C3, C4 = "var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)"
INK2 = "var(--ink2)"

# The build the report describes. `row` is the patch solve the network runs on; `real` the real-geometry rows.
LEAD = json.loads((HERE / "design.json").read_text()) if (HERE / "design.json").exists() else {
    "name": "A-fsn041", "row": "base:a0-x48-10x10", "driver": "LaVoce FSN041.00", "duct_mm": 14.0, "gap_mm": 3.0, "bore_mm": 18.0, "fc": 1000.0, "n_drivers": 2,
}

EXTRA = EXTRA_STYLE + """
.shots{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0 0 14px}
.shots img{width:100%;height:auto;display:block;border:1px solid var(--line);border-radius:var(--radius,8px)}
.shots figcaption{font:12px/1.4 var(--font-sans,system-ui);color:var(--ink2);font-weight:400;margin:4px 0 0}
.shots figure{margin:0}
.crop{overflow:hidden;border:1px solid var(--line);border-radius:var(--radius,8px)}
.crop img{display:block;width:100%;height:auto;border:0;border-radius:0}
figure.img>figcaption{font:12px/1.4 var(--font-sans,system-ui);color:var(--ink2);font-weight:400;margin:4px 0 0}
@media (max-width:520px){.shots{grid-template-columns:1fr}}
"""


def at(f, y, x):
    i = min(range(len(f)), key=lambda k: abs(math.log(f[k] / x)))
    return y[i]


def interp(f, y, x):
    """y at x, linear in log frequency."""
    if x <= f[0]:
        return y[0]
    for i in range(1, len(f)):
        if x <= f[i]:
            t = math.log(x / f[i - 1]) / math.log(f[i] / f[i - 1])
            return y[i - 1] + t * (y[i] - y[i - 1])
    return y[-1]


def lead_parts(lead=None):
    lead = lead or LEAD
    tp, variant = s2.rows()[lead["row"]]
    d = mn.load_drivers()[lead["driver"]]
    br = sd.make_branch(d, tp, lead["gap_mm"] * 1e-3, lead["duct_mm"] * 1e-3, vb=sd.default_vb(d), end_scale=s2.END_SCALE, n_drivers=lead.get("n_drivers"))
    cd = cdterm.nominal(bore_len=lead["bore_mm"] * 1e-3)
    return tp, variant, d, br, cd


# ---------------------------------------------------------------- the compression driver
def cd_section(text):
    tp, _, d, br, cd = lead_parts()
    fine = mn.resample(tp, 48)
    area = tp.throat_area
    f = fine.freqs
    idx = [i for i, x in enumerate(f) if 300 <= x <= 3000]
    fs = [f[i] for i in idx]

    def curve(term):
        y = [mn.spl_db(p, fine.radius) for p in mn.solve(fine, br, v_mid=2.83, termination=term).axis()]
        return [y[i] for i in idx]

    path_mm = (cd.bore_len + cd.exit_len + cd.slot_len) * 1e3
    series = [
        ("Absorbing throat", INK2, fs, curve("rhoc")),
        (f"Rigid tube as long as the driver's path ({path_mm:.0f} mm)", C3, fs, curve(cd.termination(area, blocked=True))),
        ("The driver, amplifier connected", C1, fs, curve(cd.termination(area))),
        ("The driver, amplifier disconnected", C4, fs, curve(cd.termination(area, amp="open"))),
    ]
    o = [line_chart("The midrange way against what sits behind the throat", "Recommended build, both midranges at 2.83 V, on axis, network model on the solved horn.", series, "Frequency (Hz)", "dB", (80, 110), [300, 500, 1000, 2000, 3000], height=230)]
    ens = json.load(open(MID / "cd" / "ensemble.json"))
    bf = [b for b in ens["by_frequency"] if 300 <= b["f"] <= 2050]
    fe = [b["f"] for b in bf]
    series = [
        ("Median of 48 plausible drivers", C1, fe, [b["equiv_len_mm"]["median"] for b in bf]),
        ("10th percentile", C2, fe, [b["equiv_len_mm"]["p10"] for b in bf]),
        ("90th percentile", C2, fe, [b["equiv_len_mm"]["p90"] for b in bf]),
        ("Assumed in the first report", C3, fe, [26.0 for _ in bf]),
    ]
    o.append(line_chart("How long the path behind the throat plane looks", "Length of the rigid closed tube that reflects with the same delay, bore of 18 mm included.", series, "Frequency (Hz)", "mm", (0, 80), [300, 500, 1000, 2000], height=200))
    series = [("Median", C1, fe, [b["refl_mag"]["median"] for b in bf]), ("10th percentile", C2, fe, [b["refl_mag"]["p10"] for b in bf]), ("90th percentile", C2, fe, [b["refl_mag"]["p90"] for b in bf])]
    o.append(line_chart("How much of the wave the driver sends back", "Reflection magnitude at the throat plane with the amplifier connected: 1 is a rigid wall, 0 a perfect absorber.", series, "Frequency (Hz)", "", (0, 1), [300, 500, 1000, 2000], height=180))
    return "".join(o) + text.get("cd_after", "")


# ---------------------------------------------------------------- horn variants
VARIANT_NAMES = {"base": "Published horn", "ta8": "Throat angle 8°", "ta16": "Throat angle 16°", "k04": "Sharper throat (k 0.4)", "k15": "Rounder throat (k 1.5)",
                 "d130": "30 % deeper, same mouth", "s125": "25 % larger", "s150": "50 % larger"}


def horns_section(text):
    s = json.load(open(MID / "horns" / "summary.json"))
    b = s["base"]
    fs = [200 * (1500 / 200) ** (k / 39) for k in range(40)]
    series = []
    for v, c in (("s150", C1), ("s125", C2), ("d130", C3), ("ta8", C4), ("k04", INK2)):
        series.append((VARIANT_NAMES[v], c, fs, [interp(s[v]["fg"], s[v]["gain"]["a0-x48"], x) - interp(b["fg"], b["gain"]["a0-x48"], x) for x in fs]))
    o = [line_chart("What the horn's shape gives a source on its side wall", "Output on axis per unit of flow from a port 48 mm from the throat, against the published horn.", series, "Frequency (Hz)", "dB", (-2, 8), [200, 300, 500, 1000, 1500], height=220, zero=0)]
    rows = []
    for v in ("ta8", "ta16", "k04", "k15", "d130", "s125", "s150"):
        o_ = s[v]
        g = lambda x: at(o_["fg"], o_["gain"]["a0-x48"], x) - at(b["fg"], b["gain"]["a0-x48"], x)  # noqa: E731
        rows.append([VARIANT_NAMES[v], f"{g(400):+.1f} dB", f"{g(700):+.1f} dB", f"{g(1000):+.1f} dB", f"{o_['rms_h']:.0f}° / {o_['rms_v']:.0f}°",
                     f"{at(o_['f'], o_['bw_h'], 4000):.0f}° × {at(o_['f'], o_['bw_v'], 4000):.0f}°"])
    rows.insert(0, [VARIANT_NAMES["base"], "–", "–", "–", "–", f"{at(b['f'], b['bw_h'], 4000):.0f}° × {at(b['f'], b['bw_v'], 4000):.0f}°"])
    o.append(table(["Horn", "Loading at 400 Hz", "700 Hz", "1 kHz", "Beamwidth change, 1.5 to 12 kHz (H / V, rms)", "Beamwidth at 4 kHz"], rows))
    return "".join(o) + text.get("horns_after", "")


# ---------------------------------------------------------------- level
def level_section(text):
    tp, _, d, br, cd = lead_parts()
    pre = sd.Pre(tp, 24.0)
    y = mn.termination_admittance(pre.tp, cd.termination(tp.throat_area))
    levels = [95 + k for k in range(0, 23)]
    series = []
    for f, c in ((500, C1), (630, C2), (800, C3), (1000, C4)):
        series.append((f"{f} Hz", c, levels, [portnl.at_level(pre, br, y, f, L)["hd3_db"] for L in levels]))
    o = [xy_chart("Third harmonic made by the ports", "Sine from the midrange way alone, level at 1 m. Estimate from the sharp-edge loss of an orifice; it has not been measured on a port this small.", series, "Level (dB SPL at 1 m)", "dB", (-60, -15), [95, 100, 105, 110, 115], height=220, xunit="dB")]
    rows = []
    for f in (500, 630, 800, 1000):
        r17 = portnl.level_for(pre, br, y, f, "u_peak", 17.0)
        rows.append([f"{f} Hz", f"{r17:.0f} dB", f"{portnl.level_for(pre, br, y, f, 'hd3_pct', 1.0):.0f} dB", f"{portnl.level_for(pre, br, y, f, 'hd3_pct', 3.0):.0f} dB",
                     f"{portnl.level_for(pre, br, y, f, 'strouhal', 1.0):.0f} dB", f"{portnl.at_level(pre, br, y, f, r17)['compression_db']:.1f} dB"])
    o.append(table(["Tone", "17 m/s in the port", "1 % third harmonic", "3 % third harmonic", "Air leaves the port as a jet (Strouhal 1)", "Compression at 17 m/s"], rows))
    return "".join(o) + text.get("level_after", "")



# ---------------------------------------------------------------- the search
def conf_case(conf, key, driver, fc, bore=18):
    return next((c for c in conf.get(key, {}).get("cases", []) if c["driver"] == driver and c["bore_mm"] == bore and c["fc"] == fc), None)


def search_section(text):
    d = [r for r in s2.load2() if r["variant"] == "base" and r["driver"] == LEAD["driver"] and r["bore_mm"] == 18 and r["angle"] == 0 and r["duct_mm"] == 14 and r["gap_mm"] == 3]
    fcs = sorted(set(r["fc"] for r in d))
    series = []
    for (x, rid), c in zip(((35, "base:a0-x35-10x10"), (40, "base:a0-x40-10x10"), (48, "base:a0-x48-10x10"), (58, "base:a0-x58-10x10")), (C1, C2, C3, C4)):
        rs = {r["fc"]: r for r in d if r["row"] == rid}
        if len(rs) == len(fcs):
            series.append((f"Ports {x} mm from the throat", c, fcs, [rs[f]["loss"] for f in fcs]))
    o = [xy_chart("Where the two ways stop adding up off axis", "Worst loss of the summed response inside the listening window, against crossover frequency. Side-wall ports, LaVoce FSN041.00, worst of three compression-driver models, network model. The limit used is 1 dB.",
                     series, "Crossover frequency (Hz)", "dB", (0, 6), fcs, height=210, xunit="Hz", zero=1)]
    conf = json.load(open(s2.OUT / "confirm.json"))
    rows = []
    for key, fc, where in (("A48", 1000.0, "48 mm (first report's place)"), ("S44", 1100.0, "44 mm"), ("S40", 1200.0, "40 mm (recommended)")):
        for dn in ("LaVoce FSN041.00", "FaitalPRO 4FE44"):
            c = conf_case(conf, key, dn, fc)
            rows.append([where if dn.startswith("LaVoce") else "", f"{fc / 1000:.1f} kHz", dn.split()[-1], f"{c['err']['median']:.1f} dB", f"{c['cut']['median']:.1f} dB", f"{c['loss']['median']:.1f} dB", f"{100 * c['pass']:.0f} %",
                         f"{c['hf']['3-12k']:.1f} dB", f"{c['max_spl']:.0f} dB"])
    o.append("<h3>The three finalists, solved with their real ducts and chambers</h3>" + text.get("search_real", ""))
    o.append(table(["Ports from the throat", "Crossover", "Midrange", "Sum within", "Notch in the compression driver", "Off-axis loss", "Of 24 driver models, pass", "Change above 3 kHz", "Level at 17 m/s"], rows))
    rows = []
    for key, what in (("S40", "14 mm ducts, 3 mm chambers (recommended)"), ("S40g2", "14 mm ducts, 2 mm chambers"), ("S40d8", "8 mm ducts"), ("S40d18", "18 mm ducts"), ("S40d18g2", "18 mm ducts, 2 mm chambers"), ("P25", "Two ports per driver, 6.1 cm² in all")):
        c = conf_case(conf, key, LEAD["driver"], LEAD["fc"])
        if c:
            rows.append([what, f"{c['err']['median']:.1f} dB", f"{c['cut']['median']:.1f} dB at {c['cut_hz'] / 1000:.2f} kHz", f"{c['hf']['3-12k']:.1f} dB", f"{c['hf']['narrow']:.1f} dB", f"{c['max_spl']:.0f} dB"])
    o.append("<h3>Variations on the 40 mm layout</h3>" + text.get("search_var", ""))
    o.append(table(["Variation", "Sum within", "Notch in the compression driver", "Change above 3 kHz, third-octave", "Deepest single point above 3 kHz", "Level at 17 m/s"], rows))
    return "".join(o) + text.get("search_after", "")


# ---------------------------------------------------------------- the response of the build
def lead_real(driver=None):
    real_row, base_row = s2.real_pair(LEAD["real"])
    real, base = mn.TwoPort(real_row), mn.TwoPort(base_row)
    d = mn.load_drivers()[driver or LEAD["driver"]]
    br = mn.MidBranch(d, n_drivers=2, vb=sd.default_vb(d))
    return real, base, br, real_row, base_row


def response_section(text):
    real, base, br, _, _ = lead_real()
    cd = cdterm.nominal(bore_len=LEAD["bore_mm"] * 1e-3)
    e = cdterm.full_eval(real, br, LEAD["fc"], cd, per_octave=None, throat_tp=real, baseline_tp=base)
    f = e["freqs"]
    idx = [i for i, x in enumerate(f) if 300 <= x <= 5000]
    fs = [f[i] for i in idx]
    pick = lambda y: [y[i] for i in idx]  # noqa: E731
    o = [line_chart("Predicted response on axis", f"Real geometry, LaVoce FSN041.00, fourth-order crossover at {LEAD['fc'] / 1000:.1f} kHz, midrange high-passed at 500 Hz, nominal compression driver. Level set to 100 dB.",
                       [("Sum", C1, fs, pick(e["sum_db"])), ("Midranges", C2, fs, pick(e["mid_db"])), ("Compression driver", C3, fs, pick(e["throat_db"]))], "Frequency (Hz)", "dB", (80, 104), [300, 500, 1000, 2000, 5000], height=230)]
    e2 = cdterm.full_eval(real, lead_real("FaitalPRO 4FE44")[2], LEAD["fc"], cd, per_octave=None, throat_tp=real, baseline_tp=base)
    o.append(line_chart("What the idle midranges take from the compression driver", "Change in its on-axis response against the unported horn. The dip is the chamber and port resonating; a stronger motor damps it. Above 3 kHz single points ring because the mesh has no losses.",
                           [("LaVoce FSN041.00", C1, fs, pick(e["thr_change_axis_db"])), ("FaitalPRO 4FE44", C2, fs, pick(e2["thr_change_axis_db"]))], "Frequency (Hz)", "dB", (-3, 2), [300, 500, 1000, 2000, 5000], height=190, zero=0))
    ang = e["angles"]
    rows = []
    for name, k in (("At 0.8 × crossover", "lo"), ("At the crossover", "fc"), ("At 1.25 × crossover", "hi")):
        rows.append([name] + [f"{e[f'bw_{w}_{k}'][0]:.0f}° × {e[f'bw_{w}_{k}'][1]:.0f}°" for w in ("mid", "throat", "sum")])
    o.append(table(["Beamwidth, horizontal × vertical", "Midranges alone", "Compression driver alone", "Sum"], rows))
    del ang
    return "".join(o) + text.get("response_after", "")


# ---------------------------------------------------------------- the mockup
CROPS = {"cutaway": (39.0, 18.5), "rear": (31.0, 27.5), "exploded": (33.5, 27.5), "xray": (40.5, 23.5)}  # top and bottom cut, % of width


def shot(name, view, caption):
    p = MID / "mockup" / f"{view}-{name}.png"
    top, bot = CROPS[view]
    return f'<figure class="img"><div class="crop"><img src="{p}" alt="{esc(caption)}" style="margin:-{top}% 0 -{bot}%"></div><figcaption>{esc(caption)}</figcaption></figure>' if p.exists() else ""


def mockup_section(text):
    name = LEAD["name"]
    o = [shot(name, "cutaway", "Cut through the plane of the midranges: port, duct, chamber and cone")]
    cl = json.load(open(MID / "mockup" / f"clearance-{name}.json"))["clearance"]
    pad, fv = cl["pad_geometry"], cl["front_view"]
    rows = [
        ["Midrange driver to compression driver", f"{cl['driver']['to_compression_driver_mm']:.0f} mm"],
        ["Rear cup to compression driver", f"{cl['cup']['to_compression_driver_mm']:.0f} mm" if cl["cup"]["to_compression_driver_mm"] >= 0 else f"overlaps by {-cl['cup']['to_compression_driver_mm']:.1f} mm: the cup's collar needs a flat there"],
        ["Rear cup to horn body, away from the pad", f"{cl['cup']['to_horn_body_mm']:.0f} mm"],
        ["Between the two drivers and cups", f"{cl['to_other_driver_and_cup_mm']:.0f} mm"],
        ["Pocket to cut in the rear plate, above the pad plane", f"{pad['pocket_height_above_pad_mm']:.0f} mm"],
        ["Least wall left under the pad", f"{pad['least_wall_under_pad_mm']:.0f} mm"],
        ["Pad angle from the horn axis", f"{pad['angle_deg']:.0f}°"],
        ["Hidden behind the faceplate from the front", "yes" if fv["hidden_behind_faceplate"] else f"no, {fv['beyond_faceplate_outline_mm']:.0f} mm beyond it"],
        ["Envelope across, and depth behind the throat plane", f"{fv['envelope_mm'][0]:.0f} × {fv['envelope_mm'][1]:.0f} mm, {-fv['rearmost_z_mm']:.0f} mm"],
    ]
    o.append("<h3>Clearances measured on the 3D model</h3>" + table(["Check", "Result"], rows))
    return "".join(o) + text.get("mockup_after", "")


# ---------------------------------------------------------------- how it works
def how_section(text):
    name = LEAD["name"]
    cl = json.load(open(MID / "mockup" / f"clearance-{name}.json"))
    pad, m = cl["clearance"]["pad_geometry"], cl["meta"]
    horn = json.load(open(MID / "horn.json"))
    cd = cdterm.nominal(bore_len=LEAD["bore_mm"] * 1e-3)
    svg = dg.section(horn, pad, LEAD["driver"], m["frame_mm"], m["depth_mm"], math.sqrt(m["sd_cm2"] * 100 / math.pi), m["port_x_mm"], m["port_mm"][0], m["duct_mm"], cd, gap=m["gap_mm"])
    o = [f'<figure><figcaption>Section through a midrange, with the inside of the compression driver</figcaption><div class="sub">Horizontal plane, to scale; the other half mirrors this one. '
         f'Green: the midrange\'s sound going straight out. Yellow: the part that goes down the throat, reflects off the diaphragm and comes back late. The driver\'s inside is drawn from the lumped model, not from a drawing of the part.</div>{svg}</figure>']
    o.append(f'<figure><figcaption>What the model is made of</figcaption><div class="sub">Blue and purple blocks are lumped; the horn between them is solved in 3D once per port layout. Dashed: added in this round.</div>{dg.network()}</figure>')
    return "".join(o) + text.get("how_after", "")


def changes_section(text):
    return table(["", "First report", "Now"], text.get("changes_rows", []))


def trust_section(text):
    return text.get("trust_body", "")


SECTIONS = {"changes": changes_section, "mockup": mockup_section, "how": how_section, "response": response_section, "search": search_section, "cd": cd_section, "horns": horns_section, "level": level_section, "trust": trust_section}



def page(parts, title="Mid-entry design, round 2"):
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title><style>{STYLE}{EXTRA}</style></head><body>' + "".join(parts) + f"<script>{SCRIPT}</script></body></html>"


GROUPS = {"build": ["changes", "mockup"], "how": ["how"], "response": ["response"], "ports": ["search"], "driver": ["cd"], "horn": ["horns"], "level": ["level", "trust"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default=str(HERE / "text.json"))
    a = ap.parse_args()
    text = json.loads(Path(a.text).read_text()) if Path(a.text).exists() else {}
    secs = {}
    for key, fn in SECTIONS.items():
        title, lead = text.get(key, [key, ""])
        secs[key] = f'<section class="probe"><h2>{esc(title)}</h2>{lead}{fn(text)}</section>'
    head = text.get("head")
    head_html = f'<div class="head"><h1>{esc(head[0])}</h1>{head[1]}</div>' if head else ""
    for i, (name, keys) in enumerate(GROUPS.items()):
        out = MID / f"report2-{name}.html"
        out.write_text(page(([head_html] if i == 0 else []) + [secs[k] for k in keys]))
        print(out)
    (MID / "report2.html").write_text(page([head_html] + list(secs.values())))
    print(MID / "report2.html")


if __name__ == "__main__":
    main()
