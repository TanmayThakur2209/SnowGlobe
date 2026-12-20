"""Isolated guest integration. All AWS requests use Moto and generated fixture bytes."""

import json
from urllib.parse import parse_qs, urlsplit

import boto3
from moto import mock_aws

from backend import cloud, jobs, relay
from infra import guest
from test_backend import photo, session  # noqa: F401


def test_guest_pipeline(session, monkeypatch):
    c, path, mid = session
    cloud.client.cache_clear()
    with mock_aws():
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        bucket = "snowglobe-mock"
        monkeypatch.setattr(cloud, "BUCKET", bucket)
        monkeypatch.setattr(relay, "TABLE", "Sessions")
        s3 = cloud.client()
        s3.create_bucket(Bucket=bucket)
        db = boto3.resource("dynamodb").create_table(
            TableName=relay.TABLE,
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[dict(AttributeName="pk", KeyType="HASH")],
            AttributeDefinitions=[dict(AttributeName="pk", AttributeType="S")],
        )
        q = boto3.client("sqs")
        queue = q.create_queue(QueueName="demo")["QueueUrl"]
        for k, v in dict(QUEUE=queue, TABLE=relay.TABLE, BUCKET=bucket).items():
            monkeypatch.setenv(k, v)

        def call(token, route, data=None, expected=200):
            event = dict(
                rawPath=path + "/" + route,
                headers={"authorization": "Bearer " + token},
                body=json.dumps(data),
                requestContext={"http": {"method": "GET" if data is None else "POST"}},
            )
            result = guest.handler(event, None)
            assert result["statusCode"] == expected, result["body"][:90]
            return json.loads(result["body"])

        add = c.post(path + "/links/add").json()["token"]
        call(add, "invite")
        call(add, "download", expected=403)
        call(add, "transfer", {"author": "Ada", "percent": 45})
        relay.sync_sessions(db)
        assert c.get("/api/memories").json()[0]["transfers"][0]["percent"] == 45
        blob = photo()
        ticket = call(
            add, "ticket", dict(author="Ada", name="check.png", size=len(blob))
        )
        sig = parse_qs(urlsplit(ticket["url"]).query)
        assert (
            "content-length" in sig["X-Amz-SignedHeaders"][0]
            and "if-none-match" in sig["X-Amz-SignedHeaders"][0]
        )
        key = ticket["key"]
        s3.put_object(Bucket=bucket, Key=f"snow/{mid}/incoming/{key}", Body=blob)
        call(add, "finish/" + key, {}, 202)
        call(add, "finish/" + key, {}, 409)
        message = json.loads(q.receive_message(QueueUrl=queue)["Messages"][0]["Body"])
        relay.ingest(message)
        relay.ingest(message)
        items = c.get(path).json()["items"]
        assert len(items) == 1 and items[0]["author"] == "Ada"
        relay.sync_sessions(db)
        assert call(add, "invite")["status"] == "uploaded"
        folder = jobs.memory_dir(mid) / "run"
        folder.mkdir()
        (folder / "scene.ply").write_bytes(b"offline-test")
        (folder / "cameras.json").write_text(json.dumps({"items": items}))
        jobs.patch_memory(
            mid, status="completed", stage="ready", scene_file=str(folder / "scene.ply")
        )
        view = c.post(path + "/links/view").json()["token"]
        call(view, "ticket", {}, 403)
        for route in ["download", "cameras", "source/" + items[0]["id"]]:
            assert "X-Amz-Signature" in call(view, route)["url"]
        call(view, "source/notpresent", expected=404)
        assert c.post(path + "/links/view?hours=0").is_success
        call(view, "download", expected=403)
        db.update_item(
            Key={"pk": mid + "#add"},
            UpdateExpression="SET expires=:t",
            ExpressionAttributeValues={":t": 1},
        )
        call(add, "invite", expected=403)
        assert c.delete(path).status_code == 204
        assert s3.list_objects_v2(Bucket=bucket)["KeyCount"] == 0
    cloud.client.cache_clear()
