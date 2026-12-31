"""Turn marked imports into ordinary WaveOpt cases and run the local native solver."""

import math
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response

from . import case, imports, references
from .exterior import basis, drive_program
from .labelled_exterior import labelled_exterior
from .msh import LabelledMesh

router = APIRouter(prefix="/api/multi")
Tier = Literal["screen", "quick", "full"]


def marked_case(ref_id: str, path: Path, tier: Tier = "screen"):
    """Produce the same portable case in Studio and in a headless geometry loop."""
    raw = references.bem_mesh(ref_id, tier, multi=True)
    names = {1: "body", 3: "enclosure", 5: "outer"}
    groups = {}
    for i, pick in enumerate(raw["source"]["patches"]):
        name = f"{pick['kind']}-{pick['id']}"
        names[100 + i] = name
        groups[name] = [name]
    mesh = raw["mesh"]
    tagged = LabelledMesh(*(np.asarray(mesh[key]) for key in ("vertices", "triangles", "tags")), names)
    return case.save_case(path, tagged, groups, origin_mm=(0, 0, raw["depth"]))


def pair(ref_id: str, tier: Tier):
    if imports.get(ref_id).get("labelled"):
        return imports.read_pair(ref_id)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "analysis.waveopt"
        model = marked_case(ref_id, path, tier)
        return model, path.with_suffix(".msh").read_bytes()


@router.post("/drives")
def load_drives(ids: list[str], drives: dict):
    """Present complex drive inputs as magnitude and additional phase in the editor."""
    try:
        result = {}
        for name, drive in zip(ids, drive_program(ids, drives)):
            re, im = drive.input
            drive.phaseDeg += math.degrees(math.atan2(im, re))
            drive.input = (math.hypot(re, im), 0)
            result[name] = drive.model_dump()
        return result
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/open")
def open_pair(model: UploadFile, mesh: UploadFile):
    try:
        raw = model.file.read(1024 * 1024 + 1)
        data = mesh.file.read(imports.MAX_BYTES + 1)
        if len(raw) > 1024 * 1024 or len(data) > imports.MAX_BYTES:
            raise ValueError("Case exceeds 1 MB or mesh exceeds 50 MB")
        loaded = case.load_pair(case.parse_case(raw), data)
        if not loaded.case.mesh.file.lower().endswith(".msh"):
            raise ValueError("The linked mesh must have a .msh file name")
        labelled_exterior(loaded)
        return imports.save_pair(raw, data, model.filename or "analysis.waveopt")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{ref_id}/case")
def download(ref_id: str, tier: Tier = "screen"):
    try:
        model, data = pair(ref_id, tier)
        buffer = BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as z:
            z.writestr("analysis.waveopt", model.model_dump_json(indent=2))
            z.writestr(model.mesh.file, data)
        return Response(
            buffer.getvalue(), media_type="application/zip", headers={"Content-Disposition": "attachment; filename=analysis.zip"}
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{ref_id}/analyze")
def analyze(ref_id: str, tier: Tier = "screen", hz: float | None = None):
    try:
        body = labelled_exterior(case.load_pair(*pair(ref_id, tier)))
        return body if hz is None else basis(body, [hz])
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
