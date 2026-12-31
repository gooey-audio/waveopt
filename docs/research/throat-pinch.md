# Throat pinch: do folds near the throat improve a waveguide?

**Result (2026-12-28): not in this model.** Over about 7,600 scored designs on three horns, folding the wall just past
the throat never beat a plain OS-SE wall by more than the noise of the score. Folds up to about 15–25 % of the local
radius cost little; deeper ones cost a lot. The control is in the studio as a shape choice, not as an upgrade.

Simulation only. Nothing here has been printed or measured.

## Where the idea comes from

- [Audiohorn X-Shape](https://audiohorn.net/x-shape-horn/): a round exit whose four side walls fold inward just past the
  throat and relax to a rectangular mouth. The page claims constant directivity in both axes, diagonals included. It
  shows plots as images, with no baseline horn and no numbers.
- JW Sound Solana (DIY guide): a square 90° horn from a genetic search (350 candidates, later over 4,400). It also has
  four midrange ports in the walls, which this study does not model. Its folds may serve those ports.

Neither source compares a folded horn with an equally optimised smooth one. That comparison is what this study adds.

## Method

`scripts/search/pinch_study.py`. Every horn is optimised as a **smooth** arm (8 knobs) and a **pinch** arm (the same 8
plus 7 for the folds), with the same CMA-ES optimiser, bounds, seeds and number of solves.

| Horn | Mouth | Exit | Target | Depth |
|---|---|---|---|---|
| `rect` | 310 × 180 mm | 1 in | 90 × 60° | 110–200 mm |
| `square` | 300 × 300 mm | 1 in | 90 × 90° | 90–200 mm |
| `square2in` | 300 × 300 mm | 2 in | 90 × 90° | 90–200 mm |

The score J (lower is better) looks at five half-planes, diagonals included, over 1–16 kHz:
`10 × coverage error (octaves) + 2 × pattern change with frequency (dB) + 1.5 × off-axis lobing (dB) + 10 × throat
resistance ripple`. Below the frequency where the mouth can hold the pattern, the target is what the mouth can do.

Differences in J under about 0.15 are noise: that is what a change of mesh does to one design.

1. **Cold start:** 3 seeds, 400 solves per run, 19 frequencies.
2. **Warm start:** both arms start at the best smooth horn, the pinch arm with its folds at zero. 2 seeds, 220 solves.
3. **Validation:** finalists on a finer mesh at 24 frequencies the search did not use, and with the folds switched off.
4. **2 in exit:** 2 seeds, 240 solves per run; the spend cap stopped it at 940 of 960 designs. Not validated on
   the finer mesh.

Solves ran on Modal A10 GPUs through `tools/wgsearch` (about $0.001 each). The GPU reproduced 48 local CPU solves to
0.0002 in J.

## Results

Best of each arm on the finer mesh, at unseen frequencies:

| Horn | Smooth | Pinch | Difference |
|---|---|---|---|
| `rect` | **2.46** | 2.58 | +0.12 |
| `square` | **2.22** | 2.28 | +0.06 |
| `square2in` (search mesh) | 10.11 | 10.10 | −0.01 |

Extra J over the best smooth horn, by the deepest side or top fold (search mesh):

| Fold depth | `rect` | `square` | `square2in` |
|---|---|---|---|
| under 5 %, or bulging out | +0.11 | +0.01 | +0.03 |
| 5–15 % | +0.12 | +0.12 | +0.12 |
| 15–25 % | +0.19 | +0.13 | −0.01 |
| 25–35 % | +0.68 | +0.60 | +0.28 |
| over 35 % | +1.13 | +1.57 | +1.18 |

- The optimiser mostly removed the folds: 1–3 % in the best pinched horn on both 1 in builds.
- Started from the best smooth horn, adding fold knobs did no better than more search on the smooth wall.
- No term favours folds. The best diagonal error in the square horn is 0.056 octave smooth and 0.060 pinched. In the
  rectangular horn a pinched design has the best single diagonal (0.069 against 0.083), without a better J.
- Two cold-started square runs kept real folds (`pinch-1`, `pinch-3`: 9–17 %, an eight-point star) and tied with smooth.
  Removing their folds makes those designs worse (2.31 → 2.54, 2.38 → 3.19): the folds work with that wall, but another
  smooth wall is as good. `pinch-1` is the **Folded star** preset. Its preset has a wider flange and baffle for
  printing, which moves J from 2.31 to 2.48.
- With a 2 in exit nothing holds 90° at the top (J ≈ 10), folded or not.

Finalist designs and scores: `throat-pinch-results.json`.

## Limits

- The throat is a flat piston. A real driver's wavefront above about 10 kHz is not.
- Deep folds got fewer solves than shallow ones because the search moved away from them (79–168 designs over 35 % on the
  1 in horns, 19 on the 2 in).
- One fold family: up to eight folds, mirrored both ways, depth and width smooth along the horn. A slot-like throat, midrange
  ports in the folds, or a much larger horn could behave differently.
- J is this study's score. It is not the studio score, which only looks at H and V.

## Reproduce

```bash
export PINCH_BUDGET_USD=10   # all GPU stages together
S=scripts/search/pinch_study.py
python/.venv/bin/python $S gpu --arms smooth pinch --seeds 1 2 3 --evals 400
python/.venv/bin/python $S gpu --warm --arms smooth pinch --seeds 1 2 --evals 220
python/.venv/bin/python $S gpu --builds square2in --arms smooth pinch --seeds 1 2 --evals 240
python/.venv/bin/python $S validate --gpu
```

Use Bun 1.5.0. Under 1.2.23 and 1.3.3, Modal streams longer than about 57 kB stall, which hangs both the image build and
these requests while the sandboxes are billed.
