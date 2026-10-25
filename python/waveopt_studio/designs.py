"""Saved designs: the Vercel Blob store when a token is set, else a folder.

With a Blob token (`WAVEOPT_BLOB_TOKEN` or `BLOB_READ_WRITE_TOKEN`) designs
live at `waveopt/designs/<name>.json` in the private store, the same place
the hosted site's `/api/designs` functions (api/_lib/designs.ts) use, so the
local studio and the deployment share one library. Without a token they are
files in `DESIGNS_DIR` (`designs/` or `WAVEOPT_DESIGNS`).
"""

from __future__ import annotations

import json
import os
import re

from . import blob
from .config import DESIGNS_DIR

PREFIX = os.environ.get("WAVEOPT_DESIGNS_PREFIX", "waveopt/designs/")


class BadName(ValueError):
    pass


def slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9 _.-]+", "", name).strip()
    if not s:
        raise BadName("bad name")
    return s


def using_blob() -> bool:
    return blob.token() is not None


def location() -> str:
    return f"blob:{PREFIX}" if using_blob() else str(DESIGNS_DIR)


def list_all() -> list[dict]:
    out = []
    if using_blob():
        for b in sorted(blob.list_blobs(PREFIX), key=lambda b: b["pathname"]):
            rest = b["pathname"][len(PREFIX) :]
            if "/" in rest or not rest.endswith(".json"):
                continue
            try:
                out.append({"name": rest[: -len(".json")], "design": json.loads(blob.get(b["pathname"], fresh=True))})
            except (FileNotFoundError, json.JSONDecodeError):
                continue
        return out
    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    for p in sorted(DESIGNS_DIR.glob("*.json")):
        try:
            out.append({"name": p.stem, "design": json.loads(p.read_text())})
        except (OSError, json.JSONDecodeError):
            continue
    return out


def save(name: str, design: dict) -> str:
    s = slug(name)
    text = json.dumps(design, indent=2)
    if using_blob():
        blob.put(f"{PREFIX}{s}.json", text.encode(), "application/json")
    else:
        DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
        (DESIGNS_DIR / f"{s}.json").write_text(text)
    return s


def delete(name: str) -> None:
    s = slug(name)
    if using_blob():
        blob.delete(f"{PREFIX}{s}.json")
    else:
        (DESIGNS_DIR / f"{s}.json").unlink(missing_ok=True)
