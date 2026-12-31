# Driver swap: which other midrange drivers fit the first pass's design

2026-12-29. The first pass's driver, the B&C 4NDF34, was sold out at the owner's dealer. This study puts every
driver of the library snapshot (`data/drivers.lock.json`) into the recommended design without new solves: the horn, ports, ducts and
crossover stay as solved and only the driver in the network changes.

Results: `runs/probes/mid/final/swap.json`, and the research notes `runs/probes/mid/research/drivers-swap.json`
and `swap-availability.json` (git-ignored). What was found: [FINDINGS.md](FINDINGS.md).

## Rerun

```bash
python3 tools/acoustic-probes/studies/2026-12-29-driver-swap/study.py --out runs/probes/mid/final/swap.json
python3 tools/acoustic-probes/studies/2026-12-29-driver-swap/study.py --fc 1000 --extra more-drivers.json
```

It prints two tables:

- **real:** the real-geometry solve of the design (14 mm duct, 3 mm chamber under a 56 cm² cone). It holds for
  4 in drivers, starred: cone within 15 % of the meshed cone. For other sizes the chamber in the mesh is the
  wrong size.
- **lumped:** the patch solve with a modelled duct and a 3 mm chamber under each driver's own cone. Any size,
  but the network model alone.

| File | What it does |
|---|---|
| `study.py` | Scores every driver in the design under four throat terminations, worst case |
