# Enclosure modelling

For panel flex, brace comparisons and coupled internal pressure, see
[Cabinet vibration](vibroacoustics.md). This is a separate structural analysis;
the radiation workflow below continues to use rigid cabinet walls.

For the enclosure search (cabinets, ports, driver layouts and bracing, screened, solved with BEM and
published to `/findings`), see [Enclosure search](enclosure-search.md); the plan it was built from is
[enclosure-search-plan.md](enclosure-search-plan.md).

The studio's second design family is the loudspeaker enclosure: one to four drivers in a closed,
vented or passive-radiator box. It works the way VituixCAD's Enclosure tool does: a lumped
Thiele/Small model with Qa/Ql/Qp losses that updates as you drag. On top of that, the
studio can model how the real cabinet radiates, in the style of Boundary Lab. The cabinet
exterior is solved with BEM, and those results feed back into the lumped circuit.

Switch with **Waveguide | Enclosure** in the top bar. Undo, the link in the address bar,
and save/load all work in both modes, because every enclosure design carries
`"kind": "enclosure"`.

## What you get

| Instant (wasm, as you drag)                             | Simulate (BEM, server)                               |
| ------------------------------------------------------- | ---------------------------------------------------- |
| SPL: total, cone, port (2π or 4π, at your voltage)      | On-axis SPL of the real cabinet in free space         |
| Impedance magnitude and phase                           | Baffle step (BEM − lumped) and its frequency         |
| Cone excursion with Xmax, passive-radiator excursion    | Low-frequency polars and DI from the H/V orbits       |
| Port air velocity with 10 / 17 m/s guides               | Radiation impedance of the cone and port, including mutual coupling |
| Group delay, input power and current                    | Free-space F3 relative to the 4π bass level           |
| Max SPL (Xmax, thermal and PR-Xmax limits)              | Max SPL including the baffle step                     |
| Fb, Fc/Qtc, port length, F3/F6/F10, η0, sensitivity     | Score and verdict, `flat` and `preference` (see [Scores](#scores)) |

After a BEM run, the radiation load stays attached to the design. Edits to the driver or
box (Fb, port, losses, driver parameters) re-solve the BEM curve instantly in the browser.
Edits to the cabinet, the radiator positions or sizes, or the listening distance need a new
**Simulate**. The job cache is keyed on those inputs only, so going back to an earlier
cabinet costs nothing.

## Design JSON

Units follow driver catalogues: Ω, mH, Hz, L, cm², mm, g. Example (abridged):

```json
{
  "kind": "enclosure",
  "name": "Vented 20 L",
  "drivers": [{"driver": {"preset": "Dayton Audio RS180-8", "re": 6.4, "le": 0.73,
                          "fs": 35.7, "qms": 1.22, "qes": 0.42, "vas": 24.4,
                          "sd": 124.7, "xmax": 6.0, "pe": 60},
               "x": 0, "y": 70, "polarity": "normal", "filter": {"kind": "none"},
               "displacement_l": null}],
  "wiring": "parallel",
  "box": {"type": "vented", "vb": 20.2, "displacement": 0, "fill": "none", "qa": 100, "ql": 7,
          "qp": 100, "fb": null, "port": {"count": 1, "shape": {"kind": "round", "diameter": 50},
          "length": 144.3, "ends": "one_flanged", "position": "front"}},
  "cabinet": {"source": "parametric", "width": 220, "height": 380, "depth": 360,
              "edge_radius": 12, "wall": 18, "driver_y": 70, "port_y": -120},
  "sim": {"voltage": 2.83, "space": "half", "distance": 1.0, "f_lo": 10, "f_hi": 2000, "n": 200}
}
```

- **Driver**: give set A (`fs, qms, qes, vas`) or set B (`bl`, `mms` or `mmd`, `cms`, `rms`).
  If both are complete, set B is used and any difference over 5 % is listed under *Checks*.
  `semi_inductance: {k, n}` adds Leach's K(jω)ⁿ. `use_lumped` only selects which set the
  side panel shows.
- **Large-signal curves** (optional): `driver.nonlinear: {"bl_xmax_ratio": 0.82,
  "cms_xmax_ratio": 0.75, "le_xmax_asym": 0.2, "bl_asym": 0.0}` shapes the
  [nonlinearity proxy](#nonlinearity-proxy). Missing fields take these generic values, and a
  driver without the key uses all four. Ratios are in (0, 1], `bl_asym` in −1..1 and
  `le_xmax_asym` in −0.4..0.4 (so Le(x) stays at or above 0.2·Le0). The key
  is only written when set, so older designs serialise as before.
- **Box types**: `closed`, `vented`, `passive_radiator`, `infinite_baffle`. Filling scales the
  effective volume by 1.00 / 1.08 / 1.18. `ql: 0` turns leakage off.
- **Net volume**: `EnclosureDesign::sync` (the studio runs it after every edit) sets `vb` to the
  cabinet's inside volume (outside size less 2 × `wall` per axis, or `cabinet.inner_volume` for
  an upload) minus the port tubes and `box.displacement` (driver, bracing). In the studio Vb is
  a read-only readout. Hand-written CLI designs can still give `vb` directly and skip the sync.
- **Vented**: the studio stores `port.length` and derives Fb, so the port size, length and box
  volume all move the tuning. Setting Fb solves for the length that gives that tuning, allowing
  for the port's own displacement: (L + ΔL)(V0 − k·L) = c²Sp/(2πFb)². CLI designs may give
  `fb` instead (the length is derived; `sync` converts it). The end correction is ΔL = k·r
  with k = 1.70 / 1.46 / 1.22 for both ends flanged, one end flanged, or neither. Several
  ports use the radius of one port. A port longer than the inside depth is a warning only
  (fold it or use an elbow); the sketch and the 3D section draw it poking out of the back.
  `port.flare` is `none` (sharp edges, the default, not written) or `radiused`, which halves
  the port's nonlinear loss in the [nonlinearity proxy](#nonlinearity-proxy).
- **Passive radiator**: give the mechanical set (`mmp`, `cmp`, optionally `rmp`) or the
  acoustic set (`fp`, `vap`), plus `qmp`. `count` radiators act in parallel.
- **Driver slots**: `drivers` lists 1 to 4 drivers, each
  `{"driver": {…}, "x": 0, "y": 70, "polarity": "normal" | "inverted", "filter": {…},
  "displacement_l": null}` with `x`, `y` in mm from the baffle centre. `filter` is
  `{"kind": "none"}`, `{"kind": "lowpass", "fc": 20–5000, "order": 1–4}` or
  `{"kind": "series_inductor", "l_mh": 0.05–50, "r_ohm": ≥ 0}`. `wiring` is `"parallel"`
  (default) or `"series"`; series wiring takes no filters. `displacement_l` is the driver's
  own displacement; the net volume uses `box.displacement`, which the enclosure search's
  `bracing.apply` sets to the drivers plus the braces (see
  [vibroacoustics.md](vibroacoustics.md#bracing-as-a-search-knob)). `drivers` is the source of truth:
  `driver`, `cabinet.driver_x` and `cabinet.driver_y` are a mirror of slot 0 that loading,
  `sync` and saving keep in step, so old designs (no `drivers`) load as one slot and old
  readers still see slot 0. If a design carries both and they disagree, slot 0 wins, so edit
  `drivers.0.*`, not the mirror. Validation, `sync` clamping, the fit checks (cones must not
  overlap each other or a front port) and the 3D preview cover every slot. The lumped model
  solves every slot with its wiring, polarity and filter (see
  [N drivers](#n-drivers) below). The cabinet vibration analysis takes every slot too (up to 4
  drivers, each with its own opening and basket reaction; see
  [vibroacoustics.md](vibroacoustics.md#several-drivers-and-ports)). The studio panel shows the totals of the lumped
  solve; the sketch draws every slot and only slot 0 is draggable. The **2 × RS180 vented**
  preset is two RS180-8 in parallel (4 Ω) in about 40 L, tuned to 38 Hz with two ports.
- **Cabinet**: the external size of a rounded box, and the port positions relative
  to the panel centre (driver positions are in the slots). Ports (or passive radiators) sit in a row centred on `port_x` with a
  pitch of 1.25 × their width. The driver and the whole row must lie inside the walls, and
  front ports must not overlap the driver; `sync` clamps the positions and validation rejects
  rows that cannot fit. `source: "upload"` uses an uploaded model instead (see below).

## Lumped model (`crates/horn-lem`)

`exp(+jωt)` phasors, rms voltage, ρ = 1.21 kg/m³, c = 343 m/s, p_ref = 20 µPa:

- Ze = Re + Rg + jωLe + K(jω)ⁿ and Zm = Rms + jωMms + 1/(jωCms).
- Box node: compliance Cab = Vb_eff/(ρc²) with Rab = 1/(ωCab·Qa) in series. It is in
  parallel with leakage Ral = Ql/(ωCab) and the port (Rap + jωMap, where Map = ρ(L+ΔL)/Sp and
  Rap = ω_b·Map/Qp). For a passive radiator the port branch also gets the compliance
  1/(jωCap). Rab and Ral are evaluated at Fc (closed) or Fb.
- The cone and port volume velocities are solved together, so mutual radiation coupling
  from the BEM fits in. Radiated pressure is p = jωρ(U_d + U_p + U_leak)·e^{−jkr}/(Ω r), with
  Ω = 2π (half space) or 4π.
- **Max SPL** = SPL + 20 log10(min(Xmax/x, √(Pe·Re)/e_g, PR-Xmax/x_PR)).
- **Sensitivity** comes from η0 = 4π²Fs³Vas/(c³Qes). The passband of the curve must agree
  with it, and a unit test checks this.

### N drivers

With several driver slots (enclosure search [M2](enclosure-search-plan.md#m02)) every
frequency is one small complex linear system, solved by Gaussian elimination with scaled
partial pivoting (`crates/horn-lem/src/linalg.rs`; no linear-algebra dependency, so wasm stays
small). The unknowns are the cone velocities u_k, the amplifier currents i_k, the port volume
velocity U_p and the voltage V after Rg:

- Cone k: (Rms_k + jωM_k + 1/(jωCms_k))·u_k − s_k·Bl_k·i_k + Sd_k·p_f,k − Sd_k·p_b = 0, with
  the front pressure p_f,k = Σ_l Za_kl·Sd_l·u_l + Za_kp·U_p.
- Parallel wiring: V = e − Rg·Σ i_k and, per slot, H_k·V = (Ze_k + Zf_k)·i_k + s_k·Bl_k·u_k.
- Series wiring: every i_k = i, V = e − Rg·i and V = Σ (Ze_k·i + s_k·Bl_k·u_k).
- Box: p_b = −(Σ Sd_l·u_l + U_p)/Y with Y = 1/(Rab + 1/(jωCab)) + 1/Ral; port:
  p_b = (Zp + Za_pp)·U_p + Σ Za_pl·Sd_l·u_l. α = Σ Vas_k / Vb_eff.

`s_k = ±1` is the polarity. It reverses the coil–cone coupling, so it multiplies Bl in both the
back-EMF and the force. Every current is the one drawn from the amplifier, so Zin = V/Σ i_k
(parallel) or V/i (series), and the amplifier power is Re(V·conj(Σ i_k)). `H_k` is the
Butterworth low-pass of a `lowpass` filter, 1/Π(jω/ωc − p_n) over the poles on the unit circle
(1 without one). It is an ideal voltage transfer, so counting the driver current as that
branch's amplifier current is a convention: a real passive filter draws a different current.
`Zf_k = jωL + R` is a `series_inductor`. For a single slot without a filter this reduces to the
closed form above. The single-driver numbers match a frozen copy of it to 1e-9. The largest
change, about 2.5e-10, is in the group delay, which is a finite difference of the phase.

The response keeps every single-driver field. `ud` is the sum over the cones, `excursion_mm`
the largest over the drivers, and `current_a` / `power_w` are at the amplifier. `driver_si` is
slot 0, and max SPL takes the tightest driver limit. The thermal limit uses each branch's DC
resistance and ignores the filters. It adds:

- `drivers[k]`: `spl` (that cone alone), `excursion_mm`, `current_a`, `power_w` (into the
  driver terminals, excluding the inductor's loss) and the complex `ud`.
- `drivers_si`, `derived.n_drivers` and `derived.sd_total_cm2`.
- `p_complex` (the lumped far-field pressure) and, with a radiation load, `p_bem` (the complex
  BEM on-axis pressure).
- `coupling.drivers[k]` with the slot's `driver_si`, moving mass, polarity sign, its source
  impedance Ze + Zf + H·Rg, the transfer H and its complex coil `current` from the full
  network. The vibration analysis reads every slot from here (its basket reactions).

The derived T/S figures (Fs, Qts, Vas, η0, …) are slot 0's. α, Fc/Qtc, the Keele hint and the
η0 sensitivity (each driver's catalogue pressure at its resistive share of the voltage, summed
with polarity) cover every driver. Fc and Qtc are exact for identical drivers.

Radiation-load modes:

| Mode | Front load on the cone | Moving mass |
| --- | --- | --- |
| `lumped` (default, in the browser) | none (the air load is already in Mms, as in VituixCAD and WinISD) | Mms |
| `piston` (`horn-cli box solve --piston`) | baffled piston, R1(2ka) + jX1(2ka) | Mmd + back air load |
| `tabulated` (after a BEM run) | BEM Za of the cabinet, interpolated in log f | Mmd + back air load |

In tabulated mode the outer (flanged) end correction of the port is replaced by the BEM
port impedance.

CLI:

```sh
target/release/horn-cli box presets | drivers
target/release/horn-cli box check  design.json
target/release/horn-cli box sync   design.json   # net volume, port length, clamped slots, mirror
target/release/horn-cli box solve  "preset:Vented 20 L"
target/release/horn-cli box solve  design.json --radiation-load load.json
target/release/horn-cli box solve  "preset:2 × RS180 vented"   # per-driver results in `drivers`
target/release/horn-cli box solve  "preset:Vented 20 L" --nonlinear [--drive 10] [--nl-freqs 30,40,60]
target/release/horn-cli box preview design.json --stl cabinet.stl
python/.venv/bin/python -m waveopt_studio box-solve "preset:PR sub"
python/.venv/bin/python -m waveopt_studio box-solve "preset:Vented 20 L" --drive 10   # with the nonlinearity proxy
```

### Nonlinearity proxy

`horn-cli box solve --nonlinear [--drive V] [--nl-freqs f1,f2,…]` (enclosure search
[M5](enclosure-search-plan.md#m05), `crates/horn-lem/src/nonlinear.rs`) adds `nonlinear` to the
response. In Python it is `geometry.lem_solve(design, nonlinear=True | {"drive_v": V, "freqs":
[…]})`, `/api/box/solve` with `"nonlinear": …`, or `box-solve --nonlinear [--drive V]`. In wasm
it is `lem_solve_nonlinear(design_json, options_json)`. It is a **proxy**: the curve shapes are
generic, and it leaves out thermal compression, port turbulence noise, the semi-inductance and
any BEM radiation load (it always uses the lumped load, Mms). Every result carries `label:
"nonlinearity proxy"`.

**Driver curves**, with ξ = x/Xmax:

- Bl(x) = Bl0·(1 − a1·ξ − a2·ξ²), with a1 = `bl_asym` and a2 = 1 − `bl_xmax_ratio`, so
  Bl(±Xmax)/Bl0 = `bl_xmax_ratio` ∓ `bl_asym`.
- Kms(x) = Kms0·(1 + β(ξ² + ξ⁴)/2), with β = 1/`cms_xmax_ratio` − 1, so Kms(±Xmax) =
  Kms0/`cms_xmax_ratio` and Cms(±Xmax)/Cms0 = `cms_xmax_ratio`. The restoring force is Kms(x)·x.
- Le(x) = max(0, Le0·(1 − c1·ξ)), with c1 = `le_xmax_asym`. Validation keeps |c1| ≤ 0.4, so
  Le(x) ≥ 0.2·Le0 over |ξ| ≤ 2 and never reaches 0. The reluctance force is ½i²·dLe/dx
  and the back-EMF gains i·dLe/dx·v. These are the two halves of the magnetic energy ½Le(x)i²,
  so the model conserves energy. With c1 > 0, Le falls as the coil moves out and the force
  pulls the cone in.
- Bl and Le are held at their |ξ| = 2 values beyond ±2·Xmax (Bl is floored at 0). Kms keeps
  stiffening. A driver without Xmax has flat curves.

Each curve is flat when its ratio is 1 and its asymmetry is 0.

**Time domain.** At each frequency one tone e(t) = √2·V·cos ωt is integrated with classical
RK4 on the lumped network of [N drivers](#n-drivers). The state is x_k, v_k and i_k per slot,
the box compliance pressure p_c (p_b = Rab·q_c + p_c, with the leak Ral in parallel) and the
port volume velocity U_p. A passive radiator adds its volume displacement, and a low-pass adds
its Butterworth states when Rg > 0. With Rg = 0 its output is exactly H·e, so it needs no
states. The equations are:

- coil: (Le_k(x) + Ls_k)·di_k/dt = y_k − (Re_k + Rs_k)·i_k − s_k·Bl_k(x)·v_k − i_k·dLe_k/dx·v_k,
  where y_k is the slot's (low-passed) voltage, and V = e − Rg·Σ i_k (or one loop current in
  series)
- cone: Mms_k·dv_k/dt = s_k·Bl_k(x)·i_k + ½i_k²·dLe_k/dx − Rms_k·v_k − Kms_k(x)·x_k + Sd_k·p_b
- port: Map·dU_p/dt = p_b − Rap·U_p − (3π/8)·k_e·ρ·|v_p|·v_p, with v_p = U_p/S_p (see Port
  below)

The state starts at the linear steady state, which is the frequency-domain solution of the same
network. A linear driver therefore has no start-up transient: with every curve flat in a closed,
infinite-baffle or passive-radiator box, THD is below 1e-10 % and the fundamental matches the
linear model to 1e-5 dB. 20 periods settle and 4
are analysed. The radiated volume velocity Σ Sd_k·v_k + U_p + U_leak is transformed with a DFT
over the 4 periods. Far-field pressure scales with frequency, so harmonic n is weighted by n:
`h2_pct`, `h3_pct` and `thd_pct` (harmonics 2–10, % of the fundamental). `compression_db` is
20·log10 of the linear fundamental over the nonlinear one (positive is quieter).

**Step size and stiff branches.** The electrical eigenvalue is about −(Re + Rs + N·Rg)/Le, and
an integrated low-pass adds poles at 2π·fc. RK4 is stable for |λ·dt| < 2.785, so

- dt = min(1/(200 f), τ_e/2, 1/(2·2π·fc_max)), rounded down to a whole number of steps per
  period. τ_e is the smallest (Le_k,min + Ls_k)/(Re_k + Rs_k + N·Rg) over the branches that keep
  their current, with Le_k,min the smallest Le(x) over |ξ| ≤ 2. Series wiring has one loop,
  τ_e = Σ Le_k,min/(Rg + Σ Re_k). fc_max is the highest integrated low-pass.
- A branch whose time constant at rest, (Le0 + Ls_k)/(Re_k + Rs_k + N·Rg), is under 20 µs,
  including Le = 0, drops i_k from the state (ωτ ≤ 0.025 at 200 Hz). It uses the
  quasi-static current (y_k − s_k·Bl_k(x)·v_k)/(Re_k + Rs_k), solved together with V = e −
  Rg·Σ i at each stage. Its linear reference drops Le too, so `compression_db` stays the
  nonlinearity alone. The choice uses Le0, not Le_min, so the Le curve never switches a coil
  to the quasi-static model: with Le_min, more Le asymmetry would drop the whole inductance
  of a coil such as the DC160-8 (τ = 340 µs at Le0), giving less H2 and a fundamental off by
  up to 2 dB. A branch that keeps its current with |c1| = 0.4 has τ_e ≥ 0.2 × 20 µs, so
  dt ≥ 2 µs.
- The SB17NRX2C35-8 (τ = 26 µs at Le0) keeps its current. With flat Le (τ_e = 26 µs) at
  20 Hz it takes 91 200 steps in about 26 ms, and 96 000 steps in about 30 ms with a 5 kHz
  4th-order low-pass and Rg = 0.3 Ω. With the generic Le curve (τ_e = 16 µs) it takes
  152 016 steps at 20 Hz, about 40 ms. The 8 default frequencies of the presets take
  1.9–12.5 ms each on average (optimised build;
  Closed 10 L, with the SB17NRX2C35-8, is the slowest).

**Port** (vented boxes). Ingard & Ising's nonlinear orifice resistance is Rap,nl = Rap +
k_e·ρ·|v_p,peak|/S_p. k_e is 1.0 for both ends free, 0.7 for one flanged and 0.5 for both
flanged: a free (re-entrant) end loses more than one flush with a baffle. It is halved when
`port.flare` is `radiused`. For each frequency, bisection finds the peak velocity v for which
the network with Rap + k_e·ρ·v/S_p gives back v. That gives `port_velocity_ms` (and the linear
`port_velocity_linear_ms`) and `port_compression_db`, the loss of total output from this
resistance alone. The RK4's instantaneous (3π/8)·k_e·ρ|v|v term has that resistance as its
describing function (the fundamental of |v|v at amplitude A is 8A/(3π)·v). With flat driver
curves, the RK4 compression follows `port_compression_db` within 0.05 dB. This loss is
quadratic, so its distortion grows in proportion to the drive, not to its square.
`strouhal` = d/(2π·x_port) = d·f/v_peak, where x_port is the peak air displacement and d the
diameter (2wh/(w + h) for a slot). `chuffing_risk` is St < 0.3 (Roozen 1998, Vanderkooy 1998,
Salvatti, Devantier and Button 2002).

**Frequencies and drive.** By default there are 8 log-spaced frequencies from 0.7·f_res to
200 Hz, with f_res = max(Fs_k, Fc, Fb), at `sim.voltage`. `--nl-freqs` takes 1–32 values in
5–1000 Hz, and `--drive` takes up to 1000 V.

**Output** (`nonlinear`):

- `label`, `drive_v`, `freqs`
- `h2_pct`, `h3_pct`, `thd_pct`, `compression_db`
- `spl_db` (the fundamental) and `spl_linear_db`
- `excursion_mm` (peak, largest slot) and `dc_offset_mm` (signed, + outwards)
- vented boxes only: `port_k_e`, `port_diameter_mm`, `port_velocity_linear_ms`,
  `port_velocity_ms`, `port_compression_db`, `strouhal`, `chuffing_risk`
- `curves` (per slot, the defaults filled in), `quasi_static` (per slot), `steps`, `dt_us`,
  `notes`

Values are null where the integration diverged (the cone left ±50·Xmax). The ratios are also
null where the slots cancel, more than 40 dB below their in-phase sum (an inverted pair). Notes
flag excursions beyond the curves' ±2·Xmax range.

**Scoring.** The [distortion term](#scores) reads `thd_pct` (its maximum) and `compression_db`
(at f_res, interpolated in log f on the proxy's grid). The Strouhal minimum, the chuffing risk
and the port compression at f_res are reported as figures, and a chuffing risk is also a note,
but they carry no weight of their own: the port's loss is already in `compression_db`. A
response without `nonlinear` is scored as before, without the distortion term. The studio's BEM
jobs do not run the proxy. The [enclosure search](enclosure-search.md) does: it solves the
lumped model on each BEM job's radiation load with the proxy at its `NL_DRIVE_V` (the proxy
itself still uses the lumped load) and passes the same drive to the headroom term.

### Driver presets

The values are transcribed from manufacturer datasheets (the `source` field names the sheet):

- Dayton Audio RS180-8
- SB Acoustics SB17NRX2C35-8
- Scan-Speak 18W/8531G00
- Peerless SDS-P830657
- Dayton Audio DC160-8
- Dayton Audio RSS265HF-4
- Dayton Audio RSS265-PR (passive radiator; its published Rms disagrees with Fs, Mms and
  Qms, so Qmp is used instead)

## Cabinet radiation (BEM)

`python/waveopt_studio/cabinet.py` builds the BEM body with manifold3d and pymeshlab. The
steps are:

1. Build a rounded box (or load the uploaded body).
2. Cut a 1 mm deep recess for each radiator. The recess floors are the radiating
   surfaces: cones get tags 10+i, ports and passive radiators get tags 20+j. Everything
   else is rigid (tag 3). Parametric cabinets tag each cone by its driver slot (10 + slot)
   and drive all their ports through one tag. Every cone in the payload carries its `slot`.
3. Cut on the x = 0 symmetry plane when the radiators are mirror-symmetric. A half model
   moves both halves together, so each radiator off the plane needs a mirror image in the
   same drive group: two drivers side by side (separate slots) turn the symmetry off, a
   vertical stack on x = 0 keeps it.
4. Remesh isotropically. Elements stay fine around the radiators (at least 28 per
   circumference) and coarsen to 28 mm (`lf-quick`) or 18 mm (`lf-full`) elsewhere.

The job runs one solve per radiator group at unit velocity, with every other radiator
rigid. The groups are named as in the radiation matrix below:

- `cone0` … `coneN-1`: the cones of each driver slot, e.g. `velocities = {10: 1}`, then
  `{11: 1}` for a second slot
- `port`: `velocities = {20: 1}` (all ports or passive radiators together)

So a two-woofer vented box takes three solves. Each solve also evaluates an extra point on
the axis of slot 0's cone at the listening distance; with several drivers the axis stays on
cone 0. From these solves the job computes:

- `Za_kl = F_k / (A_k A_l)` with group l driven: the pressure on group k per unit volume
  velocity of group l, from horn-bem's per-tag forces. That gives the full N+1 × N+1 matrix.
  By reciprocity Za_kl = Za_lk; the load records the largest relative difference as
  `reciprocity_max_rel`.
- `H_k = p_axis / A_k`, and the same for the H/V orbits (pressure per unit volume velocity).

These are passed to the lumped solve as a radiation load. The real-cabinet response is
`p = Σ_k U_k H_cone,k + U_p H_port`, with each slot's own volume velocity
(`drivers[k].ud` of the lumped response), and the polars and DI use the same superposition
on the orbits.

BEAT is not supported for enclosures: it returns no per-tag forces, so it cannot give the
mutual terms. A single-driver design still gets the self impedances from it; a design with
several slots stops with an error that asks for horn-bem.

The load JSON (`RadiationTable`) has `frequencies`, `distance_m`, the grouped
`za: {cone, port, cone_port}` and `h_axis: {cone, port}` (values `[re, im]`). For several
drivers it can instead carry the full radiator matrix:

```json
"matrix": {"names": ["cone0", "cone1", "port"],
           "za": [[[[re, im], …], …], …],
           "h_axis": [[[re, im], …], …]}
```

`za[i][j][f]` is the pressure on radiator i per unit volume velocity of radiator j, and
`h_axis[i][f]` the on-axis pressure per unit volume velocity. `cone<k>` is driver slot k and
`port` the port group. With a matrix, the grouped terms may be left out.

- Diagonal terms use the same interpolation as before: Re/f² and Im/f, linear in log f.
- Off-diagonal (mutual) terms oscillate like sin(kd)/kd, so they are interpolated as plain
  complex values in log f. Below the table they scale as Re ∝ f², Im ∝ f; above it they are
  zero, where the cones fall back to isolated pistons.
- The solver averages Za_ij and Za_ji (reciprocity). It adds a note when they differ by more
  than 10 % (relative to the larger of the two, floored at 1 % of √(|Za_ii|·|Za_jj|)).
- A grouped table used with several drivers is read as the load of the cones moving together.
  The studio writes `za.cone = F_group / A_group²` with every cone driven at once, which for N
  identical in-phase cones with self Zs and mutual Zm is (Zs + (N−1)·Zm)/N. So every cone pair
  gets `Za_kl = za.cone`, and each cone sees `p_f,k = za.cone · Σ Sd_l u_l`, which is exact for such
  a group. Every cone also gets the `h_axis.cone` transfer and the `cone_port` term. Above the
  table the cones fall back to isolated pistons with no coupling. A note says the load is grouped.

What the studio's BEM job writes ([M3](enclosure-search-plan.md#m03)):

- One driver slot: the grouped table, exactly as before driver slots had their own solves
  (no `matrix`, so single-driver results do not move). `za.cone_port` is the average of the
  two reciprocal estimates.
- Several slots: the `matrix` (`cone0` … `coneN-1`, `port`) and, for older readers, the
  grouped table of all cones moving together: `za.cone = Σ_kl A_k A_l Za_kl / A²`,
  `h_axis.cone = Σ_k A_k H_k / A` and `za.cone_port` the area-weighted mean of Za_kp and
  Za_pk, with A = Σ A_k.

Tiers: `lf-quick` (24 frequencies, 20 Hz to 2 kHz, 10° orbits), `lf-full` (48 frequencies,
20 Hz to 3 kHz) and `lf-screen` (16 frequencies, 20 Hz to 1.5 kHz, on the `lf-quick` mesh)
for screening in the enclosure search.

Sanity checks you can repeat:

- **Vented 20 L preset** (220 × 380 mm baffle), `lf-quick` on horn-bem, about 20 s:
  - The baffle step is about 6 dB, plus about 1.5 dB of edge-diffraction hump, centred
    near 370 Hz.
  - The rule of thumb 115/W puts it at about 520 Hz for the width alone. The tall baffle
    and the high driver position pull it lower.
  - Expect about 440 Hz for a 260 mm baffle.
- **Re(Za_cone) → ρc/S_d at high ka**: it reaches 0.98 to 1.10 near 2 kHz for a 7" cone.
- **Im(Za)/ω at low frequency**: about 0.93 of the baffled-piston air mass (8/3)ρa³. The
  finite box lies between 2π and 4π loading.
- **A point monopole in place of the BEM** (the test backend) gives a step of exactly
  −6.02 dB against the 2π lumped curve and zero DI.

<a id="scores"></a>
## Scores

`python/waveopt_studio/enclosure_score.py` gives an enclosure a 0–100 `score` and a
`verdict` (Excellent ≥ 80, Good ≥ 65, Fair ≥ 50, else Problematic). There are two
scorers, and both are always computed and stored under `scores`: `flat` judges the
response against a target curve, and `preference` uses Olive 2004 terms. `scorer` picks
the headline one. The thresholds are screening heuristics, not a standard. Each term is a
ramp (1 at "good", 0 at "bad", linear between). Terms without an input are left out and the
other weights are renormalised to 100.

**Where it runs.**

- A BEM job (`/api/jobs`, `python -m waveopt_studio solve … --tier lf-quick`): the scores
  are merged into the analysis. The CLI prints both, and the studio shows a **Score** card
  with subscore bars.
- `/api/box/solve` and `python -m waveopt_studio box-solve`: lumped-only scores, under
  `scoring` in the response. A search screen uses the same path.

All of these accept `scorer` (`flat` | `preference`) and `target`. The cache key of a BEM job
leaves them out, because the analysis is recomputed from the cached solves each time.

**What is scored.**

- `P(f)` is the on-axis pressure without the propagation delay: `lem.p_bem` inside the BEM
  band, and `lem.p_complex` outside it, scaled by the complex BEM/lumped ratio at the
  nearest band edge.
- Excursion, port velocity, power and max SPL come from the lumped model.
- The H/V orbits (BEM) give the PIR and sound power (`metrics.spinorama`).
- Optional inputs: `lem.nonlinear` (THD, compression, port Strouhal; see
  [Nonlinearity proxy](#nonlinearity-proxy)) and a structural metric.

**Target** (JSON, every field optional):

| Field | Default | Meaning |
| --- | --- | --- |
| `kind` | `flat` | `flat`, `tilt` (`tilt_db_oct` about 1 kHz) or `table` (`points: [[f, dB], …]`, log f) |
| `band_hz` | `[20, 3000]` | scoring band, clipped to the solved range (see below when it misses the sweep) |
| `weights` | `[]` | `[[f_lo, f_hi, w], …]` multiply the residual weight |
| `smoothing` | `1/6` | `1/3`, `1/6`, `1/12`, `1/20` oct, or `erb` |
| `f3_hz`, `f6_hz`, `f10_hz` | 40, B4 ratios | extension targets; F6 = 0.872·F3 and F10 = 0.760·F3 by default (4th-order Butterworth) |
| `max_spl_db` | none | wanted passband max SPL; also sets the headroom drive |
| `highpass_hz` | none | a protective 2nd-order Butterworth highpass in the drive, applied before scoring |

**Shared terms.**

- *Smoothing*: a Gaussian in log2 f with FWHM 1/N oct. For `erb`, the width is
  ERB = 24.7(4.37f/1000 + 1) Hz, floored at 1/6 oct. Curves are resampled to 1/48 oct first.
- *Level fit and target error*: the residual `r` is the smoothed SPL − target − L\*. It is
  taken over the error band, from max(band low, 2·`f3_hz`) to the band top. L\* is the
  weighted mean, and `target_error_db` is the weighted RMS of `r`.
- *Extension*: `0.5·ramp(f3, t3, 1.8t3) + 0.3·ramp(f6, …) + 0.2·ramp(f10, …)`, measured where
  the unsmoothed curve first falls 3/6/10 dB below the fitted target, walking down from the
  error band.
- *Ripple*: `sqrt(ramp(pp, 1.5, 8)·ramp(rough, 0.3, 2.0))`. `pp` is the peak-to-peak of `r`, and
  rough = RMS(S₁/₁₂ − S₁/₃).
- *Time domain*: `0.6·ramp(gd_excess, 0.5, 2.0) + 0.4·ramp(decay_cycles, 2.5, 7)`.
  - `gd_excess` is the largest ratio of group delay to the audibility threshold from F10 to
    the band top. The threshold is Blauert & Laws 1978: 500 Hz 3.2, 1 kHz 2.0, 2 kHz 1.0,
    4 kHz 1.5, 8 kHz 2.0 ms, log-interpolated. Below 500 Hz it is max(3.2 ms, 1/f), a
    convention.
  - The impulse and step come from an IRFFT of `P` with Fs = 4·band top and N = 8192. There
    is a half-cosine taper over the lowest 1/3 oct of the data, and a zero-phase
    half-cosine lowpass from the band top to 1.5× the band top.
  - `decay_cycles` counts cycles from the envelope peak to the last −20 dB point, after a
    zero-phase octave band-pass (cos² in log2 f, FWHM 1 oct) around max(Fs, Fc, Fb).
    Against a 2nd-order resonance, whose closed form is Q·ln10/π cycles, it reads 4.00,
    7.56 and 14.49 cycles for Q = 5, 10 and 20 (closed form 3.66, 7.33 and 14.66). The
    band-pass rings for 1.32 cycles by itself, so readings near 2 cycles or below are
    this floor; they sit below the ramp's good end of 2.5. The window caps readings at
    (N/2 − N/32)/Fs·f cycles: 24 at 50 Hz with a 2 kHz band top.
- *Headroom*, at the drive V_nl: `0.4·ramp(x_margin_db, 6, −6) + 0.25·ramp(v_port, 8, 20) +
  0.15·ramp(P/Pe, 0.5, 1.5) + 0.2·ramp(max_spl − target, 0, −8)`.
  - V_nl is the search's `drive_v` if one is given. Otherwise it is the voltage that reaches
    `max_spl_db` in the passband, and otherwise the solve voltage.
  - x_margin is the worst slot (or passive radiator) over the band. Port velocity counts
    only for vented boxes.
- *Distortion* (`lem.nonlinear`, the [nonlinearity proxy](#nonlinearity-proxy)):
  `0.7·ramp(THD_max, 1 %, 10 %) + 0.3·ramp(compression@Fb, 0.5, 3 dB)`. Compression is read
  at max(Fs, Fc, Fb). It is scored only when the response carries `nonlinear`
  (`box-solve --nonlinear`, `/api/box/solve` with `nonlinear`). The figures add
  `nl_drive_v`, `thd_max_hz`, `port_compression_db`, `port_strouhal_min(_hz)` and
  `chuffing_risk` (St < 0.3, which is also a note).
- *Structure*: `ramp(panel_rad_rel_db, −30, −12)`.
- *Summation gate*: with several slots, the score is multiplied by `ramp(summation_db, −6,
  −20)`. `summation_db` is the median, over the error band, of the lumped |Σ p_k| against
  Σ|p_k|. This catches slots that cancel, such as an inverted pair. It is a convention,
  added because a level-fitted residual cannot see a response that has cancelled away.

**`flat`** weights: target error 30 (`ramp(e, 1, 6)` dB), extension 15, ripple 15, time domain
15, headroom 15, distortion 10, structure 10. They add up to 110, so they are always
renormalised.

**`preference`** ("preference proxy": Olive 2004 terms limited to 20 Hz–3 kHz):

- `nbd_on`, `nbd_pir`: the narrow-band deviation of the 1/20-oct curve in ½-oct bands from
  100 Hz, `ramp(nbd, 0.15, 0.6)`. Without orbits the PIR is the on-axis curve.
- `sm`: the r² of the PIR against log f, `ramp(sm, 0.9, 0.4)`. By convention the total sum
  of squares is floored at (0.5 dB)² per point, so a flat line counts as smooth.
- `lfx`: `ramp(log10(f6_SP/300 Hz), log10(30/300), log10(120/300))`. f6_SP is where the sound
  power (on axis without orbits) first falls 6 dB below its mean over 300 Hz–3 kHz.
- `tilt`: `ramp(|PIR slope − want|, 0.25, 1.5)` in dB/oct. `want` is −0.5 with orbits, and
  the target's on-axis tilt without them.
- Weights: nbd_on 20, nbd_pir 15, sm 10, lfx 15, tilt 10, time domain 10, headroom 10,
  distortion 10.
- `figures.pref_proxy = 12.69 − 2.49 NBD_ON − 2.99 NBD_PIR − 4.31 LFX + 2.32 SM_PIR`, with
  LFX = log10(f6_SP / 1 Hz), the units Olive's constant assumes. It is reported for
  information only.

**Output.** `{scorer, score, verdict, subscores, weights, notes_good, notes_bad, figures,
curves{freqs, spl_axis, spl_smoothed, target_db, gd_ms, gd_threshold_ms, impulse, step},
scores{flat, preference}, target}`. The impulse is normalised to its peak, and the step to
the fitted passband level.

**When the band misses the sweep.** The band needs at least half an octave of the solved
range. A `band_hz` the user set that misses it is an error: HTTP 422 on `/api/box/solve`,
HTTP 400 on job submit, a failed job (the BEM solves stay cached), exit 1 from `box-solve`.
The default band does not fit every valid sweep (e.g. `sim` 10–25 Hz or 2.5–20 kHz). Then
the design is left unscored instead: `score` is null, the verdict is `Unknown`, `figures`
holds only `{source, scored: false}`, `curves` is empty, and `notes_bad` says why. The solve's
other figures (lumped fields, baffle step, DI) are returned as before. A `band_hz` equal to
the default is treated as the default.

## Uploading a cabinet model

In the **Cabinet** group, set *Model* to *Upload a model* and drop an STL, OBJ, 3MF or PLY
file (up to 50 MB). `meshfix.py`:

- merges and cleans the mesh, and reads the units as millimetres, or as metres if the
  model is under 5 units across;
- closes the radiator openings and turns them into suggested radiators. Planar open
  boundary loops get flat caps. On a walled model with holes through the baffle, the
  holes are plugged flush, 2 mm deep;
- measures the inside volume from the inner shell of walled models. For solid models it
  estimates the volume as V_outer − wall × area;
- turns the model so the baffle (the face with the openings, else +Z, else the largest flat
  face) is at z = 0 facing +Z, centres it in x/y, and checks mirror symmetry.

Place the radiators by clicking a suggestion chip (*cone* / *port*), or with *+ Cone* or
*+ Port* followed by a click on the model. A click only counts if the camera did not move,
so orbiting stays possible. The measured or estimated volume is stored as
`cabinet.inner_volume` and sets the net volume. Each placed cone names its driver slot with
`driver_index` (default 0, the first slot); every slot needs at least one cone. Cones that
share a slot move together, and a note says so; cones on different slots get separate solves
and the full coupling matrix, as on a parametric cabinet.

Uploads are stored under `runs/uploads/<id>/` on the server. A design or link that
references an upload only works on the server that holds the file.

## Validating against your own exports

1. Put pairs into `python/tests/fixtures/enclosure/`:
   - `<name>.json`: the enclosure design for the same driver and box.
   - `<name>.csv` (or `.txt` / `.tsv`): exported from VituixCAD or WinISD.
2. Run:

   ```sh
   python/.venv/bin/pytest python/tests/test_enclosure_fixtures.py
   ```

   It is skipped while the folder is empty.

The export needs a header row. Recognised columns (case-insensitive, units in brackets
are ignored):

| Role       | Header names                                                   |
| ---------- | -------------------------------------------------------------- |
| frequency  | `freq`, `frequency`, `f`, `hz` (otherwise the first column)    |
| SPL (dB)   | `spl`, `magnitude`, `transfer function magnitude`              |
| \|Z\| (Ω)  | `z`, `impedance`, `\|z\|`, `z_mag`                              |
| excursion  | `excursion`, `x`, `cone excursion` (mm)                        |

Comma, semicolon (with decimal commas), tab and space separators all work. By default the
test checks SPL within 0.3 dB, |Z| within 2 % and excursion within 3 %, between the export's
lowest frequency and 500 Hz. To change that, add a `_fixture` block to the JSON:

```json
"_fixture": {"f_lo": 15, "f_hi": 300, "spl_tol_db": 0.3, "z_tol": 0.02,
             "spl_offset_db": 0.0, "normalize_spl": false, "check_excursion": true}
```

Match the conditions of the export:

- Use the same drive voltage and distance.
- Use `"space": "half"` for 2π. VituixCAD's enclosure tool is 2π at 2.83 V by default.
- Use the same Ql, Qa and Qp.
- Use the same end-correction setting (`ends`).

## Phase 4: coupled interior and transducer (revised)

The original Phase 4 was one step: replace the lumped box with an interior FEM coupled to the
exterior BEM and an electrodynamic transducer. The enclosure search
([plan](enclosure-search-plan.md)) built the parts of it that a search needs, in cheaper forms:

| Part | Built as | Where |
| --- | --- | --- |
| Several transducers and their electrical network | the N-driver lumped network: wiring, polarity, low-pass and series-inductor filters, amplifier currents | [N drivers](#n-drivers) |
| Exterior radiation coupling between radiators | one horn-bem solve per cone and per port group, giving the full radiation matrix `Za_kl` and the per-radiator transfers | [Cabinet radiation](#cabinet-radiation-bem) |
| Large-signal transducer behaviour | the nonlinearity proxy: generic Bl(x)/Kms(x)/Le(x) curves and the nonlinear port loss, integrated in time | [Nonlinearity proxy](#nonlinearity-proxy) |
| Interior acoustics coupled to the walls | horn-fem's cavity modes with wall motion, the drivers, ports and passive radiators (`coupled` pressure), for the structural analysis | [vibroacoustics.md](vibroacoustics.md) |

Still not built:

- **Interior modes in the radiation path.** The radiation workflow and the search still use the
  lumped box compliance, so standing waves along the depth or height of a tall cabinet do not
  appear in the SPL. horn-fem's cavity modes feed only the vibration results. The cheapest step
  is still a 1-D transmission line for the interior: a `box.interior: lumped | tline` switch
  whose box branch becomes a lossy line, Za_b = −j(ρc/S)·cot(kL), damped with Qa.
- **Coupled interior FEM with an electrodynamic transducer**: BEAT Engine ≥ 0.4.0 (contract
  v3) offers `electrodynamic_transducer` components and `radiation_impedance_matrix`
  outputs. It would replace the lumped box with an interior acoustic FEM coupled to the
  exterior BEM. That needs gmsh tetrahedral meshes of the cavity, and Julia, so it is
  cloud-only here. BEAT also returns no per-tag forces today, which is why the radiation matrix
  comes from horn-bem.
- **Measured large-signal curves and thermal compression.** The proxy's curves are generic
  shapes scaled to Xmax; there is no voice-coil heating and no port turbulence noise.
- **Exterior radiation fed back into the walls.** Wall-only SPL is computed from the panel
  velocities, but the exterior load does not act back on the structure.

## Tests

| Command | What it checks |
| --- | --- |
| `cargo test -p horn-geometry --test enclosure_slots` | driver slots: legacy JSON upgrades to one mirrored slot, presets unchanged apart from the new keys, round trip, filter ranges, series + filter rejected, slot overlap / off-baffle / clamping |
| `cargo test -p horn-lem --test multi_driver` | N drivers: every single-driver preset and load against responses frozen before the network (1e-9) and against a verbatim copy of the old closed form; 2 parallel drivers in 2·Vb give +6.02 dB, half the impedance, the same excursion; series keeps the SPL and doubles the impedance; an inverted pair cancels (≥ 40 dB below 200 Hz) and sees (Ze + Bl²/Zm′)/2 or 2(Ze + Bl²/Zm′); Butterworth magnitudes, LP2 −3.01 dB at fc and −12 dB/oct; a 1 mH series inductor's current; a matrix with piston self terms and no mutuals equals the grouped table (N = 1); a grouped table (Zs + Zm)/2 for two cones equals the matrix with self Zs and mutual Zm; mutual interpolation (plain complex in log f, Re ∝ f², Im ∝ f below, zero above), reciprocity averaging and the asymmetry floor against known values; mutual terms against the Z + M closed form; matrix and slot validation; the 2 × RS180 preset |
| `cargo test -p horn-lem` | set A ↔ B round trip; closed box against a second-order high-pass (0.05 dB) and its group delay (2 %); the impedance peak at Fs√(1+α); η0 against the passband; the excursion asymptote; vented Fb ↔ L_p; the impedance minimum at Fb; B4 ripple and the 24 dB/oct slope; port/cone cancellation; passive-radiator acoustic and mechanical sets agree; piston small-ka limits; tabulated piston = piston mode |
| `cargo test -p horn-lem --test nonlinear` | nonlinearity proxy: curve end points (Kms(±Xmax)/Kms0 = 1/ratio, Bl(±Xmax)/Bl0 = ratio ∓ asym, Le slope, holds); flat curves reproduce the linear model (THD < 0.05 %, fundamental within 0.1 dB) for closed, IB, PR, parallel and series pairs, Rg and low-pass orders 1–4 with exact and integrated filters; the SB17NRX2C35-8 at 0.7·f_res and 20 Hz is finite, Le = 0 is linear; a 5 kHz low-pass at 20 Hz is stable (SB17, DC160, RSS265HF, Rg 0 and 0.3); symmetric curves give H3 ≫ H2 and Bl or Le asymmetry gives H2; H3 ∝ drive²; the reluctance DC offset against ½\|I\|²·dLe/dx/Kms0; port compression → 0 at 0.1 V and monotonic, the bisected velocity is the fixed point, and the RK4 follows it (describing function); k_e by ends and flare; the Strouhal hand case (50 mm, 40 Hz, 10 m/s → 0.2) and slots; default frequencies; an inverted pair gives no ratios; every preset within 100 000 steps per frequency (the 50 ms budget at about 0.3 µs a step, plus a 4× looser wall-clock check) and the SB17 at 20 Hz in 85–95 k steps; validation and JSON compatibility |
| `python/.venv/bin/pytest python/tests/test_enclosure*.py python/tests/test_cabinet_mesh.py python/tests/test_uploads.py` | CLI, server, cabinet tags and areas, enclosure jobs and caching with a monopole backend, uploads |
| `python/.venv/bin/pytest python/tests/test_enclosure_score.py` | scorers: B4 at 40 Hz (target error < 0.3 dB, F3 40 ± 1, flat ≥ 80); Qtc 1.2 below Qtc 0.7 on both; an inverted pair < 30 (lumped and BEM job); the IRFFT step of a 2nd-order highpass within 2 %; NBD of a flat line = 0 and of a slope = slope/8; the `pref_proxy` hand case 8.105; weights renormalise to 100; preference with and without orbits; smoothing FWHM, the group delay thresholds, headroom against drive; target validation; every preset and vibration fixture scores; CLI, server and job wiring; with `nonlinear` the distortion term is scored (the M4 mix of the THD and compression ramps, compression at f_res), louder drive scores lower, a 25 mm port at 10 V is a chuffing risk note, and `lem_solve(nonlinear=…)`, `/api/box/solve` and `box-solve --drive` carry the proxy |
| `node web/tests/box_smoke.mjs http://127.0.0.1:8765/ [--simulate] [--upload] [--backend rust]` | the browser flow, with screenshots in `.context/shots` |
