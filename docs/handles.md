# Handles: organic, climbing-hold shaped handles (experimental)

> This PR carries the generator (`web/src/handles/{params,sdf,rock,mesh}.ts`), its scripts, tests and design data.
> The `/handles` page described below (sliders, preview, export button) lands in the stacked PR on top of it.

The **Handles** page (`/handles`) grows handles from a distance-field model shaped like climbing holds. You pick an
archetype and a rock type, then push sliders for size, grip, fracture, weathering, fractal relief, erosion marks,
layers and symmetry, choose a bolt pattern, and export a watertight STL with the flat back on the print bed. It is a
creative tool: nothing is simulated, but every bolt is checked against the material under it.

To generate and render designs on your own machine (fast loop, data files, timings), see
[handles-local.md](handles-local.md). Past designs are in `examples/handles/`.

The rock layer (joints, weathering, self-affine relief, tafoni, flutes, scallops, bedding, ripples, Wallner rings)
and the research behind it are in [handles-rock.md](handles-rock.md), with a path-traced contact sheet of 50
concrete holds.

```
web/handles.html
web/src/handles/
  params.ts   HandleParams (flat JSON, mm), slider schema, archetype presets, bolt table, mutate / surprise, URL encoding
  sdf.ts      the distance field: archetype shapes, space warps, lumps and dimples, grain, flat back, bolt holes and checks
  rock.ts     natural rock: joints and flake scars, weathering, abrasion, fBm/ridged relief, erosion marks, layers,
              symmetry; gradient and cellular noise; lithology presets
  mesh.ts     field → mesh: bounds tightening, sparse surface nets, projection onto the surface, normals, binary STL
  worker.ts   builds and meshes off the main thread (thumb / draft / fine / export quality)
  view.ts     three.js objects: the part, the bolts and inserts, the mounting panel; framing for each view
  main.ts     the page: parameter panel, progressive meshing, mounting report, variations strip, export, headless hook
web/tests/handles.test.ts   closed meshes, flat backs, hole placement for every archetype, pattern and hole style,
                            every lithology, washer seats, joint keep-out, symmetry, abrasion
scripts/handles/batch.ts            batch of designs (lithology × archetype plan, mounting-checked) → STLs + designs.json
scripts/handles/contact_sheet.py    path-traced multi-view contact sheet (gooey-3d render, gooey-audio/3d)
```

It renders with the Design page's `Stage` (environment reflections, key light, floor shadow).

**Access.** Like `/design`, the hosted page is behind the `design` feature flag (`middleware.ts` answers 404 for
`/handles` and its own chunks otherwise; the landing link is hidden). The local studio and `npm run dev` have every
flag on: `cd web && npm run dev` → <http://127.0.0.1:5173/handles>.

## Coordinates

Millimetres; **x** along the wall, **y** up the wall, **z** out of the wall. The back is the plane z = 0. The STL is
written in these coordinates, so the back lies flat on the bed.

## Archetypes

| Archetype | Shape | Grip sliders |
|-----------|-------|--------------|
| Jug | Dome with a slot cut down behind a rolled lip, opening upward | Incut (slot angle), Lip, Cavity |
| Crimp | Small shelf with an incut top plane and an optional bead along the edge | Incut, Lip, Shelf (tapered to full-width outline) |
| Sloper | Dome flattened into a tilted, slightly dished friction face | Slope, Dish |
| Pinch | Fin on a flared base, concave faces either side | Side dish, Crest |
| Pocket | Dome with 1–3 finger holes angled down into it | Pocket angle, Pocket depth, Pockets |
| Rail | Long rounded bar with an incut top, finger groove and lip; two bolts by default | Incut, Lip, Groove |
| Loop | D handle: a tube arched between two feet; the cabinet carry handle | Squareness, Finger grooves |
| Horn | Tapered column leaning up out of a base, with a knob | Tilt, Knob |

**Edge radius** rounds the gripping edge and pocket rims on all of them (it is the smoothing radius of the cuts).
Some sliders change meaning with the archetype; the panel relabels them.

## Undercling (finger pocket under the lower edge)

**Undercling** works on any archetype. It is for lifting with the fingers hooked up underneath the handle, the
way you pick up a speaker by its side handles:

- **Brow:** a rounded brow of **Lip thickness** along the lower edge of the footprint, blended into the hold.
- **Pocket:** a flat-roofed finger pocket cut under the brow, **Finger gap** off the panel (fingertips need
  12–18 mm). It reaches in from the edge by up to a third of the width (32 mm at most).
- **Pocket hook:** raises the roof deeper inside, so the lip edge hangs down and the fingertips catch behind it.

The bolt pattern moves up the wall if needed, so the washer recess never meets the pocket, and joints keep off the
brow.

The check walks the pocket on three lines along the hold and measures the finger gap (mid-pocket), the reach,
and the lip at mid-reach and at the root (the rounded nose and the back fillet do not count). It then estimates
the bending stress at the lip root:

σ = 6·F·a / (b·t²)

- F = 200 N, a 20 kg lift on one handle;
- a = half the reach (fingertips half way in);
- b = the pocket's width;
- t = the lip thickness.

It compares σ with plain concrete's modulus of rupture, 0.62·√f′c ≈ 3.4 MPa for 30 MPa concrete. It warns below
×2, under a 12 mm lip (too thin to cast with aggregate), or under an 11 mm gap.

`batch.ts --style variants --base smooth --pick 44,32,18 --per 10 --section` makes graded undercling adjustments
of picked designs. Each is thickened, and if needed has its lean eased and its reach trimmed, until it passes.
`contact_sheet.py --views undercling` shows each from three views: up into the pocket, as a true cross-section
(the `-section.stl` half model) and from above.

![Undercling adjustments](images/handles/contact-sheet-undercling.jpg)

## Overhang (the stone's own lower edge, lifted)

The brow above reads as an oval fused onto the stone. **Overhang** gets the same finger pocket by bending the stone
itself: a band along the lower edge of the footprint is lifted off the panel, so the stone's flat back becomes
the pocket's roof and the lip is the stone's own rim. When it is on, the undercling brow is off.

- **Overhang:** how far in from the edge the lift reaches (the hinge line follows the outline, up to
  0.45 × width or 40 mm).
- **Edge lift:** how far the edge stands off the panel at its nose.
- **Roof shape:** a long wedge (0) to a flat roof that drops near the back (1); more room for the fingertips.
- **Overhang span:** how much of the length lifts. It is an arch: full lift in the middle, easing back down to the
  panel at the ends, so the ends stay seated.
- **Lip bulk:** thickens the lifted band (strength).
- **Arch shape:** how the lift eases off toward the ends: 0 is a round arch, highest at the centre (the
  near-finals in `overhang-finals.json`); 1 keeps full lift across the middle.
- **Top follows:** how much of the lift the top surface gets. At 1 the whole edge tilts out (and the old peak can
  become a crest); lower values keep the top in place and thin the lip a little.

Where the lift is under a few millimetres the stone stays seated (its sides run straight down to the panel), so
there are no hairline slits. The bolt pattern moves up only as far as the pocket actually opens, not to the
hinge. The strength check is the one above.

The lift bends space, so the field's Lipschitz bound is larger (meshing is somewhat slower). For bounds, `outer`
uses the unbent stone swept up by 0, ¼ … 1 × the lift, which contains the bent one and keeps the small bound.

`batch.ts --style overhang --base ../examples/handles/smooth.json --pick 44,32,18 --per 10 --section` makes
graded overhangs (the `OVERHANG` table, from a short wedge to a long flat roof). `--style mutate` moves the
overhang sliders only on designs that already have one. Data: `examples/handles/overhang.json` and
`overhang-near.json`.

![Overhangs](images/handles/contact-sheet-overhang.jpg)

## Organic controls

All of them act on the point before the archetype sees it, so they bend the whole shape, and they fade out toward
z = 0 so the back stays flat:

- **Warp / Warp scale**: smooth 3D noise displacement (amplitude, feature size).
- **Twist**: rotation about the long axis growing from one end to the other.
- **Bend**: a banana curve in the plane of the wall. **Lean**: shear up or down the wall. **Taper**: one end fatter.
- **Lumps**: seeded spheres melted onto the surface with smooth union (**Blend** is the fillet radius).
  **Dimples**: small hollows pressed in. Both are placed on the surface by rejection sampling, so they never float.
- **Texture / Grain size**: climbing-hold grain (fbm noise added near the surface). It is finer than the draft mesh,
  so it shows once the fine mesh lands and in the export.
- **Seed** moves the lumps, dimples and noise. **Surprise me** randomises the organic settings (shift-click: any
  archetype). **Variations** renders eight mutations; tick *Hold* groups to keep them fixed.

## Mounting

The default is what climbing holds use: **one through-bolt down the middle**, a socket head cap screw seated in a
counterbore on a **large washer** (DIN 9021, about 3× the bolt diameter, which spreads the load on cast or printed
stone). The default bolt is M8 (24 mm washer); M10 (30 mm) suits big holds.

Patterns: **single** (one bolt down the middle, the climbing standard), **double** (inline, cabinet-handle style:
64 / 96 / 128 / 160 mm are common), **triple** (equilateral triangle, *Spacing* is the side), **quad** (rectangle).
*Spacing* 0 means automatic: 62 % of the length for a rail, the post distance for a loop, half the length otherwise.
Each archetype centres the pattern on its solid spot (e.g. below a jug's slot); *Offset* moves it from there.

Hole styles:

- **Counterbore**: clearance hole plus a recess for a socket cap head from the front, sitting on a washer: none,
  standard (DIN 125) or large (DIN 9021). The recess is the washer (or head, if larger) plus 1 mm. The **seat**
  (height above the wall where the washer bears) is automatic per bolt: about half the column height, leaving at
  least 3 mm over the head. Set *Head seat* to fix it.
- **Countersink**: 90° cone for a flat-head bolt, wide end opening into a recess up to the surface.
- **Insert**: a blind hole from the back for a heat-set or threaded insert; bolt from inside the cabinet, nothing
  shows on the face. The natural choice for speaker carry handles.
- **Through**: plain clearance hole.

**Anti-spin** adds the small screw climbing holds carry next to a single bolt (4.5 mm hole with a countersink), or,
with inserts, a 4 mm locating-pin hole from the back.

Bolts: M4, M5, M6, M8, M10, 1/4" and 3/8" (clearance, socket head, countersunk head and insert sizes in
`BOLTS`, `params.ts`). The loop's posts always follow the bolt spacing, and a bolted post grows a pillar wide
enough for the head recess and its wall; a single-bolt loop becomes a tee with a centre post. Joints (rock
fracture) keep out of a ring around every bolt, so they never break the recess wall.

### Checks

For every hole the builder walks up the column under it (on the body before holes) and reports the column height and
seat. Warnings:

- a bolt that misses the hold (no material at the wall);
- less than 5 mm under a head, or a head that would stand proud of the surface;
- material hanging over a bolt (a jug lip above it): the head recess would cut through it;
- a head recess that breaks out of the side (two or more of eight points around it have less wall than the seat);
- an insert deeper than the material, and less than about 22 mm of finger room under a loop's bar.

The report also gives the grip length through the hold, so you can pick bolt lengths (add the panel and nut).

## Meshing

`mesh.ts` is naive surface nets: one vertex per grid cell the surface crosses (the mean of its edge crossings) and
one quad per sign-changing grid edge, so the mesh is closed and consistently wound whenever the surface stays inside
the grid. Three things keep it fast and accurate:

1. **Bounds tightening**: two coarse passes over a cheap lower bound of the field (the fractured body minus the most
   stone the rock detail can *add*) find where the surface can be and shrink the conservative bounds to it.
2. **Sparse sampling**: blocks of 16, 8, 4, then 2 cells are filled without sampling when their centre is further
   from the surface than the bound allows. The bound is a Lipschitz constant (warp, shear, twist, bend, coarse
   relief) plus additive *slack* for small, steep detail (fine octaves, grain, cells, flutes), so neither is
   overcounted.
3. **Projection**: every vertex takes two Newton steps onto the true surface along the gradient (tetrahedral
   differences), which also gives the vertex normal. Flat backs come out exactly flat. If a projection folds a
   triangle over (it would render as a black speck), the other quad diagonal is tried, then the quad's corners are
   pulled back toward their unprojected positions until nothing folds.
4. **Detail by quality**: relief octaves finer than about two cells are not computed, and far from the surface the
   rock detail is skipped entirely (it cannot change the sign there).

| Quality | Finest cell | Sample budget | Used for |
|---------|-------------|---------------|----------|
| thumb | 1.5 mm | 90 k | variations strip |
| draft | 1.1 mm | 280 k | while dragging |
| fine | 0.6 mm | 1.8 M | 380 ms after you stop |
| export | 0.32 mm | 14 M | STL |

A fine mesh of a 110 mm rock jug takes 2–5 s in a worker, depending on the lithology; the 0.5 mm batch meshes in
`scripts/handles/batch.ts` take 2–15 s each. Very thin features (needle-thin lips, a fin thinner than
a cell) can still mesh with non-manifold vertices; slicers repair those.

## Headless

`/handles?headless=1` exposes `window.handles`: `await handles.set({...params}, { view, xray })` meshes at fine
quality and resolves with the warnings, notes and bolts; `handles.variations()` fills the strip. `?arch=loop` opens
an archetype preset; `#h=…` (what *Copy link* writes) opens a saved handle.

## Contact sheets

```bash
# 50 designs: the eight lithologies, each with the archetypes it suits; one centre M8 (M10 on big ones)
# through-bolt on a DIN 9021 washer, two on rails and loops. Designs whose bolt does not seat cleanly are re-seeded.
cd web && npx vite-node --root .. ../scripts/handles/batch.ts --n 50 --seed 7 --out ../runs/handles/sheet

# Path-trace three views of each (three-quarter, side profile, face) in a concrete finish, then compose the sheet.
# (This first sheet was shot from below the hold: add --hero-from lower to reproduce it.)
export GOOEY_3D=~/3d/target/release/gooey-3d    # or gooey-3d on PATH
python3 scripts/handles/contact_sheet.py runs/handles/sheet --material concrete/cast --spp 64 --hero-from lower

# The smooth sheet: water-worn stone (river cobble with soft joints, heavy weathering and abrasion,
# faint relief, now and then a trace of ripples or bedding) and bucket jugs: four fingers wide,
# cavity depth 1.0–1.4 under a rolled, overhanging lip.
cd web && npx vite-node --root .. ../scripts/handles/batch.ts --style smooth --n 50 --seed 11 --out ../runs/handles/smooth
python3 scripts/handles/contact_sheet.py runs/handles/smooth --title "Smooth concrete handles"
```

The renderer is `gooey-3d render stl` (gooey-audio/3d, a GPU path tracer), one process per view, `--jobs` at a
time, with finishes from `scripts/handles/finishes.json` (`--library`). gooey-3d has no `concrete` texture yet, so
the `concrete/*` finishes there are stand-ins; `plain/stone` is untextured for judging shape. The views are cached,
so a re-run resumes. On an M4 Pro a 520 px, 128 spp view takes about 0.6 s. (The sheets in
`docs/images/handles/` were made with speakers' `tools/render` and its real concrete texture.) The hero
view looks from above the gripping edge, so a jug's scoop faces the camera.

![Smooth contact sheet](images/handles/contact-sheet-smooth.jpg)

## Ideas not done yet

- Printed-thread or nut-trap options, a cabinet-side template drawing for the bolt pattern.
- Crisp hole edges via a mesh boolean (manifold-3d is already used by the STL export function).
- Hollow backs (a shell with ribs) to save resin on large holds.
- Pairs: mirror a handle for the other side of the cabinet.
