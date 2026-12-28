# Wide-coverage acoustic lens builds

[Overview](../../../docs/research/lens-builds/Overview.png) · [Fan](../../../docs/research/lens-builds/Fan.png) · [Cascade](../../../docs/research/lens-builds/Cascade.png) · [Plume](../../../docs/research/lens-builds/Plume.png) · [Fold](../../../docs/research/lens-builds/Fold.png) · [Bow](../../../docs/research/lens-builds/Bow.png) · [Fabrication](../../../docs/research/lens-builds/Fabrication.png) · [Validation](../../../docs/research/lens-builds/Validation.png)

![Wide-coverage horn comparison](../../../docs/research/lens-builds/Overview.png)

Fan is the first prototype for horizontal coverage near 100°. Plume is the more traditional wide-wing option. Cascade tests two successive sets of diverging vanes. Fold uses two returning tips on each leaf and Bow uses a continuous cylindrical arc. These are passive, air-loaded assemblies. The staged geometry borrows the idea of separate inlet and exit elements from the supplied references. It does not model an active fluid, electrical steering or a particular commercial lens.

## Scope and files

The common fixture is a 350 × 225 mm horn mouth with 28 mm corner radii, 250 mm depth and a 50.8 mm circular piston. It sits in a 640 × 560 × 440 mm cabinet. The assumed design band is 1–2 kHz. A different throat, mouth, flare, driver or baffle requires a new comparison. The Studio design file `horn.json` contains the unloaded horn. The research scripts add the lens parts to the acoustic domain separately. `fixture-envelope.stl` is the closed solver body including its source disk. Use it to inspect clearances only.

The [reference results](../../../docs/research/lens-builds) include the illustrated sheets and CSV tables. Run the commands below to generate the PDF, CAD files and raw pressure data. Each generated design folder contains a watertight acoustic cassette, individual part STLs, 1:1 DXF patterns, a cut list, a separate hole template for the cabinet, and three renders made by importing the parts in Blender. The drawing coordinate system is millimetres. For the assembly, X runs across the baffle, Y runs upward and Z points toward the audience. Place the mouth center at (0,0,0). All STL files retain this common origin. Disable automatic centering when importing the set. Use either the cassette or the parts. Loading both together will duplicate solid surfaces.

The assembly envelope in the report measures width, height and distance from the baffle to the frontmost point, excluding metal cleats. Cleat solids show stock before drilling. Hardware, joint details, manufacturing tolerances and the actual compression driver require mechanical design before production. Use this as a bench prototype. No lifting, structural, fatigue or overhead installation assessment is included.

## How to read the drawings

- **CUT6** outlines 6 mm material, flat or developed along the middle surface. **CUT12** outlines 12 mm supports. Allow for process kerf and stock tolerances in CAM.
- **LAYOUT** carries part labels and contact traces. Leave those regions solid. **MITRE** marks the two fold seams per leaf. **POST_REF** circles are registration marks, not round holes.
- **DRILL** gives nominal Ø5.5 mm through-holes for M5 clearance. **GUIDE** in the baffle DXF shows the outer rectangle and mouth bounding box solely for alignment. Do not machine the cabinet or horn from these two rectangles.
- Coordinates describe the nominal acoustic geometry. Check a scrap joint with the actual stock, cutter and adhesive before scaling up. Cross-check a 500 mm blade span or the 210 mm bracket center spacing on the first sheet.

## Fan and Cascade

Use a pair of 12 mm laminated birch combs with rigid 6 mm fins. Keep the ends open between fingers. The front gap behind the combs is 4 mm. Lay out both inside faces from the same DXF, keep X aligned and turn the marked faces inward. Bond blade ends on the contact traces with a jig holding the combs parallel. Slots, if added, require compensating the blade length to preserve clear span. Use glued reinforcement or positive retention appropriate to the materials and load.

| Feature | Fan | Cascade |
|---|---|---|
| Clear Y span | 280 mm | 275 mm |
| Rear edge centers at Z = 13 mm | X = ±27.5, ±82.5, ±137.5 | X = ±27, ±81, ±135 |
| Blade geometry | 160 mm long at ±11°, ±33°, ±55° from Z | 68.4 mm inlet at ±10.44°, ±31.32°, ±52.2° then 83.6 mm exit at ±11.6°, ±34.8°, ±58° |
| Cabinet holes | X = ±105, Y = ±169 | X = ±105, Y = ±166.5 |

Cascade places the exit root 8 mm past the inlet tip along the inlet direction. Keep this break open. For both designs, start with four equal angles, 26 × 26 × 3 mm, each 16 mm wide. Mount on the outer faces of both combs, two per side. Center each clearance hole across the 16 mm width, 17 mm from the outside heel on both legs. Match the frame holes at Z = 17. The cleat foot lies on the baffle and faces away from the aperture.

## Plume, Fold and Bow

Use four square 8 × 8 mm aluminum bars at X = ±227 and Z = 34, 86 mm. Each passes through the complete stack parallel to Y. All six rear edge centerlines sit at Z = 13 and Y = −115, −69, −23, +23, +69 and +115 mm in blade-number order. Use rigid 6 mm sheet for Plume and a suitable formed or laminated stock for the other two. The STL ports show nominal zero-clearance joints. Machine with a Y-axis jig and size the mortises to the measured stock and bonding system. Do not plunge square to a sloped blade. Clamp in a pitch jig while bonding. Use positive end retention.

1. **Plume** has three pairs of graded front contours. Cut each directly from sheet. The rear edge rises toward the audience at 39° from +Z. Keep the paired ordering shown in the part files.
2. **Fold** uses a 39° up-slope then a 39° down-slope. The seam lies at 75 mm developed distance, Z ≈ 71.29 mm. Only the outer wings extend past the seam. Use the marked outlines as neutral-axis layouts, allow material for the bevels, and cut mating faces in the constant-Z plane. Jig and bond both returns. The two edges at either end of the path are also trimmed in constant-Z planes. The nominal geometry has sharp mitres. A press-brake process needs its own bend deduction.
3. **Bow** is a curved laminate with 240.19 mm neutral radius. Form a blank on a cylindrical mold (nominal inside radius 237.19 mm before springback correction). The inlet tangent is 48° and the longest tips reach 8.64° from Z. Transfer the developed outline along the arc and trim after curing. The acoustic mesh approximates the arc with chords.

Use four 24 mm wide unequal-angle brackets with 100 × 30 mm outside legs and 4 mm wall. Bracket stocks in the STLs are idealized without bend fillets. On each long leg put two Ø4.5 clearance holes on the centerline, 34 and 86 mm from the baffle plane. Drill and tap both ends of each post axially M4. Put one Ø5.5 baffle clearance hole on each short leg centerline 18 mm from the heel. Mount the legs outside the post ends. The lower post ends sit at Y = −150. Fold ends at +190 and uses 340 mm posts. Plume and Bow end at +215 and use 365 mm posts. Baffle holes are at X = ±227 and Y = −168, +208 for Fold or −168, +233 for Plume and Bow. Check inserts and screw lengths against the actual enclosure.

## Acoustic evidence

The native WaveOpt horn-bem solver used rigid closed boundaries, sound speed 343 m/s, density 1.21 kg/m³, f32 constant panels and unit throat velocity. The two vertical families use quarter symmetry. The horizontal stacks use left-right symmetry only. The code joins frame and blade faces on matching edges, removes covered end caps and retains blade and bar triangulation through the solid union. The lens boundary includes combs or posts. The four separate mounting angles, fasteners and adhesive are omitted. Plate vibration, viscothermal losses, driver response and room acoustics are absent.

The main sweep uses 600–2,000 Hz in 100 Hz steps, ±180° horizontal and vertical arcs at 6 m every 5°. The standard WaveOpt heuristic uses a 2 kHz ceiling. This small grid and band differ from the built-in Lens full tier. The separate target error is the RMS deviation of horizontal −6 dB width from 100° at 11 equally weighted samples from 1 through 2 kHz. The absolute gain at ±50° averages the change in dB from the same horn at the same angles and drive. Some lenses narrow the low end or reduce center level. A width improvement is not an efficiency claim.

`summary.csv` gives scores, matched changes and target errors. `results.csv` contains beam widths, signed vertical edges, SPL and complex radiation impedance components. `mesh-check.csv` gives finer minus main differences. `sweep/` and `check/` contain complex pressure arrays and metadata as NumPy NPZ files. Nominal element sizes at throat, mouth, front baffle, rear and lens were 12/24/50/86/32 mm and 10/20/40/66/25 mm respectively. These are sizing inputs, not upper edge bounds. The cabinet is coarser than the active surfaces. The refinement check covers three frequencies only and is not a bound on absolute error.

The comparative runs exposed an important structural effect. A 55° six-vane Fan with full rectangular end plates gave about 129° H at 1.3 kHz and pronounced vertical irregularity on the coarse grid. Open combs with the same vane angles gave about 104° H there. On the horizontal stacks, broad cheeks also produced large changes. The final four-post assemblies leave the wing tips exposed. Evaluate a new support as part of the lens before assuming it is acoustically transparent.

## Reproduction in WaveOpt

Run the Python drivers from the WaveOpt repository root. Use Python 3.12, the locked native Rust dependencies and Blender 4.3. The optional research mesher uses Triangle with its own licensing terms. No third-party source is included.

```sh
cargo build --locked --release -p horn-bem -p horn-cli
python -m venv .venv
source .venv/bin/activate
python -m pip install -e 'python[dev]' triangle==20250106 ezdxf==1.4.5 'shapely>=2.1'
d=scripts/design/arrays
out="$PWD/runs/wide"
python -m pytest -q "$d/test_arrays.py" python/tests/test_lens*.py
python "$d/deliver.py" "$out"
python "$d/tables.py" "$out"
blender -b -t 3 -P "$d/render.py" -- "$out" Fan Cascade Plume Fold Bow
python "$d/catalog.py" "$out"
```

Use an empty output directory for a new geometry revision. The renderer skips existing views. The report narrative describes these five solved configurations. Update it after tuning. The optional `explore.py` runs additional trial families, including solid cheeks and unframed blades, with the current mesher. The through-post comparison uses the final configurations in `deliver.py`.
