# Findings: driver swap

2026-12-29. No new solves. Results: `runs/probes/mid/final/swap.json`. Evidence levels are defined in
[`../README.md`](../README.md).

The design is the first pass's: side walls, ports 48 mm from the throat, crossover 900 Hz, with a closed tube
behind the throat. [`2026-12-29-mid-entry-2`](../2026-12-29-mid-entry-2/FINDINGS.md) re-evaluated the leading
drivers with a modelled compression driver and moved the ports and the crossover.

## Claims

| Claim | Evidence |
|---|---|
| The 110.6 dB level limit is the ports', so it is the same for every driver. | Network model, 17 m/s rule |
| What the driver changes is how well it damps the port resonance: a light cone and a strong motor win. | Real-geometry solve for 4 in drivers; network model for other sizes |
| FaitalPRO 4FE44, LaVoce FSN041.00 and WSN041.00 and FaitalPRO 4FE42 stay within 0.2 dB of the B&C 4NDF34 on the summed response. The B&C 4NDS34 (heavier cone) and the weak-motor 4FE32 and 4FE35 do not. | Real-geometry solve of the first pass's design |
| The lumped table reads kinder than the real geometry: by 0.3 dB for well-damped drivers and by several dB for weakly damped ones. | Network model against real-geometry solve |
| The pick was the LaVoce FSN041.00, with the FaitalPRO 4FE44 as the better driver when it can be bought. | Dealer stock on 2026-12-29, which will have changed |

## Driver data

- Eleven drivers were added to the tool's driver file for this study. All of them are now in the speakers driver library, which replaced that file (`probes/drivers.py`).
- The 4FE44, FSN041.00, WSN041.00 and 4FE42 were re-read against the makers' sheets. The rest carry a
  consistency check in their `check_note`.
- The 4FE42 sheet prints Bl 6 N/A beside Qes 0.50, which disagree by 17 %.

## Open questions

- Frame sizes are data-sheet figures and the LaVoce frame is square. Fit was not checked here; the second pass
  did it in 3D.
- The real table is right only for cones within 15 % of the meshed 56 cm². A smaller or larger driver needs
  its own real-geometry solve.

## Check first next time

- Stock and price before recommending a driver.
- A driver's data-sheet values against each other (Bl, Qes, Mms, Re) before trusting its row.
