# Mid-entry: can `fs-EL-La039` carry a real midrange through its wall

2026-12-28. A research pass on the first probes' entry result: what a real port, duct, chamber and driver do,
and what should be built. 181 solves, 61 core-minutes on a 2-core VM.

Results: `runs/probes/mid/` (git-ignored): `dev/`, `design/`, `hf/`, `final/`, `horn.json`,
`cpu-ledger.jsonl`, and the report `report.html` with one page per section. What was found:
[FINDINGS.md](FINDINGS.md).

## Rerun

```bash
# The horn as a two-port (throat, midrange surface), one row per job. A job with "chamber" cuts a real
# port, duct and chamber into the mesh; a job with only an id solves the unported horn.
target/release/acoustic-probes mid --jobs jobs.jsonl --out rows.jsonl --wall-mm 40 --budget-s 600 --study name
target/release/acoustic-probes mid --jobs jobs.jsonl --out /dev/null --wall-mm 40 --budget-s 1 --study x --dry-run   # fit and size only
target/release/acoustic-probes mid-horn                              # wall and outer-shell profiles
target/release/acoustic-probes mid-mesh --job '<json>' --out m.json  # one job's mesh

S=tools/acoustic-probes/studies/2026-12-28-mid-entry
python3 $S/hf.py jobs --round 1          # job files of the high-frequency study (rounds 1 to 4)
python3 $S/hf.py analyze                 # runs/probes/mid/hf/summary.json and a table
python3 $S/hf.py passive                 # a rigid cone against a real driver's passive cone
python3 $S/hf.py fine                    # the search mesh against a finer one
python3 $S/report.py --numbers           # the report, and the numbers its texts quote
(cd tools/acoustic-probes && python3 -m probes.midsystem candidates)   # rebuild the recorded candidates
```

| File | What it does |
|---|---|
| `hf.py` | What real ports cost the compression driver above 3 kHz: 46 paired cases, one factor changed at a time |
| `report.py`, `text.json` | The design report (`--only design\|response\|why\|options\|trust`) and its texts |

The library modules this pass wrote are `probes/midnet.py` (the network), `probes/midsystem.py` (terminations,
scoring, packaging, the search), `probes/midruns.py` (the solved designs' rows) and `probes/portcost.py` (the
measures `hf.py` reports). The Rust side is `src/mid.rs` and `src/realgeo.rs`: a batch solver with a compute
ledger and budget, and real ports (hole, duct, chamber, cone) cut into the horn body with a fit check.

**Not tracked:** the scripts that drove the search and wrote `design/candidates.json`, `map.json` and
`robust.json` were scratch files and are still under `runs/probes/mid/design/*.py`. They use absolute paths and
the module names from before this layout (`study_design`, `midnet`), so they do not run as they are. The
report reads their outputs, not the scripts.
