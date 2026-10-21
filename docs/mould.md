# Casting a C4 waveguide: the one-pour silicone mould, step by step

A C4 design has four identical quadrants. You print one quadrant master, make one silicone mould from it, and cast that mould four times. `scripts/dev/simple_mould.py` builds the mould. This page shows what each printed part does and how the two pours go together.

The diagrams and numbers are for `examples/designs/c4-cross-ribs-epoxy.json` (230 mm square, 91 mm deep). To regenerate them for another design:

```bash
python/.venv/bin/python scripts/dev/simple_mould.py design.json -o out/
python/.venv/bin/python scripts/dev/mould_diagrams.py out/            # -> docs/mould/*.png
python/.venv/bin/python scripts/dev/mould_diagrams.py out/ -o somewhere/ --no-3d   # 2D sections only, no Chrome
```

Colours are by role in every diagram: blue is the master or the epoxy, gold is the silicone core, magenta is the silicone jacket, and grey is printed tooling.

## Why a quadrant needs a split mould

A straight lift won't free the quadrant from a one-piece mould. The bowl narrows towards the throat, so the silicone inside it is wider at the mouth than at the throat. The outer body has a waist under the driver boss, and the faceplate overhangs it.

A quadrant has one useful property: it is open on its two cut faces. Look at any horizontal slice. The inside surface faces the axis and the outside surface faces away from it. So silicone in the bowl can slide out sideways through the cut planes, towards the axis. Silicone outside the part can slide off the other way. Both moves run along the diagonal x = y.

## 1 · Print

![Parts to print](mould/step1-print.png)

| File | Print | Notes |
|---|---|---|
| `master-quadrant.stl` | 1× | Use the `print` mesh tier (the default); silicone copies every facet. Sand it smooth and seal it (shellac, clear coat or XTC-3D). Check that the sealer doesn't inhibit platinum silicone. Lay a cut face on the bed if you can, because the casts' cut faces copy the master's. |
| `frame.stl` | 1× | Open at both ends. It is the mother mould for both pours. Its section grows towards the front, so it lifts off the silicone. |
| `fin.stl` | 2× | A 1.6 mm plate. It must be flat; PETG warps less than PLA at this size. |

## 2 · How the split works

![Plan sections](mould/step2-split-plan.png)

A fin sits on each cut plane. It runs from the part's outer edge to the frame wall. Inside the fins, the silicone is the **core**: it fills the bowl and bore and carries 10 mm of silicone behind both cut faces. Outside the fins, the silicone is the **jacket**. One pour gives two pieces.

![The fin](mould/step2-fin.png)

The fin's inner edge runs 0.5 mm under the master's cut face, so the master seals against it. Its outer edge sits 2 mm into a groove in the frame wall. One fin shape fits both planes; the two cut faces match to about 0.05 mm, and the grooves have 0.15 mm of clearance.

## 3 · Set up the silicone pour

![Setup](mould/step3-setup.png)

Do it in this order. The frame's rear opening (about 87 mm) is smaller than the faceplate (115 mm), so the frame can't go on over a master that is already taped down.

1. Put the frame on a flat, level sheet. Seal its outside edge with hot glue or clay. Don't use sulphur-based clay, which inhibits platinum silicone.
2. Drop both fins into their grooves.
3. Put double-sided tape over the whole rear face of the master. Lower it in from the top, rear face first. Push its cut faces against the fins, then press it down.

The tape seal matters. If silicone gets under the rear face, it lifts the master with up to 4.8 N (`silicone_pour` in `mould.json`), which is more than a printed master weighs. With the rear face sealed, the silicone presses the master down.

## 4 · Pour the silicone

![Silicone cutaway](mould/step4-pour-silicone.png)
![Silicone section](mould/step4-pour-silicone-section.png)

The fins and the master split the frame into **two separate cavities**, so fill each one:

- the bowl, for the core: a wide opening, so it is easy to fill.
- the 10 mm gap round the faceplate, for the jacket. Pour a thin stream at one end of the gap and let the level rise from the bottom.

Fill both to the brim, which is the faceplate front, then scrape level across the frame top. The silicone surface here becomes the face that seals on the sheet in the epoxy pour, so it needs to be flat and flush. A skin over the faceplate front joins the two pieces; trim it before demoulding.

You need about 1.47 kg of platinum silicone (Shore 20–30A); degas it in the cup. The silicone rises under no surface that lacks a way out. The shallowest such surface is the 15° gusset under the faceplate, and air under it runs outwards and up the gap, so pour slowly.

## 5 · Demould

![Demould](mould/step5-demould.png)
![Demould section](mould/step5-demould-section.png)

1. Peel the block off the sheet and flip it front-down.
2. Lift the frame off upwards. Its narrow end is now on top.
3. Slide the jacket off diagonally, away from the axis.
4. Pull out the fins.
5. Slide the core off diagonally, towards the axis.

`mould.json` → `release` checks these slides on 1 mm slices. For this design the worst overlap is 0.44 mm² for the core: a sliver under 0.1 mm deep at a crease rib, which the silicone absorbs. The jacket has none.

## 6 · Reassemble for epoxy

![Epoxy setup](mould/step6-epoxy-setup.png)

1. Put a release-coated sheet down. Epoxy bonds to bare glass, acrylic and melamine, so use mould release, packing tape or a PP/HDPE sheet.
2. Stand the core front-face down on it, add both fins, and put the jacket against them.
3. Lower the frame over all three. It locates both pieces.
4. **Weight the frame.** For this design the epoxy under the gusset pushes the jacket up with 12.7 N. The jacket weighs 8.2 N, and it can only rise by lifting the frame. If the frame lifts, epoxy runs out under the mould. `epoxy_pour.frame_weight_kg_min` gives the bare minimum (0.45 kg here). Use at least 1 kg, kept clear of the opening.

## 7 · Pour the epoxy

![Epoxy cutaway](mould/step7-pour-epoxy.png)
![Epoxy section](mould/step7-pour-epoxy-section.png)

Pour into the open rear face until it is full to the brim. One quadrant takes about 510 g. The thickest section is 37 mm (`thickest_section_mm`), so use a slow deep-pour casting epoxy rated for that thickness, not a laminating epoxy. The faces that were ceilings in the silicone pour are ceilings again, and air under them still has a way out: up the body and out of the open rear. A pressure pot helps.

The core edge at the mouth is a thin wedge of silicone (11–14°), pressed onto the sheet by the epoxy. Expect a little flash at the mouth edge, and handle that edge gently when demoulding.

## 8 · Finish

![Finished horn](mould/step8-finish.png)

The master is 1 mm thicker at the rear. Sand each cast's rear face 1 mm back to the true driver face. Cast four times; all four parts are the same. Join them on their cut faces (see `export --split kit --c4` for dowel positions).

## What `mould.json` checks

| Key | Meaning | This design |
|---|---|---|
| `pieces`, `stray_silicone_cm3` | The pour splits into exactly a core and a jacket | 2, 0 |
| `min_silicone_around_part_mm` | Thinnest silicone wall | 10 mm |
| `fin_x_vs_y_mismatch_mm2` | One fin shape fits both planes | 8 mm² of slivers, ~0.05 mm wide |
| `release` | Worst overlap when each piece slides off | core 0.44 mm², jacket 0 |
| `ceiling_area_mm2_by_slope` | Surfaces that silicone/epoxy rise under | mostly the 15° gusset |
| `epoxy_pour` | Uplift on the jacket and the minimum frame weight | 12.7 N vs 8.2 N → ≥ 0.45 kg |
| `silicone_pour` | Uplift on the master if silicone gets under it | 4.8 N |
| `thickest_section_mm` | Exotherm guide for picking the epoxy | 37 mm |
