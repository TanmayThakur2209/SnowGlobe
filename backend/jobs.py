from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("SNOWGLOBE_DATA", ROOT / "backend" / "data")).resolve()
DB = DATA / "memories.sqlite3"
STAGES = [
    "upload",
    "video_validation",
    "frame_extraction",
    "feature_matching",
    "camera_reconstruction",
    "gaussian_training",
    "scene_export",
    "ready",
]
QUALITY = {
    "preview": {
        "total_steps": 500,
        "max_resolution": 640,
        "sh_degree": 1,
        "max_splats": 100000,
        "growth_stop_iter": 400,
    },
    "balanced": {
        "total_steps": 6000,
        "max_resolution": 960,
        "sh_degree": 1,
        "max_splats": 350000,
        "growth_stop_iter": 4500,
    },
    "high": {
        "total_steps": 20000,
        "max_resolution": 1280,
        "sh_degree": 2,
        "max_splats": 1000000,
        "growth_stop_iter": 15000,
    },
}
MAX_UPLOAD = int(os.environ.get("SNOWGLOBE_MAX_UPLOAD_BYTES", str(4 * 1024**3)))
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="snowglobe-gpu")
_lock = threading.RLock()
_processes: dict[str, subprocess.Popen[str]] = {}
_brush_info: dict[str, Any] | None = None


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DATA.mkdir(parents=True, exist_ok=True)
    # sqlite's own context commits or rolls back but leaves Windows handles open.
    with closing(sqlite3.connect(DB, timeout=30)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        yield db


def init_db() -> None:
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS memories (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, quality TEXT NOT NULL,
          status TEXT NOT NULL, stage TEXT NOT NULL, progress REAL,
          message TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          video_count INTEGER NOT NULL DEFAULT 0, duration REAL,
          start_seconds REAL NOT NULL DEFAULT 0, requested_duration REAL NOT NULL DEFAULT 17,
          scene_file TEXT, camera_file TEXT, error TEXT
        )""")
        db.execute(
            "CREATE TABLE IF NOT EXISTS transfers(memory TEXT,author TEXT,percent INT,stamp REAL,PRIMARY KEY(memory,author))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS pending(key TEXT PRIMARY KEY,mid TEXT,data TEXT,expires REAL)"
        )
        db.execute("DELETE FROM pending WHERE expires<unixepoch()")
        db.execute(
            "CREATE TABLE IF NOT EXISTS links(hash TEXT PRIMARY KEY, memory TEXT, role TEXT, expires REAL)"
        )
        existing = {row[1] for row in db.execute("PRAGMA table_info(memories)")}
        for col, default in [
            ("items", "[]"),
            ("description", ""),
            ("event_date", ""),
            ("metrics", "{}"),
            ("signature", ""),
            ("credits", ""),
            ("activity", "{}"),
        ]:
            if col not in existing:
                db.execute(
                    f"ALTER TABLE memories ADD COLUMN {col} TEXT DEFAULT '{default}'"
                )
        if "start_seconds" not in existing:
            db.execute(
                "ALTER TABLE memories ADD COLUMN start_seconds REAL NOT NULL DEFAULT 0"
            )
        if "requested_duration" not in existing:
            db.execute(
                "ALTER TABLE memories ADD COLUMN requested_duration REAL NOT NULL DEFAULT 17"
            )
        db.execute(
            "UPDATE memories SET status='failed', message='Service restarted while this job was active.', error='interrupted' WHERE status='processing'"
        )


def discover_brush() -> dict[str, Any]:
    """Find Brush and verify supported options against its actual --help output."""
    global _brush_info
    if _brush_info is not None:
        return _brush_info
    candidates: list[str] = []
    configured = os.environ.get("BRUSH_EXE")
    if configured:
        candidates.append(configured)
    from shutil import which

    for name in ("brush_app.exe", "brush.exe", "brush_app"):
        found = which(name)
        if found:
            candidates.append(found)
    candidates.extend(
        [
            str(
                Path.home()
                / "Downloads"
                / "brush-app-x86_64-pc-windows-msvc"
                / "brush_app.exe"
            ),
            str(Path.home() / "Downloads" / "brush_app.exe"),
            str(Path("C:/Program Files/Brush/brush_app.exe")),
        ]
    )
    exe = next(
        (
            Path(c).expanduser().resolve()
            for c in candidates
            if Path(c).expanduser().is_file()
        ),
        None,
    )
    if exe is None:
        _brush_info = {
            "available": False,
            "executable": None,
            "version": None,
            "help": "",
            "supported_options": [],
            "missing_options": [
                "--total-steps",
                "--max-resolution",
                "--sh-degree",
                "--max-splats",
                "--growth-stop-iter",
                "--export-every",
                "--export-path",
                "--export-name",
            ],
        }
        return _brush_info
    try:
        result = subprocess.run(
            [str(exe), "--help"],
            cwd=exe.parent,
            capture_output=True,
            text=True,
            timeout=20,
            errors="replace",
        )
        help_text = (result.stdout or "") + "\n" + (result.stderr or "")
        if result.returncode != 0:
            raise RuntimeError(
                f"Brush --help exited with {result.returncode}: {help_text[-500:]}"
            )
        options = sorted(set(re.findall(r"--[a-z][a-z0-9-]*", help_text)))
        required = [
            "--total-steps",
            "--max-resolution",
            "--sh-degree",
            "--max-splats",
            "--growth-stop-iter",
            "--export-every",
            "--export-path",
            "--export-name",
        ]
        version = subprocess.run(
            [str(exe), "--version"],
            cwd=exe.parent,
            capture_output=True,
            text=True,
            timeout=10,
            errors="replace",
        )
        _brush_info = {
            "available": not [o for o in required if o not in options],
            "executable": str(exe),
            "version": (version.stdout or version.stderr).strip(),
            "help": help_text,
            "supported_options": options,
            "missing_options": [o for o in required if o not in options],
        }
    except Exception as exc:
        _brush_info = {
            "available": False,
            "executable": str(exe),
            "version": None,
            "help": "",
            "supported_options": [],
            "missing_options": [],
            "error": str(exc),
        }
    return _brush_info


def memory_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = {key: row[key] for key in row.keys()}
    result.pop("scene_file", None)
    result.pop("camera_file", None)
    result["items"] = json.loads(result["items"])
    result["metrics"] = json.loads(result["metrics"])
    result["activity"] = json.loads(result.get("activity") or "{}")
    if result["status"] == "processing":
        from backend.progress import enrich

        enrich(result, memory_dir(result["id"]) / "worker.log")
    return result


def get_memory(memory_id: str) -> sqlite3.Row:
    with connect() as db:
        row = db.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Memory not found")
    return row


def patch_memory(memory_id: str, **values: Any) -> None:
    values["updated_at"] = now()
    assignments = ",".join(f"{key}=?" for key in values)
    with connect() as db:
        db.execute(
            f"UPDATE memories SET {assignments} WHERE id=?",
            (*values.values(), memory_id),
        )


def emit(memory_id: str, **event: Any) -> None:
    with connect() as db:
        event["updated_at"] = now()
        if "stage" in event or "activity" in event:
            row = db.execute(
                "SELECT activity,stage FROM memories WHERE id=?", (memory_id,)
            ).fetchone()
            if not row:
                raise SystemExit(1)
            activity = json.loads(row["activity"] or "{}")
            activity.setdefault("started", event["updated_at"])
            if event.get("stage", row["stage"]) != row["stage"]:
                activity = {
                    "started": activity["started"],
                    "since": event["updated_at"],
                }
            activity.update(event.get("activity", {}))
            event["activity"] = json.dumps(activity)
        keys = ",".join(f"{k}=?" for k in event)
        if not db.execute(
            f"UPDATE memories SET {keys} WHERE id=? AND status='processing'",
            (*event.values(), memory_id),
        ).rowcount:
            raise SystemExit(1)
    print(json.dumps({"memory_id": memory_id, **event}), flush=True)


def memory_dir(memory_id: str) -> Path:
    path = (DATA / "memories" / memory_id).resolve()
    if path.parent != (DATA / "memories").resolve():
        raise HTTPException(400, "Invalid memory id")
    return path


def schedule(mid):
    _executor.submit(_run_job, mid)


def _run_job(mid):
    try:
        with _lock:
            with connect() as db:
                if not db.execute(
                    "UPDATE memories SET status='processing' WHERE id=? AND status='queued'",
                    (mid,),
                ).rowcount:
                    return
            with (memory_dir(mid) / "worker.log").open("wb") as log:
                proc = subprocess.Popen(
                    [sys.executable, "-X", "utf8", "-m", "backend.worker", mid],
                    cwd=ROOT,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=os.name != "nt",
                )
                _processes[mid] = proc
        while True:
            try:
                code = proc.wait(timeout=5)
                break
            except subprocess.TimeoutExpired:
                try:
                    from backend.progress import describe

                    print(describe(memory_dict(get_memory(mid)), STAGES), flush=True)
                except (OSError, sqlite3.Error, HTTPException, ValueError):
                    # A reporting failure must never detach the running worker.
                    continue
        error = f"Worker exited with code {code}. Check worker.log."
    except Exception as e:
        error = str(e)
    finally:
        with _lock:
            _processes.pop(mid, None)
    with connect() as db:
        db.execute(
            "UPDATE memories SET status='failed',error=? WHERE id=? AND status='processing'",
            (error, mid),
        )


def cancel(mid):
    with _lock:
        row = get_memory(mid)
        proc = _processes.get(mid)
        if row["status"] in ("queued", "processing"):
            patch_memory(mid, status="cancelled", progress=None, message="Cancelled")
        if proc and proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True
                )
            else:
                import signal

                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=15)


def cleanup(mid):
    with _lock:
        cancel(mid)
        from backend.cloud import purge

        purge(mid)
        folder = memory_dir(mid)
        if folder.exists():
            shutil.rmtree(folder)
        with connect() as db:
            db.execute("DELETE FROM transfers WHERE memory=?", (mid,))
            db.execute("DELETE FROM pending WHERE mid=?", (mid,))
            db.execute("DELETE FROM links WHERE memory=?", (mid,))
            db.execute("DELETE FROM memories WHERE id=?", (mid,))


def recover_queue():
    with connect() as db:
        for row in db.execute(
            "SELECT id FROM memories WHERE status='queued' ORDER BY updated_at"
        ):
            schedule(row["id"])
