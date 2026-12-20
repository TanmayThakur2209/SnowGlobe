"""Media inspection and frame selection. Event time = source time + offset."""

import json
import shutil
import subprocess

import cv2
import numpy as np
from PIL import Image, ImageOps

from snow import audio, ffmpeg, offset

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:
    pass

PHOTOS = {".jpeg", ".jpg", ".png", ".webp", ".heic", ".heif"}
VIDEOS = {".mp4", ".webm", ".mov", ".avi", ".m4v", ".mkv", ".3gp", ".mts"}
Image.MAX_IMAGE_PIXELS = 65000000


def inspect(path):
    if path.suffix.lower() in PHOTOS:
        with Image.open(path) as im:
            if im.format not in ("JPEG", "PNG", "WEBP", "HEIF", "HEIC"):
                raise ValueError("Unsupported photo encoding")
            im.load()
            exif = im.getexif()
            data = exif.get_ifd(34665)
            return dict(
                kind="photo",
                model=str(exif.get(272, "")),
                captured=str(data.get(36867, exif.get(306, ""))),
                focal35=int(data.get(41989, 0) or 0),
                orientation=exif.get(274, 1),
            )
    if path.suffix.lower() not in VIDEOS:
        raise ValueError("Unsupported media type")
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "mov,matroska,webm,avi,mpegts,mpeg",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        timeout=30,
        stderr=subprocess.DEVNULL,
    )
    meta = json.loads(raw)
    video = next(
        (
            s
            for s in meta["streams"]
            if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]
        ),
        None,
    )
    if not video or video["width"] * video["height"] > 40000000:
        raise ValueError("Missing or oversized video stream")
    duration = float(video.get("duration") or meta["format"].get("duration", 0))
    if not 0 < duration < 86400:
        raise ValueError("Unreadable duration")
    return dict(
        kind="video",
        duration=duration,
        captured=meta["format"].get("tags", {}).get("creation_time", ""),
        pts=float(video.get("start_time", 0)),
        fps=video["avg_frame_rate"],
        size=[video["width"], video["height"]],
    )


def sync(a, b):
    def normalize(x):
        return (
            (x - x.mean()) / max(x.std(), 1e-8)
            if len(x) and x.std() > 1e-5
            else np.zeros_like(x)
        )

    result = offset(normalize(a), normalize(b))
    peak = result.get("peak", 0)
    margin = peak - result.get("runner_up", 0)
    confidence = round(max(0, min(1, peak * 3, margin * 5)), 3)
    return dict(result, confidence=confidence)


def analyze(root, items, start):
    ref = None
    for item in items:
        if item["kind"] == "photo":
            continue
        try:
            samples = audio(root / "videos" / item["file"], max(0, start - 20), 60)
        except RuntimeError:
            samples = np.array([])
        if ref is None:
            ref = samples
            result = dict(status="reference", offset_seconds=0, confidence=None)
        else:
            result = sync(ref, samples)
        item.update(result)
        if item.get("manual") is not None:
            item.update(status="manual", offset_seconds=item["manual"])
    return items


def score(image):
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    small = cv2.resize(gray, (64, 36))
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    features = cv2.goodFeaturesToTrack(gray, 400, 0.01, 7)
    return float(lap.var()), 0 if features is None else len(features), small


def prepare(root, work, items, start, length, width, notify=None):
    index = {}
    photos = []
    for number, item in enumerate(items, 1):
        if notify:
            notify(f"Selecting views from file {number} of {len(items)} | {len(index)} selected so far")
        src = root / "videos" / item["file"]
        key = item["id"]
        target = work / "frames" / key
        target.mkdir(parents=True)
        item.update(selected=0, duplicates=0, weak=0)
        if item["kind"] == "photo":
            with Image.open(src) as im:
                image = ImageOps.exif_transpose(im).convert("RGB")
                image.thumbnail((width, width), Image.Resampling.LANCZOS)
                sharp, n, thumb = score(image)
                if any(cv2.absdiff(thumb, t).mean() < 2 for t in photos):
                    item.update(duplicates=1)
                    continue
                if sharp < 4 or n < 25:
                    item.update(weak=1)
                    continue
                photos.append(thumb)
                image.save(target / "00001.jpg", quality=95)
                index[key + "/00001.jpg"] = dict(source=key, time=None, local=None)
                item["selected"] = 1
            continue
        delta = item.get("offset_seconds")
        # Unaligned recordings may still contribute geometry.
        first = max(0, start - delta) if delta is not None else 0
        span = min(
            item["duration"] - first,
            start + length - (delta or 0) - first if delta is not None else length,
        )
        if span <= 0:
            item["issue"] = "Outside selected interval"
            continue
        tmp = work / ("candidates-" + key)
        tmp.mkdir()
        ffmpeg(
            src,
            first,
            span,
            "-an",
            "-vf",
            f"fps=6,scale='if(gt(iw,ih),{width},-2)':'if(gt(iw,ih),-2,{width})',setsar=1",
            "-q:v",
            "2",
            str(tmp / "%05d.jpg"),
        )
        files = sorted(tmp.glob("*.jpg"))
        last = None
        for i in range(0, len(files), 2):
            if notify and i % 24 == 0:
                notify(f"File {number} of {len(items)} | Checking frame {i+1} of {len(files)} | {len(index)} selected")
            choices = []
            for f in files[i : i + 2]:
                with Image.open(f) as im:
                    sharp, n, thumb = score(im.convert("RGB"))
                diff = 255 if last is None else cv2.absdiff(thumb, last).mean()
                if sharp < 4 or n < 25:
                    item["weak"] += 1
                elif diff < 2:
                    item["duplicates"] += 1
                else:
                    choices.append(
                        (np.log1p(sharp) * np.sqrt(n) * min(diff, 15), f, thumb)
                    )
            if choices:
                _, f, last = max(choices, key=lambda c: c[0])
                local = first + (int(f.stem) - 0.5) / 6
                f.replace(target / f.name)
                index[key + "/" + f.name] = dict(
                    source=key,
                    local=local,
                    time=None if delta is None else local + delta,
                )
                item["selected"] += 1
        shutil.rmtree(tmp)
    if len(index) > 180:
        raise ValueError(
            "Over 180 selected frames. Shorten the clip or use fewer sources for local matching."
        )
    if len(index) < 8:
        raise ValueError(
            "Need at least eight distinct, sharp views. Add overlapping photos or extend the clip."
        )
    return index
