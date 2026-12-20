"""Optional private object store. No SDK calls in local mode."""

import os
from functools import lru_cache

BUCKET = os.getenv("SNOWGLOBE_BUCKET", "")


@lru_cache
def client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        config=Config(
            signature_version="s3v4", retries={"mode": "standard", "max_attempts": 3}
        ),
    )


def ticket(mid, key, size):
    if not BUCKET:
        return None
    return client().generate_presigned_post(
        BUCKET,
        f"snow/{mid}/incoming/{key}",
        Conditions=[["content-length-range", size, size]],
        ExpiresIn=300,
    )


def receive(mid, key, path):
    client().download_file(BUCKET, f"snow/{mid}/incoming/{key}", str(path))


def publish(mid, folder):
    if BUCKET:
        for name in ["scene.ply", "cameras.json", "cover.jpg"]:
            if not (folder / name).is_file():
                continue
            client().upload_file(
                str(folder / name), BUCKET, f"snow/{mid}/{folder.name}/{name}"
            )


def download(mid, folder):
    return client().generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": f"snow/{mid}/{folder.name}/scene.ply"},
        ExpiresIn=120,
    )


def purge(mid):
    if not BUCKET:
        return
    for page in (
        client()
        .get_paginator("list_objects_v2")
        .paginate(Bucket=BUCKET, Prefix=f"snow/{mid}/")
    ):
        for obj in page.get("Contents", []):
            client().delete_object(Bucket=BUCKET, Key=obj["Key"])
