# Mid-entry, second pass: the compression driver, the redesign, the fit in 3D

2026-12-29. The first pass guessed what sits behind the throat and checked the fit in one plane. This pass
models the compression driver, searches the port layout again with it, tries seven horn variants, estimates
port distortion and builds the assembly in 3D. 85 solves and 52 core-minutes, plus about 45 core-minutes of
network search.

Results: `runs/probes/mid/` (git-ignored): `cd/`, `horns/`, `search2/`, `round2/`, `mockup/`,
`research/port-limits.md`, and the report `report2.html` with its pages (`report2-<n>-<section>.html`, listed in `report2.pages.json`).
What was found: [FINDINGS.md](FINDINGS.md).

## Rerun

```bash
S=tools/acoustic-probes/studies/2026-12-29-mid-entry-2
(cd tools/acoustic-probes && python3 -m probes.cdterm ensemble)   # the DE250 as a lumped termination, 48 plausible parameter sets
(cd tools/acoustic-probes && python3 -m probes.cdterm designs)    # the first pass's designs over that ensemble
python3 $S/search.py stage2             # every layout x driver x duct x chamber x bore x crossover, all angles (about 45 core-minutes)
python3 $S/search.py summary2           # the best design per horn, wall and bore
python3 $S/search.py confirm            # finalists on their real-geometry rows, over 24 compression-driver draws
(cd tools/acoustic-probes && python3 -m probes.mockup --name S40-fsn041 --angle 0 --port-x 40 --port-len 10 --port-wid 10 \
    --port-area 1.84 --duct 14 --gap 3 --driver "LaVoce FSN041.00" --cup-l 0.5)   # 3D model, viewer, clearances
python3 $S/report.py --strict           # runs/probes/mid/report2.html, its pages and report2.pages.json; fails on a problem
```

`stage2 0/2` and `stage2 1/2` run the two halves of the rows, one per core; the report reads
`search2/stage2-*of2.json`. `stage1` scores on axis only and passes nearly everything, so it is not used.

| File | What it does |
|---|---|
| `search.py` | The search on rows already solved (`stage1` on axis, `stage2` at every angle), `confirm` on real-geometry rows over the ensemble, `tolerance` for build spread, and the registry of confirmed layouts (`REAL`) |
| `diagrams.py` | The to-scale section with the compression driver's inside and the two sound paths, and the block diagram of the model |
| `report.py`, `text.json`, `design.json` | The report, its texts, and the lead design it describes |

The library modules this pass wrote are `probes/cdterm.py` (bore, exit tube, phase plug, front chamber and
diaphragm with its motor as `f -> Z` at the throat plane), `probes/portnl.py` (port loss at level) and
`probes/mockup.py` (the 3D assembly and its clearance check).

**Three things to know before rerunning:**

- **`search2/confirm.json` as stored holds the 18 mm bore only.** It was made with
  `confirm(bores=(18e-3,))`. `search.py confirm` also writes the 6 mm bore, which doubles the cases; the
  18 mm cases come out the same and the report reads only those.
- **`horns/summary.json` has no tracked script.** The horn-variant solves (`horns/<variant>.jsonl`,
  `hf-<variant>.jsonl`) were summarised inline; the report reads the stored file.
- **The mockup screenshots** the report shows (`mockup/<view>-<name>.png`) were captured from the
  `shot-<view>-<name>.html` pages in a browser. No script writes them.
