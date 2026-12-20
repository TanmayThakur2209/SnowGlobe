"""Cognito-authorized organizer API for the cloud deployment."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
import uuid
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

REGION = os.environ["AWS_REGION"]
TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE"])
S3 = boto3.client("s3")
SQS = boto3.client("sqs")
BATCH = boto3.client("batch")
BUCKET = os.environ["BUCKET"]
QUEUE_URL = os.environ["QUEUE"]
JOB_QUEUE = os.environ.get("BATCH_QUEUE", "")
JOB_DEFINITION = os.environ.get("BATCH_JOB_DEFINITION", "")
GUEST_ORIGIN = os.environ["GUEST_ORIGIN"].rstrip("/")


def response(status: int, value=None):
    return {"statusCode": status, "headers": {"content-type": "application/json", "cache-control": "no-store", "referrer-policy": "no-referrer"}, "body": "" if value is None else json.dumps(value, default=_json)}


def _json(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return str(value)


def _ddb(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: _ddb(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_ddb(item) for item in value]
    return value


def handler(event, context):
    try:
        return route(event)
    except PermissionError as exc:
        return response(403, {"detail": str(exc)})
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        return response(400, {"detail": str(exc) or "Invalid request"})
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code == "ConditionalCheckFailedException":
            return response(409, {"detail": "This memory changed or already has a queued reconstruction."})
        print(json.dumps({"aws_error": code, "request_id": event.get("requestContext", {}).get("requestId")}))
        return response(503, {"detail": "Cloud service temporarily unavailable."})


def route(event):
    path = event.get("rawPath", "")
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    if path == "/api/org/config" and method == "GET":
        return response(200, {"region": REGION, "pool_id": os.environ["USER_POOL_ID"], "client_id": os.environ["USER_POOL_CLIENT"], "domain": os.environ["AUTH_DOMAIN"], "guest": GUEST_ORIGIN})
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    owner = claims.get("sub")
    if not owner:
        return response(401, {"detail": "Sign in is required."})
    route_path = path.removeprefix("/api/org")
    if route_path == "/api/capabilities" and method == "GET":
        return response(200, {"cloud": True, "guest": GUEST_ORIGIN, "stage": "upload", "status": "ready", "name": "SnowGlobe"})
    if route_path == "/api/memories" and method == "GET":
        from boto3.dynamodb.conditions import Key
        rows, start = [], None
        while True:
            args = {"IndexName": "OwnerIndex", "KeyConditionExpression": Key("owner").eq(owner) & Key("pk").begins_with("memory#")}
            if start:
                args["ExclusiveStartKey"] = start
            page = TABLE.query(**args)
            for item in page.get("Items", []):
                _sync_batch(item)
            current_rows = []
            for item in page.get("Items", []):
                current = TABLE.get_item(Key={"pk": item["pk"]}, ConsistentRead=True).get("Item")
                if current and current.get("owner") == owner:
                    current_rows.append(current)
            rows.extend(_public(row) for row in current_rows)
            start = page.get("LastEvaluatedKey")
            if not start:
                break
        return response(200, sorted(rows, key=lambda x: x.get("created_at", ""), reverse=True))
    if route_path == "/api/memories" and method == "POST":
        body = _body(event)
        name = str(body.get("name", "")).strip()
        if not 1 <= len(name) <= 120:
            raise ValueError("Enter an event title of 1–120 characters.")
        mid = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        row = {"pk": f"memory#{mid}", "id": mid, "owner": owner, "name": name,
               "description": str(body.get("description", ""))[:500],
               "event_date": str(body.get("event_date", ""))[:10], "quality": "preview",
               "status": "uploaded", "stage": "upload", "progress": None,
               "message": "Add photos or videos to begin.", "created_at": now, "updated_at": now,
               "items": [], "metrics": {}, "activity": {}, "attempt": 0,
               "start_seconds": 0, "requested_duration": 17, "video_count": 0}
        TABLE.put_item(Item=row, ConditionExpression="attribute_not_exists(pk)")
        return response(201, _public(row))
    match = re.fullmatch(r"/api/memories/([0-9a-f]{32})(?:/(.*))?", route_path)
    if not match:
        return response(404, {"detail": "Unknown route"})
    mid, tail = match.groups()
    row = _memory(mid, owner)
    action = (tail or "").split("/", 1)[0]
    extra = (tail or "")[len(action):].lstrip("/")
    if not action and method == "GET":
        _sync_batch(row)
        row = TABLE.get_item(Key={"pk": row["pk"]}, ConsistentRead=True)["Item"]
        return response(200, _public(row))
    if not action and method == "DELETE":
        _delete(row)
        return response(204)
    if action == "status" and method == "GET":
        _sync_batch(row)
        row = TABLE.get_item(Key={"pk": row["pk"]}, ConsistentRead=True)["Item"]
        return response(200, {k: _public(row).get(k) for k in ("id", "status", "stage", "progress", "message", "error", "updated_at", "activity")})
    if action == "scene" and method == "GET":
        return _signed(row, "scene_key")
    if action == "download" and method == "GET":
        return _signed(row, "scene_key")
    if action == "cameras" and method == "GET":
        return _signed(row, "camera_key")
    if action == "cover" and method == "GET":
        return _signed(row, "cover_key")
    if action == "source" and method == "GET":
        item = next((i for i in row.get("items", []) if i.get("id") == extra), None)
        if not item:
            return response(404, {"detail": "Source not found"})
        return response(200, {"url": _presign(item["s3_key"])})
    if action == "invite" and method == "GET":
        return response(200, {"name": row["name"], "status": row["status"], "stage": row["stage"], "cloud": True})
    if action == "ticket" and method == "POST":
        return _ticket(mid, _body(event))
    if action == "finish" and extra and method == "POST":
        return _finish(mid, extra, _body(event))
    if action == "transfer" and method == "POST":
        return response(200, {"ok": True})
    if action == "links" and method == "POST":
        return _link(row, extra, event)
    if action == "analyze" and method == "POST":
        return response(200, _public(row))
    if action == "process" and method == "POST":
        return _process(row, _body(event))
    if action == "cancel" and method == "POST":
        return _cancel(row)
    if action == "republish" and method == "POST":
        return response(409, {"detail": "Cloud scenes are published by the Batch worker."})
    return response(404, {"detail": "Unknown route"})


def _body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64
        raw = base64.b64decode(raw).decode()
    return json.loads(raw)


def _memory(mid, owner):
    row = TABLE.get_item(Key={"pk": f"memory#{mid}"}, ConsistentRead=True).get("Item")
    if not row:
        raise ValueError("Memory not found")
    if row.get("owner") != owner:
        raise PermissionError("You do not have access to this memory.")
    return row


def _public(row):
    return {k: row.get(k) for k in ("id", "name", "description", "event_date", "quality", "status", "stage", "progress", "message", "error", "created_at", "updated_at", "items", "metrics", "activity", "start_seconds", "requested_duration", "video_count", "transfers")} | {"id": row["id"]}


def _ticket(mid, body):
    name, author, size = str(body.get("name", "")), str(body.get("author", "Organizer")).strip(), body.get("size")
    suffix = Path(name).suffix.lower()
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".3gp"}
    if suffix not in allowed or type(size) is not int or not 0 < size <= 256 * 1024**2 or not 1 <= len(author) <= 60:
        raise ValueError("Use supported media up to 256 MiB and enter a contributor name.")
    current = TABLE.get_item(Key={"pk": f"memory#{mid}"}, ConsistentRead=True).get("Item", {})
    if len(current.get("items", [])) >= 40:
        return response(413, {"detail": "This memory has reached the 40-file demo limit."})
    key = uuid.uuid4().hex + suffix
    s3key = f"snow/{mid}/incoming/{key}"
    TABLE.update_item(Key={"pk": f"memory#{mid}"}, UpdateExpression="ADD upload_bytes :size",
        ConditionExpression="attribute_exists(pk) AND (attribute_not_exists(upload_bytes) OR upload_bytes <= :remaining)",
        ExpressionAttributeValues={":size": size, ":remaining": 1024**3 - size})
    TABLE.put_item(Item={"pk": f"memory#{mid}#upload#{key}", "name": name, "author": author, "size": size, "created": int(time.time()), "expires": int(time.time()) + 900})
    return response(200, {"url": _presign_put(s3key, size), "method": "PUT", "key": key})


def _presign_put(key, size):
    return S3.generate_presigned_url("put_object", Params={"Bucket": BUCKET, "Key": key, "ContentLength": size, "IfNoneMatch": "*"}, ExpiresIn=300)


def _finish(mid, key, body):
    pk = f"memory#{mid}#upload#{key}"
    item = TABLE.get_item(Key={"pk": pk}, ConsistentRead=True).get("Item")
    if not item or item.get("expires", 0) < int(time.time()):
        return response(409, {"detail": "Upload ticket expired."})
    s3key = f"snow/{mid}/incoming/{key}"
    head = S3.head_object(Bucket=BUCKET, Key=s3key)
    if head["ContentLength"] != item["size"]:
        return response(409, {"detail": "Upload is incomplete."})
    SQS.send_message(QueueUrl=QUEUE_URL, MessageBody=json.dumps({"mid": mid, "key": key, "s3_key": s3key, "name": item["name"], "author": item["author"], "size": item["size"]}, default=_json))
    return response(202, {"queued": True})


def _link(row, tail, event):
    role = tail.split("?", 1)[0]
    if role not in ("add", "view"):
        return response(404, {"detail": "Unknown share role"})
    query = event.get("queryStringParameters") or {}
    hours = int(query.get("hours", "24"))
    if hours == 0:
        TABLE.delete_item(Key={"pk": f"{row['id']}#{role}"})
        return response(200, {"revoked": True})
    if not 1 <= hours <= 168:
        raise ValueError("Choose an expiry from 1 to 168 hours.")
    if role == "view" and row.get("status") != "completed":
        return response(409, {"detail": "A viewing link is available after the scene is ready."})
    token = secrets.token_urlsafe(32)
    expires = int(time.time()) + hours * 3600
    files = {"scene": row.get("scene_key"), "cameras": row.get("camera_key")}
    files.update({f"source/{i['id']}": i["s3_key"] for i in row.get("items", []) if i.get("s3_key")})
    TABLE.put_item(Item={"pk": f"{row['id']}#{role}", "hash": hashlib.sha256(token.encode()).hexdigest(), "expires": expires, "name": row["name"], "stage": row["stage"], "status": row["status"], "remaining": 1024**3, "files": files})
    return response(200, {"token": token})


def _process(row, body):
    if not JOB_QUEUE or not JOB_DEFINITION:
        return response(503, {"detail": "GPU reconstruction is currently unavailable because the AWS GPU quota is 0 vCPUs. Your uploaded files remain safely stored; no GPU job was submitted. Processing can be enabled after quota approval."})
    if not row.get("items"):
        return response(409, {"detail": "Upload at least one video or photograph first."})
    quality = body.get("quality", row.get("quality", "preview"))
    if quality not in {"preview", "balanced", "high"}:
        raise ValueError("Unknown reconstruction quality.")
    start = float(body.get("start_seconds", row.get("start_seconds", 0)))
    duration = float(body.get("duration_seconds", row.get("requested_duration", 17)))
    if not 0 <= start <= 3600 or not 1 <= duration <= 30:
        raise ValueError("Use a start time from 0–3600 seconds and a clip length from 1–30 seconds.")
    offsets = body.get("offsets", {})
    items = [{**item, "manual": offsets.get(item.get("id"))} if item.get("kind") == "video" and item.get("id") in offsets else item for item in row.get("items", [])]
    attempt = int(row.get("attempt", 0)) + 1
    now = datetime.now(timezone.utc).isoformat()
    TABLE.update_item(Key={"pk": row["pk"]},
        UpdateExpression="SET #s=:q,#g=:g,#m=:m,#u=:u,attempt=:a,quality=:quality,start_seconds=:start,requested_duration=:duration,#i=:items REMOVE #p,#e,batch_job_id",
        ConditionExpression="#s <> :queued AND #s <> :processing",
        ExpressionAttributeNames={"#s": "status", "#g": "stage", "#m": "message", "#u": "updated_at", "#p": "progress", "#e": "error", "#i": "items"},
        ExpressionAttributeValues={":q": "queued", ":g": "upload", ":m": "Queued for GPU reconstruction", ":u": now, ":a": attempt, ":quality": quality, ":start": Decimal(str(start)), ":duration": Decimal(str(duration)), ":items": _ddb(items), ":queued": "queued", ":processing": "processing"})
    try:
        response_job = BATCH.submit_job(jobName=f"snow-{row['id']}-{attempt}", jobQueue=JOB_QUEUE, jobDefinition=JOB_DEFINITION,
            parameters={"memoryId": row["id"]},
            containerOverrides={"environment": [{"name": "MEMORY_ID", "value": row["id"]}]})
    except Exception as exc:
        TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET #s=:s,#m=:m,#e=:e",
            ExpressionAttributeNames={"#s": "status", "#m": "message", "#e": "error"},
            ExpressionAttributeValues={":s": "failed", ":m": "Unable to submit AWS Batch job", ":e": str(exc)[:500]})
        raise
    TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET batch_job_id=:job", ExpressionAttributeValues={":job": response_job["jobId"]})
    return response(202, _public(TABLE.get_item(Key={"pk": row["pk"]}, ConsistentRead=True)["Item"]))


def _cancel(row):
    _sync_batch(row)
    row = TABLE.get_item(Key={"pk": row["pk"]}, ConsistentRead=True).get("Item", row)
    if row.get("status") not in {"queued", "processing"}:
        return response(409, {"detail": "This reconstruction is no longer running."})
    job_id = row.get("batch_job_id")
    if job_id:
        BATCH.terminate_job(jobId=job_id, reason="Cancelled by memory owner")
    TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET #s=:s,#m=:m,#u=:u REMOVE #p", ExpressionAttributeNames={"#s": "status", "#m": "message", "#u": "updated_at", "#p": "progress"}, ExpressionAttributeValues={":s": "cancelled", ":m": "Cancelled by organizer", ":u": datetime.now(timezone.utc).isoformat()})
    return response(200, {"cancelled": True})


def _sync_batch(row):
    job_id = row.get("batch_job_id")
    if not job_id or row.get("status") not in {"queued", "processing"}:
        return
    jobs = BATCH.describe_jobs(jobs=[job_id]).get("jobs", [])
    if not jobs:
        return
    job = jobs[0]
    state = job.get("status")
    now = datetime.now(timezone.utc).isoformat()
    if state in {"SUBMITTED", "PENDING", "RUNNABLE"}:
        message = "Waiting for GPU capacity" if state == "RUNNABLE" else "Queued for AWS Batch"
        if message != row.get("message"):
            TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET #m=:m,#u=:u",
                ExpressionAttributeNames={"#m": "message", "#u": "updated_at"},
                ExpressionAttributeValues={":m": message, ":u": now})
    elif state == "STARTING" and row.get("stage") == "upload":
        TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET #s=:s,#m=:m,#u=:u",
            ExpressionAttributeNames={"#s": "status", "#m": "message", "#u": "updated_at"},
            ExpressionAttributeValues={":s": "processing", ":m": "Starting reconstruction container", ":u": now})
    elif state == "FAILED":
        reason = job.get("statusReason", "AWS Batch job failed before reporting a result")[:500]
        TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET #s=:s,#m=:m,#e=:e,#u=:u REMOVE #p",
            ExpressionAttributeNames={"#s": "status", "#m": "message", "#e": "error", "#u": "updated_at", "#p": "progress"},
            ExpressionAttributeValues={":s": "failed", ":m": "AWS Batch reconstruction failed", ":e": reason, ":u": now})
    elif state == "SUCCEEDED" and row.get("status") != "completed":
        TABLE.update_item(Key={"pk": row["pk"]}, UpdateExpression="SET #s=:s,#m=:m,#e=:e,#u=:u REMOVE #p",
            ExpressionAttributeNames={"#s": "status", "#m": "message", "#e": "error", "#u": "updated_at", "#p": "progress"},
            ExpressionAttributeValues={":s": "failed", ":m": "Batch exited before a scene was recorded", ":e": "Scene export state was not persisted by the worker.", ":u": now})


def _signed(row, field):
    key = row.get(field)
    if not key:
        return response(409, {"detail": "This media is not ready."})
    if field == "cover_key":
        return {"statusCode": 302, "headers": {"Location": _presign(key), "cache-control": "private,max-age=60"}, "body": ""}
    return response(200, {"url": _presign(key)})


def _presign(key):
    return S3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=120)


def _delete(row):
    if row.get("batch_job_id") and row.get("status") in {"queued", "processing"}:
        BATCH.terminate_job(jobId=row["batch_job_id"], reason="Memory deleted")
    paginator = S3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix=f"snow/{row['id']}/"):
        objects = page.get("Contents", [])
        if objects:
            S3.delete_objects(Bucket=BUCKET, Delete={"Objects": [{"Key": obj["Key"]} for obj in objects]})
    start = None
    while True:
        args = {"FilterExpression": "begins_with(pk, :prefix)", "ExpressionAttributeValues": {":prefix": f"{row['id']}#"}}
        if start:
            args["ExclusiveStartKey"] = start
        page = TABLE.scan(**args)
        for item in page.get("Items", []):
            TABLE.delete_item(Key={"pk": item["pk"]})
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    TABLE.delete_item(Key={"pk": row["pk"]})
