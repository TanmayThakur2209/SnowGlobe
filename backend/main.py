from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import cloud, jobs, media, relay


class MemoryCreate(BaseModel):
    name: str = Field(default="Untitled memory", min_length=1, max_length=120)
    quality: Literal["preview", "balanced", "high"] = "preview"
    description: str = Field("", max_length=500)
    event_date: date | None = None
    start_seconds: float = Field(default=0, ge=0)
    duration_seconds: float = Field(default=17, gt=0, le=30)


class ProcessRequest(BaseModel):
    quality: Literal["preview", "balanced", "high"] | None = None
    offsets: dict[str, float | None] = {}
    start_seconds: float | None = Field(default=None, ge=0)
    duration_seconds: float | None = Field(default=None, gt=0, le=30)


@asynccontextmanager
async def lifespan(_: FastAPI):
    relay.check_configuration()
    jobs.init_db()
    jobs.discover_brush()
    jobs.recover_queue()
    bridge = relay.start()
    try:
        yield
    finally:
        if bridge:
            bridge[0].set()
            bridge[1].join(timeout=6)
        for mid in list(jobs._processes):
            jobs.cancel(mid)


app = FastAPI(
    title="SnowGlobe local reconstruction API", version="0.1.0", lifespan=lifespan
)


@app.get("/api/capabilities")
def capabilities():
    brush = jobs.discover_brush()
    return {
        "brush": {
            k: v
            for k, v in brush.items()
            if k in ("available", "version", "missing_options")
        },
        "quality_profiles": jobs.QUALITY,
        "multi_camera_supported": True,
        "cloud": bool(cloud.BUCKET),
        "guest": os.getenv("GUEST_ORIGIN", "http://127.0.0.1:8001"),
    }


@app.post("/api/memories", status_code=201)
def create_memory(body: MemoryCreate):
    if body.quality not in jobs.QUALITY:
        raise HTTPException(422, f"Quality must be one of: {', '.join(jobs.QUALITY)}")
    memory_id = uuid.uuid4().hex
    directory = jobs.memory_dir(memory_id)
    directory.mkdir(parents=True, exist_ok=False)
    timestamp = jobs.now()
    with jobs.connect() as db:
        db.execute(
            "INSERT INTO memories(id,name,quality,status,stage,progress,message,created_at,updated_at,start_seconds,requested_duration) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                memory_id,
                body.name.strip() or "Untitled memory",
                body.quality,
                "created",
                "upload",
                None,
                "Add photos or videos to begin.",
                timestamp,
                timestamp,
                body.start_seconds,
                body.duration_seconds,
            ),
        )
    jobs.patch_memory(
        memory_id,
        description=body.description,
        event_date=str(body.event_date or date.today()),
    )
    return jobs.memory_dict(jobs.get_memory(memory_id))


@app.get("/api/memories")
def list_memories():
    with jobs.connect() as db:
        rows = db.execute("SELECT * FROM memories ORDER BY created_at DESC").fetchall()
        uploading = db.execute(
            "SELECT * FROM transfers WHERE stamp>?", (time.time() - 10,)
        ).fetchall()
    return [
        dict(
            jobs.memory_dict(row),
            transfers=[dict(x) for x in uploading if x["memory"] == row["id"]],
        )
        for row in rows
    ]


@app.get("/api/memories/{memory_id}")
def read_memory(memory_id: str):
    return jobs.memory_dict(jobs.get_memory(memory_id))


@app.get("/api/memories/{memory_id}/status")
def memory_status(memory_id: str):
    row = jobs.memory_dict(jobs.get_memory(memory_id))
    return {
        k: row[k]
        for k in ("id", "status", "stage", "progress", "message", "error", "updated_at", "activity")
    }


@app.get("/api/memories/{memory_id}/scene")
def memory_scene(memory_id: str):
    row = jobs.get_memory(memory_id)
    scene = Path(row["scene_file"] or "")
    if not scene.is_file():
        raise HTTPException(409, "Gaussian scene is not ready")
    return FileResponse(
        scene, media_type="application/octet-stream", filename="scene.ply"
    )


@app.get("/api/memories/{memory_id}/cameras")
def memory_cameras(memory_id: str):
    row = jobs.get_memory(memory_id)
    camera_file = Path(row["camera_file"] or "")
    if not camera_file.is_file():
        raise HTTPException(409, "Camera path is not ready")
    return json.loads(camera_file.read_text(encoding="utf-8"))


@app.delete("/api/memories/{memory_id}", status_code=204)
def delete_memory(memory_id: str):
    jobs.get_memory(memory_id)
    for role in ("add", "view"):
        relay.share(memory_id, role, "", 0)
    jobs.cleanup(memory_id)
    return None


app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)


@app.middleware("http")
async def origin_guard(request: Request, call_next):
    if (
        request.method not in ("GET", "HEAD")
        and request.headers.get("sec-fetch-site") == "cross-site"
    ):
        return JSONResponse({"detail": "Cross-site write rejected"}, 403)
    return await call_next(request)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def available(mid):
    row = read_memory(mid)
    if row["status"] in ("queued", "processing") or mid in jobs._processes:
        raise HTTPException(409, "Reconstruction in progress")
    return row


def accept(mid, paths, author):
    added = []
    try:
        for path, name in paths:
            try:
                info = media.inspect(path)
            except Exception:
                raise HTTPException(
                    415, "Cannot decode " + name + ". Try JPEG or H.264 MP4."
                )
            added.append(
                dict(
                    id=path.stem,
                    file=path.name,
                    name=name,
                    author=author.strip()[:60] or "Guest",
                    **info,
                )
            )
        with jobs.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = available(mid)
            items = row["items"] + added
            if len(items) > 100:
                raise HTTPException(413, "Limit of 100 files per memory")
            db.execute(
                """UPDATE memories SET items=?,video_count=?,status='uploaded',stage='upload',
                        message='Media saved',error=NULL,progress=NULL,updated_at=? WHERE id=?""",
                (
                    json.dumps(items),
                    sum(i["kind"] == "video" for i in items),
                    jobs.now(),
                    mid,
                ),
            )
        return added
    except Exception:
        for path, _ in paths:
            path.unlink(missing_ok=True)
        raise


def destination(mid, name):
    available(mid)
    suffix = Path(name).suffix.lower()
    if suffix not in media.PHOTOS | media.VIDEOS:
        raise HTTPException(415, "Unsupported extension")
    folder = jobs.memory_dir(mid) / "videos"
    folder.mkdir(exist_ok=True)
    return folder / (uuid.uuid4().hex + suffix)


@app.post("/api/memories/{mid}/videos", status_code=201)
def upload(
    mid: str,
    files: Annotated[list[UploadFile], File()],
    author: str = Form("Organizer"),
):
    paths = []
    try:
        for f in files:
            name = Path(f.filename or "file").name
            path = destination(mid, name)
            if not f.size or f.size > jobs.MAX_UPLOAD:
                raise HTTPException(413, "Empty or oversized file")
            paths.append((path, name))
            with path.open("xb") as out:
                shutil.copyfileobj(f.file, out)
    except Exception:
        for p, _ in paths:
            p.unlink(missing_ok=True)
        raise
    return accept(mid, paths, author)


@app.post("/api/memories/{mid}/analyze")
def analyze(mid: str):
    row = available(mid)
    # analyze mutates the input dictionaries. Compare against the original
    # snapshot so a concurrent guest upload cannot be overwritten.
    original = json.dumps(row["items"])
    items = media.analyze(jobs.memory_dir(mid), row["items"], row["start_seconds"])
    with jobs.connect() as db:
        updated = db.execute(
            "UPDATE memories SET items=? WHERE id=? AND items=? AND status NOT IN ('queued','processing')",
            (json.dumps(items), mid, original),
        )
        if not updated.rowcount:
            raise HTTPException(409, "Media changed during analysis. Check audio sync again.")
    return read_memory(mid)


@app.post("/api/memories/{mid}/process", status_code=202)
def process(mid: str, body: ProcessRequest = ProcessRequest()):
    with jobs._lock, jobs.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = available(mid)
        items = row["items"]
        if not items:
            raise HTTPException(409, "Add media first")
        for item in items:
            if item["id"] in body.offsets:
                item["manual"] = body.offsets[item["id"]]
        q = body.quality or row["quality"]
        start = (
            row["start_seconds"] if body.start_seconds is None else body.start_seconds
        )
        length = body.duration_seconds or row["requested_duration"]
        sig = digest(
            json.dumps([q, start, length, [(i["id"], i.get("manual")) for i in items]])
        )
        if (
            row["signature"] == sig
            and row["status"] == "completed"
            and Path(jobs.get_memory(mid)["scene_file"] or "").is_file()
        ):
            raise HTTPException(
                409, "Already reconstructed. Change quality, offsets or inputs."
            )
        db.execute(
            """UPDATE memories SET quality=?,start_seconds=?,requested_duration=?,signature=?,items=?,
          status='queued',stage='upload',message='Waiting for local worker',activity='{}',updated_at=?,progress=NULL,error=NULL WHERE id=?""",
            (q, start, length, sig, json.dumps(items), jobs.now(), mid),
        )
    jobs.schedule(mid)
    return read_memory(mid)


@app.post("/api/memories/{mid}/cancel")
def cancel(mid: str):
    jobs.cancel(mid)
    return read_memory(mid)


@app.get("/api/memories/{mid}/cover")
def cover(mid: str):
    folder = Path(jobs.get_memory(mid)["scene_file"] or "").parent
    p = folder / "cover.jpg"
    if not p.is_file():
        p = folder / "frames/00001.jpg"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/memories/{mid}/source/{source}")
def source_file(mid: str, source: str):
    for i in read_memory(mid)["items"]:
        if i["id"] == source:
            return FileResponse(jobs.memory_dir(mid) / "videos" / i["file"])
    raise HTTPException(404)


@app.post("/api/memories/{mid}/republish")
def republish(mid: str):
    row = available(mid)
    if not cloud.BUCKET or not row["metrics"].get("cloud_error"):
        raise HTTPException(409)
    cloud.publish(mid, Path(jobs.get_memory(mid)["scene_file"]).parent)
    row["metrics"].pop("cloud_error")
    jobs.patch_memory(mid, metrics=json.dumps(row["metrics"]))
    return read_memory(mid)


@app.get("/api/memories/{mid}/download")
def scene_url(mid: str):
    p = Path(jobs.get_memory(mid)["scene_file"] or "")
    if not p.is_file():
        raise HTTPException(409, "No scene")
    if read_memory(mid)["metrics"].get("cloud_error"):
        return {"url": None}
    return {
        "url": cloud.download(mid, p.parent)
        if cloud.BUCKET and p.parent.name != mid
        else None
    }


class Ticket(BaseModel):
    name: str = Field(max_length=240)
    size: int = Field(gt=0, le=jobs.MAX_UPLOAD)
    author: str = Field(max_length=60)


@app.post("/api/memories/{mid}/ticket")
def ticket(mid: str, body: Ticket):
    if not cloud.BUCKET:
        raise HTTPException(409, "Local mode")
    path = destination(mid, body.name)
    fields = cloud.ticket(mid, path.name, body.size)
    with jobs.connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS pending(key TEXT PRIMARY KEY,mid TEXT,data TEXT,expires REAL)"
        )
        db.execute(
            "INSERT INTO pending VALUES(?,?,?,?)",
            (path.name, mid, body.model_dump_json(), time.time() + 900),
        )
    return dict(fields, key=path.name)


@app.post("/api/memories/{mid}/finish/{key}")
def finish(mid: str, key: str):
    available(mid)
    if not cloud.BUCKET:
        raise HTTPException(409)
    with jobs.connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS pending(key TEXT PRIMARY KEY,mid TEXT,data TEXT,expires REAL)"
        )
        record = db.execute(
            "SELECT data FROM pending WHERE key=? AND mid=? AND expires>?",
            (key, mid, time.time()),
        ).fetchone()
        if not record:
            raise HTTPException(409, "Expired or already received")
        body = Ticket.model_validate_json(record[0])
    path = destination(mid, body.name)
    try:
        cloud.receive(mid, key, path)
        if path.stat().st_size != body.size:
            raise HTTPException(400, "Size mismatch")
        with jobs.connect() as db:
            if not db.execute("DELETE FROM pending WHERE key=?", (key,)).rowcount:
                raise HTTPException(409)
        return accept(mid, [(path, body.name)], body.author)
    except Exception:
        path.unlink(missing_ok=True)
        raise


@app.post("/api/memories/{mid}/links/{role}")
def link(mid: str, role: Literal["view", "add"], hours: int = 24):
    jobs.get_memory(mid)
    token = secrets.token_urlsafe(32)
    expiry = time.time() + 3600 * min(hours, 168) if hours > 0 else 0
    relay.share(mid, role, digest(token), expiry)
    with jobs.connect() as db:
        db.execute("DELETE FROM links WHERE memory=? AND role=?", (mid, role))
        if hours > 0:
            db.execute(
                "INSERT INTO links VALUES(?,?,?,?)",
                (digest(token), mid, role, expiry),
            )
    return dict(token=token if hours > 0 else None)


# Separate guest listener. No administrative router or Vite filesystem access.
guest = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@guest.middleware("http")
async def permission(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/"):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        with jobs.connect() as db:
            row = db.execute(
                "SELECT * FROM links WHERE hash=? AND expires>?",
                (digest(token), time.time()),
            ).fetchone()
        bits = path.split("/")
        if not row or len(bits) < 4 or row["memory"] != bits[3]:
            return JSONResponse({"detail": "Invalid, expired or revoked link"}, 403)
        action = bits[4] if len(bits) > 4 else ""
        if (
            row["role"] == "add"
            and action not in ("videos", "ticket", "finish", "invite", "transfer")
            or row["role"] == "view"
            and request.method != "GET"
        ):
            return JSONResponse({"detail": "Permission denied"}, 403)
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/api/memories/{mid}/invite")
@guest.get("/api/memories/{mid}/invite")
def invite(mid: str):
    row = jobs.get_memory(mid)
    return dict(
        name=row["name"],
        credits=row["credits"],
        cloud=bool(cloud.BUCKET),
        stage=row["stage"],
        status=row["status"],
    )


for route, fn in [("videos", upload), ("ticket", ticket), ("finish/{key}", finish)]:
    guest.post(
        "/api/memories/{mid}/" + route, status_code=201 if route == "videos" else 200
    )(fn)
for route, fn in [
    ("scene", memory_scene),
    ("cameras", memory_cameras),
    ("download", scene_url),
    ("source/{source}", source_file),
]:
    guest.get(
        "/api/memories/{"
        + ("memory_id" if fn in (memory_scene, memory_cameras) else "mid")
        + "}/"
        + route
    )(fn)


class Transfer(BaseModel):
    author: str = Field(max_length=60)
    percent: int | None = Field(ge=0, le=100)


@guest.post("/api/memories/{mid}/transfer")
def transfer(mid: str, body: Transfer):
    with jobs.connect() as db:
        db.execute(
            "DELETE FROM transfers WHERE stamp<? OR (memory=? AND author=?)",
            (time.time() - 10, mid, body.author),
        )
        if body.percent is not None:
            db.execute(
                "INSERT INTO transfers VALUES(?,?,?,?)",
                (mid, body.author, body.percent, time.time()),
            )
    return {}


guest.mount(
    "/", StaticFiles(directory=jobs.ROOT / "web/dist", html=True, check_dir=False)
)
