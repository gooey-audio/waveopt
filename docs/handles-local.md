# Handles: picking this up locally, and generating options fast

This is everything needed to carry on the climbing-hold handle work on a machine with a GPU. The generator is
plain TypeScript (no wasm, no server) and runs from Node scripts; the path tracer is `gooey-3d render`
(gooey-audio/3d).

- **Generator:** `web/src/handles/{params,sdf,rock,mesh}.ts`. It takes the design parameters, builds a distance
  field, meshes it into a watertight STL and runs the bolt and undercling checks.
- **Scripts:** `scripts/handles/`
  - `batch.ts`: plan a batch, check it, mesh it.
  - `export.ts`: designs JSON → STLs.
  - `contact_sheet.py`: path-trace and compose a sheet.
  - `slice.ts`, `folds.ts`, `islands.ts`: quick diagnostics.
- **Designs so far:** `examples/handles/`
  - `rock.json`: the first sheet, 50 lithologies × archetypes.
  - `smooth.json`: the river-form sheet, with your favourites.
  - `undercling.json`: the 30 brow-and-pocket undercling adjustments of 44, 32 and 18 (superseded).
  - `overhang.json`: 30 overhangs of 44, 32 and 18: the stone's own lower edge lifted off the panel.
  - `overhang-near.json`: 48 mutations around the best eight of those.
- **Background:** [handles.md](handles.md) covers every control, the bolt checks and the mesher, and
  [handles-rock.md](handles-rock.md) has the rock research.
- **The `/handles` page** (live sliders in the browser) is in the stacked PR on top of this one.

## Setup

```sh
# waveopt
cd web && npm ci                  # vite-node, three, vitest
python3 -m pip install pillow     # contact sheets

# gooey-audio/3d: the gooey-3d CLI (render-only build skips Manifold's cmake/C++)
cargo build --release -p gooey-3d --no-default-features --features render   # Metal on a Mac
export GOOEY_3D=$PWD/target/release/gooey-3d    # contact_sheet.py picks it up (or put gooey-3d on PATH)
```

Finishes come from `scripts/handles/finishes.json` (a `gooey-materials/v1` library; `gooey-3d render materials
--library scripts/handles/finishes.json` lists them). gooey-3d has no `concrete` texture kind yet, so
`concrete/*` there are stand-ins with speakers' colours and roughness on a `fibre` texture (it streaks a little
on flat cut faces); `--material plain/stone` is untextured, for judging shape. Any one-off look works too:
`--material '#9a958c'` or `--material '{"finish":"concrete/cast","color":"#55534f"}'`.

All the `vite-node` commands below run from `web/` with `--root ..`.

## The fast loop

```sh
cd web

# 1. Plan and check without meshing (instant): see what a seed or style gives
npx vite-node --root .. ../scripts/handles/batch.ts --style smooth --n 50 --seed 12 --check --out ../runs/handles/s12

# 2. Draft meshes, about 0.4 s a design at 1.1 mm
npx vite-node --root .. ../scripts/handles/batch.ts --style smooth --n 50 --seed 12 --cell 1.1 --budget 300000 --out ../runs/handles/s12

# 3. Draft sheet: hero view only, 400 px, 16 spp, several renderer processes
python3 ../scripts/handles/contact_sheet.py ../runs/handles/s12 --draft --jobs 4

# 4. Re-make your picks properly and render them in full
npx vite-node --root .. ../scripts/handles/export.ts ../runs/handles/s12/designs.json --pick 7,19,33 --cell 0.5 --section --out ../runs/handles/s12-picks
python3 ../scripts/handles/contact_sheet.py ../runs/handles/s12-picks --spp 256 --hero 900 --columns 3
```

**More options like these:** mutate around picked designs. Rock type and mounting stay; the seed and the
sliders move. `--amount` is how far (0.1 is close, 0.5 is wild) and `--lock` keeps groups fixed (Size, Grip,
Rock, Fractal, Erosion, Organic, Surface…).

```sh
npx vite-node --root .. ../scripts/handles/batch.ts --style mutate --base ../examples/handles/smooth.json \
    --pick 44,32,18 --per 16 --n 48 --amount 0.2 --lock Size --cell 1.1 --budget 300000 --out ../runs/handles/near-favs
python3 ../scripts/handles/contact_sheet.py ../runs/handles/near-favs --draft --jobs 4
```

`--pick` indexes are each designs file's `index`. For the `variants` and `mutate` outputs, the slug carries the
base and a letter, e.g. `44h-sloper`. Every design also has a `link` (`/handles#h=…`) that opens it in the page.

**For casting or printing:** export at 0.32 mm; the flat back lies on z = 0. The mesh is set by `--cell` (target
cell, mm) and `--budget` (most grid samples; past it the cell grows, and `export.ts` prints the cell it got).
Surface detail defaults to two cells, so a finer mesh also resolves finer relief and grain (bumpy); add
`--detail 1.8` to keep the detail of a ~0.9 mm draft and get a smooth, fine mesh.

```sh
npx vite-node --root .. ../scripts/handles/export.ts ../examples/handles/smooth.json --pick 44,32,18 --cell 0.32 --out ../runs/handles/cast
```

The same parameters always give the same hold. `export.ts` at 0.5 mm reproduces the sheet STLs byte for byte.

## Where the time goes

Measured in the cloud sandbox: 4 CPU cores and no GPU, so the renderer (then speakers' `tools/render`) ran on
lavapipe (software Vulkan).

| Step | Time |
|------|------|
| Build a design and run its bolt and undercling checks | 0.03 s |
| Plan and check a batch (`--check`), 50 designs | a few seconds |
| Mesh at 1.1 mm (draft, ~30k triangles) | 0.4 s |
| Mesh at 0.5 mm (sheet, ~170k triangles) | 2–15 s (rock lithologies at the slow end) |
| Mesh at 0.32 mm (export) | longer: about 2.5× the samples of 0.5 mm |
| Path trace a 520 px view at 64 spp, CPU | 40–60 s |
| Path trace a 260 px view at 48 spp, CPU | ~10 s |
| Renderer start-up and geometry, per view | ~0.5 s |

So a full 50-design sheet (150 views) took about 55 min, nearly all of it path tracing.

**Measured on an M4 Pro (Metal), gooey-3d:** 90 views of 30 designs at 128 spp (hero 520 px) in 16 s with
`--jobs 4`; a `--draft` sheet of 30 in under 3 s. One `gooey-3d render stl` is about 0.6 s, of which 0.4 s is
tracing. (`gooey-3d render sheet` renders its tiles one after another in one process: 90 tiles took 40 s, so
`contact_sheet.py` runs separate processes instead.) Meshing is now the slow step: ~3 s a design at 0.5 mm, ~1.5 s at 0.7 mm, ~0.8 s
at 1.1 mm (the overhang's bent field costs more than a plain one). The renderer's README
puts a 1600 px, 1024 spp shot at about 50 s on an M4 Pro. A 520 px, 64 spp view is roughly 1/200 of that work, so
on the Mac's GPU it should take well under a second, a full sheet a minute or two and a `--draft` seconds. This
is an estimate, not a measurement.

If you still have to use a CPU:

- `--jobs 2` (lavapipe uses about half of 4 cores per process);
- `--draft` while choosing;
- 16–24 spp;
- don't run the tests at the same time.

## The data files

`examples/handles/*.json` (and every batch's `designs.json`) hold:

```jsonc
{
  "about": "...", "seed": 11, "n": 50,
  "designs": [{
    "index": 44, "slug": "44-river-sloper", "link": "/handles#h=…",
    "params": { /* HandleParams: everything that defines the hold */ },
    "size": [92.7, 73.4, 32.3], "volume_cm3": 78, "tris": 149908, "cell": 0.5,
    "bolts": [{ "x": 0, "y": -5.2, "column": 33.1, "seat": 17.1, "washer": [24, 2], ... }],
    "undercling": { "gap": 18, "reach": 36, "lip": 16, "stress": 1.5, "sf": 2.2 },  // when set
    "warnings": [], "notes": ["M8 socket cap bolt on a 24 mm DIN 9021 washer: ..."]
  }]
}
```

To edit a design by hand: change `params`, then run `export.ts` on the file. `normalize()` clamps everything into
range and fills fields added since (older files keep working).

## Main knobs for the look you liked

- **The favourites' character:** the `river` rock settings.
  - `weathering` 0.8–1 and `abrasion` 0.75–1: rounded, worn.
  - `roughness` 0–0.5: just a swell.
  - `facets` 2–7 with `facetDepth` 0.18–0.36: soft planes.
  - `blend` 8–13.
- **Overall form:** `asym` (taper), `bend`, `lean` (shear up or down the wall) and `warp` / `warpScale`.
- **Overhang today:**
  - `undercut`, `undercutGap`, `undercutLip`, `undercutHook`: a brow plus a finger pocket.
  - On a `jug`, `incut`, `lip` and `depth` (up to 1.4).

## Overhang: the rock's own lower edge, lifted

Done (see [handles.md](handles.md#overhang-the-stones-own-lower-edge-lifted)). The brow and slot are replaced by
the `overhang*` sliders: a band along the lower edge is lifted off the panel, so the stone's flat back becomes the
pocket roof and the lip is the stone's own rim, an arched opening under one continuous stone.

```sh
# 30 graded overhangs of the favourites (about 90 s at 0.5 mm; use --cell 1.1 for drafts)
npx vite-node --root .. ../scripts/handles/batch.ts --style overhang --base ../examples/handles/smooth.json \
    --pick 44,32,18 --per 10 --n 30 --cell 0.5 --budget 8000000 --section --out ../runs/handles/overhang
python3 ../scripts/handles/contact_sheet.py ../runs/handles/overhang --views undercling --spp 128 --jobs 4

# More like the good ones (indices into overhang.json; the overhang sliders mutate too)
npx vite-node --root .. ../scripts/handles/batch.ts --style mutate --base ../examples/handles/overhang.json \
    --pick 3,5,10,13,15,23,25,30 --per 6 --n 48 --amount 0.18 --lock Size,Rock --cell 0.7 --budget 3000000 \
    --section --out ../runs/handles/overhang-near
python3 ../scripts/handles/contact_sheet.py ../runs/handles/overhang-near --views undercling --spp 96 --jobs 4 --columns 6

# A section, and one slider at a time
npx vite-node --root .. ../scripts/handles/slice.ts x '{"from":"overhang:3","overhangTilt":0.2,"sx":-15}'
```

What the sheets taught:

- **Arch, not plateau:** lift tapering across the length (`1 − smoothstep(0.15, 1, |u|)`) gives the arched opening;
  a flat plateau gives a boxy slot with vertical sides.
- **Seat:** lift below a few mm has to stay seated, or the sides get hairline slits that mesh ragged.
- **Bolt:** moving the bolt up past the whole hinge put 18's counterbore on the slope (a broken-looking
  recess and a crest). It now clears only the opened pocket.
- **Top follows** 0.3–0.5 reads best; at 1 the old peak rises into a crest (18 has its peak near the lower
  edge, so it crests most easily).
- **Thin holds (32):** the long, gap ≥ 22 rows can fall under ×2 strength: add Lip bulk or raise Top follows.

**Near-finals:** `examples/handles/overhang-finals.json` holds the overhang5 sheet's picks (44c, 44e, 44i, 32c,
32e, 32i, 18c, 18j). They use the round-arch taper (`overhangArch` 0: lift highest at the centre); the graded
sheet above uses 1 (full lift across the middle). Smooth, fine STLs (0.30–0.36 mm, 0.5–0.7 M triangles, ~10 s
each, watertight, flat back on z = 0):

```sh
npx vite-node --root .. ../scripts/handles/export.ts ../examples/handles/overhang-finals.json \
    --cell 0.3 --detail 1.8 --budget 60000000 --section --out ../runs/handles/finals
```

**Bolting the near-finals:** one M8 × 40 socket cap screw each (seat 13 mm above the flat back), for a ½"
(12.7 mm) panel: 24 mm DIN 9021 washer under the head, flat washer and M8 nylock inside.

**Silicone mould box:** `scripts/handles/mould-box.js` is a gooey-3d cad (Replicad) script for the walls of a
one-piece block mould: a rounded-rectangle ring with a foot flange and a fill-line groove, no floor (glue it to a
board). The defaults fit 18j with 8 mm of silicone round its outline and over its top (~650 cm³):

```sh
gooey-3d cad build scripts/handles/mould-box.js --out runs/handles/mould-box-18j
```

Ideas not tried yet: a joint plane cutting the lifted band (a flake scar on the lip); a slight twist of the lift
along x (one end lifting more, like a stone resting at an angle); letting the edge lift on the upper or side edges
too (side pulls).

## Checks and tests

```sh
cd web && npx vitest run tests/handles.test.ts    # 34 tests: closed meshes, flat backs, bolts, lithologies, undercling, overhang
npx vite-node --root .. ../scripts/handles/islands.ts ../runs/handles/s12   # any loose fragments in a batch
```
