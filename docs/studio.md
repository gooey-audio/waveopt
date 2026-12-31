# WaveOpt Studio

WaveOpt Studio is a browser tool for designing baffle-mounted waveguides. You drag parameters to sculpt a horn inside a fixed mounting rim, check its acoustics with a boundary-element (BEM) solver, and export a printable STL.

```
web/ (Vite + TypeScript + three.js + horn-wasm)   live 3D preview, sliders, profile handles, plots
        │  HTTP / SSE
python/waveopt_studio (FastAPI)                   jobs, metrics, STL export, cloud control
        ├─ horn-cli wg …          (Rust)            BEM body, print solid, instant checks
        ├─ horn-cli box …         (Rust, horn-lem)  enclosure lumped model (also in wasm)
        ├─ cabinet.py / uploads.py                  cabinet BEM meshes, uploaded cabinets
        ├─ horn-bem · Rust, local CPU  (default)    native Burton–Miller solver, no Julia
        ├─ BEAT Engine · local CPU (Julia)          reference solver, warm worker process
        ├─ BEAT Engine · RunPod GPU (CUDA)          pod worker over HTTPS
        └─ explore.py                               "Suggest tweaks" search
```

## Design and Analyze

Choose a **Model** in the top bar. **Design** and **Analyze** share that selection.
Design opens the shape editor, print preview, instant checks and STL export.
For a reference or imported mesh, Design shows the original body read-only.
Choose **Current** in the Model menu to return to your editable draft and its
undo history.

**Analyze** opens the BEM playground. Use `/?workspace=analysis` to start there
directly. The left panel holds simulation controls, driver settings and the
simulation boundary. The right panel shows BEM setup, surface tags and results.
Enclosures use the same switch for drive and listening conditions, cabinet BEM
and vibration analysis.

The mesh viewer initially shows the whole shape. For a quarter mesh, choose
**Mirror XY** to see the whole body, **Mirror X** for half, or **Solver mesh**
for the original quadrant. A half mesh supports only Mirror X. These options
change the display only. BEM setup reports the triangles used in the solve.

**Driver settings** shows the waveguide source geometry and driven surface.
The solver currently applies a uniform normal velocity of 1 m/s at 0° phase
to surface tag 2. The panel is read-only and updates with the selected model.

Mounting and listening settings stay with the editable design and support undo.
The sweep, mesh scale and solver are session controls. Changing the source, sweep
or mesh scale leaves the last run available for comparison. Check the label above
the results before pinning a run.

The **Enclosure** mode (driver + box, with optional BEM of the cabinet) is described in [enclosure.md](enclosure.md).
The **Design** page (`/design`, generative styling and contact sheets) is described in [design.md](design.md).

The geometry exists once, in Rust (`crates/horn-geometry/src/waveguide`, `crates/horn-mesh/src/waveguide_mesh.rs`). It is compiled to WASM for the instant browser preview, and the server runs the same code through `horn-cli`. The mesh you see is the mesh that gets simulated and printed.

The finish menu in the viewer toolbar shows the print part as matte or silk PLA, translucent PETG/resin, cast concrete or cast epoxy, with a colour picker. It is view-only: the choice is kept in the browser (localStorage), not in the design. The sim mesh always keeps its per-surface colours.

The **in | mm** switch in the top bar sets the display units. Inches are the default; the imperial view also shows volumes in ft³, areas in in² and the listening distance in ft. Driver and passive-radiator datasheet values (Xmax, Cms, Sd, Vas, Sp, Vap) and the excursion chart stay metric. Like the finish, the choice is view-only and kept in localStorage: designs, share links, STL exports and the API stay in mm.

## Organic flow

Choose **Petal · botanical swell**, **Current · mirrored flow**, or **Shell · spiral growth**
in the Model menu, or enable **Organic flow** on an existing waveguide. These are sculptural
starting points, not acoustically optimized designs.

- **Petal** adds broad botanical lobes to the middle cross-sections and blends back into the fixed rim.
- **Current** bends existing ridge paths into mirrored S-curves. A single smooth angular deformation
  keeps the axes fixed and paths ordered; it does not overlay opposite spirals.
- **Shell** progressively rotates the ridges. Flow progression controls when the rotation happens;
  Bow, S-shaped current and Reverse at swell offer returning or reversing paths.

The shared controls are flow amount, curve, progression, swell position/width and ridge-width taper.
Existing crease/flute depth, count and sharpness still apply. Optional petal depth, count and fullness
add a smooth harmonic botanical cross-section (not a general Gielis supershape). Positive taper
narrows features towards the mouth. The swell window and its first two derivatives vanish at its
edges, preserving the throat and mounting rim. With Reverse at swell, the turn is at
`swell_position^(1/progression)` of the depth.

All these controls change the **acoustic wall**, consistently in preview, printable STL and BEM.
Switch shaping off to compare with the underlying design. Mirrored flow preserves mirrors already
present in the design; it does not repair asymmetrical crease phases, legacy twist or mounting offsets.
Nonzero spiral flow on an active feature requires the full BEM model. The existing symmetry and
printability findings continue to apply. Fine or deep relief needs mesh-convergence checks before
drawing acoustic conclusions, and strong/narrow swells can create pinching and print overhangs.

Saved designs store the optional `organic` object. Missing objects/fields get defaults; shaping is off
by default, preserving legacy geometry. The view-only finish menu remains independent. Physical exterior
ornament, reaction–diffusion, differential-growth collars and porous shells are not part of this release.
Exterior geometry would need to be included wherever exposed to the modeled sound field, particularly
for a free-standing part.

## Quick start

```bash
scripts/setup-local.sh            # Julia 1.12.6, Python venv, BEAT Engine (CPU), wasm toolchain, npm deps
scripts/studio.sh                 # builds wasm + web, serves http://127.0.0.1:8765 (the studio; /start is the picker)
# In a Conductor cloud workspace: conductor preview set --port 8765
```

Headless use:

```bash
python/.venv/bin/python -m waveopt_studio solve "preset:Tritonia" --tier quick [--backend rust|beat-cpu|beat-cloud]
python/.venv/bin/python -m waveopt_studio export my_design.json -o horn.stl
python/.venv/bin/python -m waveopt_studio cloud start|status|stop|teardown
python/.venv/bin/python -m waveopt_studio compare --sim run.json --meas rew_exports/ -o compare.png  # docs/validation.md
target/release/horn-cli wg check "preset:Six-petal flower"
target/release/horn-cli wg bem design.json --tier full --stl bem.stl
```

### Hosted build (Vercel)

`vercel.json` deploys the waveguide studio at `/` (the old `/studio` URL is rewritten to it), the modeller picker at
`/start`, the design sheets at `/design`, the search
findings explorer at `/findings` (static data in `web/public/findings`, see
[waveguide-search.md](waveguide-search.md)) and the preset scores at `/presets` (static data in `web/public/presets`,
see [Preset scores](#preset-scores)). The build
command, `scripts/vercel-build.sh`, does the following:

- installs Rust when the build image has none and adds the `wasm32-unknown-unknown` target
- refreshes the solver Git dependencies and downloads the wasm-bindgen CLI that matches `Cargo.lock`
- compiles the upstream BEM module, `horn-wasm` (geometry, checks, lumped model) and `horn-fem-wasm` (cabinet vibration)
- installs the web dependencies with `npm ci`
- runs `npm run build` in `web/`, which writes `web/dist`

Two other pieces deploy alongside the static site:

- `api/`: Vercel Functions for Google sign-in (`api/auth/[action].ts`), per-account saved
  designs and STL export, plus `/api/health`, which tells the UI what the deployment can do, and
  `/api/me`, which says who is signed in and which feature flags they have.
- `db/migrations/`: the accounts database schema (Neon Postgres), applied with `scripts/db.mjs`.

| Runs on the hosted site | Needs the local studio server (`scripts/studio.sh`) |
| --- | --- |
| Geometry, 3D view, instant checks, profile editor, design links | Cabinet BEM, uploaded cabinets |
| **Export STL**: whole body, halves and quarters (holes and seam keys) | Reference horns, mesh imports |
| **Simulate** (waveguides, Quick and Full) in the browser | BEAT CPU and the RunPod GPU |
| **Suggest tweaks** in the browser | |
| Enclosure lumped model | |
| Saved designs (Blob store, per Google account) | |
| Search findings explorer (`/findings`) | |
| Preset scores (`/presets`) | |

**Hosted export.** `api/export/stl.ts` runs the same pipeline as the local server: the print body
from `horn-wasm` (the Rust `horn-cli` code compiled to WebAssembly for the Node runtime), the
mounting holes cut with `manifold3d`, and for `split=2|4` the seam cuts and seam keys of
`split.py`, zipped. Pin counts, part sizes and part volumes match a local export. `split=mould`
zips a TPU concrete-casting mould (a core and two bolted halves; see [tpu-mould.md](tpu-mould.md)),
and `split=mould4` the same mould in quadrants (four core quarters and four bolted quadrants) for
smaller beds, built by `api/_lib/mould.ts` here and `mould.py` locally. `tier=print|preview` picks
the surface mesh as on the local server (the dialog sends `print` by default). The function's
`maxDuration` is 60 s in `vercel.json`, so a ~600k-triangle print-tier mould has room for its
booleans (about 16 s on an M-series laptop), and the response is streamed, because Vercel caps
buffered function responses at 4.5 MB and print-tier files are 10–30 MB.

**Browser solver.** The worker builds from the [same solver commit](../crates/horn-bem/README.md)
as the native CLI. Vite bundles its WebAssembly file with the site. On wasm32,
faer's threaded LU is off, so each solve is sequential. `web/src/bem/` runs a pool of Web
Workers, up to six, each holding its own solver, and the workers share out the frequencies.
That code is a TypeScript port of the job pipeline, `metrics.py` and `explore.py`. It emits the
same events as the server, so the results panel works the same way for both.

`web/tests/parity.test.ts` checks the port against the native path:

- SPL within 0.05 dB of native horn-bem
- `analyze` matches `metrics.py`, notes included

Regenerate its fixture with `scripts/dev/browser_parity_fixture.py`.

Measured timings on a 12-core Apple-silicon Mac (6 workers). Expect them to scale with core
count on other machines.

| Run | Time |
| --- | --- |
| Quick sweep | about 2 s |
| Full sweep | about 12 s |
| Suggest tweaks (37 solves) | about 100 s, against about 35 s natively |

While frequencies are solving, the bar and message update every second with the frequencies in
progress, elapsed time and time left. A worker cannot report from inside a solve, so movement between
finished frequencies is an estimate (`web/src/bem/progress.ts`), calibrated by the ones already done;
only the `n/total` count is exact.

The tab must stay open while a run is going. Results are cached in memory for the session.

**Accounts.** The hosted site is public and lands on the waveguide studio: the studio, the browser
solver, design links (Copy link), STL export, `/presets` and `/findings` work signed out. Accounts
are not public yet, so a signed-out visitor sees no Save, Load or Delete and no sign-in button.
Sign in at `/signin` (a `vercel.json` redirect to `/api/auth/google`); signed in, the studio shows
Save, Load and Delete and the account control. Nothing a signed-out visitor can reach costs more
than static hosting except STL export, a CPU-only Vercel Function (up to 60 s per export); the
Simulate and Suggest tweaks solvers run in the browser, and the RunPod GPU is only reachable from
the local studio server. Sign-in is the OpenID Connect code flow with PKCE (`api/auth/[action].ts`):

- `GET /api/auth/google?next=…` sends the browser to Google. The state and PKCE verifier ride in a
  10-minute signed cookie.
- `GET /api/auth/callback` exchanges the code, checks the ID token's issuer, audience, expiry and
  verified email, upserts the user (keyed by Google's `sub`), and sets a 30-day `HttpOnly`
  `waveopt_session` cookie.
- `POST /api/auth/logout` deletes the session.

The database keeps only the SHA-256 of each session token, so deleting rows from `sessions` signs
people out. Design writes also check the `Origin` header.

**Database** (Neon Postgres via the Vercel Marketplace): `users`, `sessions`, `user_flags`
(`db/migrations/`). `scripts/db.mjs` reads `.env.local` (`vercel env pull .env.local`):

```bash
node scripts/db.mjs migrate                       # apply db/migrations/*.sql (idempotent)
node scripts/db.mjs users                         # accounts and their flags
node scripts/db.mjs grant <email> <flag>          # the account must have signed in once
node scripts/db.mjs revoke <email> <flag>
node scripts/db.mjs copy-legacy-designs <email>   # copy waveopt/designs/* into that account
```

**Feature flags.** Unfinished features are switched on per account, as rows in `user_flags`
(`scripts/db.mjs grant <email> <flag>`), listed in `api/_lib/flags.ts` and `FLAGS` in
`web/src/server.ts`. `/api/me` returns the signed-in user's flags. The local studio and a plain
preview have every flag on.

| Flag | Gates |
| --- | --- |
| `enclosure` | The enclosure modeller. Without it, the landing card and the studio's Waveguide/Enclosure switch are hidden; `?mode=enclosure`, enclosure design links and saved enclosure designs open the waveguide modeller instead; `PUT /api/designs` refuses `kind: "enclosure"` (403). The code still ships in the bundle: the flag hides the feature, it does not protect it. |
| `design` | The Design page (`/design`, generative styling). On the hosted site `middleware.ts` answers 404 for `/design` and its own `design-*` script and style chunks unless the signed-in account has the flag, so the page does not exist for anyone else; the landing links and the studio's **Style ↗** button are hidden too. |

**Environment variables** (Vercel project settings):

| Variable | Purpose |
| --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | A Google Cloud OAuth client of type *Web application*. Its authorised redirect URIs must include `<origin>/api/auth/callback` for every origin that signs in (production, and `http://localhost:3000` for `vercel dev`). |
| `WAVEOPT_SESSION_SECRET` | Signs the short-lived sign-in cookie (`openssl rand -hex 32`). |
| `DATABASE_URL` | Set by the Neon integration. |
| `WAVEOPT_AUTH_ORIGIN` | Optional, e.g. `https://waveopt.example`. Pins sign-in to one origin, so preview deployments do not each need a registered redirect URI: signing in from a preview finishes on this origin. |
| `BLOB_READ_WRITE_TOKEN` | Set by Vercel when a Blob store is connected to the project; `WAVEOPT_BLOB_TOKEN` also works. The store must be **private**, the same store the reference horns use. Without it, Save and Load say why instead of doing nothing. |
| `WAVEOPT_USERS_PREFIX` | Optional. Defaults to `waveopt/users/`. |

Without the Google variables or the database, `/api/health` drops `accounts` and `designs` and
says what is missing; the rest of the site still works.

**Saved designs** live in the store as `waveopt/users/<user id>/designs/<name>.json`, one
library per account. Names keep only `A–Z a–z 0–9 space _ . -`.

The local studio has no accounts. With a Blob token it uses the older shared library,
`waveopt/designs/<name>.json` (`designs.py`, `WAVEOPT_DESIGNS_PREFIX`), and without one it
writes to `designs/` (`WAVEOPT_DESIGNS`). `scripts/db.mjs copy-legacy-designs` copies that
library into an account and leaves the originals in place. To have the local studio share your
hosted library, set `WAVEOPT_DESIGNS_PREFIX=waveopt/users/<your user id>/designs/`.

The header's **Delete** button removes the saved design whose name matches the current one.

```bash
npx vercel --prod        # from the repo root; the Cargo workspace must stay in the deployment root
npm run typecheck        # api/ (root package.json)
```

## The waveguide family

Coordinate frame: the throat is at z = 0 and the rim lies in the baffle plane z = depth. +Z points forward, +X is horizontal and +Y is vertical; θ is measured from +X towards +Y. This matches Boundary Lab and BEAT. Design JSON uses millimetres and degrees, and partial JSON is fine because missing fields take their defaults.

1. **Rim (hard constraint).** The mouth outline in the baffle plane: a rounded rectangle, an oval or circle, or a superellipse. The wall always lands exactly on it.
2. **OS-SE profile per azimuth** (Ath's formula):
   `r(z,θ) = √((k r0)² + 2 k r0 z tan a0 + z² tan² α(θ)) + r0(1−k) + (s(θ) L / q)(1 − (1 − (q z/L)ⁿ)^(1/n))`,
   where `s(θ) = s + Δs·cos²θ`.
3. **Coverage α(θ).** Either *auto* or *manual*:
   - *Auto*: solved in closed form so the OS-SE wall reaches `guide_fraction` × rim radius at the mouth.
   - *Manual*: set from H/V angles, `α(θ) = h(θ)·cos²θ + v(θ)·sin²θ` with `h(θ) = H/2 − (taper/4)·sin θ` and `v(θ) = V/2 − (skew/2)·sin θ`. With `profile.v_skew_deg` and `profile.h_taper_deg` at 0 this is the plain H/V blend.
   - *Defined coverage* (D. B. Keele, "A Loudspeaker Horn That Covers a Flat Rectangular Area from an Oblique Angle", AES preprint 2052, 1983; US 4,580,655; JBL 4660). For a speaker mounted high and aimed down at a floor area. **V aim** (`v_skew_deg`, manual mode) tilts the vertical pattern: V/2 + skew/2 down and V/2 − skew/2 up, so positive aims the beam down. **H taper** (`h_taper_deg`, manual mode) makes the horizontal coverage wider by taper/2 at the bottom of the pattern (near rows) and narrower by taper/2 at the top (far rows). The patent's rule for the taper is β(α) = 2·atan(W / (2√(X² + H²))), the angle the audience rectangle subtends at each elevation. **Mouth offset Y** (`rim.offset_y`, auto and manual) moves the mouth centre above or below the throat axis, which steers the beam towards the longer wall; in auto mode it is what makes α(θ) asymmetric. The throat stays round. Every coverage angle (H ± taper/2, V ± skew) must stay within 4..170°, and the throat must stay inside the offset rim. The instant checks report the up and down half-angles and the bottom/top H coverage, and the BEM summary shows where the vertical −6 dB edges centre. Stand pads, mould boxes and base sizes use the larger of the top and bottom extents. To check an asymmetric part against measurements (`compare --meas`), measure the vertical plane over the full ±180°: a one-sided measurement is mirrored, which assumes a symmetric horn.
4. **Crease layers.** These add to α(θ) and are what shape the creases and ridges inside the fixed rim:
   - `Signed`: `A·sign(c)|c|^p`, with `c = cos(m(θ − φ))`.
   - `Peaks`: `A·|c|^p`, giving 2m sharp creases.

   Ath's Tritonia is exactly `α = 48.5 − 7 cos⁵(2θ) − 16 sin¹²(θ)` with `s(θ) = 0.7 + 0.2 cos²θ`. That is the default preset. Optional *spiral twist* rotates the crease phase with depth.
5. **Morph onto the rim.** `r = r_osse(z) + w(t)·(R_rim(θ) − r_osse(L))`, with `w = ((t − fixed)/(1 − fixed))^rate`.
6. **Flutes.** Fine radial ripples with a smooth axial window, so the rim stays exact.
7. **ES-800-like (parametric).** An editable stand-in for Joseph Crowe's ES-800 bi-radial horn. It uses the published 300×152 mm outline and the 1" throat on 4 × M6 / 76 mm, and is the closest fit of this family to the real horn's simulated beamwidth. For exact comparison use the real-geometry reference (see Reference horns; needs blob access).
8. **Faceplate.** A flat flange around the rim, flush with the baffle, with countersunk screw holes. For a part that stands free, **Faceplate → Front** (`faceplate.style`) can be *Rolled lip* (`roundover`) instead: there is no plate, and the wall rolls over the rim into a rounded edge of radius `faceplate.lip_radius`. The lip starts tangent to the wall at the rim, so there is no crease. It rolls past the outermost point to a 45° underside, then a 45° taper runs into the body. Each azimuth is worked in its own meridian plane, so on rectangle corners the lip is narrower in plan than its radius (exact on circles). Where the wall meets the rim at β from the axis, the lip stands ρ(1 − sin β) in front of the rim plane; it is flush when the wall is tangent to the baffle. The lip radius must be at least `print.wall` and at most half the depth. A lip can't be combined with the *Box* base, which has its own flat front. Choosing the lip in the UI also sets the simulation to *Part alone*; in a baffle box the instant checks warn, because the BEM would still set the part flush in the box.

### More starting points

These presets reuse the same model. They are starting points, not tuned designs; see the benchmark table in `docs/benchmarks.md`.

| Preset | What it is |
|---|---|
| Biradial · flat bottom | The ES-800 stand-in with a 6 mm flange, 4 × M6 on 76.2 mm at 45° and **Printing → Base** set to *Flat bottom*, so it sits on top of a cabinet. |
| Biradial · box | The same horn carved into a solid block 10 mm above the faceplate's bottom edge, to print split or to cast in concrete. |
| Round deep · cradle stand | The deep round horn on a printed cradle stand: a saddle under the driver, screw feet and a pad under the horn behind the flange. |
| Round deep · JMLC-like | A 220 mm round, 110 mm deep horn with a rolled-back mouth (80° manual coverage, k = 1.2, s = 0.8, n = 4). |
| Free-standing round · rolled lip | Round OS with a 15 mm rolled lip instead of the faceplate, simulated as the part alone, and a 45° body, so the whole part prints mouth-up without supports. |
| Elliptical shallow · SEOS-like | A 300 × 230 superellipse (exponent 2.4), 70 mm deep, 100° × 80°. |
| Narrow PA 60°×40° | A 200 × 130 rectangle, 120 mm deep, for narrow PA-style coverage. |
| C4 · Square Twister, C4 · Cross Ribs | The C4 example designs from `examples/designs/` as presets: four identical quarters, so one print or mould file serves every quadrant. |
| Defined coverage · Keele-like 110°→38° | A 260 × 160 rectangle, 100 mm deep, in the spirit of the JBL 4660: H 74° with a 72° taper (110° at the bottom, 38° at the top), V 70° with a 30° skew (20° up, 50° down) and the mouth 20 mm below the throat axis. Half model. |
| DE250 validation · Round 130 | A free-standing Ø130 × 46 mm axisymmetric 90° OS guide that prints support-free on one plate with its DE250 adapter ring, for checking the BEM on a workbench (`docs/validation.md`). |

### Symmetry and cost

Mirror symmetry is detected numerically by comparing r(θ) with r(−θ) and r(π − θ). The BEM then solves a quarter model (`xy`) or a half model (`x`). Breaking only the top/bottom mirror gives the half model (2× the unknowns, about 8× the LU cost):

- vertical skew, H taper or mouth offset (defined coverage)
- an off-centre axis in the baffle

Asymmetric shapes need the full model, which means 4× the unknowns and up to 64× the LU cost. Shapes that need the full model:

- spiral twist
- odd `Signed` harmonics
- odd flute counts

The UI shows a cost badge.

## Simulation

**Body.** The BEM body is closed:

- a flat throat piston (tag 2, unit normal velocity), or for a dome tweeter mount a spherical-cap dome recessed below the tweeter face (see Dome tweeter mount)
- the horn wall (tag 1)
- a rigid enclosure (tag 3). This is either a box with rounded edges and the waveguide flush in its baffle, or the printed part alone.

All parts are meshed by a contour loft. Rings are sampled at equal arc length, neighbouring rings are stitched in θ order (conforming by construction), and vertices sit exactly on the symmetry planes. Element sizes are graded from throat to mouth to baffle to rear, like Ath/Boundary Lab: Quick uses 5/11/24/45 mm and Full uses 3/6.5/15/32 mm.

These are target spacings, not maximum triangle edges or frequency-validity guarantees. Studio reports the **actual longest triangle edge per physical tag** (horn, source, enclosure) and, at the requested maximum frequency, `elements/wavelength = c/(f h)` and `kh = 2 pi f h/c`, where `h` is that edge in metres and `c = 343 m/s`. It also reports `c/(6 h)` as a conservative **6 elements/wavelength guideline frequency**, not a validated accuracy ceiling. Meeting this guideline does not establish convergence; exceeding it flags potential underresolution, including on the enclosure even when the horn is finer.

An underresolution warning stays visible during and after simulation, including cached runs, and is included with the score/report. Adaptive or high-order quadrature improves integral evaluation on the existing mesh; **quadrature accuracy is not discretization accuracy**. Reliable high-frequency plots and scores require mesh-convergence checks. Studio neither truncates the requested frequency range nor silently increases mesh sizes/cost to satisfy the guideline.

**Solvers.** Three backends share one request/response shape (`jobs.Backend`):

- **horn-bem** (default, `crates/horn-bem`): native Rust collocation Burton–Miller with constant elements, analytic singular terms, kh-adaptive quadrature, rayon and faer LU. It needs no Julia and runs a Quick sweep in about 3 s locally. It is cross-checked against BEAT on real waveguide meshes (`docs/benchmarks.md`).
- **BEAT CPU**: the reference solver, described below.
- **BEAT CUDA on RunPod**: the same engine on a GPU.

BEAT Engine (the solver behind Boundary Lab) runs as a separate warm Julia process with inline meshes. It uses Galerkin P1/DP0 Burton–Miller, dense LU, float32 and the `exp(+iωt)` convention. Outputs:

- complex pressure on horizontal and vertical arcs (±180°, 5° steps, 2 m from the mouth centre)
- throat radiation impedance

The integration is validated against the analytic pulsating sphere: impedance within 0.8 %, pressure within 0.4 %, and phase matching (`python/tests/test_beat_validation.py`).

**Tiers.** Frequencies are solved endpoints-first, then by van der Corput refinement, so plots fill in progressively.

| Tier | Mesh | Frequencies |
|---|---|---|
| Quick | quick | 16 log-spaced, 400 Hz–16 kHz |
| Full | full | 32 log-spaced, 250 Hz–20 kHz |
| Boundary Lab | full | 41 log-spaced, 200 Hz–20 kHz (Boundary Lab's default sweep) |

These are requested solve ranges, **not validated accuracy ranges**. Neither tier is guaranteed accurate towards 16-20 kHz; inspect its resolution diagnostics before interpreting high-frequency results or scores.

**Mesh scale.** The **Mesh scale** field below the tier (0.1–1, also `mesh_scale` in `/api/jobs` and `/api/bem-mesh` and `--scale` on `horn-cli wg bem`) multiplies the tier's element sizes for parametric waveguides. Scale s gives about 1/s² the unknowns, 1/s⁴ the dense-matrix memory (8 bytes × triangles²) and 1/s⁶ the solve time; the Sim mesh label shows the resulting triangle count and matrix size before you run. Memory is the real limit: the browser solver refuses matrices over 3 GB (about 19k triangles), and server jobs refuse matrices over half the machine's RAM (`WAVEOPT_MAX_MATRIX_GB` overrides). Auto-run and Suggest tweaks always use 1.

A finer mesh is not proof of convergence. Run the same design twice at different scales (same tier) and the **Mesh convergence** card shows how far the results moved: beamwidth change per frequency, polar RMS change (normalized SPL, dB) and throat-impedance change, plus the score change. Small changes mean the coarser mesh was already adequate there. For complex-pressure comparisons over several levels, use `scripts/dev/bem_convergence.py --scales 1 0.7 0.5 0.35`. Result caches are versioned with the mesher; the symmetry-detection/edge-diagnostics revision invalidates older persisted results.

Measured times are in `docs/benchmarks.md`.

### Comparing with Boundary Lab

[Boundary Lab](https://github.com/JWSound/boundary-lab) solves the same exterior problem with a different BEM. To compare point by point:

1. Pick the **Boundary Lab** tier, which solves its default 41 frequencies on the Full mesh.
2. Pick the polar origin that matches its project. Boundary Lab measures from the mesh file's origin, so an untranslated mesh with the throat at z = 0 needs **Polars from throat** (`polar_origin: "throat"` in `/api/jobs`). The default, **Polars from mouth**, matches a mesh moved back by the horn's depth.
3. When the run finishes, **Export polars** on the Directivity card downloads a zip in Boundary Lab's text format: `H 10.txt`, `V -20.txt` and so on, each with frequency, SPL and phase relative to 10°. REW and VituixCAD import the same files.

waveopt writes every 5°; Boundary Lab writes its own polar step (10° by default). The plots also differ: the Directivity card is normalized to on-axis, and Boundary Lab's isobar to 10° by default.

Expect close agreement, not identical numbers. horn-bem uses collocation with constant pressure per triangle, while Boundary Lab's BEAT engine uses linear pressure, so they converge to the same answer but differ on any finite mesh. A parametric design is also meshed differently from an STL of the same part. The 3D pressure view is only available for mouth-origin runs.

### 3D pressure

After a waveguide simulation, choose **Pressure** above the model or **Show 3D pressure** beside the verdict.
Drag to orbit the radiation pattern and scroll to zoom. The surface extends farther in louder directions.
The angular grid is spaced every 15°, and the white contour traces −6 dB relative to the on-axis level.
The H and V readings give the first −6 dB crossing on each side of the axis for the two solved sweeps.

**Azimuth** moves the mic left or right and **Elevation** moves it up or down. The mic stays 2 m
(6.56 ft) from the mouth-plane centre. The graduated ring marks the horizontal orbit at this distance.
**Reset view** restores the camera and puts the mic on axis.

To find a narrowing beam, set an off-axis mic position and scrub **Frequency**. Its coloured strip
shows the response at that position across the sweep. Colour and surface radius encode relative
level from −24 to +6 dB. The readouts give the unclipped difference and simulated SPL.

The solver samples horizontal and vertical arcs every 5°. The 3D view uses the completed run,
blending neighbouring horizontal and vertical levels in dB at the same angle off axis. Values
marked **≈** are estimates. Features between the sampled arcs can be missed. Editing the model
closes the overlay until you restore the simulated design or run a new simulation.

### Acoustic field

Private admin preview: available only to the signed-in Google account
`brian@brianhurlow.com`; hidden for other accounts, signed-out visitors and local
previews without hosted identity. The server derives eligibility from the verified
session, ignores database grants of this flag for other users, gates the feature
JavaScript chunk and rechecks access before every preparation sweep.

Complete a parametric waveguide simulation using **horn-bem · this browser**, then
click **Prepare animation** in the Acoustic field card. A dedicated sweep repeats
the analyzed design's solve at its exact mesh tier, mesh scale and frequencies,
requesting complex pressure on every solver triangle and on both central air slices.
Ordinary simulations and Suggest tweaks keep their existing workload and cache.
Preparation reports progress and can be cancelled or retried without losing the
existing analysis. Only the current prepared field is retained in memory.

The view starts paused, at the solved frequency nearest 1 kHz, with surface pressure
and the horizontal XZ slice. Choose Surface, Slice or Both; switch to the vertical
YZ slice; use Cutaway to expose the interior. Drag to orbit, scroll to zoom, and
Expand for a larger view. The frequency slider snaps to solved frequencies; arrow
keys step one frequency, Shift steps five, and Home/End jump to the available ends.

**Pressure level** shows static magnitude contours in the application's dB convention,
`20 log10(|P| / 20 µPa)`, over a 36 dB window. **Oscillating pressure** shows
`Re(P exp(iφ)) = Re(P) cos φ − Im(P) sin φ` in blue–white–red, consistent with the
solver's `exp(+iωt)` convention. Play advances one phase cycle every two seconds:
this is a slowed visualization of a steady harmonic solution. The mesh is stationary.
Surface and both slices share a pressure scale, selected for the current frequency
or the whole sweep. The scale stays fixed as phase changes. Source pressure can be
much larger than radiated pressure, so distant wavefronts can look pale on this
shared linear scale.

Slice bounds follow the symmetry-expanded body, with 25% of its largest dimension
as padding and at least one largest dimension forward of the mouth. In the solver
frame, coordinates are metres and the mouth is z = 0. The grid targets eight samples
per shortest wavelength, capped at 256 samples per axis; frequencies above its
sampling limit are listed as disabled and cannot be selected. Solid interiors and
boundary samples are masked, and cells intersected by a wall are removed to prevent
interpolation across thin solids. Surface colors remain constant per solver triangle.

Frequency changes upload prepared pressure data; phase playback changes a shader
uniform, with no additional acoustic solve. Hidden and paused views stop drawing,
and replaced WebGL resources are disposed. The card labels the analyzed design,
retains mesh-resolution warnings, and reports when current geometry or the selected
simulation has changed. Cabinets, server backends, imported/reference horns,
transients, volume rendering and animation export are outside this view's scope.

Validation: `cd web && npm run wasm && npm test && npm run build`, plus
`cargo test -p horn-bem --release`. For real browser preparation and playback,
start `npm run preview -- --port 4174` and run
`node tests/acoustic_browser_smoke.mjs http://127.0.0.1:4174/` from `web/`;
add `--full` for Full. The script uses Chrome's Metal backend on macOS; set
`CHROME` to another Chrome binary or `ANGLE=swiftshader` for software rendering
(which may exceed the 100 ms interaction target). Screenshots go into `.context/`. The browser smoke test supplies test-only hosted
identity fixtures; `acoustic_access_smoke.mjs` checks that signed-out visitors,
other accounts and failed identity lookups cannot see or load the feature.

## Acoustic lens

A waveguide can carry a path-length lens in front of its mouth (**Acoustic lens** group, `lens` in the design JSON). The lens follows the classic JBL designs: HL89 "Gold Wing" (serpentine), and HL91 and 537-500 (slant plate). The geometry lives in `crates/horn-geometry/src/waveguide/lens.rs` and the plate mesher in `crates/horn-mesh/src/lens_mesh.rs`.

**How it works.** A stack of plates forces the sound between them along a longer path than the lens depth. The path index n is the path length per unit of depth:

- **Slant plates (Kock):** flat plates tilted by α, so n = 1/cos α.
- **Serpentine:** plates bent into a filleted ±β zigzag, so n ≈ 1/cos β, in a shorter stack.

A lens that is deeper at its ends delays the edges and spreads the beam horizontally. The plan outline is a hyperbola, T(x) = T0 + Δ(x)/(n − 1), where:

- Δ(x) = (√(F²+x²) − F) − (√(R²+x²) − R)
- the focus is F = (W/2)/tan(spread/2)
- R is the radius of the wavefront arriving from the horn (0 = plane).

The presets reproduce the published lens depths: HL91-style is 62 mm against the datasheet's 60, and HL89-style is 120 mm against 118.

**Presets:**

| Preset | Lens | Mesh size |
|---|---|---|
| JBL HL91-style · slant-plate lens | 10 plates at 45°, 250 × 150 mm | ≈5.4k triangles on Lens quick |
| JBL HL89-style · serpentine lens | 10 plates in a 45° waveform, 505 × 178 mm | ≈15k triangles on Lens quick (a 1.8 GB matrix): GPU, or a long CPU run |
| Lens demo · compact slant | 6 plates, 180 × 96 mm | ≈2.1k triangles, about 10 s in the browser |

Ticking **Enable lens** on any design adds a slant-plate lens sized to its mouth.

**In the BEM:**

- **Plates.** The solver needs closed surfaces, so every plate is its own closed thin slab (tag 31). It has top and bottom faces at ±t/2 along the centreline normal, joined by bands along the rear edge, the front edge and the ends.
- **No contact.** Plates touch nothing: there are no side cheeks, and a standoff separates them from the mouth. Expect a small leak round the plate ends compared with a real lens.
- **Symmetry.** Neither family is top/bottom symmetric, so a lens forces a half model (`x`).
- **Accuracy checks.** `thin_slab_beside_interior_source` (horn-bem validation) checks plates 1.5–4.5 mm thick with elements up to 6t wide against an exact solution: within 0.05 dB and 0.4°. `lens_widens_the_horizontal_beam` checks the physics end to end (run with `cargo test --release -p horn-mesh -- --ignored lens`): on the demo, the horizontal beamwidth at 4 kHz goes from 64° bare to 128° with the lens. Plate thickness moves it by less than 3°, and f32 agrees with f64 to 0.1°.

**Tiers.** Plates add unknowns over their whole area, so lens designs get their own tiers:

| Tier | Frequencies | Lens element size |
|---|---|---|
| **Lens quick** | 16 frequencies, 300 Hz–5 kHz | 11 mm |
| **Lens full** | 24 frequencies, 250 Hz–8 kHz | 7 mm |

- The score is judged over the tier's band, for example "1–5 kHz".
- Problem size: the usual dense-matrix memory limits apply (half the RAM on the server, 3 GB in the browser). Full-size HL89 runs are best on the GPU backend.
- Auto-run uses Lens quick and is skipped above 6k triangles.
- **Plate gap.** A gap g between plates carries cross modes above c/2g, so the checks warn when that falls below 12 kHz.

## "Will it sound decent?" — the score

`python/waveopt_studio/metrics.py` computes everything from the H/V polars:

- normalized isobars
- −6 dB beamwidth
- pattern-control frequency: the lowest frequency above which beamwidth stays within ±22 % of the band median
- beamwidth constancy: σ of log2(beamwidth) above 1.5 kHz
- lobing/fingering: the largest re-rise after a dip in the main lobe, plus an on-axis-dip check
- CTA-2034-style listening window, early reflections, sound power (two orbits, spherical-band weights) and DIs
- throat impedance ripple: RMS deviation of normalized Re(Z) from a smooth fit, 1–12 kHz

Directivity is judged up to 16.5 kHz. Above that a 1" throat beams regardless of the horn, so it is reported as a note. The pattern-control sub-score is continuous: it is the log-frequency-weighted fraction of 1–16.5 kHz where beamwidth stays within ±10 % (fading to ±30 %) of its median above 2 kHz. This keeps small solver differences from flipping it.

Five sub-scores combine into a 0–100 score:

| Sub-score | Points |
|---|---|
| Pattern control | 25 |
| Constant beamwidth | 25 |
| Clean polars | 20 |
| Smooth DI | 15 |
| Smooth throat load | 15 |

The verdict is Excellent (≥ 80), Good (≥ 65), Fair (≥ 50) or Problematic. These thresholds are **screening heuristics**, not a standard. Read them with the plots. The 2 m observation distance is not far-field for large mouths at high frequency; Boundary Lab uses the same convention, and normalizing to on-axis keeps the comparison fair.

## Preset scores

`/presets` (linked as **Scores** next to the preset menu) lists every built-in waveguide preset with its score solved
ahead of time, so you can see which land in the Good or Excellent range without simulating each one. Filter by score
(65+, 70+, 80+), driver and mount, switch between the Full and Quick tier, and click a row for its beamwidth curves and
score notes. **Open** loads the preset in the modeller.

`scripts/dev/preset_scores.py` solves each preset at both tiers with the native horn-bem (lens presets on the lens
tiers) and renders a thumbnail into `web/public/presets/`. Solves are cached by design hash, so a rerun only solves what
changed. `python/tests/test_preset_scores.py` fails when a preset, the mesher or the score changes without a rerun:

```bash
cargo build --release -p horn-cli -p horn-bem
python/.venv/bin/python scripts/dev/preset_scores.py
```

## Reference horns (real geometry)

The **Model** menu has a **References (compare)** group. A reference is a real horn built from its CAD/STL file and simulated with the same solvers, conditions and score as your designs. Simulate it, click **Pin as reference**, then switch to your own design to see its beamwidth curves and score delta overlaid. References are fixed geometry: they cannot be edited, tweaked or exported.

Reference meshes are third-party designs, some proprietary, so they are **not in git**. They live in the private Gooey Vercel Blob store under `waveopt/references/`:

- `manifest.json` is the catalog: id, name, description, author, license, source URL, throat radius, symmetry, mount and driver-plug size per horn.
- `<id>/body.stl` is the horn in the standard format: one closed STL of the whole horn, in mm, with the throat centre at the origin, the throat plane at z = 0, +Z towards the mouth, X horizontal and Y vertical.
- `<id>/source/` keeps the original downloaded files.

Set `WAVEOPT_BLOB_TOKEN` (a read-write token for that store; `BLOB_READ_WRITE_TOKEN` also works) and the server fetches the catalog, downloads each body once into `runs/references/files/`, and caches the meshes. Without a token the group is hidden. For offline work, put a `manifest.json` plus bodies in `references/` (gitignored) or the dir in `WAVEOPT_REFERENCES`; a local manifest replaces the blob catalog.

Each manifest entry also sets the mount:
- **free**: the part on its own, with the driver as a cylindrical plug behind the throat. The plug's face inside the throat is the source.
- **baffle**: the part flush in the front of a rounded box, 260 × 320 × 240 mm or larger if needed (the studio's default cabinet). The box face at the bottom of the bore is the source. Flush parts are stored as the solid under their front-visible surface, so hidden ribs and screw holes don't form cavities.

`references.py` remeshes the closed body (pymeshlab, 6 mm for Quick, 3.5 mm for Full). Exterior surfaces away from the horn are coarsened to 20 mm / 12 mm and tagged separately: the baffle box and driver plug as enclosure (tag 3), the part's back and outer walls as outer (tag 5). The resolution diagnostics then report the horn surface on its own. Finally the body is cut to the quarter or half model given by the manifest's `symmetry`.

To add a horn, convert it and upload it with `scripts/dev/normalize_reference.py`. The script reorients the file (`--frame`), centres it on the throat bore, unions parts or mirrors half models (`--mirror`), measures the throat and symmetry, writes `references/<id>/body.stl`, and with `--upload` stores the files and updates the manifest. Run it with `--help` for the options.

## Importing a mesh

**Import mesh…** in the top bar (local server only) loads a waveguide made elsewhere as an STL, 3MF, OBJ or PLY file, and simulates it like a reference horn. It goes through the same normalizer as `normalize_reference.py` (`python/waveopt_studio/normalize.py`):

- The file is reoriented so the chosen *mouth* axis becomes +Z, scaled to mm, and centred on the throat bore.
- The source plane is put at the narrowest bore nearest the rear by default, which is where the driver bolts on. You can also give it in mm above the rear.
- Symmetry is detected so the solve can use a quarter or half model.

*Flush in a baffle box* keeps only the solid under the front-visible surface. Screw holes are plugged and back structure is ignored, so open or ribbed CAD files work. The box is prefilled from the design on screen, so the import is simulated in the same fixture as the design you compare it with. *Free-standing* needs a watertight file and adds the driver as a plug behind the throat, Ø100 × 60 mm by default (`plug_r`, `plug_len` on `POST /api/imports`; a B&C DE250 is 60 / 62).

Imports are stored in `runs/imports/<id>/` and listed under **Imported meshes** in **Model**. The local server prepares the tagged mesh for the chosen tier. Grouped sources can use the browser solver or a server backend. Independent sources use the native solver on the local server. **Original body** shows the normalized geometry before remeshing. **Pin as reference** keeps a result for comparison with the next solve. **Delete import** removes the selected mesh from the server. A copied link to an import needs access to that same server. The API is `POST/GET /api/imports` and `DELETE /api/imports/{id}`.

### Marking the driven surface

An STL does not say where the sound comes from. Without marks the source is the narrowest bore near the rear. To choose it yourself, use the 3D view that the import dialog shows once a file is chosen. The model stands as it will in the studio, so the view also shows whether the mouth axis is right.

- **Click a surface** that moves: a closed throat, a cone, a dome. Faces that meet at less than 25° count as one surface. Set *One surface up to* to 10° if a fillet joins the source to its surroundings, or to 40° for coarse facets.
- **Click a hole** where the driver sits. Two kinds are found: gaps in the triangles (a horn exported without its throat face) and the rims of openings in a solid (the throat of a print STL, a woofer cut-out, a side entry). A flat piston closes the hole. The eight largest holes are also listed below the view.
- A click picks the smallest thing under the cursor, so a throat can be picked through the mouth. Click again to remove a mark. The yellow arrow shows which way the source pushes; **Flip** turns a hole's source around.

When you mark several surfaces or holes, local Studio offers **Drive each mark independently**. Leave it checked to edit velocity, gain, phase, polarity and delay per mark in **Analyze**. Uncheck it to drive all marks together at 1 m/s along their normals. See [Independent sources](multi-source.md) for the full-body solve, complex exports and headless search.

What the mount does with a marked source:

| | Flush in a baffle box | Free-standing |
|---|---|---|
| Source | must be visible from the front | anywhere on the outside |
| Hole in the rear face | closed by the piston | also gets the driver plug, Ø100 × 60 mm |
| Hole elsewhere | closed by the piston | closed by a piston with a 10 mm cap behind it, or a flush one if it fires outwards |
| Open mesh | fine | tick *Close the other holes with rigid caps*, or the import is refused |

A piston flush with a flat face is set back 1 mm, as cones are in cabinet meshes. The source plane becomes z = 0, and the axis runs through the centre of the marks that face the front (through the middle of the body if none do). The import is refused if less than 85% of the source reaches the outside air, for example when a hole fires into a sealed cabinet. The mesh is refined around small sources, down to 1.5 mm.

`python/waveopt_studio/sources.py` does this. `POST /api/imports/inspect` (a file, `units`, `edge_angle`) returns the mesh with a surface id per triangle and the list of holes. `POST /api/imports` then takes the marks as a JSON field, and `close_openings`:

```json
{"edge_angle": 25, "patches": [{"kind": "hole", "id": 1, "fires": "in"}, {"kind": "surface", "id": 4}]}
```

Add `"independent": true` to the source object to keep the marks separate. The default API behavior groups the marks. For holes in a solid, `fires` set to `out` is along the hole's normal, `in` is down into it. The ids hold for one file, unit and `edge_angle`.

### Print STLs

A WaveOpt print STL (Export → Whole body) imports with its source on the rear face. That includes the straight throat-diameter bore through the rear plate (`print.rear_thickness`, often 14–20 mm), which the parametric BEM leaves out: its piston is at z = 0. Comparing the two runs shows what that bore does.

## Labelled analysis meshes (`.msh` + `.waveopt`)

In local Studio, choose **Import mesh** and select both files together. The native multi-source solver requires a full mesh with symmetry off. Use **Case + mesh** in Analyze to export the pair and **Drives** to save the current mix separately.

- `horn.msh` says which triangles belong to which surface: ASCII Gmsh 2.2, triangles only, in mm, wound
  outwards, one named physical group per triangle. Boundary Lab uses the same layout.
- `horn.waveopt` (JSON) says what each surface does: `rigid` or `moving`, which surfaces move together (an
  excitation, driven at 1 m/s along the surface normal), the mirror symmetry, and the observation origin
  and axes. It holds the SHA-256 of the mesh, so editing the mesh makes the pair invalid.

Loading fails with an error that names the surface when a group has no boundary or a boundary no group, when
a moving surface has no triangles or is not in exactly one excitation, or when the mesh is open away from its
symmetry planes or wound inwards. Unknown fields and versions are rejected.

`crates/horn-mesh/src/msh.rs` writes the pair. `python/waveopt_studio/msh.py` and `case.py` read, check and
write it. Both sides are tested against `python/tests/fixtures/msh`; after a deliberate format change,
rewrite those files with `UPDATE_FIXTURES=1 cargo test -p horn-mesh msh`.

## Reference matrix (solver regression check)

`matrix` simulates every reference horn and compares the run with an earlier one. Use it after changing the BEM solver:

```bash
export WAVEOPT_BLOB_TOKEN=...                                # catalog + run storage
python/.venv/bin/python -m waveopt_studio matrix             # rebuild horn-bem, run all, compare with the latest run
python/.venv/bin/python -m waveopt_studio matrix --baseline <label> --only es800 mcl-60x60-horn
python/.venv/bin/python -m waveopt_studio matrix --list      # stored runs (local and blob)
python/.venv/bin/python -m waveopt_studio matrix --report <label> --baseline <label>
python/.venv/bin/python -m waveopt_studio matrix --gallery <label>  # HTML: 3D model + score per horn
```

Each run:
- rebuilds `horn-bem` first for the Rust backend (`--no-build` to skip);
- never reuses cached job results (`--cached` reuses them, which is only useful for re-reporting);
- records the git commit, the solver binary hash and each horn's mesh hash and triangle count.

The run is saved as `runs/matrix/<label>.json` plus a Markdown report and an HTML gallery (each horn's simulated body as an orbitable 3D model next to its score, beamwidth table and beamwidth-vs-frequency chart). The JSON and report are also uploaded to `waveopt/matrix/` in the blob store, so a baseline made on one machine can be used on another. The report gives:
- score, −6 dB beamwidth at 1/2/4/8/16 kHz, DI and lobing per horn, each with its change from the baseline;
- the largest score, beamwidth and DI changes;
- the solve-time speedup on unchanged meshes.

Horns whose mesh changed are marked ⚠, so a geometry change isn't read as a solver change; `--remesh` rebuilds the reference meshes when the mesher itself changed. `--backend beat-cpu` runs the same matrix on BEAT, for cross-checking.

## Suggest tweaks

`explore.py` runs a two-round coordinate search on the parameters that mostly affect the sound:

- rim reach (or manual coverage angles)
- termination s and n
- OS k
- morph rate
- crease depths

Everything visual stays fixed: the rim, crease harmonics and sharpness, flutes and faceplate. Each candidate is a Quick-tier BEM job. The best three are then re-scored on the Full tier, and the list is ranked by that. Results are cached, so re-runs are cheap.

The throat exit angle is varied only when you opt in, because it must match your driver.
Typical cost is about 40 evaluations: about 1 minute on the GPU, about 2–3 minutes with
horn-bem, or about 1.5–3 minutes in the browser.

With the in-browser backend, `web/src/bem/explore.ts` runs the same search. It returns the
same candidates as the native explorer.

## Printing

The printable solid prints with the rear plate on the bed and the mouth up:

- The horn cavity is a bowl, so it is support-free when the wall flares monotonically (the instant checks flag pinches).
- The outer body is a shell at least `print.wall` thick around the cavity. The wall is measured along the meridian (a ball offset), so it holds where the flare turns towards the faceplate.
- **Printing → Max overhang** (`print.max_overhang_deg`, 45–90°, default 90) sets how steeply the body may step outward per layer. At 90° the shell follows the horn and the rear footprint is just the driver boss (about Ø92 mm for a 1" driver, instead of up to 175 mm for a wide part). A whole-body print then needs supports on the outer, non-acoustic surface, and the print report says so; print halves or quarters on a cut face to avoid them. At 45° the body grows out to the faceplate and prints support-free, as before.
- A driver boss carries the blind driver bolt holes and tapers into the body at 45°. The default is the standard 1" pattern, 4 × M6 on a 76.2 mm circle at 45°: the bolts stay off the quarter seams, and a two-bolt driver such as the DE250 uses two of the four holes. **Driver & throat → Driver pattern** fills in other common flanges (2-bolt 76.2 mm, 3-bolt 57 mm, 4-bolt 101.6 mm for 1.4"/2" drivers).
- **Driver & throat → Bolt holes** picks how the bolts hold. *Heat-set inserts* are plain holes (`print.driver.hole_diameter`, 8 mm for M6). *Printed thread* (`hole_style: "thread"`) models a right-hand ISO metric thread into each hole: `thread_diameter` (M3–M8, ISO coarse pitch unless `thread_pitch` is set) plus `thread_clearance` (0.3 mm by default), with a short lead-in chamfer at the rear face. The bolts then screw straight into the part, which suits a horn with nothing behind the rear plate for a nut. Because the hole is in the model, the slicer wraps it in solid perimeters rather than sparse infill; use at least 4 perimeters and run a bolt in once before fitting the driver.
- *Through-bolt + nut* (`hole_style: "through"`) is for studs or bolts fixed in the driver, where the horn can't be turned onto them. The boss becomes a flat flange `hole_depth` thick ("Flange thickness"), with no 45° cone on top. Clearance holes of 1.1 × `thread_diameter` + `thread_clearance` (6.9 mm for M6) go right through it, and each bolt takes a washer and nut on the horn side. The flange reaches `bolt_circle`/2 + seat/2 + wall, where the seat is 2 × size + 5 mm (Ø17 for M6). The body above must be slim enough to reach the nuts from the side (the flare overhangs them from the front): use a steep **Max overhang**, and on a rolled lip a steep **Lip taper**. The print report warns when the wall leaves less than 15 mm over the seats. It also gives the stud length needed: flange + 1.1 × size + 1.5 mm proud of the driver face. Under a flat base, plinth or legs, or where the body already covers the flange, the boss keeps its cone and gets a flat-bottomed, seat-sized pocket cut down to the flange at each bolt instead.
- The flat ledge under the faceplate needs supports, on a non-acoustic surface only. Alternatively choose the 45° chamfer ledge and chamfer the baffle cutout to match.
- A rolled lip (**Faceplate → Front**) needs no supports: its underside stops at 45° and a 45° taper joins the body. Below the taper, **Max overhang** applies as usual. The taper runs all the way to the rear face if the shell is slimmer than it, which fills the body out to a cone. **Faceplate → Lip taper** (`faceplate.lip_taper_deg`, 45–90°, default 45) steepens it. At 90° the body below the lip follows **Max overhang**, which slims the body around the throat (for through-bolt nuts, say) but needs supports under the lip and shell. A lip has no faceplate holes. The TPU mould parts at the lip's widest point (see [tpu-mould.md](tpu-mould.md#rolled-lip)).

The holes are cut with `manifold3d` booleans at export. The print report includes `rear_footprint_mm`, the size of the rear face on the bed.

**Export → Surface** picks the mesh the STLs are cut from (remembered per browser, like the export type):

- *Smoothest* (default, `tier=print`): the `print` mesh tier, 0.6 mm edges on the horn, 1.2 mm on the faceplate and outer body, 2 mm at the rear. The horn surface is ~0.01 mm (p99) off the true surface, so a print or a cast shows no faceting. The outer body's radius table is sampled at least as finely as its facets for this tier, which keeps its creases to a few hundredths of a millimetre.
- *Standard* (`tier=preview`): the 3D-view mesh, 2.5–10 mm edges, ~0.07 mm off at p95 and 0.18 mm at p99, with 7° creases between facets. Small files, fine for checking fit.

Measured on **C4 · Cross Ribs** with through bolts (local exporter):

| Surface | Whole body | Halves zip | TPU mould zip |
|---|---|---|---|
| Standard | 0.1 s, 1 MB, 29k triangles | 0.2 s | 0.4 s |
| Smoothest | 0.8 s, 30 MB, 604k triangles | 1.3 s, 10 MB | 3.9 s, 10 MB |

The report's `tier` field says which mesh was used, and the toast shows it with the whole body's triangle count. `waveopt-studio export` takes `--tier print|preview` and defaults to `print`; `POST /api/export/stl` takes `?tier=` and defaults to `preview`. Hole and thread cutters keep fixed segment counts (32 around a Ø7 mm hole is ~0.03 mm of sagitta), which is invisible after printing.

### Sitting on a cabinet: flat bottom, plinth, legs, stand, box, brackets

A waveguide that sits on top of a cabinet rather than in a baffle needs something under its rear. **Printing → Base** (`print.base`) adds it. The floor is the faceplate's bottom edge (or the rolled lip's lowest point), lowered by `offset`.

- *Flat bottom* fills the lower half of the outer body down to the floor, between the body's sides, so the underside is flat and in line with the faceplate. The fill reaches 0.2 mm below the faceplate edge, so the body carries the weight.
- *Plinth* is the same fill, limited to a central band `width` wide (default 60% of the faceplate) and optionally `length` long from the bed face.
- *Legs* are the plinth with a channel cut out between two legs `width` wide (default 20 mm) and `leg_spacing` apart (default: under the edges of the rear face). The channel's ceiling stays 0.8 mm under the body, so it never touches the shell. The preview shows the channel in black; it is cut at export.

All three start on the bed face, so a mouth-up print needs no extra supports, and they are part of the solid that the splitter cuts. The instant checks warn when the horn wall dips below the floor (raise the offset or the faceplate margin). With a base, the faceplate holes stop just behind the plate instead of running through the base.

Three more options leave the fill out:

- *Cradle stand* is a separate printed part, drawn in wood colour in the preview. A saddle sits under the middle of the driver body (**Driver body Ø** and **length**, `print.driver.body_diameter` / `body_length`; measure your driver). It wraps `wrap_deg` up the body with `fit` clearance. Screw feet sit either side, with 0, 2 or 4 countersunk holes. An optional arm runs forward to a pad that follows the horn's underside (`fit` below it), by default just behind the faceplate (`pad_reach`, `pad_length`). The stand puts the horn axis at the same floor height as the other bases. When the driver body is too large for that height, it raises the axis to leave 3 mm under the saddle and says so. Export adds `<name>-stand.stl`, already floor-down for the bed.
- *Box* carves the horn into a solid rectangular block (`width` × `height`, 0 = faceplate width / up to the faceplate's top edge, with `corner_radius`). Its bottom is on the floor, the mouth is flush with its front face, and the driver bolts to the flat rear. There are no faceplate holes. The block prints with slicer infill and splits into halves or quarters like any body, or it can be cast with the TPU mould. In *Free-standing* simulation, the block is the finite baffle the BEM sees.
- *Steel brackets* are two bent L-brackets sandwiched between the driver flange and the horn's rear face by the driver bolts. Their feet bend back under the driver and screw to the cabinet. Each bracket takes the bolts on its side; a bolt on the vertical centre line is left to the driver alone. Export adds `<name>-brackets.svg` (1:1, for print-and-check) and `<name>-brackets.dxf` (CUT, BEND and NOTES layers, for a laser or waterjet shop). Flat lengths use K = 0.44 with the inside `bend_radius` (default: the sheet thickness). The driver moves back by the sheet thickness, so use bolts that much longer. The preview shows the bent brackets in grey.

With a stand or brackets, *Whole* export returns a `<name>-kit.zip` (the body STL plus the extras). Halves and quarters zips include the same extras. The TPU mould zips add a one-piece cup for casting the stand in concrete (see [tpu-mould.md](tpu-mould.md#cradle-stand)).

### Dome tweeter mount

Set **Driver & throat → Driver** to *Dome tweeter* to mount an ordinary dome tweeter instead of a compression driver. This is the interface most tweeter waveguides use (SB Acoustics, Soma Sonus and similar). There is no bolt flange. Instead:

- The tweeter's round faceplate nests in a pocket in the back of the guide, which centres it. Set `print.tweeter.faceplate_diameter` and `pocket_depth` (the faceplate thickness); `clearance` is added to the pocket radius.
- Blind holes on `screw_circle` match the tweeter's own faceplate holes. 2.5 mm suits the tweeter's self-tapping screws; use about 4 mm for M3 heat-set inserts or studs (SB's own guides swap the faceplate screws for studs).
- The horn throat starts `land` above the tweeter face, so it replaces `rear_thickness`. Set the throat diameter to the tweeter's faceplate opening.
- The pocket ceiling is a bridge when the part is printed rear-down. It is not acoustic; most printers bridge it, or add supports there.

The defaults (104 mm faceplate, 3 screws on 92 mm) are typical for a 1" dome, not a standard. Measure your tweeter.

**A dome needs its own throat.** Switching a compression-driver preset to *Dome tweeter* keeps its 25.4 mm, 0° throat, and that costs about 20 points (Quick tier, all 25 compression presets):

- The default dome (30 mm with its surround) is wider than a 25.4 mm throat, so the dome passes through the tweeter face in the simulated body. Nothing flags this yet. Set the throat diameter at least to `dome_diameter`.
- A larger source in a guide shaped for a 1" exit beams earlier above about 10 kHz, which costs constant-beamwidth points even with the throat widened (−8 to −16 points at 32 mm with a flat piston).
- A 6 mm dome cap in a straight 0° bore loses another 3–11 points. Flaring the throat at the dome (`throat.angle_deg` 20–45°) wins most of it back.

The dome presets come from a BEM search over simple shapes (2026-11-29). Every winner chose a 36 mm throat flared at 25–45°:

| Preset | Full score | Coverage | For |
|---|---|---|---|
| Dome · Rounded square 230 | 93 | 98° × 105° | the default dome in its faceplate pocket; 254 mm flange |
| Dome · Superellipse 220 | 90 | 91° × 90° | the same, deeper termination |
| Dome · Round 216 | 84 | 105° × 105° | the same, 46 mm deep |
| SB26ADC · Rounded square 160 | 83 | 79° × 78° | the bare SB26ADC (faceplate removed) pegged and glued on like the Soma Sonus guides (**Tweeter seat** → *Pegs*), centred in an 8 × 13 in baffle |
| SB26ADC · Round 160 | 83 | 87° × 86° | the same, round with a 45° throat flare |
| SB26ADC 1in · Superellipse 167 | 86 | about 125° × 120° | the bare SB26ADC as above, but at the real 004 tweeter height (80 mm above the baffle centre) and tuned for the worse of Dome Ø 25.4 and 28.1 mm (wgs4) |
| SB26ADC 1in · Round 135 | 87 | 105–135° | the same search, round, 21 mm deep; about 2 points lower on a finer mesh |
| SB26ADC · Soma Sonus 5"-like | 52 | narrows 160° → 55° | profile fitted to the published Soma Sonus SB26 guide (0.3 mm RMS; phase shield not modelled), for comparison |

**Dome Ø is the radiating diameter**: dome plus moving surround. The SB26ADC's voice coil is 25.4 mm. Its datasheet Sd of 6.2 cm² is a 28.1 mm piston. The older SB26ADC presets assume 33 mm (6 mm high, 1.5 mm below the front plate), and at 25.4 mm they lose 20–25 points. A guide tuned to one dome size falls apart a few mm either side. The *SB26ADC 1in* presets come from Waveguide search 4 (`/findings`, `tools/wgsearch`). It scored every design at both 25.4 and 28.1 mm and kept the worse score. They hold about 86 at both sizes but drop to about 66 at 33 mm. Measure the bare driver (dome diameter, surround outer diameter, dome height above the front plate) before printing; that decides which Dome Ø to trust. The older SB26ADC presets' 180 mm flanges sit up to 72 mm above an 8 × 13 in baffle's centre, not at the 004 tweeter height (80 mm). Live scores for every preset are on [`/presets`](#preset-scores).

In the simulation the source becomes a spherical-cap dome (`dome_diameter` including the surround, `dome_height`), its base `dome_recess` below the tweeter face, with the rigid face out to the throat and a short bore of length `land`. The dome is driven with uniform normal velocity, because BEAT's ideal velocity source only supports that. A rigid dome moving along the axis would have v_n = n_z, so treat the top octave as approximate. The throat impedance is normalised by the dome's base area. The export report covers:

- size and bed fit
- estimated grams
- overhang area, split into the horn surface and everything else
- watertightness and genus

### Split kits and identical quadrants

`export --split 2|4|kit` cuts the body on the x = 0 and y = 0 planes, with registration keys across each seam so the parts cannot slide while the glue sets. **Printing → Seam keys** (`print.seam`) chooses them:

- *Printed pegs* (default): pegs Ø`pin_diameter` × `pin_depth` with a 0.8 mm chamfered tip on one face, sockets with `fit` clearance (default 0.25 mm) on the other. No loose hardware.
- *Tongue & groove rail*: one curved rail per half-seam along the thickest part of the section (boss into the flare), `rail_width` wide and `rail_depth` high, in a closed groove. Because it curves, it resists sliding in every direction. A seam too short for a rail (under 3 × `rail_width`) falls back to pegs, with a note in the report.
- *Dowel sockets*: blind sockets on both faces for loose pins, as before, now with the `fit` clearance.

`per_side` keys go on each side of the axis per seam (fewer where the seam is thin). Each seam gets its own positions, so the parts differ. The export report has `pins: {key, count, diameter, depth_each_side, fit}` and `rails`.

In the Studio, the **Export** dialog chooses *Whole body*, *Halves* or *Quarters* (it is remembered per browser), at the selected **Surface**. Halves and quarters download as a zip of STLs, and the toast reports the largest part, the keys and whether every part fits **Printing → Bed**. Quarters of a C4 design (below) get their keys by quarter turns automatically, so all four parts are identical (pegs on one cut face of every quarter, sockets on the other). Keep driver bolts and faceplate holes off the seams (the default 45° bolt pattern does), or the cut runs through them.

A design that is unchanged by a 90° turn about the axis (C4) has four identical quadrants: print one master, make one mold, cast it four times (for example, in concrete). A design is C4 when it has:

- a square rim (width = height)
- `term_s_hv` = 0, and equal H/V angles in manual coverage
- crease periods of a quarter turn: `signed` harmonics divisible by 4, `peaks` harmonics divisible by 2. Crease twist is allowed.
- a flute count divisible by 4
- faceplate holes and driver bolts in multiples of 4, all off the seams. Use 12 holes on rounded-rectangle plates, because 8 puts four of them on the seams.

`export --split kit --c4` places the keys on one half-seam and copies them by quarter turns. The report adds two checks: `quadrant_mismatch` (quarters 2–4 turned back onto quarter 1) and `seam_mismatch` (the two cut faces of a quarter). Both are relative and about 0.005 for a C4 body; the remainder is mesh faceting. `scripts/dev/c4_search.py` searches C4 design families, and `scripts/dev/c4_gallery.py` and `c4_shots.mjs` build a gallery and screenshots from the results.

### Validation pair: C4 · Cross Ribs and Cross Ribs Mini

**C4 · Cross Ribs** (`examples/designs/c4-cross-ribs.json`) was the first design printed and measured. Its faceplate is 267 mm across, so it prints as four quarters on a 256 mm bed. **C4 · Cross Ribs Mini** (`c4-cross-ribs-mini.json`) is the same preset scaled 0.75× around the same 1" throat, driver plate, faceplate and baffle box: a 173 mm rim, 68.5 mm deep, and a 209 × 209 × 89 mm one-piece print. Both are presets.

Measuring both in the same box tests whether the BEM tracks size. In the Full solve (327 × 387 mm box), pattern control moves from about 0.7–0.9 kHz to about 2.1–2.4 kHz, and the Mini widens to about 145° around 1.5 kHz before settling near 90–95°.

For a bench check without a baffle box, `docs/validation.md` describes a smaller free-standing part (DE250 · Round 130, one plate on an A1) and the `compare` command that overlays REW exports on a run.

### TPU concrete-casting mould

Export → **TPU mould – halves** prints the negative directly in TPU instead of pouring silicone: a core and two bolted halves that cast the whole body in concrete, mouth down. **TPU mould – quadrants** cuts the same mould on both seams into four core quarters and four bolted quadrants, about a quarter of the footprint each, that print without supports. `waveopt-studio export design --split mould|mould4` writes the same zips. [tpu-mould.md](tpu-mould.md) covers the parts, printing, the pour and the release check.

### Simple silicone mould for a C4 quadrant

`scripts/dev/simple_mould.py design.json -o out/` builds a quadrant mould from three printed files: `master-quadrant.stl`, `frame.stl` and `fin.stl` (print the fin twice). One silicone pour makes two pieces. The fins sit on the two cut planes, from the part's outer edge out to the frame wall. The core fills the bowl and moulds both cut faces, and slides off diagonally towards the axis. The jacket moulds the outside and slides off diagonally away from the axis. Both pours use a flat sheet as the floor. The silicone is poured rear-down (the frame goes on the sheet before the master, and the bowl and the gap round the faceplate are filled separately) and the epoxy front-down, through the open rear face. The master is 1 mm thicker at the rear so the cast can be sanded flat. `mould.json` reports silicone and epoxy grams, the release check (overlap when each piece slides off), ceiling area by slope, the thickest epoxy section, and the uplift in each pour (weight the frame for the epoxy pour). [mould.md](mould.md) walks through the steps with diagrams from `scripts/dev/mould_diagrams.py`.

The master uses the `print` mesh tier (0.6–2 mm edges, ~150k triangles per quadrant), the same mesh as **Export → Surface → Smoothest** (see [Printing](#printing)). Silicone copies every facet: the `preview` tier is ~0.07 mm off the true surface at p95 and 0.18 mm at p99, with 7° creases between facets. `scripts/dev/mould_kit.py` (the three-piece kit) also defaults to `print`. Pass `--tier preview` for quick iterations.

## RunPod GPU

`python -m waveopt_studio cloud start` (or **Start GPU** in the UI) does three things:

1. Creates a `waveopt-beat` network volume (40 GB, ≈ $2.8/month) in the datacenter with the best network-storage GPU stock.
2. Launches a Secure Cloud pod. It takes the first available GPU from RTX 4090, 5090, L40S, RTX 6000 Ada, A6000, A40, RTX PRO 6000 and L4, and requires CUDA ≥ 12.8 drivers.
3. Ships the stdlib-only worker (`runpod/pod_worker.py`) in an env var.

First boot installs Julia, beat-engine and the CUDA runtime on the pod's local disk, then saves a single tarball to the volume. Later boots restore that tarball in seconds; network volumes are slow for thousands of small files.

Solves go through `https://<pod>-8000.proxy.runpod.net`, bearer-token protected, using long-polling (the proxy drops idle connections after about 100 s).

A restarted studio server re-attaches to a running pod (state in `runs/cloud/state.json`); stopping the server does not stop the pod.

**Cost guards:**

- refuses to start below a $5 balance
- the local server stops the pod after 12 idle minutes
- the pod deletes itself after 15 idle minutes or 3 hours of uptime
- only `waveopt-` resources are ever modified

`cloud teardown` deletes the pod and the volume. The pod receives the API key in an env var, used only to delete itself.

## Licensing

waveopt is MIT. BEAT Engine and Boundary Lab are GPL-3.0. BEAT is installed at runtime (`scripts/setup-local.sh`, or on the pod) and driven as a separate process over its JSON worker protocol; no BEAT or Boundary Lab code is vendored or copied. Ath's Tritonia formula is reproduced from its public description. The native `horn-bem` crate is the path to dropping the Julia dependency.

## Tests

```bash
cargo test --workspace --release                     # geometry, meshing, watertightness, symmetry
python/.venv/bin/python -m pytest python/tests -q    # metrics, export, BEAT validation (slow ones need Julia)
node web/tests/smoke.mjs [--simulate]                # headless Chrome UI smoke test, screenshots
(cd web && node tests/polar_export_smoke.mjs <mesh.stl> [mouth|throat])  # Boundary Lab tier and polar export on an imported mesh
(cd web && node tests/source_smoke.mjs [--simulate])  # mark the driven surface of an imported mesh
(cd web && npm test)                                 # browser solver parity, hosted api/ and sign-in
(cd web && npm run build && node tests/hosted_smoke.mjs [--no-designs] [--full-explore])  # hosted shape, in-browser solver
```
