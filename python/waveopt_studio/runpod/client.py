"""Minimal RunPod API client (REST v1 + GraphQL for balance/availability).

Only touches resources this project creates (names prefixed `waveopt-`).
"""

from __future__ import annotations

import os
from typing import Any

import httpx

REST = "https://rest.runpod.io/v1"
GRAPHQL = "https://api.runpod.io/graphql"
PREFIX = "waveopt-"


class RunPodError(RuntimeError):
    pass


class RunPodClient:
    def __init__(self, api_key: str | None = None, timeout: float = 30.0):
        self.api_key = api_key or os.environ.get("RUNPOD_API_KEY", "")
        if not self.api_key:
            raise RunPodError("RUNPOD_API_KEY is not set")
        self.http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {self.api_key}"})

    # ------------------------------------------------------------- basics
    def rest(self, method: str, path: str, json: Any = None) -> Any:
        r = self.http.request(method, f"{REST}{path}", json=json)
        if r.status_code >= 400:
            raise RunPodError(f"RunPod {method} {path} → {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else None

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        # Bearer header auth (never put the key in the URL: it ends up in logs).
        r = self.http.post(GRAPHQL, json={"query": query, "variables": variables or {}})
        data = r.json()
        if "errors" in data:
            raise RunPodError(str(data["errors"])[:500])
        return data["data"]

    # ------------------------------------------------------------ account
    def balance(self) -> float:
        return float(self.graphql("query { myself { clientBalance } }")["myself"]["clientBalance"])

    def datacenters(self) -> list[dict]:
        q = "query { dataCenters { id name location storageSupport listed gpuAvailability { gpuTypeId stockStatus } } }"
        return self.graphql(q)["dataCenters"]

    def gpu_prices(self) -> dict[str, float]:
        q = "query { gpuTypes { id securePrice } }"
        return {g["id"]: g.get("securePrice") or 0.0 for g in self.graphql(q)["gpuTypes"]}

    # ------------------------------------------------------------ volumes
    def volumes(self) -> list[dict]:
        return self.rest("GET", "/networkvolumes") or []

    def create_volume(self, name: str, size_gb: int, datacenter: str) -> dict:
        if not name.startswith(PREFIX):
            raise RunPodError("refusing to create a volume without the waveopt- prefix")
        return self.rest("POST", "/networkvolumes", {"name": name, "size": size_gb, "dataCenterId": datacenter})

    def delete_volume(self, volume_id: str) -> None:
        vol = next((v for v in self.volumes() if v["id"] == volume_id), None)
        if vol is None:
            return
        if not vol.get("name", "").startswith(PREFIX):
            raise RunPodError(f"refusing to delete non-waveopt volume {volume_id}")
        self.rest("DELETE", f"/networkvolumes/{volume_id}")

    # --------------------------------------------------------------- pods
    def pods(self) -> list[dict]:
        return self.rest("GET", "/pods") or []

    def pod(self, pod_id: str) -> dict | None:
        try:
            return self.rest("GET", f"/pods/{pod_id}")
        except RunPodError as exc:
            if "404" in str(exc):
                return None
            raise

    def create_pod(self, spec: dict) -> dict:
        if not spec.get("name", "").startswith(PREFIX):
            raise RunPodError("refusing to create a pod without the waveopt- prefix")
        return self.rest("POST", "/pods", spec)

    def delete_pod(self, pod_id: str) -> None:
        pod = self.pod(pod_id)
        if pod is None:
            return
        if not pod.get("name", "").startswith(PREFIX):
            raise RunPodError(f"refusing to delete non-waveopt pod {pod_id}")
        self.rest("DELETE", f"/pods/{pod_id}")


# GPU preference: fast float32, plenty of memory, good RunPod stock.
GPU_PRIORITY = [
    "NVIDIA GeForce RTX 4090",
    "NVIDIA GeForce RTX 5090",
    "NVIDIA L40S",
    "NVIDIA RTX 6000 Ada Generation",
    "NVIDIA RTX A6000",
    "NVIDIA A40",
    "NVIDIA RTX PRO 6000 Blackwell Server Edition",
    "NVIDIA L4",
]

_STOCK = {"High": 3, "Medium": 2, "Low": 1}


def pick_datacenter(dcs: list[dict], gpus: list[str] = GPU_PRIORITY) -> str:
    """Datacenter with network-volume support and the best GPU stock."""
    best, best_score = None, -1.0
    for dc in dcs:
        if not dc.get("listed") or not dc.get("storageSupport"):
            continue
        avail = {g["gpuTypeId"]: _STOCK.get(g.get("stockStatus") or "", 0) for g in dc.get("gpuAvailability") or []}
        score = sum(avail.get(g, 0) * (len(gpus) - i) for i, g in enumerate(gpus))
        if score > best_score:
            best, best_score = dc["id"], score
    if best is None:
        raise RunPodError("no datacenter with network storage and suitable GPUs")
    return best
