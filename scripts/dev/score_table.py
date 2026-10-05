import re, sys
rows = {}
for line in open(sys.argv[1]):
    m = re.match(r"(\S+) (.{34}) (quick|full)\s+score\s+([\d.]+)\s+(\S+).*\(([\d.]+)s\)", line)
    if m:
        be, name, tier, score, verdict, t = m.groups()
        rows.setdefault(name.strip(), {})[(be, tier)] = (float(score), float(t))
print(f"| Preset | GPU quick | GPU full | Rust quick | Rust full |\n|---|---|---|---|---|")
for n, r in rows.items():
    cell = lambda k: f"{r[k][0]:.0f} ({r[k][1]:.1f} s)" if k in r else "-"
    print(f"| {n} | {cell(('beat-cloud','quick'))} | {cell(('beat-cloud','full'))} | {cell(('rust','quick'))} | {cell(('rust','full'))} |")
