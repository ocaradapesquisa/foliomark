"""Collect license/notice metadata from the build environment for review."""
from pathlib import Path
import importlib.metadata as metadata
import shutil
import sys

target = Path(sys.argv[1])
target.mkdir(parents=True, exist_ok=True)
for dist in metadata.distributions():
    name = dist.metadata.get("Name", "unknown")
    directory = target / name
    for entry in dist.files or ():
        basename = Path(str(entry)).name.lower()
        if not (basename.startswith(("license", "licence", "copying", "notice")) or "/licenses/" in str(entry).replace("\\", "/").lower()):
            continue
        src = Path(dist.locate_file(entry))
        if not src.is_file():
            continue
        directory.mkdir(exist_ok=True)
        dest = directory / src.name
        if dest.exists() and dest.read_bytes() != src.read_bytes():
            dest = directory / (str(entry).replace("/", "_").replace("\\", "_"))
        shutil.copy2(src, dest)
    directory.mkdir(exist_ok=True)
    (directory / "package.txt").write_text(f"{name} {dist.version}\nLicense: {dist.metadata.get('License-Expression') or dist.metadata.get('License','See upstream')}\n", encoding="utf-8")
