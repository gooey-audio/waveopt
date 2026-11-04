# Final DE250 horn: concrete ellipse, rolled lip, through-bolt, A1 halves mould

The horn that goes on top of the cabinet. It is wgs3's best ellipse (fs-EXR-Lb020, softened Cross Ribs) re-optimised in
[wgs4](waveguide-search.md#wgs4-final-de250-ellipse-in-an-a1-halves-mould-2026-11-03). The changes from Lb020:

- It is small enough that its TPU mould prints in **two halves** on a Bambu Lab A1.
- It has a rolled lip and a slim back: a 90° lip taper, with no conical fill between the lip and the flange.
- It bolts straight onto the DE250's M6 studs through a **12 mm concrete flange**, like the printed
  *DE250 validation · Round 130 ALTERED · through-bolt* test part ([validation.md](validation.md)).
- A ½″ birch brace between the driver and the horn ties both to the cabinet, so the assembly can't topple.

Design: `examples/designs/de250-final-exr-halves.json`, saved in the shared library as
*DE250 final · Ellipse Cross Ribs · halves · through-bolt*.

## Acoustics (free-standing, no baffle)

| | Full score | Coverage error | Mean H × V | Pattern control from | Casting |
|---|---|---|---|---|---|
| **Final** (fh-EXR-Lb036 on the final mounting) | **88.5** (Excellent) | 0.234 oct | 94° × 86° | H 1.36 kHz, V 2.08 kHz | 225 × 185 × 73 mm, 1.35 kg |
| Final at 0.75× mesh | 88.2 | 0.235 | 94° × 86° | same | |
| wgs3 Lb020 with a lip, full size | 93.6 | 0.158 | 93° × 80° | H 0.89 kHz, V 1.36 kHz | 340 × 275 mm, quadrants only |
| Lb020 scaled to 0.66 (the search's seed) | 81.0 | 0.232 | 86° × 77° | H 1.57 kHz, V 2.40 kHz | 225 × 182 mm |

- The halves limit costs Lb020 about 5 points. Pattern control starts about half an octave higher, which is the
  price of a mouth about 2/3 the size.
- Naive scaling lost 12.6 points. The search won back 7.5 of them, mainly with these changes:
  - a shallower horn (55 mm against 66 mm scaled);
  - a lower OS k;
  - a slightly wider mouth;
  - the smallest lip (10 mm).
- Beamwidth holds at about 95° × 85° from about 2 kHz to 16 kHz. It narrows to about 51° above 16.5 kHz, which is
  throat-limited.
- Below about 1.4 kHz H and 2.1 kHz V the pattern widens, so with the DE250's recommended 1.6 kHz crossover the
  vertical is still widening through the first half-octave.
- Mesh refinement of the search shape (Full × 1 → 0.8 → 0.64, 2–20 kHz) stays within the 2% pressure and 2°
  beamwidth tolerances everywhere.
- The BEM drives a piston at the throat. The real bore is 18 mm of rear plate plus 14.7 mm of brace and gaskets,
  about 33 mm of Ø25.4 tube. On the validation horn a bore moved the polars by about 1 dB at 90° and showed up mainly
  in the throat-impedance ripple ([validation.md](validation.md#reference-runs)). Line it up with a dowel (below) so
  there is no step.

```bash
python/.venv/bin/python -m waveopt_studio solve examples/designs/de250-final-exr-halves.json --tier full -o final.json
```

## Mould (TPU, A1, halves)

```bash
python/.venv/bin/python -m waveopt_studio export examples/designs/de250-final-exr-halves.json --split mould -o final-mould.zip
```

For the printed masters, build the zip at the fine `print` tier. Its facets are small enough that the cast doesn't
copy them:

```bash
python/.venv/bin/python -c "import json,sys; sys.path.insert(0,'python'); from waveopt_studio import mould; \
d=json.load(open('examples/designs/de250-final-exr-halves.json')); \
open('final-mould.zip','wb').write(mould.export_mould(d, tier='print', stem='de250-final')[0])"
```

| Part | Print size (mm) |
|---|---|
| `core` (slab down) | 248.9 × 249.2 × 83.0 |
| `half-R`, `half-L` (outer face down) | 63 × 249.2 × 127.4 |
| `stand` cup (cradle stand) | 169 × 55 × 63.6 |

- **Fit.** It fits the 256 mm bed with about 7 mm to spare. The halves split on x = 0, so the seam runs across the
  wide axis. The y seam has less undercut, but its clamp ears would run 289 mm. `build_mould` now takes the seam
  whose parts fit the bed.
- **Materials.** About 1.35 kg of concrete for the horn and 0.53 kg for the stand. About 1.5 kg of TPU.
- **Release.**
  - The core and the stand cup slide straight off.
  - The halves have 0.03–0.04 cm³ of undercut per mm of pull. The cross-rib dents reach the outer body at the seam.
    The strict release check flags any overlap over 50 mm³ after a 5 mm pull, so it reports the halves as "locked".
    That is about 20× below what TPU flexes past (~0.6 cm³/mm, [tpu-mould.md](tpu-mould.md#the-release-check)).
  - Oil the shell well and peel each half back from the seam.
- **Fin.** The lip parts at its widest point, 10 mm behind its front. Sand off the fin there.
- **Holes.** The two Ø6.9 stud holes (at 12 and 6 o'clock on Ø76) are drilled after casting, through the 12 mm
  flange. Use a masonry bit with hammer off, and back the flange on wood.

## Mounting stack and bolts

From the driver forward:

| Layer | Thickness (mm) |
|---|---|
| DE250 mounting face | |
| Neoprene or cork gasket | 1.0 |
| ½″ birch-ply brace | 12.7 |
| Gasket | 1.0 |
| Concrete flange (Ø113) | 12.0 |
| M6 × 18 fender washer | 1.6 |
| M6 nut | 5.0 |
| Thread left above the nut | 1.5 |
| **Studs proud of the driver face** | **≈ 35** |

- **The stock studs are too short.** The DE250's set-screw studs stand about 15–16 mm proud of the driver. On the
  8 mm validation flange that leaves about 7 mm past it, just enough for a washer and nut.
- **Buy longer ones.** The holes in the driver are M6, so the studs can't be thicker, only longer. Unscrew a stock
  stud and measure its length L. The new length is L + 20 mm (about 35 mm proud, against 15 mm today), rounded up.
  Options:
  - A2 stainless M6 set screws (DIN 913/916);
  - M6 threaded rod cut to length;
  - M6 cap screws threaded in from the horn side, with heads on the fender washers.
- **Print report.** `print.driver.spacer` (14.7) is set in the design, so the report gives the same 35 mm. The
  report also confirms at least 15 mm clear over the nuts before the horn wall closes in.
- **Bolt angle.** The bolts sit at 90°, where the ellipse's wall closes in slowest. At 0° and a 14 mm rear plate,
  only 8 mm was clear.

## Brace

```bash
python/.venv/bin/python scripts/dev/de250_brace.py examples/designs/de250-final-exr-halves.json -o de250_brace.svg
```

The script writes a 1:1 drill template (print at 100% and check the 100 mm bar).

- **Tongue.** 150 × 168 mm (cabinet top to 70 mm above the axis), with the axis 97.7 mm above the cabinet top.
  - The Ø25.4 bore: 1″ Forstner bit.
  - 2 × Ø6.6 holes on Ø76 on the vertical line.
- **Foot board.** Glue and screw it to the tongue, then screw it to the cabinet top. Run it forward under the horn:
  up to 55 mm keeps 3 mm of air under the horn body. The cradle stand's saddle takes the space under the driver.
  The saddle now sits 14.7 mm further back with the driver, and its arm is off, so it stays clear of the brace.
- **Alignment.** Push a 25.4 mm (1″) dowel through the driver exit, the brace and the horn bore before tightening,
  so the three bores line up.

## Strength

These are hand estimates for a fine, home-cast concrete:
- f′c ≈ 30 MPa;
- tensile and flexural strength ≈ 3 MPa;
- bearing kept to ≤ 10 MPa, about a third of f′c.

The driver and horn weigh about 1.3 kg and 1.35 kg. The horn's centre of mass is 34 mm in front of the flange.

**Clamp bearing under the washer.** This is what sets the torque. Preload F ≈ T / (0.2 × 6 mm), about 0.83 kN per
N·m.

| Washer | Bearing area | Clamp at 10 MPa | Torque |
|---|---|---|---|
| M6 DIN 125 (Ø12) | 81 mm² | 0.8 kN | ~1 N·m |
| **M6 × 18 fender (DIN 9021)** | 222 mm² | 2.2 kN | **~2.5 N·m** |
| M6 × 24 fender | 420 mm² | 4.2 kN | ~5 N·m |

- Use the fender washers and stop at about **2 N·m**: snug, then a quarter turn. The Ø17 seats are flat, and an
  Ø18 or Ø24 washer clears the Ø45 throat column.
- Under a plain washer at 2 N·m, the concrete would see about 20 MPa locally, which is enough to crush the face
  under the washer.

**Flat seat.** The flange must bear flat.
- **Rocking seat.** If it touches only near the throat, each bolt bends it like a cantilever from the column out to
  the bolt line, about 15 mm.

  | Torque | 8 mm flange | 9.6 mm (+1/16″) | 12 mm |
  |---|---|---|---|
  | 1 N·m | 40 MPa | 28 MPa | 18 MPa |
  | 2 N·m | 80 MPa | 55 MPa | 35 MPa |

  All of these are far above the ~3 MPa that cracks concrete. Thickness alone can't make a rocking seat safe;
  12 mm is 2.25× stronger than 8 mm, not 10×.
- **The fix.** Seat the flange flat:
  - The birch brace gives the flange a flat, slightly compliant face.
  - Add a gasket on each side of the brace.
  - Screed the pour's top (the rear face) dead flat. Press a flat plate onto the over-filled top, or sand the cured
    face on 80-grit paper on glass.

**Handling.** Carrying the assembly by the driver, at 3 g:
- About 0.17 MPa in the 10 mm wall of the Ø45 throat column.
- About 0.56 MPa if the wall were the validation part's 4 mm.
- Neither is a problem at this weight.

The 10 mm wall is there for the casting, not the load: 4 mm concrete sections chip, and a fine mix struggles to fill
them without voids. That is why the repo's concrete minimum (`CONCRETE_MIN_MM`) is 10 mm, the same reason the stand
foot is 10 mm.

**Bolts.** The bolt couple from the horn's own weight is about 18 N per stud at 3 g, which is negligible for M6.
