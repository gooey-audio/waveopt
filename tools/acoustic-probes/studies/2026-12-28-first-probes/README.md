# First probes: which objectives beyond beamwidth are worth a search

2026-12-28. Five probes, each a small sample and a short local search on one thing the solver returns besides
directivity. 668 designs solved in 105 minutes on a 2-core VM, at commit 70d2e8e.

Results: `runs/probes/{wg,rings1,rings2,entry,hd-dome,hd-de250}/rows.jsonl` and `runs/probes/report*.html`
(git-ignored). What was found: [FINDINGS.md](FINDINGS.md).

## Rerun

```bash
target/release/acoustic-probes wg                         # probes 1 and 2
target/release/acoustic-probes rings --rings 2            # probe 3
target/release/acoustic-probes entry                      # probe 4
target/release/acoustic-probes hd --family dome           # probe 5 (or --family de250 --out runs/probes/hd-de250)
python3 tools/acoustic-probes/studies/2026-12-28-first-probes/analyze_wg.py     # text summary of probes 1 and 2
python3 tools/acoustic-probes/studies/2026-12-28-first-probes/analyze_hd.py     # text summary of probe 5
python3 tools/acoustic-probes/studies/2026-12-28-first-probes/report.py         # charts: runs/probes/report.html
```

Every probe runs on two cores in minutes: the models are quarter models of 500 to 1,000 unknowns, 3 to 6 s per
design. `wg-check`, `hd-check`, `rings-check` and `entry-check` re-solve named rows on a finer mesh.

| File | What it does |
|---|---|
| `analyze_wg.py`, `analyze_hd.py` | Text summaries of the waveguide and distortion probes |
| `report.py`, `text.json` | The charts page, one section per probe (`--only entry\|hd\|wg\|rings`), and its texts |

## The probes

| Probe | Geometry | What it measures | Searched |
|---|---|---|---|
| 1 · time (`wg`) | wgs4 family: SB26ADC 1 in dome, superellipse mouth, centred in the 004 baffle | On-axis delay as a distance behind the baffle, how far it moves with frequency, and the centre of the wavefront in each plane | 12 knobs, depth opened to 15–90 mm |
| 2 · level (`wg`) | the same solves | Level and radiated power in the 1.5–3 kHz crossover band, relative to the bare dome on an infinite baffle | the same |
| 3 · rings (`rings`) | A 1 in piston centred in a 220 mm round baffle, with annular trenches | Ripple of the response at 0–45°, 0.9–8 kHz | radius, width and depth of 1–3 trenches |
| 4 · entry (`entry`) | A published horn (default wgs3 `fs-EL-La039`) with patches of its wall driven as midrange ports | Midrange gain, how high it reaches before the throat reflection notches it, its time offset to the compression driver, and how the two sum off axis | port position, length, width and wall |
| 5 · distortion (`hd`) | The wgs4 dome family, or the wgs3 smooth-ellipse DE250 family | The change in the driver's own 2nd and 3rd harmonic at equal level, and the 2nd harmonic the air adds between the diaphragm and the listener | the family's knobs |

### How the numbers are defined

- **Delay position.** The slope of the on-axis phase against wavenumber, at 2 m, is the distance to a point
  source that would have the same delay. It includes the delay that comes with the response's own shape (the
  baffle step, the guide's gain), as a measurement would.
- **Wavefront centre.** The point on the axis whose spherical wave best matches the phase across ±40° of an
  arc at one frequency. It needs no frequency derivative, so it does not depend on the response's shape. The
  gap between the horizontal and the vertical centre is the astigmatism.
- **Level re an infinite baffle.** Pressure divided by ρ f U / r, where U is the volume velocity of the driven
  surface. 0 dB is the same source flush in an infinite wall.
- **Driver harmonics.** A driver's n-th harmonic, relative to its fundamental, grows as excursion^(n−1) to
  first order. A shape with gain G(f) needs that much less excursion for the same level and passes the harmonic
  with its gain at n·f, so against the bare source on a flat baffle the harmonic changes by G(n·f) − n·G(f) dB.
  This ranks shapes; the absolute level needs a measurement of the driver.
- **Air harmonics.** A wave distorts as it travels: the 2nd harmonic is β k / (2 ρ c²) times the pressure
  amplitude integrated along the path (β = 1.2, weak distortion). The probe integrates the on-axis pressure from
  6 mm in front of the diaphragm to the listener at 2 m and quotes the result at 94 dB there. It doubles for
  every 6 dB of level and every octave.
- **Ripple.** RMS deviation of a response from its own quadratic trend in log frequency, so a smooth tilt or
  baffle step does not count.
- **Sum loss.** Two sources level-matched and in phase on axis, as a crossover leaves them: the loss of their
  sum off axis against the sum of their magnitudes. 0 dB means they stay in phase.

### What the models leave out

- Walls are rigid and the air is lossless. A narrow trench rings harder here than it will when built.
- A midrange port is a patch of horn wall moving at uniform velocity. The port's own air mass, the chamber
  behind it and the hole it leaves in the wall for the compression driver are not modelled.
- The dome is the studio's source: a cap moving along its normal at uniform velocity.
- Distortion is not solved: both harmonic measures are first-order consequences of linear results. The air
  measure follows the axis only and assumes the harmonic travels as the fundamental does.
- Probe 3 is a body of revolution. A rectangular baffle spreads its edge distances and ripples less to begin
  with.
