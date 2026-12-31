# Wall sculpting: which deformations help a waveguide?

**Result (2026-12-28): lobes in the first third of the horn do, when the exit is large enough to beam by itself.** On a
310 × 180 mm, 90 × 60° horn with a 1.4 in exit they raise the mean horizontal beamwidth at 15–17.7 kHz from 47° to 69° with a
flat driver, and the search score improves with three different driver wavefronts. The winner is the **Throat lobes** preset.

The write-up with figures is [throat-lobes.md](throat-lobes.md). Simulation only. Nothing here has been printed or measured.

This follows [throat-pinch.md](throat-pinch.md), where one hand-drawn fold family did not help.

## Method

`scripts/search/sculpt_study.py`. The wall gets a list of small smooth bumps (`sculpt` in the design JSON): rings and 2,
4, 6 and 8-fold lobes at seven depths. Every bump is solved once at small height. That gives a linear model of the whole
balloon, the best combination is found on it for free, checked with real solves, and the model is refreshed. The control
arm tunes only the ordinary profile knobs and the mouth's corner radius with the same optimiser.

The score J is the one of the pinch study (five planes, lower is better, differences under about 0.15 are noise).

## First search: flat driver

Fine mesh, 1–15 kHz, frequencies the search did not use:

| Horn | Smooth | With bumps |
|---|---|---|
| 310 × 180 mm, 1 in | 2.46 | 2.27 |
| 300 × 300 mm, 1 in | 2.24 | 1.85 |
| 310 × 180 mm, 1.4 in | 4.26 | 3.52 |
| 300 × 300 mm, 2 in | 9.50 | 8.19 |

- Rings alone earned almost nothing (at most 0.09 on the search mesh). Lobes did the work.
- Rough random starts stayed bad (13.9–15.0 on the large exits): lumpy walls do not help in general.
- **These walls were tuned to a flat piston.** With a driver weaker at its edge they were worse than smooth (1.4 in: 4.15
  to 4.44; 2 in: 8.15 to 8.66). Use the design below instead.

## Second search: the top octave, three drivers

A 35.6 mm exit has its first round cross mode at about 11.7 kHz, and a flat piston of that size beams to about 53° at
15 kHz. The smooth wall cannot change that. The second search on the 1.4 in horn added 24 narrow bumps close to the exit
(up to 10 lobes), put 12 of 20 frequencies in 8–18 kHz, and scored three wavefronts at once: flat, diverging at 10°, and
half velocity at the edge.

37 frequencies the search did not use, 30 of them in 8.1–17.7 kHz, about 7,100–8,000 triangles per quarter model:

| Driver | J smooth | J lobes | Mean H beamwidth 15–17.7 kHz, smooth | lobes |
|---|---|---|---|---|
| Flat | 7.64 | **5.16** | 47° | 69° |
| Diverging | 8.16 | **5.88** | 49° | 81° |
| Weak at the edge | 5.52 | **5.00** | 59° | 83° |

- The top edge is not held: at 17.7 kHz the lobed beam is back to 57–58° with every driver.
- **Mesh:** at about 4,300 triangles the same scores are 5.18, 5.84 and 4.89, so the gain is not a mesh effect.
- **Tolerance:** with all bumps 10 % shallower it still wins with every driver. 10 % deeper, it still wins with the flat
  and diverging drivers and is slightly worse than smooth with the edge-weak one (5.75).
- **Side effects:** throat loading is unchanged. On-axis roughness above 8 kHz is 0.5–0.8 dB for both. Mean lobing goes
  from 0.14–0.21 to 0.23–0.54 dB.
- **Not solved:** the horizontal beam overshoots to an average of 104–108° at 8–12 kHz (smooth: 80–85°), and the vertical and
  diagonal beams gain much less at the top.
- The preset has a wider flange and baffle for mounting. That costs part of the gain: J over 1–15 kHz with a flat driver
  is 4.01, against 3.66 in the study's baffle and 4.41 for the smooth horn.

Designs and scores: `wall-sculpting-results.json`. Search histories, ablations and rejected designs:
`throat-lobes-evidence.json`.

## Limits

- The three wavefronts are smooth and round. Real diaphragm breakup and phase-plug patterns are not modelled, and above
  11.7 kHz they decide which cross modes enter the horn.
- The search on the other horns was not repeated for several drivers, so only the 1.4 in result is robust.
- The search was local and stopped with the budget. A better pattern may exist.
