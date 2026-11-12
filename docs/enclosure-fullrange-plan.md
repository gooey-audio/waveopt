# Full-range loudspeakers: tweeters, crossovers and buildable designs (efr)

The [headless pipeline](enclosure-headless-plan.md) (ehr) predicts and searches the **bass** of a cabinet:
woofers with Thiele/Small parameters, a BEM of the cabinet to 3 kHz, and scores over 30–1500 Hz. A speaker
you can build also needs a tweeter, a crossover, and a prediction of the whole band with the baffle
diffraction and driver interaction that decide how it sounds. This plan adds those, one milestone per PR,
so that the search ends in a design you can cut, wire and listen to.

**Status.** F1 is built (see [Tweeters and active crossovers](enclosure.md#tweeters-and-active-crossovers)).
F2–F8 are open. Found while testing F1, already on `main` and to fix before F3: with a **rear**
port, the cabinet BEM's on-axis port transfer is 0.62× the cone's at 20 Hz, where a monopole
0.32 m further back gives 0.76×. That makes the bass DI negative and the baffle step about 4 dB too
large (11 dB rear against 7 dB front for the same box). Front ports agree with the monopole.

Contents: [Target](#target) · [Driver data](#driver-data) · [Model](#model) · [Milestones](#milestones) ·
[Out of scope](#out-of-scope) · [Risks](#risks)

<a id="target"></a>
## Target

- **First:** 2-way speakers, a woofer and a dome tweeter on the baffle; and a woofer with a tweeter in a
  waveguide from the studio's waveguide family. Active (DSP) crossovers first, then passive networks.
- **Later, without schema changes:** 2.5-way (already a low-pass on one woofer) and 3-way (a band-pass
  midrange in its own sub-chamber).
- **Output of a search:** the cabinet cut list with driver and port cutouts, driver positions, the
  crossover (DSP settings, later a passive schematic and parts list), predicted on-axis, listening window,
  power and in-room response, and a score.

<a id="driver-data"></a>
## Driver data

What datasheet or measured response (FRD) and impedance (ZMA) curves add over Thiele/Small parameters:

| Region | T/S parameters only | With FRD/ZMA |
|---|---|---|
| Woofer bass (below about 500 Hz) | Accurate (±1 dB): the lumped model is the right physics | Same |
| Woofer near the crossover (1–5 kHz) | Misses cone break-up and resonances (metal cones such as the RS180 peak 5–10 dB at 4–6 kHz); a low-pass must suppress them | Real response, so the crossover can be designed around it |
| Tweeter resonance and crossover (0.5–3 kHz) | Fs/Qts roll-off is roughly right | Exact, including the faceplate's effect |
| Tweeter treble (above about 5 kHz) | A flat piston: off by 2–6 dB, dome directivity unknown | Real response; off-axis files give the real directivity |
| Impedance | T/S + Le / semi-inductance: within about 10 % for most drivers | Exact. Only matters for passive crossovers |

So T/S parameters are enough to rank cabinets, tweeter positions and crossover points against each
other, but a final design, and every passive crossover, needs measured curves. Measuring the drivers you own
fits this tool well:

- **ZMA** (impedance) is easy and repeatable: a jig such as DATS or REW with a sound card, driver in free
  air. It also gives the T/S parameters.
- **FRD** (response) needs a calibrated microphone and a gated measurement (REW): on axis, and ideally
  off axis at 0–90° in 10–15° steps, with the driver on a **test baffle** of known size. The tool models
  that test baffle (BEM below, edge diffraction above) and divides it out, which leaves the driver's own
  response. Below the gate frequency (about 300–500 Hz) the response is spliced to the T/S model, which is
  exact there. Phase comes from the measurement or a minimum-phase reconstruction.
- Manufacturers (SB Acoustics, Scan-Speak, Purifi and others) publish FRD/ZMA for many drivers; datasheet
  plots can be traced.

Every driver works with T/S parameters alone (the parametric fallback), and uses FRD/ZMA when a file is
attached. The search reports which drivers ran on parametric data.

<a id="model"></a>
## Model

The response of driver k at angle θ is `P_k(f, θ) = V · H_k(f) · T_k(f) · A_k(f, θ)`:

- `H_k` the crossover transfer of the slot (active filter, gain, delay, polarity; later a passive network
  solved with the impedances),
- `T_k` the driver's own transfer (the lumped model from T/S, or the FRD spliced to it),
- `A_k(f, θ)` the cabinet's acoustic transfer per unit volume velocity of that driver.

`A_k` is where the cabinet comes in, and it does not depend on the crossover, so one acoustic solve per
cabinet and driver layout serves every crossover the search tries. `A_k` comes from two models joined in an
overlap band:

1. **Below about 4–5 kHz: the cabinet BEM** (H1–H3), with the tweeter as one more conforming radiator patch
   and its own excitation (nearly free with multi-RHS). A crossover tier (`xo`, to about 5 kHz, about 11 mm
   elements, about 15k unknowns, 1.5 GB f32 per matrix) covers the crossover region, baffle step,
   diffraction and the driver interference.
2. **Above that: driver directivity × baffle diffraction.** A rigid piston (or dome) in an infinite baffle,
   or the measured off-axis FRD, multiplied by an edge-diffraction model of the baffle (secondary sources
   along the edges, with the round-over as a frequency-dependent edge strength). It is checked against the
   BEM in the overlap band and blended there. A dense BEM of the whole cabinet cannot reach 20 kHz (about
   200k unknowns at 3 mm elements, 350 GB); fast BEM solvers stay out of scope.
3. **Waveguide tweeters** take the waveguide family's own BEM (250 Hz–20 kHz, the guide flush in a closed
   box) for their directivity, and appear in the cabinet BEM as a mouth patch below the overlap band.

Summing the slots gives the H/V orbits from 20 Hz to 20 kHz, the CTA-2034-style curves (on axis, listening
window, early reflections, sound power, predicted in-room response) and the scores.

<a id="milestones"></a>
## Milestones

Branches `bhurlow/fullrange-f<n>` (F1: `bhurlow/fullrange-t1`), PR titles `Full-range F<n>: <title>`.

### F1: Tweeters and active crossovers in the lumped model

- `DriverSlot.chamber`: `box` (default; the driver loads the cabinet) or `sealed` (its own sealed back,
  as a tweeter or a midrange with a sealed basket; the slot does not see the box pressure and adds no
  volume velocity to it). A sealed slot's T/S parameters are as mounted.
- `DriverFilter::Active { hp, lp, gain_db, delay_ms }` with optional high-pass and low-pass sections
  `{fc, order, alignment}` (Butterworth 1–4, Linkwitz–Riley 2/4/8), an ideal DSP channel. The existing
  `lowpass` and `series_inductor` filters are unchanged. A band-pass (both sections) is the 3-way midrange.
- `sim.f_hi` up to 40 kHz; per-slot SPL, excursion and power as now.
- Tweeters in the driver catalogue, from manufacturer datasheets.
- Tests: an LR4 woofer and tweeter with identical ideal drivers sum flat (±0.01 dB) and in phase; a sealed
  slot's response does not change with the box; a high-passed tweeter's excursion and power fall at
  2nd-order or faster below fc.

### F2: Driver response data (FRD/ZMA) and a measurement guide

- `Driver.data`: optional `frd` (on axis; optional off-axis set by angle and plane), `zma`, and the
  measurement conditions (`infinite_baffle`, `test_baffle {w, h, x, y, edge}`, `free_air`; distance,
  voltage). Files in the common text formats (frequency, dB, phase).
- A driver library on disk and in the Blob store (`drivers/<name>/driver.json`, `*.frd`, `*.zma`), so your
  measured inventory is one folder.
- Splice: T/S model below the measurement's lowest valid frequency, FRD above, over a crossfade band;
  minimum-phase reconstruction (Hilbert transform) when the phase is missing; test-baffle de-embedding with
  the F4 diffraction model.
- `horn-cli driver import|check|show`, and `docs/driver-measurement.md`: REW procedure, jig, gating,
  test baffle, file naming.

### F3: Crossover-band BEM with the tweeter

- An `xo` tier (200 Hz–5 kHz, about 11 mm elements, graded finer at small radiators) in `box bem`.
- The result keeps every slot's transfers (`A_k` on the arcs and on axis), not only their sum, so a
  crossover change re-sums without a new BEM run (the studio and the search both use this).
- Parity: the tweeter patch's radiation impedance against a baffled piston; a 2-way's mutual coupling
  against monopoles at low ka.

### F4: High-frequency model and the full band

- Piston/dome directivity, an edge-diffraction model of the rounded box, the blend with F3 in the overlap
  band, and waveguide-tweeter directivity from the waveguide BEM.
- Validation: the diffraction model against the BEM in the overlap band (on axis within 1 dB, ±30° within
  1.5 dB), and against published baffle-diffraction curves.

### F5: Full-range response and scores

- Sum the slots through their crossovers; acoustic offsets (the depth of each acoustic centre).
- CTA-2034-style curves from the H/V orbits; the preference score over 100 Hz–16 kHz (NBD on axis and PIR,
  smoothness, LFX) plus crossover terms: vertical lobing within ±15°, tweeter excursion and power at the
  crossover, woofer break-up suppression (with FRD).

### F6: 2-way search and export

- `specs/efr1.toml` (woofer + dome tweeter) and `specs/efr2.toml` (woofer + waveguide tweeter). Knobs: the
  cabinet, the tweeter's height and offset, the crossover frequency, alignment and order, tweeter level,
  delay and polarity, the waveguide preset.
- The acoustic solve per cabinet is reused for every crossover tried (an inner, cheap crossover
  optimisation per cabinet).
- Export: cut list with driver cutouts (diameter, recess) and positions, the DSP settings sheet, curves.

### F7: Passive crossovers

- Network topologies per section (1st–4th order, an L-pad, a Zobel and a notch), solved with the ZMA (or
  the parametric impedance) so the real load is in the transfer. Values fitted to the F6 active target and
  snapped to E12/E24 parts; component tolerances checked.
- Export: schematic, parts list with power ratings, the impedance seen by the amplifier.

### F8 (later): 2.5-way and 3-way

- Band-pass midranges in a sealed sub-chamber of its own volume (a second box element), spec families for
  2.5-way and 3-way floorstanders.

<a id="out-of-scope"></a>
## Out of scope

Fast BEM (multipole, H-matrices) for full-band cabinet solves; room modelling beyond the PIR estimate;
nonlinear distortion (ebs M5 is parked); UI changes in the studio until F5 (designs stay valid JSON the
studio already loads).

<a id="risks"></a>
## Risks

- **The treble depends on driver data.** Parametric tweeters rank designs; final designs need FRD/ZMA. The
  search says which drivers had data.
- **The overlap band.** If the BEM and the diffraction model disagree there, the blend hides an error. F4's
  validation gate is set in the overlap band itself.
- **`xo` tier cost.** About 15k unknowns per cabinet; with the crossover optimised inside each cabinet,
  only cabinets cost BEM runs.
