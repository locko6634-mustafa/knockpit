"""Search and history index of all chats. Records are only read; if the index is deleted it is built again."""
import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing
from pathlib import Path

from . import text as tx
from .reader import ChatReader, between, flat_text, line_kind, main_folder, parse_line, parse_time, without_reminders

log = logging.getLogger("knockpit")
VERSION = 2                    # raised when the schema or the rules for indexed text change: the index is rebuilt
BATCH = 8 * 1024 * 1024        # after reading this much: write, look at the time budget, pause briefly
PAUSE_S = 0.002
LINE_MAX = 32 * 1024 * 1024    # longer lines are skipped; below this the text of a message with an image is read
TRACE = 64                     # last bytes before the read position: shows that a file was rewritten while growing
DELETE_TRIES = 30              # Windows does not let the index be deleted until a reading connection closes
MESSAGE_COUNT, MESSAGE_MAX, SNIPPET_MAX, NAME_MAX = 40, 1500, 200, 80
WHO = ("claude", "you")

_SCHEMA = """
CREATE TABLE info(total INTEGER, ready INTEGER);
INSERT INTO info VALUES(0, 0);
CREATE TABLE chat(no INTEGER PRIMARY KEY, path TEXT UNIQUE, id TEXT, offset INTEGER, trace BLOB, size INTEGER, mtime INTEGER,
  title TEXT, title_folded TEXT, own_title TEXT, own_title_folded TEXT, opening TEXT, folder TEXT, cwd TEXT, requested INTEGER, sourced INTEGER, hidden INTEGER);
CREATE INDEX chat_id ON chat(id);
CREATE TABLE message(no INTEGER PRIMARY KEY, chat INTEGER, time REAL, day TEXT, who INTEGER, folded TEXT, text TEXT);
CREATE INDEX message_chat ON message(chat, time);
CREATE INDEX message_day ON message(day, chat, time);
CREATE TABLE file(chat INTEGER, time REAL, path TEXT, cwd TEXT, note TEXT);
CREATE INDEX file_chat ON file(chat, time);
CREATE TABLE usage_limit(chat INTEGER, time REAL, resets TEXT);
CREATE INDEX usage_limit_chat ON usage_limit(chat);
"""
_FIELDS = ("offset", "trace", "size", "mtime", "title", "title_folded", "own_title", "own_title_folded", "opening", "folder", "cwd", "requested", "sourced", "hidden")
_CONTENT = ("message", "file", "usage_limit")
# title: given by the person, own_title: made by Claude Code
# opening: None until the first request, "" when a scheduled run opened the chat
_SHOWN = "c.id, coalesce(c.title, c.own_title, nullif(c.opening, '')), coalesce(c.folder, c.cwd)"

_ENVELOPE = re.compile(r"</?(?:pasted_content|cross-session-message)\b[^>]{0,500}>")
_RESETS = re.compile(r"\bresets?\b[^\n|]*", re.I)
# The letter without its marks; the length does not change, so a match is at the same place in the original text
_FOLD = {k: d[0] for k in range(0xC0, 0x250) if len(d := unicodedata.normalize("NFD", chr(k))) > 1} | {ord("ı"): "i"}


def _composed(text):
    """Letter and mark become one character; the separate dot left from lowercasing "İ" is dropped."""
    return unicodedata.normalize("NFC", text).replace("i\u0307", "i")


def fold(text):
    """Removes differences such as letter case, ı/i and ş/s for searching; keeps the length of a `_composed` text."""
    return _composed(text).translate(_FOLD).lower()


def _is_corrupt(e):
    return (getattr(e, "sqlite_errorcode", None) or 0) & 0xFF in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _relevant(s):
    """Is the line worth parsing; most of a record is dropped here."""
    if b'"api-request' in s[:300]:
        return False
    if b'"customTitle"' in s or b'"aiTitle"' in s:
        return True
    if b'"tool_result"' in s:
        return False
    return (b'"user"' in s or b'"queued_command"' in s
            or b'"assistant"' in s and (b'"text"' in s or b'"SendUserFile"' in s or b'"AskUserQuestion"' in s or b"wrap_up" in s))


def _parse(s):
    d = parse_line(s)
    if d and "uuid" not in d and d.get("message") == {"content": ""}:  # only the type of a line over 2 MB was read
        try:
            d = json.loads(s)
        except (ValueError, RecursionError):
            return None
    return d if isinstance(d, dict) else None


def _request_text(d):
    holder = d.get("attachment") if d.get("type") == "attachment" else d.get("message")
    raw = flat_text(holder.get("prompt" if d.get("type") == "attachment" else "content")) if isinstance(holder, dict) else ""
    raw = without_reminders(raw).strip()
    if (command := between(raw, "command-name")) is not None:
        return f"{command} {between(raw, 'command-args') or ''}".strip()
    return "" if raw.startswith(("<local-command", "<bash-")) else _ENVELOPE.sub("", raw).strip()


def _snippet(text, phrase, words):
    """Text around the match. A match inside a code block is taken from the raw text; paths are never shown."""
    candidates = [(c, fold(c)) for c in (tx.plain(text), " ".join(tx.pathless(text).split()))]
    shown, folded = next(((c, f) for c, f in candidates if all(w in f for w in words)), candidates[1])
    at = folded.find(phrase)
    if at < 0:
        at = min((i for i in map(folded.find, words) if i >= 0), default=0)
    start = max(0, min(at - SNIPPET_MAX // 3, len(shown) - SNIPPET_MAX))
    if start and 0 <= (space := shown.find(" ", start, at)):
        start = space + 1
    return ("…" if start else "") + tx.shorten(shown[start:], SNIPPET_MAX)


class _Batch:
    """Rows of one reading step, to be written to the index."""

    def __init__(self):
        self.messages, self.files, self.limits = [], [], []


class Archive:
    def __init__(self, folder, projects, now=time.time):
        self.path = Path(folder) / "archive.db"
        self.projects = Path(projects)
        self._now = now
        self._lock = threading.Lock()
        self._corrupt = False  # a reading request saw damage: the next scan rebuilds

    # ---- index file ----
    def _writer(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            # Only the user may read the chats; -wal and -shm inherit the mode. O_EXCL: an existing index must not be
            # opened here, closing it would drop the locks SQLite holds on it for this process.
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
            except FileExistsError:
                pass
        con = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA secure_delete=ON")  # the text of a deleted chat must not stay in the file
            con.execute("PRAGMA synchronous=NORMAL")
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                con.executescript(f"BEGIN IMMEDIATE;{_SCHEMA}PRAGMA user_version={VERSION};COMMIT;")
        except BaseException:
            con.close()
            raise
        if version not in (0, VERSION):
            con.close()
            return None
        return con

    def _delete(self):
        for suffix in ("", "-wal", "-shm"):
            for left in reversed(range(DELETE_TRIES)):
                try:
                    os.remove(f"{self.path}{suffix}")
                except FileNotFoundError:
                    pass
                except PermissionError:
                    if not left:
                        raise
                    time.sleep(0.1)
                    continue
                break

    def _read(self, job, empty):
        """A reading request does not wait for a running scan. Returns `empty` when the index is missing or damaged."""
        if not self.path.exists():
            return empty
        try:
            with closing(sqlite3.connect(f"{self.path.absolute().as_uri()}?mode=rw", uri=True, timeout=2)) as con:
                if con.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                    return empty
                return job(con)
        except sqlite3.DatabaseError as e:
            if _is_corrupt(e):
                self._corrupt = True
            elif getattr(e, "sqlite_errorcode", None) != sqlite3.SQLITE_CANTOPEN:  # may have been deleted at this very moment
                raise
            return empty

    # ---- scan ----
    def scan(self, budget=None):
        """Adds what is new. False when the time budget ran out, a file could not be read or a damaged index could not be deleted yet."""
        deadline = None if budget is None else time.monotonic() + budget
        with self._lock:
            for last in (False, True):
                try:
                    con = None if self._corrupt else self._writer()
                    if con:
                        with closing(con):
                            return self._scan(con, deadline)
                except sqlite3.DatabaseError as e:
                    if last or not _is_corrupt(e):
                        raise
                    log.warning("archive index is damaged, rebuilding")
                try:
                    self._delete()
                except PermissionError:
                    self._corrupt = True
                    return False
                self._corrupt = False
        return False

    def _list(self):
        """(path -> stat, folders that could not be listed)."""
        files, closed = {}, set()
        for folder in [e.path for e in os.scandir(self.projects) if e.is_dir()]:
            try:
                with os.scandir(folder) as it:
                    paths = [e.path for e in it if e.name.endswith(".jsonl") and e.is_file()]
            except FileNotFoundError:
                continue
            except OSError:
                closed.add(folder)
                continue
            for path in paths:
                try:
                    files[path] = os.stat(path)  # the size in the folder listing can be stale for a file being written
                except FileNotFoundError:
                    pass
                except OSError:
                    files[path] = None
        return files, closed

    def _scan(self, con, deadline):
        try:
            files, closed = self._list()
        except OSError:  # the root could not be read: the chats do not count as deleted
            return False
        known = {path: (no, size, mtime) for no, path, size, mtime in con.execute("SELECT no, path, size, mtime FROM chat")}
        gone = [(known[path][0],) for path in known.keys() - files.keys() if os.path.dirname(path) not in closed]
        if gone:
            with _transaction(con):
                for table in _CONTENT:
                    con.executemany(f"DELETE FROM {table} WHERE chat=?", gone)
                con.executemany("DELETE FROM chat WHERE no=?", gone)
        if con.execute("SELECT total FROM info").fetchone()[0] != len(files):
            con.execute("UPDATE info SET total=?", (len(files),))
        complete = not closed and None not in files.values()
        changed = [(st.st_mtime_ns, path, st) for path, st in files.items()
                   if st and known.get(path, (0, None, None))[1:] != (st.st_size, st.st_mtime_ns)]
        changed.sort(key=lambda x: x[0], reverse=True)  # recent chats become searchable first
        for i, (_, path, st) in enumerate(changed):
            try:
                done = self._read_file(con, path, st, deadline)
            except OSError as e:
                log.warning("archive: record could not be read (%s)", type(e).__name__)
                complete = False
                continue
            if deadline is not None and time.monotonic() >= deadline and not (done and i == len(changed) - 1):
                return False
            complete = complete and done
        con.execute("UPDATE info SET ready=1 WHERE ready=0")
        return complete

    def _read_file(self, con, path, st, deadline):
        """Writes the added part of the record in batches; True when its end was reached."""
        row = con.execute(f"SELECT no, {', '.join(_FIELDS)} FROM chat WHERE path=?", (path,)).fetchone()
        no, k = (row[0], dict(zip(_FIELDS, row[1:]))) if row else (None, None)
        with open(path, "rb", buffering=1 << 20) as f:
            reset = False
            if k:
                f.seek(max(0, k["offset"] - TRACE))
                reset = f.read(min(TRACE, k["offset"])) != k["trace"]
            old_offset = k["offset"] if k else 0
            if not k or reset:
                k = dict.fromkeys(_FIELDS) | {"offset": 0, "requested": 0, "sourced": 0}
            while True:
                f.seek(k["offset"])
                batch = _Batch()
                done = self._read_batch(f, path, k, batch)
                f.seek(max(0, k["offset"] - TRACE))
                k["trace"] = f.read(min(TRACE, k["offset"]))
                k["size"], k["mtime"] = (st.st_size, st.st_mtime_ns) if done else (-1, 0)
                no = self._write(con, no, path, k, batch, old_offset, reset)
                if no is None:  # another process using the same index stepped in; the next scan goes on from where it stopped
                    return False
                if done or deadline is not None and time.monotonic() >= deadline:
                    return done
                old_offset, reset = k["offset"], False
                time.sleep(PAUSE_S)

    def _write(self, con, no, path, k, batch, old_offset, reset):
        reader = ChatReader(path)
        reader.folder, reader.sourced = k["folder"], bool(k["sourced"])
        k["hidden"] = int(not k["requested"] or reader.is_trial())
        values = [main_folder(k[a]) if a == "cwd" and k[a] else k[a] for a in _FIELDS]
        with _transaction(con):
            if no is None:
                c = con.execute(f"INSERT OR IGNORE INTO chat(path, id, {', '.join(_FIELDS)}) VALUES(?, ?{', ?' * len(_FIELDS)})",
                                (path, reader.chat_id, *values))
                no = c.lastrowid
            else:
                c = con.execute(f"UPDATE chat SET {', '.join(a + '=?' for a in _FIELDS)} WHERE no=? AND path=? AND offset=?",
                                (*values, no, path, old_offset))
            if not c.rowcount:
                return None
            if reset:
                for table in _CONTENT:
                    con.execute(f"DELETE FROM {table} WHERE chat=?", (no,))
            con.executemany("INSERT INTO message(chat, time, day, who, folded, text) VALUES(?, ?, ?, ?, ?, ?)",
                            [(no, *m) for m in batch.messages])
            con.executemany("INSERT INTO file VALUES(?, ?, ?, ?, ?)", [(no, *f) for f in batch.files])
            con.executemany("INSERT INTO usage_limit VALUES(?, ?, ?)", [(no, *x) for x in batch.limits])
        return no

    @staticmethod
    def _read_batch(f, path, k, batch):
        """Reads at most one batch and moves `k` forward; True at the end of the file. A line without its end is left for later."""
        slug = os.path.basename(os.path.dirname(path))
        limit = k["offset"] + BATCH
        while k["offset"] < limit:
            s = part = f.readline(LINE_MAX)
            length = len(s)
            while len(part) == LINE_MAX and part[-1:] != b"\n":
                part, s = f.readline(LINE_MAX), b""
                length += len(part)
            if part[-1:] != b"\n":
                return True
            k["offset"] += length
            if _relevant(s):
                try:
                    _handle_line(s, slug, k, batch)
                except Exception as e:  # an unexpected line must not cost the rest of the index
                    log.warning("archive: line skipped (%s)", type(e).__name__)
        return False

    # ---- queries ----
    def status(self):
        def job(con):
            total, ready = con.execute("SELECT total, ready FROM info").fetchone()
            read = con.execute("SELECT count(*) FROM chat WHERE size>=0").fetchone()[0]
            return {"ready": bool(ready), "read": read, "total": total}
        return self._read(job, {"ready": False, "read": 0, "total": 0})

    def search(self, query, limit=50):
        """Best result of each chat: matches in the name first, then the most recent. `count`: messages that contain all words."""
        words = list(dict.fromkeys(fold(query[:300]).split())) if isinstance(query, str) else []
        phrase = " ".join(fold(query[:300]).split()) if words else ""
        if len(phrase) < 2:
            return []

        def condition(column):  # instr, not LIKE: % and _ are plain characters and a long query does not hit the pattern limit
            return " AND ".join([f"instr({column}, ?) > 0"] * len(words))

        def job(con):
            # With max() the columns come from the same row (an SQLite rule): a message with the words side by side, then the latest
            content = {r[0]: r[1:] for r in con.execute(
                f"SELECT chat, no, time, who, count(*), max((instr(folded, ?) > 0) * 1e11 + time) FROM message "
                f"WHERE {condition('folded')} GROUP BY chat", (phrase, *words))}
            titles = {r[0]: r[1] for r in con.execute(
                f"SELECT no, (SELECT max(time) FROM message WHERE chat=c.no) FROM chat c WHERE hidden=0 AND {condition('coalesce(title_folded, own_title_folded)')}", words)}
            hidden = {r[0] for r in con.execute("SELECT no FROM chat WHERE hidden=1")}
            order = [(True, t or 0, no) for no, t in titles.items()]
            order += [(False, r[1], no) for no, r in content.items() if no not in titles and no not in hidden]
            results = []
            for in_title, t, no in sorted(order, reverse=True)[:max(0, limit)]:
                chat_id, name, folder = con.execute(f"SELECT {_SHOWN} FROM chat c WHERE no=?", (no,)).fetchone()
                message, _, who, count, _ = content.get(no, (None, None, None, 0, None))
                text = name if in_title else con.execute("SELECT text FROM message WHERE no=?", (message,)).fetchone()[0]
                results.append({"id": chat_id, "name": name, "folder": folder, "time": t or None, "who": "name" if in_title else WHO[who],
                                "snippet": _snippet(text, phrase, words), "count": count})
            return results
        return self._read(job, [])

    def days(self, before=None, limit=14):
        """Days with their chats, the latest first."""
        def job(con):
            days = [r[0] for r in con.execute(
                "SELECT DISTINCT m.day FROM message m JOIN chat c ON c.no=m.chat WHERE c.hidden=0 AND m.day < ? "
                "ORDER BY m.day DESC LIMIT ?", (before or "9999-99-99", max(0, limit)))]
            result = {d: [] for d in days}
            if days:
                for d, chat_id, name, folder, first, last, messages in con.execute(
                        f"SELECT m.day, {_SHOWN}, min(m.time), max(m.time) AS last, count(*) FROM message m "
                        "JOIN chat c ON c.no=m.chat WHERE c.hidden=0 AND m.day BETWEEN ? AND ? "
                        "GROUP BY m.day, m.chat ORDER BY last DESC", (days[-1], days[0])):
                    result[d].append({"id": chat_id, "name": name, "folder": folder, "first": first, "last": last, "messages": messages})
            return [{"day": d, "chats": chats} for d, chats in result.items()]
        return self._read(job, [])

    def chat(self, chat_id):
        def job(con):
            c = con.execute(f"SELECT c.no, {_SHOWN} FROM chat c WHERE c.id=? ORDER BY c.hidden, c.mtime DESC LIMIT 1", (chat_id,)).fetchone()
            if not c:
                return None
            first, last = con.execute("SELECT min(time), max(time) FROM message WHERE chat=?", c[:1]).fetchone()
            messages = con.execute("SELECT time, who, text FROM message WHERE chat=? ORDER BY time DESC, no DESC LIMIT ?",
                                   (c[0], MESSAGE_COUNT)).fetchall()
            return {"id": c[1], "name": c[2], "folder": c[3], "first": first, "last": last,
                    "messages": [{"time": t, "who": WHO[who], "text": tx.shorten(m, MESSAGE_MAX)} for t, who, m in reversed(messages)],
                    "files": [{"time": t, "path": path, "cwd": cwd, "note": note} for t, path, cwd, note in con.execute(
                        "SELECT time, path, cwd, note FROM file WHERE chat=? ORDER BY time, rowid", c[:1])]}
        return self._read(job, None)

    def limits(self, days=7):
        """Usage limit errors, latest first. A limit belongs to the account: those of hidden trial chats are included."""
        return self._read(lambda con: [{"time": t, "resets": resets, "id": chat_id} for t, resets, chat_id in con.execute(
            "SELECT u.time, u.resets, c.id FROM usage_limit u JOIN chat c ON c.no=u.chat WHERE u.time >= ? ORDER BY u.time DESC",
            (self._now() - days * 86400,))], [])


class _transaction:
    """A write: when it fails nothing of it stays."""

    def __init__(self, con):
        self._con = con

    def __enter__(self):
        self._con.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        if self._con.in_transaction:  # SQLite rolls back by itself on some errors
            self._con.execute("ROLLBACK" if kind else "COMMIT")


def _handle_line(s, slug, k, batch):
    d = _parse(s)
    if not d or d.get("isSidechain"):
        return
    kind = d.get("type")
    if kind in ("custom-title", "ai-title"):
        title, name = (d.get("customTitle"), "title") if kind == "custom-title" else (d.get("aiTitle"), "own_title")
        if isinstance(title, str) and title.strip():
            k[name] = _composed(_encodable(title.strip()))
            k[f"{name}_folded"] = fold(k[name])
        return
    if kind not in ("user", "assistant", "attachment"):
        return
    cwd = d.get("cwd") if isinstance(d.get("cwd"), str) and d.get("cwd") else None
    k["cwd"] = k["cwd"] or cwd
    if cwd and not k["folder"] and re.sub(r"[^A-Za-z0-9]", "-", cwd) == slug:
        k["folder"] = main_folder(cwd)
    t = parse_time(d.get("timestamp"))
    if kind == "assistant":
        _handle_assistant(d, t, cwd, batch)
        return
    meaning = line_kind(d)
    if meaning not in ("request", "scheduled"):
        return
    k["requested"] = 1
    origin = d["attachment"].get("origin") if kind == "attachment" else d.get("origin")
    k["sourced"] = int(k["sourced"] or isinstance(origin, dict))
    if meaning == "scheduled":
        if k["opening"] is None:
            k["opening"] = ""
        return
    text = _request_text(d)
    if k["opening"] is None:
        k["opening"] = tx.shorten(tx.plain(_encodable(text[:2000])), NAME_MAX) or None
    _add_message(batch, t, 1, text)


def _handle_assistant(d, t, cwd, batch):
    message = d.get("message")
    if not isinstance(message, dict) or t is None:
        return
    content = message.get("content")
    text = flat_text(content).strip()
    if d.get("isApiErrorMessage"):
        if d.get("error") == "rate_limit":
            m = _RESETS.search(text)
            batch.limits.append((t, m.group(0).strip(" .") if m else None))
        return
    if message.get("model") == "<synthetic>":
        return
    _add_message(batch, t, 0, "\n\n".join(filter(None, (text, *map(_window_text, content if isinstance(content, list) else ())))))
    for b in content if isinstance(content, list) else ():
        sent = b.get("input") if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "SendUserFile" else None
        if not isinstance(sent, dict) or not isinstance(sent.get("files"), list):
            continue
        note = sent.get("caption")
        note = note.strip() or None if isinstance(note, str) else None
        for file in sent["files"]:
            path = file.get("path") if isinstance(file, dict) else file
            if isinstance(path, str) and path:
                batch.files.append((t, path, cwd, note))


def _window_text(b):
    """What a question window or the box at the end of a turn asks, with its answers."""
    given = b.get("input") if isinstance(b, dict) and b.get("type") == "tool_use" else None
    if not isinstance(given, dict):
        return ""
    if b.get("name") == "AskUserQuestion":
        asked = [(q.get("question"), q.get("options")) for q in given.get("questions") or () if isinstance(q, dict)] if isinstance(given.get("questions"), list) else []
    elif str(b.get("name")).endswith("wrap_up"):
        asked = [(given.get("ask"), given.get("actions"))]
    else:
        return ""
    out = []
    for question, options in asked:
        if isinstance(question, str) and question.strip():
            names = [o["label"] for o in options if isinstance(o, dict) and isinstance(o.get("label"), str)] if isinstance(options, list) else []
            out.append(question.strip() + (f"\n({', '.join(names)})" if names else ""))
    return "\n".join(out)


def _encodable(text):
    """Half an emoji cannot be written to SQLite."""
    return text.encode("utf-8", "ignore").decode("utf-8")


def _add_message(batch, t, who, text):
    if text and t is not None:
        text = _composed(_encodable(text))
        batch.messages.append((t, time.strftime("%Y-%m-%d", time.localtime(t)), who, fold(text), text))
