"""AWS Batch entry point. Reuses backend.worker and mirrors measured events to DynamoDB."""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path
from decimal import Decimal

import boto3

from backend import jobs, worker


def main() -> int:
    memory_id = os.environ["MEMORY_ID"]
    table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
    key = {"pk": f"memory#{memory_id}"}
    record = table.get_item(Key=key, ConsistentRead=True).get("Item")
    if not record or record.get("status") not in {"queued", "processing"}:
        raise RuntimeError("Memory is missing or no longer queued")
    jobs.init_db()
    data_root = jobs.memory_dir(memory_id)
    video_dir = data_root / "videos"
    video_dir.mkdir(parents=True, exist_ok=True)
    items = record.get("items", [])
    s3 = boto3.client("s3")
    for item in items:
        file_name = Path(item["file"]).name
        item["file"] = file_name
        s3.download_file(os.environ["BUCKET"], item["s3_key"], str(video_dir / file_name))
    with jobs.connect() as db:
        db.execute(
            "INSERT OR REPLACE INTO memories(id,name,quality,status,stage,progress,message,created_at,updated_at,video_count,start_seconds,requested_duration,items,description,event_date,metrics,activity) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (memory_id, record["name"], record.get("quality", "preview"), "processing",
             "upload", None, "Waiting for AWS Batch worker", record["created_at"],
             record.get("updated_at", record["created_at"]), len(items),
             float(record.get("start_seconds", 0)), float(record.get("requested_duration", 17)),
             json.dumps(items, default=_json_number), record.get("description", ""), record.get("event_date", ""),
             json.dumps(record.get("metrics", {}), default=_json_number), "{}"),
        )
    original_emit = jobs.emit

    def emit(mid: str, **event):
        current = table.get_item(Key=key, ConsistentRead=True).get("Item", {})
        if current.get("status") == "cancelled":
            raise SystemExit(0)
        original_emit(mid, **event)
        allowed = {
            "status", "stage", "progress", "message", "error", "items",
            "metrics", "activity", "updated_at", "scene_file", "camera_file",
        }
        values = {k: v for k, v in event.items() if k in allowed}
        for name in ("items", "metrics", "activity"):
            if isinstance(values.get(name), str):
                values[name] = json.loads(values[name])
        update = "SET " + ",".join(f"#{n}=:{n}" for n in values)
        names = {f"#{n}": n for n in values}
        params = {f":{n}": _ddb(v) for n, v in values.items()}
        table.update_item(Key=key, UpdateExpression=update,
                          ExpressionAttributeNames=names,
                          ExpressionAttributeValues=params)

    jobs.emit = emit
    try:
        code = worker.run(memory_id)
        fresh = table.get_item(Key=key, ConsistentRead=True).get("Item", {})
        if code == 0 and fresh.get("status") == "completed":
            scene = Path(fresh["scene_file"])
            run_dir = scene.parent
            scene_key = f"snow/{memory_id}/{run_dir.name}/scene.ply"
            camera_key = f"snow/{memory_id}/{run_dir.name}/cameras.json"
            cover_key = f"snow/{memory_id}/{run_dir.name}/cover.jpg"
            table.update_item(Key=key,
                UpdateExpression="SET scene_key=:s,camera_key=:c,cover_key=:v REMOVE scene_file,camera_file",
                ExpressionAttributeValues={":s": scene_key, ":c": camera_key, ":v": cover_key})
            files = {"scene": scene_key, "cameras": camera_key}
            files.update({f"source/{item['id']}": item["s3_key"] for item in fresh.get("items", []) if item.get("s3_key")})
            for role in ("add", "view"):
                try:
                    table.update_item(Key={"pk": f"{memory_id}#{role}"},
                        UpdateExpression="SET #n=:n,#s=:s,#g=:g,#f=:f",
                        ConditionExpression="attribute_exists(#h)",
                        ExpressionAttributeNames={"#n": "name", "#s": "status", "#g": "stage", "#f": "files", "#h": "hash"},
                        ExpressionAttributeValues={":n": record["name"], ":s": "completed", ":g": "ready", ":f": files})
                except Exception as exc:
                    if exc.__class__.__name__ != "ConditionalCheckFailedException":
                        raise
        return code
    except Exception as exc:
        traceback.print_exc()
        table.update_item(
            Key=key,
            UpdateExpression="SET #s=:s,#m=:m,#e=:e REMOVE #p",
            ExpressionAttributeNames={"#s": "status", "#m": "message", "#e": "error", "#p": "progress"},
            ExpressionAttributeValues={":s": "failed", ":m": "Reconstruction failed", ":e": str(exc)[-600:]},
        )
        return 1
    finally:
        jobs.emit = original_emit


def _json_number(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def _ddb(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: _ddb(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_ddb(item) for item in value]
    return value


if __name__ == "__main__":
    raise SystemExit(main())
