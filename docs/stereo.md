# Stereo coverage on a finite baffle

`horn-cli box stereo` calculates complex pressure from each independently driven
piston. You can compare spacings, recessed guides and signal routing, then
inspect whether a dip comes from cancellation or low individual levels.
The examples are synthetic controls. Neither requires a driver database.

## Baffle lab in the browser

Open **Baffle lab** from Studio or the modeller picker at `/start`. The page
at `/baffle` runs entirely in the browser. It supports one to ten independent
circular pistons on a rectangular cabinet. The command line examples below
cover paired studies, larger sweeps and more complex routing.

1. Choose **Horizontal pair**. The centres are one wavelength apart at
   1,400 Hz. Select **Mono** and click the +30° dip. The individual signals
   are nearly opposite in phase. Switch to **Left only** to remove the
   interference, then return to **Mono**.
2. Drag a driver or enter its centre coordinates in mm. X increases right,
   Y increases up. Drag the selected rim handle to resize the active disk.
   Hold Alt to bypass the 5 mm grid. Two drivers aligned on either axis
   have a shared spacing control. **Add driver** looks for free space and
   may reduce the new diameter to fit. Existing drivers stay put.
3. Set the test frequency and angle on the cancellation map. Its colour is
   the loss from adding the individual complex contributions compared with
   aligning their phases. The map always uses the live estimate. That
   estimate uses spherical distances and circular-piston directivity
   `2 J₁(u) / u`, where `u = k a sin θ` and θ is relative to the piston
   normal. This is a far-field approximation for each disk. It accounts
   for piston depth and tilt but omits guide walls and cabinet diffraction.
4. Choose **3D mesh** to inspect the actual closed acoustic surface. Each
   recessed guide has a separate mouth, depth, flare, horizontal offset
   and tilt. Positive tilt and offset point right. For outward splay use
   negative values on the left and positive values on the right.
5. Click **Run BEM** to calculate the horizontal and vertical cuts at the
   selected frequency and radius. The plot and table switch to the solved
   field. Check mesh convergence near dips. The browser caps the mesh at
   6,000 triangles and solves each driver separately in a cancellable worker.
6. Click **Pin reference**. Change a gain, delay, polarity, Mid/Side percentage
   or LR4 cutoff and compare the solid trace with the dashed reference.
   DSP edits reuse the complex fields. Changing cabinet geometry, frequency,
   mesh resolution or distance requires a matching solve. The reference hides
   when the test signal, stereo correlation, plane, frequency or distance differs. **Restore**
   brings back the pinned setup.

**Copy link** shares the setup. Edits are saved locally in this browser.
The reference and recent BEM fields last for this page session. **Export
response CSV** includes the selected model, test settings, mix percentages
and each driver's complex contribution after DSP for every angle on the cut.

### Mix stereo in Drive & DSP

All layouts start with **Mono** in a fresh session. The **Layouts** menu
and short example links replace the cabinet and driver settings while
keeping the current test signal, correlation, frequency, distance, plane and
mesh setting. A full **Copy link** URL restores the saved test settings too.

For a matched comparison choose **Horizontal pair · 100% Side** (`/baffle#pair`).
Select **Stereo · RMS**, run BEM, then **Pin reference**. Switch to
**Wide pair · 150% Side** (`/baffle#wide`). The two layouts use the same
geometry, so the solved fields stay available. At 1,400 Hz, 2 m and −30°
with correlation 0.5 and a 24 mm mesh, **Stereo loss** falls from about
4.5 to 1.2 dB. **Mono loss** stays near 16.1 dB. This second reading always
uses a separate L = R test at the same mic, even for a stereo input with
no Mid. It shows whether centred content benefits from a change.

For a custom baffle, vary **Side %** directly to keep your geometry.
Set D1's **Side %** to 100 for ordinary stereo on the wide pair.
Drag it down to 0 or up to 150. **Mirror mix**
keeps D2's Mid gain equal and its Side gain opposite. Set it to **Independent**
to adjust each driver separately. You can link any two independent drivers.
Linking copies the selected driver's mix to its partner with Side reversed.

The two percentages are independent amplitude gains. For example, 100% Mid
and 50% Side gives `M + 0.5 S = 0.75 L + 0.25 R`. They needn't add to 100%.
With both drivers at 100% Mid, ±100% Side restores L and R. ±150% Side
boosts difference signals and requires additional output headroom. Each
driver's gain, delay, polarity and crossover act on its whole mix.

**Mid/Side trio** (`/baffle#ms`) sends 100% Mid to the centre and ±50% Side to the outer
pair. On a **Mono** test, only the centre plays because L equals R. On a
**Side** test, the two outer drivers play in opposite polarity and cancel
at the centre microphone on a symmetric baffle. Use **Left only** or
**Right only** to inspect coherent combinations and their relative phase.
These examples use ideal pistons and omit crossover settings.

**Stereo · RMS** assumes equal-power left and right inputs with a real
correlation ρ shared across frequencies. The default +0.5 is an example.
Input **power** is (1 + ρ)/2 Mid and (1 − ρ)/2 Side. A correlation of +1
gives mono, 0 gives uncorrelated channels and −1 gives pure Side. Within
each component the driver pressures add coherently. The two resulting
powers add to give the total mean-square pressure. The table and CSV keep
the power-weighted Mid and Side contributions separate because the total
has no single phase.

The stereo cancellation reference is an upper bound. For each driver pair
it uses the magnitude of their cross spectrum in place of its real part
in the total power. Uncorrelated drivers therefore contribute no
cancellation. With three or more drivers, the pairwise maxima may not be
simultaneously achievable. Inspect **Mono** separately, since boosting
Side can raise stereo RMS in a dip while leaving a centred voice unchanged.
These plots predict direct sound. Perceived stereo width also depends on
the listener, position, programme material and room.

## Reproduce a known null

Run from the repository root.

```sh
scripts/update-bem.sh
cargo build --release --locked -p horn-cli

# Two ideal point sources in free space, using exact source-to-listener distances
target/release/horn-cli box stereo specs/stereo-pair.toml --points --spacing-mm 245 --csv

# One frequency on the rigid cabinet, including diffraction and piston directivity
target/release/horn-cli box stereo specs/stereo-pair.toml --flat --spacing-mm 245 --freqs 1400 --csv
```

Open `runs/stereo/stereo-pair-points/index.html` and
`runs/stereo/stereo-pair/index.html` locally. Select **Direct L/R**, **Mid**,
**4 m**, **1400 Hz** and **30°**. Inspect the level of each source, their
relative phase and the cancellation loss. Switch to **Uncorrelated L / R**
to remove the cross term. With **Side**, look at the axis of symmetry.
Adjusting the right delay or Side gain changes the plots immediately.
The comparison table and exports always use the routes in the file.

For two in-phase equal point sources separated by d metres, at a far-field
horizontal angle θ, the amplitude relative to on-axis is

```text
|cos(π f d sin(θ) / c)|              c = 343 m/s
f_first = c / (2 d)
θ_first = ±asin(c / (2 d f))         for f ≥ f_first
```

At 1400 Hz the wavelength is 245 mm, so the first nulls are at ±30°.
The gold markers use this far-field formula with the piston spacing.
The point control instead evaluates each distance r using
`p = i ω ρ Q exp(−ikr) / (4πr)`. At finite range the two magnitudes
can differ, limiting the depth of the dip even at 180° relative phase.
The cabinet, guide and DSP can also change the phase and level. A positive
right delay τ changes the far-field right-minus-left phase to approximately
`2π f (d sin(θ)/c − τ)` radians with τ in seconds.

## Compare layouts

```sh
# Two spacings, each with a flush control and two guided variants
target/release/horn-cli box stereo specs/stereo-pair.toml --parity --csv --stl

# Three collinear pistons, a crossover and additional microphone positions
target/release/horn-cli box stereo specs/stereo-crossover.toml --parity --csv

# Inspect only the complex drive weights, without meshing or solving
target/release/horn-cli box stereo specs/stereo-crossover.toml --weights-only
```

Start with [the pair](../specs/stereo-pair.toml) or
[the crossover](../specs/stereo-crossover.toml). Coordinates are relative
to the baffle centre. Positive x points right, y up and z out toward the listener.

| Input | Meaning |
|---|---|
| `size_mm` | External width, height and depth. The cabinet occupies negative z. |
| `pair_radius_mm`, `pair_y_mm` | Effective radius and common height of the driven disks. Height defaults to zero. For an area in cm² use `sqrt(100 × Sd / π)` mm. |
| `spacings_mm` | Centre separations. The left and right pistons are at ± half the spacing. |
| `centre` | Optional third disk with `x_mm`, `y_mm`, `radius_mm`. Off-centre positions require the full solver. |
| `guides`, `centre_guides` | Optional arrays of recesses for the pair or the third piston. Each list includes an implicit flush case. All combinations are tried at each spacing. |
| `frequencies_hz`, `distances_m` | Positive, strictly increasing grids, as for spacing. Each horizontal radius must exceed half the cabinet width. |
| `step_deg`, `sector_deg` | Sample −90° to +90° at a step that divides 90° evenly (minimum 0.1°). Score within ± the sector half-angle. |
| `listener_y_mm` | Fixed height of the arc. At radius R the other coordinates are x = R sin θ and z = R cos θ. |
| `probes` | Additional named positions outside the cabinet envelope. `--probes path.json` replaces this array with JSON such as `[{"name":"axis","xyz_m":[0,0,2]}]`. Probes are separate from angular rankings. |
| `edge_mm` | Target panel edge length, at least 3 mm. The actual longest edge is reported per geometry. |

A guide's circular mouth lies in the baffle plane. Set `depth_mm` at the
piston centre and `mouth_radius_mm` larger than the piston radius. Optional
`offset_mm` shifts both mouths outward for positive values, inward for
negative values. Its magnitude may not exceed the difference in radii.
`splay_deg` angles the two piston normals outward by 0–60°. A third guide
requires zero offset and splay. The complete disk must fit within the cabinet
depth. Apertures need more than 0.5 mm clearance to edges and each other.
The report lists rejected combinations and reasons.

`flare` varies from 0 for a straight wall to 1 for a quadratic flare.
At axial fraction u from throat to mouth, the transverse fraction of travel
along each generator is `u (1 − flare + flare u)`. Offset, splay and flare
default to zero. The STL contains the closed acoustic surface, including
each driven disk. It omits flanges, mounting holes and mechanical clearances.

Override a study with `--spacing-mm 160,192`, `--freqs 600,900,1200`,
`--freqs 300:1200:12` (geometric), `--flat` (omit guides) or
`--edge-mm 18`. Use `--out DIR` to keep multiple reports. Rerunning into
the same directory replaces the report and reuses matching fields.

## Route signals after the acoustic solve

Drivers 0, 1 and 2 are left, right and optional third piston. Each route
combines signed linear gains on `M = (L+R)/2` and `S = (L−R)/2`.
Omitted gains and delays default to zero. Multiple routes into the same
driver add coherently. An undriven disk remains rigid.

```toml
[[mixes]]
name = "Band-limited Side"
routes = [
  { driver = 0, mid = 1, filters = [{ allpass_hz = 600 }] },
  { driver = 1, mid = 1, filters = [{ allpass_hz = 600 }] },
  { driver = 0, side = 1, filters = [{ highpass_hz = 600 }] },
  { driver = 1, side = -1, filters = [{ highpass_hz = 600 }], delay_ms = 0.1 },
]
```

The frequency-domain model uses `exp(+iωt)`. A delay multiplies a route
by `exp(−iωτ)`. The filter list cascades analogue fourth-order Linkwitz–Riley
`lowpass_hz` and `highpass_hz` sections, including their phase.
`allpass_hz` is the complex sum of a complementary pair. Filter frequencies
span 10–40000 Hz and delays span 0–20 ms. These are acoustic targets.
Doubling a gain doubles the required volume velocity for that route.

The BEM prescribes 1 L/s RMS per unit drive, distributed uniformly over
the meshed area of each piston. For transfers hᵢ and complex route weights
mᵢ, sᵢ, compute `P_M = Σ hᵢ mᵢ` and `P_S = Σ hᵢ sᵢ`. Hard-left and hard-right
pressures are `(P_M ± P_S)/2`. Equal-power, uncorrelated unit L/R inputs
give RMS pressure `sqrt((|P_M|² + |P_S|²)/2)`. The plots reference the sum
of the two raw on-axis transfer magnitudes at the same frequency and radius.

## Read the results

`study.json` includes the effective inputs, model, mesh statistics, skipped
layouts, first-null predictions and rankings. Complex numbers use
`[real, imaginary]`. Indices are zero-based.

```text
geometries[g].pressure[distance][frequency][angle][driver]  Pa per 1 L/s RMS
geometries[g].probe_pressure[frequency][probe][driver]      same units, if requested
mixes[m].weights[frequency][driver][0 or 1]                 Mid or Side gain
```

`--csv` writes `responses.csv` with complex Mid and Side pressure, independent
RMS pressure, right-minus-left Mid phase and Mid cancellation loss on the arcs.
Undefined phase or loss is blank. Geometry and mix indices refer to the
original JSON order, independent of table sorting. `--stl` writes
`geometry-<index>.stl` in mm.

| Metric in dB | Calculation within the sector |
|---|---|
| Spread | Peak minus nearest-rank 10th-percentile Mid level per cut, averaged equally over frequencies and radii. Smaller ranks first. |
| Worst drop | Largest peak-to-minimum Mid difference on any cut. Sensitive to grid resolution. |
| Peak loss | Maximum `20 log10(Σ abs(hᵢ mᵢ) / abs(P_M))`. This isolates destructive interference from common directivity loss. |
| Side / Mid | `10 log10(Σ abs(P_S)² / Σ abs(P_M)²)` across samples. Can increase simply because Mid cancels. |
| Mid SPL | Pooled RMS Mid level re 20 µPa at the prescribed flows. |

Drops and losses are capped at 120 dB. A silent Mid cut invalidates the
spread ranking. Compare the same grids and check the individual levels.
These results describe a linear direct field. Perceived width, real driver
sensitivity, breakup, distortion, room reflections and available headroom
require additional information. Use [box bem](enclosure-headless.md) for
the existing enclosure and driver workflow.

## Check numerical and measurement agreement

The default solver uses the full rigid exterior, f64 quadrature and f32
matrix storage. `--precision f64` increases matrix precision. On exactly
mirrored meshes `--parity` factors the even and odd blocks separately.
Both methods keep independent source fields. Ordinary X image symmetry
would suppress the odd field. See the [solver notes](../crates/horn-bem/README.md).

Each frequency has a separate cache entry under `fields/`, keyed by the
tagged mesh, observers, fluid, solver options, normalisation and the solver
Git commit. The BEM report records this commit in `study.json` as
`solver_revision`. Upgrading the solver invalidates old transfers automatically.
Changing DSP, ranking sector or adding frequencies reuses matching transfers.
A dense f32 matrix takes about 8 N² bytes for N triangles, plus scratch
space. Parity halves matrix storage. The command limits concurrent solves
using estimated physical memory. Use `-j 2` to limit the worker threads.

A warning flags fewer than six longest edges per wavelength. Check mesh,
angular and frequency convergence, particularly near narrow notches.
For example, compare the single-frequency control above against this finer run.

```sh
target/release/horn-cli box stereo specs/stereo-pair.toml --flat --spacing-mm 245 \
  --freqs 1400 --edge-mm 18 --precision f64 --parity --csv --out runs/stereo/refined
```

For a bench comparison, keep the microphone, timing reference, gain and gate
fixed. Measure each source separately, then both together with equal and
opposite polarity in turn. Compare the simultaneous recordings with the
complex sum and difference of the separate measurements before adding
filters. Independently aligning impulse peaks erases the relative delays
that create the nulls. Take finer angular samples around each dip.
