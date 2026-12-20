"""Prepare an allowlisted SAM artifact locally. No AWS access."""

from pathlib import Path
import shutil

root = Path(__file__).resolve().parents[1]
dist = root / "web/dist"
target = root / ".aws-sam/guest"
public = target / "public"
html = (dist / "index.html").read_text(encoding="utf8")
if not (dist / "assets").is_dir():
    raise RuntimeError("Build the frontend first")
if target.exists():
    if target.resolve() != root / ".aws-sam/guest":
        raise RuntimeError("Unsafe staging path")
    shutil.rmtree(target)
(public / "assets").mkdir(parents=True)
shutil.copyfile(root / "infra/guest.py", target / "guest.py")
marker = '<head><meta name="cloud-app" content="true">' if __import__("os").environ.get("SNOWGLOBE_CLOUD_BUILD") == "1" else '<head><meta name="guest-only" content="true">'
(public / "index.html").write_text(html.replace("<head>", marker), encoding="utf8")
for f in (dist / "assets").iterdir():
    if f.suffix in {".js", ".css", ".woff2", ".woff"}:
        shutil.copyfile(f, public / "assets" / f.name)
print("Guest bundle staged locally")
