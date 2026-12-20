"""Opt-in bridge. Only the organizer can start a reconstruction."""

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from fastapi import HTTPException

from backend import cloud, jobs

TABLE = os.getenv("SNOWGLOBE_TABLE")
QUEUE = os.getenv("SNOWGLOBE_QUEUE")
log = logging.getLogger("uvicorn.error")


def table():
    import boto3

    return boto3.resource("dynamodb").Table(TABLE)


def share(mid, role, digest, expires):
    if not TABLE:
        return
    pk = mid + "#" + role
    if not expires:
        table().delete_item(Key={"pk": pk})
        return
    row = jobs.get_memory(mid)
    session = dict(
        pk=pk,
        hash=digest,
        expires=int(expires),
        name=row["name"],
        status=row["status"],
        stage=row["stage"],
        credits=row["credits"],
    )
    if role == "view":
        folder = Path(row["scene_file"] or "").parent
        if not row["scene_file"] or not (folder / "scene.ply").is_file():
            raise HTTPException(409, "Finish reconstruction first")
        # Snapshot only the sources represented by the published revision.
        cameras = json.loads((folder / "cameras.json").read_text(encoding="utf8"))
        cloud.publish(mid, folder)
        prefix = f"snow/{mid}/{folder.name}/"
        files = {"download": prefix + "scene.ply", "cameras": prefix + "cameras.json"}
        for item in cameras["items"]:
            path = jobs.memory_dir(mid) / "videos" / item["file"]
            if not path.is_file():
                continue
            key = f"snow/{mid}/originals/{path.name}"
            cloud.client().upload_file(str(path), cloud.BUCKET, key)
            files["source/" + item["id"]] = key
        session["files"] = files
    else:
        session["remaining"] = 1024**3
    table().put_item(Item=session)


def ingest(data):
    from backend.main import Ticket, accept

    mid, key = data["mid"], data["key"]
    if not re.fullmatch("[a-f0-9]{32}", mid) or not re.fullmatch(
        r"[a-f0-9]{32}\.[a-z0-9]{2,5}", key
    ):
        raise ValueError("Invalid delivery")
    metadata = Ticket.model_validate(data)
    if Path(metadata.name).suffix.lower() != Path(key).suffix:
        raise ValueError("Invalid extension")
    row = jobs.memory_dict(jobs.get_memory(mid))
    if any(item["file"] == key for item in row["items"]):
        return
    if row["status"] in ("queued", "processing"):
        raise HTTPException(409, "Retry after processing")
    folder = jobs.memory_dir(mid) / "videos"
    folder.mkdir(exist_ok=True)
    path = folder / key
    cloud.receive(mid, key, path)
    if path.stat().st_size != metadata.size:
        path.unlink(missing_ok=True)
        raise ValueError("Incomplete delivery")
    accept(mid, [(path, metadata.name)], metadata.author)


def sync_sessions(store):
    from backend.main import Transfer, transfer

    with jobs.connect() as db:
        rows = db.execute(
            """SELECT m.id,m.status,m.stage FROM memories m JOIN links l ON m.id=l.memory
                            WHERE l.role='add' AND l.expires>?""",
            (time.time(),),
        ).fetchall()
    for row in rows:
        key = {"pk": row["id"] + "#add"}
        invite = store.get_item(Key=key, ConsistentRead=True).get("Item")
        if not invite:
            continue
        if (invite["stage"], invite["status"]) != (row["stage"], row["status"]):
            store.update_item(
                Key=key,
                UpdateExpression="SET #s=:s,#g=:g",
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeNames={"#s": "status", "#g": "stage"},
                ExpressionAttributeValues={":s": row["status"], ":g": row["stage"]},
            )
        latest = invite.get("transfer")
        if latest and float(latest["stamp"]) > time.time() - 8:
            transfer(row["id"], Transfer.model_validate(latest))


def run(stop):
    import boto3

    queue = boto3.client("sqs")
    store = table()
    while not stop.is_set():
        try:
            sync_sessions(store)
            messages = queue.receive_message(
                QueueUrl=QUEUE, WaitTimeSeconds=4, MaxNumberOfMessages=1
            )
            for message in messages.get("Messages", []):
                try:
                    ingest(json.loads(message["Body"]))
                except HTTPException as e:
                    if e.status_code == 409:
                        continue
                    if e.status_code not in (404, 415, 413):
                        raise
                    log.warning("Guest delivery rejected (%s)", e.status_code)
                queue.delete_message(
                    QueueUrl=QUEUE, ReceiptHandle=message["ReceiptHandle"]
                )
        except Exception as exc:
            log.warning("Cloud relay retry (%s)", type(exc).__name__)
            stop.wait(10)


def check_configuration():
    if not TABLE and not QUEUE:
        return None
    if not (
        TABLE
        and QUEUE
        and cloud.BUCKET
        and jobs.DATA != (jobs.ROOT / "backend" / "data").resolve()
        and os.getenv("SNOWGLOBE_DATA")
        and os.getenv("GUEST_ORIGIN", "").startswith("https://")
    ):
        raise RuntimeError("Incomplete cloud configuration. Check AWS_SETUP.md.")


def start():
    if not TABLE:
        return None
    stop = threading.Event()
    thread = threading.Thread(target=run, args=(stop,), daemon=True)
    thread.start()
    return stop, thread
