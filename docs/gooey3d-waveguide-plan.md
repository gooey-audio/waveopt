# WaveOpt Replicad proof of concept

## Assignment for the execution agent

Deliver one draft PR that adds an opt-in **CAD** view to WaveOpt Studio. Build the selected waveguide as a Replicad/OpenCascade solid with the Gooey3D pipeline. Display the tessellation of that solid in WaveOpt's existing interactive viewer. Let the reviewer change a shaping parameter, download the resulting editable part script, reopen it after an external edit, and export the same revision as STEP. The reviewer should be able to try actual CAD builds on the PR preview. Leave production promotion and merge to the reviewer.

The experiment answers two questions. Can a useful WaveOpt design become a well-shaped, editable CAD part? Can WaveOpt and Gooey Studio take turns editing that part without losing each other's work? A STEP download alone answers neither. A screenshot or an existing Rust mesh displayed in the CAD tab also falls short.

## Starting points

Paths in this column are relative to the WaveOpt repository.

| Read first | What to reuse |
|---|---|
| `crates/horn-geometry/src/waveguide/{design,surface,shapes,organic,lip}.rs` | Normalized parameters, frame, OS-SE wall, azimuth-dependent morphing, outlines and lip semantics. Use `HornSurface::point` as the reference when measuring the new surface. |
| `crates/horn-mesh/src/waveguide_mesh.rs` | Outer-body envelope, rear plate, mounting-hole specifications and print dimensions. The closed acoustic body has its own source disk, boundary tags and symmetry rules. |
| `web/src/{main,params,profile,viewer,results}.ts`, `web/studio.html` | Existing controls and profile editor, design commit/restore, view switching, Three.js camera and display, simulation and checks. Today the waveguide render branch treats every non-print view as BEM. Make dispatch explicit. |
| `python/waveopt_studio/{server,geometry,export}.py`, `api/{health,export/stl}.ts` | Local and hosted capabilities, existing manufacturing exports and report contracts. The current exporters handle hole cutting, splits, moulds and accessories. |
| `web/src/server.ts`, `api/_lib/designs.ts`, `python/waveopt_studio/designs.py` | Feature probing and the shared JSON design library. Older local servers can report implicit support for existing features. Require explicit CAD capability. |

The Gooey3D checkout is at `/Users/pretzel/code/gooey/gooey/3d`. Read `engine/skill/gooey-3d-cad/SKILL.md`, `engine/cad-worker/src/script.ts`, `studio/README.md`, `studio/hosted/CONTRACT.md` and `engine/modal/gooey_api.py`. Local Studio already builds part scripts and displays their tessellations. The hosted service accepts one source string and can return STL, optional STEP, validation data and structured errors. Use these existing contracts. Record the engine version used on both paths. The absolute checkout path is for discovery only; a fresh checkout and PR deployment must build without it.

## 1. Establish the baseline and coverage

Start from `examples/designs/de250-validation-round130.json`, normalized through the same defaults as opening it in Studio. Record throat, depth, rim, faceplate, rear boss, bolt locations, cut depths, bounds and reference sections. This fixture has a 25.4 mm throat, 46 mm depth, 130 mm round mouth and four driver holes on a 140 mm circle. The faceplate has zero front holes. Distinguish front and driver holes in tests. Capture the current Print and Sim mesh views and exercise JSON save/load, share links, undo and an existing STL export before editing.

Define support by normalized geometry and parameter ranges, independent of display name. Deliver the full round fixture with editable depth, throat diameter, linked round mouth diameter, symmetric coverage and wall thickness. Determine additional supported controls from the actual implementation and publish the list in the PR. Keep the existing UI available when an edit crosses that boundary. For example, unlinking mouth width and height must either generate the correct oval or explain which CAD feature is pending. Never quietly substitute a circle.

Use `examples/designs/c4-square-twister.json` as a second, non-axisymmetric fixture. Attempt a smooth loft and measure its sections. Include it as selectable CAD support only if active shape and hardware features pass the same checks. Otherwise attach the attempted build or diagnostic, record the first failing feature, and leave the fixture fully usable in its current WaveOpt views. This keeps the round-trip milestone reviewable even if twist needs more work.

## 2. Build a standalone parametric part first

1. Write a versioned WaveOpt template in this repo using the Gooey3D part contract. Export explicit mm units, literal default parameters, meaningful ranges, topology expectations and `main(replicad, params)`. Organize the geometry into named operations for the acoustic wall, outer body, flange and driver mount. A downloaded file must build with the pinned Gooey3D CLI and open in Gooey Studio without a WaveOpt server.
2. Implement the controlled round profile from the Rust equations, including end correction and rim morph. Fit a smooth meridian and revolve it. Independently construct the outer envelope, faceplate, bore, rear mounting land and actual hole cutters. Preserve the WaveOpt frame with throat at z=0, mouth at z=depth and +Y vertical. Compare the finished part to the current post-cut print body. Do not revolve a noncircular outer feature just because the bore is round.
3. For the C4 trial, sample corresponding axial sections at consistent azimuths, with finer sampling near rapid changes. Fit closed wires, align seams and feature landmarks, and loft them. Probe between input stations and around the seam for smoothing or unintended rotation. The exported part should contain meaningful CAD faces. Converting every print triangle into a STEP face defeats the editing experiment.
4. Before wiring the UI, run `gooey-3d cad params`, `cad check` and `cad build` on the same file at default and edited values. Reopen the resulting STEP in an independent reader, section it and verify the bore and mounting cuts. Record actual measurements in the PR.

## 3. Define document ownership and round-trip behavior

Use one experimental CAD document with exact source text, template version and the originating normalized WaveOpt design snapshot. Embed the snapshot as inert versioned data in the downloaded JS so a reviewer can reopen one file. On import, use the current supported parameter literals to reconstruct editable WaveOpt values. Retain unrepresented design fields from the snapshot. Saving a .js file is sufficient persistence for the POC. Keep the existing named JSON library and legacy URL format compatible.

- Map WaveOpt fields explicitly to part parameters, including coupled fields such as horizontal and vertical coverage for the round family. Start with one supported mapping used by slider commits, numeric fields, profile edits, file import and undo.
- Parse exported literals with a JS syntax parser. Change just the source ranges for edited literals. A no-op import/export should preserve source bytes. Retain comments, manual booleans, extra features and formatting across an edit. If a value is computed in source, show it as source-controlled. A syntax error should point to its location and preserve the input for correction.
- Commit the source and design snapshot together in the experimental history. An undo/redo restores both. Preserve drafts across view switches. On preset/load/kind changes, follow the existing document lifecycle and make an unsaved custom script recoverable. Never silently attach its geometry to the next preset.
- Recognize generated source by comparing its executable structure with the pinned template after accounting for allowed parameter changes. A version string alone cannot certify geometry. Treat a modified builder as custom CAD. Keep literal controls, source download and CAD export where supported. Clearly identify analyses, legacy STL and JSON/share actions as operating on the original or mapped WaveOpt parameters. Offer an explicit return to that parametric design. A custom flange cut must never appear to be included in a solver result or legacy kit built without it.

## 4. Connect the kernel to the interactive viewer

Implement a small build adapter shared at the request/response level across both environments. Include the source revision, preview versus STEP intent, resulting tessellation, report and structured errors. Associate the result with the exact requested source, effective parameters and engine version.

| Environment | Implementation |
|---|---|
| Local Studio | Add an explicit CAD capability and build route to the Python server. Use the installed/pinned Gooey3D CLI or warm worker, a per-build temporary directory and bounded execution. Start with the simplest working adapter. Keep output paths private to the build and clean up after failures. |
| PR preview | Add a WaveOpt server-side adapter for the Gooey3D Modal build contract. Keep credentials on the server. Request a mesh for interactive builds and STEP on demand. Check response-body errors even when HTTP status is 200. Verify actual artifact sizes through Vercel, using a streamed response or scoped artifact download if necessary. |
| Execution of edited scripts | Confirm the worker isolation contract before accepting reviewer-supplied programs. The Gooey worker evaluates JavaScript modules. A bearer token on the proxy is insufficient isolation. If hosted execution of custom source cannot be isolated for this PR, run only server-owned templates with validated parameters there. Preserve custom source import/edit/download and demonstrate its real rebuild locally. Disclose this specific gap; never report that hosted custom rendering passed. |

Add the CAD view alongside Print and Sim mesh. Decode the returned STL/tessellation and use the existing viewer with the same axes, orbit, framing and dimensions. Use a neutral CAD material where semantic face tags are unavailable. Clear BEM overlays and avoid drawing legacy hole markers over actual CAD cuts. Keep the camera stable across rebuilds. In the CAD view, show build status and the model revision. During a drag, keep controls and the existing parameter profile responsive. Debounce builds, issue a final build on commit, and discard superseded responses, including results arriving after a view or document switch. Preserve the last successful solid with a visible stale indicator on failure. Make STEP/STL downloads available only for a successful matching revision or by rebuilding that revision on demand.

## 5. Preserve existing workflows and isolate the PR

| Workflow | Required behavior |
|---|---|
| Existing designs, presets, references and enclosure mode | Load with their existing behavior and initial view. CAD is explicitly selected for supported waveguides. An unavailable worker, unsupported design or static deployment must still allow the original application to boot. |
| Sliders, profile dragging, units, checks, history | Keep the current editing path and mm/degree semantics. Test mixed edits across Print, CAD and Sim mesh. A CAD response must never overwrite newer design data. |
| Sim mesh, BEM, search and results | Continue using the established Rust design, source/rigid tags, mounting closure and symmetry. Preserve existing solver paths for ordinary designs. Keep the visible distinction between baseline acoustic geometry and custom CAD across tab switches and exports. |
| Existing manufacturing exports | Retain whole, split, mould, stand and bracket outputs, tier choices and print reports. Add separate CAD STEP and CAD STL downloads of the modeled solid. Report unsupported CAD features by field; never silently omit them from a claimed supported part. |
| Save/load, copy link and imported source | Existing JSON designs and links still round-trip. Use explicit Open/Download CAD script actions. A legacy share link represents the WaveOpt parameters. The .js file carries hand edits. |

Enable the capability for local development and the PR preview with a server-side flag. Keep the production default off. Verify the preview with the feature both enabled and unavailable. Use disposable test names and preview-scoped storage for tests that write designs. The experimental script workflow must work without a production library migration. Keep WaveOpt-specific builders in WaveOpt. Document any required engine change and pin it reproducibly before relying on it in the PR.

## 6. Review gates and handoff

| Gate | Evidence required in the draft PR |
|---|---|
| Real CAD render | PR preview link directly to Studio, supported fixture, and exact steps to enable CAD. Show Print and CAD for the same revision and a second CAD screenshot after a depth change. Include build time and engine version. Verify that a deliberately failing CAD build shows the error and stale state. |
| Shape fidelity | Compare Rust wall samples to intersections with the actual built CAD surface or a separately fine-tessellated solid. Include throat, mouth, intermediate sections and off-grid samples. Proposed POC limits are 0.05 mm radial error at the throat and 0.10 mm along the wall. Report tessellation tolerance and worst location. Check outer dimensions, bolt-circle centers, cut depths, minimum wall, solid count and validation separately. Report any miss explicitly. |
| Parametric round trip | Change fixture depth from 46 to 50 mm. Download JS, open it in Gooey Studio, add a small asymmetric flange feature, reopen the script in WaveOpt, then edit depth again. Verify the manual feature survives in source, the rebuilt view and reimported STEP. A reviewer should be able to select the new face. Verify undo, redo and a repeat build from the saved file. |
| Regression | Run relevant Rust geometry/mesh tests, web tests and build, root API typecheck, and targeted local/hosted integration tests. Cover no-op script round trip, unsupported dimensions, edited-source provenance, stale responses, rapid preset changes and build failure. Smoke-test an old JSON design/link, the original print export, a split/mould kit, a BEM solve and enclosure mode. Give commands and results. |
| C4 feasibility and performance | Record build outcome, section error, warm/cold timings, face count and STEP size for the round part and the attempted C4 part where available. Explain the observed bottleneck or first unsupported feature. |
| Rollback and review | Include preview setup, a standalone example script, corresponding STEP or reproducible download, the feature support matrix, known gaps and the flag that disables the experiment. Verify the PR-preview build from a clean checkout. Leave the PR open for user testing. |

The POC is ready for review when the user can compare the two renderers on the same round design in the PR, change its shape, inspect the resulting STEP, and exercise the script round trip with any hosted limitation clearly identified. Full library conversion, arbitrary-script acoustic remeshing, C4 production coverage and native STEP versions of every accessory can be decided from those results.
