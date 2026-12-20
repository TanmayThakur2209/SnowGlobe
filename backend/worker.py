from __future__ import annotations

import json
import re
import shutil
import sys
import traceback

import uuid

from backend import jobs, coverage, media, progress
from export_cameras import export as export_cameras
from geometry import reconstruct


def stage(memory_id: str, name: str, message: str) -> None:
    jobs.emit(
        memory_id,
        status="processing",
        stage=name,
        progress=None,
        message=message,
        error=None,
    )


def run(memory_id):
    # A running pre-upgrade organizer may launch a new worker before its next restart.
    with jobs.connect() as db:
        if not any(
            col[1] == "activity" for col in db.execute("PRAGMA table_info(memories)")
        ):
            db.execute("ALTER TABLE memories ADD COLUMN activity TEXT DEFAULT '{}'")
        db.execute("UPDATE memories SET activity='{}' WHERE id=?", (memory_id,))
    row = jobs.memory_dict(jobs.get_memory(memory_id))
    root = jobs.memory_dir(memory_id)
    folder = root / uuid.uuid4().hex
    items = row["items"]
    try:
        stage(memory_id, "video_validation", "Checking sources and correlating audio")
        for number, item in enumerate(items, 1):
            for field in (
                "issue",
                "registered",
                "exclusive",
                "landmarks",
                "selected",
                "weak",
                "duplicates",
            ):
                item.pop(field, None)
            item.update(media.inspect(root / "videos" / item["file"]))
            jobs.emit(
                memory_id,
                message=f"Checked {number} of {len(items)} files",
                progress=number / len(items),
            )
        jobs.emit(memory_id, message="Checking audio overlap and timing", progress=None)
        media.analyze(root, items, row["start_seconds"])
        jobs.emit(memory_id, items=json.dumps(items))
        if items:
            stage(memory_id, "frame_extraction", "Selecting sharp, distinct views")
            index = media.prepare(
                root,
                folder,
                items,
                row["start_seconds"],
                row["requested_duration"],
                800
                if row["quality"] == "preview"
                else jobs.QUALITY[row["quality"]]["max_resolution"],
                notify=lambda msg: jobs.emit(memory_id, message=msg),
            )
            (folder / "index.json").write_text(json.dumps(index))
            jobs.emit(
                memory_id,
                items=json.dumps(items),
                message=f"Selected {len(index)} views",
            )
            reconstruct(
                folder,
                lambda key, msg: stage(memory_id, key, msg),
                {i["id"]: i.get("focal35") for i in items},
            )
        report = json.loads((folder / "geometry.json").read_text())
        metrics = coverage.build(folder, index, items)
        previous = row["metrics"]
        if previous.get("registered"):
            metrics["previous"] = {
                k: previous[k] for k in ("points", "strong", "observed", "registered")
            }
        metrics["error_px"] = report["mean_reprojection_error_px"]
        summary = {k: v for k, v in metrics.items() if k != "cells"}
        jobs.emit(
            memory_id,
            items=json.dumps(items),
            message=f"{metrics['registered']} poses registered",
        )
        camera_path = folder / "cameras.json"
        export_cameras(folder / "brush", camera_path)
        path = json.loads(camera_path.read_text())
        for frame in path["frames"]:
            frame.update(index[frame["image"]])
        path.update(coverage=metrics, items=items)
        camera_path.write_text(json.dumps(path))
        shutil.copyfile(
            folder / "frames" / path["frames"][0]["image"], folder / "cover.jpg"
        )
        stage(
            memory_id,
            "gaussian_training",
            "Starting Brush training",
        )
        brush = jobs.discover_brush()
        if not brush["available"]:
            if brush.get("missing_options"):
                raise RuntimeError(
                    "Brush is unavailable or its --help output does not include the required training options. Set BRUSH_EXE to the Brush executable."
                )
            raise RuntimeError(
                brush.get("error", "Brush executable not found. Set BRUSH_EXE.")
            )
        quality = jobs.QUALITY[row["quality"]]
        export_dir = folder / "exports"
        export_dir.mkdir(exist_ok=True)
        brush_args = [
            brush["executable"],
            str(folder / "brush"),
            "--total-steps",
            str(quality["total_steps"]),
            "--max-resolution",
            str(quality["max_resolution"]),
            "--sh-degree",
            str(quality["sh_degree"]),
            "--max-splats",
            str(quality["max_splats"]),
            "--growth-stop-iter",
            str(quality["growth_stop_iter"]),
            "--export-every",
            str(quality["total_steps"]),
            "--export-path",
            str(export_dir),
            "--export-name",
            "scene.ply",
        ]
        total = quality["total_steps"]
        jobs.emit(
            memory_id,
            message="Loading registered views into Brush",
            activity={"total": total, "unit": "steps"},
        )
        for sample in progress.training(progress.terminal(brush_args, folder), total):
            jobs.emit(
                memory_id,
                progress=sample["done"] / total,
                activity=sample,
                message="Training Gaussian scene in Brush",
            )

        stage(
            memory_id,
            "scene_export",
            "Validating Gaussian export and writing this reconstruction’s camera path…",
        )
        candidates = sorted(
            export_dir.rglob("*.ply"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        valid_scene = None
        for candidate in candidates:
            header = candidate.open("rb").read(65536).decode("ascii", errors="ignore")
            if (
                "end_header" in header
                and re.search(r"property\s+\w+\s+scale_0", header)
                and re.search(r"property\s+\w+\s+rot_0", header)
            ):
                valid_scene = candidate
                break
        if valid_scene is None:
            raise RuntimeError(
                "Brush completed without exporting a Gaussian PLY with scale and rotation attributes."
            )
        sparse_candidates = [
            folder / "brush" / "sparse",
            folder / "brush" / "sparse" / "0",
        ]
        sparse_root = next(
            (
                candidate
                for candidate in sparse_candidates
                if (candidate / "cameras.bin").exists()
                or (candidate / "cameras.txt").exists()
            ),
            None,
        )
        if sparse_root is None:
            raise RuntimeError(
                "Undistorted camera model was not found for the viewer path export."
            )
        camera_path = folder / "cameras.json"

        final_scene = folder / "scene.ply"
        valid_scene.replace(final_scene)
        from backend.cloud import publish

        try:
            publish(memory_id, folder)
        except Exception:
            traceback.print_exc()
            summary["cloud_error"] = "Local scene ready. Retry private upload."

        jobs.emit(
            memory_id,
            status="completed",
            stage="ready",
            progress=1,
            message=f"Ready - {report['registered']} registered views",
            scene_file=str(final_scene),
            camera_file=str(camera_path),
            metrics=json.dumps(summary),
            error=None,
        )
        return 0
    except Exception as exc:
        traceback.print_exc()
        jobs.emit(
            memory_id,
            status="failed",
            progress=None,
            message="Reconstruction failed",
            error=str(exc)[-600:],
        )
        return 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1]))
