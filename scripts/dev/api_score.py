"""Score designs through the running studio API: api_score.py backend tier design.json|preset:Name ..."""
import json
import subprocess
import sys
import time

import httpx

be, tier, *items = sys.argv[1:]
presets = json.loads(subprocess.check_output(["target/release/horn-cli", "wg", "presets"]))
for it in items:
    d = next(p for p in presets if p["name"].startswith(it[7:])) if it.startswith("preset:") else json.load(open(it))
    t0 = time.time()
    j = httpx.post("http://127.0.0.1:8765/api/jobs", json={"design": d, "tier": tier, "backend": be, "supersede": False}, timeout=60).json()
    while True:
        r = httpx.get(f"http://127.0.0.1:8765/api/jobs/{j['id']}", timeout=60).json()
        if r["job"]["state"] in ("done", "error", "cancelled"):
            break
        time.sleep(0.5)
    an = next((e["analysis"] for e in r["events"] if e["type"] == "analysis"), None)
    if an is None:
        print(d["name"], r["job"]["state"], r["job"]["error"])
        continue
    sub = {k: round(v, 2) for k, v in an["subscores"].items()}
    print(f"{d['name'][:34]:34} {tier:5} score {an['score']:5.1f} {an['verdict']:11} fc {round(min(an['pattern_control_hz'])):5} Hz bw {round(an['median_beamwidth'][0])}x{round(an['median_beamwidth'][1])} {sub} ({time.time()-t0:.1f}s)")
