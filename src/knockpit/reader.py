"""Reader of one chat record: starts from the end, then reads only what is added. Never writes."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from . import text as tx
from .i18n import t as tr

MAX_LINE = 2 * 1024 * 1024       # longer lines are not parsed, only their two ends are inspected
PREFILTER = 16 * 1024            # above this size a cheap check decides whether a line is worth parsing
EDGE = 8 * 1024                  # inspected head and tail of a long line
TURN_LIMIT = 32 * 1024 * 1024    # how far back the start of the last turn is searched
PLAN_LIMIT = 16 * 1024 * 1024    # ... the last step list
TASK_LIMIT = 2 * 1024 * 1024     # ... earlier items of a list built one task at a time
FILE_LIMIT = 96 * 1024 * 1024    # ... the last files sent
FILE_AGE = 24 * 3600             # older files are not searched
HEAD_BYTES = 4 * 1024 * 1024     # the first message is searched within this much
RESTART_GAP = 15 * 60            # work that resumes this long after a finished turn counts as newly started

_TOOL_ID = re.compile(rb'"tool_use_id"\s*:\s*"([^"\\]+)"')
_ROW_ID = re.compile(rb'"uuid"\s*:\s*"([^"\\]+)"')
_STAMP = re.compile(rb'"timestamp"\s*:\s*"([^"\\]+)"')
_SURROGATE = re.compile(rb"\\u[dD][89a-fA-F]|\xed[\xa0-\xbf]")
# In an assistant row `message` (with its own "type":"message") comes before the row's "type": whichever field shows first decides
_ROW_HEAD = re.compile(rb'"(message|attachment)"\s*:\s*\{|"type"\s*:\s*"([a-z_-]+)"')
_SIDE = re.compile(rb'"isSidechain"\s*:\s*true')
_TEMP = re.compile(r"[\\/]AppData[\\/]Local[\\/]Temp(?:[\\/]|$)|^(?:/private)?/(?:tmp|var/folders)(?:/|$)", re.I)
_WORKTREE = re.compile(r"^(.*?)[\\/]\.claude[\\/]worktrees(?:[\\/]|$)", re.I)
_TASK_NO = re.compile(r"#(\d+)")
_RECOMMENDED = re.compile(r"[(\[](?:recommended|önerilen|öneri)[)\]]\s*$", re.I)

WRITERS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}
SEARCHERS = {"Read", "Grep", "Glob", "WebSearch", "WebFetch", "ToolSearch"}
BOX_ACTIONS = {"commit", "create_pr", "merge", "fix_ci", "address_comments", "resolve_conflicts", "verify", "archive", "new_session", "push"}
SCHEDULED = "\0scheduled"
STATES = {"completed": "done", "in_progress": "now"}


def _no_surrogates(x):
    if isinstance(x, str):
        return re.sub("[\ud800-\udfff]", "", x)
    if isinstance(x, list):
        return [_no_surrogates(a) for a in x]
    return {_no_surrogates(a): _no_surrogates(b) for a, b in x.items()} if isinstance(x, dict) else x


def load_json(raw):
    """JSON bytes -> value. Half emojis are dropped; broken or absurdly deep data raises ValueError."""
    try:
        data = json.loads(raw)
        return _no_surrogates(data) if _SURROGATE.search(raw) else data
    except RecursionError:
        raise ValueError("too deep") from None


def parse_time(s):
    """ISO text -> epoch seconds or None."""
    if not isinstance(s, str):
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def iso(t):
    if t is None:
        return None
    try:
        d = datetime.fromtimestamp(t, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return d.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def main_folder(path):
    """Folder of a Claude Code worktree -> the project it belongs to."""
    e = _WORKTREE.match(path)
    return e.group(1) if e else path


def flat_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def without_reminders(text):
    """Without what Claude Code adds between <system-reminder> tags. Searched by hand: as one pattern, a text full of open tags takes minutes."""
    out, at = [], 0
    while (start := text.find("<system-reminder", at)) >= 0:
        end = start
        for part in (">", "</system-reminder", ">"):
            end = text.find(part, end)
            if end < 0:
                return "".join(out) + text[at:]
        out.append(text[at:start])
        at = end + 1
    return "".join(out) + text[at:]


def between(text, tag):
    """The text in the first <tag>...</tag>, or None."""
    start = text.find(f"<{tag}>")
    end = text.find(f"</{tag}>", start) if start >= 0 else -1
    return text[start + len(tag) + 2:end].strip() if end >= 0 else None


def message_kind(origin, content, meta=False):
    """What a user row means: request | scheduled | report | notice | interrupted | None (ignored)."""
    kind = origin.get("kind") if isinstance(origin, dict) else None
    if kind == "human":
        return "request"
    if kind == "peer":
        return "report" if "handback" in origin or "senderTaskId" in origin else "request"
    if kind == "task-notification":
        return "scheduled" if origin.get("subkind") == "scheduled-trigger" or origin.get("fireReason") == "scheduled" else "notice"
    if kind or meta:
        return None
    m = without_reminders(flat_text(content)).strip()
    if m.startswith("[Request interrupted"):
        return "interrupted"
    if m.startswith("<task-notification"):
        return "notice"
    # <command-name> without an origin is a local command (/model, /clear); a skill call that reaches the model has one or starts with <command-message>
    if not m or m.startswith(("<local-command", "<system-reminder", "<command-name>", "<bash-")):
        picture = isinstance(content, list) and any(isinstance(b, dict) and b.get("type") in ("image", "document") for b in content)
        return "request" if picture and not m else None  # a message made only of pictures is a request too
    return "request"


def line_kind(d):
    """`message_kind` for a parsed row."""
    if d.get("isSidechain"):
        return None
    if d.get("type") == "attachment":
        a = d.get("attachment")
        if isinstance(a, dict) and a.get("type") == "queued_command" and isinstance(a.get("origin"), dict):
            return message_kind(a["origin"], a.get("prompt"))
        return None
    if d.get("type") != "user" or d.get("isCompactSummary"):
        return None
    content = d["message"].get("content") if isinstance(d.get("message"), dict) else None
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    return message_kind(d.get("origin"), content, bool(d.get("isMeta")))


def _lost_message(s):
    """Could an unreadable row carry a message? A row whose type cannot be told (cut head, null bytes) counts as one."""
    head = s[:EDGE]
    if _SIDE.search(head):
        return False
    e = _ROW_HEAD.search(head)
    if not e or e.group(1) == b"message":
        return True
    if b"attachment" in e.groups():
        return b'"queued_command"' in head or b'"queued_command"' in s[-EDGE:]
    return e.group(2) in (b"user", b"assistant")


def _huge_line(head, tail):
    """Only the identity of a row too long to parse (such as a user message with a picture)."""
    edge = head + b"\n" + tail
    if not tail.rstrip().endswith(b"}"):  # half written
        return {"type": "assistant"} if _lost_message(head) else None
    if re.search(rb'"isSidechain"\s*:\s*true', edge) or b'"tool_result"' in edge:
        return None
    if re.search(rb'"(?:type|role)"\s*:\s*"assistant"', head) and b'"tool_use"' not in edge and b'"api-request' not in head[:300]:
        return {"type": "assistant"}  # last words that cannot be read: treated as a broken row
    if not re.search(rb'"type"\s*:\s*"user"', head) or re.search(rb'"type"\s*:\s*"api-request', head[:300]):
        return None
    origin = re.search(rb'"origin"\s*:\s*\{(.*)', tail, re.S)
    o = {}
    if origin:
        kind = re.search(rb'"kind"\s*:\s*"([a-z-]+)"', origin.group(1))
        o = {"kind": kind.group(1).decode()} if kind else {}
        if re.search(rb'"(?:handback|senderTaskId)"\s*:', origin.group(1)):
            o["handback"] = True
    elif re.search(rb'"isMeta"\s*:\s*true|"isCompactSummary"\s*:\s*true', edge):
        return None
    stamp = _STAMP.findall(tail) or _STAMP.findall(head)
    return {"type": "user", "timestamp": stamp[-1].decode("ascii", "replace") if stamp else None,
            "origin": o or {"kind": "human"}, "message": {"content": ""}}


def _blocks_back(f, top, size=1 << 18):
    """Pieces made of whole lines, going back from `top`: (position, data)."""
    tail = []  # pieces of a line whose start was not seen yet (last one first)
    while top > 0:
        low = max(0, top - size)
        f.seek(low)
        data = f.read(top - low)
        top, size = low, min(size * 2, 4 << 20)
        first = data.find(b"\n") + 1 if low else 0
        if low and not first:
            tail.append(data)
            continue
        whole = data + b"".join(reversed(tail))
        tail = [data[:first]]
        yield low + first, whole[first:]


def _lines_back(data):
    """Lines of a piece from last to first: (position in the piece, line)."""
    end = len(data)
    while end > 0:
        i = data.rfind(b"\n", 0, end - 1) + 1
        yield i, data[i:end]
        end = i


def _sent_files(content, cwd=None):
    """Files sent in a message: [({path: (path, folder)}, note)]. Two files may have the same name."""
    out = []
    for b in content if isinstance(content, list) else ():
        if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "SendUserFile":
            given = b.get("input") if isinstance(b.get("input"), dict) else {}
            files = given.get("files") if isinstance(given.get("files"), list) else []
            paths = [f.get("path") if isinstance(f, dict) else f for f in files]
            names = {p: (p, cwd) for p in paths if tx.basename(p)}
            note = given.get("caption")
            out.append((names, note if isinstance(note, str) and note.strip() else None))
    return out


def parse_line(line):
    """Row -> dict; None if it is irrelevant or broken."""
    if len(line) > MAX_LINE:
        return _huge_line(line[:EDGE], line[-EDGE:])
    try:
        d = load_json(line)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _is_request(s):
    """Is a raw line a new request? Cheap checks first."""
    if b'"tool_result"' in s or not (b'"user"' in s or b'"queued_command"' in s) or b'"api-request' in s[:300]:
        return False
    d = parse_line(s)
    return d is not None and line_kind(d) == "request"


def window_question(questions, reason=None):
    """The question shown on screen, from the `questions` of an AskUserQuestion call."""
    questions = [q for q in questions if isinstance(q, dict) and isinstance(q.get("question"), str)]
    if not questions:
        return None
    parts = []
    for q in questions:
        options = []
        for o in q.get("options") if isinstance(q.get("options"), list) else ():
            o = o if isinstance(o, dict) else {}
            raw = tx.as_written(o.get("label"), tx.WINDOW_MAX)
            options.append({"name": _RECOMMENDED.sub("", raw).rstrip() or "-", "recommended": bool(_RECOMMENDED.search(raw)),
                            "description": tx.as_written(o.get("description"), tx.WINDOW_MAX) or None})
        parts.append({"text": tx.as_written(q["question"], tx.WINDOW_MAX), "multi": q.get("multiSelect") is True, "options": options})
    if len(parts) == 1:
        text = parts[0]["text"]
    else:
        share = (tx.WINDOW_MAX - 4 * len(parts)) // len(parts)
        text = " ".join(f"{i}. {tx.shorten(p['text'], share)}" for i, p in enumerate(parts, 1))
    return {"text": text, "certain": True, "kind": "question", "window": True, "parts": parts,
            "reason": tx.shorten(tx.clean(reason), tx.LONG_MAX) or None}


APPS = (("desktop", "desktop"), ("vscode", "ide"), ("jetbrains", "ide"), ("sdk", None), ("cli", "terminal"))
DETAIL_MAX = 2000   # characters of a command that waits for permission
DETAIL_TOOLS = 10
PLAN_MAX = 500      # steps; a longer plan is cut
TRACE = 64


class Turn:
    """What happened since the last request."""

    def __init__(self, start=None, request=""):
        self.start, self.request = start, request
        self.questions = []      # oldest first: {time, source, mark, ...}
        self.recap = None
        self.last_text = None
        self.command = None      # (text, time)
        self.tool = None         # (name, time)
        self.agents = set()      # tool ids of started helpers and helpers that were messaged
        self.windows = {}        # unanswered question windows: id -> question
        self.answered = {}       # question windows whose result has arrived: id -> (time, their questions)
        self.asked = []          # their texts: the same question asked again is a new one
        self.open = {}           # tools without a result: id -> (description, what exactly it does)
        self.done, self.done_at = False, None
        self.error = None        # (code, text, time)
        self.cut = None          # (reason, time): the last answer stopped before it was complete
        self.stream = None       # time of a last text without a stop reason
        self.boxes = {}          # end-of-turn boxes without a result: id -> time
        self.interrupted = False
        self.unknown = 0


class ChatReader:
    def __init__(self, path):
        self.path = Path(path)
        self.chat_id = self.path.stem
        self.slug = self.path.parent.name
        self.error = None
        self._reset()

    def _reset(self):
        self._offset = None      # None: not read yet
        self._trace = b""        # the last bytes that were read
        self._buffer = b""
        self._huge = None        # (head, tail) of a very long line still being read
        self.title = None        # given by the person
        self.own_title = None    # made by Claude Code
        self.folder = self.first_cwd = self._last_cwd = None
        self.app = None          # where the chat was last used: terminal, desktop, ide
        self.start = None
        self.first_request = ""
        self._start_known = False
        self.is_job = False
        self.sourced = False     # does any request say where it came from (person, chat, schedule)
        self.broken = None       # unreadable message row after the last request: kind of error
        self.last = None
        self.plan = None         # [[text, state, text while active, task number]]
        self.plan_time = None
        self.plan_old = False
        self._creating = {}      # TaskCreate calls without a result: id -> plan row
        self.files, self.file_paths = [], {}  # path in the record -> (the same, folder at that moment)
        self.files_note = self.files_time = None
        self._files_cut = False  # the start of the turn that sent files was not read
        self._files_new = False  # the next file belongs to a new turn: the list starts over
        self.last_id = None      # id of the last message, to recognise copied records
        self.work_start = None
        self.turn = Turn()
        self._messages = self._known = self._lines = 0

    # ---- reading ----
    def update(self, files_since=None):
        """Reads what was added. The first read also looks for files sent after `files_since`. False (and `error`) if the file cannot be read."""
        try:
            size = os.stat(self.path).st_size
            with open(self.path, "rb") as f:
                if self._offset is not None and (size < self._offset or self._replaced(f)):  # rewritten
                    self._reset()
                first = self._offset is None
                if first:
                    start = self._find_start(f, size)
                    if start:
                        self._read_head(f)
                        self._start_known = not self.is_job  # not found: the first message stays unknown
                    self._offset = start
                f.seek(self._offset)
                while piece := f.read(1 << 20):
                    self._offset += len(piece)
                    self._trace = (self._trace + piece)[-TRACE:]
                    self._take(piece)
                if first and start:
                    self._older_files(f, start, files_since)
        except OSError as e:
            self.error = type(e).__name__
            return False
        self.error = None
        return True

    def _replaced(self, f):
        """Are the last bytes that were read still there? A file can also be written again and be longer than before."""
        f.seek(self._offset - len(self._trace))
        return f.read(len(self._trace)) != self._trace

    def _find_start(self, f, size):
        """Going back from the end: the oldest of where the last request, the last step list and the title are."""
        found = {}
        for at, data in _blocks_back(f, size):
            for i, line in _lines_back(data):
                self._look(line, at + i, found)
                if "request" in found and "title" in found and ("plan" in found or "tasks" in found and found["tasks"] - at - i > TASK_LIMIT):
                    return min(found.values())
            distance = size - at
            if at and (distance >= TURN_LIMIT or ("request" in found and distance >= PLAN_LIMIT)):
                return min(found.values()) if "request" in found else at
        return 0

    @staticmethod
    def _look(s, at, found):
        if "title" not in found and b'"customTitle"' in s:
            found["title"] = at
        if "own_title" not in found and b'"aiTitle"' in s:
            found["own_title"] = at
        if "plan" not in found and b'"tool_use"' in s:
            if b"update_plan" in s and b'"items"' in s or b'"TodoWrite"' in s and b'"todos"' in s:
                found["plan"] = at
            elif b'"TaskCreate"' in s:
                found["tasks"] = at
        if "request" not in found and _is_request(s):
            found["request"] = at

    def _read_head(self, f):
        """First request and folder from the start of the record."""
        f.seek(0)
        rest, read = b"", 0
        while read < HEAD_BYTES:
            piece = f.read(1 << 18)
            if not piece:
                break
            read += len(piece)
            lines = (rest + piece).split(b"\n")
            rest = lines.pop()
            for s in lines:
                if b'"user"' not in s and b'"queued_command"' not in s:
                    continue
                d = parse_line(s)
                if not d:
                    continue
                self._take_folder(d)
                if line_kind(d) in ("request", "scheduled"):
                    self._take_first(d)
                    return

    def _take_first(self, d):
        self.is_job = True
        origin = d.get("origin") if d.get("type") != "attachment" else d["attachment"].get("origin")
        self.sourced = self.sourced or isinstance(origin, dict)
        if self.start is None and not self._start_known:
            self.start = parse_time(d.get("timestamp"))
            self.first_request = self._request_text(d)

    @staticmethod
    def _request_text(d):
        if line_kind(d) == "scheduled":
            return SCHEDULED
        if d.get("type") == "attachment":
            raw = flat_text(d["attachment"].get("prompt"))
        else:
            raw = flat_text(d["message"].get("content") if isinstance(d.get("message"), dict) else None)
        raw = without_reminders(raw)[:20000].strip()
        if command := between(raw, "command-name"):
            raw = f"{command} {between(raw, 'command-args') or ''}".strip()
        return raw[:300]

    def _take(self, piece):
        if self._huge is not None:
            i = piece.find(b"\n")
            if i < 0:
                self._huge = (self._huge[0], (self._huge[1] + piece)[-EDGE:])
                return
            head, tail = self._huge
            self._huge = None
            d = _huge_line(head, (tail + piece[:i])[-EDGE:])
            if d:
                self._row(d)
            piece = piece[i + 1:]
        lines = (self._buffer + piece).split(b"\n")
        self._buffer = lines.pop()
        if len(self._buffer) > MAX_LINE:
            self._huge = (self._buffer[:EDGE], self._buffer[-EDGE:])
            self._buffer = b""
        for s in lines:
            self._take_line(s)

    def _take_line(self, s):
        if not s.strip():
            return
        self._lines += 1
        if s[:1] != b"{" or s.rstrip()[-1:] != b"}":  # half written or filled with null bytes
            self._broken_line(s, "half")
            s = s.lstrip(b"\0")
            if s[:1] != b"{" or s.rstrip()[-1:] != b"}":
                return
        if not (b'"assistant"' in s or b'"user"' in s or b'"queued_command"' in s or b'"customTitle"' in s or b'"aiTitle"' in s or b"stop_hook_summary" in s):
            return
        try:
            self._parse(s)
        except Exception as e:  # one row of an unexpected shape must not lose the rest
            self._broken_line(s, type(e).__name__)

    def _broken_line(self, s, reason):
        if _lost_message(s):
            self.broken = reason

    def half_written(self):
        """Could the last line, whose end is missing, carry a message? (It may still be being written.)"""
        s = self._buffer if self._huge is None else self._huge[0]
        if not s.strip() or not _lost_message(s):
            return False
        return self._huge is not None or parse_line(s) is None

    def _parse(self, s):
        if len(s) > PREFILTER:
            if b'"api-request' in s[:300]:
                return
            if len(s) <= MAX_LINE and b'"tool_result"' in s and b'"tool_use"' not in s:
                if not _SIDE.search(s):
                    z = _STAMP.findall(s[-EDGE:]) or [b""]
                    z = parse_time(z[-1].decode("ascii", "replace"))
                    self._results([x.decode("ascii", "replace") for x in _TOOL_ID.findall(s)], z)
                    ids = _ROW_ID.findall(s[-EDGE:])
                    self.last_id = ids[-1].decode("ascii", "replace") if ids else None
                    self._seen(z)
                return
        d = parse_line(s)
        if d:
            self._row(d)
        elif len(s) <= MAX_LINE:
            self._broken_line(s, "JSON")

    # ---- meaning of a row ----
    def _row(self, d):
        if d.get("isSidechain"):
            return
        kind = d.get("type")
        if kind == "custom-title":
            title = d.get("customTitle")
            if isinstance(title, str) and title.strip():
                self.title = title.strip()
            return
        if kind == "ai-title":
            title = d.get("aiTitle")
            if isinstance(title, str) and title.strip():
                self.own_title = title.strip()
            return
        if kind == "system" and d.get("subtype") == "stop_hook_summary" and self.turn.stream:
            self.turn.done, self.turn.done_at, self.turn.stream = True, self.turn.stream, None  # the turn really ended
        if kind not in ("user", "assistant", "attachment"):
            return
        self._take_folder(d)
        if isinstance(d.get("entrypoint"), str):
            self.app = next((v for k, v in APPS if k in d["entrypoint"]), None)
        z = parse_time(d.get("timestamp"))
        if kind == "attachment":
            if line_kind(d) == "request":
                self._request(d, z)
            return
        self._messages += 1
        self.last_id = d.get("uuid") if isinstance(d.get("uuid"), str) else None
        message = d.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if z is None or not isinstance(content, (str, list)):
            self.broken = "shape"
            return
        self._known += 1
        if kind == "assistant":
            self._assistant(d, message, content, z)
            return
        if isinstance(content, list):
            results = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
            if results:
                self._seen(z)
                extra = d.get("toolUseResult") if len(results) == 1 else None  # the field does not say which result it belongs to
                for b in results:
                    self._task_number(b, extra)
                self._results([b.get("tool_use_id") for b in results], z, {b.get("tool_use_id") for b in results if b.get("is_error")})
                return
        meaning = line_kind(d)
        if meaning == "request" or meaning == "scheduled" and self.work_start is None:  # a scheduled run opens a job but answers no question
            self._request(d, z)
        elif meaning == "report":
            self.turn.done = False
        elif meaning == "interrupted":
            self.broken = None  # whatever the unreadable row was, the state is known: the person stopped it
            self.turn.done = False
            self.turn.interrupted = True
            self.turn.windows.clear()
            self._seen(z)

    def _seen(self, z):
        if z is not None and (self.last is None or z > self.last):
            self.last = z

    def _take_folder(self, d):
        cwd = d.get("cwd")
        if not isinstance(cwd, str) or not cwd or cwd == self._last_cwd:
            return
        self._last_cwd = cwd
        self.first_cwd = self.first_cwd or cwd
        if self.folder is None and re.sub(r"[^A-Za-z0-9]", "-", cwd) == self.slug:
            self.folder = cwd

    def project_folder(self):
        """Folder the chat was opened in, or None if the record does not say."""
        return main_folder(self.folder) if self.folder else None

    def is_trial(self):
        """Runs in a temp folder and none of its requests says where it came from: a tool testing itself."""
        return not self.sourced and bool(self.folder and _TEMP.search(self.folder))

    def _request(self, d, z):
        self.broken = None
        self._take_first(d)
        ongoing = self.work_start is not None and not self.turn.done and not self.turn.interrupted and not self.turn.error
        if not ongoing:
            self.work_start = z
            self.plan_old = True
            self._files_new = True
        old = self.turn
        self.turn = Turn(z, self._request_text(d))
        if ongoing:  # a message sent while it works: running tools and helpers keep running
            self.turn.open, self.turn.agents = old.open, old.agents
            self.turn.command, self.turn.tool = old.command, old.tool
        self._seen(z)

    def _results(self, ids, z=None, failed=()):
        for k in ids:
            box = self.turn.boxes.pop(k, None)
            if box is not None and k not in failed:  # the turn is over even if no text follows
                self.turn.done, self.turn.done_at = True, box
            self.turn.open.pop(k, None)
            if w := self.turn.windows.pop(k, None):
                self.turn.answered[k] = z, {q["question"] for q in w["questions"] if isinstance(q, dict) and isinstance(q.get("question"), str)}
                self.turn.asked.append(window_question(w["questions"])["text"])

    def _assistant(self, d, message, content, z):
        t = self.turn
        text = flat_text(content).strip()
        if d.get("isApiErrorMessage"):
            t.error, t.done = (str(d.get("error") or ""), text[:500], z), False
            self._seen(z)
            return
        if message.get("model") == "<synthetic>":
            return
        self._seen(z)
        if t.done and t.done_at is not None and z - t.done_at > RESTART_GAP:
            self.work_start = z  # started again by a notice or a report
        t.error, t.interrupted, t.done, t.cut, t.stream = None, False, False, None, None
        t.boxes.clear()
        stop = message.get("stop_reason")
        if isinstance(stop, str) and stop not in ("end_turn", "stop_sequence", "tool_use"):
            t.cut = (stop, z)
        if self.work_start is None:
            self.work_start = z
        uses_tool = False
        for b in content if isinstance(content, list) else ():
            if isinstance(b, dict) and b.get("type") == "tool_use":
                uses_tool = True
                self._tool(b, z, d.get("cwd"))
        if not text:
            return
        ended = not uses_tool and stop in ("end_turn", "stop_sequence")
        if stop is None and not uses_tool:
            t.stream = z  # may be a row written while streaming
        # a question asked in the middle of a turn is dropped when more text follows
        t.questions = [s for s in t.questions if not s.get("midway")]
        t.questions.append({"time": z, "source": "text", "full": text, "midway": not ended})  # looked at only when somebody asks: see _asked
        t.last_text = text[:4000]
        if ended:
            t.done, t.done_at = True, z

    # ---- tools ----
    def _tool(self, b, z, cwd=None):
        t = self.turn
        name, key, given = str(b.get("name") or ""), b.get("id"), b.get("input")
        if not isinstance(given, dict):
            given = {}
        about = given.get("description") if isinstance(given.get("description"), str) else None
        if isinstance(key, str):
            t.open[key] = name, about, self._exactly(given)
        short = name.rsplit("__", 1)[-1]
        if short == "update_plan":
            self._plan(given, z)
        elif name == "TodoWrite":
            self._todos(given, z)
        elif name in ("TaskCreate", "TaskUpdate"):
            self._task(name, key, given, z)
        elif short == "wrap_up":
            self._box(given, z)
            t.boxes[key] = z
        elif name == "AskUserQuestion":
            questions = given.get("questions")
            if isinstance(questions, list) and any(isinstance(q, dict) and isinstance(q.get("question"), str) for q in questions):
                t.windows[key] = {"time": z, "questions": questions}
            else:
                t.unknown += 1
        elif name == "SendUserFile":
            self._file(b, z, cwd)
        else:
            t.tool = (name, z)
            if name in ("Bash", "PowerShell") and about:
                t.command = (about, z)
            elif name in ("Agent", "Task"):
                t.agents.add(key)
            elif name == "SendMessage" and isinstance(given.get("to"), str):
                t.agents.add(given["to"])

    @staticmethod
    def _exactly(given):
        """The command, file or address of a tool, word for word: this is what a permission is about."""
        found = next((given[k] for k in ("command", "file_path", "notebook_path", "url") if isinstance(given.get(k), str) and given[k].strip()), None)
        if not found:
            return None
        found = found.strip()
        if len(found) <= DETAIL_MAX:
            return found
        half = DETAIL_MAX // 2  # the end stays too: that is where the surprise would be
        return f"{found[:half]}\n[… {len(found) - 2 * half} …]\n{found[-half:]}"

    @staticmethod
    def _step(text, state="left", active=None, number=None):
        tidy = lambda s: tx.shorten(tx.clean(s), tx.STEP_MAX) if isinstance(s, str) else ""  # noqa: E731
        return [tidy(text), state, tidy(active) or None, number]

    def _set_plan(self, given, z, active=None):
        rows = [self._step(o["content"], STATES.get(str(o.get("status")), "left"), o.get(active) if active else None)
                for o in given[:PLAN_MAX] if isinstance(o, dict) and isinstance(o.get("content"), str)]
        if given and not rows:
            self.turn.unknown += 1
            return
        self.plan, self.plan_time, self.plan_old = rows, z, False

    def _todos(self, given, z):
        if isinstance(given.get("todos"), list):
            self._set_plan(given["todos"], z, "activeForm")

    def _task(self, name, key, given, z):
        if name == "TaskCreate":
            if not isinstance(given.get("subject"), str):
                return
            if self.plan is None or self.plan_old or all(a[1] == "done" for a in self.plan) or any(a[3] is None for a in self.plan):
                self.plan = [a for a in self.plan or () if a[1] != "done" and a[3]]  # a finished list is over, a new one starts
            if len(self.plan) >= PLAN_MAX:
                return
            row = self._step(given["subject"], "left", given.get("activeForm"))
            row[3] = ""  # its number comes with the result
            self.plan.append(row)
            self._creating[key] = row
        else:
            row = next((a for a in self.plan or () if a[3] and a[3] == str(given.get("taskId", "")).lstrip("#")), None)
            if row is None:
                return  # the task was created before the part that was read
            status = given.get("status")
            if status == "deleted":
                self.plan.remove(row)
            elif isinstance(status, str):
                row[1] = STATES.get(status, "left")
            if isinstance(given.get("subject"), str):
                row[0] = self._step(given["subject"])[0]
            if isinstance(given.get("activeForm"), str):
                row[2] = self._step("", active=given["activeForm"])[2]
        self.plan_time, self.plan_old = z, False

    def _task_number(self, block, extra):
        """The number Claude Code gave to a created task."""
        row = self._creating.pop(block.get("tool_use_id"), None)
        if row is None:
            return
        row[3] = None
        task = extra.get("task") if isinstance(extra, dict) else None
        found = _TASK_NO.search(flat_text(block.get("content")))
        if isinstance(task, dict) and task.get("id") is not None:
            row[3] = str(task["id"])
        elif found and not block.get("is_error"):
            row[3] = found.group(1)
        elif row in (self.plan or ()):
            self.plan.remove(row)

    def _plan(self, given, z):
        if isinstance(given.get("items"), list):
            self._set_plan(given["items"], z)
            return
        if self.plan is None:
            return  # the list itself is older than the part that was read
        if given.get("advance") is True:
            now = next((a for a in self.plan if a[1] == "now"), None)
            if now:
                now[1] = "done"
            following = next((a for a in self.plan if a[1] == "left"), None)
            if following:
                following[1] = "now"
        for no in given.get("done") if isinstance(given.get("done"), list) else ():
            if isinstance(no, int) and 1 <= no <= len(self.plan):
                self.plan[no - 1][1] = "done"
        no = given.get("start")
        if isinstance(no, int) and not isinstance(no, bool) and 1 <= no <= len(self.plan):
            for a in self.plan:
                if a[1] == "now":
                    a[1] = "left"
            self.plan[no - 1][1] = "now"
        self.plan_time, self.plan_old = z, False

    def _box(self, given, z):
        """End-of-turn box of the desktop app: recap, question and answer buttons."""
        t = self.turn
        if isinstance(given.get("recap"), str) and given["recap"].strip():
            t.recap = given["recap"][:4000]
        for a in self.plan or ():
            a[1] = "done"
        ask = given.get("ask")
        if not isinstance(ask, str) or not ask.strip():
            if not t.recap:
                t.unknown += 1
            return
        names = []
        for e in given.get("actions") if isinstance(given.get("actions"), list) else ():
            if not isinstance(e, dict):
                continue
            if isinstance(e.get("label"), str) and e["label"].strip():
                names.append(("label", e["label"]))
            elif isinstance(e.get("action"), str):
                names.append(("action", e["action"]))
        t.questions.append({"time": z, "source": "box", "mark": tx.mark(ask), "text": ask, "names": names,
                            "context": given.get("recap") if isinstance(given.get("recap"), str) else ""})

    def _file(self, b, z, cwd):
        names, note = _sent_files([b], cwd)[0]
        if not names:
            self.turn.unknown += 1
            return
        if self._files_new:
            self.files, self.files_note, self._files_new, self._files_cut = [], None, False, False
            self.file_paths = {}
        self.files += [a for a in names if a not in self.file_paths]  # the same names as in `files`, but quick to look up
        self.file_paths.update(names)
        self.files_note = note or self.files_note
        self.files_time = z
        if self.turn.start is None:
            self._files_cut = True

    def _older_files(self, f, at, since):
        """If the part that was read sent no file (or starts in the middle of the turn that did), looks further back."""
        if self.files and not self._files_cut:
            return
        since = since if since is not None else (self.last or 0) - FILE_AGE
        if self.last is None or self.last < since:
            return
        names = []
        for low, data in _blocks_back(f, at, 1 << 20):
            if self.files or names or b'"SendUserFile"' in data:
                for _, s in _lines_back(data):
                    if b'"SendUserFile"' in s and b'"tool_use"' in s:
                        d = parse_line(s)
                        z = parse_time(d.get("timestamp")) if d else None
                        if not d or d.get("type") != "assistant" or d.get("isSidechain") or z is None or z < since:
                            continue
                        for a, note in _sent_files((d.get("message") or {}).get("content"), d.get("cwd")):
                            names = [*a, *names]
                            self.file_paths = {**a, **self.file_paths}
                            self.files_note = self.files_note or note
                            self.files_time = self.files_time or z
                    elif (names or self.files) and _is_request(s):
                        self.files = list(dict.fromkeys(names + self.files))
                        return
            z = _STAMP.search(data)
            z = parse_time(z.group(1).decode("ascii", "replace")) if z else None
            if (z is not None and z < since) or at - low > FILE_LIMIT:
                break
        self.files = list(dict.fromkeys(names + self.files))

    # ---- queries ----
    def unrecognised(self):
        """The record exists but its format is not known."""
        return ((self._messages > 0 and self._known == 0) or self.turn.unknown > 0
                or (self._lines > 50 and self._messages == 0 and self.last is None))

    @staticmethod
    def _asked(entry):
        """Does this text ask something? Found out once, and only for the texts that are still in question."""
        if "mark" not in entry:
            full = entry.pop("full")
            found = tx.find_question(full)
            entry.update(mark=found and tx.mark(found), text=found, context=full.replace(found, " ", 1)[:4000] if found else "")
        return entry["mark"] is not None

    def question(self, dismissed=None):
        """(time, question) that is still open, or None. The end-of-turn box wins over text. A dismissed question closes the ones before it."""
        t = self.turn
        halfway = t.interrupted or t.error or not t.done and not t.stream  # then "Is it running? Let me check." asked nobody
        candidates = [s for s in t.questions if (s["source"] == "box" or self._asked(s)) and not (halfway and s.get("midway"))]
        for i in range(len(candidates) - 1, -1, -1):
            if dismissed and candidates[i]["mark"] == dismissed:
                candidates = candidates[i + 1:]
                break
        if t.request.strip(" .!").casefold() in ("hi", "hello", "hey", "merhaba", "selam"):  # "Hello, what shall we do?" is no question
            candidates = [s for s in candidates if s["source"] == "box"]
        boxes = [s for s in candidates if s["source"] == "box"]
        chosen = (boxes or candidates or [None])[-1]
        if not chosen:
            return None
        names = [tr(f"action.{n}") if kind == "action" and n in BOX_ACTIONS else n.replace("_", " ") if kind == "action" else n
                 for kind, n in chosen.get("names", ())]
        names = [n for n in (_RECOMMENDED.sub("", tx.as_written(n, tx.WINDOW_MAX)).rstrip() for n in names) if n]
        text, rest = (chosen["text"], "") if chosen["source"] == "box" else tx.split_question(chosen["text"])
        text = tx.as_written(text, tx.WINDOW_MAX) if chosen["source"] == "box" else tx.question_text(text)
        return chosen["time"], {
            "text": text, "certain": chosen["source"] == "box", "kind": "question", "window": False, "raw": chosen["mark"],
            "parts": [{"text": text, "multi": False, "options": [{"name": n, "description": None, "recommended": i == 0} for i, n in enumerate(names)]}],
            "reason": tx.shorten(tx.clean(f"{rest}\n\n{chosen['context']}"), tx.LONG_MAX) or None}

    def open_window(self):
        """(time, question) of an unanswered question window, or None."""
        if not self.turn.windows:
            return None
        w = list(self.turn.windows.values())[-1]
        return w["time"], window_question(w["questions"], self.turn.last_text)

    def open_action(self):
        """(description, exact words) of the tool without a result, for a permission window. With several of them the record does not say
        which one is asked about: then the text names none, and all are shown. A tool without a command, file or address is shown by its name."""
        found = list(self.turn.open.values())
        shown = [exact or ": ".join(filter(None, (tx.as_written(name, tx.OPTION_MAX), tx.as_written(about, tx.LONG_MAX)))) for name, about, exact in found[:DETAIL_TOOLS]]
        if len(found) > DETAIL_TOOLS:
            shown.append(f"[… +{len(found) - DETAIL_TOOLS} …]")
        about = tx.shorten(tx.clean(found[0][1] or ""), tx.STEP_MAX) if len(found) == 1 else ""
        return about or None, "\n\n".join(shown) or None

    def steps(self):
        return [{"text": a[0], "state": "left" if a[1] == "now" and self.plan_old else a[1]} for a in self.plan or () if a[0]]

    def current(self):
        t = self.turn
        if self.plan and not self.plan_old:
            step = next((a[2] or a[0] for a in self.plan if a[1] == "now"), None)
            if step:
                return {"text": step, "time": iso(self.plan_time), "source": "step"}
        if t.command and (tidy := tx.shorten(tx.clean(t.command[0]), tx.STEP_MAX)):
            return {"text": tidy, "time": iso(t.command[1]), "source": "command"}
        name, z = t.tool or ("", self.last)
        return {"text": tr("current.edit" if name in WRITERS else "current.search" if name in SEARCHERS else "current.work"), "time": iso(z), "source": "general"}

    def result(self):
        return tx.shorten(tx.clean(self.turn.recap or self.turn.last_text), tx.LONG_MAX) or None


def light_read(path):
    """Cheap read of an old record: (is it a job, main folder, time of the last message)."""
    r = ChatReader(path)
    with open(path, "rb") as f:
        r._read_head(f)
        if r.is_trial():
            return False, None, None
        size = f.seek(0, os.SEEK_END)
        span = 1 << 16
        while r.is_job:
            f.seek(max(0, size - span))
            for s in reversed(f.read().split(b"\n")):
                if b'"assistant"' not in s and b'"user"' not in s or b'"api-request' in s[:300]:
                    continue
                d = parse_line(s)
                if not d or d.get("type") not in ("user", "assistant") or d.get("isMeta"):
                    continue
                z = parse_time(d.get("timestamp"))
                if z and line_kind(d) != "notice":
                    r._take_folder(d)
                    return True, r.project_folder() or main_folder(r.first_cwd or "") or None, z
            if span >= min(size, HEAD_BYTES):
                break
            span *= 4
    return r.is_job, r.project_folder() or main_folder(r.first_cwd or "") or None, r.start
