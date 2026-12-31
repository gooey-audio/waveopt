# Throat lobes: widening a large-exit horn's top octave with a sculpted wall

Research record, 2026-12-28. Written to be turned into a blog post, so it holds the story, the numbers, the figures and
the reasons for doubt. **Simulation only: nothing here has been printed or measured.** This is the main page of the study.
The two method records behind it are [throat-pinch.md](throat-pinch.md) and [wall-sculpting.md](wall-sculpting.md).

**In one paragraph.** A 1.4 in compression driver on a smooth 90 × 60° horn narrows above about 12 kHz, because the exit
itself is several half-wavelengths wide. We let a boundary-element solver choose 59 small smooth bumps for the wall, 44 of
them in the first half. The result is a cross-shaped throat that nobody drew. It holds the horizontal beam 22–33° wider on average at
15–18 kHz, and the improvement survives finer meshes, frequencies the search never saw and three different driver
wavefronts. It costs a too-wide beam around 8–12 kHz, is gone by 17.7 kHz, and depends on the bumps being within
about 10 % of their designed height.

![Smooth horn, lobed horn and a close-up of the throat](../images/throat-lobes/shape.png)

## The problem

The horn is 310 × 180 mm, about 135 mm deep, with a 35.6 mm (1.4 in) exit and a 90 × 60° target.

- A flat piston 35.6 mm across beams to about 53° at 15 kHz without any horn. A wall can only turn sound that reaches it.
- The exit's first round cross mode starts at about 11.7 kHz. Below it, only a plane wave can enter the horn. Above it, the
  shape of the wave leaving the driver matters, and a smooth wall has no means of correcting it.

So the best smooth horn holds 85° horizontally to about 10 kHz and falls to 47° at 15–18 kHz with a flat wavefront.

## How we got there

1. **A hand-drawn fold failed.** The starting point was the folded throat of commercial X-shaped horns. Over about 7,600
   scored designs on three horns, a parametric fold never beat an equally optimised smooth wall by more than the noise of
   the score ([throat-pinch.md](throat-pinch.md)).

   ![Error score against fold depth](../images/throat-lobes/fold-depth.png)
2. **So we stopped drawing shapes.** The wall got a general vocabulary: small bumps, each a ring or a pattern of 2, 4, 6, 8
   or 10 lobes at some depth. Every bump was solved once at a small height, which shows how the whole balloon responds to it.
   The best combination can then be found on that linear model for free, checked with a real solve, and the model corrected.
   On four horns, tuned to a flat driver over 1–15 kHz, lobes did the work and rings alone did almost nothing.

   ![First search on four horns](../images/throat-lobes/first-search.png)

   *J in the titles is from the finer mesh at unseen frequencies; the curves are search scores. Each round also spent one
   solve per knob to learn the sensitivities, which the curves leave out, so the arm with lobes used more solves in total.*
3. **The first winner was a trap.** Tuned for a perfectly flat piston, it improved the score from 4.26 to 3.52 over
   1–15 kHz. With a driver that moves less at its edge it was *worse* than smooth (4.15 to 4.44). It had learned the source.
   It had also learned the band: judged to 17.7 kHz it gains nothing even with the flat driver (7.64 to 7.63).
4. **The second search used three sources at once:** flat, diverging at 10°, and half velocity at the edge. It got 24
   narrower bumps close to the exit and put 12 of its 20 frequencies above 8 kHz. That gave the horn described here.
5. **The control.** The same optimiser, with the same rounds, but only the ordinary profile knobs and the mouth's corner
   radius, moved the search score from 6.61 to 6.61. The lobed arm reached 4.90 and then 4.80. More rounds on the ordinary
   knobs were not going to find this. (The lobed arm has 68 knobs against 9, so it spent more solves per round.)

![The throat at each stage of the search, with scores for three drivers](../images/throat-lobes/lineage.png)

Stage 3 is better than the final design with flat and diverging drivers, and worse than smooth with the edge-weak one. The
final design beats smooth with all three. The round just before it does too, with an equal mean score (5.33 against 5.35),
so the final pick between those two is a coin toss.

## The shape

![The preset in the studio](../images/throat-lobes/studio.png)

![Wall sections at four depths](../images/throat-lobes/sections.png)

- At 27 mm the passage is a wide flat slot crossed by a narrow vertical one. By 66 mm it is close to an ordinary
  rounded rectangle again. The exit and the mouth are untouched.

![Position, lobe count and size of every bump](../images/throat-lobes/bumps.png)

- The largest terms are 4-fold and 8-fold lobes between 10 and 46 % of the depth, each changing the radius by 10–16 %. Rings
  alone earned at most 0.09 in the first search, which is noise. Random lumps were far worse than smooth.

**The bumps work as a set.** Removing groups from the flat-driver design of the first search (not repeated on the final one),
where smooth scores 4.26 and the full set 3.52:

| Kept | J, 1–15 kHz, flat driver |
|---|---|
| All 35 bumps | 3.52 |
| Lobes only, no rings | 4.47 |
| Bumps in the first 40 % of the depth only | 4.50 |
| Bumps beyond 40 % only | 4.91 |
| None (same profile) | 4.65 |

So neither the throat cross alone nor the lobes without their rings would do, although rings alone earn almost nothing.

**Why it might work (a hypothesis, not tested).** Each arm of the cross is narrower than the exit, so it spreads more at the same
frequency, and the inward ridges steer sound towards the side walls. In mode terms, lobes couple the plane wave into the
cross modes with 4 and 8-fold patterns, in a mix that recombines as a wider beam. A modal decomposition a few centimetres into the horn
would test this.

## Results

37 frequencies the search did not use, 30 of them in 8.1–17.7 kHz, on about 7,100–8,000 triangles per quarter model. J is
the study's error score over five half-planes: coverage, constancy, lobing and throat ripple. Lower is better, and
differences under about 0.15 are noise.

| Driver wavefront | J smooth | J lobes | Horizontal beam, mean 15–17.7 kHz | Range with lobes |
|---|---|---|---|---|
| Flat | 7.64 | **5.16** | 47° → 69° | 57–78° |
| Diverging, 10° | 8.16 | **5.88** | 49° → 81° | 58–90° |
| Half velocity at the edge | 5.52 | **5.00** | 59° → 83° | 58–93° |

![Beamwidth against frequency](../images/throat-lobes/beamwidth.png)

![Horizontal beam maps](../images/throat-lobes/horizontal-beam.png)

### Checks

![Scores of the checks for three drivers](../images/throat-lobes/checks.png)

| Check | J flat | J diverging | J edge-weak | Reading |
|---|---|---|---|---|
| Smooth horn | 7.64 | 8.16 | 5.52 | |
| Lobes | 5.16 | 5.88 | 5.00 | |
| Lobes, about 4,300 triangles | 5.18 | 5.84 | 4.89 | Not a mesh effect |
| Bumps 10 % shallower | 5.23 | 6.15 | 4.86 | Still better everywhere |
| Bumps 10 % deeper | 5.73 | 6.26 | 5.75 | Worse than smooth with the edge-weak driver |

Throat loading is unchanged. On-axis roughness above 8 kHz is 0.5–0.8 dB for both horns.

## What it does not fix

- **Overshoot.** Around 8–12 kHz the horizontal beam averages 104–108° and peaks at 112°, where the smooth horn averages
  80–85°. This is the main cost.
- **The very top.** At 17.7 kHz it is back to 57–58° with every driver, 7–13° wider than smooth.
- **Vertical and diagonal beams** gain much less at the top: vertical goes from 48° to 54° with a flat wavefront.
- **Lobing** rises from 0.14–0.21 dB to 0.23–0.54 dB on average.
- **It is one horn.** The bumps belong to this size, depth, exit and coverage. The method should carry over; the shape will not.
- **Mounting matters.** The studio preset has a wider flange and baffle and keeps about half the gain: 4.01 over 1–15 kHz with
  a flat driver, against 3.66 in the study's baffle and 4.41 for the smooth horn.
- **The preset's driver mount is a placeholder.** It carries the studio's 1 in, 4-bolt 76.2 mm pattern. Set the pattern of the real
  1.4 in driver before printing.
- **The studio score hardly sees it** (78.8 to 79.9), because it weights the top octave lightly.

## What would change our minds

1. **A measurement.** Print both horns, use one driver, and measure horizontal polars at 8–18 kHz. The model
   predicts at least 20° of extra width at every frequency from 15 to 17 kHz. If a real driver shows less than that, its wavefront is not
   one of the three we assumed.
2. **The driver's real wavefront.** Above 11.7 kHz it decides everything. Phase-plug patterns and diaphragm breakup are not
   modelled.
3. **Print accuracy.** 10 % of the largest bump is well under a millimetre near the exit.

## Where to refine next

1. **The 8–12 kHz overshoot** is the main cost. Score that band separately or give it more weight.
2. **Fewer bumps.** 59 were allowed and many are tiny. Prune, retune, and see how few keep the gain.
3. **Tolerance in the search.** Score each candidate also at ±10 % bump height, since the deeper case is what fails.
4. **The mounted horn.** Tune with the preset's own flange and baffle, which now cost about half the gain.
5. **Then print** the smooth and lobed pair, as above.

To continue the search in a fresh checkout, restore the search points, which are otherwise only in the git-ignored `runs`:

```bash
python/.venv/bin/python scripts/search/throat_lobes_evidence.py restore
python/.venv/bin/python scripts/search/sculpt_study.py top --arms near --resume u --tag v   # slow on CPU; --gpu uses Modal and costs money
```

## Points for a blog post

- Copying a famous shape failed; asking the solver what the wall should do worked.
- The first success was overfitted to an ideal piston. Testing with a different source caught it.
- The gain sits where the exit is large compared with the wavelength. The first search also found smaller gains on
  1 in and 2 in horns, but those were tuned to a flat driver only and are not robust results.
- Honest framing: a promising simulated shape with a clear cost, waiting for a print.

## Evidence and files

| Claim | Evidence |
|---|---|
| Folds do not help | [throat-pinch-results.json](throat-pinch-results.json), `fold-depth.png` |
| Lobes help, rings alone do not; ablations | [throat-lobes-evidence.json](throat-lobes-evidence.json) `first_search`, `first-search.png` |
| A flat driver misleads the search; rejected designs | same file, `candidates`, `lineage.png` |
| The final gain, with three drivers | [wall-sculpting-results.json](wall-sculpting-results.json), [throat-lobes-balloons.json](throat-lobes-balloons.json), `beamwidth.png`, `horizontal-beam.png` |
| Mesh and tolerance | evidence file, `candidates`, `checks.png` |

- Studio preset: **Throat lobes · 90×60, 1.4 in exit** (`crates/horn-geometry/src/waveguide/designs/throat_lobes_90x60.json`).
- Method details and the first search: [wall-sculpting.md](wall-sculpting.md). Code: `scripts/search/sculpt_study.py`.
- Figures: `scripts/search/throat_lobes_figures.py` redraws all but the studio screenshot from the JSON files.
- Search record: `scripts/search/throat_lobes_evidence.py`. The raw balloons of rejected designs are not in the repository.
- Cost: about $11.50 of Modal GPU time for this and the fold study together.
