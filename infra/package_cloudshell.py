"""Create a safe, source-only archive for import into AWS CloudShell."""
from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "cache" / "cloudshell-source.zip"
EXTRA = {
    ".dockerignore",
    "CLOUD_DEV.md",
    "infra/cloud_worker.py",
    "infra/fetch_brush_linux.py",
    "infra/intake.py",
    "infra/organizer.py",
    "infra/package_cloudshell.py",
    "infra/reconstruction/Dockerfile",
    "infra/reconstruction/requirements-cloud.txt",
    "test_cloud_native.py",
    "web/src/auth.ts",
}
EXCLUDE = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", "STATUS.md", "CODEX.md"}


def main() -> None:
    tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
    members = sorted({p for p in tracked + sorted(EXTRA) if p and p not in EXCLUDE})
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in members:
            source = ROOT / name
            if source.is_file():
                archive.write(source, Path("SnowGlobe") / name)
    print(f"Wrote source-only archive: {OUTPUT} ({OUTPUT.stat().st_size:,} bytes, {len(members)} entries)")


if __name__ == "__main__":
    main()
