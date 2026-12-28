"""Guest-only HTTP API. No admin routes and no access to local credentials."""

import base64
import gzip
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ASSETS = Path(__file__).parent / "public"
FORMATS = set("jpeg jpg png webp heic heif mp4 webm mov avi m4v mkv 3gp mts".split())


def reply(status, body):
    return {
        "statusCode": status,
        "body": json.dumps(body),
        "headers": {
            "content-type": "application/json",
            "cache-control": "no-store",
            "referrer-policy": "no-referrer",
        },
    }


def deny(status, reason):
    return reply(status, {"detail": reason})


def asset(path):
    if path in ("/", "/viewer", "/signin", "/signup"):
        path = "/index.html"
    if not re.fullmatch(
        r"/(?:index\.html|assets/[a-zA-Z0-9_.-]+\.(?:js|css|woff2?))", path
    ):
        return deny(404, "Unknown page")
    file = ASSETS / path[1:]
    if not file.is_file():
        return deny(404, "Asset missing")
    headers = {
        "content-type": {
            ".js": "text/javascript",
            ".css": "text/css",
            ".html": "text/html",
            ".woff": "font/woff",
            ".woff2": "font/woff2",
        }[file.suffix],
        "referrer-policy": "no-referrer",
        "x-content-type-options": "nosniff",
        "cache-control": "no-store"
        if file.suffix == ".html"
        else "public,max-age=86400",
        "content-security-policy": "frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
    }
    raw = file.read_bytes()
    if file.suffix in (".js", ".css"):
        raw = gzip.compress(raw, compresslevel=3)
        headers["content-encoding"] = "gzip"
    return {
        "statusCode": 200,
        "headers": headers,
        "body": base64.b64encode(raw).decode(),
        "isBase64Encoded": True,
    }


def handler(event, context):
    try:
        return route(event)
    except (ValueError, TypeError, KeyError, AttributeError):
        return deny(400, "Invalid request")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return deny(409, "Invite quota reached or request already completed")
        return deny(503, "Cloud service unavailable. Retry shortly.")


def route(event):
    path = event["rawPath"]
    method = event["requestContext"]["http"]["method"]
    if not path.startswith("/api/"):
        return asset(path) if method == "GET" else deny(405, "GET only")
    match = re.fullmatch(
        r"/api/memories/([0-9a-f]{32})/([a-z]+)(?:/([a-z0-9.]+))?", path
    )
    if not match:
        return deny(404, "Unknown route")
    mid, action, key = match.groups()
    token = event.get("headers", {}).get("authorization", "")
    if not token.startswith("Bearer ") or len(token) < 39:
        return deny(403, "Invitation required")
    digest = hashlib.sha256(token[7:].encode()).hexdigest()
    table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
    now = int(time.time())
    role = "add" if method == "POST" else "view"
    roles = ["add", "view"] if action == "invite" and method == "GET" else [role]
    for role in roles:
        pk = mid + "#" + role
        link = table.get_item(Key={"pk": pk}, ConsistentRead=True).get("Item", {})
        if link.get("expires", 0) > now and hmac.compare_digest(link["hash"], digest):
            break
    else:
        return deny(403, "Invalid, expired or revoked link")
    if method == "GET" and action == "invite":
        return reply(
            200,
            {k: link.get(k, "") for k in ("name", "stage", "status", "credits")}
            | {"cloud": True},
        )
    bucket = os.environ["BUCKET"]
    s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
    if method == "GET" and role == "view":
        obj = link.get("files", {}).get(
            "source/" + key if action == "source" and key else action
        )
        if not obj:
            return deny(404, "No published media")
        signed = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": obj},
            ExpiresIn=min(120, int(link["expires"]) - now),
        )
        return reply(200, {"url": signed})
    if method != "POST" or role != "add":
        return deny(403, "Permission denied")
    raw = event.get("body") or "{}"
    if len(raw) > 4096:
        return deny(413, "Metadata only")
    body = json.loads(base64.b64decode(raw) if event.get("isBase64Encoded") else raw)
    if action == "ticket":
        size = body["size"]
        name = body["name"]
        author = body["author"].strip()
        suffix = Path(name).suffix[1:].lower()
        if (
            type(size) != int
            or not 0 < size <= 256 * 1024**2
            or not 1 <= len(author) <= 60
            or len(name) > 240
            or suffix not in FORMATS
        ):
            return deny(400, "Use supported media up to 256 MiB and enter a name")
        table.update_item(
            Key={"pk": pk},
            UpdateExpression="SET #r = #r - :n",
            ConditionExpression="#r>=:n AND #h=:h",
            ExpressionAttributeNames={"#h": "hash", "#r": "remaining"},
            ExpressionAttributeValues={":n": size, ":h": digest},
        )
        key = uuid.uuid4().hex + "." + suffix
        expires = min(int(link["expires"]), now + 300)
        table.put_item(
            Item=dict(
                pk=mid + "#" + key,
                owner=digest,
                author=author,
                name=name,
                size=size,
                expires=min(int(link["expires"]), now + 900),
            )
        )
        url = s3.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": bucket,
                "Key": f"snow/{mid}/incoming/{key}",
                "ContentLength": size,
                "IfNoneMatch": "*",
            },
            ExpiresIn=expires - now,
        )
        return reply(200, dict(key=key, url=url, method="PUT"))
    if action == "finish" and key:
        record = table.get_item(Key={"pk": mid + "#" + key}, ConsistentRead=True).get(
            "Item", {}
        )
        if (
            record.get("owner") != digest
            or record.get("expires", 0) <= now
            or record.get("sent")
        ):
            return deny(409, "Expired or already received")
        obj = s3.head_object(Bucket=bucket, Key=f"snow/{mid}/incoming/{key}")
        if obj["ContentLength"] != record["size"]:
            return deny(409, "Upload incomplete")
        data = dict(
            mid=mid,
            key=key,
            name=record["name"],
            author=record["author"],
            size=int(record["size"]),
        )
        sqs = boto3.client("sqs")
        for queue in dict.fromkeys(filter(None, [os.environ.get("QUEUE"), os.environ.get("CLOUD_QUEUE")])):
            sqs.send_message(QueueUrl=queue, MessageBody=json.dumps(data))
        table.update_item(
            Key={"pk": record["pk"]},
            UpdateExpression="SET sent=:s",
            ExpressionAttributeValues={":s": True},
        )
        return reply(202, {"queued": True})
    if action == "transfer":
        percent = body.get("percent")
        if percent is not None and (type(percent) != int or not 0 <= percent <= 100):
            return deny(400, "Invalid percentage")
        table.update_item(
            Key={"pk": pk},
            UpdateExpression="SET #transfer=:v",
            ConditionExpression="#h=:h",
            ExpressionAttributeNames={"#h": "hash", "#transfer": "transfer"},
            ExpressionAttributeValues={
                ":h": digest,
                ":v": dict(
                    author=str(body.get("author", ""))[:60], percent=percent, stamp=now
                )
            },
        )
        return reply(200, {})
    return deny(404, "Unknown route")
