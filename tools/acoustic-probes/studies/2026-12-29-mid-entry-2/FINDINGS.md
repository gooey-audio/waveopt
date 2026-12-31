# Findings: mid-entry, second pass

2026-12-29. 85 solves and 52 core-minutes (rows under `runs/probes/mid/horns/` and `round2/`), plus about
45 core-minutes of network search. Results: `runs/probes/mid/` (`cd/`, `horns/`, `search2/`, `round2/`,
`mockup/`). Evidence levels are defined in [`../README.md`](../README.md).

Horn: wgs3 `fs-EL-La039` (oval mouth 346.5 × 200.5 mm, 100.6 mm deep, 18 mm rear plate) with a B&C DE250-8.

## The lead design

`design.json`: two LaVoce FSN041.00 on the side walls, one port each 40 mm from the throat, 1.84 cm² (13.6 mm
square), 14 mm ducts, 3 mm chambers, 18 mm bore, crossover 1.2 kHz. It replaces the first pass's design
(ports at 48 mm, 900 Hz, B&C 4NDF34).

## Claims

### The compression driver

| Claim | Evidence |
|---|---|
| The path behind the throat plane is about 60 mm with the bore, not the 26 mm the first pass assumed. | Network model on a hobbyist fit: the DE250's lumped parameters come from a forum AkAbak script fitted to B&C's impedance curve and from a teardown. B&C does not publish them. |
| A rigid tube that long would null the midrange by 20 dB at about 1.08 kHz. The diaphragm, damped by its motor with the amplifier connected, turns that into a dip of about 3 dB near 1.05 kHz. | Network model, hobbyist fit |
| Across 48 plausible parameter sets the dip is 2.3 to 4.4 dB deep and sits between 0.98 and 1.17 kHz. | Network model over the ensemble (`cd/ensemble.json`, `cd/designs.json`) |
| With the amplifier disconnected the dip is 10 dB at 830 Hz. With 0, 2 or 8 Ω in series nothing moves (sum within 1.30 to 1.31 dB); open circuit gives 1.49 dB and 94.0 dB sensitivity. So the compression driver's amplifier must stay connected, and a passive network on it is acceptable. | Network model; the series-resistance figures are on the lead's real-geometry rows |
| Reflection magnitude at the throat is about 0.75, 0.66 and 0.65 at 0.9, 1.2 and 1.6 kHz, and the equivalent closed length 61, 58 and 54 mm. | Network model, hobbyist fit |

### Where the ports go

| Claim | Evidence |
|---|---|
| The crossover ceiling is set by the off-axis loss of the sum and follows the ports' distance from the throat: 900 Hz at 58 to 62 mm, 1.0 to 1.1 kHz at 48 mm, 1.1 kHz at 44 mm, 1.2 kHz at 40 mm, 1.4 kHz or more at 35 mm. | Network model: 24,864 designs on 118 solved layouts across eight horns, each under three compression-driver models (`search2/stage2-*of2.json`). Confirmed on real geometry at 48, 44 and 40 mm. |
| Shortening the bore from 18 to 6 mm does not raise the ceiling. | Network model |
| Closer ports and more port area deepen the notch the idle midrange chambers put in the compression driver near 1.6 kHz. | Real-geometry solve |
| 40 mm is the closest place where a 4 in driver still fits. At 35 mm the real-geometry fit check fails by 0.3 mm. | Real-geometry mesher's fit check; 3D model |
| Ports on the top and bottom walls allow the same crossover with almost no off-axis loss, but 4 in drivers there stand 62 to 67 mm beyond the faceplate. | Network model; 3D model |

### The finalists on real geometry

Medians over 24 compression-driver draws, 18 mm bore (`search2/confirm.json`). Sum and notch are taken from
500 Hz to 3 kHz. "Pass" is the share of draws with sum within 1.5 dB and off-axis loss within 1.0 dB.

| Ports, crossover | Driver | Sum within | Notch | Off-axis loss | Pass | Change above 3 kHz | Level at 17 m/s |
|---|---|---|---|---|---|---|---|
| 48 mm, 1.0 kHz | FSN041.00 | 1.05 dB | −1.21 dB | 0.32 dB | 100 % | 0.91 dB | 110.5 dB |
| 48 mm, 1.0 kHz | 4FE44 | 0.57 dB | −0.66 dB | 0.33 dB | 100 % | | |
| 44 mm, 1.1 kHz | FSN041.00 | 1.23 dB | −1.53 dB | 0.58 dB | 100 % | 0.81 dB | 110.2 dB |
| 44 mm, 1.1 kHz | 4FE44 | 0.68 dB | −0.83 dB | 0.50 dB | 100 % | | |
| **40 mm, 1.2 kHz** | **FSN041.00** | 1.29 dB | −1.74 dB at 1.59 kHz | 0.49 dB | 100 % | 0.67 dB | 109.7 dB |
| 40 mm, 1.2 kHz | 4FE44 | 0.75 dB | −0.98 dB | 0.51 dB | 100 % | | |
| 40 mm, 1.2 kHz | 4NDF34 | 1.10 dB | −1.59 dB | 0.47 dB | 100 % | | |

One step higher in crossover each layout fails: 48 mm at 1.1 kHz passes 50 % of draws (loss 1.00 dB), 44 mm at
1.2 kHz passes 83 % (FSN041.00) and 71 % (4FE44), 40 mm at 1.3 kHz passes 17 % (loss 1.08 dB).

The lead gives 100.0 dB at 2.83 V after equalisation with the FSN041.00 and 103.4 dB with the 4FE44; the
equaliser range across the midrange band is 7.9 dB.

Variations on the 40 mm layout at 1.2 kHz with the FSN041.00, all real-geometry solves:

| Variation | Sum within | Notch | Change above 3 kHz, third-octave | Deepest single point above 3 kHz | Level at 17 m/s |
|---|---|---|---|---|---|
| 14 mm ducts, 3 mm chambers (lead) | 1.29 dB | −1.74 dB at 1.59 kHz | 0.67 dB | −0.92 dB | 109.7 dB |
| 14 mm ducts, 2 mm chambers | 1.04 dB | −1.22 dB at 1.89 kHz | 0.76 dB | −1.17 dB | 109.3 dB |
| 8 mm ducts | 1.68 dB | −2.16 dB | | | |
| 18 mm ducts | 1.05 dB | −1.45 dB | 1.02 dB | −2.13 dB | |
| 18 mm ducts, 2 mm chambers | 0.98 dB | −1.17 dB | 1.32 dB | −2.27 dB | |
| Two ports per driver, 6.1 cm² in all | 4.83 dB | −6.09 dB at 1.83 kHz | | | 114.5 dB |

### How far the network model can be trusted

| Claim | Evidence |
|---|---|
| Off-axis loss: the network gives 0.26, 0.83 and 1.94 dB at 1.0, 1.1 and 1.2 kHz where the real geometry over the ensemble gives 0.32, 1.00 and 2.05 dB (first pass's layout, FSN041.00, 18 mm bore). Agreement within 0.2 dB, which is why the network can rank port positions. | Network model against real-geometry solve |
| The notch: the network predicted −1.5 dB for two ports per driver where the real geometry gave −6.1 dB, and −0.97 dB for the lead where it gave −1.74 dB. A new layout needs a real-geometry solve. | Network model against real-geometry solve |
| The first pass's designs under the ensemble: its recommended design holds to 1.0 to 1.1 kHz; its compact design (3FE22, top and bottom) fails with 1.8 to 2.1 dB of sum error and is dropped. | Real-geometry solve over the ensemble (`cd/designs.json`) |
| Refining the lead's cavity mesh from 1,843 to 2,415 unknowns moves the midrange way by at most 0.15 dB to 1.3 kHz and 0.54 dB at 1.6 kHz, and the change in the compression driver by at most 0.18 dB to 3 kHz. | Real-geometry solve (`round2/conv.jsonl`) |
| On a fine sweep from 3.5 to 4.7 kHz the lead shows a 1.43 dB dip at 4.21 kHz, about 0.2 kHz wide. The mesh has no losses, so a built cavity rings less. | Real-geometry solve (`round2/ring.jsonl`) |
| With motor strength and moving mass ±8 %, suspension ±20 %, chamber depth ±0.5 mm and duct ±1 mm, the sum error spans 0.60 to 0.84 dB (10th to 90th percentile), the notch −1.16 to −0.76 dB, the off-axis loss 0.38 to 0.46 dB and the sensitivity ±0.7 dB. | Network model, 150 samples |
| A mesh in each port with a quarter of the air's own resistance (about 104 Pa·s/m) cuts the notch from −0.97 to −0.56 dB for 2 dB of sensitivity. | Network model |

### The horn

| Claim | Evidence |
|---|---|
| The shape near the throat hardly matters: throat angle (8°, 16°) and throat rounding (k 0.4, 1.5) move a wall source's loading by 0.3 dB at most at 400 Hz, 700 Hz and 1 kHz. | Idealised solve: seven variants, the same ports (`horns/summary.json`) |
| Size is the lever. A horn 50 % larger adds 6.0, 1.8 and 1.0 dB at 400 Hz, 700 Hz and 1 kHz; 25 % larger adds 2.9, 1.7 and 0.4 dB; 30 % deeper with the same mouth adds 1.1, 3.2 and 3.1 dB. | Idealised solve |
| The larger horns are not drop-in replacements: their beamwidth from 1.5 to 12 kHz differs from the published horn's by 5° to 9° rms (25 % and 50 % larger) and by 19° / 16° (30 % deeper, 82° × 61° at 4 kHz against 101° × 68°). | Idealised solve, unported, to 12 kHz |

### The fit in 3D

Clearances from `mockup/clearance-<name>.json`. Drivers are bodies of revolution from the data-sheet frame and
depth, though the LaVoce frame is square; bolt holes are not modelled.

| Claim | Evidence |
|---|---|
| Every layout needs a pocket in the horn's rear plate, because the pad plane runs through the plate's corner: 21.5 mm deep above the pad plane at both 48 mm and 40 mm. The first pass's one-plane check missed it. | 3D model |
| A straight can as rear cup hits the compression driver in every layout, by 5 to 6.6 mm. | 3D model |
| Lead (40 mm): driver to compression driver 5.9 mm; the shaped cup still overlaps it by 1.9 mm, so its collar needs a flat; cup to horn 2.0 mm; 6.9 mm of wall left under the pad; pad at 48° to the axis; hidden behind the faceplate; 365 × 114 mm across, 92 mm behind the throat plane. | 3D model |
| 48 mm and 44 mm fit without a flat: cup to compression driver 6.3 mm and 1.7 mm. With the B&C 4NDF34 at 48 mm the cup overlaps by 1.7 mm. | 3D model |
| The compact top-and-bottom design's cups stand 28.8 mm beyond the faceplate. | 3D model |

### Level

| Claim | Evidence |
|---|---|
| The 17 m/s limit the first pass used is a listening rule for bass-reflex vents (Small 1973). For a port this small in the midrange, distortion grows before compression does. | Literature (`research/port-limits.md`); several originals were not read, and the forum material is from search summaries |
| The port's third harmonic reaches 1 % at 92, 105, 116 and 107 dB for tones of 500, 630, 800 and 1000 Hz, and 3 % at 102, 115, 126 and 117 dB. The weak spot is 500 to 560 Hz, because the third harmonic lands on the chamber and port resonance near 1.6 kHz. | First-order estimate: quasi-steady loss of a sharp-edged orifice (K 0.85), third harmonic one fifth of the nonlinear pressure drop. No source measured a port this small at these frequencies. |
| 17 m/s is reached at 106, 112, 115 and 113 dB at those tones, and compression there is 0.3 dB or less. | First-order estimate |

## Open questions

- **The compression driver's parameters are not measurements.** The damping that turns a 20 dB null into a
  3 dB dip, and so the 1.2 kHz crossover, rests on them. Measuring the DE250's reflection at its throat, or its
  impedance on a plane-wave tube, would settle it.
- **Port distortion is an estimate from orifice theory.** A measurement of one port at level would replace it.
- **The chamber is a flat 3 mm gap under a flat cone.** A real cone needs a shaped filler to keep that volume.
- **Losses are in no solve,** so cavities ring harder than built ones.
- **The mockup's viewer** (drag, zoom, the view toggles) was checked on still screenshots only.

## Open decisions for the owner

- 3 mm chambers (the lead) or 2 mm: the notch falls from 1.7 to 1.2 dB, for 1 dB less sensitivity and 2 mm
  instead of 3 mm between cone and pad.
- LaVoce FSN041.00 or FaitalPRO 4FE44: the 4FE44 gives a 1.0 dB notch and 3 dB more sensitivity.
- Midrange high-pass at 500 or 600 Hz: 600 Hz clears the band where the ports distort most.
- The 40 mm layout at 1.2 kHz, or the 48 mm layout at 1.0 kHz, which fits without a flat on the cups.

## Check first next time

- Measure the DE250 (throat reflection or plane-wave-tube impedance) and rerun `python3 -m probes.cdterm
  designs` and `search.py confirm` with the measured parameters. If the dip is much deeper than 3 dB the
  crossover falls back toward 1.0 kHz.
- Solve any new port layout on real geometry before quoting its notch; the network model is not enough.
