Studio for parametric design of loudspeaker enclosures and waveguides, using BEM, FEM and acoustic simulation

## Acoustic research (`tools/acoustic-probes`)

- **One folder per study.** Research that asks a new question starts with
  `python3 -m probes.new_study <slug>` (from `tools/acoustic-probes`), which makes
  `studies/<date>-<slug>/`. The rules are in `tools/acoustic-probes/studies/README.md`: a study
  imports the `probes` library and never another study, and code two studies share moves into the
  library.
- **Read the findings first.** Each study's `FINDINGS.md` lists what was found, with the evidence
  behind each claim and the open questions. Start a new pass from those files, and end it by
  writing the new study's own. A claim that a later study overturns gets a line in both files.
- **Results are not tracked.** Solves and reports go to the git-ignored `runs/probes/`. Do not
  commit them, and do not rename a runs directory that an earlier study reads.

## Driver data

- **The driver library of the speakers repository is the ground truth** for every loudspeaker
  driver value used here (`drivers/<slug>/driver.json` there; published values only, with a primary
  source for each). Do not copy driver values into this repository's code, study scripts or data
  files.
- **To add or correct a driver, open a pull request in the speakers repository**, following its
  `drivers/README.md`. Then run `python3 -m probes.drivers sync` in `tools/acoustic-probes` and
  commit the regenerated `data/drivers.lock.json`. Never edit that snapshot by hand.
- **A fitted or estimated model is not library data.** Parameters that no maker publishes, such
  as the lumped compression driver in `probes/cdterm.py`, stay here with their provenance stated.
