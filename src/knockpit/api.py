"""What the endpoints do, apart from HTTP. Of paths, answers contain only the folder a chat runs in and what it asks permission for."""
import json
import logging
import os
import re
import threading
from pathlib import Path

from . import VERSION, files, hook, links, text as tx
from .i18n import t as tr
from .paths import claude_folder, private_folder, write_private
from .reader import iso
from .store import file_kind, shown_folder

log = logging.getLogger("knockpit")
DISMISSED_MAX = 500
HISTORY_DAYS = 14


class ApiError(Exception):
    """Shown to the person as it is."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Api:
    """`open_url` and `reveal` are None in tests: nothing opens outside."""

    def __init__(self, store, folder, archive, settings, held, open_url=None, reveal=None):
        self.store, self.folder, self.archive, self.settings, self.held = store, Path(folder), archive, settings, held
        self._open_url, self._reveal = open_url, reveal
        self._lock = threading.Lock()
        self.posts = {
            "/api/answer": (self.answer, {"job": str, "mark": str, "picks": list}),
            "/api/message": (self.message, {"job": str, "text": str}),
            "/api/stop": (self.stop, {"job": str}),
            "/api/dismiss": (self.dismiss, {"job": str, "mark": str}),
            "/api/start": (self.start, {"project": str, "text": str}),
            "/api/reveal": (self.reveal, {"job": str, "file": str}),
            "/api/usage-page": (self.usage_page, {}),
            "/api/hook": (self.set_hook, {"on": bool}),
            "/api/settings": (self.change_settings, None),
        }

    # ---- changes ----
    def post(self, path, body):
        if path not in self.posts:
            raise ApiError(404, "not found")
        action, fields = self.posts[path]
        if fields is not None and (set(body) != set(fields) or any(type(body[k]) is not t for k, t in fields.items())):
            raise ApiError(400, tr("error.request"))
        try:
            return action(body)
        except ValueError as e:
            raise ApiError(409, str(e) if " " in str(e) else tr("error.request")) from None
        except OSError as e:
            raise ApiError(500, e.args[0] if e.args and isinstance(e.args[0], str) else tr("error.save")) from None

    def _job(self, chat_id):
        j = self.store.job(chat_id)
        if not j:
            raise ApiError(404, tr("error.gone"))
        return j

    def _asked(self, body):
        j = self._job(body["job"])
        if j["status"] != "waiting" or not j["question"] or j["question"]["mark"] != body["mark"]:
            raise ApiError(409, tr("error.changed"))
        return j, j["question"]

    def answer(self, body):
        j, q = self._asked(body)
        if q["held"]:
            if self.held.answer(q["held"], body["picks"]):
                return {"way": "direct"}
            raise ApiError(409, tr("error.changed"))
        if q["kind"] == "permission" or q["window"]:
            raise ApiError(409, tr("error.window"))
        picks = body["picks"]
        if len(picks) != 1 or not isinstance(picks[0], dict) or set(picks[0]) - {"options", "text"}:
            raise ApiError(400, tr("error.request"))
        options, chosen = q["parts"][0]["options"], picks[0].get("options") or []
        if not isinstance(chosen, list) or any(type(i) is not int or not 0 <= i < len(options) for i in chosen):
            raise ApiError(400, tr("error.request"))
        words = [options[i]["name"] for i in chosen]
        if picks[0].get("text"):
            words.append(links.clean_text(picks[0]["text"]))
        return self._relay(j, "answer", links.clean_text(", ".join(words)))

    def message(self, body):
        return self._relay(self._job(body["job"]), "message", links.clean_text(body["text"]))

    def stop(self, body):
        j = self._job(body["job"])
        if j["status"] != "working":
            raise ApiError(409, tr("error.idle"))
        return self._relay(j, "stop")

    def _relay(self, j, kind, words=None):
        """No documented way writes into an existing chat: the text goes to a new chat, or to `claude --resume` by hand."""
        if self.settings["openIn"] == "terminal":
            return {"way": "terminal", "text": words, "command": links.resume_command(j["id"])}
        text = links.relay(j, kind, words)
        folder = j["folder"] if j["folder"] and os.path.isdir(j["folder"]) else self.store.project_folder(j["project"])
        opened = False
        if folder and self._open_url:
            self._open_url(links.new_chat(text, folder, "desktop"))
            opened = True
        return {"way": "chat", "opened": opened, "text": text}

    def dismiss(self, body):
        """"This is not a question": only for guessed ones."""
        j, q = self._asked(body)
        if q["certain"] or not q["raw"]:
            raise ApiError(409, tr("error.request"))
        path = self.folder / "dismissed.json"
        with self._lock:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                data = data if isinstance(data, dict) else {}
            except (OSError, ValueError, RecursionError):
                data = {}
            data.pop(j["id"], None)
            data[j["id"]] = q["raw"]
            private_folder(self.folder)
            write_private(path, json.dumps(dict(list(data.items())[-DISMISSED_MAX:])))
        self.store.scan()
        return {"ok": True}

    def start(self, body):
        text, folder = links.clean_text(body["text"]), self.store.project_folder(body["project"])
        if not folder:
            raise ApiError(409, tr("error.folder"))
        url = links.new_chat(text, folder, self.settings["openIn"])
        if self._open_url:
            self._open_url(url)
        return {"opened": bool(self._open_url), "text": text}

    def reveal(self, body):
        path = self.file(body["job"], body["file"])
        if self._reveal:
            self._reveal(path)
        return {"opened": bool(self._reveal)}

    def usage_page(self, body):
        if self._open_url:
            self._open_url(links.USAGE_PAGE)
        return {"opened": bool(self._open_url)}

    def change_settings(self, body):
        try:
            return self.settings.change(body)
        except ValueError:
            raise ApiError(400, tr("error.request")) from None

    def set_hook(self, body):
        try:
            hook.install() if body["on"] else hook.remove()
        except hook.HookError as e:
            raise ApiError(409, tr(str(e))) from None
        return self.about()

    # ---- reads ----
    def about(self):
        path = hook.settings_file()
        try:
            state, error = hook.installed(), None
        except hook.HookError as e:
            state, error = False, tr(str(e))
        shown = shown_folder(str(path))
        claude = claude_folder()
        return {"version": VERSION, "hook": {"on": state, "file": shown if shown.startswith("~") else path.name, "error": error},
                "claude": {"found": claude.is_dir(), "folder": shown_folder(str(claude))}, "settings": self.settings.on_screen()}

    def file(self, chat_id, file):
        """Path of a file, only if that chat sent it."""
        path = self.store.file_path(chat_id, file)
        if not path:
            sent = (files.full_path(f["path"], f["cwd"]) for f in (self.archive.chat(chat_id) or {}).get("files", ()))
            path = next((p for p in sent if p and files.file_id(p) == file), None)
        if not path:
            raise ApiError(404, tr("error.notsent"))
        state = files.check(path)
        if state != "ok":
            raise ApiError(*((404, tr("error.missing")) if state == "missing" else (403, tr("error.denied"))))
        return path

    def preview(self, chat_id, file):
        try:
            return files.preview(self.file(chat_id, file))
        except FileNotFoundError:
            raise ApiError(404, tr("error.missing")) from None
        except (ValueError, OSError):
            raise ApiError(422, tr("error.broken")) from None

    def _brief(self, c):
        pid, project = self.store.project_of(c["folder"] or "")
        return {"id": c["id"], "name": tx.shorten(tx.job_name(c["name"] or ""), tx.STEP_MAX) or tr("job.untitled"), "project": pid, "projectName": project}

    def search(self, query):
        return {"results": [{**self._brief(c), "time": iso(c["time"]), "who": c["who"], "snippet": c["snippet"], "count": c["count"]}
                            for c in self.archive.search(query[:200])], "index": self.archive.status()}

    def history(self, before=None):
        days = self.archive.days(before, HISTORY_DAYS + 1)  # one more than is shown, to know whether there is an older one
        return {"days": [{"day": d["day"], "chats": [{**self._brief(c), "first": iso(c["first"]), "last": iso(c["last"]), "messages": c["messages"]}
                                                      for c in d["chats"]]} for d in days[:HISTORY_DAYS]], "end": len(days) <= HISTORY_DAYS, "index": self.archive.status()}

    def chat(self, chat_id):
        c = self.archive.chat(chat_id)
        if not c:
            raise ApiError(404, tr("error.nochat"))
        sent = {}
        for f in c["files"]:
            path, name = files.full_path(f["path"], f["cwd"]), tx.basename(f["path"])
            sent[path or f["path"]] = {"kind": file_kind(name), "name": name, "id": files.file_id(path) if path else None,
                                       "exists": bool(path) and files.check(path) == "ok", "preview": files.preview_kind(name), "time": iso(f["time"])}
        return {**self._brief(c), "first": iso(c["first"]), "last": iso(c["last"]), "command": links.resume_command(c["id"]),
                "messages": [{"time": iso(m["time"]), "who": m["who"], "text": tx.plain(m["text"])} for m in c["messages"]],
                "files": sorted(sent.values(), key=lambda f: f["time"] or "", reverse=True)}

    def usage(self):
        """Claude Code keeps no documented record of the remaining quota; only the limits that were hit are known."""
        return {"limits": [{"time": iso(x["time"]), "resets": re.sub(r"^resets?\s+(?:at\s+)?", "", x["resets"] or "", flags=re.I) or None} for x in self.archive.limits()][:10]}
