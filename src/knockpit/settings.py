"""`config.json` in the data folder. Written by the settings screen, may be edited by hand; a broken file keeps the last good values."""
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

from . import i18n
from .paths import private_folder, write_private
from .reader import load_json

log = logging.getLogger("knockpit")
RECHECK = 5
OPEN_IN = ("desktop", "terminal")
DEFAULTS = {
    "lang": "en",
    "notify": True,          # notifications for questions, permissions and problems
    "notifyMaybe": False,    # ... also for questions guessed from text
    "openIn": "terminal" if sys.platform.startswith("linux") else "desktop",  # the desktop app for Linux is a beta
    "projects": {},          # folder name or full path -> name shown on screen
    "upcomingFile": None,    # JSON list of planned things to show
    "upcomingFields": {"time": "time", "title": "title"},
    "dismissedFile": None,   # extra {chat id: question mark} file kept by another tool
    "claudePath": None,      # the `claude` program, if it is not on PATH
}
ON_SCREEN = {"lang": i18n.LANGS, "notify": (True, False), "notifyMaybe": (True, False), "openIn": OPEN_IN}


def _names(value):
    """The usable entries: one wrong entry must not drop the others."""
    return {a: b for a, b in value.items() if isinstance(b, str) and b.strip()} if isinstance(value, dict) else value


def _valid(key, value):
    if key in ON_SCREEN:
        return any(type(value) is type(x) and value == x for x in ON_SCREEN[key])
    if key in ("projects", "upcomingFields"):
        return isinstance(value, dict)
    return value is None or isinstance(value, str)


class Settings:
    def __init__(self, folder, clock=time.monotonic):
        self.path = Path(folder) / "config.json" if folder else None
        self._clock, self._lock = clock, threading.RLock()
        self._sign, self._checked, self._raw = None, None, {}
        self._broken = None      # (signature, error) of a file that cannot be read
        self._values = dict(DEFAULTS)
        self.reload(force=True)

    def __getitem__(self, key):
        with self._lock:
            return self._values[key]

    def on_screen(self):
        with self._lock:
            return {k: self._values[k] for k in ON_SCREEN}

    def reload(self, force=False):
        """Re-reads the file if it changed; True if a value is different now."""
        with self._lock:
            now = self._clock()
            if not self.path or not force and self._checked is not None and now - self._checked < RECHECK:
                return False
            self._checked = now
            sign = None
            try:
                st = os.stat(self.path)
                sign = (st.st_mtime_ns, st.st_size)
                if sign == self._sign:
                    self._broken = None
                    return False
                data = load_json(self.path.read_bytes())
                if not isinstance(data, dict):
                    raise ValueError("not an object")
            except FileNotFoundError:
                sign, data = None, {}
            except (OSError, ValueError) as e:
                broken = (sign, type(e).__name__)
                if broken != self._broken:  # it is tried again every few seconds
                    log.warning("config.json could not be read: %s", broken[1])
                self._broken = broken
                return False
            self._sign, self._broken = sign, None
            return self._apply(data)

    def _apply(self, data):
        self._raw = data
        data = {k: _names(v) if k in ("projects", "upcomingFields") else v for k, v in data.items()}
        new = {k: data[k] if k in data and _valid(k, data[k]) else v for k, v in DEFAULTS.items()}
        new["upcomingFields"] = {**DEFAULTS["upcomingFields"], **new["upcomingFields"]}
        changed, self._values = new != self._values, new
        i18n.set_lang(new["lang"])
        return changed

    def change(self, values):
        """From the settings screen; other keys of the file are kept. ValueError for anything that cannot be set there,
        OSError if the file cannot be read (it would be overwritten without what the person wrote in it) or written."""
        if not values or any(k not in ON_SCREEN or not _valid(k, v) for k, v in values.items()):
            raise ValueError("setting")
        with self._lock:
            self.reload(force=True)
            if self._broken:
                raise OSError
            data = {**self._raw, **values}
            if self.path:
                private_folder(self.path.parent)
                write_private(self.path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                st = os.stat(self.path)
                self._sign = (st.st_mtime_ns, st.st_size)
            self._apply(data)
            return self.on_screen()
