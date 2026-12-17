# Casting a waveguide in concrete from a printed TPU mould

Silicone mould rubber costs about $250 a gallon. You can skip it by printing the **negative** straight in flexible TPU, bolting it together and pouring concrete into it. TPU is cheap and tough, and it peels off a cast. The mould is ready for the next pour as soon as the cast is out.

In the Studio, open **Export…** and pick **TPU mould – halves** or **TPU mould – quadrants**. The mould parts on the flat faceplate front; a rolled lip parts at its widest point instead (see [Rolled lip](#rolled-lip)). The download is a zip of print-ready STLs (3 for halves, 8 for quadrants) and a `README.txt` for that design. The README lists bolts, the concrete weight, vents, holes to drill and the release check. The hosted build makes the mould with `api/_lib/mould.ts`; the local server uses `python/waveopt_studio/mould.py`.

## The parts

A whole horn can't come out of two halves alone. The outer body slides off sideways, but the flare and bore only come out along the axis. So the mould has three parts:

| Part | What it does | Print |
|---|---|---|
| `core` | A base slab under the faceplate front. A plug on it fills the flare and bore, and pins mould the faceplate screw holes. It pulls straight out of the mouth. | Slab on the bed |
| `half-R`, `half-L` | Wrap the outer body. They split on the x = 0 or y = 0 plane and slide off sideways. A seam whose parts fit the bed (`print.bed`) wins; otherwise, whichever leaves less undercut. | Outer face on the bed, parting face up |

Cast **mouth down**. The rear (driver) face is the open top: fill to the brim and screed it flat.

## Halves or quadrants

The mould is much bigger than the horn: 12 mm of wall, plus 20 mm clamp ears and the slab. In halves, the core slab is as wide as the whole mould, and each half is as long as the fill height and as wide as the mould. The ears stand out along the seam, so the core is (front across the seam + 24) × (front along the seam + 64) mm. On a 256 mm bed (Bambu Lab A1), a front of up to about 230 × 190 mm fits in halves, with the seam across the long axis. Most presets need a bed over 256 mm. **Quadrants** cut the same mould on both x = 0 and y = 0, so every part is about a quarter of the footprint. ES-800-like goes from 364 mm to 185 mm, and SEOS-like from 352 mm to 199 mm.

| Part | What it does | Print |
|---|---|---|
| `core-1` … `core-4` | A quarter of the slab with its quarter of the plug and pins. Each pulls straight out of the mouth. | Slab on the bed |
| `quad-1` … `quad-4` | A quarter of the shell. Each slides off diagonally, away from both seams. | Rear (open-top) face on the bed, lips up |

Quarters are numbered counter-clockwise from +x +y, seen from the mouth. `core-N` sits under `quad-N`.

**Bolting:**
- Seam ears and M5 bolts run on both seams.
- The bottom lip goes all round. Each quadrant has two hold-down bolts through its own lip and the slab quarter under it, so every piece is clamped on its own.

**Keys:**
- Each part has a bump on its clockwise seam face and a socket on the other, the same rule as the printed quarters.
- A C4 body therefore gives four identical parts.
- The slab has two keys per seam: one under the ears and one halfway to the axis.

**Printing without supports:**
- The quadrants print rear face down. The cavity opens upward like a bowl, and the ears, vents and parting faces are vertical walls.
- A 45° collar under the lip carries it, with wells for the hold-down nuts.
- The only flat ceilings are the 14 mm nut wells, which bridge.

**Trade-offs:**
- Quadrants use a little more TPU (the extra ears and the collar).
- The core seams cross the faceplate front and the flare: seal them with Vaseline and sand off any fin.

**Clamping:**
- M5 bolts across the seam flanges hold the halves together.
- M5 bolts through a bottom lip hold the halves down on the slab. Concrete under the faceplate pushes them up (`pour.uplift_N`).

**Registration and vents:**
- Bumps on half-R sit in sockets on half-L.
- 3 mm vents run up from the rim of the faceplate back. That flat face is the one big air trap in a mouth-down pour.

**Holes:**
- Holes that open on the faceplate front are cast in.
- Holes in the rear face (driver inserts) are listed with positions for drilling after casting.

## Rolled lip

A rolled lip (**Faceplate → Front** set to *Rolled lip*) has no flat front to part on. Instead, the shell parts at the lip's widest point, where the roll turns from facing the mouth to facing the rear:

- The shell (halves or quadrants) and its bottom lips stop at that plane. They mould the lip's underside, the taper and the outer body, and slide off sideways as usual.
- The core's slab grows by the lip's height in front of that plane (up to the lip radius). It moulds the front of the roll and pulls out of the mouth along with the plug. The overall height doesn't change.
- The hold-down bolts' counterbores run deeper into the thicker slab, so the grip and the M5 × 20 bolts stay the same.
- The seam leaves a fin round the widest point of the lip. Sand it off after demoulding.

The plane is the top of the highest face that looks back (`parting` in the report gives `z_mm` and `below_front_mm`). Everything in front of it faces the mouth, so the core releases. Everything behind it releases with the shell.

## Print

The mould doesn't need to be strong. A 150 mm pour puts only about 3.4 kPa (0.5 psi) on it, and the bolts carry the uplift. It does need cavity faces that hold water, flat parting faces and accurate keys, and enough flex to peel off the cast. The README in the zip repeats these settings.

- **Filament:** TPU 95A (Bambu's TPU 95A HF profile is a good start). 85A comes off the cast more easily but is harder to print.
- **Dry it:** about 70 °C for 8 h, then print from a dry box. Some parts run for days, and wet TPU strings and leaves gaps. On a Bambu Lab A1, feed it from the external spool holder: the AMS lite can't feed TPU.
- **Plate:** textured PEI at about 35 °C. On smooth PEI, use glue stick as a release layer.

| Setting | 0.4 mm nozzle | 0.6 mm nozzle (about half the time) |
|---|---|---|
| Layer height | 0.20 mm; 0.16 mm for the core | 0.28 mm |
| Walls | 3 (about 1.2 mm) | 2 (about 1.25 mm) |
| Top / bottom layers | 5 / 4 | 4 / 3 |
| Infill | 10–15% gyroid | 10% gyroid |
| Infill/wall overlap | 20–25% | 20–25% |
| Top surfaces | Monotonic | Monotonic |
| Seam | Aligned or back | Aligned or back |
| Supports, brim | None | None |
| Ironing, fuzzy skin, one wall on top | Off | Off |

The reasons:

- **Keep about 1.2 mm of wall on the cavity faces.** Thinner walls weep cement water, and the cast comes out pitted. Save material on infill, not walls.
- **Gyroid** at 10–15% is plenty at this load. It flexes evenly in every direction, so the parts peel off. More infill only adds hours and makes the mould harder to strip.
- **The concrete copies every layer line.** The core moulds the flare, so give it the finer layers. 0.2–0.28 mm is fine for the shell, which moulds the outer body.
- **Parting faces print as top surfaces** (the halves print parting face up). 4–5 monotonic top layers keep them flat, so a film of Vaseline seals the seam.
- **The seam leaves a ridge on the cast.** *Aligned* puts it in one line you can sand off. *Random* scatters blobs over the cast.
- **Bolt the flanges snug, with washers.** TPU creeps under load, and overtightened bolts bow the parting faces.

## Cast

1. Coat every cavity face with release: form oil, vegetable oil or Vaseline.
2. Seal the parting faces with a thin film of Vaseline.
3. Stand the core on a level surface. Close the halves round it, then bolt the seam flanges and the lips.
   With quadrants, lay the four core quarters keys-engaged, tape across the plug's top face, stand each `quad-N` on `core-N`, then bolt both seams and the lips.
4. Pour a fine concrete mix at pancake-batter consistency. Tap or vibrate to raise air, and watch for concrete in the vents. Screed the top flat.
5. Cure for 24–48 h, kept damp.
6. Unbolt, slide the halves off and lift the cast off the core. Snap off the vent sprues. Quadrants come off along their pulls (the README lists them), then the core quarters come out of the mouth one at a time.

## The release check

The export slides each part 1 mm and 5 mm along its pull direction and measures how much of it runs into the cast:

- `release.<part>.undercut_cm3_per_mm`: how much is in the way per mm of pull.
- `locked`: the part does not slide straight off.
- `pulls_tried` (quadrants): the 5 mm overlap for a diagonal pull and for each seam axis. The diagonal wins unless an axis is clearly better, because only the diagonal moves away from both neighbours.

TPU flexes past shallow undercuts, such as the ~0.6 cm³/mm on the halves of some rectangular horns. A few cm³/mm or more will trap the part. A dome tweeter's pocket is wider than the bore, so it traps the core.

## Cradle stand

With **Base** set to *Cradle stand*, both mould zips (halves and quadrants) also contain `<name>-mould-stand.stl`. This is a one-piece cup for casting the stand in concrete, so it has no bolts and no seams.

- The stand is cast upside down. Its floor face is the open top: fill to the brim and screed, and that face sits on the cabinet. Every cavity face is under the concrete, so there are no air traps and no uplift.
- The cup follows the stand's outline with 6 mm walls and has at least 5 mm under the deepest point. It prints flat-bottom down with the cavity up, so it needs no supports.
- The screw holes and countersinks are cast in, as TPU pins standing from the cup floor.
- The walls have no draft. The release check (`extras.stand.release`) confirms that the cast lifts straight out. Oil the cup well, then flex the walls out to free the cast.
- The report gives `extras.stand.thinnest_mm`, the thinnest concrete section (usually the feet, the arm or the saddle bottom). Below 10 mm (`thin`), the README warns: concrete that thin chips and cracks. Raise **Foot thickness**, **Arm height** or **Base below plate**.

## Box: open-top mould

A box base (Printing > Base > Box) is a straight-sided block, so it gets a
simpler mould. The Export dialog calls it **TPU mould – open box**.

**Parts**
- **Wall quadrants (4).** The block's outline, bolted at both seams. Each one
  fits a 256 mm bed.
- **Core.** It plugs the horn and pulls out through the mouth.
- **Bridge.** It sits across the wall tops on four pins.

**Pour**
- Pour mouth-down onto a flat board you supply. Acrylic gives the front a
  gloss finish.
- One M5 rod runs up through the board, the core and the bridge. It clamps
  everything down and holds the core against buoyancy.
- The walls stand 3 mm above the fill line, and a groove marks the line.
- Nothing else is printed. The rear face is the free surface.

**Core in quarters**
- **TPU mould – open box, core in quarters** (split `mould4`) also cuts the
  core on x = 0 and y = 0, for beds too small for it whole.
- The quarters carry ball keys (a bump on one seam face, a socket on the
  other) a third and two thirds of the way from the throat to the mouth.
  Each key sits midway between the rod hole and the horn wall, so the
  quarters key back into exactly the one-piece core.
- Tape them together round the rod; the bridge's puck or stem clamps their
  tops.
- The core seams touch the horn surface: seal them with Vaseline and sand
  off any fin.

**Optional features**
- **Front step.** Set Front step width/height/depth to add a flange that
  drops into a baffle pocket while the block passes the cutout. The step's
  back is a flat ceiling under the walls, so vents run up from it.
- **Pegged tweeter** (Tweeter seat: *Bare, pegged and glued*, the Soma
  Sonus method). The ring round the throat, the shallow relief outside it and
  the peg sockets all open on the free surface. The bridge carries the
  relief and pins that cast the sockets, so nothing is drilled. Epoxy pegs
  into the sockets, then epoxy the bare tweeter on.
- **Dome tweeter.** The tweeter pocket is wider than the bore, so its puck
  hangs from the bridge rather than the core. That keeps every part
  releasing straight off.

**Materials**
- The pour works for concrete or clear casting epoxy. The README lists both
  weights.
- For clear resin, use a deep-pour epoxy rated for the block's thickness, or
  pour in layers.
- Holes on the rear face are drilled after casting. In epoxy, bond brass
  inserts with epoxy; heat-set inserts do not work.

## Sources

- [Hackaday: casting concrete with a 3D-printed mould](https://hackaday.com/tag/tpu-mold)
- [3printr: concrete figures from 3D-printed moulds](https://3printr.com/youtuber-shows-how-to-make-your-own-concrete-figures-with-3d-printed-moulds-1472418)
- [Additively manufactured TPU mould for concrete casting (Rapid Prototyping Journal, 2022)](https://www.emerald.com/insight/content/doi/10.1108/RPJ-11-2021-0307/full/html)
- [TPU and hybrid TPU-PLA formwork for precast concrete (Illinois)](https://experts.illinois.edu/en/publications/additive-manufacturing-of-tpu-and-hybrid-tpu-pla-formwork-for-cus/)
- [eSUN on TPU 95A for moulds](https://www.esun3d.com/news/12428/)
