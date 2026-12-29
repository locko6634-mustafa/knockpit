"""One snapshot of all chats (docs/how-it-decides.md, docs/contract.md). Never writes to Claude Code's files."""
import hashlib
import logging
import os
import re
import threading
import time
from collections import Counter
from pathlib import Path

from . import files, text as tx
from .i18n import t as tr, lang
from .agents import STATUSES
from .process import alive as process_alive, started as process_started
from .reader import FILE_AGE, SCHEDULED, ChatReader, iso, light_read, load_json, main_folder, window_question

log = logging.getLogger("knockpit")
HOUR = 3600
KEEP = 72 * HOUR                # waiting, problem, unclear
KEEP_DONE = 24 * HOUR
KEEP_PROJECT = 14 * 24 * HOUR
HELPER_FRESH = 90
HELPER_FORGOTTEN = 30 * 60      # in an open chat, an unfinished helper silent for this long no longer counts as working
FULL_SCAN = 5
WARM = 10 * 60
SESSION_GRACE = 10              # a half written session file keeps its previous state this long
WRITE_GRACE = 10                # a last line without an end counts as cut after this long
MAX_HELPERS = 8
REUSED = 60                     # tolerance between the clock of the process list and the session files
CALM = 30                       # a chat that is closed and was not written to is looked at again this often: files it sent, its age

URGENCY = {"waiting": 0, "problem": 1, "maybe": 2, "working": 3, "unclear": 4, "done": 5}  # maybe: a question guessed from text
ERRORS = {"server_error": "server", "overloaded_error": "overloaded", "overloaded": "overloaded", "authentication_failed": "login",
          "oauth_org_not_allowed": "org", "rate_limit": "limit", "billing_error": "billing", "invalid_request": "invalid", "model_not_found": "model",
          "max_tokens": "length", "max_output_tokens": "length", "model_context_window_exceeded": "context", "refusal": "refusal", "pause_turn": "pause"}
FILE_KINDS = {
    "video": "mp4 mov webm mkv avi m4v", "image": "png jpg jpeg gif webp svg avif bmp heic ico tif tiff psd",
    "audio": "mp3 wav ogg m4a flac opus aac", "page": "html htm",
    "document": "pdf doc docx md txt rtf odt xls xlsx csv tsv ppt pptx epub"}
_KIND = {ext: kind for kind, exts in FILE_KINDS.items() for ext in exts.split()}


def file_kind(name):
    return _KIND.get(name.rsplit(".", 1)[-1].lower() if "." in name else "", "file")


def _folder_words(folder):
    return re.sub(r"[-_\s]+", " ", tx.basename(folder)).strip()


def _norm(folder):
    return os.path.normcase(folder.rstrip("\\/"))


def shown_folder(folder):
    """`~/code/photo-map`: helps to find the chat; the name of the account stays out of screenshots."""
    if not isinstance(folder, str) or not folder:
        return None
    home = os.path.expanduser("~").rstrip("\\/")
    inside = os.path.normcase(folder).startswith(os.path.normcase(home + os.sep)) or _norm(folder) == _norm(home)
    return tx.shorten("~" + folder[len(home):].replace("\\", "/") if inside else folder, 200)


def _given_name(folder, names):
    """Name from the settings: by full path, then by folder name."""
    wanted = {_norm(folder), tx.basename(folder).casefold()}
    return next((v.strip() for k, v in names.items() if {_norm(k), k.casefold()} & wanted), None)


def project_name(folder, names=None):
    """`/home/me/photo-map` -> the name in the settings or `Photo map`."""
    if given := _given_name(folder, names or {}):
        return given
    words = _folder_words(folder)
    return tx.capital(words) if words and not words.endswith(":") else tr("project.other")


def project_id(folder, names=None):
    """Stable id that does not reveal the path. Folders given the same name in the settings are one project."""
    key = "name:" + given.casefold() if (given := _given_name(folder, names or {})) else _norm(folder)
    return "p" + hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def _read_json(path):
    with open(path, "rb") as f:
        return load_json(f.read())


def _number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


class _Helper:
    __slots__ = ("sign", "meta", "mtime")

    def __init__(self):
        self.sign, self.meta, self.mtime = None, {}, 0.0


class _Record:
    def __init__(self, path):
        self.path = path
        self.reader = ChatReader(path)
        self.sign = None
        self.mtime = 0.0
        self.helpers = {}
        self.lost = False      # a message after the last request could not be read
        self.expected = None   # end of the turn while the chat looks working only because of a helper
        self.switched = None   # when that state was seen turning into "done"
        self.calm = None       # (what it depends on, until when, folder, job): see Store._build


class Store:
    """`agents`: latest answer of `claude agents --json`; `held`: questions a hook is waiting on, by chat id."""

    def __init__(self, projects, settings=None, now=time.time, alive=process_alive, started=process_started, agents=lambda: None, held=dict, own_dismissed=None):
        self.projects = Path(projects)
        self.root = self.projects.parent
        self._settings = settings
        self._started = started
        self._now, self._alive, self._agents, self._held = now, alive, agents, held
        self._own_dismissed = own_dismissed
        self._lock = threading.RLock()
        self._records = {}       # path -> _Record (fully read)
        self._light = {}         # path -> (signature, (is it a job, folder, last))
        self._session_files = {} # session file -> (signature, data | None, time of the first failure | None)
        self._unknown_sessions = 0
        self._broken_sessions = 0
        self._logged = set()
        self._open = {}          # chat id -> session
        self._sessions_ok = False
        self._side = {}          # side file -> (signature, data)
        self._unreadable = set()
        self._root_error = None # none: not readable, missing: no Claude Code here
        self._full_at = None
        self._known_open = set()
        self._snapshot = None
        self._info = {}          # job id -> (record, folder, job)
        self._folders = {}       # project id -> [(last work, folder)]
        self._names = {}         # project id -> name on screen

    def _setting(self, key, default=None):
        return self._settings[key] if self._settings else default

    # ---- for the rest of the server ----
    def job(self, chat_id):
        """What the screen knows about a job, with the facts that never leave the server; or None."""
        with self._lock:
            if chat_id not in self._info:
                return None
            _, folder, j = self._info[chat_id]
            return {**j, "folder": folder}

    def project_folder(self, pid):
        """Folder of the project that was worked in last and still exists, or None."""
        with self._lock:
            found = sorted(self._folders.get(pid, ()), reverse=True)
        return next((f for _, f in found if os.path.isabs(f) and os.path.isdir(f)), None)

    def project_of(self, folder):
        with self._lock:
            names = self._setting("projects", {})
            pid = project_id(folder, names)
            return pid, self._names.get(pid) or project_name(folder, names)

    def file_path(self, chat_id, file):
        """Path of a file the job sent, by the id of the file; or None."""
        with self._lock:
            info = self._info.get(chat_id)
            if not info:
                return None
            r = info[0].reader
            paths = [files.full_path(*r.file_paths.get(a, (None, None))) for a in r.files]
        return next((p for p in paths if p and files.file_id(p) == file), None)

    def answered_window(self, chat_id, since, questions):
        """Did this very question window get its answer after `since`? A chat can have several of them open."""
        with self._lock:
            r = next((r for r in self._records.values() if r.reader.chat_id == chat_id), None)
            return bool(r and any(z and z >= since and set(questions) == texts for z, texts in r.reader.turn.answered.values()))

    def snapshot(self):
        with self._lock:
            if self._snapshot is None:
                self.scan()
            return dict(self._snapshot, time=iso(self._now()))

    def scan(self):
        """Reads what changed; returns a new snapshot, or None if nothing on screen is different."""
        with self._lock:
            now = self._now()
            self._read_sessions()
            if self._full_at is None or not 0 <= now - self._full_at < FULL_SCAN or set(self._open) - self._known_open:
                self._full_scan(now)
                self._full_at, self._known_open = now, set(self._open)
            else:
                for r in self._records.values():
                    if r.reader.chat_id in self._open or now - r.mtime < WARM:
                        self._scan_record(r)
            new, old = self._build(now), self._snapshot
            self._snapshot = new
            return None if old is not None and dict(old, time=None) == dict(new, time=None) else new

    def _log_once(self, name, kind):
        """An isolated error, once and without content."""
        if (name, kind) not in self._logged:
            self._logged.add((name, kind))
            log.warning("unreadable record: %s (%s)", name, kind)

    # ---- open chats ----
    def _reused(self, pid, wrote):
        """Did this process start after the session was last heard of? Then the number belongs to another program now."""
        began = self._started(pid) if wrote else None
        return began is not None and began > wrote + REUSED

    def _read_sessions(self):
        seen = set()
        try:
            with os.scandir(self.root / "sessions") as it:
                paths = [e.path for e in it if e.name.endswith(".json")]
            self._sessions_ok = True
        except FileNotFoundError:
            paths, self._sessions_ok = [], True  # no chat was ever open
        except OSError:
            paths, self._sessions_ok = [], False
        for path in paths:
            seen.add(path)
            before = self._session_files.get(path)
            try:
                st = os.stat(path)
                sign = (st.st_mtime_ns, st.st_size)
                if before and before[0] == sign:
                    continue
                data = _read_json(path)
                if not isinstance(data, dict) or not isinstance(data.get("sessionId"), str):
                    raise ValueError
                self._session_files[path] = (sign, data, None)
            except FileNotFoundError:
                seen.discard(path)
            except (OSError, ValueError) as e:  # may be half written: the previous state stays for a while and it is tried again
                now = self._now()
                first = before[2] if before and before[2] is not None else now
                self._session_files[path] = (None, before[1] if before else None, first)
                if now - first > SESSION_GRACE:
                    self._log_once(Path(path).name, type(e).__name__)
        if self._sessions_ok:
            for path in set(self._session_files) - seen:
                del self._session_files[path]
        found, self._unknown_sessions = {}, 0
        asked_at, asked = self._agents() or (None, {})
        for _, o, first in self._session_files.values():
            if not o:
                continue
            pid = o.get("pid")
            has_pid = isinstance(pid, int) and not isinstance(pid, bool)
            if has_pid and (not self._alive(pid, o.get("procStart")) or self._reused(pid, _number(o.get("updatedAt")) / 1000)):
                continue
            told = asked.get(o["sessionId"])
            if told and asked_at * 1000 > _number(o.get("updatedAt")):  # the documented command knows better than an older file
                o = dict(o, status=told["status"], waitingFor=told["waitingFor"], name=o.get("name") or told["name"])
            elif not has_pid or o.get("status") not in STATUSES or first is not None and self._now() - first > SESSION_GRACE:
                self._unknown_sessions += 1  # maybe open, but what it does is unknown
                o = dict(o, status=None)
            old = found.get(o["sessionId"])
            if old is None or _number(o.get("updatedAt")) >= _number(old.get("updatedAt")):
                found[o["sessionId"]] = o
        unread = [first for _, o, first in self._session_files.values() if o is None]
        self._broken_sessions = sum(1 for first in unread if asked_at is None or asked_at <= first)
        if len(unread) > self._broken_sessions or not self._session_files:  # the files moved or changed shape: the command alone is enough
            known = {o["sessionId"] for _, o, _ in self._session_files.values() if o}
            found.update({k: dict(a) for k, a in asked.items() if k not in known and (a["pid"] is None or self._alive(a["pid"], None))})
            self._sessions_ok = self._sessions_ok or bool(asked)
        self._open = found

    # ---- records ----
    def _full_scan(self, now):
        self._unreadable = set()
        found = {}
        try:
            folders = [e.path for e in os.scandir(self.projects) if e.is_dir()]
            self._root_error = None
        except FileNotFoundError:  # nothing was ever written: fine if Claude Code is there
            folders, self._root_error = [], None if self.root.is_dir() else "missing"
        except OSError:
            self._root_error = "none"
            return
        for folder in folders:
            try:
                with os.scandir(folder) as it:
                    for e in it:
                        if e.name.endswith(".jsonl"):
                            try:
                                found[e.path] = e.stat()
                            except OSError:
                                self._unreadable.add(e.path)
            except FileNotFoundError:
                continue
            except OSError:
                self._unreadable.add(folder)
        for path, st in found.items():
            age = now - st.st_mtime
            if Path(path).stem in self._open or age <= KEEP:
                self._light.pop(path, None)
                r = self._records.get(path)
                if r is None:
                    r = self._records[path] = _Record(path)
                self._scan_record(r)
                continue
            self._records.pop(path, None)
            if age > KEEP_PROJECT:
                self._light.pop(path, None)
                continue
            sign = (st.st_mtime_ns, st.st_size)
            if self._light.get(path, (None,))[0] != sign:
                try:
                    self._light[path] = (sign, light_read(path))
                except OSError:
                    self._unreadable.add(path)
                except Exception as e:
                    self._light[path] = (sign, None)  # not tried again until the file changes
                    self._log_once(Path(path).stem, type(e).__name__)
        for table in (self._records, self._light):
            for path in set(table) - set(found):
                del table[path]

    def _scan_record(self, r):
        try:
            st = os.stat(r.path)
        except FileNotFoundError:
            return
        except OSError:
            self._unreadable.add(r.path)
            return
        r.mtime = st.st_mtime
        sign = (st.st_mtime_ns, st.st_size)
        if sign != r.sign:
            try:
                if r.reader.update(self._now() - FILE_AGE):
                    r.sign = sign
            except Exception as e:  # unreadable until the file changes, then read from the start
                r.reader, r.sign = ChatReader(r.path), sign
                r.reader.error = type(e).__name__
        self._scan_helpers(r)

    def _scan_helpers(self, r):
        try:
            with os.scandir(os.path.join(r.path[:-len(".jsonl")], "subagents")) as it:
                entries = {e.name: e for e in it}
        except OSError:
            r.helpers = {}
            return
        seen = set()
        for name, e in entries.items():
            if not (name.startswith("agent-") and name.endswith(".meta.json")):
                continue
            key = name[len("agent-"):-len(".meta.json")]
            seen.add(key)
            h = r.helpers.setdefault(key, _Helper())
            record = entries.get(f"agent-{key}.jsonl")
            try:
                # for a finished helper the (possibly late) time in the folder entry is enough
                stat = (lambda x: x.stat()) if h.meta.get("finished") else (lambda x: os.stat(x.path))
                st = stat(e)
                sign = (st.st_mtime_ns, st.st_size)
                h.mtime = stat(record or e).st_mtime
                if sign != h.sign:
                    meta = _read_json(e.path)
                    if isinstance(meta, dict):
                        h.meta, h.sign = meta, sign
            except (OSError, ValueError):
                pass  # may still be written; the old signature makes it try again
        for key in set(r.helpers) - seen:
            del r.helpers[key]

    # ---- side files named in the settings ----
    def _side_file(self, path, kind):
        """(was it read, data). A missing file is a valid empty one."""
        if not path:
            return True, kind()
        path = os.path.expanduser(str(path))
        old = self._side.get(path)
        try:
            st = os.stat(path)
            sign = (st.st_mtime_ns, st.st_size)
            if not old or old[0] != sign:
                data = _read_json(path)
                if not isinstance(data, kind):
                    raise ValueError
                self._side[path] = old = (sign, data)
            return True, old[1]
        except FileNotFoundError:
            return True, kind()
        except (OSError, ValueError):
            return False, old[1] if old else kind()

    def _upcoming(self):
        """Planned things, None if the file cannot be read."""
        ok, rows = self._side_file(self._setting("upcomingFile"), list)
        if not ok:
            return None
        names = self._setting("upcomingFields", {"time": "time", "title": "title"})
        out = [{"time": r[names["time"]], "title": tx.shorten(tx.clean(r[names["title"]]), tx.STEP_MAX)} for r in rows
               if isinstance(r, dict) and isinstance(r.get(names["time"]), str) and isinstance(r.get(names["title"]), str)]
        if len(out) != len(rows):
            return None  # an incomplete list must not look like the whole one
        return sorted(out, key=lambda r: r["time"])

    def _dismissed(self):
        out = {}
        for path in (self._setting("dismissedFile"), self._own_dismissed):
            out.update(self._side_file(path, dict)[1])
        return out

    # ---- snapshot ----
    def _build(self, now):
        dismissed, names, held = self._dismissed(), self._setting("projects", {}), self._held()
        last_work, folders, info, unreadable = {}, {}, {}, set(self._unreadable)

        def note_project(folder, last):
            pid = project_id(folder, names)
            folders.setdefault(pid, []).append((last or 0, folder))
            last_work[pid] = max(last or 0, last_work.get(pid, 0))
            return pid

        def keep(r, folder, j):
            if j["id"] not in info or r.mtime >= info[j["id"]][0].mtime:  # a chat that moved to another folder: the record written last
                info[j["id"]] = (r, folder, j)

        copies = self._copies()
        for path, r in self._records.items():
            c = r.reader
            r.lost = bool(c.broken) or now - r.mtime > WRITE_GRACE and c.half_written()
            if c.error or r.lost or c.unrecognised():
                unreadable.add(path)
                self._log_once(c.chat_id, c.error or c.broken or ("half" if r.lost else "unknown format"))
            if not c.is_job or path in copies or c.is_trial() and c.chat_id not in self._open:
                continue
            depends = r.sign, dismissed.get(c.chat_id), lang(), r.lost, self._sessions_ok, self._broken_sessions
            calm = c.chat_id not in self._open and c.chat_id not in held and now - r.mtime > HELPER_FRESH and not r.helpers
            if calm and r.calm and r.calm[0] == depends and 0 <= r.calm[1] - now <= CALM:
                folder, j = r.calm[2:]
                pid = note_project(folder, c.last)
                if j:
                    keep(r, folder, dict(j, project=pid))
                continue
            try:
                folder = c.project_folder() or self._session_folder(c) or main_folder(c.first_cwd or "") or c.slug.rstrip("-").rsplit("-", 1)[-1] or c.slug
                pid = note_project(folder, c.last)
                j = self._job(r, pid, dismissed.get(c.chat_id), held.get(c.chat_id), now)
            except Exception as e:
                unreadable.add(path)
                self._log_once(c.chat_id, type(e).__name__)
                continue
            r.calm = (depends, now + CALM, folder, j) if calm else None
            if j:
                keep(r, folder, dict(j))
        for path, (_, facts) in self._light.items():
            if facts is None:
                unreadable.add(path)
            elif facts[0]:
                note_project(facts[1] or Path(path).parent.name.rstrip("-").rsplit("-", 1)[-1], facts[2])
        self._info, self._folders = info, folders
        self._names = self._project_names(folders, names)
        jobs = sorted((j for *_, j in info.values()), key=_urgency)
        for j in jobs:
            j["projectName"] = self._names[j["project"]]
        busy = {j["project"] for j in jobs}
        projects = [{"id": pid, "name": self._names[pid], "last": iso(last) if last else None}
                    for pid, last in sorted(last_work.items(), key=lambda x: (-x[1], x[0])) if pid in busy or now - last <= KEEP_PROJECT]
        return {"time": iso(now), "lang": lang(), "reading": self._reading(len(unreadable)), "jobs": jobs, "projects": projects, "upcoming": self._upcoming()}

    @staticmethod
    def _project_names(folders, names):
        """Different folders with the same name are told apart by the folder they are in."""
        latest = {pid: max(seen)[1] for pid, seen in folders.items()}
        plain = {pid: project_name(f, names) for pid, f in latest.items()}
        out, used = dict(plain), Counter(plain.values())
        for pid, name in plain.items():
            if used[name] > 1 and not _given_name(latest[pid], names):
                parent = _folder_words(re.split(r"[\\/][^\\/]*$", latest[pid].rstrip("\\/"))[0])
                if parent and not parent.endswith(":"):
                    out[pid] = f"{name} ({parent})"
        return out

    def _copies(self):
        """Records whose last message is also the last one of another record: the open one stays, else the one written last."""
        kept, dropped = {}, set()
        rank = lambda r: (r.reader.chat_id in self._open, r.mtime, r.path)  # noqa: E731
        for r in self._records.values():
            key = r.reader.last_id
            if not key or not r.reader.is_job:
                continue
            old = kept.setdefault(key, r)
            if old is not r:
                if rank(r) > rank(old):
                    kept[key], r = r, old
                dropped.add(r.path)
        return dropped

    def _session_folder(self, c):
        cwd = self._open.get(c.chat_id, {}).get("cwd")
        return main_folder(cwd) if isinstance(cwd, str) and cwd else None

    def _reading(self, count):
        if self._root_error:
            return {"state": "none", "unreadable": count, "reason": tr(f"reading.{self._root_error}", folder=shown_folder(str(self.root)))}
        reasons = [tr("reading.records", n=count)] if count else []
        broken = self._broken_sessions + self._unknown_sessions
        if not self._sessions_ok:
            reasons.append(tr("reading.sessions"))
        elif broken:
            reasons.append(tr("reading.session", n=broken))
        return {"state": "partial" if reasons else "ok", "unreadable": count + broken, "reason": " ".join(reasons) or None}

    def _job(self, r, pid, dismissed, held, now):
        c, t = r.reader, r.reader.turn
        session = self._open.get(c.chat_id)
        status, since, question, problem = self._status(r, session, dismissed, held, now)
        if status == "working" and (session or {}).get("status") != "busy":
            r.expected, r.switched = t.done_at, None
        elif status == "done" and r.expected is not None and r.expected == t.done_at:
            since = r.switched = r.switched or now
        else:
            r.expected = r.switched = None
        last = c.last if c.last is not None and not r.lost else r.mtime
        if status != "working" and not held and now - last > (KEEP_DONE if status == "done" or status == "problem" and t.interrupted else KEEP):
            return None
        if question:
            # the mark carries the turn and how often the window was answered in it: the same words asked again are a new question
            again = t.asked.count(question["text"]) if question["window"] else 0
            question["mark"] = tx.mark(f"{question['text']} {iso(t.start) if t.start else ''}{f' {again}' if again else ''}")
            question.setdefault("raw", None)
            question.setdefault("detail", None)
            question["held"] = held["id"] if held and question["window"] else None
        raw = c.title or (session or {}).get("name") or c.own_title
        title = " ".join(raw.split()) if isinstance(raw, str) else ""
        first = tr("job.scheduled") if c.first_request == SCHEDULED else c.first_request
        sent = c.files if (c.files_time or 0) >= now - FILE_AGE else []
        return {
            "id": c.chat_id, "project": pid, "name": tx.shorten(tx.job_name(title or first), tx.STEP_MAX) or tr("job.untitled"),
            "status": status, "since": iso(since if since is not None else last), "start": iso(c.start), "open": session is not None,
            "place": shown_folder(c.folder or c.first_cwd or (session or {}).get("cwd")), "app": c.app,
            "question": question, "problem": problem, "current": c.current() if status == "working" else None,
            "steps": c.steps(), "helpers": self._helper_list(r, t, session, now), "result": None if status == "working" else c.result(),
            "files": list({f["id"] or a: f for a, f in ((a, self._sent(c, a)) for a in sent)}.values()), "filesNote": tx.shorten(tx.clean(c.files_note), tx.LONG_MAX) or None if sent else None}

    @staticmethod
    def _sent(c, sent):
        path, name = files.full_path(*c.file_paths.get(sent, (None, None))), tx.basename(sent)
        return {"kind": file_kind(name), "name": name, "id": files.file_id(path) if path else None,
                "exists": bool(path) and files.check(path) == "ok", "preview": files.preview_kind(name)}

    def _status(self, r, session, dismissed, held, now):
        """(status, since, question, problem). The order is explained in docs/how-it-decides.md."""
        c, t = r.reader, r.reader.turn
        state = session.get("status") if session else None
        running = [now - h.mtime for h in r.helpers.values() if not h.meta.get("finished") and not h.meta.get("stoppedByUser")]
        if held and (question := window_question(held["questions"], t.last_text)):
            return "waiting", held["since"], question, None
        window = None if r.lost else c.open_window()  # the unreadable row may carry the answer
        if window and session:
            return "waiting", window[0], window[1], None
        if state == "busy" or any(age < HELPER_FRESH for age in running):
            return "working", c.work_start, None, None
        if state == "waiting":
            what, (action, exact) = session.get("waitingFor"), c.open_action()
            if what == "input needed":
                text, exact = tr("waiting.input"), None
            elif what in ("dialog open", "worker request"):
                text, exact = tr("waiting.dialog"), None
            else:
                text = tr("waiting.action", action=action) if action else tr("waiting.permission")
            return "waiting", _number(session.get("statusUpdatedAt")) / 1000 or None, {
                "text": text, "certain": True, "kind": "permission", "window": True, "parts": [], "detail": exact,
                "reason": tx.shorten(tx.clean(t.last_text), tx.LONG_MAX) or None}, None
        if r.lost:
            return "unclear", r.mtime, None, None
        question = window or c.question(dismissed if isinstance(dismissed, str) else None)
        if question:
            return "waiting", question[0], question[1], None
        if session and any(age < HELPER_FORGOTTEN for age in running):
            return "working", c.work_start, None, None
        if t.error:
            return "problem", t.error[2], None, _problem(*t.error[:2])
        if t.interrupted:
            return "problem", c.last, None, self._halfway(c)
        if t.cut:
            if t.cut[0] not in ERRORS:
                return "unclear", t.cut[1], None, None
            return "problem", t.cut[1], None, _problem(t.cut[0], None)
        if not t.done:
            if t.stream:  # the last row may be written while streaming: neither finished nor stopped
                return "unclear", c.last, None, None
            if session is None and self._sessions_ok and not self._broken_sessions:
                return "problem", c.last, None, self._halfway(c)
            return "unclear", c.last, None, None
        return "done", t.done_at, None, None

    @staticmethod
    def _halfway(c):
        step = next((a["text"] for a in c.steps() if a["state"] == "now"), None)
        return {"text": tr("problem.interrupted" if c.turn.interrupted else "problem.closed"), "detail": tr("problem.step", step=step) if step else None}

    @staticmethod
    def _helper_list(r, t, session, now):
        out = []
        for key, h in r.helpers.items():
            age = now - h.mtime
            if h.meta.get("stoppedByUser"):
                state = "stopped"
            elif h.meta.get("finished"):
                state = "done"
            elif age < HELPER_FRESH or session and (session.get("status") == "busy" or age < HELPER_FORGOTTEN):
                state = "working"
            else:
                state = "stopped"
            if state != "working" and h.meta.get("toolUseId") not in t.agents and key not in t.agents:
                continue
            about = h.meta.get("description")
            name = tx.shorten(tx.clean(about), tx.STEP_MAX) if isinstance(about, str) else ""
            out.append((state != "working", -h.mtime, key, {"name": name or tr("helper"), "state": state}))
        return [h for *_, h in sorted(out, key=lambda x: x[:3])[:MAX_HELPERS]]


def _problem(code, text):
    detail = None
    if code == "rate_limit" and (e := re.search(r"resets?\s+(?:at\s+)?([^\n|·]{1,40})", text or "", re.I)):
        detail = tr("problem.resets", time=e.group(1).strip(" ."))
    return {"text": tr("problem." + ERRORS.get(code, "unknown")), "detail": detail}


def _urgency(j):
    old_first = j["status"] in ("waiting", "problem")
    key = tuple(ord(c) if old_first else -ord(c) for c in j["since"] or "")
    return URGENCY["maybe" if j["question"] and not j["question"]["certain"] else j["status"]], key, j["id"]
