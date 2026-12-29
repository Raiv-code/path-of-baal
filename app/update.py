"""Updates from the project's GitHub releases. Only what is in the release is replaced; `data` is never touched.

version.json is filled in when a release is made. In the project folder it says "dev", which turns updating off, so work
in progress can't be overwritten.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

HOME = Path(__file__).resolve().parent.parent
EXE = "Path of Ba'al.exe"
ASSET = "PathOfBaal.zip"
PARTS = (EXE, "main.py", "README.md", "app", "runtime")     # nothing else is ever written
MAX_BYTES = 100_000_000
MAX_UNPACKED = 300_000_000
DROPPED = {"start.bat": "c1609d11e058dee5c70597408851e9317a3bfe4af5ed669e5ffc1ec51ff286aa"}     # files older versions shipped, with their sha256


class UpdateError(Exception):
    pass


def installed(home=HOME):
    """(version, "owner/name"); ("dev", "") outside a release."""
    try:
        data = json.loads((home / "app/version.json").read_text("utf-8"))
        version, repo = data["version"], data["repo"]
        if re.fullmatch(r"\d+(\.\d+)*", version) and re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            return version, repo
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "dev", ""


def _order(version):
    return [int(part) for part in version.split(".")]


def open_url(url):
    from . import trade
    request = urllib.request.Request(url, headers={"User-Agent": trade.USER_AGENT})
    return urllib.request.urlopen(request, timeout=30, context=trade.ssl_context())


def check(home=HOME, opener=open_url):
    """{"version", "url", "sha256", "size"} of a newer release, or None. Raises UpdateError."""
    version, repo = installed(home)
    if not repo:
        return None
    try:
        with opener("https://api.github.com/repos/%s/releases/latest" % repo) as reply:
            release = json.loads(reply.read(2_000_000))
        new = release["tag_name"].removeprefix("v")
        if _order(new) <= _order(version):
            return None
        asset = next(a for a in release["assets"] if a["name"] == ASSET)
        kind, _, digest = (asset.get("digest") or "").partition(":")
        url = asset["browser_download_url"]
        if kind != "sha256" or not url.startswith("https://github.com/%s/" % repo):
            raise ValueError
        return {"version": new, "url": url, "sha256": digest, "size": int(asset["size"])}
    except urllib.error.HTTPError as problem:
        if problem.code == 404:
            return None         # no release yet
        raise UpdateError("GitHub didn't answer (error %d). Try again later." % problem.code) from problem
    except OSError as problem:
        raise UpdateError("Couldn't reach GitHub. Check your connection.") from problem
    except (ValueError, KeyError, TypeError, StopIteration, AttributeError) as problem:
        raise UpdateError("The newest release can't be read.") from problem


def download(release, home=HOME, opener=open_url, progress=lambda part: None):
    """Saves the release under data/update and checks it arrived whole. -> its path"""
    folder = home / "data/update"
    try:
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        path, digest, size = folder / ASSET, hashlib.sha256(), 0
        with opener(release["url"]) as reply, open(path, "wb") as file:
            while block := reply.read(1 << 16):
                size += len(block)
                if size > MAX_BYTES:
                    raise UpdateError("The update is larger than expected, so it wasn't installed.")
                digest.update(block)
                file.write(block)
                progress(min(1, size / max(1, release["size"])))
    except OSError as problem:
        raise UpdateError("The download stopped. Nothing was changed, try again.") from problem
    if digest.hexdigest() != release["sha256"]:
        raise UpdateError("The download arrived damaged. Nothing was changed, try again.")
    return path


def _files(pack):
    """{path inside the app folder: zip entry}. Raises UpdateError for anything that doesn't belong."""
    found = {}
    for info in pack.infolist():
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts[1:]      # the first folder is the app's own name
        if not parts or parts[0] not in PARTS or any(p in ("..", "") or ":" in p or "\\" in p for p in parts):
            raise UpdateError("The update has a file that doesn't belong, so it wasn't installed.")
        found["/".join(parts)] = info
    if sum(info.file_size for info in found.values()) > MAX_UNPACKED:
        raise UpdateError("The update is larger than expected, so it wasn't installed.")
    if not {"main.py", "app/ui.py", "app/version.json", EXE} <= set(found):
        raise UpdateError("The update is incomplete, so it wasn't installed.")
    return found


def install(path, home=HOME):
    """Swaps in the changed files. Files in use are moved aside, which Windows allows. All or nothing."""
    fresh, old, done = home / "data/update/new", home / "data/update/old", []
    try:
        with zipfile.ZipFile(path) as pack:
            files = _files(pack)
            changed = []
            for name, info in files.items():
                data, target = pack.read(info), home / name
                if target.is_file() and target.stat().st_size == len(data) and target.read_bytes() == data:
                    continue
                (fresh / name).parent.mkdir(parents=True, exist_ok=True)
                (fresh / name).write_bytes(data)
                changed.append(name)
        gone = [f.relative_to(home).as_posix() for part in ("app", "runtime") for f in (home / part).rglob("*") if f.is_file()]
        gone = [name for name in gone if name not in files]
        for name in changed + gone:
            target, aside = home / name, old / name
            if target.exists():
                aside.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, aside)
                done.append((aside, target))
            if name in files:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(fresh / name, target)
                done.append((None, target))
        return len(changed)
    except (OSError, zipfile.BadZipFile) as problem:
        stuck = 0
        for aside, target in reversed(done):
            try:
                os.replace(aside, target) if aside else target.unlink()
            except OSError:
                stuck += 1
        if stuck:
            raise UpdateError("The update stopped half way and %d files couldn't be put back. Download the newest version "
                              "from GitHub and unpack it over this folder. Your stash and settings are kept." % stuck) from problem
        raise UpdateError("Some files couldn't be replaced, so the old version was kept. Close other programs that use "
                          "the folder and try again.") from problem


def tidy(home=HOME):
    """Removes what an update left behind. The replaced files are only free after the restart."""
    shutil.rmtree(home / "data/update", ignore_errors=True)
    for name, digest in DROPPED.items():
        try:
            if hashlib.sha256((home / name).read_bytes()).hexdigest() == digest:    # never a file of the user's own
                (home / name).unlink()
        except OSError:
            pass


def restart(home=HOME):
    """Starts the new version. Call after the window is gone and SingleInstance is closed."""
    bundled = Path(sys.prefix).resolve() == (home / "runtime").resolve()
    command = [str(home / EXE)] if bundled else [sys.executable, str(home / "main.py")]
    subprocess.Popen(command, cwd=home, close_fds=True)
