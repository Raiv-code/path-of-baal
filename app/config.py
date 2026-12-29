"""Settings kept in data/settings.json beside main.py."""
import copy
import json
import os
import threading
import time
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "settings.json"

DEFAULTS = {
    "hotkey_price": "ctrl+d",
    "hotkey_guide": "ctrl+g",
    "hotkey_scan": "ctrl+shift+s",
    "opacity": 0.95,
    "guide_done": [],
    "timer": {},
}


class Config:
    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_PATH
        self.on_error = None  # callable(str), may run on any thread
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            pass
        # Unreadable: keep a copy so progress is not silently destroyed by the next save.
        try:
            os.replace(self.path, self.path.with_suffix(".corrupt.json"))
        except OSError:
            pass
        return {}

    def get(self, key, default=None):
        with self._lock:
            value = self._data.get(key)
            if value is None:
                value = DEFAULTS.get(key)
            return default if value is None else copy.deepcopy(value)

    def set(self, key, value):
        """Store and save. None clears the key, so its default applies again."""
        with self._lock:
            if value is None:
                self._data.pop(key, None)
            else:
                self._data[key] = copy.deepcopy(value)
            try:
                self._save()
            except OSError as exc:
                if self.on_error:
                    self.on_error(f"Could not save settings: {exc.strerror or exc}")

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=1, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:  # a virus scanner or editor briefly holds it
                if attempt == 4:
                    raise
                time.sleep(0.02)
