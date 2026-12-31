# Findings: first probes

2026-12-28. 668 designs solved in 105 minutes on a 2-core VM, at commit 70d2e8e. Results: `runs/probes/wg/`,
`rings1/`, `rings2/`, `entry/`, `hd-dome/`, `hd-de250/`. Evidence levels are defined in
[`../README.md`](../README.md).

Every number is from the search mesh. The checks re-solved the named designs with about twice the unknowns.

## Claims

| Claim | Evidence |
|---|---|
| **Entry (56 designs).** Ports in the top and bottom walls of `fs-EL-La039`, 29 mm from the throat and 15 cm² together, give +9.0 dB over 0.5–1.6 kHz against a flat baffle, reach 2.9 kHz, sit 0.4 mm from the throat in time, and lose nothing summing with it off axis. | Idealised solve. Finer mesh: gain within 0.2 dB, reach within 2 %. **Overturned for real ports** by [`2026-12-28-mid-entry`](../2026-12-28-mid-entry/FINDINGS.md): ports of that size take 34 dB out of the compression driver. |
| Reach falls with distance from the throat, from 3.3 kHz at 22 mm to 1.7 kHz at 57 mm. Side-wall ports reach about 20 % less high at the same distance. | Idealised solve |
| **Distortion, dome (103 designs).** The driver's 3rd harmonic changes by −7 to −27 dB across the sample, and depth is the lever (rank correlation −0.60). The search found a 39 mm guide at the wgs4 winner's score with 3.6 dB less 3rd harmonic. | First-order estimate on idealised solves. Finer mesh: harmonics within 0.3 dB; the score moved by up to 5.8. |
| Air distortion is 0.56–0.92 % at 100 dB at 1 m against 0.94 % for the bare dome: a floor, not an objective. | First-order estimate |
| **Distortion, DE250 (83 designs).** Driver 3rd harmonic −13 to −43 dB. Left alone, the objective runs to the deepest, narrowest horn. Air distortion 0.75–1.33 %; the published horn has 0.86 %. | First-order estimate on idealised solves. Finer mesh: harmonics within 0.3 dB, score within 1.1. |
| **Level (229 designs).** Crossover-band level spans 2.4–10.3 dB. At equal beamwidth deep guides are up to 3 dB louder. The level search reached +7.8 dB at 101° × 100° against the wgs4 winner's +4.3 dB at 120° × 122°. | Idealised solve. Finer mesh: gain within 0.15 dB. |
| **Time (the same 229).** Delay position ≈ 18 mm + 0.78 × depth behind the baffle; no other knob matters. A search hit a −30 mm target within 3 mm at score 80.5. The gap between the horizontal and vertical wavefront centres follows the mouth's aspect ratio (5 to 40 mm). | Idealised solve. Finer mesh: delay within 0.3 mm. |
| **Rings (197 designs).** Null result. None of 158 one- and two-ring layouts beat the plain baffle (1.51 dB of ripple; a 40 mm edge radius gives 0.66 dB). | Idealised solve, body of revolution. No finer-mesh check was run. |

## Open questions

- **The wgs4 comparison is not like for like.** The probes centre the dome in the baffle (a quarter model) and
  use one dome diameter; wgs4 solved the real tweeter height and scored the worse of two diameters.
- **Distortion is ranked, not predicted.** Both harmonic measures are first-order consequences of linear
  results. The absolute level needs a measurement of the driver.
- **The rings result has no mesh check,** and the model is lossless, so a narrow trench rings harder than a
  built one would.

## Check first next time

- Before a search on level or delay in the dome family, solve the wgs4 winner at its real tweeter height with
  both dome diameters, so the baseline is the one wgs4 scored.
- Before a search on driver distortion, measure one driver's harmonics on a flat baffle and in one guide, to
  see whether the first-order rule ranks them correctly.
