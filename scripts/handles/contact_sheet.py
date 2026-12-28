#!/usr/bin/env python3
"""Path-traced contact sheet of a handle batch (scripts/handles/batch.ts).

Each STL is rendered from three angles with gooey-3d (gooey-audio/3d, `gooey-3d render stl`,
a GPU path tracer) in one finish from scripts/handles/finishes.json, then the views are laid
out as captioned cards on one sheet:

  hero     three-quarter view from above the gripping edge
  profile  low side view: projection off the wall and the incut
  face     straight at the face, as a climber sees it on the wall (top of the hold up)

    export GOOEY_3D=~/gooey-3d/target/release/gooey-3d     # or have gooey-3d on PATH
    python3 scripts/handles/contact_sheet.py runs/handles/sheet --jobs 4

Renders are cached in <dir>/views/ (re-run to resume; --force to redo). Needs Pillow.

Faster: --jobs N runs N renderer processes at once; --draft renders only the hero view at
400 px and 16 spp (the other two cells stay blank), for picking before a full render.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Renderer coordinates with --up z: the hold lies on its back, x along the wall,
# render +y is out of the wall, render -z is up the wall (the gripping edge and a
# jug's scoop face that way).
VIEWS = {
    "hero": {"view": "0.42,0.78,-0.82", "fov": 20, "aspect": 1.25},
    "profile": {"view": "1,0.2,0.06", "fov": 20, "aspect": 1.25},
    "face": {"view": "0.001,1,0.012", "fov": 20, "aspect": 1.25},
}


def font(paths, size):
    for p in paths:
        if p and Path(p).is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)


# Undercling sheets: the finger pocket opens down the wall (render +z), so look up into it
# from low on that side; a cross-section (the half model, seen from +x) shows the gap, reach
# and lip; and the hold from above for its overall look.
UNDERCLING_VIEWS = {
    "hero": {"view": "0.38,0.32,1", "fov": 20, "aspect": 1.25},
    "profile": {"view": "1,0.06,0.0001", "fov": 20, "aspect": 1.25, "stl": "section"},
    "face": {"view": "0.42,0.78,-0.82", "fov": 20, "aspect": 1.25},
}


def material_spec(args) -> str:
    """A gooey-3d material spec: the finish, recoloured with --color if given."""
    if args.color:
        return json.dumps({"finish": args.material, "color": args.color})
    return args.material


def render(args, stl: Path, view: str, out: Path, width: int, spp: int):
    v = VIEWS[view]
    cmd = [
        args.gooey_3d, "render", "stl", str(stl), "--library", str(args.library), "--material", material_spec(args),
        "--up", "z", "--view", v["view"], "--fov", str(v["fov"]), "--spp", str(spp), "--width", str(width),
        "--aspect", str(v["aspect"]), "--background", args.background, "--set", f"camera.padding={args.padding}",
        "--quiet", "--out", str(out),
    ]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode:
        raise SystemExit(f"gooey-3d failed on {stl.name} ({view}):\n{r.stderr.strip()}\n$ {' '.join(cmd)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="batch output (designs.json + STLs)")
    ap.add_argument("--gooey-3d", default=os.environ.get("GOOEY_3D", "gooey-3d"), help="gooey-3d binary (gooey-audio/3d); default $GOOEY_3D, else on PATH")
    ap.add_argument("--library", type=Path, default=Path(__file__).resolve().parent / "finishes.json", help="gooey-materials/v1 finish library")
    ap.add_argument("--material", "--finish", dest="material", default="concrete/cast", help="finish name from the library (or a #hex colour)")
    ap.add_argument("--color", default=None, help="recolour the finish")
    ap.add_argument("--background", default="#d8d5ce")
    ap.add_argument("--spp", type=int, default=64)
    ap.add_argument("--padding", type=float, default=0.22, help="camera padding around each hold")
    ap.add_argument("--hero", type=int, default=520, help="hero view width (px); the side views are half")
    ap.add_argument("--columns", type=int, default=5)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--only", default="", help="comma-separated design indices (1-based)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--jobs", type=int, default=1, help="renderer processes at once")
    ap.add_argument("--draft", action="store_true", help="hero view only, 400 px, 16 spp")
    ap.add_argument("--compose-only", action="store_true")
    ap.add_argument("--title", default="Concrete climbing-hold handles")
    ap.add_argument("--views", choices=["standard", "undercling"], default="standard", help="undercling: view up into the finger pocket, a cross-section, and from above")
    ap.add_argument("--subtitle", default=None)
    ap.add_argument("--hero-from", choices=["upper", "lower"], default="upper", help="hero camera above the gripping edge (upper) or below the hold (lower: the first rock sheet)")
    args = ap.parse_args()
    if args.hero_from == "lower":
        VIEWS["hero"]["view"] = "0.42,0.78,0.82"
    if args.views == "undercling":
        VIEWS.clear()
        VIEWS.update(UNDERCLING_VIEWS)
    if not args.compose_only and not shutil.which(args.gooey_3d):
        ap.error(f"gooey-3d not found ({args.gooey_3d}): build gooey-audio/3d and set GOOEY_3D, or pass --gooey-3d")
    args.dir = args.dir.resolve()
    if args.out:
        args.out = args.out.resolve()

    meta = json.loads((args.dir / "designs.json").read_text())
    designs = meta["designs"]
    if args.only:
        keep = {int(i) for i in args.only.split(",")}
        designs = [d for d in designs if d["index"] in keep]
    views = args.dir / "views"
    views.mkdir(exist_ok=True)

    if args.draft:
        args.spp, args.hero = 16, 400
    if not args.compose_only:
        t0 = time.time()
        todo = []
        for d in designs:
            for v in (["hero"] if args.draft else VIEWS):
                stl = args.dir / (f"{d['slug']}-section.stl" if VIEWS[v].get("stl") == "section" else f"{d['slug']}.stl")
                out = views / f"{d['slug']}-{v}.png"
                if out.exists() and not args.force and out.stat().st_mtime > stl.stat().st_mtime:
                    continue
                w = args.hero if v == "hero" else args.hero // 2
                spp = args.spp if v == "hero" else max(16, args.spp * 3 // 4)
                todo.append((stl, v, out, w, spp))
        done = 0

        def one(job):
            render(args, *job)
            return job[2].name

        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            for name in pool.map(one, todo):
                done += 1
                print(f"[{done}/{len(todo)}] {name}  {(time.time() - t0) / 60:.1f} min", flush=True)

    compose(args, designs, views, meta)


def compose(args, designs, views, meta):
    # gooey-3d's own font when run from a checkout (crates/render/assets/fonts), else a system mono.
    exe = shutil.which(args.gooey_3d)
    here = Path(exe).resolve().parents if exe else []
    root = next((d for d in here if (d / "crates/render/assets/fonts").is_dir()), None)
    mono = root / "crates/render/assets/fonts/JetBrainsMonoNL-Regular.ttf" if root else None
    fonts = [mono, "/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/liberation-mono/LiberationMono-Regular.ttf"]
    bold = ["/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/liberation-mono/LiberationMono-Bold.ttf"] + fonts
    f_title = font(bold, 34)
    f_name = font(bold, 17)
    f_cap = font(fonts, 13)

    hw = args.hero
    hh = int(hw / VIEWS["hero"]["aspect"])
    sw = hw // 2
    sh = 0 if args.draft else int(sw / VIEWS["profile"]["aspect"])
    pad = 18
    cap_h = 78
    card_w = hw
    card_h = hh + sh + cap_h
    cols = args.columns
    rows = (len(designs) + cols - 1) // cols
    head = 96
    W = pad + cols * (card_w + pad)
    H = head + rows * (card_h + pad) + pad
    bg = args.background
    sheet = Image.new("RGB", (W, H), bg)
    dr = ImageDraw.Draw(sheet)
    dr.text((pad, 24), args.title, font=f_title, fill="#2b2a28")
    sub = args.subtitle or f"{len(designs)} designs · seed {meta.get('seed')} · path traced in {args.material} (gooey-3d) · views: three-quarter, side profile, face · one centre through-bolt on a large washer"
    dr.text((pad, 66), sub, font=f_cap, fill="#5d5a55")
    for k, d in enumerate(designs):
        cx = pad + (k % cols) * (card_w + pad)
        cy = head + (k // cols) * (card_h + pad)
        dr.rectangle([cx - 1, cy - 1, cx + card_w, cy + card_h], outline="#c4c0b8")

        def paste(view, x, y, w, h):
            f = views / f"{d['slug']}-{view}.png"
            if not f.exists():
                dr.rectangle([x, y, x + w - 1, y + h - 1], fill="#cfcbc3")
                return
            im = Image.open(f).convert("RGBA")
            plate = Image.new("RGBA", im.size, bg)
            plate.alpha_composite(im)
            sheet.paste(plate.convert("RGB").resize((w, h), Image.LANCZOS), (x, y))

        paste("hero", cx, cy, hw, hh)
        if sh:
            paste("profile", cx, cy + hh, sw, sh)
            paste("face", cx + sw, cy + hh, sw, sh)
            dr.line([cx, cy + hh, cx + card_w, cy + hh], fill="#c4c0b8")
            dr.line([cx + sw, cy + hh, cx + sw, cy + hh + sh], fill="#c4c0b8")
        p = d["params"]
        ty = cy + hh + sh + 8
        label = d["slug"].split("-")[0] if d.get("base") else f"{d['index']:02d}"
        dr.text((cx + 8, ty), f"{label}  {p['name']}", font=f_name, fill="#2b2a28")
        sx, sy, sz = d["size"]
        dr.text((cx + 8, ty + 24), f"{p['rock']} · {p['archetype']} · {sx:.0f}×{sy:.0f}×{sz:.0f} mm · {d['volume_cm3']:.0f} cm³", font=f_cap, fill="#4a4743")
        mains = [b for b in d["bolts"] if b["kind"] == "main"]
        w = mains[0]["washer"][0] if mains else 0
        bolt = f"{len(mains)}× {p['bolt']} SHCS" + (f" + {w:.0f} mm washer" if w else "") + (f", seat {mains[0]['seat']:.0f} mm" if mains else "")
        warn = "  ⚠" if any(("proud" in x or "misses" in x or "breaks out" in x) for x in d["warnings"]) else ""
        u = d.get("undercling")
        if u:
            bolt = f"gap {u['gap']:.0f} · reach {u['reach']:.0f} · lip {u['lip']:.0f} mm · ×{u['sf']:.1f} at 20 kg · {p['bolt']}"
        dr.text((cx + 8, ty + 42), bolt + warn, font=f_cap, fill="#4a4743")
    out = args.out or (args.dir / "contact-sheet.png")
    sheet.save(out, optimize=True)
    print(f"wrote {out} ({W}×{H})")


if __name__ == "__main__":
    sys.exit(main())
