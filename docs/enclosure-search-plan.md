# Enclosure search plan (ebs)

This is the execution plan for an **enclosure search**. It covers N-driver modelling, pluggable scorers, a
nonlinearity proxy, bracing as a search knob, the search script and published findings. The work ships as ten
stacked PRs, `ebs/m01-driver-slots` to `ebs/m10-docs`, on top of the PR that adds this file (`ebs/m00-plan`).
Every milestone PR links back to its section here. Each section has a stable anchor (`#m00` … `#m10`) that
does not change if a heading is reworded. Approving the M0 PR is the sign-off on scope.

Contents: [Context](#context) · [Conventions](#conventions) · [Milestones](#milestones)
([M0](#m00) · [M1](#m01) · [M2](#m02) · [M3](#m03) · [M4](#m04) · [M5](#m05) · [M6](#m06) · [M7](#m07) ·
[M8](#m08) · [M9](#m09) · [M10](#m10)) · [Compute budget](#budget) · [Workflow usage](#workflow) ·
[End-to-end verification](#verification) · [Risks](#risks) · [Critical files](#critical-files)

<a id="context"></a>
## Context

The waveguide search (`scripts/search/waveguide_search.py` with `specs/wgs2.py` and `specs/wgs3.py`, see
[waveguide-search.md](waveguide-search.md)) varies parameters inside bounds, screens with BEM, runs a local
search, picks a Pareto set and publishes it. It has produced castable horns that sound good and look unusual.
The enclosure search brings the same way of working to **enclosures**. Its knobs are port length, size and
count; driver count and positions; cabinet dimensions; and bracing. It optimises for a flat or
psychoacoustically "pleasing" response, low distortion and good time-domain behaviour.

What exists today (verified 2026-11-08):

- `crates/horn-lem` is a lumped Thiele/Small model for one driver.
- There is a cabinet BEM job with cached radiation loads (`python/waveopt_studio/jobs.py`, `cabinet.py`).
- `crates/horn-fem` models panels and bracing, with one driver and one port only.
- `enclosure_metrics.analyze` returns **`score: None`**.

These are missing:

- multi-driver support (schema, circuit, BEM grouping, `RadiationTable`, FEM)
- a distortion model
- any time-domain output other than group delay
- a psychoacoustic metric
- a search script that isn't tied to waveguides: validity, objectives, tiers, export, thumbnails and the web
  explorer all assume a waveguide

Decisions taken on 2026-11-08:

- The first search target is **multi-driver**: 2 woofers, or 2.5-way.
- There are **two** pluggable scorers: Olive/Harman-style preference terms, and a target curve with weights.
- Distortion uses **generic Klippel-style Bl(x)/Cms(x)/Le(x)** curves scaled to Xmax.
- The work is delivered as **stacked PRs (`gh stack`)**, reviewed one after another.

<a id="conventions"></a>
## Conventions for every milestone PR

- **Branches and PRs.** `ebs/m00-plan ← ebs/m01-driver-slots ← … ← ebs/m10-docs`, stacked with
  `gh stack init` / `gh stack add` / `gh stack submit`. PR titles are `Enclosure search M<n>: <title>`, following
  PR #37 "Physics M1: …". PR body sections: Goal · Design decisions · What changed · Verification output · Out
  of scope · attribution footer.
- <a id="baseline"></a>**Baseline (green before and after):**
  - `cargo test --workspace`
  - `cargo clippy --workspace --all-targets -- -D warnings`
  - `cargo build --release -p horn-cli -p horn-bem`
  - `cargo build -p horn-wasm -p horn-fem-wasm --release --target wasm32-unknown-unknown`
  - `python/.venv/bin/python -m pytest python/tests -q -k "not beat and not runpod"`
  - `cd web && npm run typecheck && npx vitest run`

  `web/package.json` has no `typecheck` script on `main`. [M1](#m01) adds one (`"typecheck": "tsc --noEmit"`);
  until then, run `cd web && npx tsc --noEmit` instead. Either form needs the wasm-bindgen output in
  `web/src/pkg`, `pkg-bem` and `pkg-fem`, which `npm run wasm` writes. Where `wasm-bindgen` isn't installed,
  the PR reports the TS2307 "Cannot find module '…/pkg…'" errors and confirms that there are no others.
- <a id="compatibility-gate"></a>**Compatibility gate (M1–M6).** Every preset in
  `crates/horn-geometry/src/enclosure/presets.rs`, every `python/tests/fixtures/vibration/*.json` and everything
  in `examples/` must parse, validate and solve. Single-driver numbers stay the same to 1e-9 relative unless
  the PR says otherwise.
- **Cache keys.** A change to enclosure analysis bumps `jobs.METRICS_VERSION`. The waveguide `design_hash` of
  a preset must not move; add a test that checks it.
- <a id="reviewer-checklist"></a>**Reviewer checklist:**
  - old JSON still loads in wasm (`normalize_json`) and in the CLI
  - sign conventions are checked against a closed form
  - existing kinds get no silent weight or score changes
  - docs are updated in the same PR
  - every new equation has a known-answer test
  - no `unwrap` on user JSON
  - the PR reports the wasm size delta

<a id="milestones"></a>
## Milestones

<a id="m00"></a>
### M0: Exec plan doc

**Goal.** Add this file, `docs/enclosure-search-plan.md`. It holds the milestone list below (goals, files,
design, tests, out of scope), the conventions, the compute budget, the risks and the Workflow usage. It is
linked from the README.
**Files.** `docs/enclosure-search-plan.md`, `README.md` (link), `docs/enclosure.md` (pointer).
**Tests.** Docs only. Every `](#…)` link resolves to an `<a id>` in this file, and every repo path named for
an existing file exists. The baseline is unaffected.
**Out of scope.** Any code change.

<a id="m01"></a>
### M1: Driver slots (N-driver schema, sync/validate/fit, mesh preview, UI compatibility)

**Goal.** `EnclosureDesign` can describe several drivers, each with a position, polarity and filter, plus
the wiring between them. Old designs still load. Nothing solves N > 1 yet: studio, CLI, wasm and FEM keep
working on slot 0.

**Schema.**

```json
"drivers": [
  {"driver": {…Driver…}, "x": 0, "y": 180, "polarity": "normal", "filter": {"kind": "none"}, "displacement_l": null},
  {"driver": {…}, "x": 0, "y": -20, "polarity": "normal", "filter": {"kind": "lowpass", "fc": 300, "order": 2}}
],
"wiring": "parallel"
```

Types:

- `DriverSlot{driver, x, y, polarity: Normal|Inverted, filter, displacement_l}`
- `DriverFilter = None | Lowpass{fc, order} | SeriesInductor{l_mh, r_ohm}`, with `#[serde(tag="kind")]`
- `Wiring = Parallel|Series`
- `MAX_DRIVERS = 4`

The legacy `driver`, `cabinet.driver_x` and `cabinet.driver_y` fields stay as a **mirror of slot 0**.
`#[serde(from = "RawEnclosureDesign")]` turns a design with no `drivers` into one slot. `sync()` updates the
mirror after clamping, and serialisation writes both.

**Files.**

- `crates/horn-geometry/src/enclosure/design.rs`: the types and the upgrade; `validate_driver(prefix, …)` for
  each slot; filter ranges (fc 20–5000 Hz, order 1–4, inductor 0.05–50 mH); `series` plus a filter is an error;
  1..=4 slots.
- `derived.rs`: `clamp_positions`; `fit_problems` checks cone overlap for every pair, and every port against
  every cone with the existing `hits` closure; `sync` loops over slots.
- `crates/horn-mesh/src/cabinet_mesh.rs`: `radiator_spots` gives one cone per slot.
- `crates/horn-fem/src/cabinet.rs`: errors with "supports one driver" when `len > 1`.
- `crates/horn-lem/src/circuit.rs`: the same guard (M2 removes it).
- `crates/horn-cli/src/enclosure.rs`: new `box sync <design>`. The search needs sync outside wasm, and today
  CLI `solve` doesn't sync.
- `python/waveopt_studio/geometry.py`: `enclosure_sync()`.
- `cabinet.py`: `_slots()`; `radiators()` gives one cone per slot (tags still grouped).
- TypeScript:
  - `web/src/box_params.ts`: driver paths become `drivers.0.driver.*`.
  - `box_sketch.ts`: the cone handle moves `drivers.0.x/y`; other slots are read-only.
  - `main.ts`: the preset-clearing prefix (~L273) and the solve key (~L631).
  - `box_results.ts`: `radiationKey` includes slot positions and Sd.
- `web/package.json`: add `"typecheck": "tsc --noEmit"`, so the [baseline](#baseline) command exists.

**Tests.**

- cargo:
  - legacy JSON gives one slot with mirrored fields
  - round trip
  - overlap, off-baffle and clamp cases
  - series plus a filter is rejected
  - presets unchanged apart from the new keys
  - preview radiator count = slots + ports
- pytest:
  - `test_enclosure.py`: sync round trip, and `box check` is empty for every preset
  - `test_cabinet_mesh.py`: a two-slot stack gives two cone recesses of about Sd each
- `npm run typecheck` (the new script) and vitest; `node web/tests/box_smoke.mjs` by hand.

**Out of scope.** Solving N > 1, per-cone BEM, a multi-driver editing UI, N-driver FEM.

<a id="m02"></a>
### M2: horn-lem N-driver network and radiation matrix

**Goal.** `horn_lem::solve` handles N slots, with wiring, polarity, filters and full radiation coupling.
`RadiationTable` carries an N×N matrix, the CLI and wasm pass it through, and there is a `2 × RS180 vented`
preset.

**Design.** At each frequency the unknowns are `x = [u_1..u_N, i_1..i_N, U_p, V]`. A small complex Gaussian
elimination with partial pivoting solves them; it lives in a new `crates/horn-lem/src/linalg.rs` and handles at
most 10 unknowns. horn-lem has no linear algebra dependency and must stay small in wasm.

- Polarity `s_k = ±1` reverses the coil–cone coupling, so it multiplies `Bl_k` in both the back-EMF and the
  force term, in both wirings. Every current below is the one drawn from the amplifier, so `Zin = V/Σ i_k`
  (parallel) or `V/i` (series), and the power is `Re(V·conj(Σ i_k))`.
- Electrical side:
  - Parallel: `V = e − rg·Σ i_k`. Branch k: `H_k(jω)·V = Ze_k·i_k + s_k·Bl_k·u_k (+ (jωL_k+R_k) i_k)`, where
    `H_k` is a Butterworth lowpass of the given order (1 when there is no filter). A Lowpass is an ideal
    voltage transfer, so taking its branch's amp current as `i_k` is a documented convention.
  - Series: `i_k = i`, `e = rg·i + Σ(Ze_k·i + s_k·Bl_k·u_k)`.
- Cone k: `(Rms_k + jωM_k + 1/(jωCms_k)) u_k − s_k·Bl_k·i_k + Sd_k p_f,k − Sd_k p_b = 0`, with
  `p_f,k = Σ_l Za_kl Sd_l u_l + Za_kp U_p`.
- Box: `p_b = −(Σ Sd_l u_l + U_p)/Y`, `Y = 1/(Rab + 1/(jωCab)) + 1/Ral`.
- Port: `p_b = (Zp + Za_pp) U_p + Σ Za_pl Sd_l u_l`. Tabulated loads keep `map − map_outer`.
- `α = Σ Vas_k / Vb_eff`.
- `RadiationTable.matrix: Option<{names, za[i][j][f], h_axis[i][f]}>`:
  - Diagonals use the existing `interp_z` (Re ∝ f², Im ∝ f).
  - **Off-diagonals use plain complex log-f interpolation**, because mutual terms oscillate like sin(kd)/kd.
  - Reciprocity is averaged, with a note if the asymmetry is over 10 %.
  - A legacy table with N > 1 takes cone–port from `cone_port` and gives every cone pair (self and
    cone–cone) `za.cone`, with a note. The studio writes `za.cone` with every cone driven at once, so it is
    (Zs + (N−1)·Zm)/N for N identical in-phase cones, and this reading is exact for them. (The first
    version of this plan used `za.cone` as the self term with cone–cone 0, which halves the front load
    for two cones.)
- `LemResponse` gains:
  - `drivers: Vec<{spl, excursion_mm, current_a, power_w, ud}>`
  - `drivers_si`
  - `p_complex`
  - `p_bem: Option<Vec<Option<[f64;2]>>>`, the complex on-axis BEM pressure that M4 needs
  - `coupling.drivers`
  - `derived.n_drivers` and `sd_total_cm2`

  The legacy fields keep working: `ud` is the sum, `excursion_mm` the maximum over drivers at each frequency,
  `driver_si` is slot 0, and the `max_spl` limit is the minimum over drivers.

**Files.** `crates/horn-lem/src/{circuit,load,sweep,linalg}.rs`; `tests/closed_form.rs` and a new
`tests/multi_driver.rs`; `presets.rs` (`two_woofer_vented`); `web/src/lem.ts` types;
`crates/horn-fem/src/circuit.rs` reads `coupling.drivers[0]` (no change in behaviour).

**Tests.**

- N = 1 matches a frozen copy of today's closed form on all presets (≤ 1e-9).
- 2 identical drivers in parallel in 2·Vb: +6.02 dB, |Z| halved, same excursion.
- Series: same SPL, |Z| doubled.
- An inverted pair is ≥ 40 dB down below 200 Hz, in parallel and in series.
- An identical inverted pair in one closed box, with `rg = 0.5 Ω` and zero mutual terms: the box pressure
  cancels, so `Zin = (Ze + Bl²/Zm′)/2` in parallel and `2(Ze + Bl²/Zm′)` in series, where `Zm′` is one
  driver's `Rms + jωMms + 1/(jωCms)` plus its own radiation load `Sd²·Za_kk`. This catches a polarity sign
  that is missing from the amp current or from the series loop. (Putting `s_k` on `H_k·V` and summing the
  coil-frame currents gives `Σ i_k = 0`, so `|Zin| = ∞`; leaving it out of the series loop makes the inverted
  pair behave like a normal one.)
- LP2: −3.01 dB at fc, −12 dB/oct above.
- With a 1 mH series inductor the current matches `|e/(Ze+jωL)|`.
- A matrix table with piston self terms and zero mutuals equals the legacy table (N = 1).
- A legacy table with `za.cone = (Zs + Zm)/2` for two cones equals the matrix with self Zs and mutual Zm.
- Off-diagonal interpolation, its out-of-range rules and the reciprocity average have known-answer tests off
  the table grid.
- Validation errors.
- pytest: a 2-slot `box solve` returns 2 `drivers`.

**Out of scope.** Per-port groups, producing the matrix with BEM, UI.

<a id="m03"></a>
### M3: Cabinet BEM (one solve per cone, full coupling matrix, N-cone superposition)

**Goal.** `_run_enclosure` drives each cone on its own and builds `Za_ij`/`h_i` for all radiators (horn-bem
already returns `force_by_tag` per solve). It writes the `matrix` load and superposes all radiators on the
orbits.

**Files.**

- `python/waveopt_studio/cabinet.py`:
  - `_assign_tags`: parametric cones get tags `10+i`.
  - `_symmetric`: off when a separately driven cone is off x = 0.
  - `_cache_key`: unchanged for single-driver designs.
- `jobs.py`:
  - `_radiator_groups` becomes `cone0..coneN-1, port`.
  - `_radiation_load` builds `matrix`, the legacy table and `reciprocity_max_rel`.
  - `_analyze_enclosure` superposes `Σ ud_i h_i/A_i + up h_port/A_p` using `lem["drivers"][i]["ud"]`.
  - The "driven together" note goes for slot cones and stays for uploads.
  - `METRICS_VERSION = 7`.
  - New `TIERS["lf-screen"]` for search screening: 16 frequencies from 20 Hz to 1.5 kHz, 10° steps.
- `uploads.py`: `radiators[].driver_index` picks the slot.

The axis point stays on cone 0 (documented).

**As built.**

- Single-slot designs keep writing exactly the grouped table, with no `matrix`. A one-cone matrix would
  read `cone_port` with plain complex interpolation instead of `interp_z` and move single-driver numbers
  off the BEM grid. The load gains only `reciprocity_max_rel`.
- With several slots the grouped terms are those of all cones moving together
  (`Σ_kl A_k A_l Za_kl / A²` and area-weighted `h_axis`/`cone_port`), so a reader that ignores `matrix`
  gets what the old one-solve-for-all-cones job gave.
- `_symmetric` asks every radiator off x = 0 for a mirror in the same drive group (`cone<slot>` or
  `port`). That covers parametric slots and upload cones that share a `driver_index`.
- `_cache_key` and `radiation_key` use `cabinet.radiators_key`, which drops `slot` when every cone is on
  slot 0. A test pins the single-driver preset keys.
- A backend without `force_by_tag` (BEAT) still works for one slot. With several slots it stops with an
  error that asks for horn-bem.
- `uploads.radiator_slot` checks `driver_index` (an integer slot of the design), and `bem_mesh` needs a
  cone on every slot. The uploads paragraph of `docs/enclosure.md` now describes `driver_index`.

**Tests.**

- `test_enclosure_jobs.py`: extend `MonopoleBackend` so a non-driven tag's force is the driven group's
  monopole pressure at the tag's centre times its area. Then the 2-cone load:
  - has a 3×3 matrix whose mutual terms match `jωρe^{−jkr}/(4πr)`
  - has reciprocity ≈ 0
  - takes three solves
  - gets a new cache key when slot 1 moves, but not when slot 1's Le changes
- The single-driver load matches a fixture saved before the change.
- `test_cabinet_mesh.py`: a vertical stack gives tags 10 and 11 with symmetry `x`; side by side gives `off`.

**Verify.** Real `RustBem` `lf-quick` on `two_woofer_vented`, with timing in the PR.

**Out of scope.** BEAT is documented as unsupported for enclosures, since it has no `force_by_tag`. horn-bem
multi-RHS (one factorisation, N+1 right-hand sides) is an optional follow-up.

<a id="m04"></a>
### M4: Enclosure scoring module (`flat` and `preference` scorers)

**Goal.** `enclosure_metrics.analyze` returns a real `score`, `subscores`, `weights`, `verdict` and `notes`
from pluggable scorers. The scorers work with the lumped model alone (for the search screen) or with BEM and
orbits. This also fixes the `python -m waveopt_studio solve` crash on `a['verdict']` (`__main__.py:63`).

**Design.** Everything lives in a new `python/waveopt_studio/enclosure_score.py`, with ramps from
`metrics._ramp(x, good, bad)`.

- `Context`:
  - `f`
  - complex `P(f)`: `lem.p_bem` where present, otherwise `lem.p_complex` scaled by the complex BEM/lumped
    ratio at the BEM band edge
  - `spl`, `gd`, excursion, port and power
  - optional orbits → `metrics.Polars`, reusing `metrics.spinorama` for LW/ER/SP/PIR
  - optional `lem.nonlinear` (M5) and `structure` metric (M6)
  - the spec's `Target`
- `smooth(f, y, kind)`: a Gaussian in log2 f, FWHM 1/N oct (`1/3|1/6|1/12|1/20`), or `erb`
  (ERB = 24.7(4.37f/1000+1), floored at 1/6 oct).
- `Target{kind: flat|tilt|table, tilt_db_oct, points, band_hz, weights, smoothing, f3_hz, f6_hz, f10_hz,
  max_spl_db, highpass_hz}`. A level fit `L*` gives the residual `r`; `target_error_db` is its weighted RMS.
- Shared terms:
  - `extension = 0.5·ramp(f3,t3,1.8t3) + 0.3·ramp(f6,…) + 0.2·ramp(f10,…)`, using `_crossing_below`.
  - `ripple = sqrt(ramp(pp,1.5,8)·ramp(rough,0.3,2.0))`, where rough = RMS(S₁/₁₂ − S₁/₃).
  - `time_domain = 0.6·ramp(gd_excess,0.5,2.0) + 0.4·ramp(decay_cycles,2.5,7)`:
    - Group delay thresholds are Blauert & Laws 1978, {500 Hz: 3.2, 1k: 2.0, 2k: 1.0, 4k: 1.5, 8k: 2.0 ms},
      log-interpolated. Below 500 Hz the threshold is `max(3.2 ms, 1/f)`, an explicit convention.
    - The impulse and step come from an IRFFT of `P` on a linear grid: Fs = 4·band_hi, N = 8192, a half-cosine
      taper over the lowest 1/3 oct, and a lowpass at 1.5·band_hi.
    - `decay_cycles` is the number of cycles to −20 dB after an octave band-pass around `max(fs,fc,fb)`.
  - `headroom = 0.4·ramp(x_margin_db,6,−6) + 0.25·ramp(v_port,8,20) + 0.15·ramp(P/Pe,0.5,1.5) +
    0.2·ramp(max_spl−target,0,−8)`, at drive `V_nl`.
  - `distortion = 0.7·ramp(THD_max,1 %,10 %) + 0.3·ramp(compression@Fb,0.5,3)` (M5).
  - `structure = ramp(panel_rad_rel_db,−30,−12)` (M6).
  - Weights renormalise over the terms that are present.
- `flat` weights: target_error 30 (`ramp(e,1,6)` dB), extension 15, ripple 15, time_domain 15, headroom 15,
  distortion 10, structure 10.
- `preference` uses Olive 2004 terms, limited to 20 Hz–3 kHz and labelled "preference proxy":
  - `nbd_on` and `nbd_pir`: ½-oct bands from 100 Hz on the 1/20-oct curve; on-axis when there are no orbits.
  - `sm`: r² of the PIR against log f.
  - `lfx`: the ramped subscore uses `log10(f6_SP/300 Hz)`. `f6_SP` is the frequency where the sound power
    (on-axis without orbits) first falls 6 dB below its mean over 300 Hz–3 kHz. Olive uses 300 Hz–10 kHz;
    here the band caps it.
  - `tilt`: PIR slope against a default of −0.5 dB/oct.
  - Weights: nbd_on 20, nbd_pir 15, sm 10, lfx 15, tilt 10, time_domain 10, headroom 10, distortion 10.
  - `pref_proxy = 12.69 − 2.49 NBD_ON − 2.99 NBD_PIR − 4.31 LFX + 2.32 SM_PIR` is reported for information,
    with **`LFX = log10(f6_SP / 1 Hz)`**, the units Olive's constant assumes. It is not the `lfx` subscore
    input: putting `log10(f6_SP/300)` here would add 4.31·log10 300 ≈ 10.68 points.
- The result is merged into today's output, so `Job.summary()` and `web/src/box_results.ts` show it:
  `{scorer, score, verdict (80/65/50), subscores, weights, notes_good/bad, figures{…}, curves{spl_axis,
  spl_smoothed, target_db, gd_ms, gd_threshold_ms, impulse, step}, scores{flat, preference}}`.

**Files.**

- Add `enclosure_score.py` and `python/tests/test_enclosure_score.py`.
- Modify:
  - `enclosure_metrics.py`
  - `jobs.py`: scorer option; both scores stored
  - `server.py`: `scorer` and `target` on `/api/box/solve` and on job submit
  - `__main__.py`
  - `web/src/box_results.ts`: score, verdict and subscore bars

**As built.** The formulas, thresholds and Target fields are documented in `docs/enclosure.md`
("Scores"). Where the design above left a choice open:

- `P` has the propagation delay `e^{−jωd/c}` removed, so group delay and the impulse start
  at the cabinet.
- Target defaults:
  - `band_hz` 20–3000 Hz, `smoothing` 1/6 oct, `f3_hz` 40 Hz
  - `f6_hz`/`f10_hz` follow the B4 ratios of `f3_hz` (0.872, 0.760)
  - the error band starts at max(band low, 2·`f3_hz`)
  - `highpass_hz` is a protective 2nd-order Butterworth applied to P, excursion, port
    velocity and power
  - unknown fields and non-numbers are rejected with a `ValueError` (HTTP 400/422)
- Headroom: V_nl is `drive_v` (a keyword argument for M8's `NL_DRIVE_V`), else the voltage
  that reaches `max_spl_db`, else the solve voltage. Each block (headroom, distortion)
  renormalises over its own parts that are present.
- `gd_excess` is the largest ratio of group delay to the threshold, from the measured F10 to
  the band top.
- The IRFFT lowpass is a zero-phase half-cosine from band_hi to 1.5·band_hi, and the step
  is a trapezoidal running sum. Against the closed form of a 50 Hz 2nd-order highpass,
  data from 10 Hz gives a 1.4 % error, which comes from the low taper.
- `decay_cycles` band-passes with a zero-phase cos² in log2 f (FWHM 1 oct), and reads the
  envelope from the analytic signal. Against the closed form Q·ln10/π of a 2nd-order
  resonance it reads within 0.35 cycles for Q 5–20; the band-pass alone reads 1.32 cycles
  (the floor, below the ramp's 2.5).
- Only a `band_hz` the user set is rejected when it has less than half an octave of the
  sweep. With the default band such a sweep (valid on m03, e.g. 10–25 Hz) is left unscored:
  `score` null, verdict `Unknown`, a note, and the solve's other figures kept.
- Preference ramps (conventions):
  - `nbd` 0.15 → 0.6 dB
  - `sm` 0.9 → 0.4, with SS_tot floored at (0.5 dB)² per point so a flat line is smooth
  - `lfx` 30 → 120 Hz
  - `tilt` |Δ| 0.25 → 1.5 dB/oct, judged against −0.5 with orbits and against the target's
    on-axis tilt without them
- With orbits, the PIR and SP are the dense on-axis curve plus the orbit offsets
  (`spinorama` PIR/SP − on-axis), interpolated in log f.
- **Deviation: a summation gate.** With several slots the score is multiplied by
  `ramp(summation_db, −6, −20)`, where `summation_db` is the lumped |Σ p_k| against Σ|p_k|
  over the error band. Without it, a lumped inverted pair (about −235 dB SPL) is scored on the
  shape of rounding noise, and with BEM orbits its preference score was 31.
- The `flat` weights add up to 110, so they are always renormalised (×100/110 when every
  term is present).
- `/api/box/solve` and `box-solve` return the lumped scores under `scoring`, so the lem
  fields keep their meaning. `Job.summary()` gains `verdict`. `solve preset:` also finds
  enclosure presets. `jobs.METRICS_VERSION` is 8. The studio's Score card shows both
  scorers, with a selector.

**Tests.**

- B4 at 40 Hz: `target_error < 0.3 dB` above 2·f3, f3 = 40 ± 1, flat ≥ 80.
- Qtc 1.2 scores below Qtc 0.7 on both scorers.
- An inverted pair scores < 30.
- The IRFFT step of an analytic 2nd-order highpass is within 2 % of the closed form.
- The NBD of a flat line is 0.
- `pref_proxy` hand case: `NBD_ON = NBD_PIR = 0`, `SM_PIR = 1`, `f6_SP = 40 Hz` gives
  `12.69 + 2.32 − 4.31·log10 40 = 8.105` (± 0.001). This pins the constant and the units of LFX.
- Weights renormalise to 100.
- The preference scorer runs with and without orbits.

**Out of scope.** A TypeScript mirror of the scorer; in-room targets.

<a id="m05"></a>
### M5: Port nonlinearity and generic driver nonlinearity (`horn-lem::nonlinear`)

**Goal.** `horn-cli box solve --nonlinear [--drive V] [--nl-freqs …]` adds H2/H3/THD, compression and port
Strouhal figures, and the scorer uses them.

**Design.**

- New fields: `Driver.nonlinear: Option<{bl_xmax_ratio: 0.82, cms_xmax_ratio: 0.75, le_xmax_asym: 0.2,
  bl_asym: 0.0}>` and `Port.flare: none|radiused`.
- Driver curves, with `ξ = x/Xmax`:
  - `Bl(x) = Bl0(1 − a1ξ − a2ξ²)`, `a1 = bl_asym`, `a2 = 1 − bl_xmax_ratio`
  - `Kms(x) = Kms0(1 + β(ξ² + ξ⁴)/2)`, `β = 1/cms_xmax_ratio − 1`, so `Kms(±Xmax) = Kms0/cms_xmax_ratio`,
    which makes `Cms(±Xmax)/Cms0` equal to the ratio
  - `Le(x) = max(0, Le0(1 − c1ξ))`, `c1 = le_xmax_asym`, with reluctance force `½i² dLe/dx`

  Each curve is exactly linear when its ratio is 1 and its asymmetry is 0.
- Port:
  - Ingard & Ising nonlinear orifice resistance, `Rap,nl = Rap + k_e·ρ|v_p,peak|/S_p` (k_e 1.0/0.7/0.5
    depending on the ends, ×0.5 when radiused).
  - A fixed-point iteration at each frequency gives `port_compression_db` and the updated port velocity.
  - Strouhal `St = d/(2π x_port)`; chuffing risk when `St < 0.3` (Roozen 1998, Vanderkooy 1998,
    Salvatti/Devantier/Button 2002).
- Harmonics:
  - Single-tone RK4 of `[x_k, v_k, i_k, U_p, p_b]`, plus the Butterworth states of any Lowpass branch, with
    the lumped box. 20 periods settle and 4 are analysed.
  - The electrical equation is stiff: its eigenvalue is about `−(Re_k + R_k + N·rg)/Le_k`. With
    `dt = 1/(200f)` alone, the SB Acoustics SB17NRX2C35-8 (Le 0.15 mH) has `λ·dt = −9.5` at 20 Hz, and the
    Scan-Speak 18W/8531G00 (Le 0.35 mH) has `−4.1`. RK4 is stable only for `|λ·dt| < 2.785`. So:
    - `τ_e,k = Le_k,min/(Re_k + R_k + N·rg)`, where `Le_k,min` is the smallest `Le_k(x)` over `|ξ| ≤ 2`,
      plus a series inductor's `L_k` (series wiring has one loop: `τ_e = Σ Le_k,min/(rg + Σ Re_k)`)
    - `τ_e` is the smallest `τ_e,k` among the branches that keep `i_k` in the state (see below)
    - `dt = min(1/(200f), τ_e/2, 1/(2·2π·fc_max))`, where `fc_max` is the highest low-pass whose
      states are integrated. M1 allows `fc` up to 5 kHz, and RK4 would diverge on a
      2π·5 kHz pole with `dt = 1/(200f)` (250 µs at 20 Hz), for example once a branch falls back
      to the quasi-static current. With `Rg = 0` the low-pass input is the source itself, so its
      output is exactly `H·e` and it has no states and no bound.
    - A branch with `τ_e,k < 20 µs`, including `Le = 0` (which validation allows), drops `i_k` from the state.
      It uses the quasi-static current `i_k = (H_k·V − s_k·Bl_k(x)·v_k)/(Re_k + R_k)`, solved together with
      `V = e − rg·Σ i_k` (or the series loop) at each stage. At 200 Hz, ωτ_e = 0.025, so the error is far
      below the proxy's accuracy.
  - A DFT of `Σ Sd_k v_k + U_p`, with harmonic k scaled by k, gives `h2_pct, h3_pct, thd_pct, compression_db`.
  - 8 log-spaced frequencies from `0.7 f_res` to 200 Hz, under 50 ms per frequency.
- The output is labelled "nonlinearity proxy": the curve shapes are generic, and there is no thermal
  compression and no turbulence SPL.

**Files.**

- Add `crates/horn-lem/src/nonlinear.rs` and `tests/nonlinear.rs`.
- Modify:
  - `design.rs`
  - `sweep.rs`: `LemResponse.nonlinear`
  - `horn-cli/src/enclosure.rs`
  - `horn-wasm/src/lib.rs`: `lem_solve_nonlinear`
  - `geometry.py`: `lem_solve(..., nonlinear=…)`
  - `enclosure_score.py`
  - `docs/enclosure.md`

**Tests.**

- All ratios 1 and both asymmetries 0: THD < 0.05 %, and the fundamental within 0.1 dB of the linear model.
- Curve end points: `Kms(±Xmax)/Kms0 = 1/cms_xmax_ratio`, and `Bl(±Xmax)/Bl0 = bl_xmax_ratio` when
  `bl_asym = 0`.
- Stiff electrical side: the SB17NRX2C35-8 at 0.7·f_res and at 20 Hz gives finite results, and a driver with
  `Le = 0` and all ratios 1 gives a fundamental within 0.1 dB of the linear model.
- Symmetric curves: H3 ≫ H2.
- Asymmetry makes H2 appear.
- At small drive, H3 ∝ drive².
- Port compression goes to 0 at 0.1 V and rises monotonically with drive.
- `St` hand case.
- Runtime bound, including the SB17NRX2C35-8 at 20 Hz (about 90 000 steps).

- A 5 kHz low-pass at a 20 Hz drive stays stable, with and without source resistance.

**As built.** The equations, step bounds, outputs and tests are documented in
`docs/enclosure.md` ("Nonlinearity proxy"). Where the design above left a choice open, or the
code differed:

- **Step size and filters (M0 review finding).** The step is also bounded by the filter poles
  (`dt ≤ 1/(2·2π·fc_max)`), and with `Rg = 0` a low-pass is applied exactly as `H·e`, with no
  states (see the `dt` bullet above). A test runs a 4th-order 5 kHz low-pass at 20 Hz on the
  SB17NRX2C35-8, DC160-8 and RSS265HF-4, with `Rg` 0 and 0.3 Ω.
- **Start state.** The RK4 starts from the linear steady state of the same network, not from
  rest. Then a linear driver has no start-up transient, and lightly damped box/port modes do
  not leak into the DFT. With flat curves, THD is below 1e-10 % (closed, IB and PR boxes).
- **Linear reference.** Compression is measured against the network the time model
  reproduces: no semi-inductance (it has no lumped ODE), and no Le for quasi-static branches.
  `spl_linear_db` is still the full lumped model. "About 90 000 steps" at 20 Hz holds for the
  SB17NRX2C35-8 with flat Le (91 200 steps, about 26 ms).
- **Quasi-static choice (M5 review finding).** A branch is quasi-static when its time
  constant at rest, with Le0, is under 20 µs, not `τ_e,k` with `Le_k,min` as above. With
  `Le_k,min`, `|le_xmax_asym| ≥ 0.5` put Le_min at 0, so every driver became quasi-static: the
  DC160-8 (τ = 340 µs at Le0, ωτ = 0.45 at 200 Hz) lost its whole inductance, and more Le
  asymmetry gave less H2 and a fundamental off by up to 2 dB (the Scan-Speak 18W/8531G00
  flipped at 0.34 already). `τ_e,k` with `Le_k,min` still bounds the step, and
  `le_xmax_asym` is validated in −0.4..0.4 (Le_min ≥ 0.2·Le0), so dt ≥ 2 µs. The
  SB17NRX2C35-8 (τ = 26 µs at Le0) now keeps its current at the defaults.
- **Port in the RK4.** The orifice loss also enters the time-domain model, as
  `(3π/8)·k_e·ρ|v|v`, whose describing function is the plan's `Rap,nl`. So `compression_db`
  at Fb includes the port, and with flat driver curves it follows `port_compression_db` within
  0.05 dB. Because the term is quadratic, a vented box's H3 grows in proportion to the drive,
  so the `H3 ∝ drive²` test uses a closed box. `port_compression_db` is the loss of total
  output (cone, port and leak), and the bisection on the peak velocity replaces a plain
  fixed-point iteration, which can oscillate.
- **k_e by ends.** 1.0 for both ends free, 0.7 for one flanged and 0.5 for both flanged: a free
  (re-entrant) end loses more than one flush with a baffle. The Strouhal diameter of a slot is
  its hydraulic diameter, 2wh/(w + h).
- **States.** A passive radiator adds its volume displacement. The box state is the
  compliance pressure (Rab in series, the leak Ral in parallel), and the radiated output
  includes the leak.
- **Curves.** Bl and Le are held at their ±2·Xmax values beyond that (Bl floored at 0), which
  keeps `Le_k,min` a true minimum. Kms keeps stiffening. Ratios are validated in (0, 1],
  `bl_asym` in −1..1 and `le_xmax_asym` in −0.4..0.4. `nonlinear` and `flare` are written
  only when set, so existing designs and cache keys do not move.
- **Outputs and wiring.** The fields are listed in `docs/enclosure.md`, including `spl_db` and
  `spl_linear_db`, `excursion_mm`, `dc_offset_mm`, `quasi_static`, `steps` and `dt_us`. Ratios
  are null where the integration diverges or the slots cancel (an inverted pair).
  `LemResponse.nonlinear` is serialised only when present. The proxy always runs on the lumped
  load. User frequencies are 1–32 values in 5–1000 Hz. Beyond the listed files,
  `/api/box/solve` takes `nonlinear` and `box-solve` takes `--nonlinear`/`--drive`, so the
  scorer can be reached. BEM jobs do not run the proxy, and `METRICS_VERSION` stays 8.
- **Scorer.** The M4 distortion formula is unchanged. It reads `compression_db` at
  max(Fs, Fc, Fb), and skips null values. The Strouhal minimum, the chuffing risk and the port
  compression are figures, and the chuffing risk is a note, with no weight: the port's loss is
  already in `compression_db`. Headroom keeps its own drive (`drive_v`). M8 passes the same
  `NL_DRIVE_V` to both.

**Out of scope.** Thermal compression, port turbulence noise SPL, measured (non-generic) Klippel curves.

<a id="m06"></a>
### M6: Bracing as a knob (horn-fem N-driver/N-port lift, structural metric, brace layouts)

**Goal.** horn-fem accepts slots and several ports. `python/waveopt_studio/bracing.py` expands
`bracing: {kind, count, section_mm}` into `structure.braces/shelves` and subtracts the brace and driver
displacement from Vb. A scalar metric feeds the scorer.

**Design.**

- horn-fem:
  - Remove the one-port/one-PR checks (`crates/horn-fem/src/cabinet.rs:181-186`) and the M1 guard.
  - Cut holes for each slot and each `port_spots()` entry.
  - `Coefficients` become per-driver vectors from `lem.coupling.drivers`.
  - `uniform` pressure supports N drivers and N ports, with a basket reaction per hole.
  - `coupled` is generalised if that can be done cleanly; otherwise it errors clearly and the search uses
    `uniform`.
  - At most 4 drivers and 4 ports; output `VERSION = 3`.
- `bracing.layout()` kinds:
  - `ties_x`: side to side at `u = k/(n+1)`, `v = 0.5`
  - `ties_z`
  - `shelves_y`: 18 mm, with a 0.6×0.6 window
- `displacement_l()` is analytic.
- `apply()` sets `box.displacement = drivers + braces` before `enclosure_sync`. FEM uses the entered Vb, so
  nothing is counted twice; this is one documented rule.
- FEM settings for the search: divisions 10, modes 48, uniform, 60–1000 Hz, 24 frequencies, no radiation,
  no unbraced comparison.
- Metric: `panel_rad_rel_db = 10log10(⟨radiated_power_proxy_w⟩/⟨P_direct⟩)` over 100–1000 Hz, with
  `P_direct = p²·2πr²/(ρc)` from `lem.spl`.

**Files.**

- `crates/horn-fem/src/{cabinet,circuit,cavity,response,panel}.rs`
- add `bracing.py`
- `vibroacoustics.py`: `VERSION = 3`, `structural_metric()`
- `web/src/fem/budget.ts`
- tests: `test_vibroacoustics.py`, `test_fem_parity.py`
- `docs/vibroacoustics.md`

**Tests.**

- Single-driver parity fixtures match bit for bit.
- A 2-driver uniform run has two holes, and the summed force passes a sanity check.
- A 2-port design builds.
- Layout counts and positions, and the displacement arithmetic.
- The metric is lower braced than unbraced.
- Timing is recorded.

**As built.** The model, the layouts, the volume rule and the metric are documented in
`docs/vibroacoustics.md` ("Several drivers and ports", "Bracing as a search knob"). Where the
design above left a choice open, or the code differed:

- **Openings and tags.** Slot k gets tag 10 (k = 0) or 30 + k, port j gets 20 + j, so a
  single-driver design keeps its tags; excitations stay at 11 + i. Every opening has its own
  rim mount, and `driver_mass_kg` is per driver. Overlaps are checked for every pair of
  openings on a panel, not only for two.
- **`coupled` is generalised where it is exact.** Cavity source columns are the cones, the
  ports (each `Y_p/M` of the port branch; a closed box keeps one empty port column, so one
  driver and one port give the old columns) and the leak. Each cone uses its own coefficients,
  which is exact when the drivers do not share a source. With several drivers, series wiring
  or `sim.rg ≠ 0` the check errors with "coupled pressure with several drivers needs parallel
  wiring and sim.rg = 0 … use pressure "uniform"". A rigid-wall test with two cones and two
  ports matches the lumped circuit to 1e-10.
- **`uniform` basket forces.** With several drivers each basket is `−s·Bl·i + (Rms +
  1/(jωCms))·u` from the slot's own coil current, which stays exact with series wiring and
  `rg`. That current is new in the `horn-lem` response (`coupling.drivers[k].current`), a file
  outside the list above. One driver keeps `f0 + R·Ud`; a test checks the two agree to 1e-9
  (with `rg` and inverted polarity too). Extra cavity sources with several drivers need
  `coupled` (an error otherwise). The output adds `basket_force_n` per driver.
- **Bit for bit.** The whole version-3 output of every vibration fixture equals the version-2
  output except `version` and the new `basket_force_n` (diffed in the PR). The committed test
  compares against frozen version-2 curves (`python/tests/fixtures/vibration_v2.json`) at
  1e-12, leaving room for faer's SIMD paths on other CPUs.
- **Layouts.** `layout(bracing)` needs no design. `ties_z` runs on the vertical centre line
  (`u = 0.5`) at heights `v = k/(n+1)`. Shelves are always 18 mm (`section_mm` sizes ties
  only). Up to 6 ties or 4 shelves. Layouts that meet a driver or port opening fail horn-fem's
  check, which the search counts as invalid.
- **Driver displacement.** A slot's `displacement_l`, else 0.005 L per cm² of Sd, labelled a
  convention.
- **`apply()` and the search settings.** `apply()` writes only braces, shelves and the
  displacement, and with no braces it adds no `structure` (M8's "count 0 writes no structure").
  The search FEM settings live in `vibroacoustics.SEARCH_STRUCTURE`, which
  `structural_metric()` lays over the design's `structure`; they also turn the velocity field
  off (`field: false`).
- **Metric.** `P_direct` comes from a lumped solve in half space on the FEM's own frequencies,
  whatever `sim.space` says, so the figure does not move with the display setting.
  `wall_rad_rel_db` adds the per-wall ratios. On the presets the baffle dominates the figure,
  so two 30 mm `ties_x` cut the side walls by 13–19 dB but the total by only 0.01–0.3 dB, and a
  windowed shelf can raise it. The "braced below unbraced" test uses `ties_x` and also checks
  the side walls; the shelf case only has to solve. 24 frequencies vs 96 moved the figure by
  0.3–3.1 dB. M8 should weigh the structure term with this in mind.
- **Browser budget.** `web/src/fem/budget.ts` now defaults to horn-fem's 16 divisions (it
  assumed 10) and has `femVariants`; N drivers and ports add openings, not DOFs.
- **Timing.** One `structural_metric` run on the presets: 0.3–0.45 s (about 1 400 DOF, 48
  modes, 24 frequencies).

**Out of scope.** A fully generalised `coupled` cavity mode if it can't be done cleanly (errors instead);
more than 4 drivers or 4 ports.

<a id="m07"></a>
### M7: Extract `scripts/search/common.py` (pure refactor)

**Goal.** The generic search machinery lives in one module, and `waveguide_search.py` behaves exactly as
before.

**Design.** Code moves verbatim. It is parameterised only where waveguide names leak:

- paths and env
- `log/load/dump/rpath`
- `provenance(tiers, backend)`
- `check_pin`
- `manager/solve/_solve`, with a backend factory
- `lhs_sample(knobs, n_valid, seed, validity)`: the inner loop of `stage_sample`, L368-404
- `coordinate_search(start_unit, knobs, objective, budget, evaluate, rng, step=0.12, min_step=0.02)`: the
  inner loop of `stage_localsearch`, L474-564
- `pareto` (L615)
- `select_by_utility(rows, key_min, key_max, n_select, max_per_family)`, from `stage_select` L624-654
- `index_entry`, which gains `kind` (default `waveguide`)
- `publish_index`

**Files.** Add `scripts/search/common.py` and `python/tests/test_search_common.py`; modify
`scripts/search/waveguide_search.py`.

**Tests.**

- New `python/tests/test_search_common.py`:
  - pareto on a hand-made set
  - select ordering and the per-family cap
  - LHS determinism: reproduces wgs3 sample `fs-EL-000` from `web/public/findings/wgs3/fs-points.json`
  - coordinate search on a quadratic
- Regression: `waveguide_search.py meta --spec wgs3 --run-id wgs3` leaves `index.json` and `run.json`
  unchanged apart from `generated`.

**Out of scope.** The BEAT wrappers, coverage, summarize, export, findings, frontpair and refine stay in
`waveguide_search.py`.

**As built.** The line numbers above are those of `main`, and they still matched when this was built. Where
the code differed from the design, or the design left a choice open:

- **Paths and env.** `common.WAVEOPT` and `common.FINDINGS` are constants. `run_dir(env, default)` returns
  the run folder, and `setup_env(here)` sets the `WAVEOPT_*` variables and puts `python/` on `sys.path`.
  `common` imports `waveopt_studio` only inside functions, so `setup_env` runs before the studio is
  imported.
- **io.** `rpath(results, build, name)` takes the results folder. `waveguide_search.rpath(build, name)`
  wraps it, so none of the ~40 call sites change.
- **`provenance(tiers, backend, backend_detail, threads, tier_table)`.** The BEAT detail string (which names
  the cloud GPU) is built in `waveguide_search`, because the cloud backend lives there.
  `check_pin(prov, allow_env)` takes a provenance dict. It still hashes the binaries, so it fails the same
  way as before when they are missing.
- **`Solver(cache_dir, factory)`** holds the per-backend JobManagers and `current`, the name and tier of the
  solve in flight that `BeatWithUnfold` logs with. Its `manager`, `solve` and `_solve` are the old
  functions. **Deviation:** the cloud-GPU retry loop is a BEAT wrapper, so it stays in
  `waveguide_search.solve`, which wraps `Solver.solve`. The enclosure search (horn-bem only) calls
  `Solver.solve` directly.
- **`lhs_sample(knobs, n_valid, seed, validity, max_batches=40)`.** `validity(index, values)` returns
  `(design, reasons, extra)`. `extra` carries the waveguide's instant-check fields. The function returns
  `{draws, n_drawn, n_valid, rejections_by_reason}`.
- **`coordinate_search(...)`** also takes `start_objective` (the objective of the start point, which comes
  from the screen) and `on_eval(record, best)` (for the progress log line). `evaluate(index, unit, j,
  step)` returns the eval record. A record with `rejected` or `error` costs no solve, and
  `objective(record)` is stored as `record["objective"]`. The function returns `{best, best_unit,
  best_objective, evals, solves, rejected}`.
- **`select_by_utility`** takes callables for `key_min` and `key_max`. It sets `pareto` and `utility` on
  every row in place, as `stage_select` did.
- **Deviation: `index_entry` writes `kind` only when it is not `waveguide`.** If it always wrote `kind`,
  republishing wgs3 would add a field to `index.json`, which breaks the regression check below. A missing
  `kind` therefore means a waveguide run; wgs2 and wgs3 never had one. `publish_index(run, findings)`
  takes the findings folder, so tests can write to a temporary one.
- **Equivalence.** A harness ran `sample`, `screen`, `localsearch` (including rejected steps and failed
  solves), `rescore` and `select` for two wgs3 families against a deterministic fake solver. It ran with the
  old and the new `waveguide_search.py`, and both wrote identical `results/` and identical logs.
- **Regression.** `meta --spec wgs3 --run-id wgs3` writes `index.json`, `run.json`, `library.json` and
  the thumbnail sheets byte for byte the same as the M6 script does. Compared with the committed files,
  both scripts change only:
  - `search.dates[0]`, which becomes today. The plan calls this `generated`: wgs3's `SEARCH` has no
    `dates`, so `search_meta` defaults them to today.
  - the library's `waveopt_commit`.
  - the bytes of the thumbnail sheets, which the M6 script changes too.

  The republished files are not committed.
- The LHS test samples a full batch of `N_VALID`, because the Latin hypercube points depend on the batch
  size.

<a id="m08"></a>
### M8: `scripts/search/enclosure_search.py` and spec `ebs1`

**Goal.** A resumable enclosure search with these stages:

- `bench`: times one lumped+NL solve, one FEM, one `lf-screen`/`lf-quick` and one `lf-full`, writing
  `results/bench.json`.
- `sample`: LHS until there are `N_VALID` valid designs (`enclosure_sync` → `box check` empty → `reasons()`).
- `screen`: lumped + nonlinear at `NL_DRIVE_V` + the FEM metric for every sample, both scorers, a few seconds
  each.
- `bem`: the top `N_BEM` per family at the screen tier.
- `localsearch`: `common.coordinate_search` on the BEM tier, two runs per family starting from the two ends of
  the objective.
- `rescore`: `lf-full`.
- `select`: `common.pareto`/`select_by_utility` on `OBJECTIVES`.
- `export`: `design.json`, the cabinet STL from `box preview --stl`, and a `build-sheet.md` with the cut list,
  port, braces, Vb, Fb and F3.
- `findings`: see M9.

It uses `RustBem` only. `--dry-run` uses the lumped-only evaluator, for tests.

**Spec interface.** Module globals, as in wgs3:

- `ID, TITLE`
- `N_VALID, N_BEM, N_SELECT, MAX_PER_FAMILY, LOCAL_BUDGET`
- `SCREEN_TIER, RESCORE_TIER`
- `SCORER, TARGET, DRIVE_V, NL_DRIVE_V`
- `OBJECTIVES = (("target_error_db","min"),("score","max"))`
- `BUILDS`
- `FAMILIES{set, knobs, blurb}`
- `COMMON_KNOBS [(path|derived, lo, hi)]`, `CATEGORICAL`, `STRUCTURE`
- `build_design()` (uses `explore.put` and `bracing.apply`), `reasons()`, `seed_offset()`, `SEARCH`

**ebs1** (build `w2`, "Two Dayton RS180-8 in a vented floorstander"):

- Settings: 18 mm MDF, Ql 7, Qp 100, 2.83 V / 1 m / 2π, band 30–1500 Hz, `f3_hz 38`, `max_spl_db 102`,
  `NL_DRIVE_V 12`.
- Families: `V2P` vented parallel; `V25` 2.5-way (`drivers.1.filter` LP2, fc 150–600 log); `C2` closed.
- Continuous knobs:
  - width 200–320, height 650–1000, depth 250–420, edge_radius 6–25
  - `driver_top` 60–200
  - `driver_gap` 170–260 (a vertical stack; x = 0 keeps the BEM symmetry)
  - `port_y_u` 0–1, `box.fb` 28–48, `port_d` 40–100
  - `bracing.section_mm` 20–40
- Categorical knobs: `port.count` [1,2], `port.position` [front, rear], `fill` [none, light, heavy],
  `bracing.count` [0,1,2].
- Rejections: port length > inner depth − 30 mm, Vb < 15 L, height/width < 2, braces that don't fit, FEM check
  errors.

**Files.** Add `scripts/search/enclosure_search.py`, `scripts/search/specs/ebs1.py`; extend
`python/tests/test_search_specs.py`.

**Tests.** In the ebs1 section of `test_search_specs.py`:

- mid-value designs of every family sync, validate and solve
- the categorical ends
- the 2.5-way filter is on slot 1 only
- `bracing.count 0` writes no structure
- seed determinism
- `--dry-run` end to end

**Verify.** `EBS_OUT=/tmp/ebs-smoke python scripts/search/enclosure_search.py bench sample screen --spec ebs1`
and `bem --limit 2`, with timings pasted into the PR.

**Out of scope.** BEAT for enclosures; publishing findings (M9).

**As built.** The stages, the spec interface and the ebs1 rules are in the docstrings of
`scripts/search/enclosure_search.py` and `specs/ebs1.py`. Where the design above left a choice open, or the
code differed:

- **Spec interface.** As listed, with three changes:
  - `reasons(build, design, values)` takes the knob values. `enclosure_sync` moves a driver that does not fit
    back onto the baffle without a word, so `reasons()` compares the synced positions with the ones the knobs
    asked for and rejects a moved driver (`driver: …`). The recorded knob values then always describe the
    design.
  - `seed_offset(build)` takes the build, as in wgs3.
  - `STRUCTURE = {"bracing": "ties_x", "settings": {}}`: the bracing kind the `bracing.count` and
    `bracing.section_mm` knobs drive, and horn-fem settings laid over `vibroacoustics.SEARCH_STRUCTURE`.
    Side-to-side ties never land on a baffle opening. The material is horn-fem's default MDF, because
    `bracing.count 0` must write no `structure` to hold one.
  - Optional extras: `TRADE` (score points worth 1 dB of target error in the local-search objectives, 6 for
    ebs1: the flat scorer's target-error term is 30 points over a 1 → 6 dB ramp) and `DERIVED`.
- **Knobs.** Design paths (`cabinet.width`, `cabinet.height`, `cabinet.depth`, `cabinet.edge_radius`,
  `box.fb`, and the categorical `box.fill`, `box.port.count`, `box.port.position`) or derived names:
  - `driver_top`: outer top edge to the upper woofer's centre; `driver_gap`: centre to centre, downwards.
    Below about 81 mm (wall plus cone radius) `driver_top` is always rejected.
  - `port_d`: the round port's inner diameter.
  - `port_y_u`: the port row's height in its span. A rear port spans the whole rear panel; a front port runs
    from the bottom to 10 mm below the lower woofer's cone.
  - `lp_fc_oct` 0–2: the V25 low-pass at `150 Hz · 2^knob`, so fc is log-uniform over 150–600 Hz.
  - `bracing.count` (categorical) and `bracing.section_mm`.

  Categorical knobs run 0–1 and pick from `CATEGORICAL`, as in wgs3. The port knobs belong to V2P and V25
  only, so C2 has no dead port knobs.
- **Validity order.** `build_design` (which runs `bracing.apply` and so `enclosure_sync`), then `box check`,
  then `reasons()`, then horn-fem's check of the structural screen (`fem: …`). Each reason starts with its
  kind, which `lhs_sample` counts. Besides the listed rules, `reasons()` rejects an Fb that the box cannot
  reach (sync leaves `box.fb` set) and a tie brace that crosses a port tube reaching past it (`bracing: …`).
  This check is how "braces that don't fit" is judged, together with horn-fem's check. Two rules never bind
  inside the ebs1 ranges: H/W is at least 650/320 = 2.03, and the smallest box nets about 20 L. They stay
  as guards, and a test checks them with values outside the ranges. On the verify run, about half the draws of
  V2P and V25 were rejected, mostly for port length and `driver_top`.
- **Scoring on a BEM tier, with no change to `jobs.py`.** `common.Solver.solve` runs the cabinet job, which
  caches the radiation by geometry. The search then calls `geometry.lem_solve(design, analysis.load,
  nonlinear={drive_v: NL_DRIVE_V})` and scores that response with the spec's `TARGET`, `drive_v =
  NL_DRIVE_V`, the structural figure and orbits rebuilt from the job's normalised `polar` (dB re on axis).
  The scorer reads only the orbit curves relative to on axis, so magnitudes without phase give the same PIR
  and SP. Because the job caches by radiation geometry, a step in Fb, fill, the filter or the bracing reuses
  the BEM solve.
- **Records.** Every evaluated design carries `score` (`SCORER`, flat for ebs1), `score_pref`,
  `target_error_db`, both `scores`, the subscores, the figures, a few lumped `derived` values, a
  nonlinearity summary (THD, H2, H3, compression, chuffing risk) and the structural figure. BEM and rescore
  records also keep the curves (`freqs`, `spl_axis`, `target_db`, `gd_ms`, `gd_threshold_ms`) and the BEM
  figures. The structural figure is cached on disk by design.
- **Stage choices.**
  - `bem` takes the top `N_BEM` per family by `common.select_by_utility` over `OBJECTIVES` (Pareto first).
    `--limit N` caps the new BEM solves of one call.
  - `localsearch` starts from the sampled BEM rows and uses `common.coordinate_search` with the waveguide
    search's steps.
  - `rescore` takes the start and best of every run.
  - `select` writes `selection.json`, and `export` writes `candidates/<build>/<rank>-<id>/{design.json,
    cabinet.stl, build-sheet.md}`. The build sheet has a butt-joint cut list (front and rear full size, sides
    between them, top and bottom between the sides, braces between the side walls), driver and port
    positions, starting values for a 2nd-order low-pass into Re (labelled as such), Vb, Fb, F3 (lumped, and
    BEM when rescored) and the figures.
  - `findings` stopped with a pointer to M9 (M9 implements it), and `all` runs `sample` to `export`.
  - `check_pin` uses `EBS_ALLOW_DIRTY`. `EBS_N_VALID`, `EBS_N_BEM`, `EBS_LOCAL_BUDGET` and `EBS_N_SELECT` lower
    the budgets.
- **Dry run.** Every BEM solve becomes the lumped evaluator, and stage files record the tier as
  `dry-run(<tier>)`. A stage file of another tier starts again rather than mixing the two. `bench --dry-run`
  times only the lumped and FEM parts.
- **Bench.** Each tier is solved in a temporary job cache, so the times are real solves. `bench.json` is
  written after each tier, and it carries the stage estimate (solves × seconds) for the spec's budgets.
- **Budgets.** The ebs1 defaults are the plan's (`N_VALID 120`, `N_BEM 20`, `LOCAL_BUDGET 30`, `N_SELECT 6`,
  `MAX_PER_FAMILY 2`), and on 4 CPUs they are far over the [budget](#budget). Times from the verify run:
  - The screen is 0.3 s per design (lumped + nonlinear proxy 0.04 s, FEM 0.28 s), not 3–5 s, so all 360
    designs take about 2 min.
  - The bench design has three radiator groups and two 42 mm rear ports. It meshes to 8 381 triangles on
    the half model. `lf-screen` took 894 s and `lf-full` took 2 736 s, against the 40–90 s and 5–10 min the
    budget assumed.
  - Two sampled V2P cabinets with larger ports, at 3 369 and 4 288 triangles, took 141 s and 203 s on
    `lf-screen`. Small ports refine the mesh, so the cost per design varies about sixfold.

  `bench.json` estimates 69 h for the defaults, about 60 h of it in `bem` and `localsearch`, and about a
  fifth of that for the cheaper cabinets. The run needs fewer BEM solves (`EBS_N_BEM`, `EBS_LOCAL_BUDGET`),
  the horn-bem multi-RHS follow-up, more cores, or a smallest port size that meshes coarser. The geometry
  cache saves only the local-search steps that leave the radiators in place.
- **The BEM tier scores the baffle step.** The screen scores the lumped half-space response. The BEM tier
  scores the free-standing cabinet, whose 9–10 dB baffle step the flat target counts as error. On the verify
  run the two V2P cabinets fell from flat 79 (screen, 0.8 dB target error) to 54 and 57 (`lf-screen`, 2.3–2.4
  dB). So at the BEM tier the flat target favours V25, whose low-pass works as baffle-step compensation. The
  spec keeps the plan's flat target. A shelf target (`kind: table`) is the owner's call before the run.

<a id="m09"></a>
### M9: Findings and explorer for enclosure runs

**Goal.** `kind: "enclosure"` runs publish to `web/public/findings/<run>` and render in `/findings`. They get
their own run page, library columns and cabinet thumbnails, and open in `/studio?mode=enclosure#d=`.

**Files.**

- `enclosure_search.py` `stage_findings`:
  - run.json: `kind, scorer, target, objectives, builds{candidates[{full{score, scores, subscores, figures,
    curves}, structure, nonlinear, export}], …}`
  - points: `id, family, origin, score, score_pref, err, f3, vb, fb, n_drivers, box_type, port_count, braces,
    freqs, spl, spl_bem, gd, subscores, design`
- `scripts/search/library.py`: columns per kind; `render()` takes a mesh getter. The enclosure mesh comes from
  a new `geometry.cabinet_preview()`, which runs `horn-cli box preview - --detail 1.5`.
- `web/src/findings.ts`: dispatches on `run.kind`; `studioUrl` depends on the kind; kind facet.
- New `web/src/findings_enclosure.ts`:
  - objective-vs-score scatter, reusing the SVG helpers
  - candidate cards: SPL (lumped and BEM), GD with the threshold curve, excursion against Xmax, port
    velocity, polars/DI, subscore bars, build sheet summary
- `findings.css`.
- `docs/waveguide-search.md`: the storage table gains `kind`.

**Tests.**

- `library.render` on the 2-woofer preset gives a PNG.
- `index_entry` has `kind`.
- vitest for the pure formatting helpers.
- `npm run typecheck`.
- By hand: `/findings?run=ebs1` on a smoke run.

**Out of scope.** Changing how waveguide runs are presented.

**As built.** The publishing side is in the docstrings of `stage_findings` and `library.py`. Where the design above
left a choice open, or the code differed:

- **Stage.** `enclosure_search.py findings [--run-id ID] [--title …] [--note …]` writes to `web/public/findings`
  (`EBS_FINDINGS` overrides the folder, which the tests use). It is not part of `all`, because it writes into the
  repository. It publishes whatever stages exist, so a run that stopped after `screen` or `bem` shows its points
  with an empty shortlist. A dry run gets a note at the top of the run page.
- **run.json.** `kind: "enclosure"`, `scorer`, `target`, `objectives`, `trade`, `drive_v`, `nl_drive_v`, the nominal
  `weights` of both scorers, `families`, `notes`, `search` and `provenance`. Each build has `tiers`
  (`{screen: "lumped", bem, rescore}`, read from the stage files, so a dry run says `dry-run(…)`), `rule`,
  `sampling`, `localsearch`, `finalists` (scores only) and `candidates`. A candidate is the selection row plus
  `obj`, `why`, `design`, its `screen` and `bem` scores, `full` (`tier, score, score_pref, target_error_db, verdict,
  scores, subscores, figures, derived, bem, curves, notes_bad, mesh`), `structure`, `nonlinear` and `export`. The
  `export` holds the folder and its files if `export` ran, the build-sheet markdown (the exported file, else built
  now), the cut list and the LP2 starting values.
- **Records gain curves (no score change).** The curves the cards draw were not in the M8 records, so
  `score_record(curves=True)` now adds `curves.sweep`: the lumped and BEM SPL, the lumped group delay, each
  driver's excursion with its Xmax, the port velocity, and the proxy's points. Excursion and port velocity are
  scaled linearly from the sweep voltage to `NL_DRIVE_V`, where the proxy runs. BEM records add the job's `di`. The
  rescore tier also adds the normalised H/V `polar` (`evaluate_bem(…, polars=True)`). Screen records stay as they
  were.
- **points.** The plan's fields, plus `tier` (each design appears once, at the highest tier it reached: a BEM
  result replaces its screen result, which is kept as `screen`), `obj` (the `OBJECTIVES` pair the scatter plots),
  `f3_bem` and `score_pref`. `freqs, spl, spl_bem, gd` are every 4th point of the sweep (50 points). They come
  from the record's sweep. Screen records have no sweep, so they get a lumped solve, and `spl_bem` is then
  None. A BEM record from before M9 uses its scored BEM curve, interpolated onto the sweep.
- **library.py.** `COLUMNS_BY_KIND` holds the columns for each kind. The enclosure columns are `tier`, `score`,
  `score_pref`, `err`, the rescore `full_score`/`full_err`, box type, drivers, ports, port diameter, braces, fill,
  Vb, Fb, F3 and the outer size. `render(design, size, mesh_of=None)` takes a mesh getter, and its default
  depends on the design's kind: `print_mesh` (`wg print`) or `cabinet_mesh`, which is the new
  `geometry.cabinet_preview(design, detail=1.5)`. Cabinet thumbnails are MDF-coloured with the studio's blue
  cones and orange ports. They draw only the outer shell, because the preview's inner walls and port tubes would
  show through a painter's sort. `library.json` gets `kind` only for enclosures, as `index.json` does.
  Rebuilding wgs2 and wgs3 into a temporary folder gives a `library.json` identical to the committed one apart
  from `waveopt_commit`.
- **Web.** `findings.ts` dispatches on `kindOf(run)`. An enclosure run page is drawn by `findings_enclosure.ts`,
  and `findings.ts` supplies the nav, the points, the library thumbnails and the 3D view. The view is
  `cabinet_preview` from `horn_wasm`, with colours per triangle tag. `studioUrl` takes the mode from the
  design's kind.
  - The scatter plots `obj` with chips for each tier and family. Lumped-screen and BEM-tier points sit on
    different footings (the baffle step), so the lumped ones can be hidden.
  - The cards also show the scorer's target over the SPL, the DI, the nonlinearity and cabinet figures, and the
    design parameters.
  - The kind facet is a library filter (`?kind=`) together with a box-type filter. It is shown only when both
    kinds are published, and the waveguide filters are shown only when there are waveguide runs. Searches and
    library headings change only when an enclosure run is published, so with only wgs2 and wgs3 the pages read
    as before.
  - The pure helpers (`kindOf`, `studioUrl`, `tierLabel`, `targetText`, `budgetText`, `boxSummary`,
    `subscoreRows`, `xmaxUse`, `scatterDomain`, `niceStep`, `cutListRows`, `curve`) have a vitest suite. The
    module imports no wasm, so vitest can load it.
- **By hand.** The page was checked in headless Chrome against a Vite server with a stubbed `horn_wasm`, because
  `wasm-bindgen` is not installed here, so the 3D view showed a stub box. Two runs were published to a scratch
  folder: the M8 smoke run (360 screens and two `lf-screen` solves, no shortlist) and a full dry run with
  candidates. On both, `/findings?run=…` and the searches and library views rendered with no console errors, and
  `?run=wgs3` was unchanged. No enclosure run is committed to `web/public/findings`.

<a id="m10"></a>
### M10: Documentation

**Goal.** Add `docs/enclosure-search.md` in the style of `docs/waveguide-search.md`. It covers:

- the specs table, storage and the spec interface
- the method
- the scorer formulas and thresholds
- the nonlinear and structural proxies, with references and honesty notes
- the budget from `bench.json`
- limitations, and a placeholder for learnings

**Files.**

- `docs/enclosure-search.md` (new)
- `docs/enclosure.md`: the drivers array, wiring and filters, the radiation matrix, nonlinear, and a revised
  Phase 4
- `docs/vibroacoustics.md`, `docs/studio.md`, `README.md`
- `python/tests/test_docs_stale.py` (new): the stale-statement check below

**Tests.** `python/tests/test_docs_stale.py` runs
`grep -rnI -e "one driver" -e "score: None" docs crates/horn-fem python --exclude=enclosure-search-plan.md
--exclude=test_docs_stale.py --exclude-dir=__pycache__ --exclude-dir=.venv` and asserts that the only hits are on
this allowlist:

- `python/waveopt_studio/vibro_reference.py`: the reference model's own scope ("tie braces and one driver"),
  not a statement about the enclosure solver
- the uploads note in `python/waveopt_studio/jobs.py` ("driven together as one driver"), which [M3](#m03)
  keeps for uploaded models

The test matches each allowed hit by file and text, not by line number. This plan is excluded because its
[Context](#context) records what existed on 2026-11-08 and quotes the command. The test file is excluded because
it holds the pattern and the allowed texts, so it would match itself (M0 review finding), and so are the
virtualenv and bytecode folders. Every other hit counts as a
stale statement. [M3](#m03) already rewrote the uploads paragraph of `docs/enclosure.md` (which said several
cones are "driven together as one driver") for `radiators[].driver_index`. A new allowlist entry needs a
one-line reason in the test.

**Out of scope.** Results and learnings from a full `ebs1` run; they come after the run.

**As built.** Where the code differed from the design, or the design left a choice open:

- **The grep (M0 review finding).** The command above, run with `subprocess` from the repository root. It passes
  each phrase with `-e` instead of the GNU-only `\|` alternation, and `-I` skips binary files. The test file and
  `__pycache__`/`.venv` are excluded, as the open finding asked.
- **Allowlist.** The two entries above, plus `python/tests/test_enclosure_jobs.py`, whose
  `test_upload_cones_on_one_slot_keep_the_driven_together_note` asserts the uploads note's text. Each entry has a
  one-line reason. A second assertion fails when an entry no longer matches, so the list stays exact.
- **Other hits.** When this was built the grep found nine more lines. One was stale: a comment in
  `python/tests/test_enclosure.py` said the lumped model "solves one driver until M2". The other eight were true
  statements about the single-slot case ("with one driver this reduces to the closed form", in `docs/enclosure.md`,
  `docs/vibroacoustics.md`, `crates/horn-fem/src/{circuit,response}.rs`, `crates/horn-fem/tests/physics.rs` and
  `test_enclosure.py`). They were reworded to "a single slot" (or "a single driver") rather than allowlisted, so the
  allowlist keeps to the cases the plan names. Only comments and docs changed, so the Rust output is the same.
- **`docs/enclosure-search.md`** follows `docs/waveguide-search.md`: the specs table, storage (run folder and
  published files), the spec interface, the method stage by stage, the scorer formulas and thresholds in two tables
  (with a pointer to `docs/enclosure.md` for the edge cases), both proxies with references and "what it leaves out"
  notes, the budget from the M8 `bench.json`, the ebs1 problem and rejection rules, a short "what the verify run
  showed", placeholders for results and learnings, limitations, how to run a search and the tests. The budget table
  shows the measured times next to the [estimate](#budget) above, which this section leaves as it was: 69 h
  measured against 5–9 h planned.
- **Verify-run observation.** Besides the baffle step M8 recorded, the M8 smoke screen shows that at 12 V the
  distortion term saturates often: the median THD maximum is 19–48 % per family, and the distortion subscore is 0
  for 137 of the 360 screens (all vented). The doc records this as an observation for the owner, with no change to
  the spec.
- **`docs/enclosure.md`.** The drivers array, wiring, filters, radiation matrix and nonlinearity sections were
  already written by M1–M5. This milestone changes the pointer at the top to the new doc, says that the search (not
  the studio's BEM job) runs the proxy on a BEM load, and replaces "Phase 4 (not built)" with a revised Phase 4: a
  table of what the search built in cheaper forms (N-driver network, per-cone BEM matrix, the nonlinearity proxy,
  horn-fem's coupled cavity), and what is still not built (interior modes in the radiation path, with the 1-D
  transmission line as the next step; the BEAT interior FEM and transducer; measured curves and thermal
  compression; exterior load on the walls).
- **`README.md`, `docs/studio.md`, `docs/vibroacoustics.md`.** Links to the new doc; the README's enclosure and
  findings paragraphs describe several drivers, the scorers and enclosure runs, and its crate table gains
  `horn-lem` and `horn-fem`.

<a id="budget"></a>
## Compute budget for the first `ebs1` run

Confirm these numbers with `bench` before starting.

| Stage | Solves | Each | Total |
|---|---|---|---|
| screen (lumped + NL + FEM) | 360 | 3–5 s | ~25 min |
| bem (`lf-screen`/`lf-quick`) | 60 | 40–90 s | 0.7–1.5 h |
| localsearch | 180 | 40–90 s | 2–4.5 h |
| rescore (`lf-full`) | 12 | 5–10 min | 1–2 h |

That is about 5–9 h on 4 CPUs. To bring it down: use `lf-screen`, set `N_BEM` to 16 and `LOCAL_BUDGET` to 24,
or do the horn-bem multi-RHS follow-up.

<a id="workflow"></a>
## Workflow usage

A Workflow run produces the stack, **one milestone range at a time**. Each run takes the range as arguments,
e.g. `{from: "m01", to: "m03"}`, optionally with `base` (the branch the range stacks on, e.g. `ebs/m00-plan`).
You review the PRs from one range before starting the next.

The milestones in a range run in order, because each one stacks on the one before. For each milestone the
script runs four phases:

1. **Implement.** An implementer agent creates the milestone branch on top of the previous one
   (`gh stack add ebs/mNN-…`) and implements that milestone's section of this file. It runs the
   [baseline](#baseline), the milestone's own Tests/Verify list and the
   [compatibility gate](#compatibility-gate) where it applies (M1–M6). It writes the PR body (Goal · Design
   decisions · What changed · Verification output · Out of scope) and returns
   `{branch, summary, verify_output}`.
2. **Review.** Three adversarial reviewers run in parallel. Each one is prompted to refute the implementation
   through one lens:
   - **correctness**: physics, maths, sign conventions against closed forms, edge cases
   - **compatibility gate**: old JSON in wasm (`normalize_json`) and the CLI, presets, fixtures and examples,
     single-driver numbers to 1e-9, cache keys and `design_hash`, wasm size delta
   - **tests and docs**: every new equation has a known-answer test, the acceptance tests in this file exist
     and pass, docs are updated in the same PR

   Reviewers get the diff, the plan section and the acceptance tests. They don't get the implementer's
   conclusions.
3. **Fix.** If any reviewer reports a blocking finding, a fix agent addresses the findings, and the reviewer
   that failed runs once more.
4. **Submit.** `gh stack submit` pushes the stack and opens or updates the PR, titled
   `Enclosure search M<n>: <title>`. The run logs the PR URL.

The run returns `{milestone, branch, pr_url, open_findings}` for each milestone in the range.

Review changes come forward automatically. When you push review changes to lower PRs, the next range starts
with `gh stack sync` (and `gh stack rebase` if needed), so its milestones build on the reviewed code. Each
agent gets only its milestone's section, the file list and the [conventions](#conventions). The script uses no
`Date.now()` or randomness: the milestone list and any timestamps come in through `args`, so a run can be
resumed.

A typical sequence:

1. Run M0 alone and review this plan.
2. Run `{from: "m01", to: "m03"}`, review M1–M3 and push any changes.
3. Run `{from: "m04", to: "m06"}`, which starts with `gh stack sync`, and so on up to M10.

<a id="verification"></a>
## End-to-end verification (after M10)

1. The [baseline](#baseline) commands are green on the top of the stack.
2. `target/release/horn-cli box solve preset:"2 × RS180 vented" --nonlinear --drive 12` prints two `drivers`
   and `nonlinear`. `python -m waveopt_studio solve … --tier lf-quick` prints a score and verdict for both
   scorers.
3. With reduced budgets (`N_VALID 8`, `N_BEM 2`, `LOCAL_BUDGET 4`),
   `EBS_OUT=/tmp/ebs-smoke python scripts/search/enclosure_search.py all --spec ebs1` completes and exports an STL
   and a build sheet. `all` does not publish, so then
   `EBS_OUT=/tmp/ebs-smoke python scripts/search/enclosure_search.py findings --spec ebs1 --run-id ebs1-smoke`
   writes the run to `web/public/findings` (do not commit it), and `/findings?run=ebs1-smoke` renders in
   `scripts/studio.sh`.
4. `waveguide_search.py meta --spec wgs3` shows no diff in the published wgs3 files.

<a id="risks"></a>
## Risks

| Risk | Mitigation |
|---|---|
| The schema change ripples into wasm and the UI | Mirror fields, a serde upgrade, and the [compatibility gate](#compatibility-gate) on every PR. |
| Single-driver physics drifts | A frozen closed-form comparison ([M2](#m02)), a BEM load fixture ([M3](#m03)), FEM parity fixtures ([M6](#m06)). |
| BEM cost with 3+ radiators | Vertical stacks keep the symmetry, `lf-screen`, `bench` before committing the budget, the multi-RHS follow-up. |
| The horn-fem coupled cavity with N drivers | `uniform` mode is the search path; `coupled` is generalised or errors clearly. |
| The scorers aren't credible | Every term has a formula, a ramp, and either a citation or an explicit "convention" label. Both scorers are always stored. |
| Refactoring a published pipeline | The `meta` diff and the `fs-EL-000` reproduction test ([M7](#m07)). |
| Brace volume counted twice | One rule in `bracing.apply`, with a test. |

<a id="critical-files"></a>
## Critical files

- `crates/horn-geometry/src/enclosure/design.rs`, `derived.rs`, `presets.rs`
- `crates/horn-lem/src/circuit.rs`, `load.rs`, `sweep.rs`
- `python/waveopt_studio/jobs.py`, `cabinet.py`, `enclosure_metrics.py`, `metrics.py` (`_ramp`, `spinorama`)
- `crates/horn-fem/src/cabinet.rs`, `circuit.rs`
- `scripts/search/waveguide_search.py`, `specs/wgs3.py`, `library.py`
- `web/src/findings.ts`, `box_params.ts`, `box_sketch.ts`, `box_results.ts`
