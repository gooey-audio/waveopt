"""Figures, the results file and the interactive view for docs/research/mid-horn.md."""
from finals import *
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

from phase_round import E8, fgrid
V, T, F = (json.load(open(OUT / f"{n}.json")) for n in ("verify", "timing", "finals"))
R2 = [json.load(open(p)) for p in sorted(glob.glob(str(OUT / "round2-*.json")))]
r = lambda a, n=1: np.round(np.asarray(a, float), n).tolist()
PICK = [("smooth", 160, 2, "Chamber and plug"), ("groove", 160, 2, "Chamber and grooves"), ("fold", 160, 2, "Chamber, plug, folded")]
S = []
for n, depth, seed, lab in PICK:
    m = next(q for q in R2 if (q["name"], q["limit"], q["seed"]) == (n, depth, seed)); f = np.array(m["f"]); k = f <= 2000
    S.append(dict(name=lab, outline=[r(o) for o in m["outline"]], depth=round(m["depth"]), level=[r(f[k]), r(np.array(m["on"])[k])], h2=[r(m["fb"]), r(m["h2f"])],
                  delay=[r(m["gdf"][0]), r(m["gdf"][1], 0)], beam=[r(np.geomspace(300, 1400, 9)), r(m["beam"], 0)]))
fs = fgrid(E8, 27.5); q = solve(direct(E8, 5880)[0], E8, fs); k = fs <= 2000; j = fs <= 1400
base = dict(name="Same driver, flat front", level=[r(fs[k]), r(level(q["p"][k, 0]))], delay=[r(fs[j]), r(-np.gradient(np.unwrap(np.angle(q["p"][j, 0])), 2 * np.pi * fs[j]) * C0 * 1e3, 0)])
PAN = [("level", "Level on axis, 2.83 V at 1 m (dB)", [300, 2000], [85, 115], 10, "dB"), ("h2", "2nd harmonic at equal level, change from flat front (dB)", [300, 1400], [-40, 10], 10, "dB"),
       ("delay", "Group delay, amplifier to mouth (mm of path)", [300, 1400], [0, 800], 200, "mm"), ("beam", "Beamwidth, 6 dB down (degrees)", [300, 1400], [0, 180], 45, "°")]
(P("../../../docs/research/mid-horn-results.json")).write_text(json.dumps(dict(
    horns={n: dict(x=v["x"], dims=v["dims"], variants={a: {b: c for b, c in w.items() if b in ("ripple", "pat", "low", "sens", "h2", "h3", "dx", "tilt")} for a, w in v["variants"].items()}, dishes=v["dishes"], check3d=dict(f=r(v["check3d_f"]), db=r(v["check3d"], 2)), xmax_level=r(v["xmax_spl"]),
              **{k: v["final"][k] for k in ("ripple", "pat", "low", "sens", "h2", "h3", "dx", "tilt", "beam", "depth", "path", "mouth", "width")}, outline=[r(o) for o in v["final"]["outline"]]) for n, v in V.items() if n != "two_inch"},
    searches=[{k: q[k] for k in ("driver", "arm", "limit", "evals", "seeds", "J_search", "J", "ripple", "pat", "low", "sens", "h2", "h3", "tilt", "depth", "path", "mouth", "x")} for q in F["rows"]],
    front=json.load(open(OUT / "front.json")), two_inch=V["two_inch"], timing=T, round2=[{k: q[k] for k in ("name", "limit", "seed", "evals", "x", "J2", "ripple", "pat", "low", "sens", "tilt", "h2c", "h3c", "h2w", "gd", "gd_dev", "depth", "mouth", "width", "beam")} for q in R2], checks2={P(p).stem[8:]: json.load(open(p)) for p in sorted(glob.glob(str(OUT / "checks2-*.json")))}, curves=[{k: v for k, v in s.items() if k != "outline"} for s in S], direct=base), separators=(",", ":"), default=float).replace("NaN", "null"))

INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
COL = ["#257de0", "#f47230", "#00b894"]
plt.rcParams.update({"font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False})
fig = plt.figure(figsize=(11, 11.5)); gs = fig.add_gridspec(3, 6, height_ratios=[1, 1, 1])
for i, s in enumerate(S):
    a = fig.add_subplot(gs[0, 2 * i:2 * i + 2])
    for o in s["outline"]:
        o = np.array(o)
        for q in (1, -1): a.fill(q * o[:, 0], o[:, 1], color="#c9ced6", lw=0)
    a.set_aspect("equal"); a.set_axis_off(); a.set_title(f"{s['name']}, {s['depth']} mm", loc="left", color=INK, fontsize=11)
for j, (key, lab, xr, yr, st, _) in enumerate(PAN):
    a = fig.add_subplot(gs[1 + j // 2, 3 * (j % 2):3 * (j % 2) + 3])
    if key in base: a.plot(*base[key], color="#8a8f98", lw=1.6, ls=(0, (4, 3)), label=base["name"])
    for s, c in zip(S, COL): a.plot(*s[key], color=c, lw=2, label=s["name"])
    a.set_xscale("log"); a.set_xlim(xr); a.set_ylim(yr); a.set_yticks(np.arange(yr[0] if key != "level" else 90, yr[1] + 1, st)); t = [q for q in (300, 500, 700, 1000, 1400, 2000) if xr[0] <= q <= xr[1]]
    a.set_xticks(t, [f"{q} Hz" if q < 1000 else f"{q/1000:g} kHz" for q in t]); a.minorticks_off(); a.grid(axis="y", color=GRID, lw=.6); a.tick_params(length=0); a.set_title(lab, loc="left", color=SOFT, fontsize=10)
    if j == 0: a.legend(frameon=False, labelcolor=INK, fontsize=9, loc="lower left")
fig.tight_layout(h_pad=2); fig.savefig("../../../docs/images/mid-horn/designs.png", dpi=130, facecolor="white")

html = """<!doctype html><meta charset="utf-8"><style>
body{font-family:var(--font-sans);color:var(--foreground);margin:0;font-size:13px}
.o{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:14px}.o svg{width:100%;height:150px}.o path{fill:var(--muted-foreground);opacity:.4}
.k{display:flex;flex-wrap:wrap;gap:4px 16px;margin-bottom:12px}.k i{display:inline-block;width:16px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
.g{display:grid;grid-template-columns:1fr 1fr;gap:18px 20px}.c{position:relative;min-width:0}.c>svg{width:100%;height:220px;display:block}
text{fill:var(--muted-foreground);font:11px var(--font-sans)}.y{color:var(--muted-foreground);font-size:12px;margin-bottom:4px;min-height:2.6em;display:flex;align-items:flex-end}
.t{position:absolute;pointer-events:none;background:var(--popover);color:var(--popover-foreground);border:1px solid var(--border);border-radius:6px;padding:5px 8px;font-size:12px;display:none;white-space:nowrap;z-index:2}
@media(max-width:520px){.g{grid-template-columns:1fr}.o svg{height:100px}}</style><div class="o" id="o"></div><div class="k" id="k"></div><div class="g" id="g"></div><script>
const S=__S__,B=__B__,PAN=__P__,C=["--chart-1","--chart-2","--chart-3"].map(v=>`var(${v})`),fz=f=>f<1000?Math.round(f)+" Hz":(f/1000).toFixed(1).replace(".0","")+" kHz";
o.innerHTML=S.map(s=>{const q=s.outline.flat(),x=Math.max(...q.map(p=>p[0])),a=Math.min(...q.map(p=>p[1])),b=Math.max(...q.map(p=>p[1]));return `<div><b>${s.name}</b>, ${s.depth} mm<svg viewBox="${-x-4} ${-b-4} ${2*x+8} ${b-a+8}" role="img" aria-label="Cross-section: ${s.name}"><path d="${s.outline.map(l=>[1,-1].map(m=>"M"+l.map(p=>m*p[0]+","+-p[1]).join("L")+"Z").join("")).join("")}"/></svg></div>`}).join("");
const L=[...S.map((s,i)=>({...s,col:C[i]})),{...B,col:"var(--muted-foreground)",dash:"5 4"}];k.innerHTML=L.map(l=>`<span><i style="background:${l.col}"></i>${l.name}</span>`).join("");
PAN.forEach(([key,lab,xr,yr,st,u])=>{const c=document.createElement("div");c.className="c";c.innerHTML=`<div class="y">${lab}</div><svg></svg><div class="t"></div>`;g.append(c);const v=c.querySelector("svg"),t=c.querySelector(".t"),Q=L.filter(l=>l[key]);
new ResizeObserver(()=>{const W=v.clientWidth,H=220,l=36,R=16,T=6,b=20,a0=Math.log(xr[0]),a1=Math.log(xr[1]),X=f=>l+(W-l-R)*(Math.log(f)-a0)/(a1-a0),Y=y=>T+(H-T-b)*(yr[1]-y)/(yr[1]-yr[0]);let h="";
for(let y=Math.ceil(yr[0]/st)*st;y<=yr[1];y+=st)h+=`<line x1="${l}" x2="${W-R}" y1="${Y(y)}" y2="${Y(y)}" stroke="var(--border)"/><text x="${l-6}" y="${Y(y)+4}" text-anchor="end">${y}</text>`;
[300,500,1000,1400,2000].filter(f=>f>=xr[0]&&f<=xr[1]&&!(f==1400&&xr[1]>1400)).forEach(f=>h+=`<text x="${X(f)}" y="${H-4}" text-anchor="middle">${fz(f)}</text>`);
[...Q].reverse().forEach(s=>{const d=s[key];h+=`<path fill="none" stroke="${s.col}" stroke-width="2" ${s.dash?`stroke-dasharray="${s.dash}"`:""} d="M${d[0].map((f,i)=>[f,d[1][i]]).filter(p=>p[0]>=xr[0]*.99&&p[0]<=xr[1]*1.01).map(p=>X(p[0]).toFixed(1)+","+Y(Math.max(yr[0],Math.min(yr[1],p[1]))).toFixed(1)).join("L")}"/>`});
v.innerHTML=h+`<line class="h" y1="${T}" y2="${H-b}" stroke="var(--muted-foreground)" visibility="hidden"/>`;v.setAttribute("viewBox",`0 0 ${W} ${H}`);
v.onpointermove=e=>{const B=c.getBoundingClientRect(),f=Math.exp(a0+(a1-a0)*Math.max(0,Math.min(1,(e.clientX-B.left-l)/(W-l-R)))),n=v.querySelector(".h");n.setAttribute("x1",X(f));n.setAttribute("x2",X(f));n.setAttribute("visibility","visible");
t.innerHTML=fz(Math.round(f/10)*10)+Q.map(s=>{const d=s[key];let i=0;while(i<d[0].length-2&&d[0][i+1]<f)i++;const w=Math.max(0,Math.min(1,(f-d[0][i])/(d[0][i+1]-d[0][i])));return `<br>${s.name}: ${(d[1][i]*(1-w)+d[1][i+1]*w).toFixed(u=="dB"?1:0)} ${u}`}).join("");t.style.display="block";t.style.left=Math.max(0,Math.min(B.width-t.offsetWidth,e.clientX-B.left+12))+"px";t.style.top=(e.clientY-B.top-t.offsetHeight-8)+"px"};
v.onpointerleave=()=>{t.style.display="none";v.querySelector(".h").setAttribute("visibility","hidden")}}).observe(v)});
</script>"""
if len(sys.argv) > 1:
    P(sys.argv[1]).write_text(html.replace("__S__", json.dumps(S)).replace("__B__", json.dumps(base)).replace("__P__", json.dumps(PAN)))
