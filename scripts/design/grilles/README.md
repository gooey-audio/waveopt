# Reproducing the grille study

See [the research notes](../../../docs/research/diaphragm-grilles.md) for the physical assumptions, precedents and interpretation. This optional Python workflow uses the repository's native BEM and metrics. Studio JSON still describes horn-mounted plate stacks. The grille dimensions are in `study.py` and `dimensions.csv`.

Run from the WaveOpt root with Python 3.12, Rust stable and Blender 4.3.2. The study used the WaveOpt checkout at 04a69c0 plus these changes, solver 0e869334, NumPy 2.5.5, Shapely 2.2.0, Trimesh 5.2.5, NetworkX 3.7 and Matplotlib 3.11.2. Triangle is an optional external triangulator with separate licensing terms. No Triangle binaries or source are included.

```sh
cargo build --locked --release -p horn-bem -p horn-cli
python -m venv .venv
source .venv/bin/activate
python -m pip install -e 'python[dev]' triangle==20250106
dir=scripts/design/grilles
out="$PWD/runs/grilles"
python -m pytest -q "$dir/test_grilles.py" python/tests/test_lens*.py
python "$dir/study.py" "$out" --screen
python "$dir/verify.py" "$out"
python "$dir/results.py" "$out"
blender -b -t 4 -P "$dir/render.py" -- "$out"
python "$dir/report.py" "$out"
```

Use the original study grid with the supplied report template. Its annotations interpret that specific run. Omit `--screen` to rerun only controls and finalists. The solver resumes completed NPZ sweeps. Choose a fresh output folder after changing the solver or fixture. `verify.py` re-exports the five solids, reloads each STL and compares its quadrant to the BEM faces. Rendering imports the actual STLs. The archived CSVs and plots can be regenerated from the supplied NPZ files and views with just `results.py` and `report.py`.

- `Grille-study.pdf` and `sheets/` contain the comparison, five individual sheets, controls and fixture. `views/` contains front and oblique Blender views.
- `stl/` contains the five grille solids alone, in mm with the rear mounting land at z = 0. Use the gap in `dimensions.csv` to place that plane in front of the piston. Aperture is the horizontal semi-axis. Rise is the crown coefficient at the origin, which can fall inside an opening. The vertical thickness is 3 mm. The assembled height above the piston is gap plus the STL height. Use the supplied physical orientation, with y up.
- `screen/`, `full/`, `octave/`, `fine/` and `gap/` store compressed NumPy arrays. Names encode family, aperture, rib, depth, gap, rim and rise in mm. Rim zero selects the solid circular surround. The coarse search includes one duplicate across batches, counted once. The full grid has a second bare file matching slat sizing. Arrays contain frequency in Hz, angles in degrees, complex H and V pressures in Pa, radiation impedance in N s/m, source area in m², reduced triangle count, precision and nominal mesh size.
- `summary.csv` has one row per design and grid. Its matched metrics use samples within 4–8 kHz. The Studio score uses the complete input grid for that row and is omitted on sparse screens and refinement checks. `sweeps.csv` has one row per frequency, `spacing.csv` covers Manta's gap and `refinement.csv` reports fine minus dense-grid differences. Level changes are in dB at equal drive, with absolute SPL referenced to 20 µPa. No smoothing or EQ is applied.
