"""Open chats from `claude agents --json`, the documented way to ask from outside (https://code.claude.com/docs/en/agent-view).

One call takes about a second, so it only runs when the session folder changed, and every minute while something is open.
Without the `claude` command Knockpit uses the session files alone.
"""
import logging
import os
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .reader import load_json

log = logging.getLogger("knockpit")
EVERY, GAP, TIMEOUT = 60, 5, 15
STATUSES = ("busy", "waiting", "idle")


def find_claude(configured=None, env=os.environ):
    """Absolute path of the `claude` program. The current folder is never searched (Windows would by default)."""
    if configured:
        p = Path(configured).expanduser()
        return str(p) if p.is_absolute() and p.is_file() else None
    names = ("claude.exe", "claude.cmd") if os.name == "nt" else ("claude",)
    folders = [f for f in env.get("PATH", "").split(os.pathsep) if f and os.path.isabs(f)]
    for folder in [*folders, str(Path.home() / ".local" / "bin")]:
        for name in names:
            p = os.path.join(folder, name)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return None


def parse(raw):
    """Session id -> {status, waitingFor, name, cwd, pid}. ValueError if the output is not the documented list."""
    data = load_json(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("not a list")
    out = {}
    for s in data:
        if not isinstance(s, dict) or not isinstance(s.get("sessionId"), str):
            continue
        status = s.get("status")
        if s.get("kind") == "background":
            status = {"working": "busy", "blocked": "waiting"}.get(s.get("state"), status)
        if status not in STATUSES:
            continue
        text = lambda k: s[k] if isinstance(s.get(k), str) else None  # noqa: E731, B023
        out[s["sessionId"]] = {"status": status, "waitingFor": text("waitingFor"), "name": text("name"), "cwd": text("cwd"),
                               "pid": s["pid"] if type(s.get("pid")) is int else None}
    return out


def _end(p):
    """Ends the call with everything it started: `claude.cmd` is only a shell around the real program."""
    if os.name == "nt":
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([taskkill, "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
        p.kill()
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    p.wait()


def ask(program):
    more = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryFile() as out:  # with a pipe a leftover child process could block the read after the time limit
        p = subprocess.Popen([program, "agents", "--json"], cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, **more)
        try:
            code = p.wait(TIMEOUT)
        except BaseException:
            _end(p)
            raise
        if code:
            raise subprocess.CalledProcessError(code, "claude")
        out.seek(0)
        return parse(out.read())


class Agents:
    """`latest()` never waits; a thread keeps it fresh."""

    def __init__(self, sessions_folder, settings, ask=ask, now=time.time):
        self._folder, self._settings, self._ask, self._now = Path(sessions_folder), settings, ask, now
        self._latest = None
        self._sign, self._asked = None, 0.0
        self._failures = 0
        self.available = False

    def latest(self):
        """(time of the call, sessions) or None."""
        return self._latest

    def _signature(self):
        try:
            with os.scandir(self._folder) as it:
                return tuple(sorted((e.name, e.stat().st_mtime_ns) for e in it if e.name.endswith(".json")))
        except OSError:
            return ()

    def step(self):
        """One look; asks if it is worth it."""
        sign, now = self._signature(), self._now()
        pause = min(GAP * 2 ** self._failures, 600)
        nothing_open = not sign and not (self._latest and self._latest[1])  # without session files the last answer is all there is
        if now - self._asked < pause or sign == self._sign and (nothing_open or now - self._asked < EVERY):
            return
        program = find_claude(self._settings["claudePath"])
        if not program:
            self._latest, self.available, self._asked, self._failures = None, False, now, 4
            return
        self._asked = now
        try:
            self._latest = (now, self._ask(program))
            self._sign, self._failures, self.available = sign, 0, True
        except (OSError, ValueError, subprocess.SubprocessError, RecursionError) as e:
            if not self._failures:
                log.warning("claude agents --json: %s", type(e).__name__)
            self._latest, self.available = None, False
            self._failures = min(self._failures + 1, 7)

    def start(self, stop):
        def loop():
            while not stop.wait(1.0):
                self.step()
        threading.Thread(target=loop, name="agents", daemon=True).start()
