from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import cloud, coverage, jobs, media
from backend.main import app, guest


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "DATA", tmp_path)
    monkeypatch.setattr(jobs, "DB", tmp_path / "test.sqlite")
    monkeypatch.setattr(cloud, "BUCKET", "")
    monkeypatch.setattr(jobs, "schedule", lambda mid: None)
    with TestClient(app) as client:
        m = client.post("/api/memories", json={"name": "Test"}).json()
        yield client, "/api/memories/" + m["id"], m["id"]


def photo():
    raw = BytesIO()
    Image.fromarray(
        np.random.default_rng(42).integers(0, 255, (250, 400, 3), dtype="uint8")
    ).save(raw, "PNG")
    return raw.getvalue()


def test_live_counts_and_timing(session):
    client, path, mid = session
    jobs.patch_memory(mid, status="processing")
    jobs.emit(
        mid, stage="feature_matching", message="Matching overlapping image features"
    )
    log = jobs.memory_dir(mid) / "worker.log"
    log.parent.mkdir(exist_ok=True, parents=True)
    log.write_text("Processed file [51/51]\nProcessing image [14/51]")
    state = client.get(path + "/status").json()
    assert state["progress"] == 13 / 51
    assert state["activity"]["done"] == 13
    jobs.emit(mid, stage="camera_reconstruction", progress=None)
    log.write_text("Registering image #9 (num_reg_frames=42)")
    assert client.get(path).json()["activity"]["poses"] == 42
    jobs.emit(mid, stage="gaussian_training", activity={"total": 500})
    jobs.emit(mid, activity={"done": 100, "eta_seconds": 15}, progress=0.2)
    current = client.get("/api/memories").json()[0]
    assert current["activity"]["started"] == state["activity"]["started"]
    assert current["activity"]["eta_seconds"] == 15
    with jobs.connect() as db:
        db.execute(
            "UPDATE memories SET updated_at='2020-01-01T00:00:00+00:00' WHERE id=?",
            (mid,),
        )
    assert "eta_seconds" not in client.get(path).json()["activity"]
    jobs.emit(mid, stage="scene_export", progress=None)
    assert "total" not in client.get(path).json()["activity"]


def test_brush_steps():
    from backend.progress import training

    chunks = [
        "step 1/999",
        "\x1b[32m 10/ ",
        " 500 Steps\x1b[0m",
        "step 30/500",
        "\r 50/500 Steps",
    ]
    samples = list(training(chunks, 500, iter([0, 2, 4]).__next__))
    assert [s["done"] for s in samples] == [10, 30, 50]
    assert samples[1]["eta_seconds"] is None
    assert samples[-1]["eta_seconds"] == 45


def test_audio_check_persists_and_protects_concurrent_upload(session, monkeypatch):
    import json

    c, path, mid = session
    jobs.patch_memory(mid, items=json.dumps([{"kind": "video"}]))

    def analyze(root, items, start):
        items[0]["offset_seconds"] = 0.75
        return items

    monkeypatch.setattr(media, "analyze", analyze)
    assert c.post(path + "/analyze").json()["items"][0]["offset_seconds"] == 0.75

    def concurrent(root, items, start):
        jobs.patch_memory(mid, items=json.dumps(items + [{"kind": "photo"}]))
        return items

    monkeypatch.setattr(media, "analyze", concurrent)
    assert c.post(path + "/analyze").status_code == 409
    assert len(c.get(path).json()["items"]) == 2


def test_connection_released_on_exit(session):
    import sqlite3
    with jobs.connect() as db:
        db.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        db.execute("SELECT 1")


def test_upload_recovery(session):
    c, path, mid = session
    assert c.post(path + "/process").status_code == 409
    for f in ["bad.mp4", "empty.heic", "bad.jpg", "notes.txt"]:
        assert c.post(path + "/videos", files={"files": (f, b"bad")}).status_code == 415
    files = [("files", ("a.png", photo())), ("files", ("b.png", photo()))]
    assert c.post(path + "/videos", files=files).status_code == 201
    assert c.post(path + "/process").status_code == 202
    assert c.post(path + "/process").status_code == 409
    assert c.post(path + "/cancel").json()["status"] == "cancelled"
    jobs._run_job(mid)
    jobs.patch_memory(mid, status="processing")
    jobs.init_db()
    assert c.get(path).json()["status"] == "failed"
    assert c.delete(path).status_code == 204
    assert not jobs.memory_dir(mid).exists()


def test_roles(session):
    c, path, mid = session
    with TestClient(guest) as g:
        for role in ["view", "add"]:
            link = path + "/links/" + role
            g.headers["Authorization"] = "Bearer " + c.post(link).json()["token"]
            assert g.get(path + "/invite").status_code == 200
            assert g.get(path.replace(mid, "other") + "/invite").status_code == 403
            assert g.post(
                path + "/videos", files={"files": ("a.png", photo())}
            ).status_code == (201 if role == "add" else 403)
            assert g.get(path + "/scene").status_code == (403 if role == "add" else 409)
            c.post(link + "?hours=0")
            assert g.get(path + "/invite").status_code == 403


def test_sync():
    a = np.random.default_rng(12).normal(size=88000)
    assert media.sync(a, a[10000:])["offset_seconds"] == 1.25
    assert media.sync(a, np.zeros_like(a))["status"] != "aligned"
    assert (
        media.sync(a, np.random.default_rng(43).normal(size=len(a)))["status"]
        != "aligned"
    )


def test_map():
    root = Path("example/brush")
    if not root.exists():
        pytest.skip("Optional Madrid data")
    m = coverage.pc.Reconstruction(root / "sparse")
    items = [{"id": "x", "kind": "video"}]
    stats = coverage.analyze(
        m, {im.name: {"source": "x"} for im in m.images.values()}, items
    )
    assert stats["registered"] == 51 and 0 < stats["strong"] < stats["observed"]
    assert stats["points"] == items[0]["landmarks"] and stats["advice"]


def test_private_storage(session, monkeypatch, tmp_path):
    from moto import mock_aws

    c, path, mid = session
    cloud.client.cache_clear()
    with mock_aws():
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setattr(cloud, "BUCKET", "snow-test")
        s3 = cloud.client()
        s3.create_bucket(Bucket=cloud.BUCKET)
        blob = photo()
        ticket = c.post(
            path + "/ticket",
            json={"name": "file.png", "size": len(blob), "author": "A"},
        ).json()
        assert "policy" in ticket["fields"]
        s3.put_object(Bucket=cloud.BUCKET, Key=ticket["fields"]["key"], Body=blob)
        finish = path + "/finish/" + ticket["key"]
        assert c.post(finish).status_code == 200 and c.post(finish).status_code == 409
        for f in ["scene.ply", "cameras.json"]:
            (tmp_path / f).write_bytes(b"fixture")
        cloud.publish(mid, tmp_path)
        assert "Signature" in cloud.download(mid, tmp_path)
        cloud.purge(mid)
        assert s3.list_objects_v2(Bucket=cloud.BUCKET)["KeyCount"] == 0
    cloud.client.cache_clear()
