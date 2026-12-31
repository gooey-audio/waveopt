# acoustic-probes: objectives other than beamwidth

The waveguide searches score directivity. The solver returns more than that: complex pressure anywhere, the
force on every tag, radiated power, and several sources from one factorisation. Each probe here asks whether
one of those is worth a real search. It solves a small sample, runs a short local search, and writes every
design to `runs/probes/<probe>/rows.jsonl`.

The crate is standalone: it is not a member of the root workspace, so it never changes `crates/` or the root
`Cargo.lock`, which key the wgsearch solve cache.

```bash
cd tools/acoustic-probes
CARGO_TARGET_DIR=../../target cargo build --release      # reuses the workspace's compiled dependencies
cd ../..
target/release/acoustic-probes wg                         # probes 1 and 2
target/release/acoustic-probes rings --rings 2            # probe 3
target/release/acoustic-probes entry                      # probe 4
target/release/acoustic-probes hd --family dome           # probe 5 (or --family de250 --out runs/probes/hd-de250)
python3 tools/acoustic-probes/analyze_wg.py               # text summary of probes 1 and 2
python3 tools/acoustic-probes/analyze_hd.py               # text summary of probe 5
python3 tools/acoustic-probes/report.py                   # charts: runs/probes/report.html
```

Every probe runs on two cores in minutes: the models are quarter models of 500 to 1,000 unknowns, 3 to 6 s per
design. `wg-check`, `hd-check`, `rings-check` and `entry-check` re-solve named rows on a finer mesh.

## The probes

| Probe | Geometry | What it measures | Searched |
|---|---|---|---|
| 1 · time (`wg`) | wgs4 family: SB26ADC 1 in dome, superellipse mouth, centred in the 004 baffle | On-axis delay as a distance behind the baffle, how far it moves with frequency, and the centre of the wavefront in each plane | 12 knobs, depth opened to 15–90 mm |
| 2 · level (`wg`) | the same solves | Level and radiated power in the 1.5–3 kHz crossover band, relative to the bare dome on an infinite baffle | the same |
| 3 · rings (`rings`) | A 1 in piston centred in a 220 mm round baffle, with annular trenches | Ripple of the response at 0–45°, 0.9–8 kHz | radius, width and depth of 1–3 trenches |
| 4 · entry (`entry`) | A published horn (default wgs3 `fs-EL-La039`) with patches of its wall driven as midrange ports | Midrange gain, how high it reaches before the throat reflection notches it, its time offset to the compression driver, and how the two sum off axis | port position, length, width and wall |
| 5 · distortion (`hd`) | The wgs4 dome family, or the wgs3 smooth-ellipse DE250 family | The change in the driver's own 2nd and 3rd harmonic at equal level, and the 2nd harmonic the air adds between the diaphragm and the listener | the family's knobs |

### How the numbers are defined

- **Delay position.** The slope of the on-axis phase against wavenumber, at 2 m, is the distance to a point
  source that would have the same delay. It includes the delay that comes with the response's own shape (the
  baffle step, the guide's gain), as a measurement would.
- **Wavefront centre.** The point on the axis whose spherical wave best matches the phase across ±40° of an
  arc at one frequency. It needs no frequency derivative, so it does not depend on the response's shape. The
  gap between the horizontal and the vertical centre is the astigmatism.
- **Level re an infinite baffle.** Pressure divided by ρ f U / r, where U is the volume velocity of the driven
  surface. 0 dB is the same source flush in an infinite wall.
- **Driver harmonics.** A driver's n-th harmonic, relative to its fundamental, grows as excursion^(n−1) to
  first order. A shape with gain G(f) needs that much less excursion for the same level and passes the harmonic
  with its gain at n·f, so against the bare source on a flat baffle the harmonic changes by G(n·f) − n·G(f) dB.
  This ranks shapes; the absolute level needs a measurement of the driver.
- **Air harmonics.** A wave distorts as it travels: the 2nd harmonic is β k / (2 ρ c²) times the pressure
  amplitude integrated along the path (β = 1.2, weak distortion). The probe integrates the on-axis pressure from
  6 mm in front of the diaphragm to the listener at 2 m and quotes the result at 94 dB there. It doubles for
  every 6 dB of level and every octave.
- **Ripple.** RMS deviation of a response from its own quadratic trend in log frequency, so a smooth tilt or
  baffle step does not count.
- **Sum loss.** Two sources level-matched and in phase on axis, as a crossover leaves them: the loss of their
  sum off axis against the sum of their magnitudes. 0 dB means they stay in phase.

### What the models leave out

- Walls are rigid and the air is lossless. A narrow trench rings harder here than it will when built.
- A midrange port is a patch of horn wall moving at uniform velocity. The port's own air mass, the chamber
  behind it and the hole it leaves in the wall for the compression driver are not modelled.
- The dome is the studio's source: a cap moving along its normal at uniform velocity.
- Distortion is not solved: both harmonic measures are first-order consequences of linear results. The air
  measure follows the axis only and assumes the harmonic travels as the fundamental does.
- Probe 3 is a body of revolution. A rectangular baffle spreads its edge distances and ripples less to begin
  with.

## First runs, 2026-12-28

668 designs solved in 105 minutes on a 2-core VM, at commit 70d2e8e. Search-mesh numbers; the checks re-solved
the named designs with about twice the unknowns.

| Probe | Designs | Result | Finer-mesh check |
|---|---|---|---|
| 4 · entry | 56 | Ports in the top and bottom walls of `fs-EL-La039`, 29 mm from the throat and 15 cm² together: +9.0 dB over 0.5–1.6 kHz re a flat baffle, reaching 2.9 kHz, 0.4 mm from the throat in time, no loss summing with it off axis. Reach falls with distance from the throat, from 3.3 kHz at 22 mm to 1.7 kHz at 57 mm. Side-wall ports reach about 20 % less high at the same distance. | Gain within 0.2 dB, reach within 2 % |
| 5 · distortion, dome | 103 | Driver 3rd harmonic changes by −7 to −27 dB across the sample; depth is the lever (rank correlation −0.60). The search found a 39 mm guide at the wgs4 winner's score with 3.6 dB less 3rd harmonic. Air distortion is 0.56–0.92 % at 100 dB at 1 m against 0.94 % for the bare dome: a floor, not an objective. | Harmonics within 0.3 dB; score moved by up to 5.8 |
| 5 · distortion, DE250 | 83 | Driver 3rd harmonic −13 to −43 dB; left alone the objective runs to the deepest, narrowest horn. Air distortion 0.75–1.33 %, published horn 0.86 %. | Harmonics within 0.3 dB, score within 1.1 |
| 2 · level | 229 | Crossover-band level 2.4–10.3 dB; at equal beamwidth deep guides are up to 3 dB louder. Level search: +7.8 dB at 101° × 100° against the wgs4 winner's +4.3 dB at 120° × 122°. | Gain within 0.15 dB |
| 1 · time | (same) | Delay position ≈ 18 mm + 0.78 × depth behind the baffle; no other knob matters. A search hit a −30 mm target within 3 mm at score 80.5. The gap between the horizontal and vertical wavefront centres follows the mouth's aspect ratio (5 to 40 mm). | Delay within 0.3 mm |
| 3 · rings | 197 | Null. None of 158 one- and two-ring layouts beat the plain baffle (1.51 dB of ripple; a 40 mm edge radius gives 0.66 dB). | Not run |

The wgs4 comparison is not like for like: the probes centre the dome in the baffle (a quarter model) and use one
dome diameter, where wgs4 solved the real tweeter height and scored the worse of two diameters.

## Mid-entry study, 2026-12-28

A research pass on probe 4: can `fs-EL-La039` carry a real midrange through its wall, and what should be built.
181 solves, 61 core-minutes on a 2-core VM. The report is `runs/probes/mid/report.html`.

```bash
# The horn as a two-port (throat, midrange surface), one row per job. A job with "chamber" cuts a real
# port, duct and chamber into the mesh; a job with only an id solves the unported horn.
target/release/acoustic-probes mid --jobs jobs.jsonl --out rows.jsonl --wall-mm 40 --budget-s 600 --study name
target/release/acoustic-probes mid --jobs jobs.jsonl --out /dev/null --wall-mm 40 --budget-s 1 --study x --dry-run   # fit and size only
target/release/acoustic-probes mid-horn                              # wall and outer-shell profiles
target/release/acoustic-probes mid-mesh --job '<json>' --out m.json  # one job's mesh
python3 tools/acoustic-probes/test_midnet.py                         # 42 tests of the network model
python3 tools/acoustic-probes/study_design.py candidates             # rebuild the search's candidates
python3 tools/acoustic-probes/report_mid.py --numbers                # the report, and the numbers its texts quote
```

| Piece | What it does |
|---|---|
| `src/mid.rs`, `src/realgeo.rs` | Batch solver with a compute ledger and budget; real ports (hole, duct, chamber, cone) cut into the horn body with a fit check |
| `midnet.py` | Closes a Thiele–Small driver, rear box, front chamber, port duct and throat termination round a two-port row; crossover synthesis; level limits |
| `drivers.json` | 13 midrange drivers from maker data sheets |
| `study_design.py` | The design search in the network domain: calibration against real rows, packaging check, scoring under four throat terminations |
| `study_hf.py` | What real ports cost the compression driver above 3 kHz (46 paired cases) |
| `report_mid.py`, `report-mid-text.json` | The design report |

What came out:

- **Recommended:** two B&C 4NDF34 on the side walls, one 16 mm port each at 48 mm from the throat, 14 mm duct,
  3 mm gap under the cone, crossed to the DE250 at 900 Hz. Lossless real-geometry solve: sum within 0.6 to 0.8 dB,
  103 dB sensitivity, 111 dB maximum, midrange band 500 to 900 Hz.
- **Compact alternative:** two FaitalPRO 3FE22 on the top and bottom walls, 13 mm ports at 58 mm: within 0.8 to
  1.5 dB, 98 dB, 107 dB.
- **Why not the first probe's +9 dB to 2.9 kHz:** a port and its chamber are a resonator on the side of the horn.
  The probe's ports (2 × 7.3 cm² beside the throat) take 34 dB out of the compression driver's response at
  2.35 kHz. Small ports far from the throat cost under 1 dB.
- **The bore matters:** the printed horn has 18 mm of bore behind the throat plane, which puts the midrange's
  reflection null at 1.7 to 2.2 kHz for every port position. A crossover above about 1.0 kHz needs it shortened.
- **Above 4 kHz** the cost of real ports is about 41 × (total area, cm²)^0.83 ÷ (distance from the throat, mm)^1.29 dB.

What the model leaves out: the compression driver itself (it appears as a closed length of bore), all losses
(narrow resonances are overstated), port noise (the 17 m/s limit is the bass-reflex rule), the cone's real
shape, and the damping mesh the higher-crossover alternatives need.

Every solve appends to `runs/probes/mid/cpu-ledger.jsonl`, and a batch stops before it would pass `--budget-s`
(core-seconds: solve seconds × threads).

### Swapping the midrange driver, 2026-12-29

`study_swap.py` puts every driver of `drivers.json` into the recommended design without new solves: the
horn, ports, ducts and crossover stay as solved and only the driver in the network changes.

```
python3 tools/acoustic-probes/study_swap.py --out runs/probes/mid/final/swap.json
```

- **"real" table:** the real-geometry solve of the design. It holds for 4 in drivers (cone within 15 % of
  the meshed 56 cm² cone, starred); for other sizes the chamber in the mesh is the wrong size.
- **"lumped" table:** the patch solve with a modelled duct and a 3 mm chamber under each driver's own cone.
  Any size, but the network alone; it reads kinder than the real geometry, by 0.3 dB for well-damped
  drivers and by several dB for weakly damped ones.
- **Result:** the 110.6 dB level limit is the ports', so it is the same for every driver. What the driver
  changes is how well it damps the port resonance: light cone and strong motor win. FaitalPRO 4FE44,
  LaVoce FSN041.00 and WSN041.00 and FaitalPRO 4FE42 stay within 0.2 dB of the B&C 4NDF34 on the summed
  response; the B&C 4NDS34 (heavier cone) and the weak-motor 4FE32 and 4FE35 do not.
- **Driver data:** eleven drivers were added to `drivers.json` for this. The 4FE44, FSN041.00, WSN041.00 and
  4FE42 were re-read against the makers' sheets; the rest carry a consistency check in `check_note`. The
  4FE42 sheet prints Bl 6 N/A beside Qes 0.50, which disagree by 17 %.

### Mid-entry study, second pass, 2026-12-29

The first pass guessed what sits behind the throat and checked the fit in one plane. This pass models the
compression driver, searches the port layout again with it, tries seven horn variants, estimates port
distortion and builds the assembly in 3D.

```
python3 tools/acoustic-probes/cdterm.py ensemble         # the DE250 as a lumped termination, 48 plausible parameter sets
python3 tools/acoustic-probes/cdterm.py designs          # the first pass's designs over that ensemble
python3 tools/acoustic-probes/study_search2.py stage2    # every layout x driver x duct x chamber x bore x crossover, all angles
python3 -c "import sys; sys.path.insert(0, 'tools/acoustic-probes'); import study_search2 as s; s.confirm()"   # finalists on real geometry
python3 tools/acoustic-probes/mockup.py --name S40-fsn041 --angle 0 --port-x 40 --port-area 1.84 --duct 14 --gap 3 \
    --driver "LaVoce FSN041.00" --cup-l 0.5              # 3D model, viewer, clearances
python3 tools/acoustic-probes/report_mid2.py             # runs/probes/mid/report2.html and one page per group
python3 -m unittest test_midnet test_cdterm              # from tools/acoustic-probes
```

| Piece | What it does |
|---|---|
| `cdterm.py` | Bore, exit tube, phase plug, front chamber and diaphragm with its motor as `f -> Z` at the throat plane; `nominal()`, `ensemble()`, and `full_eval` with any termination. Parameters are a hobbyist fit to B&C's impedance curve, not measurements. |
| `study_search2.py` | The search on rows already solved (`stage1` on axis, `stage2` at every angle), `confirm` on real-geometry rows over the ensemble, `tolerance` for build spread. |
| `portnl.py` | Amplitude-dependent loss of a sharp-edged port: compression and third harmonic at level. An estimate; sources in `runs/probes/mid/research/port-limits.md`. |
| `mockup.py` | Parametric 3D assembly from the studio's printable horn solid: OBJ, a self-contained WebGL viewer, and a 3D clearance check. |
| `diagrams_mid.py`, `report_mid2.py` | Section and block diagrams, and the report. Its lead design is `report-mid2-design.json`; its text is `report-mid2-text.json`. |

Results:

- **The compression driver's path is about 60 mm with the bore, not 26 mm.** A rigid tube that long would null
  the midrange by 20 dB at 1.08 kHz; the diaphragm, damped by its motor, turns that into a dip of about 3 dB.
  The amplifier of the compression driver must stay connected.
- **The crossover ceiling follows the ports' distance from the throat:** 1.0 to 1.1 kHz at 48 mm, 1.2 kHz at
  40 mm, set by off-axis loss of the sum. Closer ports notch the compression driver more.
- **Lead design:** side walls, ports 40 mm from the throat, 1.84 cm² each, 14 mm ducts, 3 mm chambers, two
  LaVoce FSN041.00, crossover 1.2 kHz: sum within 1.3 dB, notch -1.7 dB at 1.6 kHz (-1.0 dB with the FaitalPRO
  4FE44; -1.2 dB with 2 mm chambers), off-axis loss 0.5 dB, all 24 driver draws pass, on real geometry.
- **3D:** every layout needs a pocket in the rear plate; a straight cup hits the compression driver; the lead
  design's shaped cup still needs a 2 mm flat. The compact top-and-bottom design is dropped.
- **Horn variants:** throat angle and throat rounding move the midrange's loading by 0.3 dB at most; a horn 50 %
  larger adds 6 dB at 400 Hz.
- **Level:** 17 m/s is a bass-vent listening rule. The estimate here puts port third harmonic at 3 % by 102 dB
  at 500 to 560 Hz (its harmonic lands on the chamber resonance) and under 1 % to 105 dB from 630 Hz up.
- **Negative results:** shortening the bore to 6 mm does not raise the ceiling; two ports per driver gains 5 dB
  of level and notches the compression driver by 6 dB; the network model alone predicted 1.5 dB for that case,
  so new layouts need a real-geometry solve.

This pass added 85 solves and 52 core-minutes to `runs/probes/mid/cpu-ledger.jsonl` (rows under `horns/` and
`round2/`), plus about 45 core-minutes of network search.
