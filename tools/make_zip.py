"""Packs the app for someone else, without the data folder (stash, settings, pictures of your screen).

python tools/make_zip.py                                      the zip beside the project, with updates off
python tools/make_zip.py out.zip 1.0.7 owner/name             a release, made by .github/workflows/release.yml
"""
import json
import sys
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
NAME = "Path of Ba'al"
PARTS = (f"{NAME}.exe", "main.py", "README.md", "app", "runtime")

if __name__ == "__main__":
    target, *stamp = [Path(sys.argv[1]), *sys.argv[2:4]] if len(sys.argv) > 1 else [APP.parent / f"{NAME}.zip"]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as pack:
        for part in PARTS:
            path = APP / part
            for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
                if file.is_file() and "__pycache__" not in file.parts:
                    name = file.relative_to(APP).as_posix()
                    if stamp and name == "app/version.json":
                        pack.writestr(f"{NAME}/{name}", json.dumps(dict(zip(("version", "repo"), stamp))))
                    else:
                        pack.write(file, f"{NAME}/{name}")
    print(target.name, round(target.stat().st_size / 1e6, 1), "MB")
