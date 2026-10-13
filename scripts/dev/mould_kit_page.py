"""Step-by-step HTML page for a mould kit made by mould_kit.py.

    python/.venv/bin/python scripts/dev/mould_kit_page.py <kit dir>   # -> <kit dir>/index.html

Each step is a 3D scene built from the kit's STLs (printed parts,
the master and the preview silicone pieces) next to its instructions.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import numpy as np
import trimesh

THREE = "https://cdn.jsdelivr.net/npm/three@0.170.0"

# Colours by role (not by series): master/epoxy, silicone, printed tooling.
ROLE = {"master": "#86aee3", "silicone": "#e9b44c", "silicone2": "#d9894a", "print": "#b4b1a9", "metal": "#9aa3ad", "epoxy": "#86aee3"}


def mesh(path: Path) -> dict:
    t = trimesh.load(path)
    v = np.asarray(t.vertices, float)
    f = np.asarray(t.faces, np.uint32)
    lo, hi = v.min(axis=0), v.max(axis=0)
    q = np.round((v - lo) / np.maximum(hi - lo, 1e-9) * 65535).astype("<u2")
    return {"lo": lo.round(3).tolist(), "hi": hi.round(3).tolist(), "pos": base64.b64encode(q.tobytes()).decode(), "idx": base64.b64encode(f.astype("<u4").tobytes()).decode()}


def main(kit: Path) -> None:
    rep = json.loads((kit / "kit.json").read_text())
    names = [p.stem for p in kit.glob("*.stl")] + [f"{d}/{p.stem}" for d in ("parts", "preview") for p in (kit / d).glob("*.stl")]
    meshes = {n.split("/")[-1] if n.startswith("parts/") else n: mesh(kit / f"{n}.stl") for n in names}
    jobs = rep["jobs"]
    z = rep["z"]
    flip = {"rx": 180}  # mouth down
    steps = [
        {
            "title": "1 · Print: two jobs",
            "text": [
                f"Job 1, job-1-master-and-dividers.stl ({' × '.join(f'{v:.0f}' for v in jobs['job-1-master-and-dividers.stl']['size_mm'])} mm): the master, mouth up, plus the two dividers lying flat with their bumps up. No supports. Use 0.12–0.16 mm layers for the horn surface and 3+ walls. Sand the master smooth, then seal it (shellac, clear coat or XTC-3D) so platinum silicone cures against it.",
                f"Job 2, job-2-frame-with-box-a-inside.stl ({' × '.join(f'{v:.0f}' for v in jobs['job-2-frame-with-box-a-inside.stl']['size_mm'])} mm): the jacket frame with box-a printed inside it, 6.7 mm apart. Use 0.2–0.28 mm layers; PLA or PETG.",
                "Both plates need a 256 × 256 mm bed. The single parts are in parts/ if yours is smaller. Have the adapter plate cut from 6 mm aluminium (adapter-plate.dxf; countersink the four Ø6.6 holes on the face that meets the horn). It is also the drilling template for the rear holes.",
            ],
            "items": [
                {"m": "job-1-master-and-dividers", "c": "master", "at": [0, 0, 0]},
                {"m": "job-2-frame-with-box-a-inside", "c": "print", "at": [300, 0, 0]},
                {"m": "adapter-plate", "c": "metal", "at": [520, 40, 0]},
            ],
            "view": [0.2, -0.9, 0.75],
        },
        {
            "title": "2 · Pour the core (silicone A)",
            "text": [
                "Stand the master on its rear (driver) face inside box-a, mouth up, and fix it down with a dab of hot glue so it can't float. Seal the cut-face seams against the tub walls with plasticine or petroleum jelly.",
                f"Pour platinum silicone (Shore 20–30A) slowly into the bowl until it is 10 mm over the faceplate — the tub rim. About {rep['silicone_g']['A'] / 1000:.2f} kg. Degas if you can.",
                "After it cures, slide master + core out of the tub together. Leave the core in the bowl.",
            ],
            "items": [
                {"m": "master-quadrant", "c": "master", "at": [0, 0, 0]},
                {"m": "preview/silicone-a", "c": "silicone", "at": [0, 0, 0]},
                {"m": "box-a", "c": "print", "at": [0, 0, 0], "ghost": True},
            ],
            "view": [0.9, -0.75, 0.75],
        },
        {
            "title": "3 · Pour the jacket (silicone B, two halves)",
            "text": [
                "Stand master + core on a flat board (glass, melamine), with a dab of hot glue under the rear face and a thin bead of clay around its edge. Slide each divider in along the diagonal until it touches the master and core. Lower the frame over everything so the dividers' outer edges drop into its slots, leaving 10 mm between the frame and each cut face (use a ruler as a spacer). Seal the frame's foot to the board with hot glue.",
                f"Pour half B1 (the side the divider bumps face) to the frame rim — {rep['silicone_g']['B1'] / 1000:.2f} kg. Pour slowly down the frame wall so air under the faceplate's 15° gusset escapes outward.",
                f"When it has cured, lift the frame, slide the dividers out, put the frame back, brush mould release (or petroleum jelly) on B1's split face and on the core's top, and pour B2 — {rep['silicone_g']['B2'] / 1000:.2f} kg. The bumps leave keys that lock B1 and B2 together.",
            ],
            "items": [
                {"m": "master-quadrant", "c": "master", "at": [0, 0, 0]},
                {"m": "preview/silicone-a", "c": "silicone", "at": [0, 0, 0]},
                {"m": "preview/silicone-b1", "c": "silicone2", "at": [0, 0, 0]},
                {"m": "divider-2", "c": "print", "at": [0, 0, 0]},
                {"m": "divider-1", "c": "print", "at": [0, 0, 0]},
                {"m": "jacket-frame", "c": "print", "at": [0, 0, 0], "ghost": True},
            ],
            "view": [0.95, -0.45, 0.7],
        },
        {
            "title": "4 · Demould the master",
            "text": [
                "Slide B1 and B2 off sideways, each straight away from the diagonal split. They clear the waist between the driver boss and the faceplate this way, which no straight lift would.",
                "Lift the master off the core (shown mouth down, as it sits for casting). The bowl has at least 3.7° of draft. The mould is three pieces: A, B1, B2.",
            ],
            "items": [
                {"m": "master-quadrant", "c": "master", "at": [0, 0, 80], "rot": flip},
                {"m": "preview/silicone-a", "c": "silicone", "at": [0, 0, 0], "rot": flip},
                {"m": "preview/silicone-b1", "c": "silicone2", "at": [80, 80, 0], "rot": flip},
                {"m": "preview/silicone-b2", "c": "silicone2", "at": [-80, -80, 0], "rot": flip},
            ],
            "view": [0.95, -0.8, 0.6],
        },
        {
            "title": "5 · Cast (epoxy), four times",
            "text": [
                "Turn the mould mouth down: core A slab-down on a level bench, B1 + B2 around it, jacket-frame around them as the mother mould. Strap or tape the frame.",
                f"Pour casting epoxy into the open rear face. One quadrant takes about {rep['quadrant_epoxy_g']:.0f} g. The thickest section is {rep['thickest_section_mm']:.0f} mm, so use a slow deep-pour/casting resin rated for at least 30–50 mm, or add filler (e.g. aluminium or silica powder) to cut exotherm. With the mouth down, every surface the epoxy rises against slopes upward to the open face, so air escapes on its own. A pressure pot helps.",
                "Overfill a little and sand the rear face flat afterwards. Repeat four times; all four castings are the same part.",
            ],
            "items": [
                {"m": "master-quadrant", "c": "epoxy", "at": [0, 0, 0], "rot": flip},
                {"m": "preview/silicone-a", "c": "silicone", "at": [0, 0, 0], "rot": flip},
                {"m": "preview/silicone-b1", "c": "silicone2", "at": [0, 0, 0], "rot": flip, "ghost": True},
                {"m": "preview/silicone-b2", "c": "silicone2", "at": [0, 0, 0], "rot": flip, "ghost": True},
            ],
            "view": [0.95, -0.7, 0.55],
        },
        {
            "title": "6 · Drill, assemble, mount the DE250",
            "text": [
                f"Every casting comes out with 0.8 mm drill-point dimples, so no jigs are needed. Seam dowels: rest the part on one cut face on the drill-press table (the two cut faces are exactly 90° apart) and drill Ø6 × 12 mm into the other at its {len(rep['dowels'])} dimples. Turn it over and repeat.",
                "Glue the four quarters with epoxy and dowels on a flat plate, mouth down. Check the throat bore with a 25 mm dowel before it sets.",
                "Faceplate: drill Ø5.5 at the three front-face dimples per quarter and countersink. Rear: centre the aluminium adapter plate on the throat with a 25 mm dowel, put its four Ø5.5 holes mid-quadrant (45° off the seams) and spot-drill through them, then drill Ø4.2. Tap M5, or open the holes up for glue-in M5 brass inserts.",
                "Driver: bolt the DE250 to the adapter plate with two M6 countersunk screws on the Ø76 circle (screw heads on the horn side). Then fix the plate to the horn with four M5 screws on Ø140, reached from behind, outside the driver body.",
            ],
            "items": [
                {"m": "master-quadrant", "c": "epoxy", "at": [0, 0, 0], "rot4": True},
                {"m": "adapter-plate", "c": "metal", "at": [0, 0, z["rear"] - 6 - 25]},
            ],
            "view": [0.75, -0.85, -0.6],
        },
    ]
    page = TEMPLATE.replace("__THREE__", THREE)
    page = page.replace("__DATA__", json.dumps({"rep": rep, "steps": steps, "meshes": meshes, "colors": ROLE}).replace("</", "<\\/"))
    (kit / "index.html").write_text(page)
    print("wrote", kit / "index.html")


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mould kit · C4 Cross Ribs quadrant</title>
<style>
.viz-root { color-scheme: light; --page:#f9f9f7; --surface-1:#fcfcfb; --text-primary:#0b0b0b; --text-secondary:#52514e; --muted:#898781; --grid:#e1e0d9; --border:rgba(11,11,11,.10); }
@media (prefers-color-scheme: dark) { .viz-root { color-scheme: dark; --page:#0d0d0d; --surface-1:#1a1a19; --text-primary:#fff; --text-secondary:#c3c2b7; --muted:#898781; --grid:#2c2c2a; --border:rgba(255,255,255,.10); } }
body{margin:0} .viz-root{background:var(--page);color:var(--text-primary);font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;min-height:100vh}
header{padding:18px 24px 10px;border-bottom:1px solid var(--border)} header .wrap{max-width:1320px;margin:0 auto}
h1{font-size:19px;margin:0 0 4px;font-weight:600} header p{margin:4px 0;color:var(--text-secondary);max-width:1000px;font-size:13px}
.facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:10px}
.facts div{background:var(--surface-1);border:1px solid var(--border);border-radius:8px;padding:6px 10px}
.facts b{display:block;font-size:18px;font-weight:600;font-variant-numeric:tabular-nums} .facts span{font-size:11px;color:var(--text-secondary)}
main{max-width:1320px;margin:0 auto;padding:16px 24px 64px;display:flex;flex-direction:column;gap:16px}
.step{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;display:grid;grid-template-columns:minmax(420px,1.25fr) minmax(360px,1fr);overflow:hidden}
.view{position:relative;min-height:460px;border-right:1px solid var(--border)} .view canvas{position:absolute;inset:0;width:100%!important;height:100%!important;cursor:grab}
.keys{position:absolute;left:12px;top:10px;display:flex;flex-direction:column;gap:3px;font-size:11px;color:var(--text-secondary)}
.keys span{display:inline-flex;gap:6px;align-items:center} .keys i{width:10px;height:10px;border-radius:2px;display:inline-block}
.info{padding:16px 20px} .info h2{font-size:17px;margin:0 0 8px;font-weight:600} .info ol{margin:0;padding-left:18px;color:var(--text-secondary)} .info li{margin-bottom:8px}
table{border-collapse:collapse;font-size:12px;width:100%;font-variant-numeric:tabular-nums} td{border-top:1px solid var(--grid);padding:3px 6px 3px 0;vertical-align:top} td:first-child{color:var(--text-secondary);white-space:nowrap}
@media (max-width:960px){.step{grid-template-columns:1fr}.view{border-right:0;border-bottom:1px solid var(--border)}}
</style>
<script type="importmap">{"imports":{"three":"__THREE__/build/three.module.js","three/addons/":"__THREE__/examples/jsm/"}}</script>
</head><body><div class="viz-root">
<header><div class="wrap">
<h1>Silicone mould kit · C4 Cross Ribs quadrant (epoxy, B&amp;C DE250)</h1>
<p>Two print jobs. One quadrant master → one three-piece silicone mould (core A, jacket halves B1 + B2) → four identical epoxy castings. A one-plane split cannot release this part: the core silicone narrows towards the throat, and the outer body has a waist between the driver boss and the faceplate. So the core comes off straight and the jacket halves slide off sideways along the diagonal.</p>
<div class="facts" id="facts"></div>
</div></header>
<main id="steps"></main></div>
<script type="application/json" id="data">__DATA__</script>
<script type="module">
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
const { rep, steps, meshes, colors } = JSON.parse(document.getElementById("data").textContent);
const el = (t, a = {}, ...k) => { const e = document.createElement(t); for (const [x, y] of Object.entries(a)) x === "class" ? (e.className = y) : e.setAttribute(x, y); for (const c of k) e.append(c); return e; };
const facts = [
  [`${rep.quadrant_epoxy_g.toFixed(0)} g`, "epoxy per quadrant"],
  [`${(4 * rep.quadrant_epoxy_g / 1000).toFixed(1)} kg`, "epoxy for the horn"],
  [`${((rep.silicone_g.A + rep.silicone_g.B1 + rep.silicone_g.B2) / 1000).toFixed(1)} kg`, "silicone for the mould"],
  [`${rep.thickest_section_mm.toFixed(0)} mm`, "thickest epoxy section"],
  [`${rep.dowels.length * 4}`, `Ø${rep.dowel.diameter} mm dowels`],
  ["Ø160 × 6", "aluminium adapter plate"],
];
const fe = document.getElementById("facts");
for (const [b, s] of facts) fe.append(el("div", {}, el("b", {}, b), el("span", {}, s)));

const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer;
const cache = {};
function geom(name) {
  if (cache[name]) return cache[name];
  const m = meshes[name], q = new Uint16Array(b64(m.pos)), pos = new Float32Array(q.length);
  for (let i = 0; i < q.length; i++) { const a = i % 3; pos[i] = m.lo[a] + (q[i] / 65535) * (m.hi[a] - m.lo[a]); }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setIndex(new THREE.BufferAttribute(new Uint32Array(b64(m.idx)), 1));
  return (cache[name] = toCreasedNormals(g, THREE.MathUtils.degToRad(35)));
}
const LABEL = { master: "Master / casting", epoxy: "Epoxy casting", silicone: "Silicone A (core)", silicone2: "Silicone B (jacket)", print: "Printed tooling", metal: "Aluminium plate" };
const live = new Map();
function scene(card, st) {
  const host = card.querySelector(".view");
  const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  r.setPixelRatio(Math.min(devicePixelRatio, 2)); host.prepend(r.domElement);
  const s = new THREE.Scene(); s.background = new THREE.Color(getComputedStyle(card).getPropertyValue("--surface-1").trim() || "#fcfcfb");
  const grp = new THREE.Group();
  for (const it of st.items) {
    const reps = it.rot4 ? [0, 1, 2, 3] : [0];
    for (const k of reps) {
      const mat = new THREE.MeshStandardMaterial({ color: colors[it.c], roughness: 0.6, transparent: !!it.ghost, opacity: it.ghost ? 0.22 : 1, depthWrite: !it.ghost, side: it.ghost ? THREE.DoubleSide : THREE.FrontSide });
      const o = new THREE.Mesh(geom(it.m), mat);
      const holder = new THREE.Group(); holder.add(o);
      if (it.rot) holder.rotation.x = THREE.MathUtils.degToRad(it.rot.rx);
      holder.rotation.z = (k * Math.PI) / 2;
      holder.position.set(...it.at);
      grp.add(holder);
    }
  }
  const box = new THREE.Box3().setFromObject(grp), c = box.getCenter(new THREE.Vector3()), R = box.getSize(new THREE.Vector3()).length() / 2;
  grp.position.sub(c); s.add(grp);
  s.add(new THREE.HemisphereLight(0xffffff, 0x2a2a28, 0.8));
  const key = new THREE.DirectionalLight(0xffffff, 2.6); key.position.set(-1, 0.8, 1.2); s.add(key);
  const fill = new THREE.DirectionalLight(0xfff4e8, 1.0); fill.position.set(1, -1, 0.4); s.add(fill);
  const cam = new THREE.PerspectiveCamera(30, 1, R / 100, R * 20); cam.up.set(0, 0, 1);
  const v = new THREE.Vector3(...st.view).normalize();
  cam.position.copy(v.multiplyScalar(R / Math.sin(THREE.MathUtils.degToRad(15)) * 1.02));
  const ctl = new OrbitControls(cam, r.domElement); ctl.enableDamping = true;
  const size = () => { const w = host.clientWidth, h = host.clientHeight; r.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); };
  size(); const ro = new ResizeObserver(size); ro.observe(host);
  let raf = 0; const tick = () => { ctl.update(); r.render(s, cam); raf = requestAnimationFrame(tick); }; tick();
  live.set(card, () => { cancelAnimationFrame(raf); ro.disconnect(); ctl.dispose(); r.dispose(); r.forceContextLoss(); r.domElement.remove(); });
}
const io = new IntersectionObserver((es) => { for (const e of es) { const c = e.target; if (e.isIntersecting && !live.has(c)) scene(c, steps[+c.dataset.i]); else if (!e.isIntersecting && live.has(c)) { live.get(c)(); live.delete(c); } } }, { rootMargin: "300px 0px" });
const main = document.getElementById("steps");
steps.forEach((st, i) => {
  const roles = [...new Set(st.items.map((x) => x.c))];
  const keys = el("div", { class: "keys" }, ...roles.map((rl) => { const b = el("i"); b.style.background = colors[rl]; return el("span", {}, b, LABEL[rl]); }));
  const info = el("div", { class: "info" }, el("h2", {}, st.title), el("ol", {}, ...st.text.map((t) => el("li", {}, t))));
  if (i === 5) {
    const t = el("table");
    const rows = [
      ["Driver", "B&C DE250-8: 25 mm (1\") exit; 2× M6 tapped on Ø76 mm at 180° (plus 3× M6 on Ø57, unused); body Ø120 mm"],
      ["Horn throat", "Ø25.4 mm straight bore, 14 mm in the casting + 6 mm in the plate"],
      ["Plate → driver", "4× Ø6.6 countersunk (90°) on Ø76 at 0/90/180/270°: any opposite pair takes the DE250's 2 bolts. Use M6 × 12 countersunk screws, after checking the driver's thread depth."],
      ["Plate → horn", `4× Ø5.5 on Ø${rep.plate_screws.circle} at ${rep.plate_screws.angles_deg.map((a) => a.toFixed(0) + "°").join("/")}, mid-quadrant, off the seams; M5 heads clear the Ø120 driver body by 5.75 mm`],
      ["Seam dowels", rep.dowels.map((d) => `r ${d.r.toFixed(0)}, z ${d.z.toFixed(0)}`).join(" · ") + " mm (same on both faces)"],
    ];
    for (const [a, b] of rows) t.append(el("tr", {}, el("td", {}, a), el("td", {}, b)));
    info.append(t);
  }
  const card = el("section", { class: "step", "data-i": i }, el("div", { class: "view" }, keys), info);
  main.append(card); io.observe(card);
});
window.__ready = true;
</script></body></html>
"""

if __name__ == "__main__":
    main(Path(sys.argv[1]))
