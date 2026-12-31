# Phase plugs: what a plug earns in front of a cone, and inside a compression driver

2026-12-31. Collects the phase-plug parts of a wider set of horn probes, plus a control that was missing.
**Simulation only. Nothing here has been built or measured.**

**In short**

- **A chamber and choke in front of a cone filter the cone's own harmonics.** That is most of the benefit, with or without a plug.
- **The plug adds about 3 dB in a 160 mm deep horn and nothing in a 220 mm one**, once the horn without it is tuned equally hard.
  So it is a way to save depth, not a gain by itself.
- **For a band reaching 2.2–2.6 kHz on the 8 in, a large plug adds about 2–4 dB of level from 1.2 kHz up.** This holds with a cone that bends, once the horn is retuned.
  The plug's lead in the overall score does not hold: evenness and pattern are then no better than without it ([section 4](#4-a-cone-that-bends)).
- **With the band ending at 1.8 kHz or lower the plug adds nothing on the 8 in** ([section 3](#3-a-wider-band-where-the-plug-starts-to-pay)). The 6 in was only tried to 3.4 kHz.
- **On the 6 in to 3.4 kHz a plug adds about 2–4 dB from 1.5 kHz up**, in every plugged search, also with a cone that bends. Its best score is better too, but it needs an exact cone depth.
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

## 3. A wider band: where the plug starts to pay

![Horns tuned to 2.6 kHz, their curves, and every score](../images/phase-plugs/wide-band.png)

The study above stopped at 1.4 kHz and scored harmonics. This round asks the usual phase-plug question: how far up does the horn play evenly and hold its
pattern? The same 8NSM64 in a 160 mm horn starts at 300 Hz, and the top of the band moves up. The score combines evenness, a 90° pattern, level
at both ends and steady delay. **It does not include harmonics.** The wall's lip may now reach over the cone, and the horn's area law allows for the plug.

Best score found, lower is better, every horn re-scored on one 10 Hz grid:

| Driver, depth | Top of band | No plug | No plug, shaped wall | Plug |
|---|---|---|---|---|
| 8 in, 160 mm | 1.4 kHz | −1.2 | not run | −1.2 |
| 8 in, 160 mm | 1.8 kHz | −0.6 | not run | −0.4 |
| 8 in, 160 mm | 2.2 kHz | 1.3 | 0.7 | 0.6 |
| **8 in, 160 mm** | **2.6 kHz** | **3.7** | **3.7** | **2.5** |
| 8 in, 110 mm | 2.2 kHz | 1.2 | not run | 1.5 |
| **6 in (6NSM51), 120 mm** | **3.4 kHz** | **6.0** | not run | **3.8** |

- **Up to 1.8 kHz the plug earns nothing.**
- **At 2.2 kHz it beats a plain wall, but a shaped wall does nearly as well** and tolerates errors better.
- **At 2.6 kHz neither plug-free horn keeps up.** The best plugged horn is 2–4 dB louder from 1.2 to 2.3 kHz, and from 1.2 kHz stays 6–7.5 dB down at 45° where the plain one
  narrows to 12 dB down. It gives up 0.8 dB at 300 Hz.
- **The 6 in driver repeats it:** 2–3.5 dB louder from 1.2 to 3.2 kHz, 1.2 dB quieter at 400 Hz.
- **At 110 mm and 2.2 kHz the plug did not help.** That goes against the idea that a plug's lead grows as the horn gets shorter.

The winning plugs are 74–88 mm across on the 8 in cone and 55 mm on the 6 in, 6–9 mm from the cone, ending well inside the horn. The lip matters as much as the plug: without it
the 2.2 kHz horn scores 2.4, against 1.5 without the plug and 0.8 with both (that horn as searched, nothing retuned).

### What could undo this

- **The cone is rigid in the model.** The 8NSM64 breaks up at 2–2.6 kHz, exactly where the plug's gain is. [Section 4](#4-a-cone-that-bends) tests this, and part of the gain goes.
- **The fit is tight.** With a cone 3 mm shallower than assumed, no plugged horn checked here keeps its 6 mm passage. 6 mm deeper takes the 2.6 kHz score
  from 1.6 to 7.3 (on this check's coarser grid). Cone depth is still a guess.
- **A narrow mode remains near 2.35–2.45 kHz** in the 2.6 kHz plugged horns. Its frequency moves with the mesh and 3-D does not show it clearly, so its depth is not
  settled. The search's coarse grid stepped over it: the best score went from 1.7 to 2.5 on the 10 Hz grid.
- **3-D check, 0–45°:** within 0.3 dB for a 2.2 kHz plugged horn, 1.1 dB for the best 2.6 kHz one, 0.5 dB for the 6 in one. The plain 2.6 kHz horn agrees within 0.3 dB up to
  2.4 kHz, then differs by up to 16 dB at 2.6 kHz, because a sharp peak sits about 1 % higher in 3-D.
- **Few starts:** four per arm at 2.6 kHz, two elsewhere (four at 2.2 kHz, 160 mm), 300 solves each, then 100 more on the best two at 160 mm (2.2 and 2.6 kHz) and on the 6 in. At 2.6 kHz the
  worst plugged horn (3.7) only ties the best plain one. The shaped wall had two starts per band.

## 4. A cone that bends

![Horns tuned for a bending cone, the driver fit, and the level of every horn](../images/phase-plugs/bending-cone.png)

Section 3's cone is rigid. Here it is a thin paper shell, driven at the voice coil and coupled to the air both ways. Its stiffness, thickness, density, damping and
surround are fitted to B&C's published response and impedance graphs. Without a horn, from 0.7 to 2.6 kHz, the fitted cone is within 1.6 dB rms of the data sheet; the rigid one is 4.7 dB off.

**Section 3's horns do not survive as drawn.** Their scores go from 0.6–5 to about 3–11, with or without a plug. For the best horn of each kind, the plug's level lead shrinks from about 3 dB to 0.6–1.8 dB.

So the horns were tuned again, each scored on three cones (the best fit, and 25 % softer and stiffer), then judged on seven, four of them new. Two starts of 300 solves per row and goal, 160 mm deep:

| Top of band | Horn | Score (lower is better) | Level, 1.2 kHz to top |
|---|---|---|---|
| 2.2 kHz | Plain wall | 1.3 / 1.3 | 105.0 / 106.3 dB |
| | Shaped wall | 1.2 / 1.9 | 105.1 / 104.0 dB |
| | **Plug** | 1.1 / 1.1 | **108.9 / 109.0 dB** |
| 2.6 kHz | Plain wall | 1.6 / 1.6 | 104.2 / 104.0 dB |
| | Shaped wall | 1.8 / 1.6 | 104.0 / 104.3 dB |
| | Plug | 1.7 / 1.7 | 104.3 / **108.3 dB** |
| 2.6 kHz, tuned for level | Plain wall | 2.2 / 2.5 | 105.5 / 106.0 dB |
| | Shaped wall | 2.2 / 2.3 | 105.3 / 105.7 dB |
| | Plug | 2.4 / 1.7 | 105.6 / **108.3 dB** |

- **On the overall score the plug no longer wins.** The gaps are smaller than the spread between cones.
- **A large plug is still about 2–4 dB louder on average above 1.2 kHz** than the plain-wall horns, on every one of the seven cones. It costs 0.3–1 dB at 300 Hz and 0.2–1.5 dB at 500 Hz, and its 90° pattern is no better.
  The score hides the gain because it penalises a sloping response, which an equaliser could flatten.
- **There are two kinds of plugged horn.** The loud ones have a plug 104–111 mm across, 6.5–7 mm from the cone, under a 150–156 mm opening. The others have a thin plug in a 68–85 mm opening and match
  the horns without one. At 2.6 kHz two of four plugged searches ended in each.
- **Without a plug, all but one search squeezed the cone into a 64–89 mm opening.** None of the twelve plug-free searches found the loud kind.
- **The gain comes from the plug, not from the wide opening around it.** We took the plug out of two loud horns, kept the opening at 140 mm or more, and tuned again with 100 solves,
  for both goals and with a plain or shaped wall. All eight came out 4.6–5.7 dB quieter above 1.2 kHz than the plugged horn they started from, and all scored worse.

### How far to trust it

- **The "tuned for level" goal was added after one plugged horn turned out loud.** It gives the plug-free horns the same chance, but the question came from the data. The 2.2 kHz rows did not depend on it.
- **The driver fit is rough above 2.6 kHz:** 2.2 dB rms from 0.7 to 3.6 kHz, and it misses the 2.85 kHz peak. The graphs do not fix one cone, so several paper types fit equally well.
  Modes that vary around the cone (bell modes) are left out.
- **Cone depth still decides.** The large plugs do not fit a cone 3 mm shallower. With one 6 mm deeper their score goes from 1.2–1.8 to about 3.6–3.7, against about 1.5–2.4 without a plug.
  Every horn that still fits a cone 6 mm shallower, with paper refitted for that depth, scores 5.6–8. **None of these horns should be printed before a cone is measured.**
- **3-D check, 0–45°, 60 % of the top frequency and up:** within 0.8 dB for one horn with and one without a plug at 2.2 kHz, 0.5 dB for the thin-plug 2.6 kHz horn, 1.1 dB for a loud one.
- Wall losses and harmonics were not run with a bending cone.

### The 6 in driver

The same for the 6NSM51: 120 mm deep, 400 Hz to 3.4 kHz, a paper cone fitted to its own data sheet (1.7 dB rms up to 3.4 kHz). Judged on eight cones, five of them new. Two starts of 300 solves each:

| Tuned for | Horn | Score (lower is better) | Level, 1.5 kHz to top |
|---|---|---|---|
| Score | Plain wall | 3.8 / 4.0 | 100.9 / 101.1 dB |
| | Shaped wall | 3.6 / 4.5 | 101.1 / 100.5 dB |
| | **Plug** | **2.5** / 3.5 | **103.0 / 103.3 dB** |
| Level | Plain wall | 3.7 / 4.0 | 101.3 / 100.9 dB |
| | **Plug** | 4.1 / 3.5 | **104.9 / 102.9 dB** |

- **The level gain is more consistent than on the 8 in.** On each of the eight cones, the quietest plugged horn is at least 1.4 dB louder than the loudest plug-free one. It costs 0.3–0.9 dB at 400 Hz.
- **The score gain rests on one horn.** The best plugged horn scores 2.5; the other three (3.5–4.1) overlap the plug-free ones (3.6–4.5).
- These plugs are smaller: 39–49 mm across, 7–14 mm from the cone, under a 103–121 mm opening.
- **They need the right cone depth.** With a cone 3 mm deeper, the best plugged horn goes from 2.3 to 7.1 and the plain one from 3.3 to 4.3. With one 3 mm shallower, the best plugged horn does not fit.
- **The fitted cone looks odd:** it puts 6 g, the limit allowed, in the surround. On a fit with a 2 g surround every horn scores worse (4.9–8.3), but the plugged ones stay ahead in level.
- 3-D check of the best plugged horn, 2–3.4 kHz, 0–45°: within 0.5 dB.

## How far to trust sections 1 and 2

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
- [MacDonald and Hargreaves, 2020](https://doi.org/10.25144/13367) is the Salford study below. We could read only its abstract. It finds that the cavity in front of the cone sets the
  upper limit through its modes, and that plug shape steers directivity slightly, near that limit. Section 3 agrees on where the effect sits.
- That pull request credits Funktion-One's cone-driven plug patent (EP 1 069 803). A [Salford study](https://salford-repository.worktribe.com/OutputFile/1487085) covers phase
  plugs in cone-driven midrange horns. We found it by search and have not read it in depth. Nothing here should be called new.
- Grooved horn walls reached similar or better harmonic figures at 160 mm without needing a plug. That work is separate and not in this repository's `main` yet.

## Where to go next

1. **Measure one 8NSM64 cone:** its depth and dust cap, and its motion from 1 to 3 kHz by laser. Then refit and retune. Everything in section 4 hangs on this.
2. **Measure a 6NSM51 cone too.** Its gain is the more consistent one, and the most sensitive to depth.
3. **Other plug shapes.** Only round bullets with a constant gap were tried: no annular or radial slots, no plug that reaches the mouth.
4. **Score harmonics and bandwidth together.** The two rounds were scored separately.
5. **Get the full Salford paper.** Its host refuses automated downloads.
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
| | `sweep.py` | The faster solver against the original |
| | `band_search.py 8 300 160 2200,2600 1,2` | Section 3's searches. `ARMS=wavy` for the shaped wall |
| | `polish.py 8 160 2200,2600 100 2`, then `rescore.py` | Refine the best, then score all on one grid |
| | `why.py`, `robust.py`, `audit.py`, `check3d.py` with a run's JSON | Plug and lip removed; tolerances; narrow modes; 3-D |
| | `band_report.py draw` | Section 3's figure, from its committed JSON |
| | `flex.py`, `fit_cone.py 45` | The bending cone's known answers; its fit to `8nsm64_datasheet.json` |
| | `flex_judge.py polish-8-plug-160-2600-0` | Section 3's horns on bending cones |
| | `flex_search.py 300 2200,2600 1,2` | Section 4's searches. `GOAL=loud` with 2600 only for the level rows |
| | `flex_robust.py`, `flex_check3d.py` with a run's name | Cone depth and gaps; 3-D |
| | `DRIVER=6` before `fit_cone.py`, `flex_search.py 300 3400 1,2` and the checks | The 6 in driver |
| | `flex_unplug.py 100` | Plug-free searches started from the loud plugged horns |
| | `flex_report.py draw` | Section 4's figure, from its committed JSON |
| `mid_horn` | `phase_round.py smooth 160 260 1` | A plugged search |
| | `phase_checks.py smooth 2 160` | 3-D, cone depth and build errors |
| `shape_probes` | `selftest.py`, `chamber.py`, `driver_air.py` | The solver's known answers; the first probe; the compression driver |

Raw runs go to the git-ignored `runs/`. Scores, knobs, curves and outlines are in [phase-plugs-results.json](phase-plugs-results.json).
`shape_probes` and `mid_horn` are shared with the fold and groove studies, so they also contain code for those shapes.
Section 3's data is in [phase-plugs-band-results.json](phase-plugs-band-results.json). Its first searches (`grid` 20 there) used 20 frequencies; the script now uses 32.
Section 4's data is in [phase-plugs-flex-results.json](phase-plugs-flex-results.json). `8nsm64_datasheet.json` was read off the images of B&C's published graphs.
