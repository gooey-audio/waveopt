# Direct-radiator acoustic grilles

## Prototype decision

Start with **Manta** on 13 mm spacers if horizontal spread matters more than vertical spread. At 8 kHz on the test fixture it gives 83° H × 68° V and adds 4.9 dB at 45° horizontally, with a 3.4 dB on-axis loss. **Willow** is the alternative for more nearly equal H and V coverage. For a decorative screen with a clear center, **Lotus** has a gently raised flower outline. If depth permits and efficiency on axis is critical, the slant reference is still compelling.

The driver dimensions were unspecified. All grille results use one idealized 60 mm flat piston on a 92 mm diameter, 16 mm deep cylinder in free space. A larger cabinet, recess, dome, cone, finite surround, modal motion or source impedance may change both the ranking and the useful frequency range. A 25.4 mm dome has much less beaming in this band. Scaling every dimension by s shifts the ideal rigid-body solution toward f/s at scaled distance. That relation does not predict the mechanical response of a scaled driver.

![Five direct-radiator grilles and their predicted performance](grille-comparison.png)

## Review and research basis

The [project survey](jbl-waveguides.md#1-acoustic-lenses-1950s80s) distinguishes the JBL perforated rings from tilted and folded plates. The 537-500 / HL88 belongs to the ring group. Some Studio text had called it a slant plate. The historical basis here is that survey. The external sites were inaccessible during this run. The following references are for follow-up and no brochure performance number was used to score a grille.

- [Kock, Sound Wave Refractor, US2684724A](https://patents.google.com/patent/US2684724A/en) and the [JBL lens family brochure](https://jblpro.com/en-US/site_elements/2301-2390-2391-2392-2395-information) provide background on path delay and coverage.
- [HL87](https://audio-database.com/JBL/unit/hl87.html) and [HL88](https://audio-database.com/JBL/unit/hl88.html) illustrate multi-screen assemblies. A modern [perforated dome cover](https://hometechnologyreview.com/jbl-announces-the-l100-classic-loudspeaker/) motivates a smaller form factor.
- For a future phase-controlled alternative see [Memoli et al., Metamaterial bricks and quantization of meta-surfaces](https://doi.org/10.1038/ncomms14608). A coiled-channel array would require characterizing both transmission and phase versus frequency. Viscothermal losses become important in narrow channels.

| Mechanism | What the existing model covers | Design implication |
|---|---|---|
| Inclined or folded channels | Rust derives edge lag from virtual focus and incoming curvature. The effective index is secant of tilt or the period-average folded path with fillets. | Good initial sizing for long guided paths. A partial terminal fold, finite pitch, side leakage and incident field make the geometric spread different from solved width. |
| Stacked annular screens | No native ring-stack geometry. More screens outboard can vary delay radially. | Useful for conical spread. Extra interfaces add reflections and BEM cost. The single-layer Reef and Coral trials probe perforation and blockage only. |
| Aperture and rim diffraction | A rigid boundary can scatter sound and load the source even with no long path. | Resolve the gap, rim and holes. Compare a rim with and without the web. Keep both absolute and normalized polars. |
| Suspended center body or web | The same boundary formulation accepts free-standing closed solids. | A center island changes the balance of central and peripheral radiation. Avoid assuming path equalization or a particular phase shift without solving. |
| Spatially varying channels | Possible in principle with explicit surfaces and sufficient resolution. | Defer to a separate study with transmission and loss checks. A perforated grille alone does not establish a graded acoustic index. |

The existing Rust mesher closes every plate and deliberately allows leakage around its ends. Tilt breaks the y mirror. Its ignored native regression reproduced 64° bare and 128° with the demo at 4 kHz, but **109° bare and 94° with the lens at 2 kHz**. This is a horn-mouth test. For the direct-radiator reference, the study transferred only the actual horn-cli tag-31 surfaces, recentered in z at the mouth, onto the same piston used by the grilles. The six 2 mm plates span 72 × 64 mm at the rear, with a 4 mm center depth, 4 mm nominal standoff, 45° tilt, plane input and 100° geometric spread. They project beyond the cylinder. This is one reference setting, not an optimized product comparison.

## Changes to the modeling strategy

The [study scripts](../../scripts/design/grilles) build constrained planar triangulations with holes, side walls, and optional out-of-plane relief. They drive the existing native horn-bem solver. The grille and piston are disjoint closed objects after reflection. The STL mirrors the same quadrant used for the Lens full run, with its mounting plane translated to z = 0. Mirroring both axes cuts the new models to a quadrant while the slat comparison needs a half model. The solver uses the actual faceted piston area for impedance normalization. The study keeps the browser plate editor and existing score weights intact.

The reusable [paired metrics](../../python/waveopt_studio/lens_metrics.py) compare identical arcs and frequency grids. They report RMS error from a specified width, signed broadening, RMS change to vertical width, mean absolute-level change at the two target edges, on-axis extremes, rebound and center dip. The mean is over sampled dB changes at equal weight. Width is the first −6 dB crossing on each side, relative to each design's own axis. If no crossing exists, the Studio convention uses 180° on that side. Verify that a large width comes with useful off-axis sound. The 45° change uses pressure at fixed velocity, not electrical sensitivity or acoustic efficiency.

**Selection.** The assumed design goal was roughly 90° horizontally where this piston beams, with limited vertical change and positive absolute shoulder gain near the top. At 8 kHz the wavelength is 42.9 mm. The bare piston falls from about 102° at 4 kHz to 56° at 8 kHz. An adaptive grid sampled 117 distinct parameter sets across seven families at 4.5, 6, 7 and 8 kHz. It swept frame, aperture, web, thickness, clearance and crown. Selection balanced structural variety, coverage error, output loss and vertical change. This is a screened shortlist, not a global optimum. Reef and Coral generally obstructed too much of the source. Reef at 16/3/4/6/0/0 lost about 39 dB on axis at 7 kHz while appearing omnidirectional by the crossing rule.

| Design | Structural idea | Lens full /100 | 4–8 kHz /100 | 8 kHz H × V | Axis vs bare | 45° H vs bare |
|---|---|---:|---:|---:|---:|---:|
| Bare | Fixture alone | 54.4 | 74.7 | 56 × 56° | 0 | 0 |
| Slant | Open six-plate stack | 47.1 | 81.7 | 80 × 46° | −0.02 dB | +8.0 dB |
| Willow | Midrib and paired veins | 51.7 | 96.9 | 79 × 78° | −3.4 dB | +4.0 dB |
| Iris | Four tethers and suspended eye | 52.4 | 96.6 | 79 × 77° | −3.3 dB | +3.9 dB |
| Manta | Swept bridges with side fins | 51.5 | 93.5 | 83 × 68° | −3.4 dB | +4.9 dB |
| Lotus | Continuous six-petal crown | 52.1 | 95.5 | 78 × 77° | −3.5 dB | +3.4 dB |
| Delta | Raised island and forked supports | 51.4 | 94.0 | 76 × 68° | −3.5 dB | +2.9 dB |

All widths and changes in this table use the Lens full 8 kHz sample. Lens full uses 24 frequencies from 250 Hz to 8 kHz and 5° samples. The second score applies the same WaveOpt function only to 17 samples every 250 Hz in 4–8 kHz with 2.5° arcs. Both domains and frequency density change. Compare within columns only. The stock score rewards pattern stability and smoothness, without imposing a requested angle or insertion loss limit. All five are **Fair** on the broad run, below bare. All improve coverage at the top, while some tighten the pattern nearer 5–6 kHz. Only two principal cuts are evaluated.

**Attribution.** On the dense grid, the 31 mm aperture semi-axis and 10 mm rim alone give 80.65° H at 8 kHz. Willow gives 80.14° and Iris 80.48°. Those differences are smaller than the mesh sensitivity. Much of the useful effect survives removing the web. At 7 kHz Willow reaches about 92° versus 83° for that ring. Manta changes more than the web, so its result cannot be assigned solely to the fins. Vertical RMS change over the octave is 6.3° for Manta versus 14.3° for Willow. Changing Manta's gap from 11 to 15 mm moves H width from 80° to 93° at 7 kHz.

**Numerics.** Native constant-panel Burton–Miller, single precision, air at 343 m/s and 1.21 kg/m³, 2 m arcs, 1 m/s prescribed velocity. The search uses nominal 10 mm sizing, the dense sweep 7 mm, and the final STL and full sweeps 6 mm except for the slat pair at 7 mm. Sizing is an area-based refinement parameter, not a maximum edge guarantee. At 6, 7 and 8 kHz the change from 7 to 5 mm nominal size was under 3° horizontal, 2.4° vertical and 0.32 dB on axis across the five. This is a sensitivity check, not a bound on physical error. The extra checks cover neither fine angular lobes away from the two arcs nor a continuous resonance search.

**Prototype.** The four nominal 3.6 mm holes are centered at (±27.4, ±27.4) mm. Use equal spacers on a fixed adapter and leave the outer gap open. The aperture's long dimension is vertical. Spacers and fasteners are excluded from the acoustic mesh. Check dimensions, clearance through full excursion, supports under raised features, vibration and material stiffness. Measure bare, ring and grille at matched drive before EQ. Check impedance and distortion. These are prototype geometries, not fit-checked parts.
