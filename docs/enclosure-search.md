# Enclosure search

`scripts/search/enclosure_search.py` searches loudspeaker enclosures: the cabinet size, the driver layout, the
ports, the fill and the bracing. It screens every design with the lumped model, a nonlinearity proxy and a coarse
panel FEM, then runs a BEM of the real cabinet on the best ones, a local search, a final rescore and a Pareto
selection. It is the enclosure counterpart of the [waveguide search](waveguide-search.md), and it shares that search's
machinery (`scripts/search/common.py`). The plan it was built from, milestone by milestone, is
[enclosure-search-plan.md](enclosure-search-plan.md).

The problem each search solves (drivers, cabinet ranges, families, knobs, rejection rules, target) is a **spec** in
`scripts/search/specs/`:

| Spec | Run | Problem |
|---|---|---|
| `ebs1` | not run yet | Two Dayton Audio RS180-8 woofers in an 18 mm MDF floorstander: vented with both woofers in parallel (V2P), vented 2.5-way (V25) or closed (C2). See [ebs1](#ebs1-two-rs180-8-in-a-floorstander). |

Published runs appear at **`/findings`** next to the waveguide runs. An enclosure run page plots target error
against score, and each shortlisted cabinet gets a card: SPL (lumped and BEM), group delay with its audibility
threshold, excursion against Xmax, port velocity, polars and DI, the subscores and the build sheet.
**Open in enclosure modeller** sends a design to `/studio?mode=enclosure#d=…`. The library has a kind filter and a
box-type filter, and shows each cabinet as a thumbnail.

Contents: [Storage](#how-a-search-is-stored) · [Spec interface](#the-spec-interface) · [Method](#method) ·
[Scores](#what-is-scored) · [Proxies](#the-nonlinearity-and-structural-proxies) · [Budget](#compute-budget) ·
[ebs1](#ebs1-two-rs180-8-in-a-floorstander) · [Limitations](#limitations) · [Running a search](#running-a-search)

## How a search is stored

A run folder (`EBS_OUT`, by default `runs/enclosure-search`) holds the raw results. Every stage reads the files
of the stages before it and can be rerun, so a stopped run resumes where it left off.

| File (under the run folder) | Written by | What |
|---|---|---|
| `results/bench.json` | `bench` | Timings of one lumped + nonlinear solve, one FEM and one BEM per tier, and the stage estimate for the spec's budgets. |
| `results/<build>/samples.json` | `sample` | Every Latin hypercube draw per family, with its knob values, synced design and rejection reasons. |
| `results/<build>/screen.json` | `screen` | The lumped screen of every valid draw (tier `lumped`). |
| `results/<build>/bem.json` | `bem`, `localsearch` | The BEM-tier records: the top `N_BEM` samples per family, then every local-search step. |
| `results/<build>/localsearch.json` | `localsearch` | Two coordinate-search runs per family: start, objective, every step, best. |
| `results/<build>/finalists.json` | `rescore` | The start and best of every run at `RESCORE_TIER`. |
| `results/<build>/selection.json` | `select` | The Pareto front of the finalists and the ranked candidates, with the rule written out. |
| `candidates/<build>/<rank>-<id>/` | `export` | `design.json`, `cabinet.stl` (from `horn-cli box preview --stl`) and `build-sheet.md`. |
| `.cache/jobs/`, `.cache/structure/` | every BEM and FEM | The BEM radiation solves (cached by radiation geometry) and the structural figures (cached by design). |

Each record carries `score` (the spec's `SCORER`), `score_pref`, `target_error_db`, both `scores`, the
subscores and figures, a few lumped `derived` values (Vb, Fb, Fc, Qtc, F3/F6/F10, port length and velocity,
excursion, max SPL), a nonlinearity summary (THD, H2, H3, compression, chuffing risk) and the structural figure.
BEM and rescore records also keep the curves the explorer draws, the BEM figures (baffle step, F3, DI) and the mesh
size. Every stage file has a `provenance` block: the WaveOpt commit, the binary hashes, the backend, the threads and
the tier table. A dry run writes `dry-run(<tier>)` as its tier, and a stage file of another tier starts again rather
than mixing the two.

`enclosure_search.py findings` publishes a run into the same files as the waveguide search (see
[waveguide-search.md](waveguide-search.md#how-a-search-is-stored)):

| File (under `web/public/findings/`) | What, for an enclosure run |
|---|---|
| `index.json` | The run's entry, with `kind: "enclosure"`. A missing `kind` means a waveguide run. |
| `<run>/run.json` | `kind`, `scorer`, `target`, `objectives`, `trade`, `drive_v`, `nl_drive_v`, the nominal weights of both scorers, `families`, `notes`, `search`, `provenance`, and per build its tiers, selection rule, sampling and local-search statistics, finalists and candidates (each with its `full` rescore, curves, structure, nonlinearity and build sheet). |
| `<run>/<build>-points.json` | Every evaluated design once, at the highest tier it reached: id, family, origin, tier, score, `score_pref`, target error, F3 (lumped and BEM), Vb, Fb, driver count, box type, ports, braces, 50 points of SPL / BEM SPL / group delay, the subscores and the design. |
| `<run>/library.json`, `<run>/thumbs/*.webp` | The library rows (enclosure columns: tier, scores, rescore, box type, drivers, ports, port diameter, braces, fill, Vb, Fb, F3, outer size) and cabinet thumbnails. |

`findings` is not part of `all`, because it writes into the repository. It publishes whatever stages exist, so a
run that stopped after `screen` or `bem` shows its points with an empty shortlist.

## The spec interface

A spec is a Python module of globals, as the waveguide specs are. `scripts/search/specs/ebs1.py` is the reference.

| Name | What |
|---|---|
| `ID`, `TITLE` | Run id and title. |
| `N_VALID`, `N_BEM`, `N_SELECT`, `MAX_PER_FAMILY`, `LOCAL_BUDGET` | Valid samples per family, BEM solves per family, candidates, the per-family cap, solves per local-search run. `EBS_N_VALID`, `EBS_N_BEM`, `EBS_LOCAL_BUDGET` and `EBS_N_SELECT` override them. |
| `SCREEN_TIER`, `RESCORE_TIER` | The BEM tier of `bem` and `localsearch` (e.g. `lf-screen`) and of `rescore` (e.g. `lf-full`). |
| `SCORER`, `TARGET` | The headline scorer (`flat` or `preference`; both are always stored) and the scorer's target (see [Scores](enclosure.md#scores)). |
| `DRIVE_V`, `NL_DRIVE_V` | The sweep voltage, and the drive of the nonlinearity proxy and of the headroom term. |
| `OBJECTIVES` | One key to minimise and one to maximise, e.g. `(("target_error_db", "min"), ("score", "max"))`. |
| `TRADE` (optional) | Units of the max objective worth one unit of the min objective in the local-search objectives. |
| `BUILDS` | Per build: title, `seed_offset`, base design, extra knobs, families, assumptions. |
| `FAMILIES` | Per family: name, `blurb`, `set` (design paths fixed for the family) and `knobs`. |
| `COMMON_KNOBS` | `(path or derived name, lo, hi)` for every family. A path is a design path (`cabinet.width`, `box.fb`); a derived name is mapped by `build_design`. |
| `CATEGORICAL`, `DERIVED` | Categorical knobs run 0–1 and pick from their list; `DERIVED` lists the knob names that are not design paths. |
| `STRUCTURE` | `{"bracing": kind, "settings": {...}}`: the bracing kind the `bracing.*` knobs drive, and horn-fem settings laid over `vibroacoustics.SEARCH_STRUCTURE`. |
| `build_design(build, fam, values)` | The synced design for a set of knob values. It uses `explore.put` and ends with `bracing.apply`, which runs `enclosure_sync`. |
| `reasons(build, design, values)` | The spec's rejections of a design that `box check` accepts, each starting with its kind (`port: …`). It gets the knob values so it can reject a driver that sync moved. |
| `seed_offset(build)` | Per-build seed offset. |
| `SEARCH` | The explorer's metadata: `question`, `constraints`, `limitations`, `tags`. |

## Method

1. **Bench** (`bench`). Times one lumped + nonlinear solve, one structural FEM, and one BEM solve at each tier in a
   fresh job cache, on the first valid design of a fixed sequence. It writes `bench.json` after each tier, with the
   estimate (solves × seconds per stage) for the spec's budgets. Run it before committing to a budget.
2. **Sample** (`sample`). Each family draws a Latin hypercube (`common.lhs_sample`, seed
   `20261108 + 1000·seed_offset + family index`) until `N_VALID` designs pass, in this order:
   - `build_design`, which runs `bracing.apply` and so `enclosure_sync` (net volume, port length, clamped slots);
   - `horn-cli box check` (driver and filter ranges, cone overlaps, ports that don't fit);
   - the spec's `reasons()`;
   - horn-fem's check of the structural screen (braces that hit an opening, overlapping openings).

   Rejections are kept with their reasons and counted by kind.
3. **Screen** (`screen`). Every valid draw gets the lumped solve with the
   [nonlinearity proxy](enclosure.md#nonlinearity-proxy) at `NL_DRIVE_V`, the
   [structural metric](vibroacoustics.md#bracing-as-a-search-knob), and both scorers. This is the lumped half-space
   response, with no baffle step.
4. **BEM** (`bem`). The top `N_BEM` screened designs per family (Pareto members over `OBJECTIVES` first, then by
   utility) are solved at `SCREEN_TIER` with horn-bem: one solve per driver slot and one for the port group, which
   gives the full radiation matrix ([enclosure.md](enclosure.md#cabinet-radiation-bem)). The search then solves the lumped
   model on that load with the nonlinearity proxy, and scores it with the spec's target, the BEM H/V orbits and the
   structural figure. The job caches by radiation geometry, so a later step that changes only Fb, the fill, the
   filter or the bracing reuses the BEM solve. `--limit N` caps the new solves of one call.
5. **Local search** (`localsearch`). Each family gets two `common.coordinate_search` runs in its unit cube on the BEM
   tier, `LOCAL_BUDGET` solves each, with the waveguide search's steps (0.12, down to 0.02):
   - the *min-leaning* run starts from the design with the least target error among those at or above the family's
     median score, and minimises target error plus 1/`TRADE` per score point below the median;
   - the *max-leaning* run starts from the best score among designs at or below the median target error, and
     maximises score less `TRADE` points per dB of target error above the median.

   A rejected step costs no solve.
6. **Rescore** (`rescore`). The start and the best design of every run are solved again at `RESCORE_TIER`, with the
   H/V polars kept.
7. **Select** (`select`). `common.pareto` and `common.select_by_utility` over the rescored `OBJECTIVES`: `N_SELECT`
   candidates, at most `MAX_PER_FAMILY` per family, Pareto members first, ranked by normalised score minus
   normalised target error.
8. **Export** (`export`). Each candidate gets `design.json`, `cabinet.stl` and `build-sheet.md`: a butt-joint cut
   list (front and rear full size, sides between them, top and bottom between the sides, braces between the side
   walls), driver and port positions, the port, the braces, starting values for a 2nd-order Butterworth low-pass into
   Re (L = √2·Re/ω0, C = 1/(√2·Re·ω0), labelled as a starting point, not a crossover design), Vb, Fb, F3 (lumped,
   and BEM when rescored) and the figures.
9. **Findings** (`findings`). Publishes the run to `/findings` (see [storage](#how-a-search-is-stored)).

`all` runs `sample` to `export`. `--dry-run` replaces every BEM solve with the lumped evaluator, for tests and smoke
runs. `check_pin` refuses a dirty checkout unless `EBS_ALLOW_DIRTY` is set.

## What is scored

Every design gets both scorers of `python/waveopt_studio/enclosure_score.py`. The full definitions, defaults and
edge cases are in [enclosure.md](enclosure.md#scores); this is the summary. Each term is a ramp, `ramp(x, good, bad)`:
1 at `good`, 0 at `bad`, linear between (`metrics._ramp`). Terms with no input are left out and the other weights are
renormalised to 100. A score of 80 or more is Excellent, 65 Good, 50 Fair, below that Problematic. The thresholds
are screening heuristics, not a standard; the ones without a citation are labelled conventions.

**Inputs.** `P(f)`, the on-axis complex pressure without the propagation delay: the BEM pressure inside the BEM band
(the lumped one, scaled at the band edge, outside it; only the lumped one on the screen). Excursion, port velocity,
power and max SPL come from the lumped model; the PIR and sound power from the BEM orbits (`metrics.spinorama`);
THD and compression from the nonlinearity proxy; and the structural figure from horn-fem.

| Term | Formula | Source |
|---|---|---|
| target error | `ramp(e, 1, 6)` dB; e is the weighted RMS of smoothed SPL − target − L\* (L\* a level fit) from max(band low, 2·F3 target) to the band top | convention |
| extension | `0.5·ramp(f3, t3, 1.8·t3) + 0.3·ramp(f6, …) + 0.2·ramp(f10, …)`; F6/F10 targets default to the B4 ratios 0.872 and 0.760 of F3 | B4 alignment |
| ripple | `sqrt(ramp(pp, 1.5, 8)·ramp(rough, 0.3, 2.0))`; rough = RMS(S₁/₁₂ − S₁/₃) | convention |
| time domain | `0.6·ramp(gd_excess, 0.5, 2.0) + 0.4·ramp(decay_cycles, 2.5, 7)`; `gd_excess` is the largest ratio of group delay to the audibility threshold (500 Hz 3.2, 1 k 2.0, 2 k 1.0, 4 k 1.5, 8 k 2.0 ms; max(3.2 ms, 1/f) below 500 Hz); `decay_cycles` counts cycles to −20 dB after an octave band-pass at max(Fs, Fc, Fb) | Blauert & Laws 1978; below 500 Hz a convention |
| headroom | `0.4·ramp(x_margin_db, 6, −6) + 0.25·ramp(v_port, 8, 20) + 0.15·ramp(P/Pe, 0.5, 1.5) + 0.2·ramp(max_spl − target, 0, −8)`, at `NL_DRIVE_V` | convention |
| distortion | `0.7·ramp(THD_max, 1 %, 10 %) + 0.3·ramp(compression at max(Fs, Fc, Fb), 0.5, 3 dB)` | nonlinearity proxy |
| structure | `ramp(panel_rad_rel_db, −30, −12)` | structural proxy |
| summation gate | with several slots, the score × `ramp(summation_db, −6, −20)`, the median over the error band of the lumped \|Σ p_k\| against Σ\|p_k\| | convention |

`flat` weights: target error 30, extension 15, ripple 15, time domain 15, headroom 15, distortion 10, structure 10
(110, always renormalised).

`preference` is a "preference proxy" built from Olive 2004 terms, limited to 20 Hz–3 kHz:

| Term | Ramp | Weight |
|---|---|---|
| `nbd_on`, `nbd_pir` | narrow-band deviation of the 1/20-oct curve in ½-oct bands from 100 Hz, `ramp(nbd, 0.15, 0.6)` | 20, 15 |
| `sm` | r² of the PIR against log f, `ramp(sm, 0.9, 0.4)` | 10 |
| `lfx` | `ramp(log10(f6_SP/300), log10(30/300), log10(120/300))`; f6_SP is where the sound power first falls 6 dB below its 300 Hz–3 kHz mean | 15 |
| `tilt` | `ramp(\|PIR slope − want\|, 0.25, 1.5)` dB/oct, want = −0.5 with orbits | 10 |
| time domain, headroom, distortion | as above | 10 each |

Without orbits (the screen), the PIR and sound power are the on-axis curve. `figures.pref_proxy = 12.69 − 2.49
NBD_ON − 2.99 NBD_PIR − 4.31 LFX + 2.32 SM_PIR`, with LFX = log10(f6_SP / 1 Hz), is reported for information only.

## The nonlinearity and structural proxies

Both proxies are figures for comparing designs inside one search, not predictions of a measurement.

**Nonlinearity proxy** (`crates/horn-lem/src/nonlinear.rs`, details in
[enclosure.md](enclosure.md#nonlinearity-proxy)). A single-tone RK4 of the lumped network (every slot, its wiring,
filter and polarity, the box and the port) at 8 frequencies from 0.7·f_res to 200 Hz, at `NL_DRIVE_V`. The driver
curves are generic Klippel-style shapes scaled to Xmax, with ξ = x/Xmax:

- Bl(x) = Bl0·(1 − a1·ξ − a2·ξ²), a2 = 1 − `bl_xmax_ratio` (default 0.82), a1 = `bl_asym` (0)
- Kms(x) = Kms0·(1 + β(ξ² + ξ⁴)/2), β = 1/`cms_xmax_ratio` − 1 (default 0.75), so Cms(±Xmax)/Cms0 = 0.75
- Le(x) = Le0·(1 − c1·ξ), c1 = `le_xmax_asym` (0.2), with the reluctance force ½i²·dLe/dx

The port has Ingard & Ising's nonlinear orifice loss, `Rap + k_e·ρ|v_p|/S_p` in the frequency domain and
`(3π/8)·k_e·ρ|v|v` in the RK4 (k_e 1.0, 0.7 or 0.5 for no, one or two flanged ends, halved for a radiused flare).
Outputs are H2, H3 and THD of the radiated volume velocity (harmonic n weighted by n), compression of the
fundamental against the linear model, port compression, and the port Strouhal number St = d/(2π·x_port), with a
chuffing risk below 0.3.

What it leaves out, and how to read it:

- The curve shapes are generic. They are not measured curves for any driver, so they rank designs on how hard they
  drive the cone towards Xmax, not on how a particular motor behaves.
- No thermal compression (no voice-coil heating), no port turbulence noise SPL, no semi-inductance, and always the
  lumped radiation load.
- Beyond ±2·Xmax the Bl and Le curves are held and Kms keeps stiffening, so results at those excursions are an
  extrapolation; notes flag them.
- The St < 0.3 rule is an onset estimate from the port literature; the chuffing risk is a note with no weight of its
  own, because the port's loss is already in `compression_db`.

**Structural proxy** (`vibroacoustics.structural_metric`, details in
[vibroacoustics.md](vibroacoustics.md#bracing-as-a-search-knob)). horn-fem with `SEARCH_STRUCTURE` (10 divisions, 48
modes, uniform pressure, 24 frequencies from 60 Hz to 1 kHz, no radiation, no unbraced comparison) over the design's
braces, then

`panel_rad_rel_db = 10·log10(⟨ρc·Σ A|v|²⟩ / ⟨P_direct⟩)` over 100 Hz–1 kHz, with P_direct the half-space power of the
lumped source.

What it leaves out, and how to read it:

- The radiation efficiency is taken as 1, which overstates panels below coincidence. Read the figure as an upper
  bound for comparing layouts of one cabinet.
- 24 frequencies can fall between narrow panel resonances: against 96 they moved the figure by 0.3–3.1 dB.
- On the presets the baffle dominates the total, so tie braces quieten the side walls by 13–19 dB but move the total
  by tenths of a dB. The structure term therefore separates cabinets more than brace layouts.
- Driver magnets, crossover parts and port tubes are not in the model; panel edges are clamped, the material is
  horn-fem's default MDF.

**References.**

- G. A. Olive, "A Multiple Regression Model for Predicting Loudspeaker Preference Using Objective Measurements:
  Part II – Development of the Model", AES 117th Convention, 2004.
- J. Blauert and P. Laws, "Group delay distortions in electroacoustical systems", J. Acoust. Soc. Am. 63(5), 1978.
- B. R. Glasberg and B. C. J. Moore, "Derivation of auditory filter shapes from notched-noise data", Hearing
  Research 47, 1990 (the ERB smoothing option).
- W. Klippel, "Tutorial: Loudspeaker Nonlinearities – Causes, Parameters, Symptoms", J. Audio Eng. Soc. 54(10), 2006.
- U. Ingard and H. Ising, "Acoustic Nonlinearity of an Orifice", J. Acoust. Soc. Am. 42(1), 1967.
- N. B. Roozen et al., "Vortex sound in bass-reflex ports of loudspeakers", J. Acoust. Soc. Am. 104(4), 1998.
- J. Vanderkooy, "Nonlinearities in Loudspeaker Ports", AES 104th Convention, 1998.
- A. Salvatti, A. Devantier and D. J. Button, "Maximizing Performance from Loudspeaker Ports", J. Audio Eng. Soc.
  50(1/2), 2002.

## Compute budget

From `bench.json` of the M8 verify run (4 CPUs, horn-bem f32, WaveOpt 0aa9750). The bench design is a V2P cabinet,
264 × 733 × 342 mm, with two 42 mm rear ports and three radiator groups (two cones and the ports); it keeps the x
mirror plane.

| Stage | Solves (ebs1 defaults) | Each, measured | Total | Plan estimate, each |
|---|---|---|---|---|
| screen (lumped + NL + FEM) | 360 | 0.32 s (lumped + NL 0.037 s, FEM 0.28 s) | 0.03 h | 3–5 s |
| bem (`lf-screen`) | 60 | 894 s (8 381 triangles) | 14.9 h | 40–90 s |
| localsearch (`lf-screen`) | 180 | 894 s | 44.7 h | 40–90 s |
| rescore (`lf-full`) | 12 | 2 736 s (8 204 triangles) | 9.1 h | 5–10 min |
| **total** | | | **68.7 h** | 5–9 h |

The cost of a BEM solve depends on the mesh, and small ports refine it. Two sampled V2P cabinets with larger ports
meshed to 3 369 and 4 288 triangles and took 141 s and 203 s at `lf-screen`, so the cost per design varies about
sixfold. On those cabinets the default budget is about a fifth of the estimate.

To bring a run down:

- lower `EBS_N_BEM` and `EBS_LOCAL_BUDGET` (e.g. 8 and 12: 24 + 72 BEM solves);
- the local-search steps that change only Fb, fill, the filter or the bracing reuse a cached BEM solve;
- more cores, or the horn-bem multi-right-hand-side follow-up (one factorisation for all radiator groups);
- a smallest port size that meshes coarser.

## ebs1: two RS180-8 in a floorstander

### Problem

| | ebs1 / w2 |
|---|---|
| Drivers | 2 × Dayton Audio RS180-8 (datasheet T/S, generic nonlinear curves, Xmax 6 mm), a vertical stack on the baffle centre line (x = 0 keeps the BEM mirror plane) |
| Cabinet | 18 mm MDF; W 200–320, H 650–1000, D 250–420 mm, edge radius 6–25 mm |
| Box | Ql 7, Qp 100; fill none / light / heavy |
| Port | 1–2 round ports, one flanged end, 40–100 mm, Fb 28–48 Hz, front (below the woofers) or rear |
| Bracing | 0–2 side-to-side tie braces (`ties_x`) at mid depth, 20–40 mm square |
| Response | 2.83 V / 1 m / half space, sweep 10 Hz–2 kHz |
| Target | `flat`, band 30–1500 Hz, 1/6-oct smoothing, F3 38 Hz, max SPL 102 dB |
| Drive | nonlinearity proxy and headroom at 12 V |
| Tiers | screen `lumped`, BEM `lf-screen`, rescore `lf-full` |
| Budgets | `N_VALID 120`, `N_BEM 20`, `LOCAL_BUDGET 30`, `N_SELECT 6`, `MAX_PER_FAMILY 2`, `TRADE 6` |

| Family | What it is | Its knobs, beyond the shared ones |
|---|---|---|
| V2P | both woofers full range in parallel, vented | `box.fb`, `port_d`, `port_y_u`, `box.port.count`, `box.port.position` |
| V25 | vented 2.5-way: the lower woofer through a 2nd-order low-pass at 150–600 Hz (log-uniform) | the port knobs and `lp_fc_oct` (fc = 150 Hz · 2^knob) |
| C2 | both woofers full range in parallel, closed | none |

The shared knobs are the cabinet width, height, depth and edge radius, `driver_top` (outer top edge to the upper
woofer's centre, 60–200 mm), `driver_gap` (centre to centre, 170–260 mm), the fill, `bracing.count` and
`bracing.section_mm`. `port_y_u` places the port row in its span: the whole rear panel, or on the baffle from the
bottom to 10 mm below the lower cone.

`TRADE 6` is a convention: in the flat scorer the target-error term is 30 points over a 1 → 6 dB ramp, so 1 dB of
target error is worth about 6 points.

**Rejections** (on top of `box check` and horn-fem's check):

- `driver`: sync moved a woofer, because it does not fit where `driver_top` and `driver_gap` put it;
- `port`: no room below the woofers, an Fb the box cannot reach, or a port longer than the inner depth − 30 mm;
- `bracing`: a tie brace crosses a port tube that reaches past it;
- `volume`: Vb < 15 L, and `shape`: H/W < 2. These two never bind inside the ebs1 ranges (H/W ≥ 650/320 = 2.03, the
  smallest box nets about 20 L); they stay as guards.

### What the verify run showed

The M8 verify run sampled and screened all three families and solved two V2P designs at `lf-screen`. It is a smoke
run, not a result:

- Rejections by kind (a draw can have several): V2P port 65, driver 32, check 19, bracing 4, FEM 1; V25 port
  62, driver 34, check 18, bracing 9, FEM 1; C2 driver 35, FEM 1. The driver rejections are mostly a `driver_top`
  too small for the cone (below about 81 mm the upper woofer never fits).
- Screen scores (flat, lumped): V2P 67.5–82.3 (median 74.6, target error 0.73–0.89 dB), V25 44.8–69.0 (median
  53.3, 1.74–3.56 dB), C2 66.3–73.4 (median 69.5, 1.04–1.09 dB).
- **The BEM tier scores the baffle step.** The two V2P cabinets fell from flat 79 at the screen (0.8 dB target
  error) to 54 and 57 at `lf-screen` (2.3–2.4 dB): the free-standing cabinet's 9–10 dB baffle step counts as target
  error. At the BEM tier the flat target therefore favours V25, whose low-pass acts as baffle-step compensation.
  Whether to keep the flat target or use a shelf (`kind: table`) is a decision to make before the run.
- **At 12 V the distortion term saturates often.** The median THD maximum was 48 % (V2P), 44 % (V25) and 19 % (C2),
  mostly below Fb in the vented boxes, where port loss and excursion are largest. The distortion subscore was 0 for
  137 of the 360 screens (all vented). A lower `NL_DRIVE_V` or a wider THD ramp would make it discriminate more.

### Results

Not run yet.

### Learnings for the next run

To be written after the first full ebs1 run.

## Limitations

- **Lumped interior.** The radiation path still models the box as a lumped compliance (no standing waves along a
  tall cabinet); horn-fem's cavity modes feed only the structural figure.
- **Generic driver nonlinearity** and no thermal compression or port noise (see the
  [proxies](#the-nonlinearity-and-structural-proxies)).
- **The structural figure** is a coarse upper bound dominated by the baffle.
- **horn-bem only.** BEAT returns no per-tag forces, so it cannot build the coupling matrix. The BEM is the rigid
  cabinet in free space: no floor, no room, and the axis point is on cone 0.
- **The screen and the BEM tier are on different footings.** The screen scores the half-space lumped response; the
  BEM tier scores the cabinet with its baffle step. Compare designs within a tier.
- **The 2.5-way filter is an ideal voltage transfer.** The build sheet's LP2 values are a starting point into Re,
  not a crossover design for the driver's real impedance.
- **Scores are proxies.** The preference proxy uses Olive's terms on a band (20 Hz–3 kHz) and data (lumped or
  low-frequency BEM) Olive's model was not fitted to.
- **Budgets.** The default ebs1 budgets are about 69 h on 4 CPUs (see [Compute budget](#compute-budget)).

## Running a search

```bash
cargo build --release -p horn-cli -p horn-bem          # and scripts/setup-local.sh for python/.venv
EBS_OUT=runs/enclosure-search/<run-id> python/.venv/bin/python scripts/search/enclosure_search.py bench --spec <spec>
EBS_OUT=runs/enclosure-search/<run-id> python/.venv/bin/python scripts/search/enclosure_search.py all --spec <spec>
EBS_OUT=runs/enclosure-search/<run-id> python/.venv/bin/python scripts/search/enclosure_search.py findings \
  --spec <spec> --run-id <run-id> --title "…"
```

1. Copy `scripts/search/specs/ebs1.py` and edit the base design, `BUILDS`, `FAMILIES`, the knob ranges, `reasons()`,
   the target and `SEARCH` (question, constraints, limitations, tags): the explorer shows it next to the results.
2. Run `bench` and check its estimate against the time you have. Lower the budgets with `EBS_N_VALID`, `EBS_N_BEM`,
   `EBS_LOCAL_BUDGET` and `EBS_N_SELECT`.
3. Each stage can also run alone: `bench`, `sample`, `screen`, `bem [--limit N]`, `localsearch`, `rescore`, `select`,
   `export`, `findings`. `--build` and `--family` restrict a stage. `--dry-run` swaps in the lumped evaluator, for
   checking a spec end to end in seconds.
4. `findings` writes `web/public/findings/<run-id>/`, adds the run to `web/public/findings/index.json` and builds its
   library rows and cabinet thumbnails. `--note` adds a caveat above the run. Commit those files and deploy; the
   explorer lists the run automatically.

## Tests

| Command | What it checks |
|---|---|
| `python/.venv/bin/pytest python/tests/test_search_specs.py -k "ebs1 or cabinet_preview or library"` | ebs1: mid-value designs of every family sync, validate and solve; the categorical ends; the 2.5-way low-pass on slot 1 only; `bracing.count 0` writes no structure; the rejection rules and the port-length and brace/port boundaries; the build-sheet helpers (LP2 values, cut list); `--dry-run` end to end with seed determinism; publishing a dry run; cabinet thumbnails; waveguide library rows unchanged |
| `python/.venv/bin/pytest python/tests/test_search_common.py` | the shared machinery: Pareto, utility selection and the per-family cap, LHS determinism (reproduces wgs3's `fs-EL-000`), coordinate search on a quadratic, `index_entry` and `kind` |
| `python/.venv/bin/pytest python/tests/test_enclosure_score.py python/tests/test_bracing.py` | the scorers and the structural metric (see [enclosure.md](enclosure.md#tests) and [vibroacoustics.md](vibroacoustics.md#api-and-tests)) |
| `python/.venv/bin/pytest python/tests/test_docs_stale.py` | no stale "single driver only" or "no score" statements left in `docs`, `crates/horn-fem` and `python`, apart from a short allowlist with reasons |
| `cd web && npx vitest run tests/findings_enclosure.test.ts` | the explorer's pure formatting helpers for enclosure runs |
