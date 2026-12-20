"""Idempotently attach completed guest S3 uploads to their memory record."""
import json
import os

import boto3

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE"])


def handler(event, context):
    for record in event.get("Records", []):
        upload = json.loads(record["body"])
        mid, key = upload["mid"], upload["key"]
        suffix = key.rsplit(".", 1)[-1].lower()
        item = {"id": key, "file": key, "name": upload["name"], "author": upload["author"],
                "kind": "video" if suffix in {"mp4", "mov", "m4v", "mkv", "avi", "webm", "mts", "3gp"} else "photo",
                "s3_key": upload.get("s3_key", f"snow/{mid}/incoming/{key}"), "status": "uploaded"}
        try:
            boto3.client("dynamodb").transact_write_items(TransactItems=[
                {"Put": {"TableName": os.environ["TABLE"], "Item": {"pk": {"S": f"memory#{mid}#seen#{key}"}}, "ConditionExpression": "attribute_not_exists(pk)"}},
                {"Update": {"TableName": os.environ["TABLE"], "Key": {"pk": {"S": f"memory#{mid}"}},
                    "UpdateExpression": "SET #items=list_append(if_not_exists(#items,:empty),:item), #s=:status, #g=:stage, #m=:message, #u=:updated ADD video_count :one",
                    "ConditionExpression": "attribute_exists(pk) AND (attribute_not_exists(#items) OR size(#items) < :max)",
                    "ExpressionAttributeNames": {"#items": "items", "#s": "status", "#g": "stage", "#m": "message", "#u": "updated_at"},
                    "ExpressionAttributeValues": {
                        ":empty": {"L": []}, ":item": {"L": [{"M": {k: _av(v) for k, v in item.items()}}]},
                        ":status": {"S": "uploaded"}, ":stage": {"S": "upload"},
                        ":message": {"S": "Media received. Ready for reconstruction."},
                        ":updated": {"S": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()},
                        ":one": {"N": "1" if item["kind"] == "video" else "0"},
                        ":max": {"N": "40"},
                    }}}
            ])
        except Exception as exc:
            # Duplicate messages are safely acknowledged; other errors retry to the DLQ.
            if exc.__class__.__name__ == "TransactionCanceledException":
                ddb = boto3.client("dynamodb")
                seen = ddb.get_item(TableName=os.environ["TABLE"], Key={"pk": {"S": f"memory#{mid}#seen#{key}"}}).get("Item")
                if seen:
                    continue
            raise
    return {"batchItemFailures": []}


def _av(value):
    if isinstance(value, bool):
        return {"BOOL": value}
    if isinstance(value, (int, float)):
        return {"N": str(value)}
    return {"S": str(value)}
