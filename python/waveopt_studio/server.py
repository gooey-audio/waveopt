"""FastAPI server for WaveOpt Studio (serves the UI and the JSON API)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, blob, designs, enclosure_score, export, geometry, imports, references, uploads
from .config import WEB_DIST
from .explore import Explorer
from .jobs import TIERS, JobManager
from .solvers import LocalBeat

log = logging.getLogger(__name__)

# What /api/health advertises; the hosted build lists only what it supports.
FEATURES = ["designs", "solve", "explore", "export", "references", "uploads", "imports", "cabinet-bem", "physics", "multi-source"]


def create_app(*, start_solver: bool = True, backends: dict | None = None, cloud=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_solver:
            threading.Thread(target=_warm, daemon=True).start()
        yield
        for b in backends.values():
            term = getattr(b, "shutdown", None) or getattr(b, "terminate", None)
            if term:
                try:
                    term()
                except Exception:  # pragma: no cover
                    pass

    def _warm() -> None:
        try:
            warm_mesh = geometry.bem_mesh(geometry.presets()[0], "quick")
        except Exception:  # pragma: no cover
            warm_mesh = None
        for b in backends.values():
            if getattr(b, "auto_start", True) and hasattr(b, "start"):
                b.start(warm_mesh=warm_mesh)

    app = FastAPI(title="WaveOpt Studio", version=__version__, lifespan=lifespan)
    if backends is None:
        # Order = UI preference: native Rust first (fast, no Julia), BEAT CPU as
        # the reference solver, then the RunPod GPU (BEAT CUDA).
        backends = {}
        from .rust_bem import RustBem

        rb = RustBem()
        if rb.available():
            backends[rb.name] = rb
        backends["beat-cpu"] = LocalBeat()
    if cloud is None:
        try:
            from .runpod.session import CloudBackend

            cloud = CloudBackend.from_env()
        except Exception as exc:  # pragma: no cover - optional
            log.info("cloud backend unavailable: %s", exc)
            cloud = None
    if cloud:
        backends[cloud.name] = cloud
    else:
        cloud = None
    manager = JobManager(backends)
    explorer = Explorer(manager)
    app.state.manager = manager
    app.state.cloud = cloud

    # ---------------------------------------------------------------- info
    @app.get("/api/health")
    def health():
        # The hosted (Vercel) build answers this route too, with only what it can do.
        return {"ok": True, "version": __version__, "hosted": False, "features": FEATURES, "designs": designs.location()}

    @app.get("/api/presets")
    def presets(kind: str = "waveguide"):
        if kind == "enclosure":
            return geometry.enclosure_presets()
        if kind != "waveguide":
            raise HTTPException(400, f"unknown kind {kind}")
        return geometry.presets()

    @app.get("/api/drivers")
    def drivers():
        return geometry.drivers()

    @app.post("/api/box/solve")
    def box_solve(payload: dict = Body(...)):
        design = payload.get("design", payload)
        if not geometry.is_enclosure(design):
            raise HTTPException(400, "not an enclosure design (kind must be \"enclosure\")")
        scorer = payload.get("scorer", "flat")
        try:
            if scorer not in enclosure_score.SCORERS:
                raise ValueError(f"scorer must be one of {', '.join(enclosure_score.SCORERS)}")
            target = enclosure_score.Target.from_dict(payload.get("target"))
            r = geometry.lem_solve(design, payload.get("load"))
            # Lumped (or lumped × BEM load) scores; no orbits here.
            r["scoring"] = enclosure_score.score_lem(r, design=design, scorer=scorer, target=target)
            return r
        except (geometry.GeometryError, ValueError) as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/tiers")
    def tiers():
        return {
            k: {"label": v["label"], "kind": v.get("kind", "waveguide"), "n_freqs": len(v["freqs"]), "f_min": v["freqs"][0], "f_max": v["freqs"][-1]}
            for k, v in TIERS.items()
        }

    @app.get("/api/materials")
    def materials():
        from . import vibroacoustics

        return vibroacoustics.materials()

    @app.post("/api/box/vibration")
    def box_vibration(payload: dict = Body(...)):
        try:
            return manager.submit_vibration(payload.get("design", payload)).summary()
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(422, str(exc))

    def _no_enclosure(design: dict, what: str) -> None:
        if geometry.is_enclosure(design):
            raise HTTPException(400, f"{what} is not available for enclosure designs")

    @app.post("/api/check")
    def check(design: dict = Body(...)):
        _no_enclosure(design, "waveguide checks")
        try:
            return geometry.check(design)
        except geometry.GeometryError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/bem-mesh")
    def bem_mesh(payload: dict = Body(...)):
        design = payload["design"]
        tier = payload.get("tier", "lf-quick" if geometry.is_enclosure(design) else "quick")
        try:
            return geometry.bem_mesh(design, tier, scale=payload.get("mesh_scale", 1.0))
        except (geometry.GeometryError, ValueError, RuntimeError) as exc:
            raise HTTPException(422, str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))
        except blob.BlobError as exc:
            raise HTTPException(503, str(exc))

    # ------------------------------------------------------------- uploads
    @app.post("/api/uploads")
    async def upload_model(file: UploadFile = File(...), wall: float = Form(18.0), units: str = Form("auto")):
        data = await file.read(uploads.MAX_BYTES + 1)
        try:
            return await asyncio.to_thread(uploads.save, data, file.filename or "model.stl", wall, units)
        except uploads.UploadError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/uploads/{upload_id}")
    def upload_meta(upload_id: str):
        try:
            return uploads.meta(upload_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))

    @app.get("/api/uploads/{upload_id}/mesh")
    def upload_mesh(upload_id: str):
        try:
            return uploads.preview_mesh(upload_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))

    @app.put("/api/uploads/{upload_id}/radiators")
    def upload_radiators(upload_id: str, radiators: list = Body(...)):
        try:
            return uploads.set_radiators(upload_id, radiators)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))

    @app.delete("/api/uploads/{upload_id}")
    def upload_delete(upload_id: str):
        if not uploads.delete(upload_id):
            raise HTTPException(404, "unknown upload")
        return {"ok": True}

    # ------------------------------------------------------------- imports
    from .multi_source import router as multi_router

    app.include_router(multi_router)

    @app.post("/api/imports")
    async def import_mesh(
        file: UploadFile = File(...),
        name: str = Form(""),
        units: str = Form("auto"),
        mouth: str = Form("+z"),
        rotate: bool = Form(False),
        mount: str = Form("baffle"),
        baffle_width: float | None = Form(None),
        baffle_height: float | None = Form(None),
        box_depth: float | None = Form(None),
        throat_z: float | None = Form(None),
        throat_d: float | None = Form(None),
        plug_r: float | None = Form(None),
        plug_len: float | None = Form(None),
        source: str | None = Form(None),
        close_openings: bool = Form(False),
    ):
        data = await file.read(imports.MAX_BYTES + 1)
        box = (baffle_width, baffle_height, box_depth) if None not in (baffle_width, baffle_height, box_depth) else None
        try:
            return await asyncio.to_thread(
                imports.save,
                data,
                file.filename or "model.stl",
                name=name.strip(),
                units=units,
                mouth=mouth,
                rotate=rotate,
                mount=mount,
                baffle=box,
                throat_z=throat_z,
                throat_d=throat_d,
                plug_r=plug_r,
                plug_len=plug_len,
                source=source,
                close_openings=close_openings,
            )
        except imports.MeshImportError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/api/imports/inspect")
    async def inspect_mesh(file: UploadFile = File(...), units: str = Form("auto"), edge_angle: float | None = Form(None)):
        """The mesh and the surfaces and holes that can be marked as the
        source of `POST /api/imports`. Nothing is stored."""
        data = await file.read(imports.MAX_BYTES + 1)
        try:
            return await asyncio.to_thread(imports.inspect, data, file.filename or "model.stl", units=units, edge_angle=edge_angle)
        except imports.MeshImportError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/imports")
    def list_imports():
        return list(imports.entries().values())

    @app.delete("/api/imports/{ref_id}")
    def delete_import(ref_id: str):
        if not imports.delete(ref_id):
            raise HTTPException(404, "unknown import")
        return {"ok": True}

    # ---------------------------------------------------------- references
    @app.get("/api/references")
    def list_refs():
        return references.list_references()

    @app.get("/api/references/{ref_id}/mesh")
    def ref_mesh(ref_id: str):
        try:
            return references.preview_mesh(ref_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))
        except blob.BlobError as exc:
            raise HTTPException(503, str(exc))

    # -------------------------------------------------------------- export
    @app.post("/api/export/stl")
    def export_stl(
        design: dict = Body(...),
        split: str = Query("1", description="1 = whole body; 2 = halves, 4 = quarters, mould / mould4 = TPU casting mould in halves / quadrants (zip)"),
        tier: str = Query("preview", description="preview = the 3D-view mesh; print = fine facets (~0.01 mm) for printing and mould masters"),
    ):
        _no_enclosure(design, "STL export")
        if split not in ("1", "2", "4", "mould", "mould4"):
            raise HTTPException(422, "split must be 1, 2, 4, mould or mould4")
        if tier not in ("preview", "print"):
            raise HTTPException(422, "tier must be preview or print")
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", design.get("name", "waveguide")).strip("-") or "waveguide"
        try:
            if split == "1":
                data, report = export.export_stl(design, tier, stem=name)
            elif split in ("mould", "mould4"):
                from . import mould

                data, report = mould.export_mould(design, tier, stem=name, split=4 if split == "mould4" else 2)
            else:
                from . import split as splitter

                data, report = splitter.export_parts(design, int(split), tier, stem=name)
        except (geometry.GeometryError, RuntimeError) as exc:
            raise HTTPException(422, str(exc))
        if split == "1" and "extras" in report:
            media, filename = "application/zip", f"{name}-kit.zip"
        elif split == "1":
            media, filename = "model/stl", f"{name}.stl"
        else:
            kit = {"2": "halves", "4": "quarters", "mould": "tpu-mould", "mould4": "tpu-mould-quadrants"}[split]
            media, filename = "application/zip", f"{name}-{kit}.zip"
        return Response(
            data,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Print-Report": json.dumps(report, ensure_ascii=True, default=float),
                "Access-Control-Expose-Headers": "X-Print-Report, Content-Disposition",
            },
        )

    @app.post("/api/export/report")
    def export_report(design: dict = Body(...)):
        _no_enclosure(design, "the print report")
        try:
            pb = geometry.print_body(design, "quick")
        except geometry.GeometryError as exc:
            raise HTTPException(422, str(exc))
        return {"report": pb["report"], "holes": pb["holes"]}

    # ------------------------------------------------------------ backends
    @app.get("/api/backends")
    def list_backends():
        return [b.status() | {"name": name} for name, b in backends.items()]

    @app.post("/api/backends/{name}/start")
    def start_backend(name: str):
        b = backends.get(name)
        if b is None:
            raise HTTPException(404, "unknown backend")
        try:
            b.start()
        except Exception as exc:
            raise HTTPException(400, str(exc))
        return b.status()

    @app.post("/api/backends/{name}/stop")
    def stop_backend(name: str):
        b = backends.get(name)
        if b is None:
            raise HTTPException(404, "unknown backend")
        stop = getattr(b, "stop", None) or getattr(b, "terminate", None)
        if stop:
            stop()
        return b.status()

    # ---------------------------------------------------------------- jobs
    @app.post("/api/jobs")
    def submit(payload: dict = Body(...)):
        try:
            job = manager.submit(
                payload["design"],
                payload.get("tier", "quick"),
                payload.get("backend", "beat-cpu"),
                payload.get("supersede", True),
                payload.get("mesh_scale", 1.0),
                scorer=payload.get("scorer", "flat"),
                target=payload.get("target"),
                polar_origin=payload.get("polar_origin", "mouth"),
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(400, str(exc))
        return job.summary()

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str, after: int = -1):
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "unknown job")
        return {"job": job.summary(), "events": job.events[after + 1 :]}

    @app.delete("/api/jobs/{job_id}")
    def job_cancel(job_id: str):
        if not manager.cancel(job_id):
            raise HTTPException(404, "unknown job")
        return {"ok": True}

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request, after: int = -1):
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "unknown job")

        async def stream():
            i = after + 1
            idle = 0.0
            while True:
                if await request.is_disconnected():
                    return
                while i < len(job.events):
                    ev = job.events[i]
                    yield f"id: {ev['seq']}\ndata: {json.dumps(ev)}\n\n"
                    i += 1
                    idle = 0.0
                    if ev["type"] in ("done", "error", "cancelled"):
                        return
                await asyncio.sleep(0.15)
                idle += 0.15
                if idle >= 10.0:
                    yield ": keep-alive\n\n"
                    idle = 0.0

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------- explore
    @app.post("/api/explore")
    def explore_start(payload: dict = Body(...)):
        backend = payload.get("backend", "beat-cpu")
        if backend not in backends:
            raise HTTPException(400, "unknown backend")
        try:
            ex = explorer.start(payload["design"], backend, int(payload.get("rounds", 2)), bool(payload.get("vary_throat", False)))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return ex.summary()

    @app.get("/api/explore/{ex_id}")
    def explore_status(ex_id: str):
        ex = explorer.runs.get(ex_id)
        if ex is None:
            raise HTTPException(404, "unknown exploration")
        return ex.summary()

    @app.delete("/api/explore/{ex_id}")
    def explore_cancel(ex_id: str):
        ex = explorer.runs.get(ex_id)
        if ex:
            ex.cancel.set()
        return {"ok": True}

    # ------------------------------------------------------------- designs
    def _designs(fn, *args):
        try:
            return fn(*args)
        except designs.BadName as exc:
            raise HTTPException(400, str(exc))
        except blob.BlobError as exc:
            raise HTTPException(503, str(exc))

    @app.get("/api/designs")
    def list_designs():
        return _designs(designs.list_all)

    @app.put("/api/designs/{name}")
    def save_design(name: str, design: dict = Body(...)):
        return {"ok": True, "name": _designs(designs.save, name, design)}

    @app.delete("/api/designs/{name}")
    def delete_design(name: str):
        _designs(designs.delete, name)
        return {"ok": True}

    # ---------------------------------------------------------------- web
    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            f = WEB_DIST / path
            if path and f.is_file():
                return FileResponse(f)
            # The studio is the home page (index.html; /studio is its old URL); the picker is /start.
            pages = {"start": "start.html", "design": "design.html", "findings": "findings.html", "presets": "presets.html"}
            page = pages.get(path.rstrip("/"), "index.html")
            return FileResponse(WEB_DIST / page)
    else:

        @app.get("/")
        def no_ui():
            return JSONResponse({"error": "web UI not built; run `npm run build` in web/"}, status_code=503)

    return app
