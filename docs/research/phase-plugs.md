# Phase plugs: what a plug earns in front of a cone, and inside a compression driver

2026-12-31. Collects the phase-plug parts of a wider set of horn probes, plus a control that was missing.
**Simulation only. Nothing here has been built or measured.**

**In short**

- **A chamber and choke in front of a cone filter the cone's own harmonics.** That is most of the benefit, with or without a plug.
- **The plug adds about 3 dB in a 160 mm deep horn and nothing in a 220 mm one**, once the horn without it is tuned equally hard.
  So it is a way to save depth, not a gain by itself.
- **In a compression driver, a short passage from phase plug to exit matters more at the top than the horn's flare does.**

## 1. A plug in front of a cone

![Three 160 mm horns and their curves](../images/phase-plugs/designs.png)

The idea: a crossover cannot remove harmonics a cone makes, but a chamber behind a choke is an acoustic low-pass that can. The plug fills
the cone's dish, so the chamber can be small and its cross-modes move up.

B&C 8NSM64 (8 in, sealed back), 300–1400 Hz, round 560 mm front, 2.83 V. Harmonics are changes against the same driver in a flat
front at equal level, averaged over the band, with reductions beyond 25 dB (2nd) and 35 dB (3rd) not counted. Two random starts per row.

| Horn | Depth | 2nd, average | 2nd, worst point | 3rd, average | Level, 300–420 Hz |
|---|---|---|---|---|---|
| Open | 160 mm | −7.3 / −7.3 dB | −0.7 / −0.6 dB | −13.1 / −13.0 dB | 105.0 dB |
| Chamber and choke, no plug | 160 mm | −10.9 / −14.4 dB | −0.1 / −0.6 dB | −20.3 / −24.1 dB | 105.2 dB |
| **Chamber and plug** | 160 mm | **−14.6 / −17.4 dB** | **−3.8 / −3.2 dB** | **−23.1 / −27.8 dB** | 105.2–105.4 dB |
| Chamber and choke, no plug | 220 mm | −15.7 / −15.7 dB | −2.8 / −2.8 dB | −25.4 / −25.4 dB | 107.7 dB |
| Chamber and plug | 220 mm | −14.8 / −14.3 dB | −3.1 / −1.5 dB | −26.3 / −25.3 dB | 107.8 dB |

The four chamber rows had 260 solves per start; the open horn has fewer knobs and had 120. With and without a plug, beamwidth stays
within about 7°. The front's width sets it.

**Do not judge a plug by pulling it out.** That is what our first check did, and it overstates the plug. Taking it out of a horn tuned around
it costs 2–5 dB of 2nd harmonic here, and lifts the worst point by 5–9 dB, and 6–14 dB in the four first-round horns (`first_round` in the data; two of them grooved, one
folded). Tuned again without a plug, the 220 mm horn wins all of it back, and the 160 mm horn wins back most of
the worst point but not reliably the average.

### How big, and how close

![Harmonics against plug size](../images/phase-plugs/plug-size.png)

Everything else is held fixed in this figure.

- **Below about 40 % of the cone's radius a plug does little** at 160 mm. The worst point improves sharply between 35 and 45 %, and the averages
  keep improving up to the largest plug that leaves a 6.5 mm passage.
- **The gap to the cone barely moves the averages, but can spoil the worst point.** From 9 to 15 mm the 2nd-harmonic average moves by less than
  2 dB. The worst point swings by up to 11 dB, and the best gap differs between horns, so tune it with the rest.

The best 160 mm plug is 110 mm across with a 9 mm gap, in a 25 mm chamber behind a 100 mm choke, with a 415 mm mouth. The plug is wider than
the choke, so it has to go in before the choke plate. Its supports are not modelled.

### The first probe

![First probe on a 6 in cone](../images/phase-plugs/first-probe.png)

A plain 6 in cone, 300–1500 Hz, horn up to 160 mm deep, prescribed cone velocity rather than a real motor, and no clipping.

- The tuned chamber and plug beats the best open horn by 7 dB of 2nd and 15 dB of 3rd harmonic on average.
- **It does nothing below about 500 Hz.** Those harmonics land inside the pass band, and excursion is largest there.
- The best design without a plug was 5 dB (2nd) and 7 dB (3rd) worse, but only 37 of 170 solves had no plug. The 8 in control above is the
  fairer test.

## 2. Inside a compression driver

![2nd harmonic for several passages and flares](../images/phase-plugs/compression-driver.png)

The air's 2nd harmonic of a 1.4 in driver on a horn, solved to second order. The phase plug is not modelled as slots and rings, only by what it sets:
total slot area and the length of the passage from the plug to the exit.

- **Passage length:** 12 mm instead of 60 mm is worth 4.7 dB at 4–9.5 kHz. All the flares tried are worth 1.9 dB there.
- **Slot area:** 1.6 times the area is 0.7 dB better at the top, 0.6 times is 1.4 dB worse.
- It grows in proportion to pressure: 10 dB more level is 3.2 times the percentage.
- Driver sizes are typical values, not one product. Diaphragm breakup, suspension and motor distortion are not included.

## How far to trust it

- **3-D check with horn-bem**, 0–60°. In band all three horns checked are within 0.3 dB. From 1.4 to 2.8 kHz, where the harmonics land,
  the plugged 160 mm horn is within 2.2 dB, the plug-free 160 mm within 2.8 dB and the plug-free 220 mm within 2.0 dB. The plug's gain is about that size.
- **Two starts are few.** The spread between them at 160 mm (about 3 dB) is as large as the plug's gain, though the plug led both best against
  best and worst against worst.
- **Cone depth is assumed** (34 mm, with a 32 mm radius dust cap); B&C does not publish it. With a cone 8 mm shallower this plug no longer fits.
  8 mm deeper keeps the averages and moves the worst point from −3 to +1 dB.
- **The cone is rigid in the model.** The real one breaks up at 2–2.6 kHz, where some of the harmonics land.
- **First-order harmonics only:** what the horn does to harmonics the driver makes. The driver's own level is unknown. Air noise in the narrow
  passages is not modelled.
- The driver model matches B&C's own curve within about 2.5 dB from 300 Hz to 1.4 kHz.

## Related work

- [Pull request 75](https://github.com/gooey-audio/waveopt/pull/75) adds a phase plug option to the studio for domes and flat throats, with BEM
  sweeps. It found plugs help an untreated dome and narrow the beam of flat-piston horns. It lists a cone source as not modelled yet, which is the case
  studied here. It has conflicts with `main`.
- That pull request credits Funktion-One's cone-driven plug patent (EP 1 069 803). A [Salford study](https://salford-repository.worktribe.com/OutputFile/1487085) covers phase
  plugs in cone-driven midrange horns. We found it by search and have not read it in depth. Nothing here should be called new.
- Grooved horn walls reached similar or better harmonic figures at 160 mm without needing a plug. That work is separate and not in this repository's `main` yet.

## Where to go next

1. **Read the prior art first**, the Salford study above all.
2. **More starts at 160 mm, and shallower horns (90–130 mm)**, with and without a plug. If the plug saves depth, its lead should grow as the horn gets shorter.
3. **Other plug shapes.** Only one round bullet with a constant gap was tried: no annular slots, no radial ones, no plug that reaches the mouth.
4. **Use the plug for the top of the band.** Score path-length spread across the cone, delay and off-axis level, which are what phase plugs are usually for.
   This study scored mostly harmonics and pattern.
5. **Measure one 8NSM64's cone** before any print.
6. **A real compression-driver phase plug:** slots and rings instead of a lumped area and length.

## Reproduce

Python from `python/.venv`, a release `horn-bem`, one or two CPU cores, no GPU. Each script runs from its own folder. In a fresh
checkout, first run `mkdir -p runs/shape-probes runs/mid-horn` at the root.

| Folder in `scripts/search` | Run | For |
|---|---|---|
| `phase_plugs` | `plug_study.py control 160 260 1` | A plug-free search; depth, solves, seed |
| | `plug_study.py ablate` | Plug removed or resized. Uses the raw searches if present, else the committed designs |
| | `plug_study.py check3d 160 2` | A control in 3-D |
| | `report.py draw` | The figures, from the committed JSON alone |
| `mid_horn` | `phase_round.py smooth 160 260 1` | A plugged search |
| | `phase_checks.py smooth 2 160` | 3-D, cone depth and build errors |
| `shape_probes` | `selftest.py`, `chamber.py`, `driver_air.py` | The solver's known answers; the first probe; the compression driver |

Raw runs go to the git-ignored `runs/`. Scores, knobs, curves and outlines are in [phase-plugs-results.json](phase-plugs-results.json).
`shape_probes` and `mid_horn` are shared with the fold and groove studies, so they also contain code for those shapes.
