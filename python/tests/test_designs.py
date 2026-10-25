"""Saved designs: folder mode, and Blob mode (shared with the hosted site)."""

from __future__ import annotations

import json

import pytest

from waveopt_studio import blob, designs

TOKEN = "vercel_blob_rw_StoreID123_secret"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.delenv("WAVEOPT_BLOB_TOKEN", raising=False)
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)
    monkeypatch.setattr(designs, "DESIGNS_DIR", tmp_path / "designs")
    return tmp_path / "designs"


@pytest.fixture
def store(monkeypatch):
    """In-memory stand-in for the Blob store, keyed by pathname."""
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", TOKEN)
    monkeypatch.delenv("WAVEOPT_BLOB_TOKEN", raising=False)
    data: dict[str, bytes] = {"waveopt/references/manifest.json": b"{}", "waveopt/designs/broken.json": b"{"}
    monkeypatch.setattr(blob, "list_blobs", lambda prefix: [{"pathname": k} for k in data if k.startswith(prefix)])

    def get(p, fresh=False):
        if p not in data:
            raise FileNotFoundError(p)
        return data[p]

    monkeypatch.setattr(blob, "get", get)
    monkeypatch.setattr(blob, "put", lambda p, b, content_type="": data.__setitem__(p, b))
    monkeypatch.setattr(blob, "delete", lambda p: data.pop(p, None))
    return data


def test_slug_matches_the_hosted_rule():
    assert designs.slug("  My horn (v2)!  ") == "My horn v2"
    with pytest.raises(designs.BadName):
        designs.slug("!!")


def test_folder_round_trip(folder):
    assert designs.location() == str(folder)
    assert designs.save("b one", {"name": "b"}) == "b one"
    designs.save("a", {"name": "a"})
    assert [d["name"] for d in designs.list_all()] == ["a", "b one"]
    designs.delete("a")
    designs.delete("a")  # idempotent
    assert [d["name"] for d in designs.list_all()] == ["b one"]


def test_blob_round_trip(store):
    assert designs.location() == "blob:waveopt/designs/"
    designs.save("Wide 90", {"name": "Wide 90", "depth": 80})
    assert json.loads(store["waveopt/designs/Wide 90.json"]) == {"name": "Wide 90", "depth": 80}
    # Unparsable entries and other prefixes are skipped.
    assert designs.list_all() == [{"name": "Wide 90", "design": {"name": "Wide 90", "depth": 80}}]
    designs.delete("Wide 90")
    assert designs.list_all() == []


def test_blob_delete_request(monkeypatch):
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", TOKEN)
    seen = {}

    class R:
        status_code = 200

    def post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, json=json, auth=headers["authorization"])
        return R()

    monkeypatch.setattr(blob.httpx, "post", post)
    blob.delete("waveopt/designs/a b.json")
    assert seen["url"] == "https://blob.vercel-storage.com/delete"
    assert seen["json"] == {"urls": ["https://storeid123.private.blob.vercel-storage.com/waveopt/designs/a%20b.json"]}
    assert seen["auth"] == f"Bearer {TOKEN}"
