"""HTML gallery for the C4 (identical-quadrant) search in runs/c4.

For each family's best design: the Full-tier score and beamwidth, the
four quadrants (dowels placed by quarter turns) as an exploded 3D view
with quadrant 1 (the mold master) highlighted, the quadrant/seam match
and the casting numbers. Also writes per design: design.json,
quarter-master.stl (one quadrant, cast four times) and full.stl.

    python/.venv/bin/python scripts/dev/c4_gallery.py [--runs runs/c4] [--out .context/c4]
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import math
import time
from pathlib import Path

import numpy as np

from waveopt_studio import export, geometry, split
from waveopt_studio.jobs import JobManager
from waveopt_studio.rust_bem import RustBem

ROOT = Path(__file__).resolve().parents[2]
CONCRETE_G_CM3 = 2.3
PIN_D, PIN_DEPTH = 6.0, 12.0  # stainless/fibreglass dowels for concrete
THREE = "https://cdn.jsdelivr.net/npm/three@0.170.0"


def analysis(mgr: JobManager, design: dict, tier: str) -> dict:
    job = mgr.submit(design, tier, "rust", supersede=False)
    while job.state not in ("done", "error", "cancelled"):
        time.sleep(0.2)
    if job.state != "done":
        raise RuntimeError(job.error)
    return job.analysis


def quantize(meshes: list) -> dict:
    vs = [np.asarray(m.to_mesh().vert_properties)[:, :3].astype(float) for m in meshes]
    lo = np.min([v.min(axis=0) for v in vs], axis=0)
    hi = np.max([v.max(axis=0) for v in vs], axis=0)
    parts = []
    for m, v in zip(meshes, vs):
        q = np.round((v - lo) / np.maximum(hi - lo, 1e-9) * 65535).astype("<u2")
        idx = np.asarray(m.to_mesh().tri_verts).astype("<u4")
        parts.append({"pos": base64.b64encode(q.tobytes()).decode(), "idx": base64.b64encode(idx.tobytes()).decode()})
    return {"lo": lo.round(3).tolist(), "hi": hi.round(3).tolist(), "parts": parts}


def describe(d: dict) -> list[list[str]]:
    rim = d["rim"]
    shape = {"rectangle": f"rounded square, r {rim['corner_radius']:.0f} mm", "oval": "circle",
             "superellipse": f"superellipse n {rim['exponent']:.1f}"}[rim["shape"]]
    rows = [["Mouth", f"{rim['width']:.0f} × {rim['height']:.0f} mm {shape}"], ["Depth", f"{d['depth']:.0f} mm (+{d['print']['rear_thickness']:.0f} mm rear)"]]
    for c in d["creases"]:
        if c["kind"] == "peaks":
            what = f"{2 * c['harmonic']} sharp {'valleys' if c['amplitude_deg'] < 0 else 'ridges'}"
        else:
            what = f"{c['harmonic']} ridges + {c['harmonic']} valleys"
        rows.append(["Creases", f"{what}, {abs(c['amplitude_deg']):.1f}° deep, sharpness {c['sharpness']:.1f}"])
    if d.get("crease_twist_deg"):
        hand = "counter-clockwise" if d["crease_twist_deg"] > 0 else "clockwise"
        rows.append(["Twist", f"{abs(d['crease_twist_deg']):.0f}° {hand} (throat → mouth)"])
    f = d["flutes"]
    rows.append(["Flutes", f"{f['count']} flutes, {abs(f['depth']):.1f} mm deep, sharpness {f['sharpness']:.1f}, over {100 * f['start']:.0f}–{100 * f['end']:.0f}% of depth"])
    p = d["profile"]
    rows.append(["OS-SE", f"reach {p['guide_fraction']:.2f}, k {p['os_k']:.2f}, s {p['term_s']:.2f}, n {p['term_n']:.1f}, morph {d['morph']['rate']:.1f}"])
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=str(ROOT / "runs" / "c4"))
    ap.add_argument("--out", default=str(ROOT / ".context" / "c4"))
    ap.add_argument("--threads", type=int, default=6)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mgr = JobManager({"rust": RustBem(threads=a.threads)})
    items = []
    for path in sorted(Path(a.runs).glob("[A-Z].json")):
        r = json.loads(path.read_text())
        if not r.get("design"):
            print("skip", path.name, "(no result)")
            continue
        d = r["design"]
        slug = r["name"].lower().replace(" ", "-")
        print("build", r["key"], r["name"], flush=True)
        full = analysis(mgr, d, "full")
        quick = analysis(mgr, d, "quick")
        chk = geometry.check(d)
        parts, kit = split.print_kit(d, c4=True, pin_diameter=PIN_D, pin_depth=PIN_DEPTH)
        q = [parts[f"quarter-{i}"] for i in range(1, 5)]
        ddir = out / slug
        ddir.mkdir(exist_ok=True)
        (ddir / "design.json").write_text(json.dumps(d, indent=2))
        (ddir / "quarter-master.stl").write_bytes(export.stl_bytes(q[0]))
        (ddir / "full.stl").write_bytes(export.stl_bytes(parts["full"]))
        qrep = kit["parts"]["quarter-1"]
        frep = kit["parts"]["full"]
        items.append({
            "key": r["key"], "slug": slug, "name": r["name"], "blurb": r["blurb"],
            "score": full["score"], "quick": quick["score"], "verdict": full["verdict"],
            "freqs": full["freqs"], "beamwidth_h": full["beamwidth_h"], "beamwidth_v": full["beamwidth_v"],
            "median_bw": full["median_beamwidth"], "pc_hz": full["pattern_control_hz"],
            "subscores": full["subscores"], "weights": full["weights"],
            "notes_good": full["notes_good"], "notes_bad": [n for n in full["notes_bad"] if not n.startswith("Mesh underresolved")],
            "di": full["spin"]["spdi"], "lobing_db": full["lobing_db"],
            "symmetry": chk["symmetry"], "spec": describe(d),
            "draft_deg": math.degrees(math.atan(chk["min_flare_slope"])), "crease_r": chk["min_crease_radius_mm"],
            "plate_mm": chk["plate_size_mm"],
            "quarter_mm": qrep["size_mm"], "quarter_cm3": qrep["volume_cm3"], "full_cm3": frep["volume_cm3"],
            "pins": len(kit["pins"]), "quadrant_mismatch": max(kit["quadrant_mismatch"]), "seam_mismatch": kit["seam_mismatch"],
            "evals": r["evals"], "mesh": quantize(q),
        })
        print(f"   full {full['score']} quick {quick['score']} seam {kit['seam_mismatch']:.4f} quad {max(kit['quadrant_mismatch']):.4f}", flush=True)
    items.sort(key=lambda it: -it["score"])
    meta = {"density": CONCRETE_G_CM3, "pin": [PIN_D, PIN_DEPTH], "generated": time.strftime("%Y-%m-%d %H:%M")}
    ref = Path(a.runs) / "reference.json"
    if ref.exists():
        meta["reference"] = json.loads(ref.read_text())
    page = TEMPLATE.replace("__THREE__", THREE).replace("__TITLE__", html.escape("C4 concrete waveguides · identical quadrants"))
    page = page.replace("__DATA__", json.dumps({"meta": meta, "items": items}).replace("</", "<\\/"))
    (out / "index.html").write_text(page)
    (out / "summary.json").write_text(json.dumps([{k: v for k, v in it.items() if k not in ("mesh", "freqs", "beamwidth_h", "beamwidth_v", "di")} for it in items], indent=1))
    print("wrote", out / "index.html")


TEMPLATE = (Path(__file__).with_name("c4_gallery.html")).read_text()

if __name__ == "__main__":
    main()
