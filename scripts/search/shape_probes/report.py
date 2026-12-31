"""Collect the probes' results into docs/research/shape-probes-results.json, draw the figure, and write the HTML view."""
import json, sys
import numpy as np
from axibem import *
from geometry import horn
import chamber, cardioid, driver_air, folded
from slow_wall import grooved

R = "../../../runs/shape-probes/"
DOC = "../../../docs/research/"
J = lambda n: json.load(open(R + n + ".json"))
r1 = lambda a: np.round(np.asarray(a, float), 2).tolist()
line = lambda name, f, y: dict(name=name, f=r1(f), y=r1(y))
outline = lambda b: [np.round(l * 1e3, 1).tolist() for l in b.loops]
P = []

best = {n: J("folded-" + n)["best"] for n in ("folded-120", "straight-120", "straight-330")}
fw = np.array(best["folded-120"]["wide"]["f"]); G = {n: np.array(b["wide"]["G"]) for n, b in best.items()}
b, _ = folded.build("folded", best["folded-120"]["x"], 120, fmax=2500)
P.append(dict(key="folded", title="Folded mid horn", ylabel="Level on axis (dB re flat baffle)", unit="dB", outline=outline(b), xr=[200, 3000], yr=[-5, 25],
              lines=[line("Folded, 120 mm deep", fw, G["folded-120"][:, 0]), line("Straight, 330 mm deep", fw, G["straight-330"][:, 0]), line("Straight, 120 mm deep", fw, G["straight-120"][:, 0])]))
m = (fw >= 300) & (fw <= 2000)
for d in (0, 2):
    print("folded 120 against", {n: "rms %.1f mean %.1f" % (np.sqrt(np.mean((G["folded-120"][m, d] - G[n][m, d]) ** 2)), np.mean((G["folded-120"] - G[n])[m, d])) for n in G}, "deg", d * 15)

S = [r for r in J("slow_wall") if r["name"] == "mid"]
f = np.array(S[0]["f"]); H = lambda r: np.array(r["H"]) @ [1, 1j]
H0 = H(S[0])
def lag(r):
    return -np.unwrap(np.angle(H(r) / H0)) / (2 * np.pi * f) * C0 * 1e3
b, _ = grooved(50, 260, 150, 1, 20, fmax=3500, start=4)
gs = [next(r for r in S if r["kind"] == "grooved" and r["sigma"] == 1 and r["dmax"] == d) for d in (20, 10, 35)]
P.append(dict(key="slow", title="Slow walls", ylabel="Extra delay (mm of path)", unit="mm", outline=outline(b), xr=[400, 3000], yr=[0, 200],
              lines=[line(f"{d} mm grooves", f[k], lag(r)[k]) for d, r in zip((20, 10, 35), gs) for k in [(f >= 400) & (np.maximum.accumulate(lag(r)) < 200)]]))

C = J("chamber")
b, _ = chamber.build(np.array(C["chamber"]["x"]))
P.append(dict(key="chamber", title="Chamber and plug, 6 in cone", ylabel="3rd harmonic, change (dB)", unit="dB", outline=outline(b), xr=[300, 1500], yr=[-60, 5],
              lines=[line("Tuned chamber and plug", C["fb"], C["chamber"]["h3_total"]), line("Best open horn, same size", C["fb"], C["open"]["h3_total"])]))
fb = np.array(C["fb"]); hi = fb >= 500
for k in ("h2_total", "h3_total"):
    a, o = np.array(C["chamber"][k]), np.array(C["open"][k])
    print(k, "chamber - open: below 500 Hz %.1f, above %.1f, all %.1f" % ((a - o)[~hi].mean(), (a - o)[hi].mean(), (a - o).mean()))

D = J("driver_air")
bands = ((800, 1600), (1600, 4000), (4000, 9500))
rms = lambda rows, q, lo, hi: float(np.sqrt(np.mean([r[q][0] ** 2 + r[q][1] ** 2 for r in rows if lo <= r["f"] <= hi])) * 100)
by = {d["name"]: d["rows"] for d in D}
main = by["1.4 in driver, OS horn"]
b = driver_air.device("1.4 in")["body"]
P.append(dict(key="air", title="Compression driver, 1.4 in", ylabel="2nd harmonic at 100 dB, 1 m (%)", unit="%", outline=outline(b), bars=dict(groups=["0.8–1.6 kHz", "1.6–4 kHz", "4–9.5 kHz"],
              series=[dict(name=n, y=r1([rms(main, q, *x) for x in bands])) for n, q in (("Inside the driver", "passage"), ("Horn", "horn"), ("Beyond the mouth", "outside"), ("Compression chamber", "chamber"))]), yr=[0, .6]))
table = [dict(name=n, total=r1([rms(r, "total", *x) for x in bands]), excursion_800=round(r[0]["x_mm"], 3)) for n, r in by.items()]

K = J("cardioid_checks")
g = J("cardioid")["best"]
b = cardioid.geometry(g["radius"], g["depth"], g["slot_z"], g["slot_w"])
P.append(dict(key="cardioid", title="Passive cardioid mid", ylabel="Rear level (dB re front)", unit="dB", outline=outline(b), slot=[g["radius"], -g["slot_z"], -g["slot_z"] - g["slot_w"]], xr=[120, 1500], yr=[-25, 5],
              lines=[line("Damped side slot", K["best"]["f"], K["best"]["rear"]), line("Closed box, same size", K["best"]["f"], K["best"]["rear0"]), line("Slot, resistance halved", K["best"]["f"], K["resistance x0.5"]["rear"])]))

json.dump(dict(panels=P, driver_air=table, slow_equivalents=[{k: r[k] for k in ("sigma", "dmax", "outer", "1200", "1600", "2000")} for r in J("slow_equiv")["rows"]],
               designs=dict(folded=dict(x=best["folded-120"]["x"], depth=119.8, outer=best["folded-120"]["outer"], path=best["folded-120"]["path"]), chamber={k: C["chamber"][k] for k in ("x", "choke", "chamber", "horn", "plug", "mouth")}, cardioid={k: g[k] for k in ("radius", "depth", "slot_z", "slot_w", "R", "loss")})),
          open(DOC + "shape-probes-results.json", "w"), separators=(",", ":"))

import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
COL = ["#257de0", "#f47230", "#00b894", "#f2a600"]
plt.rcParams.update({"font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False})
fig, ax = plt.subplots(5, 2, figsize=(10, 17), gridspec_kw=dict(width_ratios=[1, 2.1]))
for (a, c), p in zip(ax, P):
    for l in p["outline"]:
        l = np.array(l)
        for s in (1, -1):
            a.fill(s * l[:, 0], l[:, 1], color="#c9ced6", lw=0)
    if "slot" in p:
        for s in (1, -1):
            a.plot([s * p["slot"][0]] * 2, p["slot"][1:], color=COL[0], lw=4)
    a.set_aspect("equal"); a.set_axis_off(); a.set_title(p["title"], loc="left", color=INK, fontsize=11)
    if "bars" in p:
        for i, s in enumerate(p["bars"]["series"]):
            c.bar(np.arange(3) + (i - 1.5) * .2, s["y"], .18, color=COL[i], label=s["name"])
        c.set_xticks(range(3), p["bars"]["groups"])
    else:
        for i, s in enumerate(p["lines"]):
            c.plot(s["f"], s["y"], color=COL[i], lw=2, label=s["name"])
        c.set_xscale("log"); c.set_xlim(p["xr"])
        t = [q for q in (150, 200, 300, 500, 1000, 1500, 2000, 3000) if p["xr"][0] <= q <= p["xr"][1]]
        c.set_xticks(t, [f"{q} Hz" if q < 1000 else f"{q/1000:g} kHz" for q in t]); c.minorticks_off()
    c.set_ylim(p["yr"]); c.set_ylabel(p["ylabel"]); c.grid(axis="y", color=GRID, lw=.6); c.set_axisbelow(True); c.tick_params(length=0)
    c.legend(frameon=False, labelcolor=INK, fontsize=9)
fig.tight_layout(h_pad=2.5)
fig.savefig("../../../docs/images/shape-probes/probes.png", dpi=130, facecolor="white")
for t in table: print(t)
x = {n: by[n + " driver, OS horn"][0]["x_mm"] for n in ("1 in", "1.4 in", "2 in")}
print("excursion mm at 800 Hz, 100 dB", x)

html = """<!doctype html><meta charset="utf-8"><style>
body{font-family:var(--font-sans);color:var(--foreground);margin:0}
section{display:grid;grid-template-columns:190px 1fr;gap:4px 20px;margin:0 0 26px}
h3{font-size:15px;font-weight:600;margin:0;grid-column:1/-1}p{grid-column:1/-1;margin:0 0 4px;font-size:13px;color:var(--muted-foreground);line-height:1.45}
.o{width:100%;height:190px}.o path{fill:var(--muted-foreground);opacity:.38}.o line{stroke:var(--chart-1);stroke-width:7}
.c{position:relative;min-width:0}.c svg{width:100%;height:210px;display:block}.g{stroke:var(--border)}text{fill:var(--muted-foreground);font-size:11px;font-family:var(--font-sans)}
.k{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:12px;margin-bottom:2px}.k i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:5px;vertical-align:middle}
.y{font-size:11.5px;color:var(--muted-foreground)}
.t{position:absolute;pointer-events:none;background:var(--popover);color:var(--popover-foreground);border:1px solid var(--border);border-radius:6px;padding:5px 8px;font-size:12px;display:none;white-space:nowrap;z-index:2}
@media(max-width:520px){section{grid-template-columns:1fr}.o{height:150px}}</style><div id="r"></div><script>
const P=__P__,N=__N__,C=["--chart-1","--chart-2","--chart-3","--chart-4"].map(v=>`var(${v})`);
const fz=f=>f<1000?Math.round(f)+" Hz":(f/1000).toFixed(f%1000?1:0)+" kHz";
P.forEach((p,n)=>{const s=document.createElement("section");let x=0,z0=1e9,z1=-1e9;p.outline.flat().forEach(q=>{x=Math.max(x,q[0]);z0=Math.min(z0,q[1]);z1=Math.max(z1,q[1])});
const d=p.outline.map(l=>[1,-1].map(m=>"M"+l.map(q=>(m*q[0]).toFixed(1)+","+(-q[1]).toFixed(1)).join("L")+"Z").join("")).join("");
const sl=p.slot?[1,-1].map(m=>`<line x1="${m*p.slot[0]}" x2="${m*p.slot[0]}" y1="${-p.slot[1]}" y2="${-p.slot[2]}"/>`).join(""):"";
const S=p.bars?p.bars.series:p.lines;
s.innerHTML=`<h3>${n+1}. ${p.title}</h3><p>${N[p.key]}</p><svg class="o" viewBox="${-x-5} ${-z1-5} ${2*x+10} ${z1-z0+10}" role="img" aria-label="Cross-section of ${p.title}"><path d="${d}"/>${sl}</svg><div class="c"><div class="k">${S.map((l,i)=>`<span><i style="background:${C[i]}"></i>${l.name}</span>`).join("")}</div><div class="y">${p.ylabel}</div><svg></svg><div class="t"></div></div>`;
document.getElementById("r").append(s);const c=s.querySelector(".c"),v=c.querySelector("svg"),t=c.querySelector(".t");
const draw=()=>{const W=v.clientWidth,H=210,L=34,B=20,R=20,T=8;v.setAttribute("viewBox",`0 0 ${W} ${H}`);const[y0,y1]=p.yr,Y=a=>T+(H-T-B)*(y1-a)/(y1-y0);let h="";
const st=p.bars?.1:(y1-y0>100?50:y1-y0>40?20:10);for(let a=Math.ceil(y0/st)*st;a<=y1+1e-9;a+=st)h+=`<line class="g" x1="${L}" x2="${W-R}" y1="${Y(a)}" y2="${Y(a)}"/><text x="${L-6}" y="${Y(a)+4}" text-anchor="end">${p.bars?a.toFixed(1):a}</text>`;
if(p.bars){const G=p.bars.groups,w=(W-L-R)/G.length,b=Math.min(26,w/5.5);G.forEach((g,i)=>{const cx=L+w*(i+.5);h+=`<text x="${cx}" y="${H-5}" text-anchor="middle">${g}</text>`;S.forEach((q,j)=>{const X=cx+(j-2)*(b+2);h+=`<rect data-t="${q.name}, ${g}: ${q.y[i]} %" x="${X}" width="${b}" y="${Y(q.y[i])}" height="${Y(0)-Y(q.y[i])}" rx="2" fill="${C[j]}"/>`})})}
else{const[a,b]=p.xr.map(Math.log),X=f=>L+(W-L-R)*(Math.log(f)-a)/(b-a);[150,200,300,500,1000,2000,3000].filter(f=>f>=p.xr[0]&&f<=p.xr[1]).forEach(f=>h+=`<text x="${X(f)}" y="${H-5}" text-anchor="middle">${fz(f)}</text>`);
S.map((q,i)=>[q,i]).reverse().forEach(([q,i])=>{h+=`<path fill="none" stroke="${C[i]}" stroke-width="${i?1.8:2.6}" stroke-linejoin="round" d="M${q.f.map((f,k)=>[f,q.y[k]]).filter(e=>e[0]>=p.xr[0]*.999&&e[0]<=p.xr[1]*1.001).map(e=>X(e[0]).toFixed(1)+","+Y(Math.max(y0,Math.min(y1,e[1]))).toFixed(1)).join("L")}"/>`});h+=`<line class="h" y1="${T}" y2="${H-B}" stroke="var(--muted-foreground)" stroke-dasharray="3 3" visibility="hidden"/>`;
v.onpointermove=e=>{const m=e.clientX-v.getBoundingClientRect().left,f=Math.exp(a+(b-a)*Math.max(0,Math.min(1,(m-L)/(W-L-R))));const l=v.querySelector(".h");l.setAttribute("x1",X(f));l.setAttribute("x2",X(f));l.setAttribute("visibility","visible");
t.innerHTML=fz(Math.round(f/10)*10)+S.map(q=>{let k=q.f.reduce((o,g,j)=>Math.abs(Math.log(g/f))<Math.abs(Math.log(q.f[o]/f))?j:o,0);return Math.abs(Math.log(q.f[k]/f))>.15?"":`<br>${q.name}: ${q.y[k].toFixed(1)} ${p.unit}`}).join("");show(e)}}
v.innerHTML=h;if(p.bars)v.onpointermove=e=>{const q=e.target.dataset.t;if(!q){t.style.display="none";return}t.textContent=q;show(e)}};
const show=e=>{const b=c.getBoundingClientRect();t.style.display="block";t.style.left=Math.max(0,Math.min(b.width-t.offsetWidth,e.clientX-b.left+12))+"px";t.style.top=(e.clientY-b.top-t.offsetHeight-8)+"px"};
v.onpointerleave=()=>{t.style.display="none";const l=v.querySelector(".h");l&&l.setAttribute("visibility","hidden")};new ResizeObserver(draw).observe(v)});
</script>"""
NOTE = dict(folded="Sound goes up a centre tube, back down inside a cup and forward again. At 120 mm deep it follows a straight 330 mm horn within about 2 dB from 300 Hz to 2 kHz.",
            slow="Grooves far smaller than a wavelength make the horn act longer. 10 mm ones add a steady 25 mm; deeper ones add more but stop working sooner.",
            chamber="Harmonics made by the cone have to pass the choke. Lower is better; 0 dB is the same cone in a flat baffle at equal level.",
            air="Shares of the 2nd harmonic at 100 dB, 1 m. They have different phases, so they do not add up directly. Every share grows with level.",
            cardioid="The cone's rear sound leaves through a damped slot (blue) and cancels behind the box. It fails near 1.1 kHz, where the box resonates inside.")
if len(sys.argv) > 1:
    open(sys.argv[1], "w").write(html.replace("__P__", json.dumps(P)).replace("__N__", json.dumps(NOTE)))
