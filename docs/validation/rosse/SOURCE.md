# ABEC reference: R-OSSE sample waveguide

`abec_r130.csv` holds BEM results digitized from:

> Marcel Batík, *R-OSSE Acoustic Waveguide*, rev7, December 2022.
> https://at-horns.eu/release/R-OSSE%20Waveguide%20rev7.pdf

The PDF is not stored here. `scripts/dev/rosse_digitize.py` downloads it and
regenerates the CSV.

## The reference model (paper pp. 7–8)

The geometry is the analytic R-OSSE profile (p.4) with these parameters:

| Parameter | Value |
|---|---|
| R | 130 mm |
| r0 | 12.7 mm |
| a0 | 7.5° |
| a | 39° |
| k | 1.8 |
| r | 0.3 |
| b | 0.3 |
| m | 0.8 |
| q | 3.7 |

The result is 260 mm wide and 77.7 mm deep. ABEC (R&D Team) solved it with this setup:

- free field, free-standing, 5 mm wall
- source: a pulsating spherical cap spanning the throat opening angle a0
- 100 frequencies from 200 Hz to 20 kHz

The paper does not state the polar distance, the polar origin or the rear
closure of the wall.

## Series

Every series is ABEC output for the R = 130 mm design.

| `series` | Figure | Meaning |
|---|---|---|
| `spl_0deg`, `spl_30deg`, `spl_60deg` | Fig 14, dashed R = 130 | SPL normalized to 10°, dB |
| `isobar_-1dB` … `isobar_-20dB` | Fig 6 | Polar-map contour angle, deg. Read as normalized to 10° like Figs 5 and 14 (an assumption). |
| `di_onaxis`, `di_20deg` | Fig 7 | Directivity index, dB |
| `z_re`, `z_im` | Fig 8 | Throat impedance normalized to ρc·S |

## Digitization

The plots are embedded rasters (about 1100×650 px). They are extracted
losslessly with `pdfimages`, then processed in four steps:

1. Calibrate each plot from its frame and gridlines. The x axis is log scale, 200 Hz–20 kHz.
2. Split dark pixels into solid strokes and dash/dot fragments by connected-component size.
3. Follow each series by picking, per pixel column, the stroke of its line style nearest a rough hand-read anchor curve.
4. Resample at 1/12 octave.

Some points have no value:

- where a curve is hidden under another
- within 12 px of the frame (about 200–230 Hz and 18.9–20 kHz)
- where an isobar leaves the top of the map

`uncert` is the estimated digitization error (line width plus calibration):

| Quantity | Error |
|---|---|
| Polar and DI | ±0.2 dB (±0.3 dB for 0°, which is hidden under the R = 260 curve) |
| Isobars | ±1.5° |
| Impedance | ±0.01 |

Overlays of every traced series on the source plots were checked by eye.

## Screening tolerances (`rosse_vs_abec.py --check`)

These apply to far-field model B up to 10 kHz:

| Quantity | Tolerance |
|---|---|
| Polar and DI | RMS ≤ 1 dB |
| Isobars | RMS ≤ 5° |
| Impedance | RMS ≤ 0.05 |

They are a sanity gate for an independent solver whose modelling assumptions
differ slightly from ours. They are not an accuracy bound.
