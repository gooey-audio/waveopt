"""Local Studio endpoints. Cases carry the original facet stream and its map."""

import json
from base64 import b64decode, b64encode
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .config import ROOT
from .exterior import basis
from .tagged import MAX_FACES, exterior

router = APIRouter(prefix="/api/exterior")


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    kind: Literal["tagged-exterior-v1"]
    stl: str = Field(max_length=(MAX_FACES * 50 + 84) * 4 // 3 + 4)
    map: dict
    edge_mm: float = Field(default=0, ge=0)
    origin_mm: tuple[float, float, float] = (0, 0, 0)

    def body(self):
        try:
            return exterior(b64decode(self.stl, validate=True), self.map, self.edge_mm)
        except (TypeError, ValueError, KeyError, IndexError, OverflowError) as e:
            raise HTTPException(400, f"Invalid exterior or source map — {e}") from e


@router.get("/example/{name}")
def example(name: Literal["smoke", "full"]):
    folder = ROOT / "examples" / "framed"
    if name == "smoke":
        folder = folder / "smoke"
    path = folder / "015cd-framed.stl"
    return Case(
        kind="tagged-exterior-v1",
        stl=b64encode(path.read_bytes()).decode(),
        map=json.loads(path.with_suffix(".sources.json").read_text()),
    )


@router.post("/preview")
def preview(case: Case):
    return case.body()


@router.post("/basis")
def solve(case: Case, hz: float = Query(gt=0, allow_inf_nan=False)):
    body = case.body()
    try:
        return basis(body, [hz], case.origin_mm)
    except (ValueError, RuntimeError, OSError) as e:
        raise HTTPException(400, str(e)) from e
