"""Follows the game's Client.txt, read-only.

Only two kinds of line are recognised: entering an area and levelling up.
Everything else, chat included, is dropped at once and never kept or passed on.
"""
from __future__ import annotations

import ctypes
import os
import re
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable, NamedTuple

TAIL_BYTES = 2_000_000     # how far back to look for the current zone
POLL_SECONDS = 0.5
RETRY_SECONDS = 5.0
REL_LOG = Path("logs") / "Client.txt"

# Anchored on the log header, so chat that quotes one of these lines can't match.
_HEAD = rb"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d \d+ [0-9a-f]+ \[(?:DEBUG|INFO) Client \d+\] "
_AREA = re.compile(_HEAD + rb'Generating level (\d+) area "([A-Za-z0-9_]+)"')
_LEVEL = re.compile(_HEAD + rb": \S+ \([A-Za-z ]+\) is now level (\d+)\s*$")


class AreaEvent(NamedTuple):
    area_id: str
    level: int
    live: bool      # False when recovered from older log lines


class LevelEvent(NamedTuple):
    level: int      # may be a party member's: the log looks the same
    live: bool


def parse_line(line: bytes, live: bool = True):
    m = _AREA.match(line)
    if m:
        return AreaEvent(m[2].decode("ascii"), int(m[1]), live)
    m = _LEVEL.match(line)
    if m:
        return LevelEvent(int(m[1]), live)
    return None


# ---------------------------------------------------------------- finding it

def parse_library_folders(text: str) -> list[str]:
    return [p.replace("\\\\", "\\")
            for p in re.findall(r'"path"\s+"((?:[^"\\]|\\.)*)"', text)]


def _steam_roots() -> list[Path]:
    roots = []
    try:
        import winreg
        for hive, key, name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE,
                 r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    roots.append(Path(winreg.QueryValueEx(k, name)[0]))
            except OSError:
                pass
    except ImportError:
        pass
    roots.append(Path(os.environ.get("ProgramFiles(x86)",
                                     r"C:\Program Files (x86)")) / "Steam")
    return roots


def candidate_logs(steam_roots=None, program_dirs=None) -> list[Path]:
    libraries = []
    for root in _steam_roots() if steam_roots is None else steam_roots:
        root = Path(root)
        libraries.append(root)
        try:
            vdf = (root / "steamapps" / "libraryfolders.vdf").read_text(
                "utf-8", "replace")
        except OSError:
            continue
        libraries += [Path(p) for p in parse_library_folders(vdf)]
    found = [lib / "steamapps" / "common" / "Path of Exile 2" / REL_LOG
             for lib in libraries]
    if program_dirs is None:
        program_dirs = [os.environ.get("ProgramFiles(x86)"),
                        os.environ.get("ProgramFiles")]
    found += [Path(p) / "Grinding Gear Games" / "Path of Exile 2" / REL_LOG
              for p in program_dirs if p]
    return found


def find_client_log(config) -> str | None:
    """The `client_log` setting (file or game folder) if it exists, otherwise the
    most recently written log among the known install locations."""
    override = config.get("client_log")
    if override:
        p = Path(override)
        for option in (p, p / "Client.txt", p / REL_LOG):
            if option.is_file():
                return str(option)
    logs = []
    for p in candidate_logs():
        try:
            logs.append((p.stat().st_mtime, str(p)))
        except OSError:
            pass
    return max(logs)[1] if logs else None


# ---------------------------------------------------------------- reading it

def open_shared(path: str):
    """Open for reading while letting others write, rename and delete the file.
    Python's own open() would block a rename or delete on Windows."""
    if os.name != "nt":
        return open(path, "rb")
    import msvcrt
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    # GENERIC_READ, share read|write|delete, OPEN_EXISTING, normal attributes
    handle = k32.CreateFileW(str(path), 0x80000000, 0x7, None, 3, 0x80, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY), "rb")


class LogTail:
    """Reads what was added since the last call. The file is only open during it."""

    def __init__(self, path: str, tail_bytes: int = TAIL_BYTES):
        self.path = path
        self.tail_bytes = tail_bytes
        self._identity = None
        self._offset = 0
        self._partial = b""

    def read(self) -> list:
        with open_shared(self.path) as f:
            st = os.fstat(f.fileno())
            identity = (st.st_dev, st.st_ino)
            first = self._identity is None
            if not first and (identity != self._identity or st.st_size < self._offset):
                self._offset, self._partial = 0, b""     # replaced or truncated
            self._identity = identity
            skip = st.st_size - self._offset > self.tail_bytes
            if skip:
                self._offset, self._partial = st.st_size - self.tail_bytes, b""
            f.seek(self._offset)
            data = f.read(st.st_size - self._offset)
        self._offset += len(data)
        lines = (self._partial + data).split(b"\n")
        self._partial = lines.pop()
        if len(self._partial) > 65536:
            self._partial = b""
        if skip and lines:
            lines = lines[1:]        # we landed mid-line
        events = (parse_line(line, live=not first) for line in lines)
        return [e for e in events if e]


class LogWatcher(threading.Thread):
    """Calls `on_events(list)` and `on_status(path or None)` from this thread."""

    def __init__(self, find: Callable[[], str | None], on_events, on_status=None,
                 poll: float = POLL_SECONDS, retry: float = RETRY_SECONDS):
        super().__init__(name="client-log", daemon=True)
        self._find, self._on_events = find, on_events
        self._on_status = on_status or (lambda path: None)
        self._poll, self._retry = poll, retry
        self._halt = threading.Event()

    def stop(self, timeout: float = 2.0):
        self._halt.set()
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout)

    def run(self):
        tail, reported = None, "unset"
        while not self._halt.is_set():
            wait = self._poll
            if tail is None:
                path = self._find()
                if path != reported:
                    reported = path
                    self._on_status(path)
                if path:
                    tail = LogTail(path)
            if tail is None:
                wait = self._retry
            else:
                try:
                    events = tail.read()
                except FileNotFoundError:
                    # Mid-rotation or uninstalled. Keep the tail, so a new file
                    # is read from its start.
                    events, wait = [], self._retry if not os.path.isdir(
                        os.path.dirname(tail.path)) else self._poll
                except OSError:
                    events, wait = [], self._retry
                if events and not self._halt.is_set():
                    self._on_events(events)
            self._halt.wait(wait)
