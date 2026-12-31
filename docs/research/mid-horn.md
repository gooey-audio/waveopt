# A dedicated midrange horn: drivers, and three shape ideas on a real cone

2026-12-29, comparison revised 2026-12-31. Follows ideas 1–3 of [shape-probes.md](shape-probes.md) (fold, slow walls, chamber) for a mid horn that hands over
to a separate high-frequency horn, as in a Klipsch Heresy. **Simulation only.** Nothing here has been built or measured.

**Outcome:** a B&C 8NSM64 behind a small chamber, in a 160 mm deep horn with grooved walls, for 300 Hz to about 1.2 kHz.
Put it in a front about 560 mm wide. Grooves are the one shape idea that beat every equally tuned horn without them, in all four runs.

## Drivers

Makers' published figures, read on 2026-12-29.

| Driver | Type | Exit or cone area | Maker's range | Sensitivity | Fit |
|---|---|---|---|---|---|
| [B&C 8NSM64](https://www.bcspeakers.com/en/products/lf-driver/8/8/8nsm64) | 8 in cone, sealed back | 220 cm² | 245 Hz–2 kHz | 100 dB | **First choice, 300 Hz–1.2 kHz** |
| [B&C 6NSM51](https://www.bcspeakers.com/en/products/lf-driver/6.5/8/6NSM51) | 6.5 in cone, sealed back | 143 cm² | 300 Hz–6 kHz | 100 dB | 400 Hz–2.2 kHz, if the tweeter needs a higher crossover |
| [B&C 6MDN44](https://www.bcspeakers.com/en/products/lf-driver/6.5/8/6MDN44) | 6.5 in cone, open back | 132 cm² | 150 Hz–6 kHz | 96.5 dB | Needs its own rear chamber |
| [BMS 4591](https://bmsspeakers.com/product/2-middle-range-compression-driver-4591/) | Compression, 90 mm coil | 2 in exit | 200 Hz–9 kHz, crossover 300 Hz | 118 dB | Best compression driver here; needs a long horn |
| [B&C DCM420](https://bcspeakers.com/en/products/hf-driver/2-0/8/dcm420-8) | Compression, 100 mm coil | 2 in exit | 300 Hz–6 kHz | 112 dB | Same |
| [B&C DCM50](https://www.bcspeakers.com/en/products/hf-driver/2-0/8/dcm50) | Compression, 51 mm coil | 2 in exit | from 400 Hz | 108.5 dB | Too high for this use; marked archived |
| [Community M4](https://downloads.biamp.com/assets/docs/default-source/discontinued/biamp_data_sheet_community_m4_jun21.pdf) | Compression, 165 mm diaphragm | 4 in exit | 200 Hz–2 kHz | 114 dB | The large-diaphragm type; 18.6 kg, discontinued |

- **Stock at Parts Express on 2026-12-31:** [8NSM64-8](https://www.parts-express.com/B-C-8NSM64-8-8-Professional-Neodymium-Sealed-Back-Midrange-8-Ohm-294-5946) $367.38, 2 in stock. 6NSM51-8 $238.62, 2 in stock.
  DCM420-8 $467.64, 1 in stock. DCM50 out of stock. No BMS 4591 listed.
- **Large compression drivers do reach 300 Hz, but the horn must be long.** From a 2 in throat on a 330 mm long horn, 105 dB at
  1 m takes 2.6 cm³ of peak air movement at 300 Hz and 0.54 cm³ at 400 Hz. An 80 cm² diaphragm would move 0.33 mm and 0.07 mm.
  The 8 in cone in the grooved horn moves 0.08 mm at 300 Hz, in half the depth.
- The 8NSM64 has an unusually strong motor for its mass (22 T·m, 19 g). That is what horn loading needs.
- Its own response peaks at 2–2.6 kHz, where the cone breaks up. Cross well below that. The 6NSM51 is clean to about 4 kHz.
- A [Heresy IV](https://www.hifinews.com/content/klipsch-heresy-iv-loudspeaker) crosses its mid horn at 850 Hz and 4.5 kHz. This design takes over much lower and leaves the top to a bigger
  high-frequency horn. That horn's driver must be happy from 1.2 kHz, so a 1.4 in driver is the natural partner.

## Result

![Three mid horns, cross-sections and curves](../images/mid-horn/designs.png)

8NSM64, 560 mm round front, 2.83 V at 1 m. Harmonics are changes against the same driver in a flat front at equal level,
averaged over 300–1400 Hz, with reductions beyond 25 dB (2nd) and 35 dB (3rd) not counted.

| Horn | Depth | Level, 300–420 Hz | 2nd, average / worst | 3rd, average | Delay change, 650–1250 Hz | Beamwidth, 535 Hz–1.4 kHz |
|---|---|---|---|---|---|---|
| Open, no chamber | 160 mm | 105.0 dB | −7 / −1 dB | −13 dB | 239–301 mm | 111–77° |
| Chamber and plug | 160 mm | 105.2 dB | −17 / −3 dB | −28 dB | 274–463 mm | 111–84° |
| **Chamber and grooves** | 160 mm | **107.2 dB** | **−19 / −10 dB** | **−29 dB** | **433–460 mm** | 113–85° |
| Chamber and plug | 220 mm | 107.8 dB | −15 / −3 dB | −26 dB | 316–467 mm | 115–77° |
| Chamber, plug and grooves | 220 mm | 108.5 dB | −17 / −10 dB | −31 dB | 408–517 mm | 116–78° |
| Chamber, plug, folded | 108 mm | 105.7 dB | −16 / −8 dB | −26 dB | 425–545 mm | 116–73° |

Each row is one of two search runs with different random starts. This figure shows both, and adds horns with a chamber but no plug, tuned
equally hard ([pull request 95](https://github.com/gooey-audio/waveopt/pull/95)):

![Every round-two run, by horn type](../images/mid-horn/comparison.png)

1. **Chamber: use it.** With a choke and no plug it takes 4–7 dB more off the 2nd harmonic than the open horn. A plug adds about 3 dB more at 160 mm and nothing at
   220 mm.
2. **Grooves: the best idea here, for a reason we did not expect.** They are up to 36 mm deep, so they stop sound just above the band,
   where the harmonics are. Against re-tuned horns without grooves:

   | | 160 mm deep | 220 mm deep |
   |---|---|---|
   | 2nd harmonic, average | 4–8 dB better than chamber only, 1–4 dB better than with a plug | 1–3 dB better |
   | 2nd harmonic, worst point | 7–11 dB better | 6–9 dB better |
   | Level, 300–420 Hz | 1–2 dB more | 0.7–0.8 dB more |

   The 3-D solver takes about 3 dB off the worst-point advantage (see Trust). Filling the grooves of a finished horn costs 7 dB, but that overstates
   them, because the horn is then no longer tuned.
3. **Fold: only if depth is critical.** At 108 mm it matches a plain 160 mm horn at the bottom, but narrows to 73° at the top. With the
   6.5 in driver, whose band is wider, folding failed: the pattern collapsed to 40–70° at the top. A longer fold (182 mm) was worse than the short one.

### The recommended horn

Round, tuned around the driver: 8 mm chamber, 68 mm diameter choke, no plug, then a smooth flare to a 379 mm mouth with a 6 mm lip
radius. Grooves are 7.4 mm wide on a 12 mm pitch, as deep as 36 mm. Compression ratio is about 6:1. Exact numbers are in
[mid-horn-results.json](mid-horn-results.json) under `round2`, `groove`, 160, seed 2.

## Directivity

**The width of the front sets how low the pattern holds, more than the horn does.** The same search in three fronts:

| Front | Beamwidth at 535 Hz | 650 Hz | 950 Hz | 1.4 kHz |
|---|---|---|---|---|
| 300 mm | 180° | 139° | 108° | 71° |
| 420 mm | 141° | 120° | 97° | 82° |
| 560 mm | 111° | 102° | 86° | 84° |

![Beamwidth for three fronts, and build errors of the grooved horn](../images/mid-horn/front-and-build.png)

None of them controls the pattern below about 500 Hz. That needs a wider front or a cardioid box (idea 5).

## Phase and the crossover

- Around the crossover the grooved horn is about 450 mm late, or 1.3 ms, including the driver's own delay. The plain one is about
  290 mm late but drifts more: from 650 to 1250 Hz the two grooved 160 mm horns vary by 27 and 61 mm, and horns with a chamber but no grooves by
  170–198 mm. **Below 650 Hz the grooved horn is not steady either**, rising to about 740 mm near 350 Hz. A high-frequency horn is much earlier, so plan on digital delay. Setting it back is not practical.
- On and 30° off axis, delay followed within about 45 mm on the first-round version of the plain horn.
- **Stacked horns lobe vertically.** With mouths about 290 mm apart, the first dip at 1.2 kHz is near ±30°. Crossing lower or
  putting the high horn inside the mid mouth reduces that. It is the next thing to model.

## Trust

- **3-D check**, round-two finalists, 300 Hz–1.4 kHz, 0–60°: within 0.4 dB (grooved), 0.3 dB (plugged) and
  0.4 dB (folded). Up to 2.8 kHz, where the harmonics land, the plugged and folded horns stay within 2.2 dB. In the grooved horn's deepest
  stop band, 2–2.4 kHz, the 3-D solve lets 10–13 dB more through on axis. Allowing for that changes its 2nd-harmonic average by 0.6 dB and its worst point from −10 to −7 dB.
- **Driver model against B&C's curves:** the 8 in is within about 2.5 dB from 300 Hz to 1.4 kHz. The 6.5 in reads 3–5 dB high at
  300–500 Hz.
- **Two starts per horn** is few. The grooved runs agree closely (−19.0 and −18.8 dB); the others spread by up to 3.5 dB.
- **Cone depth is assumed** (34 mm, 32 mm dust-cap radius); B&C does not publish it. 8 mm either way moves the grooved horn's 2nd-harmonic
  average by 1 dB and its worst point to −7 dB. The plugged horn no longer fits with a shallower cone. Measure the real cone first.
- **Build errors**, grooved horn: 1.5 mm of chamber, 3 mm of choke or 10 % of motor strength each move the averages by under 1 dB.
  Grooves 2 mm too deep leave the band alone but raise the worst 2nd-harmonic point from −10 to −1 dB, so depth must hold to about 1 mm.
  Grooves 2 mm too shallow are harmless, so aim slightly shallow.
- **First-order harmonics only:** what the horn does to harmonics made by a stiff cone. The driver's own distortion is unknown,
  and air noise or turbulence in the choke and grooves is not modelled. The flat front has its own dip near 1.2 kHz, which shifts the
  comparison there.
- A first scoring round flattered the grooved horn (−24 dB average) by counting deep nulls. The figures above replace it.

## Next

Open decisions: is about 1.2 kHz the right crossover, which high-frequency driver, and can the cabinet be 560 mm wide?

1. Buy one 8NSM64. Measure cone depth, impedance and close-up response.
2. Print the 160 mm horn twice, grooved and smooth, to test the grooves, the least proven claim here. No prior-art search was done on grooves as a stop band.
3. Model the high-frequency horn in place, stacked and coaxial, and design the crossover for level, pattern and delay.
4. Try an elliptical or rectangular mouth. Everything here is round.
5. Search again with groove tolerance in the score, and score the harmonic range with the 3-D solver, since the two solvers disagree most there.
6. Extend pattern control below 500 Hz with the passive cardioid box of [shape-probes.md](shape-probes.md), probe 5.

## Reproduce

From `scripts/search/mid_horn`, with `../../../python/.venv/bin/python` and a release `horn-bem`. `drivers.py` holds the parameters and
`horns.py` the shapes. Run `study.py <8|6> <open|plug|groove|fold> <depth> <solves>`, `finals.py`, `refine.py` (same arguments), `verify.py`,
`timing.py`, `front_size.py`, then `phase_round.py <smooth|groove|wavy|fold|open> <depth> <solves> <seed>`,
`phase_checks.py <name> <seed> <depth>` and `report.py`. Runs land in `runs/mid-horn` (git-ignored). No GPU time was used.

In a fresh checkout, `evidence.py restore` writes the committed round-two designs back to `runs/mid-horn`, and `evidence.py draw` redraws the
comparison and build figures. `phase_checks.py` needs a horn with a chamber, so it does not take `open`.
