"""Updating from a release: nothing but the app's own files may change, and a failed update changes nothing."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import update  # noqa: E402

NEW = {update.EXE: "exe 2", "main.py": "main 2", "app/ui.py": "ui 2", "app/fresh.py": "fresh", "runtime/a.dll": "same",
       "app/version.json": json.dumps({"version": "1.0.10", "repo": "me/app"})}


class Updating(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.old = {update.EXE: "exe 1", "main.py": "main 1", "app/ui.py": "ui 1", "app/gone.py": "gone",
                    "runtime/a.dll": "same", "data/stash.json": "my stash", "notes.txt": "mine",
                    "app/version.json": json.dumps({"version": "1.0.9", "repo": "me/app"})}
        for name, text in self.old.items():
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_text(text)

    def zip(self, files=NEW):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as pack:
            for name, text in files.items():
                pack.writestr("Path of Ba'al/" + name, text)
        return out.getvalue()

    def web(self, data, version="v1.0.10", **asset):
        asset = {"name": update.ASSET, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                 "browser_download_url": "https://github.com/me/app/releases/download/x/" + update.ASSET, **asset}
        reply = json.dumps({"tag_name": version, "assets": [asset]}).encode()
        return lambda url: io.BytesIO(reply if "api.github.com" in url else data)

    def content(self):
        return {f.relative_to(self.home).as_posix(): f.read_text() for f in self.home.rglob("*")
                if f.is_file() and "data/update" not in f.as_posix()}

    def test_whole_update_keeps_your_files(self):
        web = self.web(self.zip())
        path = update.download(update.check(self.home, web), self.home, web)
        update.install(path, self.home)
        self.assertEqual(self.content(), {**NEW, "data/stash.json": "my stash", "notes.txt": "mine"})
        self.assertIsNone(update.check(self.home, web))
        update.tidy(self.home)
        self.assertFalse((self.home / "data/update").exists())

    def test_dropped_file_goes_but_your_own_stays(self):
        shipped = b"the old starter"
        with mock.patch.object(update, "DROPPED", {"start.bat": hashlib.sha256(shipped).hexdigest()}):
            update.tidy(self.home)      # nothing there
            for text, stays in ((b"my own", True), (shipped, False)):
                (self.home / "start.bat").write_bytes(text)
                update.tidy(self.home)
                self.assertEqual((self.home / "start.bat").exists(), stays)

    def test_only_newer_releases(self):
        for version, found in (("v1.0.9", False), ("v1.0.8", False), ("v1.0.10", True), ("v2.0", True)):
            self.assertEqual(bool(update.check(self.home, self.web(b"x", version))), found, version)

    def test_working_copy_is_never_updated(self):
        (self.home / "app/version.json").write_text('{"version": "dev", "repo": ""}')
        self.assertIsNone(update.check(self.home, mock.Mock(side_effect=AssertionError)))
        self.assertEqual(update.installed()[0], "dev")

    def test_answers_that_are_refused(self):
        for asset in ({"digest": None}, {"digest": "md5:1"}, {"name": "other.zip"},
                      {"browser_download_url": "https://example.com/x.zip"}):
            with self.subTest(asset), self.assertRaises(update.UpdateError):
                update.check(self.home, self.web(b"x", **asset))
        with self.assertRaises(update.UpdateError):
            update.check(self.home, mock.Mock(side_effect=urllib.error.URLError("offline")))
        missing = urllib.error.HTTPError("u", 404, "no", {}, io.BytesIO())
        self.assertIsNone(update.check(self.home, mock.Mock(side_effect=missing)))
        missing.close()

    def test_damaged_download_changes_nothing(self):
        release = update.check(self.home, self.web(self.zip()))
        with self.assertRaises(update.UpdateError):
            update.download(release, self.home, lambda url: io.BytesIO(self.zip()[:-9]))
        self.assertEqual(self.content(), self.old)

    def test_files_outside_the_app_are_refused(self):
        path = self.home / "x.zip"
        for bad in ("../evil.py", "app/../../evil.py", "data/stash.json", "app/c:evil", "other.exe"):
            path.write_bytes(self.zip({**NEW, bad: "evil"}))
            with self.subTest(bad), self.assertRaises(update.UpdateError):
                update.install(path, self.home)
        path.write_bytes(self.zip({"main.py": "only"}))
        with self.assertRaises(update.UpdateError):
            update.install(path, self.home)
        path.unlink()
        self.assertEqual(self.content(), self.old)

    def test_says_so_when_it_cannot_be_undone(self):
        path = self.home / "data/x.zip"
        path.write_bytes(self.zip())
        real, calls = update.os.replace, []

        def replace(a, b):
            calls.append(b)
            if len(calls) >= 5:
                raise PermissionError("in use")
            real(a, b)
        with mock.patch.object(update.os, "replace", replace), self.assertRaisesRegex(update.UpdateError, "half way"):
            update.install(path, self.home)

    def test_oversized_update_is_refused(self):
        path = self.home / "data/x.zip"
        path.write_bytes(self.zip())
        with mock.patch.object(update, "MAX_UNPACKED", 10), self.assertRaises(update.UpdateError):
            update.install(path, self.home)
        path.unlink()
        self.assertEqual(self.content(), self.old)

    def test_replies_have_a_size_limit(self):
        import gzip
        from app.trade import read_reply
        small, bomb = gzip.compress(b"hello"), gzip.compress(b"0" * 100_000)
        self.assertEqual(read_reply(io.BytesIO(small), 100), b"hello")
        self.assertEqual(read_reply(io.BytesIO(b"plain"), 5), b"plain")
        for bad in (b"x" * 101, bomb[:99], small[:-9], b"\x1f\x8bjunk"):
            with self.assertRaises(ValueError):
                read_reply(io.BytesIO(bad), 100)
        with self.assertRaises(ValueError):
            read_reply(io.BytesIO(bomb), 1000)

    def test_a_failure_half_way_puts_everything_back(self):
        path = self.home / "data/x.zip"
        path.write_bytes(self.zip())
        real, calls = update.os.replace, []

        def replace(a, b):
            calls.append(b)
            if len(calls) == 5:
                raise PermissionError("in use")
            real(a, b)
        with mock.patch.object(update.os, "replace", replace), self.assertRaises(update.UpdateError):
            update.install(path, self.home)
        path.unlink()
        self.assertEqual(self.content(), self.old)


if __name__ == "__main__":
    unittest.main()
