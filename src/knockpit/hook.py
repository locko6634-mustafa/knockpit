"""Optional hook that lets a question window be answered from the screen.

Claude Code runs `PermissionRequest` hooks next to its own question window and takes the first answer
(https://code.claude.com/docs/en/hooks). The hook waits only while Knockpit runs; in every other case it leaves
without a word and the question stays where it is. It is added only when the person asks for it.
"""
import contextlib
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

from . import client
from .held import HOLD, check_questions
from .paths import claude_folder, data_folder, private_folder, write_private

EVENT, TOOL = "PermissionRequest", "AskUserQuestion"
TIMEOUT = 6 * 3600
ARGS = ["-P", "-m", "knockpit", "hook", "run"]
INPUT_MAX = 1 << 20


class HookError(Exception):
    """`str(e)` is a key of the interface texts."""


# ---- run by Claude Code ----
def run(stdin, stdout):
    """Never fails and never prints anything but a decision."""
    try:
        call = json.loads(stdin.read(INPUT_MAX))
        if call.get("hook_event_name") != EVENT or call.get("tool_name") != TOOL:
            return
        given = call["tool_input"]
        questions, chat = check_questions(given["questions"]), call["session_id"]
        port = client.running_port()
        if port is None or not isinstance(chat, str):
            return
        message = {"id": secrets.token_hex(16), "chat": chat, "questions": questions}
        end = time.monotonic() + TIMEOUT - 60
        while time.monotonic() < end and client.known(port):
            reply = client.ask(port, "/hook/question", message, HOLD + 10)
            state = reply.get("state") if reply else None
            if state == "answer":
                answers = reply["answers"]
                if set(answers) != {q["question"] for q in questions} or not all(isinstance(a, str) for a in answers.values()):
                    return
                decision = {"behavior": "allow", "updatedInput": {**given, "answers": answers}}
                stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": EVENT, "decision": decision}}))
                stdout.flush()
                return
            if state != "wait":
                return
    except (Exception, KeyboardInterrupt):
        return


# ---- install, remove, status ----
def settings_file(project=None):
    return Path(project).resolve() / ".claude" / "settings.local.json" if project else claude_folder() / "settings.json"


def _entry():
    return {"matcher": TOOL, "hooks": [{"type": "command", "command": sys.executable, "args": ARGS, "timeout": TIMEOUT}]}


def _is_ours(h):
    return isinstance(h, dict) and isinstance(h.get("args"), list) and h["args"][-4:] == ARGS[-4:]


def _load(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise HookError("hook.unreadable") from None
    try:
        data = json.loads(text) if text.strip() else {}
    except (ValueError, RecursionError):
        raise HookError("hook.unreadable") from None
    groups = data.get("hooks", {}) if isinstance(data, dict) else None
    if not isinstance(groups, dict) or not isinstance(groups.get(EVENT, []), list):
        raise HookError("hook.unreadable")
    return data


def _ours(data):
    """(group, entry) of every hook of ours."""
    groups = [g for g in data.get("hooks", {}).get(EVENT, []) if isinstance(g, dict) and isinstance(g.get("hooks"), list)]
    return [(g, h) for g in groups for h in g["hooks"] if _is_ours(h)]


def _without_ours(data):
    """Everything else stays as it is and where it is."""
    touched = [g for g, _ in _ours(data)]
    if not touched:
        return data
    groups = []
    for g in data["hooks"][EVENT]:
        if any(g is t for t in touched):
            g = {**g, "hooks": [h for h in g["hooks"] if not _is_ours(h)]}
            if not g["hooks"]:
                continue
        groups.append(g)
    hooks = {k: groups if k == EVENT else v for k, v in data["hooks"].items() if k != EVENT or groups}
    return {k: hooks if k == "hooks" else v for k, v in data.items() if k != "hooks" or hooks}


def backup_name(path):
    return f"{hashlib.sha256(str(path).encode('utf-8', 'replace')).hexdigest()[:12]}-{path.name}"


def _save(path, data):
    """Replaces the file in one step and keeps its permissions. The version before goes to the data folder: the file may hold secrets and lie in a repository."""
    path = Path(os.path.realpath(path))  # a settings file kept elsewhere through a link stays a link
    temp = path.with_name(path.name + ".knockpit-new")
    try:
        text = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if path.exists() and not os.access(path, os.W_OK):  # on macOS and Linux a read-only file could still be replaced
            raise PermissionError
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
        if path.exists():
            write_private(private_folder(data_folder() / "backup") / backup_name(path), path.read_text(encoding="utf-8-sig"))
        temp.unlink(missing_ok=True)
        with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(text)
        os.chmod(temp, mode)  # the mode given to os.open would be cut by the umask
        os.replace(temp, path)
    except (OSError, ValueError):
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)
        raise HookError("hook.unwritable") from None


def installed(project=None):
    return bool(_ours(_load(settings_file(project))))


def _works():
    """Would Claude Code be able to start the hook later?"""
    parts = [p.lower() for p in Path(sys.executable).parts]
    if "archive-v0" in parts or any({"uv", "pipx"} & set(pair) and {".cache", "cache", "caches"} & set(pair) for pair in zip(parts, parts[1:])):
        return False  # `uvx` and `pipx run` start from a cache that is cleaned up
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        r = subprocess.run([sys.executable, *ARGS[:3], "--version"], cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=20, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout.startswith(b"knockpit ")


def _check_project(project):
    if project and not Path(project).is_dir():
        raise HookError("hook.nofolder")


def install(project=None):
    _check_project(project)
    if not _works():
        raise HookError("hook.temporary")
    path = settings_file(project)
    data = _load(path)
    if [g for g, _ in _ours(data)] == [_entry()]:
        return path  # already there: writing again would only replace the copy of the version before
    data = _without_ours(data)
    data.setdefault("hooks", {}).setdefault(EVENT, []).append(_entry())
    _save(path, data)
    return path


def remove(project=None):
    """True if there was something to remove."""
    _check_project(project)
    path = settings_file(project)
    data = _load(path)
    clean = _without_ours(data)
    if clean != data:
        _save(path, clean)
    return clean != data
