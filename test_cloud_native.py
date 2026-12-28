"""AWS-native organizer and SQS intake contract tests; all AWS calls are mocked."""
import importlib
import json
import sys
from types import SimpleNamespace

import boto3
from moto import mock_aws


def test_cloud_owner_upload_intake_and_gpu_gate(monkeypatch):
    env = {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "ap-south-1",
        "AWS_REGION": "ap-south-1",
        "AWS_EC2_METADATA_DISABLED": "true",
        "TABLE": "CloudSessions",
        "BUCKET": "snowglobe-cloud-test",
        "QUEUE": "",
        "BATCH_QUEUE": "",
        "BATCH_JOB_DEFINITION": "",
        "GUEST_ORIGIN": "https://guest.example.test",
        "USER_POOL_ID": "ap-south-1_example",
        "USER_POOL_CLIENT": "client-id",
        "AUTH_DOMAIN": "https://login.example.test",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="ap-south-1")
        ddb.create_table(
            TableName=env["TABLE"], BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                  {"AttributeName": "owner", "AttributeType": "S"}],
            GlobalSecondaryIndexes=[{"IndexName": "OwnerIndex",
                "KeySchema": [{"AttributeName": "owner", "KeyType": "HASH"},
                              {"AttributeName": "pk", "KeyType": "RANGE"}],
                "Projection": {"ProjectionType": "ALL"}}],
        )
        s3 = boto3.client("s3", region_name="ap-south-1")
        s3.create_bucket(Bucket=env["BUCKET"], CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        queue = boto3.client("sqs", region_name="ap-south-1").create_queue(QueueName="cloud-intake")["QueueUrl"]
        monkeypatch.setenv("QUEUE", queue)
        sys.modules.pop("infra.organizer", None)
        sys.modules.pop("infra.intake", None)
        from infra import organizer, intake
        importlib.reload(organizer)
        importlib.reload(intake)

        def event(path, method="GET", body=None, owner="organizer-a"):
            return {"rawPath": path, "body": json.dumps(body) if body is not None else None,
                    "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": {"sub": owner}}}}}

        created = organizer.route(event("/api/org/api/memories", "POST", {"name": "Community evening", "event_date": "2026-12-20"}))
        assert created["statusCode"] == 201
        memory = json.loads(created["body"])
        mid = memory["id"]
        assert len(mid) == 32 and memory["status"] == "uploaded"
        assert json.loads(organizer.route(event("/api/org/api/memories"))["body"])[0]["id"] == mid
        assert organizer.handler(event(f"/api/org/api/memories/{mid}", owner="organizer-b"), None)["statusCode"] == 403

        from infra import guest
        invite = organizer.route(event(f"/api/org/api/memories/{mid}/links/add", "POST", {}))
        token = json.loads(invite["body"])["token"]
        guest_event = {"rawPath": f"/api/memories/{mid}/invite", "headers": {"authorization": f"Bearer {token}"},
                       "requestContext": {"http": {"method": "GET"}}}
        opened = guest.handler(guest_event, None)
        assert opened["statusCode"] == 200
        assert json.loads(opened["body"])["name"] == "Community evening"
        revoke = event(f"/api/org/api/memories/{mid}/links/add", "POST", {})
        revoke["queryStringParameters"] = {"hours": "0"}
        organizer.route(revoke)
        assert guest.handler(guest_event, None)["statusCode"] == 403

        ticket_response = organizer.route(event(f"/api/org/api/memories/{mid}/ticket", "POST",
                                                {"name": "phone.jpg", "author": "Guest", "size": 5}))
        ticket = json.loads(ticket_response["body"])
        assert ticket_response["statusCode"] == 200 and ticket["method"] == "PUT"
        key = ticket["key"]
        s3.put_object(Bucket=env["BUCKET"], Key=f"snow/{mid}/incoming/{key}", Body=b"photo")
        assert organizer.route(event(f"/api/org/api/memories/{mid}/finish/{key}", "POST", {}))["statusCode"] == 202
        message = boto3.client("sqs", region_name="ap-south-1").receive_message(QueueUrl=queue)["Messages"][0]["Body"]
        sqs_event = {"Records": [{"body": message}]}
        intake.handler(sqs_event, None)
        intake.handler(sqs_event, None)
        after = json.loads(organizer.route(event(f"/api/org/api/memories/{mid}"))["body"])
        assert len(after["items"]) == 1 and after["items"][0]["kind"] == "photo"
        assert after["video_count"] == 0
        assert organizer.route(event(f"/api/org/api/memories/{mid}/process", "POST", {"quality": "preview"}))["statusCode"] == 503
        calls = []
        monkeypatch.setattr(organizer, "JOB_QUEUE", "test-queue")
        monkeypatch.setattr(organizer, "JOB_DEFINITION", "test-definition")
        monkeypatch.setattr(organizer, "BATCH", SimpleNamespace(submit_job=lambda **kwargs: calls.append(kwargs) or {"jobId": "job-1"}))
        started = organizer.route(event(f"/api/org/api/memories/{mid}/process", "POST", {"quality": "preview"}))
        assert started["statusCode"] == 202 and len(calls) == 1
        assert organizer.handler(event(f"/api/org/api/memories/{mid}/process", "POST", {"quality": "preview"}), None)["statusCode"] == 409
        assert len(calls) == 1
        assert organizer.route(event("/api/org/config", owner=""))["statusCode"] == 200
        sys.modules.pop("infra.organizer", None)
        sys.modules.pop("infra.intake", None)
