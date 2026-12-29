"""What is notified and when (`Notifier`), and showing it on Windows, macOS and Linux without dependencies."""
import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from . import text as tx
from .i18n import t as tr
from .paths import private_folder, write_private
from .reader import parse_time

log = logging.getLogger("knockpit")
SETTLE = 5               # a job must stay in the same state this long; a failed try is repeated after this long too
OLD = 10 * 60
REMEMBER = 30 * 24 * 3600
AT_ONCE, TRIES = 3, 3
TITLE_MAX, TEXT_MAX = 120, 300  # fits the 5 KB limit of Windows even when escaped


class NotifyError(RuntimeError):
    pass


class Notifier:
    """`look` is called from one thread. `send` returns when it is shown: only then can an error be seen."""

    def __init__(self, path, send, now=time.time):
        self.path, self._send, self._now = Path(path), send, now
        self._pending = {}    # job id -> (key, first seen)
        self._tries = {}      # key -> failed tries
        self._dirty = False
        self._send_error = self._write_error = None
        self._seen = self._read()

    @property
    def last_error(self):
        return self._send_error or self._write_error

    def look(self, snapshot, settings):
        now, on, maybe_on = self._now(), bool(settings["notify"]), bool(settings["notifyMaybe"])
        pending, ready = {}, []
        for j in snapshot.get("jobs") or ():
            event = _event(j)
            if not event:
                continue
            kind, text, maybe = event
            key = _key(j, kind, text)
            # A guessed question passed over while the setting was off has its own key: if it becomes certain it is still notified.
            quiet = _key(j, "maybe", text) if maybe else None
            if key in self._seen or quiet in self._seen:
                continue
            if maybe and not maybe_on:
                self._remember(quiet, now)
                continue
            before = self._pending.get(j["id"])
            first = min(before[1], now) if before and before[0] == key else None
            since = parse_time(j.get("since"))
            if not on or first is None and since is not None and now - since > OLD:
                self._remember(key, now)
                continue
            pending[j["id"]] = (key, now if first is None else first)
            if first is not None and now - first >= SETTLE:
                ready.append((key, j, kind, text, maybe))
        self._pending = pending
        if len(ready) > AT_ONCE:
            self._try([r[0] for r in ready], [r[1]["id"] for r in ready], *_summary(ready), None)
        else:
            for key, j, _, text, maybe in ready:
                title = tx.shorten(": ".join(filter(None, (j.get("projectName"), j.get("name")))), TITLE_MAX)
                self._try([key], [j["id"]], title, tx.shorten(tr("notify.maybe", text=text) if maybe else text, TEXT_MAX), j["id"])
        if self._dirty:
            self._write()

    def _try(self, keys, jobs, title, text, job_id):
        try:
            self._send(title, text, job_id)
        except Exception as e:
            self._send_error = str(e) or type(e).__name__
            log.warning("notification failed: %s", self._send_error)
            for key, job in zip(keys, jobs):
                self._tries[key] = self._tries.get(key, 0) + 1
                if self._tries[key] >= TRIES:
                    self._remember(key, self._now())
                else:
                    self._pending[job] = (key, self._now())
        else:
            self._send_error = None
            for key in keys:
                self._remember(key, self._now())

    def _remember(self, key, now):
        self._tries.pop(key, None)
        self._seen[key] = now
        self._dirty = True

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {k: z for k, z in data["seen"].items() if type(z) in (int, float)}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            log.warning("notification history could not be read, starting over: %s", type(e).__name__)
            return {}

    def _write(self):
        limit = self._now() - REMEMBER
        self._seen = {k: z for k, z in self._seen.items() if z >= limit}
        try:
            private_folder(self.path.parent)
            write_private(self.path, json.dumps({"seen": self._seen}, ensure_ascii=False))
        except OSError as e:  # tried again at the next look
            error = tr("notify.history", error=e.strerror or type(e).__name__)
            if error != self._write_error:
                log.warning("notification history could not be written: %s", type(e).__name__)
            self._write_error = error
        else:
            self._dirty, self._write_error = False, None


def _event(j):
    """(kind, text, is it a guess) or None if there is nothing to tell."""
    question, problem = j.get("question"), j.get("problem")
    if j.get("status") == "waiting" and question:
        return question["kind"], question.get("text") or "", not question.get("certain")
    if j.get("status") == "problem":
        problem = problem or {}
        return "problem", ". ".join(filter(None, (problem.get("text"), problem.get("detail")))), False
    return None


def _key(j, kind, text):
    if kind in ("permission", "problem"):  # their texts are ours: another language must not make them new
        return "|".join((j["id"], kind, "", j.get("since") or ""))
    return "|".join((j["id"], kind, (j.get("question") or {}).get("mark") or tx.mark(text), ""))


def _summary(ready):
    broken = sum(r[2] == "problem" for r in ready)
    waiting = len(ready) - broken
    title = ", ".join(filter(None, (waiting and tr("notify.waiting", n=waiting), broken and tr("notify.problems", n=broken))))
    names = [tx.shorten(r[1].get("name") or "", 70) for r in ready[:AT_ONCE]]
    return title, tr("notify.more", names=", ".join(names), n=len(ready) - AT_ONCE)


# ---- Windows ----
# Identity of Windows PowerShell itself: registered on every Windows, no registry change needed.
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
GROUP = "knockpit"
_OFF = 10  # exit code = _OFF + NotificationSetting
# No cmdlets: a PSModulePath inherited from pwsh 7 can break loading modules in 5.1.
# `Setting` may be unreadable for a sender that never showed anything; showing is tried in that case.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
  [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
  [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime]
  $x = [Windows.Data.Xml.Dom.XmlDocument]::new()
  $x.LoadXml($env:KNOCKPIT_TOAST_XML)
  $g = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:KNOCKPIT_TOAST_APP)
  $a = 0
  try { $a = [int]$g.Setting } catch { }
  if ($a -ne 0) { exit (10 + $a) }
  $t = [Windows.UI.Notifications.ToastNotification]::new($x)
  $t.Tag = $env:KNOCKPIT_TOAST_TAG
  $t.Group = $env:KNOCKPIT_TOAST_GROUP
  $g.Show($t)
  exit 0
} catch {
  [Console]::Error.WriteLine('HRESULT 0x{0:X8}' -f $_.Exception.GetBaseException().HResult)
  exit 1
}
"""
_ADDRESS = re.compile(r"http://127\.0\.0\.1:\d{1,5}/[\w.~%?=&/-]*", re.A)
_NOT_XML = re.compile("[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _xml(title, text, address):
    title, text = (escape(tx.shorten(_NOT_XML.sub(" ", m), n)) for m, n in ((title, TITLE_MAX), (text, TEXT_MAX)))
    return (f'<toast activationType="protocol" launch={quoteattr(address)}><visual><binding template="ToastGeneric">'
            f"<text>{title}</text><text>{text}</text></binding></visual></toast>")


def tag(job_id):
    """A new notification of the same job replaces the one before."""
    return hashlib.sha256((job_id or "").encode("utf-8")).hexdigest()[:16]


def _windows(title, text, address, job_id):
    if not _ADDRESS.fullmatch(address):
        raise ValueError("only the local screen can be opened")
    exe = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    env = {**os.environ, "KNOCKPIT_TOAST_XML": _xml(title, text, address), "KNOCKPIT_TOAST_APP": APP_ID, "KNOCKPIT_TOAST_TAG": tag(job_id), "KNOCKPIT_TOAST_GROUP": GROUP}
    try:
        r = subprocess.run([exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")],
                           env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        raise NotifyError(tr("notify.failed", error=type(e).__name__)) from None
    if r.returncode:
        if r.returncode - _OFF in (1, 2, 3, 4):
            raise NotifyError(tr("notify.off"))
        code = re.search(rb"HRESULT 0x[0-9A-F]{8}", r.stderr or b"")
        raise NotifyError(tr("notify.failed", error=code.group().decode() if code else r.returncode))


# ---- macOS, Linux ----
def _apple(text):
    """A string of AppleScript."""
    return '"' + " ".join(_NOT_XML.sub(" ", text).split()).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _command(title, text):
    """(command, its input). On macOS the text goes through the input: everybody on the computer can see the arguments of a program.
    notify-send only takes arguments, see "Security" in docs/how-it-decides.md."""
    if sys.platform == "darwin":
        return ["osascript", "-"], f"display notification {_apple(text)} with title {_apple(title)}\n".encode("utf-8")
    title, text = (_NOT_XML.sub(" ", m) for m in (title, text))
    exe = shutil.which("notify-send")
    if not exe:
        raise NotifyError(tr("notify.missing"))
    return [exe, "--app-name=Knockpit", "--", title, escape(text)], None


def send(title, text, address, job_id=None):
    """Shows the notification or raises NotifyError. Clicking it opens `address` on Windows only."""
    if os.name == "nt":
        _windows(title, text, address, job_id)
        return
    try:
        command, given = _command(title, text)
        subprocess.run(command, **({"input": given} if given else {"stdin": subprocess.DEVNULL}), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        raise NotifyError(tr("notify.failed", error=type(e).__name__)) from None
