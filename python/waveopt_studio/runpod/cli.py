"""`python -m waveopt_studio cloud <command>` — manage the RunPod GPU solver."""

from __future__ import annotations

import argparse
import json
import time

from .client import RunPodClient, pick_datacenter
from .session import CloudBackend, CloudState


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="waveopt-studio cloud")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="show balance, volume, pod and worker health")
    sub.add_parser("start", help="launch the GPU pod and wait until the solver is warm")
    sub.add_parser("stop", help="terminate the GPU pod (keeps the volume)")
    sub.add_parser("teardown", help="terminate the pod and delete the network volume")
    sub.add_parser("datacenters", help="show where a volume would be created")
    args = ap.parse_args(argv)
    client = RunPodClient()
    if args.cmd == "datacenters":
        dcs = client.datacenters()
        print("best:", pick_datacenter(dcs))
        return
    if args.cmd == "status":
        st = CloudState.load()
        print(json.dumps({"balance": client.balance(), "state": st.__dict__}, indent=2, default=str))
        if st.pod_id:
            be = CloudBackend(client)
            time.sleep(6)
            print(json.dumps(be.status(), indent=2))
        return
    be = CloudBackend(client)
    if args.cmd == "start":
        be.start()
        last = ""
        while be.state not in ("ready", "error", "stopped"):
            s = f"{be.state}: {be.message}"
            if s != last:
                print(time.strftime("%H:%M:%S"), s, flush=True)
                last = s
            time.sleep(2)
        print(json.dumps(be.status(), indent=2))
    elif args.cmd == "stop":
        be.stop()
        print("stopped")
    elif args.cmd == "teardown":
        be.teardown()
        print("pod terminated and volume deleted")
