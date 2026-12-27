"""Made-up chat records. Tests never read real ones."""
import itertools
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from knockpit import i18n  # noqa: E402

NOW = 1_800_000_000.0
CWD = "C:\\Users\\sample\\code\\photo-map" if os.name == "nt" else "/home/sample/code/photo-map"
_no = itertools.count(1)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def row(kind, message=None, t=NOW, **more):
    """Fields come in the same order as in real records: in an assistant row `message` is before `type`."""
    body = {} if message is None else {"message": message}
    d = {"parentUuid": f"u{next(_no)}", "isSidechain": False}
    d.update({**body, "type": kind} if kind == "assistant" else {"type": kind, **body})
    d.update({"uuid": f"u{next(_no)}", "timestamp": iso(t), "cwd": CWD})
    d.update(more)
    return d


def request(text="Do this", t=NOW, **more):
    more.setdefault("origin", {"kind": "human"})
    return row("user", {"role": "user", "content": text}, t, **more)


def scheduled(t=NOW):
    return request("x", t, origin={"kind": "task-notification", "subkind": "scheduled-trigger", "fireReason": "scheduled"})


def notice(t=NOW):
    return request("<task-notification>x</task-notification>", t, origin={"kind": "task-notification"})


def report(t=NOW):
    return request("Report", t, isMeta=True, origin={"kind": "peer", "handback": True, "senderTaskId": "a1"})


def assignment(t=NOW):
    return request("Assignment", t, isMeta=True, origin={"kind": "peer", "hostInjected": True, "from": "x"})


def hook_note(t=NOW):
    d = request("Stop hook feedback: save", t, isMeta=True)
    del d["origin"]
    return d


def assistant(blocks, t=NOW, stop="tool_use", **more):
    return row("assistant", {"model": "claude-opus-5-6", "id": "msg_1", "type": "message", "role": "assistant", "content": blocks, "stop_reason": stop}, t, **more)


def text(m, t=NOW, ended=True, **more):
    return assistant([{"type": "text", "text": m}], t, "end_turn" if ended else "tool_use", **more)


def tool(name, given=None, t=NOW, key="t1"):
    return assistant([{"type": "tool_use", "id": key, "name": name, "input": given or {}}], t)


def result(key="t1", t=NOW, content="Fine", **more):
    return row("user", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": key, "content": content}]}, t, **more)


def plan(t=NOW, **given):
    return tool("mcp__ccd_turn__update_plan", given, t, "plan")


def items(*pairs):
    return [{"content": a, "status": s} for a, s in pairs]


def wrap_up(recap="Recap", ask=None, actions=None, t=NOW):
    g = {"recap": recap}
    if ask:
        g.update(ask=ask, actions=actions or [])
    return tool("mcp__ccd_turn__wrap_up", g, t, "box")


def write(path, rows, mode="a"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, mode, encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, separators=(",", ":"))) + "\n")


class TempTest(unittest.TestCase):
    def setUp(self):
        i18n.set_lang("en")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(os.path.realpath(self._tmp.name))


class StoreTest(TempTest):
    """A temporary folder that looks like `~/.claude`; the clock is moved by hand."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "claude"
        (self.root / "projects").mkdir(parents=True)
        self.clock = NOW

    def store(self, alive=lambda pid, started: True, **more):
        from knockpit.store import Store
        return Store(self.root / "projects", now=lambda: self.clock, alive=alive, **more)

    def chat(self, chat_id, rows, cwd=CWD, mtime=None, mode="a"):
        path = self.root / "projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{chat_id}.jsonl"
        write(path, [dict(r, cwd=cwd) if isinstance(r, dict) and "cwd" in r else r for r in rows], mode)
        times = [r["timestamp"] for r in rows if isinstance(r, dict) and "timestamp" in r]
        t = mtime or (datetime.fromisoformat(max(times).replace("Z", "+00:00")).timestamp() if times else NOW)
        os.utime(path, (t, t))
        return path

    def open_chat(self, chat_id, status="idle", **more):
        path = self.root / "sessions" / f"{chat_id}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"pid": 1, "sessionId": chat_id, "status": status, **more}), encoding="utf-8")
        return path

    def helper(self, chat_path, key, mtime, **meta):
        base = chat_path.with_suffix("") / "subagents" / f"agent-{key}"
        write(Path(f"{base}.jsonl"), [row("user", {"role": "user", "content": "x"}, isSidechain=True)])
        Path(f"{base}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        os.utime(f"{base}.jsonl", (mtime, mtime))


def jobs(snapshot):
    return {j["id"]: j for j in snapshot["jobs"]}
