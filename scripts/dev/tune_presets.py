"""Run Suggest-tweaks on presets through the studio API and save tuned designs (dev tool)."""
import json
import subprocess
import sys
import time

import httpx

backend = sys.argv[1]
names = sys.argv[2:]
presets = json.loads(subprocess.check_output(["target/release/horn-cli", "wg", "presets"]))
out = {}
for n in names:
    d = next(p for p in presets if p["name"].startswith(n))
    ex = httpx.post("http://127.0.0.1:8765/api/explore", json={"design": d, "backend": backend, "rounds": 2}, timeout=60).json()
    while True:
        r = httpx.get(f"http://127.0.0.1:8765/api/explore/{ex['id']}", timeout=60).json()
        if r["state"] != "running":
            break
        time.sleep(3)
    best = r["top"][0] if r["top"] else None
    print(f"{d['name']}: {r['message']} ({r['elapsed_s']} s)", flush=True)
    if best:
        print("   ", best["changes"], "quick", best["score"], "full", best.get("full_score"), flush=True)
        out[d["name"]] = {"base_quick": r["base_score"], "base_full": r["base_full"], **best}
json.dump(out, open("/tmp/tuned_presets.json", "w"), indent=1)
