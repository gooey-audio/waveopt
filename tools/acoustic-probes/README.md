# acoustic-probes: objectives other than beamwidth

The waveguide searches score directivity. The solver returns more than that: complex pressure anywhere, the
force on every tag, radiated power, and several sources from one factorisation. Each probe here asks whether
one of those is worth a real search: it solves a small sample, runs a short local search, and keeps every
solved design. A study then turns the rows into a design, a report and a record of what was found.

The crate is standalone: it is not a member of the root workspace, so it never changes `crates/` or the root
`Cargo.lock`, which key the wgsearch solve cache.

## Layout

```
tools/acoustic-probes/
  src/            the solver front ends (Rust): one subcommand per probe
  probes/         the Python library every study shares
  data/           drivers.lock.json, a generated snapshot of the speakers driver library
  studies/        one folder per study: its scripts, its texts, its FINDINGS.md
  tests/          tests of the library and of the layout rules
```

## Driver data

The driver library of the speakers repository (`drivers/<slug>/driver.json` there) is the ground truth for
every driver value. This tool keeps no driver data of its own, only a generated snapshot.

- **To add or correct a driver,** open a pull request in the speakers repository, with a primary source for
  every value. Then run `python3 -m probes.drivers sync` here and commit the snapshot.
- **Never edit `data/drivers.lock.json` by hand,** and never put a driver's values in a study script.
- **A driver joins the probes' default set** when its library entry lists a waveopt study in `studies`.
  `python3 -m probes.drivers list` shows every entry and whether the network can model it.
- **The library holds published values only.** A model fitted to a driver, such as the compression driver in
  `probes/cdterm.py`, stays here with its provenance stated.

The library is found at `$GOOEY_DRIVERS`, else at `~/speakers/drivers`.

Results are not in this tree. Every solve and every report goes to the git-ignored `runs/probes/`.

## Build and test

```bash
cd tools/acoustic-probes
CARGO_TARGET_DIR=../../target cargo build --release      # reuses the workspace's compiled dependencies
CARGO_TARGET_DIR=../../target cargo test --release       # 16 tests of the front ends
python3 -m unittest discover -s tests                    # the library and the layout (pytest is not needed)
```

## The solver front ends

Run from the repository root as `target/release/acoustic-probes <subcommand>`.

| Subcommand | What it solves | Rows |
|---|---|---|
| `wg` | Time coherence and crossover-band level of a dome waveguide | `runs/probes/wg/` |
| `rings` | Annular trenches in a round baffle | `runs/probes/rings<n>/` |
| `entry` | Patches of a horn's wall driven as midrange ports | `runs/probes/entry/` |
| `hd` | First-order driver and air harmonics of a waveguide family | `runs/probes/hd-<family>/` |
| `mid` | A horn as a two-port (throat, midrange ports), with idealised patches or real ducts and chambers | `runs/probes/mid/` |
| `mid-horn`, `mid-mesh` | A horn's wall profiles; one job's mesh | |
| `wg-check`, `hd-check`, `rings-check`, `entry-check` | Named rows again on a finer mesh | |

`mid` appends every solve to `runs/probes/mid/cpu-ledger.jsonl` and stops a batch before it would pass
`--budget-s` (core-seconds: solve seconds × threads).

## The library

`probes/` is a package. A study script puts `tools/acoustic-probes` on its import path and imports from it.
Modules with a command line run from `tools/acoustic-probes` as `python3 -m probes.<module>`.

| Module | What it holds |
|---|---|
| `paths` | Where the tool, its data and the runs live |
| `midnet` | A Thiele–Small driver, rear box, front chamber, port duct and throat termination closed round a two-port row; crossover synthesis; level limits |
| `midsystem` | The mid-entry system: closed-tube throat terminations, scoring on axis and at every angle, the packaging check, the design search |
| `midruns` | The mid-entry runs: row files, the first pass's solved designs, joining two frequency grids |
| `portcost` | What ports in the wall cost the compression driver, ported against unported |
| `cdterm` | A lumped compression driver as the throat's termination: `nominal()`, `ensemble()`, `full_eval` with any termination |
| `portnl` | Amplitude-dependent loss of a sharp-edged port: compression and third harmonic at level |
| `mockup` | 3D assembly from the studio's printable horn solid: OBJ, a self-contained WebGL viewer, a clearance check |
| `charts` | Chart and table primitives of the reports |
| `reportkit` | A report as sections of blocks: splits it into pages that fit the chat, fills the numbers its texts quote, checks texts, page sizes and chart labels |
| `new_study` | The scaffold for a new study |

## Studies

Each study is a folder under [`studies/`](studies/README.md) with a `README.md` (how to rerun it) and a
`FINDINGS.md` (what it found and how far each claim can be trusted).

| Study | Question | Result in one line |
|---|---|---|
| [`2026-12-28-first-probes`](studies/2026-12-28-first-probes/FINDINGS.md) | Which objectives beyond beamwidth are worth a search? | Midrange through the horn wall, level and delay respond to shape; baffle rings do not help |
| [`2026-12-28-mid-entry`](studies/2026-12-28-mid-entry/FINDINGS.md) | Can `fs-EL-La039` carry a real midrange through its wall? | Yes: two 4 in drivers on the side walls, small ports 48 mm from the throat, crossed at 900 Hz |
| [`2026-12-29-driver-swap`](studies/2026-12-29-driver-swap/FINDINGS.md) | Which other drivers fit that design? | Light cone and strong motor: LaVoce FSN041.00, FaitalPRO 4FE44 |
| [`2026-12-29-mid-entry-2`](studies/2026-12-29-mid-entry-2/FINDINGS.md) | What does the compression driver do to it, and does it fit in 3D? | Ports 40 mm from the throat and a 1.2 kHz crossover; needs a pocket in the rear plate and shaped cups |

To start one:

```bash
cd tools/acoustic-probes
python3 -m probes.new_study port-mesh --title "Damping mesh in the ports"    # studies/<today>-port-mesh/
```

The rules a study follows are in [`studies/README.md`](studies/README.md).
