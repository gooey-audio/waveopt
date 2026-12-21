# Multi-source exterior BEM

Open **Multi-source ↗** in local Studio, or go to `/exterior.html`. Start on
**015cd · Smoke** and press **Solve basis**. Select a frequency, distance and
plane, then try HF left, right, sum, difference, woofer and custom mix.
Drag to orbit, scroll to zoom and use **See through** for the two recessed
disks. **Solo** sets one patch to 1 m/s and all others to zero. Every column
uses the same closed exterior. Every muted surface is rigid.

The two ports are passive outlets. **Ports · 1 L/s total** assigns half the
volume flow to each disk and divides each half by its own measured area.
This is a test input. No internal duct, rear volume, driver, amplifier,
crossover, room or termination model is fitted. The two HF drivers have
separate physical identities even when swapping their program drives.

## Read the coverage map

Each column is a solved frequency, ordered from low to high with equal width
per sample. The horizontal spacing follows sample count, not Hz. The map
shows no interpolated frequencies. Positive angles are above the centre line.
Hover or tap for the exact sample and click a column to select its curve.
Switch between the listening window, front hemisphere and full orbit.

**Level** uses one colour scale across the sweep with a 50 dB display range
ending at the peak rounded up to 5 dB. The scale follows changes in the mix,
plane and distance. **Relative to centre** subtracts each column's axis level.
Check absolute level whenever a centre null makes the relative plot look broad.
Signed level and contrast maps saturate at ±24 dB. Readouts remain unclipped.

## Reproduce

From a checkout with the Studio Python dependencies installed, run

```sh
cargo build --release --locked -p horn-bem
export PYTHONPATH=python
export WAVEOPT_HORN_BEM="${CARGO_TARGET_DIR:-target}/release/horn-bem"
python3 examples/framed/verify.py --solver "$WAVEOPT_HORN_BEM"
python3 -m waveopt_studio.exterior examples/framed/smoke/015cd-framed.stl \
  --hz 500 2600 --verify --out fields.json
python3 examples/framed/screen.py
```

The supplied verifier checks both original STL streams, runs independent
columns on Smoke and compares with the seven reference observers. The
second command with a solver uses one LU per frequency via
`horn-bem --basis-tags 10,20,21,101,102`. With this option omit prescribed
velocities and use symmetry Off. Output has one line per tag in argument
order within each frequency. The independent simultaneous check uses a
separate assembly. The local Studio page uses only the native solver.
Run `scripts/studio.sh` with the usual [Studio setup](studio.md).

The screen writes `runs/framed/sum.case.json` and `runs/framed/screen.csv`.
It solves 77 frequencies on Smoke, including 25 Hz steps from 4 to 5.5 kHz,
then repeats seven frequencies at two finer edge limits. Budget several
minutes on a two-core machine. To run individual checks use `--edge-mm 68`
or `--edge-mm 55`. Bisection splits shared edges on both adjacent triangles
and carries parent tags onto children. This preserves the original polygonal
surface. It cannot restore curvature absent from the STL.

**Save case** embeds the original STL, map, mesh limit, observation origin,
frequencies and drive settings. **Open case** then **Solve basis** reuses
matching rows in `runs/cache/exterior`. The key includes raw STL and tagged
mesh hashes, sources, edge limit, binary hash, environment, precision,
symmetry, observation grid and frequency. Drive edits mix in memory.
A drive can include a complex `filter` keyed by frequency in Hz in the saved
JSON, e.g. `"filter":{"2600":[0.5,-0.5]}`. Missing entries have unit transfer.
The custom preset is the verifier's deliberately nonphysical mix.

## Import and units

Select the binary STL and corresponding source map together. Use the
[framed map](../examples/framed/015cd-framed.sources.json) as a template.
The SHA-256, units, front direction and triangle count must match. Groups
use unique IDs and numeric tags with contiguous zero-based start and count.
Each facet must have exactly one owner. Source disks require centre,
normal, radius and area. The optional role defaults to the ID prefix on
source groups. Rigid groups omit disk metadata. Tags are assigned before
exact welding. Body winding, edge closure, connectivity, planarity, normals,
centres and areas are checked again after refinement. No repair or cutters
are applied. The optional original isolated edge STL uses its own digest
and explicit index lists in `sources.json`. Only that body gets a −80 mm
Z translation. Load each body separately.

Framed geometry stays in mm with zero adapter depth. Physical depth is
320 mm. The Rust adapter converts vertices once to metres. Observers are in
metres, centred on the mouth by default, adjustable with `--origin-mm X Y Z`.
Angles are −180° through +180° by 1° in XZ and YZ at 2, 1.1 and 2.5 m.
Zero is +Z. Positive angles turn toward +X or +Y.

**Export complex JSON** keeps real and imaginary pairs. Use
`settings.sources` for the order of all patch dimensions. Each frequency row
has the following fields.

| Field | Axes and convention |
|---|---|
| pressure_pa_per_m_s | Drive, distance, plane, angle, complex pair. All samples including the axis use Pa per (m/s). Divide column j by area j for Pa per (m³/s). |
| force_n_per_m_s | Receiving patch, drive, complex pair. Includes inactive surfaces. |
| za_pa_s_m3 | Same axes. Each force divided by both areas, without symmetrization. |
| reciprocity_relative | Pairwise absolute difference of transposed entries divided by the larger magnitude, floored at 10⁻¹² of global peak. |
| mix_pa | Browser selected coherent pressure by distance, plane and angle. CLI mixes_pa contains sum, difference and custom. |

The convention is exp(+iωt), ρ = 1.21 kg/m³, c = 343 m/s. Gain multiplies
amplitude by 10^(dB/20), delay contributes exp(−i2πfτ), and inversion
multiplies by −1. Geometry already supplies propagation delay. The HF
presets use (1,1) and (1,−1) without normalization. The unit HF contrast plot
uses 20 log10(|L|/|R|). The stereo plot takes E[L R*] for unit input powers,
with zero coherence giving the sum of powers. These diagnostics are
independent of the coherent drive table. Levels are dB re 1 Pa, floored at
−240 dB for display. Phase at a null is undefined. No SPL or binaural
perception is inferred.

## What survived the initial screen

Simulated, free space, 2 m. The table uses the two HF disks at +1 m/s each.
The last column is signed unit-column contrast at +45°. Positive means
the physical left disk produces higher pressure there.

| Facets | Hz | Centre dB re 1 Pa | +45° minus centre dB | L/R dB at +45° |
|---:|---:|---:|---:|---:|
| 3,246 | 2,600 | 13.37 | −5.43 | +1.70 |
| 3,830 | 2,600 | 13.28 | −5.35 | +1.60 |
| 3,948 | 2,600 | 13.01 | −5.08 | +1.64 |
| 3,246 | 4,700 | −6.60 | +17.53 | +14.20 |
| 3,830 | 4,700 | −4.80 | +15.75 | +14.04 |
| 3,948 | 4,700 | −6.07 | +16.90 | +14.69 |

At 43 Hz on Smoke, the woofer alone gives −7.31 dB re 1 Pa on axis and
one port gives −31.73 dB at the same prescribed 1 m/s. Their real velocity
ratio is unknown. At 2.6 kHz the sum gains about 6 dB at centre over one
disk. The difference is 49.6 dB below the sum on axis on Smoke and about
93 dB below on the last mesh. Treat this as a null sensitive to mesh symmetry.
The last two meshes differ by at most 0.28 dB horizontally and 0.49 dB
vertically for the 2.6 kHz sum at 2 m. At
4.7 kHz the stronger channel contrast comes with severe spatial variation.
All three meshes place the local centre minimum at 4,650 Hz on the 25 Hz
grid (zero sampled drift). On the original smoke mesh the +45° excess there
is 25.16, 20.71 and 20.00 dB at 1.1, 2 and 2.5 m. The final two meshes
differ by 1.90 dB on axis at 2 m and up to 4.29 dB in the vertical window. Avoid boosting this dip or optimizing the
ridge on this evidence.

The smoke meshes have longest edges of about 76, 68 and 55 mm. These two
refinements mainly change the cabinet and woofer. At 4.7 kHz even the
finest has only about 1.3 elements per wavelength on its longest edge.
One F64 matrix takes 169, 235 and 249 MB respectively before copies and LU.
Worst pairwise reciprocity residuals at 4.7 kHz are 72%, 82% and 69%.
Despite peak-referenced direct mixing errors below 3×10⁻¹⁵ at 500 and
2,600 Hz, acoustic convergence remains unproven. The full 34,838-face
asset has a 25 mm maximum edge and requires 19.4 GB for one matrix. The
default 512 MB single-matrix guard leaves it preview-only. The CLI exposes
`--matrix-mb` for provisioned machines.

For an HF accuracy study start with at least six elements per wavelength
(about 12 mm at 4.7 kHz), including throat lips, saddle and port disks.
Refine twice more. Require less than 0.5 dB change across both listening
windows away from nulls and less than 2% notch drift. The CSV reports
the maximum absolute level change including nulls. No band is certified.

## Vercel PR review

On Vercel preview deployments, sign in to Studio with the verified owner
account used for the private acoustic field preview. Only this account sees
the link or can load the page, its assets and the recorded fields. Other
accounts and signed-out requests receive a 404, including when authentication
is unavailable. Production builds omit the page and its data. Local Studio
remains available on a trusted development machine.

Preview builds bundle both
meshes and nine previously solved smoke frequencies. Drive controls, plots
and complex export run in the browser. Native solves and imports still
require local Studio.
Regenerate it with `PYTHONPATH=python python3 examples/framed/preview.py`
after building the native solver. Test the preview from `web/` with
`node tests/exterior_preview.mjs` after the preview build.
