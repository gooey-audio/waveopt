# Handles: picking this up locally, and generating options fast

This is everything needed to carry on the climbing-hold handle work on a machine with a GPU. The generator is
plain TypeScript (no wasm, no server) and runs from Node scripts; the path tracer is gooey-audio/speakers
`tools/render`.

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
  - `undercling.json`: the 30 overhang adjustments of 44, 32 and 18.
- **Background:** [handles.md](handles.md) covers every control, the bolt checks and the mesher, and
  [handles-rock.md](handles-rock.md) has the rock research.
- **The `/handles` page** (live sliders in the browser) is in the stacked PR on top of this one.

## Setup

```sh
# waveopt
cd web && npm ci                  # vite-node, three, vitest
python3 -m pip install pillow     # contact sheets

# gooey-audio/speakers, branch bhurlow/climbing-holds-concrete-finish (speakers#51: the concrete finishes)
cd tools/render && cargo build --release        # Metal on a Mac
export GOOEY_RENDER=$PWD/target/release/render  # contact_sheet.py picks it up
```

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

**For casting or printing:** export at 0.32 mm; the flat back lies on z = 0.

```sh
npx vite-node --root .. ../scripts/handles/export.ts ../examples/handles/smooth.json --pick 44,32,18 --cell 0.32 --out ../runs/handles/cast
```

The same parameters always give the same hold. `export.ts` at 0.5 mm reproduces the sheet STLs byte for byte.

## Where the time goes

Measured in the cloud sandbox: 4 CPU cores and no GPU, so the renderer ran on lavapipe (software Vulkan).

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

So a full 50-design sheet (150 views) took about 55 min, nearly all of it path tracing. The renderer's README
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

## Next: an overhang that is the rock's own pitch

Feedback on the undercling sheet: the position of the overhang is right, but the brow reads as an oval fused onto
the stone. The fix is to bend the stone instead of adding to it:

1. **Pitch the lower edge.** Add a domain deformation in `body0` (`web/src/handles/sdf.ts`, next to `lean`): for
   points in the lower band of the footprint, shift y down the wall in proportion to height off the panel,
   `py += pitch · z · w(y)`. Here `w` is a smooth falloff that is 1 at the lower edge and 0 by mid-hold, so the
   lower face leans out over the panel while the rest is untouched. Unlike `lean`, the bolt column does not move.
2. **Carve the hollow out of the same surface.** Replace the flat `roundBox` pocket with a smooth subtraction of a
   large, flat ellipsoid whose upper surface follows the pitched underside (radius several times the gap, smooth
   union radius about the gap). The pocket then reads as an undercut face, not a slot.
3. **Drop the separate brow ellipsoid.** The lip thickness comes from the pitched body; keep the strength check
   (`undercling` block in `buildHandle`). It already measures gap, reach, lip root and safety factor from the
   final field.
4. Make the variants with `batch.ts --style variants` (the `UNDERCLING` table), or start with
   `--style mutate --pick 44,32,18 --amount 0.1 --lock Size,Rock`. Look at sections first:

   ```sh
   npx vite-node --root .. ../scripts/handles/slice.ts x '{"from":"smooth:44","undercut":0.6}'
   ```

   `"from"` takes `smooth:44` (from `examples/handles/smooth.json`, or a batch under `runs/handles/`) or
   `path/to/designs.json:44`. Then run a `--draft` sheet with `--views undercling` (pocket from below,
   cross-section, top).

## Checks and tests

```sh
cd web && npx vitest run tests/handles.test.ts    # 31 tests: closed meshes, flat backs, bolts, lithologies, undercling
npx vite-node --root .. ../scripts/handles/islands.ts ../runs/handles/s12   # any loose fragments in a batch
```
