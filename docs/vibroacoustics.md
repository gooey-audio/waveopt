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
for these lands with the Physics tab. Results are schema `version: 3`: version 2
(a superset of version 1 with per-panel energies, a u16 velocity field and a
display mesh) plus every driver slot and port (see [Several drivers and
ports](#several-drivers-and-ports)) and `basket_force_n`. Single-driver numbers
are unchanged from version 2.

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

## Several drivers and ports

Every driver slot in `drivers` (up to 4) gets its own round cutout on the baffle
(effective piston area, tag 10 for slot 0 and 30 + k for slot k), its own rim
mount carrying `driver_mass_kg` (the value is per driver) and its own basket
reaction. Every entry of the port row (`port_spots()`, up to 4 ports or passive
radiators, tags 20 + j) gets its own opening on the front or rear panel; the
openings split the lumped port branch equally (admittance `Y_p/M` each). The
output lists each driver's complex RMS basket force per frequency in
`basket_force_n` (`[driver][frequency][re, im]`, N) and the total cone volume
velocity in `cone_volume_velocity`.

- **Uniform** pressure takes any wiring. The box pressure is the lumped node's;
  for a single slot the basket force is `f0 + R·Ud` as before, and with several
  each basket is `−s·Bl·i + (Rms + 1/(jω Cms))·u` from that slot's own coil
  current and cone velocity in the lumped network (`coupling.drivers[k].current`
  in the `horn-lem` response), which stays exact with series wiring or a source
  resistance. Extra cavity sources (`cavity_source`) need `coupled` pressure when
  there are several drivers.
- **Coupled** pressure averages the cavity modes over every cone and port
  opening, one source column each. It treats every cone as its own driver, which
  is exact for parallel wiring with `sim.rg = 0`; with series wiring or a source
  resistance and several drivers the check refuses it with a clear message (use
  `uniform`). For a single slot and one port the columns and the arithmetic are the
  single-driver ones.

`horn-cli box vibration --check` reports more than 4 drivers or 4 ports.

## Bracing as a search knob

The [enclosure search](enclosure-search.md) varies the bracing and screens every
design with the structural metric below. `python/waveopt_studio/bracing.py` turns
a search's `{kind, count, section_mm}` into `structure.braces` /
`structure.shelves`:

| kind | members | position |
|---|---|---|
| `ties_x` | `count` square ties, left to right, `section_mm` square | `u = k/(count+1)` up the height, `v = 0.5` (half depth) |
| `ties_z` | `count` square ties, baffle to rear, `section_mm` square | `u = 0.5` (centre line), `v = k/(count+1)` up the height |
| `shelves_y` | `count` 18 mm shelves with a centred 0.6 × 0.6 window | `position = k/(count+1)` up the height |

`ties_z` and `shelves_y` meet the baffle, so a layout whose ends land in a driver
or port opening fails the check (the search counts the design invalid).

`displacement_l()` is analytic: `count·s²·span` for ties (horn-fem's
`brace_volume_l` exactly) and `count·18 mm·w·d·(1 − 0.36)` for shelves (horn-fem
steps the window on its mesh). Driver displacement is each slot's
`displacement_l`, or 0.005 L per cm² of Sd when it gives none (a convention:
about 0.6 L for a 7" woofer; use the datasheet value when you have it).

**One volume rule.** `bracing.apply(design, bracing)` sets `box.displacement` to
drivers + braces and then runs `enclosure_sync`, so `box.vb` already excludes
them. horn-fem uses the entered `vb` as it is, so nothing is counted twice, and
applying twice gives the same design. With no braces a design without
`structure` gets none.

**Structural metric.** `vibroacoustics.structural_metric(design)` runs horn-fem
with `SEARCH_STRUCTURE` (divisions 10, modes 48, uniform, 60–1000 Hz, 24
frequencies, no radiation, no unbraced comparison, no velocity field) over the
design's own braces and materials, and returns

`panel_rad_rel_db = 10·log10(⟨radiated_power_proxy_w⟩ / ⟨P_direct⟩)` over
100–1000 Hz, with `P_direct = p²·2πr²/(ρc)` from the lumped `spl` at
`sim.distance` (solved in half space on the same frequencies), i.e. the
half-space power of the lumped monopole, `ρω²|U|²/(2πc)`. ⟨·⟩ is the mean over
the sweep frequencies in the band, both edges included (to a relative 1e-9, so
the 24-point sweep's last sample, an ulp above 1000 Hz, counts: 19 samples from
100 to 1000 Hz, listed in `band_frequencies_hz`). Lower is better; the scorer's `structure` term
is `ramp(panel_rad_rel_db, −30, −12)`. `wall_rad_rel_db` gives the same ratio per
wall (they sum to the total).

What it shows on the presets (24 frequencies, about 0.4 s per run, 1 400 DOF):

| preset | unbraced | 2 × 30 mm `ties_x` | left/right wall alone |
|---|---|---|---|
| Vented 20 L | −23.3 dB | −23.7 dB | −38.0 → −56.9 dB |
| Closed 10 L | −27.1 dB | −27.1 dB | −49.7 → −63.0 dB |
| PR sub | −9.6 dB | −9.6 dB | −42.9 → −60.4 dB |
| 2 × RS180 vented | −20.3 dB | −20.5 dB | −35.5 → −51.7 dB |

The baffle dominates: in uniform pressure it carries the basket reaction of every
driver, and no brace layout here joins it to anything stiff, so ties quieten the
walls they join by 13–19 dB but move the total by a few tenths of a dB. The
proxy `ρc·Σ A|v|²` assumes a radiation efficiency of 1, which overstates panels
below their coincidence frequency (most of all on a large, heavily loaded baffle
such as the PR sub's), so read the figure as an upper bound for comparing
layouts of one cabinet. 24 samples can fall between narrow panel resonances:
on the layouts tried, 96 frequencies moved the figure by 0.3–3.1 dB (either way),
more than the ties change it, so compare layouts at the same sampling.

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
Up to four drivers and four ports or passive radiators are supported; `coupled`
pressure with several drivers needs parallel wiring and `sim.rg = 0`. Uploaded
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
arrays (`[real, imaginary]`) and `coupling` circuit coefficients (per driver slot in
`coupling.drivers`, including each slot's complex coil current `current`). The BEM CLI adds
`element_velocities_by_frequency`: `[frequency][triangle][real, imaginary]`.
It is mutually exclusive with constant `element_velocities`; existing callers
remain compatible. BEAT explicitly rejects per-element frequency velocities.

```sh
cargo test -p horn-lem -p horn-bem
cargo test --release -p horn-fem
python/.venv/bin/pytest python/tests/test_vibroacoustics.py python/tests/test_vibro_reference.py python/tests/test_fem_parity.py python/tests/test_bracing.py
cd web
npm run wasm && npm run build
node tests/vibration_smoke.mjs http://127.0.0.1:8765/studio
```

Tests cover analytical thin-plate convergence, mass normalization, static brace
compliance, the rigid-wall circuit limit for sealed/vented/PR boxes, reciprocal
pressure coupling, voltage scaling, closed-mesh radiation mapping, validation,
caching and cancellation. For several drivers and ports: two identical drivers
(parallel or series) in twice the box carry the single driver's basket force
each, the coupled rigid-wall limit with two cones and two ports matches the
lumped circuit, two-port and two-radiator designs build and solve, and the
single-driver curves match frozen version-2 output (`fixtures/vibration_v2.json`).
`test_bracing.py` covers the layouts, the displacement arithmetic, the one
volume rule and the metric (braced below unbraced). UI checks cover brace edits, coupled BEM, mode maps,
stale-result handling, undo and shared-URL persistence.

Background: [B&W cabinet vibration study](https://www.comsol.jp/paper/download/199487/cobianchi_paper.pdf),
[DTU stiffened-panel research](https://orbit.dtu.dk/en/publications/modeling-structural-acoustic-properties-of-loudspeaker-cabinets/),
[COMSOL coupled loudspeaker example](https://www.comsol.com/model/vibroacoustic-loudspeaker-simulation-multiphysics-with-bem-fem-55881).
