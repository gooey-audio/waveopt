# CAD view (experimental): Replicad solids through gooey-3d

The **CAD** view builds the selected waveguide as a B-rep solid (Replicad on OpenCascade) with
the [gooey-3d](https://github.com/gooey-audio/3d) CAD engine, and shows its tessellation in the
studio's 3D view. The same revision downloads as STEP and STL, and as an editable part script
that you can change by hand (in Gooey Studio or any editor) and open again.

This is a proof of concept next to the existing pipeline, not a replacement for it. Print,
moulds, split kits, BEM and enclosures still use the Rust meshes. The CAD view is opt-in. It is
on in the local studio when `gooey-3d` is installed, and off on hosted deployments unless
`WAVEOPT_CAD=1` is set.

## Try it locally

1. Install the gooey-3d CLI with its CAD worker. The engine is pinned to
   `gooey-cad 0.3.0 (worker protocol 1)`, built from gooey-audio/3d `a0f4495`. Either:
   - download a release archive (it ships `gooey-cad-worker` next to `gooey-3d`), or
   - build from a checkout of that revision: `cd engine && scripts/install`. This needs cmake,
     a C++ compiler and [bun](https://bun.sh), and installs to `~/.local/bin`.

   Check the install with `gooey-3d --version`; it must list a `gooey-cad` line.
2. Start the studio (`scripts/studio.sh`). `/api/health` lists the features `cad` and
   `cad-custom`. If the engine is missing, health explains why in `notes.cad` instead.
3. Open a round waveguide, for example `examples/designs/de250-validation-round130.json`, and pick
   **CAD** in the view switcher. The first build takes about 3 s; later edits rebuild in about
   2 s on a warm worker.

Settings for the local studio:

| Variable | Effect |
|---|---|
| `WAVEOPT_CAD=0` | Turns the CAD view off (this is the rollback switch). The button stays visible, but no builds run. |
| `WAVEOPT_GOOEY_3D=/path/to/gooey-3d` | Selects the engine binary. The default is `gooey-3d` on `PATH`. |

### Hosted (Vercel → Modal)

`POST /api/cad/build` on Vercel forwards builds to the gooey-3d Modal build API (`POST /build`).
It runs only when all three of these are set on the deployment:

| Variable | |
|---|---|
| `WAVEOPT_CAD=1` | Turns the experiment on. Leave it unset in production. |
| `MODAL_API_URL` | Base URL of the gooey-3d Modal app. |
| `STUDIO_MODAL_TOKEN` | Bearer token for that app. It stays on the server and is never sent to the browser. |

When accounts are configured, a build also requires a signed-in user.

**Hosted builds run WaveOpt's own templates only** (`cad/templates/*.js`, bundled with the
function), with numeric or boolean parameter overrides. The Modal worker evaluates scripts as
JavaScript modules without a sandbox of its own, and a bearer token is not isolation. So the
hosted route refuses a `source` field with 403. The studio says that a custom script needs the
local studio, and does not send it. **Hosted rendering of custom scripts has not been tested and
is not claimed.** The hosted path itself is covered by mocked tests only (`web/tests/hosted_api.test.ts`).
It has not been run against a live Modal deployment, because no credentials were available.

## What it does

- **Build on edit.** Sliders, number fields and profile edits update the script's
  `defaultParams` literals and queue a build. Builds are debounced at 450 ms while you drag, only
  one runs at a time, and a response for a superseded revision is dropped. When a build fails,
  the view keeps the last solid, marked *stale*, and shows the error with its script line.
- **Download script.** You get `waveopt-round.js`, a normal gooey-3d part script
  (`units`, `defaultParams`, `paramRanges`, `expect`, `main`) with named operations
  (`hornProfile`, `outerBody`, `flange`, `driverMount`, `acousticWall`, `driverHoles`,
  `frontHoles`). The script ends with `export const waveopt = {format: "waveopt-cad/v1",
  template, version, design}`, a snapshot of the full WaveOpt design.
  `gooey-3d cad build waveopt-round.js --out out/` builds it outside the studio.
- **Open script.** The studio reads the parameters back from the literals and the design back
  from the snapshot. Edits change only the literal ranges they touch: comments, formatting and
  hand-written features are kept byte for byte. A value that the script computes (not a
  literal) is listed as *source-controlled* and is not overwritten. A syntax error reports its
  line and column and keeps your text.
- **Provenance.** If the script's token stream (with parameter literals and the snapshot left
  out) matches the bundled template, the script counts as *Generated*. Anything else is *Custom
  CAD*. A banner in the other views warns that their mesh does not include the custom edits, and
  the export dialog says the same.
- **Undo and redo** cover the design and the script together.
- **Preset change, load or kind switch** set a custom script aside rather than attaching it to
  the new design. The panel's *Recover* button restores it (the script is kept in
  `localStorage` under `waveopt.cad.recover`).
- **STEP and STL** come from the same revision. A STEP download rebuilds that revision with
  STEP output when the cached build has none.

### Support matrix

The CAD view supports exactly what the round template models. Anything else is listed by field
in the panel; it is never replaced with an approximation such as a circle.

| Design area | CAD view |
|---|---|
| OS-SE profile: depth, throat diameter and angle, coverage (manual or auto), guide fraction, k, termination n/q/s | ✅ |
| Morph (fixed part, rate) | ✅ |
| Round mouth (oval with width = height, no y offset) | ✅ |
| Print body: wall, maximum overhang, chamfered or flat ledge, rear plate thickness | ✅ |
| Faceplate: flat style, margin, thickness, front holes with countersink | ✅ |
| Compression driver: bolt count, circle, angle, hole diameter and depth (insert holes) | ✅ |
| Oval (width ≠ height), rectangular and superellipse mouths, off-axis mouth | ❌ `rim.shape`, `rim.height`, `rim.offset_y` |
| Unequal H/V coverage, vertical skew, horizontal taper, H/V termination | ❌ `profile.*` |
| Creases, flutes, organic shaping | ❌ `creases`, `flutes`, `organic.enabled` |
| Rolled faceplate lip | ❌ `faceplate.style` |
| Bases (flat, plinth, legs, stand, box, brackets) | ❌ `print.base.kind` |
| Dome tweeter mount; printed-thread, through-bolt and nut-pocket driver holes | ❌ `print.driver.*` |
| Reference horns, imported meshes, enclosures | ❌ (fixed meshes or a different kind) |
| Split kits, moulds, BEM | Rust meshes, unchanged |

Field mapping (`web/src/cad/mapping.ts`):

| Template parameter | Design field |
|---|---|
| `depth`, `throatDiameter`, `throatAngle` | `depth`, `throat.diameter`, `throat.angle_deg` |
| `mouthDiameter` | `rim.width` = `rim.height` |
| `coverageDeg`, `coverageAuto` | `profile.coverage_h_deg` = `coverage_v_deg`, `profile.coverage_mode == "auto"` |
| `guideFraction`, `osK`, `termN`, `termQ`, `termS` | `profile.guide_fraction`, `os_k`, `term_n`, `term_q`, `term_s` |
| `morphFixed`, `morphRate` | `morph.fixed_part`, `morph.rate` |
| `wall`, `maxOverhangDeg`, `ledgeChamfer` | `print.wall`, `print.max_overhang_deg`, `print.ledge != "flat"` |
| `faceMargin`, `faceThickness`, `frontHole*`, `frontCountersink` | `faceplate.margin`, `thickness`, `hole_count`, `hole_diameter`, `hole_inset`, `countersink` |
| `rearThickness`, `bolt*` | `print.rear_thickness`, `print.driver.bolt_count`, `bolt_circle`, `angle_deg`, `hole_diameter`, `hole_depth` |

## Geometry and fidelity

The frame is millimetres, with the throat at z = 0, the mouth at z = depth, and the driver plate
behind the throat. The acoustic wall is a revolved B-spline profile fitted (tolerance 0.002 mm)
to the same OS-SE + morph formula as `crates/horn-geometry` (ported in `hornProfile`). The outer
body is the wall offset by `wall` with the same overhang-limited growth, ledge chamfer and
plate-radius cap as the Rust print body. Bores, the boss cone and the flange are exact cylinders,
cones and planes.

Measured with `scripts/cad/fidelity.mjs`, which compares tessellation vertices with
`HornSurface::radius` (`crates/horn-geometry/examples/wall_samples.rs`) and the body with
`horn-cli wg print`, for the DE250 round fixture:

| | depth 46 (default) | depth 50 | Target |
|---|---|---|---|
| Throat radius error, max | 0.0008 mm | 0.0009 mm | 0.05 mm |
| Wall radius error, max | 0.0071 mm | 0.0043 mm | 0.10 mm |
| Wall sections (5 depths) | ≤ 0.010 mm | ≤ 0.010 mm | 0.10 mm |
| Bolt hole centres | ≤ 0.00004 mm | same | |
| Overall size vs Rust print body | 160 × 160 × 54 mm, equal | 160 × 160 × 58 mm, equal | |
| Volume vs Rust print body | +0.13 % | −0.11 % | |

Default part: 16 B-rep faces (6 planes, 7 cylinders, 2 cones, 1 surface of revolution), about
37 k triangles, a STEP of about 40 KB, and a validated single solid (`expect: pieces 1, genus 1`).

**Independent STEP check.** `scripts/cad/step_check.py` reopens the STEP in gmsh (its own
OpenCascade STEP reader) and probes it:

- At depth 50 it reads 1 solid and 16 faces, with a bounding box of ±80 × ±80 × [−8, 50] mm and
  a volume of 750,488 mm³.
- Every probe is correct: the throat bore, the four driver holes (empty below their floors,
  solid above), the mouth, the flange edge, and the space outside the flange.
- Wall radius sections along +X agree with Rust within 0.0023 mm (for example, 58.8339 against
  58.8361 mm at z = 47.5).

Parameter sweep (all built and validated): depth 50, coverage 60°, auto coverage, flat ledge,
throat 35 mm at 10°, overhang 60°, 6 front holes, no bolts, margin 0, a 15/60 mm part, 120/250,
200/400, and 80/180 mm with an 8 mm wall. At depth 300 with a 600 mm mouth, the build fails with
`expect: pieces 2`; the Rust print check flags the same design ("wall narrows").

### C4 loft trial (not supported)

`scripts/cad/c4_loft_trial.mjs` samples the `c4-square-twister` wall on closed sections (θ = 0
first, so the seams line up), writes a script that lofts `drawPointsInterpolation` sketches
through them, and measures the result against Rust. Result on this 4 GB VM:

| Sections × azimuths | Outcome |
|---|---|
| 2 × 96 | builds |
| 3 × 24, under a 1.4 GB memory cap | no result after 90 s; the worker reached the cap |
| 3 × 48 and 3 × 96 | the worker used up the VM's memory and was killed by the OOM killer |
| 12 × 96, 24 × 96 | WASM trap (`Out of bounds memory access`) after about 4 s |
| 36 × 256 (the planned resolution) | killed by the OOM killer |

The smooth loft (`ThruSections`, not ruled) fails first, once it spans three or more of these
twisted, square-ish sections. The section sketches themselves build. The superellipse rim,
creases, twist, flutes and seam continuity were never reached, so no fidelity numbers exist for
C4. C4 and every other non-axisymmetric design stay unsupported in the CAD view. Possible next
steps:

- a B-spline surface from a point grid (`GeomAPI_PointsToBSplineSurface`), which Replicad 1.2.1
  does not expose;
- per-quadrant lofts with fewer sections;
- a ruled loft over many sections, which is likely to miss the 0.10 mm target.

## Tests

- `web/tests/cad.test.ts` covers literal edits, byte-for-byte no-op writes, comment and feature
  preservation, source-controlled values, syntax error locations, provenance, the snapshot round
  trip, unsupported-field reports, and coupled mappings.
- `web/tests/hosted_api.test.ts` ("hosted CAD builds") covers:
  - flag or Modal settings missing → 503 and a health note;
  - `source` → 403;
  - bad template or parameters → 400 without calling Modal;
  - sign-in required when accounts are configured;
  - a Modal 200 `{ok:false}` passed through as a failure;
  - Modal HTTP errors and mesh-less successes reported as failures.
- `web/tests/cad_smoke.mjs` drives a live local studio in headless Chromium:
  - Print vs CAD view, a depth edit and rebuild;
  - script download with snapshot;
  - a hand-added notch, kept through a later depth edit;
  - undo and redo;
  - STEP and STL;
  - a failing build that keeps the stale solid, and a syntax error location;
  - the oval mouth reported by field;
  - a preset change that sets the custom script aside.

  Run it with `node tests/cad_smoke.mjs http://127.0.0.1:8765/studio`.
- `scripts/cad/fidelity.mjs` and `scripts/cad/step_check.py` give the numbers above. Run them
  after any template change.

## Known gaps

- Only the round family is converted. Oval, rectangular and superellipse mouths, creases,
  flutes, organic shaping, the rolled lip, bases, the dome tweeter mount and threaded or through
  driver holes are pending. They are reported by field, as listed in the support matrix.
- Hosted: custom scripts are refused by design, and the template path has not been run against
  live Modal.
- The CAD solid does not feed Print exports, split kits, moulds or BEM. Those keep using the Rust
  meshes, and a custom script's hand edits do not reach them (the studio warns about this).
