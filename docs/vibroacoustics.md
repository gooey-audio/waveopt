# Cabinet vibration and brace comparisons

The enclosure **Cabinet vibration** card runs structural analysis for rectangular
parametric cabinets. Add tie braces, set material properties and panel supports,
then choose **Analyze vibration**. Results include eigenfrequencies, signed normalized
mode maps, area-averaged RMS panel velocity, maximum peak displacement, brace mass
and displaced volume. Optional unbraced comparisons hold **entered net air volume**
fixed. Update that volume yourself when assessing different amounts of wood inside.

**Uniform** pressure uses the existing lumped box pressure and driver basket reaction
as prescribed loads. **Coupled** pressure solves cavity modes, wall motion and the
driver/port/passive-radiator circuit together. **Calculate wall-only SPL** sends the
wall velocities into the native BEM solver (`cargo build --release -p horn-bem`).
The existing rigid-cabinet radiation card and cone/port results remain separate.

The solver is the Rust crate `horn-fem`, run by the server through
`horn-cli box vibration [--progress] [--check]` (and, next, in the browser via
`horn-fem-wasm`). It also accepts per-wall thickness/material/grain
(`structure.panels`), orthotropic plates and material presets
(`horn-cli box materials`, `GET /api/materials`), extra force/motor excitations
(`structure.excitations`) and shelf/window braces (`structure.shelves`); the UI
for these lands with the Physics tab. Results are schema `version: 2`, a superset
of version 1 with per-panel energies, a u16 velocity field and a display mesh.

## Settings

The optional top-level `structure` object persists in saved/shared designs. Older
designs use defaults. Example (all fields are optional):

```json
{
  "structure": {
    "material": {
      "young_pa": 3000000000, "poisson": 0.3,
      "density_kg_m3": 750, "loss_factor": 0.04
    },
    "support": "clamped",
    "edge_rotation_stiffness": 1000,
    "driver_mass_kg": 1.5,
    "braces": [
      {"axis": "x", "u": 0.4, "v": 0.5, "width_mm": 25,
       "depth_mm": 25, "joint_stiffness_n_m": 100000000}
    ],
    "divisions": 16, "modes": 64,
    "pressure": "coupled", "cavity_order": 3, "cavity_loss_factor": 0.04,
    "f_min": 20, "f_max": 1000, "n_freqs": 64,
    "radiation": false, "compare_unbraced": true
  }
}
```

`axis: x` joins left/right panels (`u`: height, `v`: depth); `y` joins bottom/top
(`u`: width, `v`: depth); `z` joins front/rear (`u`: width, `v`: height). Fractions
start at the left, bottom or rear of the interior. Width/depth describe the bar
cross-section along `u`/`v`. Braces use the panel material and have two compliant
end joints in series with their axial stiffness. They attach through bilinear FE
interpolation, not nearest-node snapping. Parallel overlapping braces and endpoints
in meshed openings are rejected; keep braces clear of other braces, the driver
motor and unmodelled port ducts.

Supports are `clamped`, `simply_supported`, or `elastic`. All restrain transverse
edge translation; `elastic` adds edge rotation springs in N·m/rad/m. These represent
panel edges, **not cabinet feet or floor supports**. Material defaults and stationary
basket/magnet mass are illustrative, not measured data. Wall thickness comes from
`cabinet.wall`.

## Numerical model

`plate_fem.py` uses rectangular four-node Mindlin plates with edge-tied transverse
shear (MITC4), 2×2 quadrature, consistent translational/rotary mass and three DOFs
per node. Cells whose centres lie inside effective radiator apertures are removed.
Basket mass and load are distributed around the front opening. Sparse generalized
eigenvectors are mass-normalized. The reduced harmonic stiffness is
`D_s = diag(ω_mode² (1 + jη) − ω²)`, with material loss factor η.

`horn-fem` (`crates/horn-fem/src/cavity.rs`; Python reference `vibro_reference.py`) uses normalized cosine modes for a rectangular air cavity.
With outward volume flows `Q`, wall modal coordinates `q`, cavity pressure `p`,
source projection `A`, and pressure/wall coupling `B`, it solves
`p = T (A Q + jω B q)` and `Q = Q_free + Y Aᵀ p` simultaneously with the
structural equation. The uniform term `T_0 = −Z_box` preserves the lumped
compliance/absorption branch. Higher modes use damped Helmholtz impedances.
Geometry determines cavity wavelengths; entered effective volume sets compliance
normalization. Leakage acts on the uniform mode. `cavity_order: 0` retains only
the uniform mode, including wall feedback.

Basket loading is `−Bl I + (Rms + 1/(jω Cms)) u`, including motor and suspension
reactions. Driver motion retains a fixed-basket approximation; changes to its
suspension reference due to basket motion are omitted. Existing Mms/port end
corrections remain in the circuit. All quantities use RMS `exp(+jωt)` phasors;
reported peak displacement/acceleration include √2.

The exterior BEM mesh is a closed square-edged box with welded shared edges.
Wall velocities are interpolated at triangle centroids; radiator caps are stationary
for **wall-only** radiation. SPL is on-axis in free space at `sim.distance` and
`sim.voltage`, independent of the lumped 2π/4π display setting. Exterior radiation
loading is not fed back into the structure. Wall SPL is neither total SPL nor an
audibility prediction.

## Limits and validation

This is a panel-bending model. It excludes whole-cabinet rocking, flexible corner
translation, in-plane shell motion, orthotropic plywood, brace bending, window
braces, internal partitions and brace acoustic scattering. Rounded edges are
approximated as square. The driver aperture uses Sd rather than a measured cutout.
One driver and at most one port or passive radiator are supported. Uploaded
cabinets and infinite baffles are rejected. Added brace mass/stiffness can move
or reorder modes and can increase individual vibration peaks.

Repeat with more elements, retained modes, cavity modes and frequency samples.
Narrow peaks can fall between samples: compare curves and modal frequencies,
not just the largest sampled value. Notes flag insufficient retained-mode
bandwidth and substantial geometric/entered-volume mismatch. Validate material
damping, joints and panel response with accelerometers or laser vibrometry before
treating numerical results as a prediction of a finished cabinet.

## API and tests

`POST /api/box/vibration` accepts `{"design": ...}` and returns the existing job
summary. Follow `/api/jobs/{id}/events` (or poll) and cancel with
`DELETE /api/jobs/{id}`. Jobs run on a separate structural queue and cache the full
design/settings with the solver version, independently of rigid radiation caches.
`analysis.kind` is `vibroacoustic`; `variants.braced` and optional
`variants.unbraced` contain frequency arrays, response metrics, mode maps and notes.
The downloadable JSON includes the input design and normalized settings.

The lumped response adds complex RMS `box_pressure_pa` and `current_complex_a`
arrays (`[real, imaginary]`) and `coupling` circuit coefficients. The BEM CLI adds
`element_velocities_by_frequency`: `[frequency][triangle][real, imaginary]`.
It is mutually exclusive with constant `element_velocities`; existing callers
remain compatible. BEAT explicitly rejects per-element frequency velocities.

```sh
cargo test -p horn-lem -p horn-bem
cargo test --release -p horn-fem
python/.venv/bin/pytest python/tests/test_vibroacoustics.py python/tests/test_vibro_reference.py python/tests/test_fem_parity.py
cd web
npm run wasm && npm run build
node tests/vibration_smoke.mjs http://127.0.0.1:8765/studio
```

Tests cover analytical thin-plate convergence, mass normalization, static brace
compliance, the rigid-wall circuit limit for sealed/vented/PR boxes, reciprocal
pressure coupling, voltage scaling, closed-mesh radiation mapping, validation,
caching and cancellation. UI checks cover brace edits, coupled BEM, mode maps,
stale-result handling, undo and shared-URL persistence.

Background: [B&W cabinet vibration study](https://www.comsol.jp/paper/download/199487/cobianchi_paper.pdf),
[DTU stiffened-panel research](https://orbit.dtu.dk/en/publications/modeling-structural-acoustic-properties-of-loudspeaker-cabinets/),
[COMSOL coupled loudspeaker example](https://www.comsol.com/model/vibroacoustic-loudspeaker-simulation-multiphysics-with-bem-fem-55881).
