"""Progress from native tools. Never infer a whole-job fraction from stage order."""

import os
import re
import subprocess
import sys
import time
from collections import deque
from datetime import datetime


def describe(row, stages):
    a = row["activity"]
    stage = row["stage"]
    parts = [
        f"[{row['id'][:8]}] {stages.index(stage) + 1}/{len(stages)} {stage}",
        row["message"],
    ]
    if "done" in a:
        parts.append(f"{a['done']}/{a['total']} {a['unit']}")
    if "poses" in a:
        parts.append(f"{a['poses']} poses registered")
    if row["progress"] is not None:
        parts.append(f"{int(100 * row['progress'])}%")
    if a.get("eta_seconds"):
        parts.append(f"training ETA ~{a['eta_seconds']}s")
    return " | ".join(parts).encode("ascii", "replace").decode()


def enrich(row, log):
    activity = row["activity"]
    if row["stage"] == "gaussian_training":
        if (time.time() - datetime.fromisoformat(row["updated_at"]).timestamp()) > 12:
            activity.pop("eta_seconds", None)
            activity.pop("rate", None)
        return
    if row["stage"] not in ("feature_matching", "camera_reconstruction"):
        return
    try:
        with log.open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - 32768))
            tail = f.read().decode(errors="replace")
    except OSError:
        return
    if row["stage"] == "camera_reconstruction":
        counts = re.findall(r"num_reg_frames=(\d+)", tail)
        if counts:
            activity["poses"] = int(counts[-1])
            row["message"] = "Solving camera positions and refining geometry on CPU"
        return
    matching = "Matching overlapping" in row["message"]
    pattern = "Processing image" if matching else "Processed file"
    matches = re.findall(pattern + r" \[(\d+)/(\d+)\]", tail)
    if matches:
        position, total = map(int, matches[-1])
        # Pairing logs the image about to start, extraction logs completed files.
        done = position - int(matching)
        if 0 <= done <= total and total:
            activity.update(
                done=done,
                total=total,
                unit="images matched" if matching else "images analyzed",
            )
            row["progress"] = done / total


def terminal(args, folder):
    # Brush 0.3 uses indicatif, which suppresses its progress bar on pipes.
    if os.name == "nt":
        try:
            from winpty import PtyProcess
        except ImportError:
            pass
        else:
            child = PtyProcess.spawn(args, cwd=str(folder), dimensions=(30, 180))
            try:
                while True:
                    try:
                        yield child.read(8192)
                    except EOFError:
                        break
                code = child.wait()
            finally:
                if child.isalive():
                    child.terminate(force=True)
            if code:
                raise RuntimeError(f"Brush exited with status {code}.")
            return
    if os.name != "nt":
        # Brush 0.3's indicatif progress renderer is disabled for a pipe. A PTY
        # preserves its real step counter so the cloud job can publish measured
        # progress and ETA instead of stage-based guesses.
        import fcntl
        import pty
        import select
        import termios
        import struct

        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 180, 0, 0))
        child = subprocess.Popen(args, cwd=folder, stdin=subprocess.DEVNULL,
                                 stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        try:
            while True:
                ready, _, _ = select.select([master], [], [], 0.2)
                if ready:
                    try:
                        chunk = os.read(master, 8192)
                    except OSError:
                        break
                    if not chunk:
                        break
                    yield chunk.decode("utf-8", errors="replace")
                elif child.poll() is not None:
                    try:
                        chunk = os.read(master, 8192)
                    except OSError:
                        break
                    if not chunk:
                        break
                    yield chunk.decode("utf-8", errors="replace")
            code = child.wait()
        finally:
            os.close(master)
            if child.poll() is None:
                child.kill()
                child.wait()
        if code:
            raise RuntimeError(f"Brush exited with status {code}.")
        return
    with subprocess.Popen(
        args,
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as child:
        yield from child.stdout
    if child.returncode:
        raise RuntimeError(f"Brush exited with status {child.returncode}.")


ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
BAR = re.compile(
    r"(\d[\d,]*)\s*/\s*(\d[\d,]*)\s+Steps\b|(?:steps?|iter(?:ation)?)\s*[:=#]?\s*(\d[\d,]*)\s*(?:/|of)\s*(\d[\d,]*)",
    re.IGNORECASE,
)


def training(chunks, total, clock=time.monotonic):
    samples = deque(maxlen=16)
    buffer = ""
    last = -1
    for chunk in chunks:
        buffer = (buffer + chunk)[-16384:]
        clean = ANSI.sub("", buffer)
        for match in BAR.finditer(clean):
            step, target = [int(v.replace(",", "")) for v in match.groups() if v]
            if target != total or not last < step <= total:
                continue
            now = clock()
            if samples and now - samples[-1][0] < 1 and step != total:
                continue
            last = step
            samples.append((now, step))
            span = now - samples[0][0]
            data = {
                "done": step,
                "total": total,
                "unit": "steps",
                "rate": None,
                "eta_seconds": None,
            }
            if span >= 4 and len(samples) >= 3 and step < total:
                rate = (step - samples[0][1]) / span
                data.update(
                    rate=round(rate, 2),
                    eta_seconds=max(1, round((total - step) / rate)),
                )
            yield data
        # Keep split terminal sequences and the last diagnostics without logging every redraw.
        buffer = buffer[-512:]
    if last < total:
        print(ANSI.sub("", buffer).encode("ascii", "replace").decode(), file=sys.stderr)
