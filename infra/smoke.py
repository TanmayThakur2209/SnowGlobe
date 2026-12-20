"""Run with python -m infra.smoke after staging. Intercept every request locally."""

import base64
import gzip
import hashlib
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from moto import mock_aws
from playwright.sync_api import sync_playwright
from infra import guest


@mock_aws
def smoke():
    guest.ASSETS = Path(".aws-sam/guest/public")
    os.environ.update(
        AWS_DEFAULT_REGION="us-east-1", TABLE="Sessions", BUCKET="offline-snow-test"
    )
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket=os.environ["BUCKET"])
    q = boto3.client("sqs")
    os.environ["QUEUE"] = q.create_queue(QueueName="demo")["QueueUrl"]
    table = boto3.resource("dynamodb").create_table(
        TableName="Sessions",
        BillingMode="PAY_PER_REQUEST",
        KeySchema=[dict(AttributeName="pk", KeyType="HASH")],
        AttributeDefinitions=[dict(AttributeName="pk", AttributeType="S")],
    )
    mid = "a" * 32
    token = "b" * 43
    table.put_item(
        Item=dict(
            pk=mid + "#add",
            hash=hashlib.sha256(token.encode()).hexdigest(),
            name="Offline browser test",
            status="created",
            stage="upload",
            credits="",
            remaining=1024,
            expires=int(time.time()) + 3600,
        )
    )
    origin = "https://guest.invalid"

    def handle(route):
        r = route.request
        url = urlsplit(r.url)
        if url.hostname == "guest.invalid":
            if url.path == "/api/org/config":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "region": "ap-south-1", "pool_id": "offline", "client_id": "offline",
                    "domain": "https://login.invalid", "guest": origin,
                }))
                return
            event = {
                "requestContext": {"http": {"method": r.method}},
                "rawPath": url.path,
                "headers": r.headers,
                "body": r.post_data,
            }
            res = guest.handler(event, None)
            body = res["body"]
            h = res["headers"]
            if res.get("isBase64Encoded"):
                body = base64.b64decode(body)
            if h.pop("content-encoding", None) == "gzip":
                body = gzip.decompress(body)
            route.fulfill(status=res["statusCode"], body=body, headers=h)
        elif url.hostname.startswith("offline-snow-test.s3.") and r.method in (
            "OPTIONS",
            "PUT",
        ):
            if r.method == "PUT":
                assert r.headers["if-none-match"] == "*" and not r.headers.get(
                    "authorization"
                )
                s3.put_object(
                    Bucket=os.environ["BUCKET"],
                    Key=url.path.lstrip("/"),
                    Body=r.post_data_buffer,
                )
            route.fulfill(
                status=200,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "PUT",
                    "Access-Control-Allow-Headers": "content-type,if-none-match",
                },
            )
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", args=["--disable-gpu"])
        p = browser.new_page(
            viewport={"width": 390, "height": 844}, service_workers="block"
        )
        p.set_default_timeout(8000)
        p.route("**/*", handle)
        p.goto(origin)
        if "cloud-app" in p.locator("head").inner_html():
            p.get_by_role("button", name="Sign in securely").wait_for()
        else:
            p.get_by_text("Open your private invitation", exact=False).wait_for()
        p.goto(origin + "/?role=add&memory=" + mid + "#" + token)
        p.get_by_label("Contributor name").fill("Test")
        p.locator("input[type=file]").set_input_files(
            dict(name="test.png", mimeType="image/png", buffer=b"offline transfer")
        )
        p.get_by_text("Waiting for local validation", exact=False).wait_for()
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert (
            json.loads(
                q.receive_message(QueueUrl=os.environ["QUEUE"])["Messages"][0]["Body"]
            )["mid"]
            == mid
        )
        browser.close()
    print("PASS: isolated mobile guest, mocked upload and SQS delivery")


if __name__ == "__main__":
    smoke()
