# {{title}}

{{date}}. One paragraph: the question, and why it was worth a study.

Results: `runs/probes/{{slug}}/` (git-ignored).

## Rerun

```bash
python3 tools/acoustic-probes/studies/{{name}}/study.py
python3 tools/acoustic-probes/studies/{{name}}/report.py --strict
```

| File | What it does |
|---|---|
| `study.py` | |
| `report.py` | The report, built on `probes/reportkit.py` |
| `text.json` | The report's titles and paragraphs |
| `FINDINGS.md` | What was found, and how far each claim can be trusted |
