# Five shape probes beyond directivity

2026-12-28. Light checks of five ideas for band-limited midrange horns, distortion and phase, to decide which deserve a real
search. **Simulation only, first-order where stated.** They follow the first probe set (time, level, baffle rings, midrange
entry, driver distortion) in `tools/acoustic-probes` on branch `t3/explore-acoustic-optimization-goals`.

| # | Idea | Result | Verdict |
|---|---|---|---|
| 1 | Folded mid horn | 120 mm deep, follows a 330 mm straight horn within 1.9 dB rms, 0.3–2 kHz | Pursue |
| 2 | Slow walls (sub-wavelength grooves) | A 150 mm horn acts like a 200 mm one; 10 mm grooves add a steady 25 mm of delay | Pursue, most novel |
| 3 | Chamber and plug as a harmonic filter | Above 500 Hz, 12 dB less 2nd and 22 dB less 3rd harmonic than the best open horn of the same size | Pursue |
| 4 | Where compression-driver distortion is made | Horn shape matters by about 6 dB at 1.6–4 kHz and 2 dB above. The driver's own passage matters more at the top | Use as a selection rule |
| 5 | Passive cardioid mid | 19 dB less level behind the box, 200–800 Hz, from a 4.3 l cylinder | Known to work; build when wanted |

![Cross-sections and results of the five probes](../images/shape-probes/probes.png)

## Method

All bodies are round, so `scripts/search/shape_probes/axibem.py` solves them as bodies of revolution: a few hundredths to a few
tenths of a second per frequency on one core. It matches exact sphere solutions to 0.3 %. Finalists of probes 1, 2, 3 and 5
were solved again with horn-bem on a revolved 3-D mesh. No GPU time was used.

| Check against horn-bem | Largest level difference |
|---|---|
| Folded 120 mm, 0.4–2 kHz, 0–60° | 1.0 dB |
| Grooved horn, 0.5–2 kHz, 0–60° | 0.4 dB; added delay within 3 mm |
| Chamber and plug, 0.4–4 kHz, 0–60° | 0.5 dB |
| Cardioid, cone and slot, 0.2–1.2 kHz, 0–180° | 0.4 dB |

## 1. Folded mid horn

Throat 50 mm, mouth up to 330 mm. Folded and straight horns were tuned with the same flare controls and optimiser (360 and 220
solves), for a smooth response over 350–2000 Hz.

- The folded horn has 222 mm of path in 120 mm of depth. It has 7 dB more level than a straight 120 mm horn over 0.3–2 kHz.
- Response roughness is 1.6 dB rms, against 0.9 dB for the 330 mm horn and 0.25 dB for the short one.
- It is narrower than the long horn: at 30° off axis it is 3–5 dB lower from 1 to 1.5 kHz and 11 dB lower at 2 kHz. On axis
  it collapses above about 2.7 kHz.
- So it suits roughly 300–1400 Hz. A full-range horn could never use it, which is the freedom a band-limited horn buys.
- Not modelled: vibration of the 4 mm walls, and the struts that hold the cup.

## 2. Slow walls

Annular grooves 5 mm wide every 8 mm, in a 150 mm deep horn with a 50 mm throat and 260 mm mouth. Grooves add compliance, so sound
travels slower until they approach a quarter wave. Wall losses are included.

| Groove depth, up to | Acts like a smooth horn of | Level match, 0.3–1.6 kHz | Low end, 300–450 Hz | Holds to |
|---|---|---|---|---|
| 10 mm | 170 mm | 0.7 dB rms | +1.2 dB | over 3 kHz |
| 20 mm | 200 mm | 1.6 dB rms | +2.8 dB | about 2.2 kHz |
| 35 mm (cabinet 14 mm wider) | 220 mm | 1.9 dB rms | +4.5 dB | about 1.6 kHz |

- **For phase:** a groove pattern sets delay without setting depth. That could align a horn with its neighbour passively, or give two
  planes of a horn different path lengths. Above 800 Hz the 10 mm version stays between 19 and 30 mm up to 3 kHz.
- On a 25 mm exit horn, 4 mm grooves add 8 mm of delay up to about 9 kHz, at a cost of 0.9–1.6 dB from 3.5 to 7 kHz.
- Not modelled: air noise at the groove edges, and how to clean or mould them.

## 3. Chamber and plug as a harmonic filter

A crossover cannot remove harmonics a cone makes. A chamber behind a choke can. Same 6 in cone, horn at most 160 mm deep,
300–1500 Hz. First order, as in the first probe set: at equal level the n-th harmonic changes by G(nf) − n·G(f).

| Against the cone in a flat baffle | 2nd | 3rd |
|---|---|---|
| Best open horn (60 solves) | −10.6 dB | −18.1 dB |
| Tuned chamber and plug (170 solves) | −17.5 dB | −33.0 dB |
| Difference below 500 Hz | +3.7 dB | −1.5 dB |
| Difference above 500 Hz | −12.2 dB | −21.6 dB |

- **It does nothing for the bottom of the band**, where excursion is largest: those harmonics fall inside the pass band.
- The plug earns about 5 dB of the 2nd and 7 dB of the 3rd over the best design without one (that comparison had only 37 plugless
  solves).
- On-axis roughness is 2.1 dB rms, against 2.6 dB for the open horn.
- The narrowest passage is 6.5 mm (14 cm²). Turbulence at high level is not modelled.

## 4. Compression-driver distortion against output

The air's 2nd harmonic is solved to second order over the whole sound field, which shows where it is made. It matches the closed
form for a spherical wave within 3 %. Driver sizes are typical values, not one product. At 100 dB and 1 m, rms per band:

| Case | 0.8–1.6 kHz | 1.6–4 kHz | 4–9.5 kHz | Peak excursion at 800 Hz |
|---|---|---|---|---|
| 1 in driver, OS horn | 0.69 % | 0.27 % | 0.95 % | 0.114 mm |
| 1.4 in driver, OS horn | 0.24 % | 0.24 % | 0.88 % | 0.032 mm |
| 2 in driver, OS horn | 0.19 % | 0.23 % | 0.79 % | 0.012 mm |
| 1.4 in, exponential horn | 0.20 % | 0.39 % | 0.86 % | 0.017 mm |
| 1.4 in, slow-opening horn | 0.23 % | 0.41 % | 0.98 % | 0.015 mm |
| 1.4 in, fast-opening horn | 0.46 % | 0.20 % | 0.79 % | 0.051 mm |
| 1.4 in, 12 mm driver passage | 0.21 % | 0.20 % | 0.68 % | 0.043 mm |
| 1.4 in, 60 mm driver passage | 0.32 % | 0.30 % | 1.17 % | 0.019 mm |

- **It grows with output in proportion to pressure:** 10 dB more level is 3.2 times the percentage, so about 1 % becomes 3 % at
  110 dB. No horn shape avoids that.
- A driver with a short passage from phase plug to exit is worth 4.7 dB at the top. The whole range of horn flares is worth 1.9 dB there.
- Fast-opening horns are cleaner from 1.6 to 4 kHz and need more excursion at the bottom, so the flare is a trade against crossover
  frequency.
- A bigger driver barely helps at the top. It helps at the crossover, where excursion rules.
- Not modelled: suspension and motor distortion, diaphragm breakup, 3rd harmonic and intermodulation.

## 5. Passive cardioid mid

A flat 130 mm cone on a round cabinet, with a ring slot filled with resistive material. The solver has no absorbing boundary, so
the slot is a second source with a lumped resistance, and the inside of the box is a damped 1-D pipe. 110 cabinets were solved.

- Best: 170 mm across, 191 mm deep, slot 28 mm wide starting 94 mm behind the front, filling of about 280 Pa·s/m.
- Rear level over 200–800 Hz is −19 dB re front, against −2 dB for the closed box. Directivity index is 5.5 dB against 1.6 dB.
- With the resistance 30 % low or 40 % high it still holds −15 to −16 dB. At half or double it is −11 to −12 dB.
- It costs 3.5 dB on axis at 120–160 Hz and gains 1–5 dB at 200–800 Hz. Near 1.1 kHz the box resonates and rejection fails.

## Suggested next step

**Done on 2026-12-29:** ideas 1–3 on real drivers are in [mid-horn.md](mid-horn.md). A fairer test of the plug in idea 3, which found it
earns less than stated here, is in [pull request 95](https://github.com/gooey-audio/waveopt/pull/95).

Combine 1 and 3: a compact 300–1400 Hz folded horn with a tuned chamber for a chosen mid driver, using its real parameters and
directivity as a constraint. Grooves are the natural next experiment to print, because one straight horn with and without them tests the idea.

## Prior art seen

Found by search and not read in depth: a [metamaterial horn patent](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10701478)
with slowed channels, [corrugated-tube measurements](https://janeway.uncpress.org/capstone/article/2024/galley/2402/download), a
[passive cardioid patent](https://www.fulcrum-acoustic.com/wp-content/uploads/2019/10/Passive-Cardioid-Speaker-Patent.pdf), and
[work on phase plugs in cone-driven midrange horns](https://salford-repository.worktribe.com/OutputFile/1487085). None of these
ideas should be called new without a proper search.

## Reproduce

From `scripts/search/shape_probes`, with `python/.venv/bin/python` and a release `horn-bem`: `selftest.py`, `folded.py` (once per kind and
depth, for example `folded.py folded 120 180`), `slow_wall.py`, `slow_equiv.py`, `chamber.py`, `driver_air.py`, `cardioid.py 110`,
`cardioid_checks.py`, `check3d.py slow|folded|chamber|cardioid`, then `report.py`. Runs land in `runs/shape-probes` (git-ignored). Curves and
designs are in [shape-probes-results.json](shape-probes-results.json).
