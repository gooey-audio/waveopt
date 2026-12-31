# Independent sources on one exterior

Use the local Python Studio server and build the native CLI from the same checkout.

```sh
cargo build --release --locked -p horn-bem -p horn-cli
(cd web && npm run build)
export PYTHONPATH=python
python -m waveopt_studio serve --no-solver
```

The native BEM executable runs on demand. The hosted browser solver does not provide this workflow.

## Analyze a model

1. Choose **Import mesh** and set the units and the mouth direction. For crossing entries select **Free-standing**, mark the outer rims of the bores, and check the firing directions. A baffle keeps only the part visible from the front. Existing moving surfaces can also be selected.
2. Mark at least two locations. **Drive each mark independently** opens Analyze with one drive per mark. Uncheck it for the original in-phase source. The automatic throat path is unchanged.
3. Inspect the coloured surfaces and normal arrows. The source IDs use the survey's hole or surface index. A new triangulation can change them. Preserve physical IDs explicitly when generating design families.
4. Set the frequencies and solve. The **Screen**, **Quick** and **Fine** choices specify nominal body edges. Actual edges depend on curvature, feature preservation and source size. Inspect the count and longest edge before solving. Changing tiers builds a new mesh.
5. Edit surface speed, gain, phase, delay, polarity or mute. Solo temporarily overrides mutes. Use the A/B selectors for unit-drive contrast or power comparisons. These comparisons are independent of the coherent mix. Select a sonogram column to inspect an angle cut. Angular samples are 1° apart. Frequency columns are equally spaced by sample.
6. Download **Case + mesh** and unzip the pair. Open both files together in **Import mesh** to analyze the exact simulation mesh. **Drives** saves the effective program, including any solo override. Use **Load drives** to restore the program or a candidate from a search. **Complex fields** saves the program, all unit responses, loading matrices, axes and numerical diagnostics.

For a generated design, use `waveopt_studio.case.save_case` with a closed, outward-wound `LabelledMesh` in mm. Supply a dictionary mapping stable excitation IDs to lists of physical surface names. Several surfaces can share one excitation. Leave every rigid surface out of that dictionary. Set `symmetry="off"`, the observation origin in mesh coordinates and perpendicular `front` and `up` axes. Studio uses this pair as supplied. For raw STL imports a separate `independent: true` flag in the source JSON preserves mark order, and `waveopt_studio.multi_source.marked_case(ref_id, path, tier)` exports the remeshed pair. Its default observation origin is the normalized XY centre on the frontmost Z plane. Edit the case observation for another axis.

## Reproduce and search

The tiny two-excitation fixture below exercises grouping and software plumbing. Its 12 triangles are unsuitable for acoustic conclusions.

```sh
export PYTHONPATH=python OPENBLAS_NUM_THREADS=1
python -m waveopt_studio.exterior python/tests/fixtures/msh/tagged_box.waveopt \
    --hz 500 2600 --verify --out fields.json
printf '%s\n' '{"hf":{},"mid":{"gain":-3,"phaseDeg":45,"delayMs":0.1}}' > drives.json
python -m waveopt_studio.exterior fields.json --drives drives.json --out remix.json
python examples/sweep_excitations.py fields.json --pair hf mid \
    --gain -3 0 --delay-ms 0 0.05 0.1 --phase 0 180 > sweep.jsonl
```

Pass several generated `.waveopt` files and `--hz 500 2600` to the sweep to compare geometries. It performs one basis solve per uncached mesh and frequency. Saved fields work offline. Each JSONL row records the mesh hash, frequency, drive parameters, absolute 2 m centre level, and peak, dip, dip angle and span over ±45° horizontal and ±30° vertical. Compare these against the baseline at equal input before selecting an objective. An all-muted mix also has zero span.

For a custom search, initialize `Mixer(fields)` once per geometry, then iterate `mixer.combine(drives)` for each candidate. Each iteration yields Hz, complex source velocities, pressure indexed by distance, plane and angle, and integrated complex forces. `metrics(pressure, distance_index=0)` computes the window statistics. The distances are 2, 1.1 and 2.5 m, in that order. Planes are horizontal and vertical relative to the case frame. Positive angles point right or up.

## Physics and limits

- The time convention is exp(+iωt). Each unit column drives one excitation at 1 m/s along local outward normals. On a curved surface the arrow shows a representative direction. A muted patch is rigid. No electrical transfer, diaphragm loading, coupled rear volume, port flow model or room is inferred.
- Drive keys are excitation IDs. An omitted program defaults to all +1 m/s. In an explicit program, omitted IDs are silent. Optional keys are `input` as [real, imaginary] m/s, `gain` in dB, `phaseDeg`, `delayMs`, `inverted`, `muted` and `filter` mapping exact frequencies in Hz to complex pairs. Missing filter points have unity gain. The velocity multiplier is polarity × 10^(gain/20) × exp(i phase − i 2π f delay) × filter. Geometry already includes propagation delay.
- Fields use [real, imaginary] pairs. Pressure columns are Pa per (m/s). Integrated force matrices are N per (m/s), indexed by receiving excitation then driven excitation. Grouped surfaces are summed on both axes. The unsymmetrized acoustic impedance is force divided by the product of both moving areas. Reciprocity error is a diagnostic. Levels use 1 Pa as a common reference with a −240 dB plotting floor.
- The native solver shares assembly and LU across source columns. Studio blocks a single complex128 matrix above 1024 decimal MB. The CLI accepts an explicit `--matrix-mb` budget. Actual RAM includes additional work arrays. The cap does not certify a safe total working set.
- Direct verification compares pressure and integrated forces for a nonuniform complex mix to an independent solve with a peak-relative tolerance of 10⁻⁵. This tests superposition only. Recheck areas, edge lengths, reciprocity, window levels and notch drift on independently refined meshes before interpreting cancellations. Remeshing rejects lost or overlapping marks and area errors of 10% or more.
