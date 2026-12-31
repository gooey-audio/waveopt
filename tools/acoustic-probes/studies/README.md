# Studies

One folder per study, named `<date>-<slug>` after the day the work was done. A study asks one question, and its
folder holds everything needed to follow the answer: the scripts that turned solved rows into numbers, the
report's texts, and a record of what was found.

| Study | Solves | Report |
|---|---|---|
| [`2026-12-28-first-probes`](2026-12-28-first-probes/README.md) | 668 designs, 105 minutes | `runs/probes/report.html` |
| [`2026-12-28-mid-entry`](2026-12-28-mid-entry/README.md) | 181 solves, 61 core-minutes | `runs/probes/mid/report.html` |
| [`2026-12-29-driver-swap`](2026-12-29-driver-swap/README.md) | none | a table on the terminal, `runs/probes/mid/final/swap.json` |
| [`2026-12-29-mid-entry-2`](2026-12-29-mid-entry-2/README.md) | 85 solves, 52 core-minutes | `runs/probes/mid/report2.html` |

## Rules

1. **A study imports the library and its own files, never another study.** The library is the `probes`
   package one level up. Anything two studies both need moves into it. `tests/test_layout.py` checks this.
2. **Scripts run from the repository root** as `python3 tools/acoustic-probes/studies/<name>/<script>.py`.
   Each starts with the same bootstrap, which puts `tools/acoustic-probes` on the import path:

   ```python
   import sys
   from pathlib import Path

   sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # tools/acoustic-probes, for the `probes` library
   from probes import midnet as mn  # noqa: E402
   ```

   A script's own folder is first on the import path when it runs, so its files must not be named like a
   standard module (`json.py`) or like the library (`probes.py`).
3. **Results stay under the git-ignored `runs/probes/`.** A study folder holds no solved rows, no reports and
   no images. Its `README.md` names the runs directory it reads and writes.
4. **`FINDINGS.md` is the tracked record.** It lists each claim with its evidence level, then the open
   questions, then what the next pass should check first. A number goes in only if a file under `runs/` or a
   report's text holds it. A later study that overturns a claim says so in its own `FINDINGS.md`, and the
   earlier file gets a line pointing to it.
5. **The texts of a report are data.** They live in the study's `text.json`, and the design a report describes
   in a JSON file beside it, so a report can be regenerated without editing code.
6. **A new report is built on `probes/reportkit.py`.** The script adds sections and blocks; the kit splits
   them into pages no taller than the chat can show, writes `<name>.pages.json` with each page's title and
   height, and checks the texts, the page sizes and the labels of every chart and diagram. Run it with
   `--strict` before showing a report.
   - **Quote numbers through placeholders.** A text says `{notch:.1f} dB` and the script binds `notch` from
     the stored results, so a text cannot drift from its data. A number typed into `text.json` is a claim
     nobody checks.
   - **To show a report in the chat,** read `<name>.pages.json` and show its pages in order.
   - The two reports written before the kit (`first-probes`, `mid-entry`) keep their own page code.

## Evidence levels

Strongest first. Every claim in a `FINDINGS.md` carries one.

| Level | Meaning |
|---|---|
| measured | Measured on a built part |
| real-geometry solve | BEM with the true ducts, chambers and cone surfaces in the mesh; lossless |
| idealised solve | BEM with an idealised source: a patch of wall, a piston, a cap |
| network model | Lumped network closed round an idealised solve |
| 3D model | Clearances from the mockup, whose drivers and cups are approximate bodies |
| first-order estimate | Follows from a linear result or a quasi-steady formula; not solved |
| literature | From a published source; says whether the source was read |
| hobbyist fit | Parameters fitted or measured by someone else, not verified |

## Starting a study

```bash
cd tools/acoustic-probes
python3 -m probes.new_study port-mesh --title "Damping mesh in the ports"
```

This copies [`_template/`](_template) to `studies/<today>-port-mesh/` and fills in the name, date and title:

| File | What it is for |
|---|---|
| `study.py` | The script, with the bootstrap and the runs directory in place |
| `report.py` | The report, on the report kit, with one section to replace |
| `text.json` | The report's titles and paragraphs |
| `README.md` | The question, the runs directory, how to rerun |
| `FINDINGS.md` | Claims with evidence levels, open questions, what to check first next time |
