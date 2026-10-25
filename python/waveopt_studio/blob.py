"""Minimal client for the private Gooey Vercel Blob store.

Auth is a read-write store token from `WAVEOPT_BLOB_TOKEN` (or the Vercel
default `BLOB_READ_WRITE_TOKEN`); it is never stored in the repo. Mirrors
what `@vercel/blob` does for `put`/`get`/`list`/`del` with `access: "private"`.
"""

from __future__ import annotations

import os
from urllib.parse import quote

import httpx

API = "https://blob.vercel-storage.com"
API_VERSION = "12"
TIMEOUT = httpx.Timeout(30.0, read=120.0)


class BlobError(RuntimeError):
    pass


def token() -> str | None:
    return os.environ.get("WAVEOPT_BLOB_TOKEN") or os.environ.get("BLOB_READ_WRITE_TOKEN") or None


def _auth() -> tuple[str, str]:
    t = token()
    if not t:
        raise BlobError("no blob token: set WAVEOPT_BLOB_TOKEN")
    parts = t.split("_")
    if len(parts) < 5 or parts[:3] != ["vercel", "blob", "rw"]:
        raise BlobError("WAVEOPT_BLOB_TOKEN is not a Vercel Blob read-write token")
    return t, parts[3].lower()


def url(pathname: str) -> str:
    _t, store = _auth()
    return f"https://{store}.private.blob.vercel-storage.com/{quote(pathname)}"


def get(pathname: str, fresh: bool = False) -> bytes:
    t, _store = _auth()
    r = httpx.get(url(pathname), params={"cache": "0"} if fresh else None, headers={"authorization": f"Bearer {t}"}, timeout=TIMEOUT)
    if r.status_code == 404:
        raise FileNotFoundError(f"blob not found: {pathname}")
    if r.status_code != 200:
        raise BlobError(f"blob get {pathname}: HTTP {r.status_code}")
    return r.content


def put(pathname: str, data: bytes, content_type: str = "application/octet-stream") -> dict:
    t, _store = _auth()
    r = httpx.put(
        f"{API}/",
        params={"pathname": pathname},
        content=data,
        headers={
            "authorization": f"Bearer {t}",
            "x-api-version": API_VERSION,
            "x-vercel-blob-access": "private",
            "x-add-random-suffix": "0",
            "x-allow-overwrite": "1",
            "x-content-type": content_type,
        },
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        raise BlobError(f"blob put {pathname}: HTTP {r.status_code} {r.text[:200]}")
    return r.json()


def delete(pathname: str) -> None:
    t, _store = _auth()
    r = httpx.post(
        f"{API}/delete",
        json={"urls": [url(pathname)]},
        headers={"authorization": f"Bearer {t}", "x-api-version": API_VERSION},
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        raise BlobError(f"blob delete {pathname}: HTTP {r.status_code}")


def list_blobs(prefix: str) -> list[dict]:
    t, _store = _auth()
    out: list[dict] = []
    cursor = None
    while True:
        params = {"prefix": prefix, "limit": "1000", **({"cursor": cursor} if cursor else {})}
        r = httpx.get(API, params=params, headers={"authorization": f"Bearer {t}", "x-api-version": API_VERSION}, timeout=TIMEOUT)
        if r.status_code != 200:
            raise BlobError(f"blob list {prefix}: HTTP {r.status_code}")
        d = r.json()
        out += d.get("blobs", [])
        cursor = d.get("cursor")
        if not d.get("hasMore"):
            return out
