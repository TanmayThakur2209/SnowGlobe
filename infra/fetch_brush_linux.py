"""Download the pinned Brush Linux release with resumable-sized parallel ranges."""
from __future__ import annotations

import concurrent.futures
import hashlib
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = "https://github.com/ArthurBrussee/brush/releases/download/v0.3.0/brush-app-x86_64-unknown-linux-gnu.tar.xz"
SHA256 = "4f0f9a8785d1951c62df26aae247c02c5bba32b00f40b06df4e1c9b867399e20"
TARGET = Path(__file__).resolve().parents[1] / "cache" / "brush-linux" / "brush.tar.xz"
CHUNK = 1024 * 1024
WORKERS = 8


def fetch(start: int, end: int, total: int) -> tuple[int, bytes]:
    for attempt in range(3):
        request = urllib.request.Request(URL, headers={"Range": f"bytes={start}-{end}"})
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                data = response.read()
                expected_range = f"bytes {start}-{end}/{total}"
                if response.status != 206 or response.headers.get("Content-Range") != expected_range:
                    raise RuntimeError("Brush release server did not honor the requested byte range")
                if len(data) != end - start + 1:
                    raise RuntimeError("Incomplete Brush release range")
                return start, data
        except (OSError, urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise RuntimeError("Could not download Brush release")


def main() -> None:
    probe = urllib.request.Request(URL, headers={"Range": "bytes=0-0"})
    with urllib.request.urlopen(probe, timeout=60) as response:
        match = re.fullmatch(r"bytes 0-0/(\d+)", response.headers.get("Content-Range", ""))
        if response.status != 206 or not match or len(response.read()) != 1:
            raise RuntimeError("Could not determine Brush release size from a range response")
        total = int(match.group(1))

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    part = TARGET.with_suffix(".part")
    ranges = [(start, min(start + CHUNK - 1, total - 1)) for start in range(0, total, CHUNK)]
    print(f"Downloading pinned Brush v0.3.0 Linux archive ({total:,} bytes) using {WORKERS} ranges", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        chunks = list(pool.map(lambda pair: fetch(pair[0], pair[1], total), ranges))
    with part.open("wb") as output:
        for _, data in sorted(chunks):
            output.write(data)
    digest = hashlib.sha256(part.read_bytes()).hexdigest()
    if digest != SHA256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"Brush SHA-256 mismatch: {digest}")
    part.replace(TARGET)
    print(f"Verified {TARGET} SHA-256 {digest}")


if __name__ == "__main__":
    main()
