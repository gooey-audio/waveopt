# DE250 waveguide bench measurements, 4 December 2026

The printed Ellipse Cross Ribs horn measured wider than Waveopt predicted at large horizontal angles. At 8 kHz and 75°, it measured 3.7 dB below its own centre and the model predicted 13.9 dB below centre. The ES-800 control also measured wider than its model. At that angle and frequency the simulation predicted a 4.5 dB coverage advantage for the print over the ES-800, compared with the observed 3.6 dB advantage.

## REW sessions

All four files contain the original impulses. Trace numbers below start at one and follow recording time. Angle assignments come from the operator's sequence because the individual trace names are generic.

| Session | Horizontal angles and use |
| --- | --- |
| [First sweep](L+R%20waveguide%20testing%20Dec%204.mdat) | Initial on-axis setup check. |
| [First rotation direction](L+R%20waveguide%20testing%20Dec%204%202.mdat) | Of seven traces, use 4–7 as centre, approximate 30°, 30°, 60°. Omit the approximate angle from numerical comparisons. |
| [Opposite direction](002%20Horn%20Off%20Axis%20Test.mdat) | Centre, 30°, 60°, 75°. Primary comparison for the printed horn. |
| [ES-800 control](ES-800%20Off%20Axis%20Test.mdat) | Assumed the same chronological order as the preceding session, centre, 30°, 60°, 75°. |

The saved REW settings were 48 kHz, a single 256k sweep, −12 dBFS, L+R output, and a 500 Hz–20 kHz saved response. The operator reported similar gain and placement across horns. The files record output routing but cannot establish which physical outputs were audible. The site had a shed and a wall. The normalized comparisons use a 1.79 ms Tukey window on either side of the direct peak and 1/6-octave band levels, subtracting each session's centre at each frequency. The initial pilot plot used 1.5 ms windows.

## BEM comparison

The model used Waveopt's native Rust BEM on the exported **DE250 final · Ellipse Cross Ribs · halves · through-bolt slightly larger · ply tongue collar** STL. Its free-standing body measured 249.6 × 199.1 × 92.0 mm. The long axis was assumed horizontal. The model used a rigid body, uniform velocity at a 25.4 mm throat, a 120 × 62 mm cylindrical driver body, and a 2 m arc centred at the mouth. It omitted the stand and surrounding surfaces. The full-tier mesh had 3,598 triangles after symmetry reduction. The ES-800 simulation used the mirrored lower lip from the original ES-800 CAD with the same source and mount assumptions.

| 8 kHz level relative to centre (dB) | 30° | 60° | 75° |
| --- | ---: | ---: | ---: |
| Waveopt print, measured | −0.3 | −1.3 | −3.7 |
| Waveopt print, BEM | −0.8 | −8.2 | −13.9 |
| ES-800, measured | −0.4 | −4.0 | −7.3 |
| ES-800, BEM | −5.3 | −14.0 | −18.4 |

Across the simulated points from 2 to 10 kHz, the print's RMS differences from the second-side measurements were 1.0, 5.8 and 8.3 dB at 30°, 60° and 75°. At 8 kHz the first-side 60° trace was also wide at −2.0 dB. In the separate two-horn sensitivity study, the RMS errors in the predicted *difference between horns* at five frequencies from 2 to 8 kHz were 2.6, 1.8 and 1.0 dB respectively.

[Print BEM overlay](ellipse-cross-ribs-bem-check.png) · [19-frequency data](ellipse-cross-ribs-bem-check.csv) · [Control comparison](es800-vs-waveopt.png) · [Pilot](de250-pilot-directivity.png) · [Opposite-side repeat](de250-opposite-side.png)

## Sensitivity and next check

- Reducing the mesh target from 3.5 to 2.8 mm changed the print's three 8 kHz predictions by less than 0.05 dB. At the sampled points through 8 kHz, driving the inner disk alone, the outer ring alone, or delaying one zone by a 6 mm path equivalent changed normalized levels by less than 0.11 dB.
- A 1 m observation radius changed predictions by at most 0.86 dB through 8 kHz. A pivot 155 mm behind the mouth made the 75° prediction about 2 dB quieter at 8 kHz. Using the vertical plane also made it quieter.
- A strong secondary arrival peaks near 2 ms. Shortening the IR windows to 1 ms changed the measured 8 kHz, 75° result by about 0.1 dB on each horn. Shorter-delay paths remain possible.
- Scaling the recorded angles to 65% reduced print RMS error across all three angles and five frequencies through 8 kHz from 5.9 to 0.7 dB. The ES-800 favored a different factor in the same sweep. These are diagnostic fits. The physical angles need independent verification before applying a correction to candidate predictions.

Use the ES-800 for a fixed-horn control. At mouth-centre height, place the mic 1.000 m forward and 1.732 m sideways to set 60° at 2 m. Compare with a fresh on-axis sweep at 2 m. The current result at 8 kHz is −4 dB, BEM gives −14 dB, and Crowe's published map suggests roughly −11 dB near 60° with a different driver. If the original bench result repeats, record the mount and boundary geometry for a time-windowed simulation. A third measured horn would test whether ES-800-relative predictions transfer to new designs. [Crowe's measurement](https://josephcrowe.com/blogs/news/es-800-biradial-wood-horn)

[Sensitivity plot](horn-model-sensitivity.png) · [Seven-frequency sensitivity data](horn-model-sensitivity.csv)
