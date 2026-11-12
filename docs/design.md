# Design: generative speaker styling

The **Design** page (`/design`) is for the look of a speaker, not its acoustics. It generates contact sheets of
visually distinct designs from a catalogue of style genes: cabinet form, baffle, driver layout, waveguide
(embedded or on top), port, grille, feet and stand, materials and details. You pick the ones you like and breed
the next sheet from them, edit one gene by gene, and then open its cabinet in the
[Enclosure modeller](enclosure.md). The trip also works the other way: **Style ↗** in the enclosure modeller sends a
cabinet to the Design page with its size, woofers and port locked, so the variations keep its acoustics.

```
web/src/design/
  genome.ts     StyleGenome (JSON, mm), seeded PRNG, locks, hash encoding
  catalog.ts    the gene catalogue: ranges, enum weights (classic and wild), dependencies, materials, palettes
  sample.ts     sample · repair · mutate · crossover · distance · diverseSheet · captions
  shape.ts      plan sections, flat-baffle zone, driver/port layout, inner volume, bounding box
  build.ts      genome → THREE.Group (pure geometry; runs in Node, vitest and the browser)
  materials.ts  physically based materials with seeded canvas textures (wood, stone, felt, brushed metal)
  stage.ts      the shared renderer: environment, lights, floor shadow, three-quarter framing, tile renderer
  sheet.ts      render tiles, compose a captioned contact-sheet PNG
  bridge.ts     genome ↔ enclosure design
  wasm.ts       horn-wasm on demand: enclosure presets/sync/validate, studio waveguide meshes
  main.ts       the page: sheet, breeding, favourites, editor, hand-offs, headless mode
scripts/design/sheet.mjs   headless contact sheets (Vite + playwright-core + Chrome's software WebGL)
```

**Access.** On the hosted site the page is private: only accounts with the `design` feature flag can open it
(`node scripts/db.mjs grant <email> design`). For everyone else `middleware.ts` answers 404 for `/design` and its
script and style chunks, and the landing links and the studio's **Style ↗** button are hidden. The local studio and
`npm run dev` have every flag on.

## Quick start

```bash
cd web && npm run dev              # http://127.0.0.1:5173/design  (or scripts/studio.sh → :8765/design)

# Headless contact sheet: the same page code, rendered in Chrome's software WebGL
node scripts/design/sheet.mjs --n 48 --seed 7 --wildness 0.4 -o runs/design/s7
node scripts/design/sheet.mjs --from my_enclosure.json --n 24 -o runs/design/mine   # styled variations, acoustics locked
node scripts/design/sheet.mjs --from runs/design/s7/designs.json --scale true --tiles  # re-render a sheet at true scale
```

The script writes `sheet.png` (captioned grid), `designs.json` (every genome with its id, name and caption) and,
with `--tiles`, `tiles/<id>.png`. `--from` takes an enclosure design, a style genome or a `designs.json` (from the
script or the page's **JSON** export). `CHROME` overrides the Chrome path (defaults: the macOS app, or
`/usr/bin/google-chrome`). 48 tiles at 320 px take about 15 s.

## Using the page

- **Sheet**: a seeded set of distinct designs. **Seed** and **New sheet** pick the set, the count is 24, 48 or 96,
  and **Wildness** runs from 0 (classic proportions, common finishes) to 1 (anything in the catalogue, all
  options equally likely). **True scale** draws every tile at the same scale, so a bookshelf speaker looks small
  next to a tower.
- **Breed**: click tiles to select them, then press **Breed**. The next sheet keeps the parents as its first tiles,
  then adds crossovers (by whole gene group, so a form, a layout or a material scheme travels intact) and
  mutations of them, picked for diversity. One parent gives variations of it. **Hold** keeps whole gene groups
  fixed while breeding, for example to vary only the materials. The history row steps back through
  generations.
- **Favourites** (♡ on a tile or in the editor) are kept in the browser. Click one to edit it, shift-click to
  breed from it, alt-click to remove it.
- **Editor** (double-click a tile): a panel driven by the catalogue, with a live view, undo and a lock on every
  gene and group. **Variations** makes a sheet around the design with its locked genes held. **Copy link**
  encodes the whole design (`#g=…`). **STL** writes a visual mesh of the whole speaker. It is not watertight; use
  it as a reference in CAD, not as a print file.
- **Open in Enclosure ↗** maps the design to an enclosure (see [below](#enclosure-bridge)). A toast in the studio
  lists anything that was approximated.

The view is the studio's lighting, with RoomEnvironment reflections and ACES tone mapping. Textures are generated
from fixed seeds, so a design always looks the same.

## The parameter space

Each gene group is a family of real industrial-design moves. The sampler combines them freely, then the repair
rules (below) make the result buildable. Some precedents for each family:

| Group | Genes | Precedents |
|---|---|---|
| **Form** | archetype: box, rounded box, chamfered, tapered, raked baffle, wedge, lute, obelisk, pyramid, cylinder, egg, sphere. Height, width, depth; edge treatment (sharp, radius, chamfer) and size; plan curvature of the front and back halves (superellipse exponents); *tail*, a back that narrows to a keel; top width and depth (taper); side bow; lean; where an egg is widest; one piece or two modules split by a shadow gap | Sonus Faber lute backs, B&W Nautilus and 800-series heads, KEF Blade, Wilson stepped modules, Gallo and Eclipse spheres, B&O columns, studio wedge monitors, Kanso and Magico obelisks |
| **Baffle** | flush, inset panel, proud panel, contrast panel with a shadow gap; step depth | Harbeth and Spendor inset baffles, Dynaudio contrast fronts, Linn proud baffles |
| **Drivers** | arrangement: tweeter over woofer, MTM (D'Appolito), offset tweeter, coaxial, horizontal (centre channel), line array, side woofer, opposed force-cancelling pair, down-firing woofer. Woofer size and count, three-way midrange, tweeter dome, where the stack starts, driver gap, trim rings | ProAc and Harbeth two-ways, KEF Uni-Q coaxials, Kii and Dutch & Dutch side woofers, Audio Physic opposed pairs, Tannoy coaxials, line arrays |
| **Waveguide** | none (plain dome), embedded, integrated into the baffle (a large horn in the baffle material), pod on top, horn on top. Mouth shape (round, oval, rectangular, conical, or a real studio waveguide), mouth width, horn depth; pod shape (sphere, bullet, box, disc, egg head) | Genelec DCW, Geddes OS waveguides, Avantgarde and Klipsch horns, B&W tweeter-on-top, Kii heads |
| **Port** | sealed, round front, slot front, rear, down into the plinth, side slots, flared trumpet, side passive radiator; size and count | ATC and Dynaudio slots, B&W Flowport, plinth-loaded Wilson and Dynaudio Contour ports |
| **Grille** | none, fabric, perforated metal, wood slats, horizontal ribs; whole baffle or woofers only. On curved bodies a fabric grille is a sleeve round the driver band | Kvadrat wraps, Teenage Engineering and B&O perforated metal, slatted mid-century fronts |
| **Feet & stand** | none, spikes, ball feet, pucks, plinth (with or without a gap), outriggers, column stand, tripod, sled; height (each kind has a plausible band) and tilt back | Sonus Faber outriggers, Dutch & Dutch sled, mid-century tripods, Focal and Wilson plinths |
| **Materials** | body, baffle, trim, feet and grille, each from: walnut, oak, ash, black ash, birch ply, bamboo, satin or gloss lacquer, glazed ceramic, concrete, terrazzo, marble, brushed or anodised aluminium, black metal, brass, copper, cork, felt, leather, rubber, cast epoxy. Paint, accent and fabric colours come from curated palettes | |
| **Details** | vertical or horizontal side fluting, an accent band | Kanso flutes, Bowers & Wilkins accent rings |

Every gene has a **classic** prior and a full range. Wildness widens each range from the prior towards the full
range and blends each choice's weights towards equal. Priors depend on genes sampled earlier: short cabinets get
column stands and coaxials, tall ones get spikes, plinths and MTMs.

### Constraints (repair rules)

These run after every sample, mutation, crossover and edit. They never change a locked gene.

- A sphere is as wide and deep as it is tall, and a cylinder is as deep as it is wide. An obelisk is at least
  three times as tall as it is wide.
- Curved fronts (cylinder, egg, sphere) have no flat baffle. Their drivers sit on the surface in a skirt, a slot
  port becomes a round one, and slats and ribs are dropped.
- A coaxial carries its own tweeter, so it has no waveguide. A horn on top needs a cabinet at least 500 mm tall.
- A down-firing woofer or a plinth port needs a plinth or feet to fire into.
- Each support kind has its own height band. Column stands and tripods are for cabinets under 700 mm.
- Drivers must fit the baffle and must not run off its bottom. In order, the fix eases a large roundover, moves
  the stack down a tapering form, widens the cabinet, closes the driver gaps, then shrinks the woofers, drops
  the midrange, uses fewer woofers, falls back to tweeter-over-woofer, and finally drops the waveguide.

### Diversity

`distance` is a Gower-style distance. An enum mismatch counts 1, a range difference counts as its share of the
range, and each gene is weighted (form and layout count most). A sheet oversamples (8× for small sheets, 4× for
96), then greedily picks the farthest point each time. Every tile is unlike its neighbours, and rare archetypes
come up more often than their prior alone would give them.

## Geometry

- **Body.** A loft of plan sections from bottom to top. Each section is a front half and a back half, each
  either a rounded rectangle (exact corner radius or chamfer) or a superellipse, and the tail narrows the
  back. Width, depth, taper, bow and lean vary with height. Edge roundovers shrink the sections near each
  module's ends. One generator covers every archetype.
- **Baffle.** On flat-front forms the loft leaves the front open. The baffle is an extruded panel with real
  cut-outs for the drivers, waveguide mouths and ports, so recessed cones and horn throats are visible. Its
  depth runs straight back even when the baffle is raked.
- **Curved bodies.** Parts are placed by raycasting onto the surface. A skirt down to the deepest point under
  the rim closes the gap between the part and the curved wall.
- **Studio waveguides.** `waveguide.shape = "studio:<preset>"` meshes a real preset with horn-wasm's
  `print_mesh` (the same mesh the studio prints) and scales it to the mouth width. Without wasm (vitest) it falls
  back to a round horn.

## Enclosure bridge

The enclosure model knows a rounded box, one to four woofers on the baffle, and a port or passive radiator.

**Design → enclosure** (`toEnclosure`):

- The cabinet is the form's bounding box. The edge radius comes from the edge gene, or is 0.3 × the smallest
  side for curved forms.
- For a non-box form, `box.displacement` is raised by the volume the form doesn't enclose, so the net Vb is the
  form's own inside volume. The studio says so in the toast.
- Woofers keep their positions. Side and down-firing woofers are placed on the baffle under the front drivers.
- Drivers come from the origin enclosure when the count matches. Otherwise each woofer gets the built-in driver
  nearest its size that fits the baffle.
- A port maps to round or rect, front or rear. A plinth port or side slots become a rear port.
- If the result doesn't validate, the bridge tries a rear port, a sealed box, side-by-side or fewer woofers, and
  records the change. A cabinet narrower than every built-in driver stays invalid, and the studio flags it.
- Tweeters, waveguides, feet and finishes are not part of the lumped model.

**Enclosure → design** (`fromEnclosure`, **Style ↗**):

- If the enclosure carries a `style`, the page reuses it and rescales its form by any size change made in the
  studio. Otherwise it builds a box or rounded-box genome from the cabinet.
- Woofer positions are pinned. Size, woofer size and count, and the port are locked (`ACOUSTIC_LOCK`), and the
  enclosure is kept as `origin`.

The genome rides in the enclosure design's optional `style` field. Rust keeps it as an opaque value through load,
`sync` and save (`EnclosureDesign::style` in `crates/horn-geometry/src/enclosure/design.rs`), so a styled design
survives edits, undo, share links and saved designs in the studio.

## Rendering: why headless Chrome

three.js r170 needs WebGL2, and the Node `gl` package (headless-gl) only provides WebGL1, so pure-Node rendering
isn't possible. Only the pixels need a GPU, though. Building geometry and exporting STL are plain JS, which is
why the builder runs under vitest. Contact sheets use the page's own renderer in headless Chrome with SwiftShader,
the same set-up as `scripts/dev/mould_shots.mjs` and the studio smoke tests. A sheet looks the same in the browser
and from the command line.

## Tests

```bash
cd web
npx vitest run tests/design.test.ts tests/design_bridge.test.ts   # sampling, repair, diversity, geometry, bridge (wasm)
node tests/design_smoke.mjs                                        # browser: sheet → breed → editor → studio → Style ↗
```

- `design.test.ts` checks:
  - sampling is deterministic per seed;
  - every gene stays in range and the repair rules hold, at wildness 0, 0.5 and 1;
  - drivers fit for at least 97 % of seeds;
  - 400 seeds build finite geometry above the floor;
  - locks hold through mutation and crossover;
  - a 24-tile sheet has at least 6 forms and a minimum nearest-neighbour distance;
  - breeding keeps the parents first.
- `design_bridge.test.ts` runs the real horn-wasm presets, `sync` and validation. It checks:
  - a preset maps back to the same cabinet, drivers and Vb;
  - the style survives `sync`;
  - raked or tapered forms keep their size through the studio and follow a resize;
  - free genomes give valid enclosures with Vb matched to the form's volume.
- The smoke test writes screenshots to `.context/shots/design-0*.png`.

## Not built yet

- Watertight per-part STL export: a manifold pass over each part, then an enclosure-ready mesh for the
  uploaded-cabinet BEM.
- Style genes as search knobs in the enclosure search, for example pairing an ebs result's acoustics with a
  styled form.
- A link from the planned enclosure findings explorer (ebs M9), which can use the same `/design#from=` link.
