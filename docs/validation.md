# Bench validation: DE250 Round 130

This is the smallest one-plate print that checks the BEM against a measurement. The horn is an axisymmetric OS waveguide with a Ø130 mm mouth, driven by a B&C DE250 and measured with REW and a USB mic, angle by angle by hand. Only the shape of the polars is compared: normalized off-axis curves and −6 dB beamwidth. Neither depends on the driver's on-axis response. Absolute SPL is not compared, because the BEM drives a flat 1 m/s piston and the DE250 has its own phase plug.

Why this part:

- **Axisymmetric**, so H = V. One plane validates the model, and the difference between H and V measures the fixture. It has no creases or flutes, so it is the best-converged shape the studio makes.
- **The Ø130 mouth** puts the widening → controlled transition at about 2–2.4 kHz, inside the DE250's band. That gives three regions to compare: widening below, about 80–90° from 3 to 13 kHz, and throat-limited narrowing to about 55° at 17–20 kHz. A smaller mouth would mostly measure edge diffraction.
- **Free-standing with no baffle**, because a box like the one the BEM uses can't be printed in one pass. The reference run instead imports the printed part plus the ring, and models the DE250 body as a Ø120 × 62 mm plug, so the simulated object is the one on the bench.

## Parts (one plate on a Bambu A1)

- Preset **DE250 validation · Round 130** (also `examples/designs/de250-validation-round130.json`): 130 × 46 mm deep, 90° × 90° OS, Ø160 × 8 mm flange with no holes. It uses a 45° chamfer ledge and a 45° body, so it prints support-free, rear face down. The rear plate is 8 mm. About 270 g, 160 × 160 × 54 mm.

  ```bash
  python/.venv/bin/python -m waveopt_studio export examples/designs/de250-validation-round130.json -o horn.stl
  ```

- The adapter ring, Ø154 × 6 mm. The DE250's M6 holes are tapped (2× on Ø76 at 180°), and on a one-piece horn those bolt heads would sit under the horn wall. So the ring screws to the driver with two M6 × 12 countersunk screws, heads flush on the horn side. The horn then screws to the ring with four M4 screws from behind, into heat-set inserts (Ø5.6 × 9 mm holes on Ø140). The M4 heads clear the driver body.

  ```bash
  python/.venv/bin/python scripts/dev/de250_ring.py examples/designs/de250-validation-round130.json \
      -o de250_ring.stl --sim horn_ring_sim.stl
  ```

  The ring prints driver-side down. Check the M6 thread depth in the driver before choosing the screw length.

- **Through-bolt variant, no ring**: `examples/designs/de250-validation-round130-through.json`, saved in the shared library as *DE250 validation · Round 130 ALTERED · through-bolt*. This is a rolled-lip copy that bolts straight onto the DE250's own M6 screws, 2× on Ø76 at 180°. An 8 mm flat flange around the throat column has 6.9 mm through holes, and an M6 washer and nut go on each screw on the horn side. A 90° lip taper and a 4 mm wall keep the body slim, so the nuts can be reached from the side. That needs tree supports under the lip and the outer shell, which are non-acoustic. The screws must stand about 16 mm proud of the driver face; 1.5" (38 mm) screws are comfortable. Its outer body differs from the Round 130 above, so simulate this design itself for the comparison. The final concrete horn built on this mounting is in [de250-final.md](de250-final.md).

  ```bash
  python/.venv/bin/python -m waveopt_studio export examples/designs/de250-validation-round130-through.json -o horn_through.stl
  ```

- Slicer: 0.12 mm or variable layer height on the bowl, 4 walls, 15% gyroid infill. Check the 25.4 mm bore with a dowel. It is 14 mm long: 8 mm of rear plate plus 6 mm of ring.

## Reference runs

```bash
# Parametric (piston at the bore's mouth end, no bore, no driver body)
python/.venv/bin/python -m waveopt_studio solve examples/designs/de250-validation-round130.json --tier full -o sim_param.json
```

The as-printed reference imports `horn_ring_sim.stl` free-standing, with throat 25.4, `plug_r` 60 and `plug_len` 62 (Studio import, or `POST /api/imports` with those form fields). Simulate it at Full and use that run for the comparison.

At Full, the bore and driver body barely move the polars: about 1 dB at 90° and about 0.3 dB at 30°. The pattern-control frequency rises from 2.1 to 2.4 kHz. The bore does show up clearly in the throat impedance (ripple 0.09 → 0.44).

Mesh convergence (`scripts/dev/bem_convergence.py --design … --frequencies 2000 4000 8000 12000 16000`, 2026-10-30):

| Refinement | Unknowns | Max pressure change | Max beamwidth change |
| --- | --- | --- | --- |
| Full → 0.8 | 502 → 746 | 2.7% (16 kHz), 2.3% (8 kHz) | 1.6° |
| 0.8 → 0.64 | 746 → 1166 | 1.5% | 1.4° |

The first step misses the 2% screening tolerance at 8 and 16 kHz. Even so, 2.7% is about 0.2 dB, far below what a bench measurement resolves.

## Measuring

1. **Protect the driver**: a 10 µF film capacitor in series (about 2 kHz first-order high-pass at 8 Ω). Sweep 500 Hz–20 kHz at about 1 V or less.
2. **Mount**: clamp the driver body on a mic stand, with the horn axis at least 0.6 m from the bench, walls and ceiling. With the mic at 1.0 m, the first reflection then arrives at least 1.6 ms after the direct sound. Gate just before it, so data is usable from about 600 Hz, and the comparison starts at 1.5 kHz. The BEM arc is at 2 m. The normalized polars of a 130 mm mouth barely change between 1 and 2 m.
3. **Rotate about the mouth-plane centre**, which is the BEM arc's origin, not the driver. Measure 0–30° in 5° steps, then 40–90° in 10° steps.
4. **REW**: use the loopback timing reference, and the same gate and window for every angle. Export each measurement unsmoothed (*File → Export → Export measurement as text*) into one directory named `h_0.txt`, `h_+5.txt`, … `h_+90.txt`. For the vertical plane, roll the assembly 90° in the clamp and save as `v_…`. One side per plane is enough: the other side is mirrored.
5. **Compare**:

   ```bash
   python/.venv/bin/python -m waveopt_studio compare --sim sim_printed.json --meas meas/ -o compare.png
   ```

   This writes `compare.png` and `compare.json`. The PNG shows the normalized off-axis curves (measured solid, BEM dashed), the beamwidth, and a measured − BEM error map. The JSON gives RMS and max dB error per angle, beamwidth error, and the pattern-control frequency for each. The measurement is smoothed to 1/6 octave by default (`--smooth`), and the band is 1.5–16 kHz (`--f-lo/--f-hi`).

## Reading the result

Targets for 1.5–10 kHz:

- beamwidth within ±10%
- normalized off-axis within ±1.5 dB RMS at angles up to 60°
- pattern control within about one frequency step

If H and V differ by more than the BEM error, the fixture is the cause (stand, cable, rotation axis), not the model. Above about 10 kHz, the DE250's exit wavefront is not a flat piston. A steady narrowing or widening there tests that assumption rather than the solver, which the convergence study above covers.
