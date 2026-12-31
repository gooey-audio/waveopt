# Findings: mid-entry, first pass

2026-12-28. 181 solves, 61 core-minutes. Results: `runs/probes/mid/` (`design/`, `hf/`, `final/`). Evidence
levels are defined in [`../README.md`](../README.md).

Horn: wgs3 `fs-EL-La039` with a B&C DE250-8. Every solve is linear and lossless.

**Superseded in part.** [`2026-12-29-mid-entry-2`](../2026-12-29-mid-entry-2/FINDINGS.md) modelled the
compression driver and the 3D fit. The rows marked *superseded* below no longer stand.

## Claims

| Claim | Evidence |
|---|---|
| **Recommended design.** Two B&C 4NDF34 on the side walls, one 16 mm port each 48 mm from the throat, 14 mm duct, 3 mm gap under the cone, crossed to the DE250 at 900 Hz: sum within 0.6 to 0.8 dB, 103 dB sensitivity, 111 dB maximum, midrange band 500 to 900 Hz. | Real-geometry solve with a closed tube behind the throat. *Superseded:* the crossover, the port distance and the driver changed in the second pass. |
| **Compact alternative.** Two FaitalPRO 3FE22 on the top and bottom walls, 13 mm ports at 58 mm: within 0.8 to 1.5 dB, 98 dB, 107 dB. | Real-geometry solve. *Superseded:* dropped in the second pass. |
| **A port and its chamber are a resonator on the side of the horn.** The first probe's ports (2 × 7.3 cm² beside the throat) take 34 dB out of the compression driver's response at 2.35 kHz. Small ports far from the throat cost under 1 dB. | Real-geometry solve |
| That resonance is also the midrange's upper corner, 1.5 to 1.8 kHz in every good design, so it cannot be tuned out of the way. | Network model |
| **The bore behind the throat sets how high the midrange can go.** With the printed 18 mm bore the midrange's reflection null sits at 1.7 to 2.2 kHz for every port position, so a crossover above about 1.0 kHz needs the bore shortened. | Network model with a 26 mm closed tube (18 mm of bore plus 8 mm guessed for the driver). *Superseded:* the path is about 60 mm, the diaphragm damps the null, and a shorter bore does not raise the ceiling. |
| **Above 4 kHz** real ports cost the compression driver about 41 × (total area, cm²)^0.83 ÷ (distance from the throat, mm)^1.29 dB, good to a factor of 1.5. | Real-geometry solve: 46 paired cases with the cone at rest |
| A shallow recess costs more than a ducted port with a chamber behind it, and a duct of 8 to 10 mm does better than a shorter or a longer one. | Real-geometry solve |
| The network model reads 0.3 to 0.5 dB where the lossless real-geometry solve reads 0.6 to 0.8 dB. Its chamber-side end correction was calibrated against real rows at a scale of 0.30. | Network model against real-geometry solve |
| The level limits rest on 17 m/s peak in the ports. | Literature: the bass-reflex rule, not a measurement on a port this small. Examined in the second pass. |
| The thick-walled stand-in for the outside of the horn moves the unported response by at most 0.5 dB. | Idealised solve |
| Published practice (port size, distance from the throat, front chamber) agrees in outline. | Literature, collected by a research subagent and not re-read. The notes are `runs/probes/mid/research/notes.md`. |

## Open questions

- **The compression driver was not modelled.** It appears only as a closed length of bore. *Taken up in the
  second pass.*
- **Losses.** Air in a 3 mm gap and a 16 mm port loses energy, so the lossless solves overstate every narrow
  resonance.
- **The cone's real shape.** The chamber is a flat 3 mm gap; a real cone needs a filler that follows it.
- **The damping mesh** the two higher-crossover alternatives need is in no solve.
- **Fit was checked in one plane only.** *Taken up in the second pass.*

## Check first next time

- Read the second pass before reusing any number here.
- The search's driver scripts are untracked (see [README.md](README.md)). Rebuilding the candidates from
  scratch needs them rewritten against the library.
