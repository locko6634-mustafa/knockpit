"""A server in this process, on a free port, with made-up chats and folders. Nothing opens outside."""
import http.client
import json
import os
import threading
import time
from pathlib import Path
from unittest import mock

import helpers as h
from knockpit import hook
from knockpit.api import Api
from knockpit.archive import Archive
from knockpit.auth import Auth, load_key, nonce, sign, target
from knockpit.held import Held
from knockpit.server import App, make_server
from knockpit.settings import Settings

COLOURS = [{"question": "Which colour?", "header": "Colour", "multiSelect": False,
            "options": [{"label": "Blue (Recommended)", "description": "Calm"}, {"label": "Red", "description": "Loud"}]}]


def until(check, seconds=10, pause=0.05):
    """Waits for something that happens in another thread or process; returns the last value."""
    end = time.monotonic() + seconds
    while not (value := check()) and time.monotonic() < end:
        time.sleep(pause)
    return value


class HomeTest(h.StoreTest):
    """The home folder, the folder of Claude Code and the data folder are all temporary."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.data = self.tmp / "data"
        env = {"CLAUDE_CONFIG_DIR": str(self.root), "KNOCKPIT_HOME": str(self.data), "HOME": str(self.home), "USERPROFILE": str(self.home)}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(Path, "home", return_value=self.home)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(h.i18n.set_lang, "en")


class ServerTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.web = self.tmp / "web"
        (self.web / "js").mkdir(parents=True)
        (self.web / "index.html").write_text("<h1>Welcome</h1>", encoding="utf-8")
        (self.web / "js" / "main.js").write_text("export const a = 1;", encoding="utf-8")
        (self.web / "style.css").write_text("body{}", encoding="utf-8")
        (self.tmp / "secret.txt").write_text("top secret", encoding="utf-8")
        self.make_chats()
        self.data.mkdir()
        (self.data / "config.json").write_text(json.dumps({"openIn": "desktop"}), encoding="utf-8")
        self.settings = Settings(self.data)
        self.held = Held(now=lambda: self.clock)
        self.chats = self.store(settings=self.settings, held=self.held.open, own_dismissed=self.data / "dismissed.json")
        self.archive = Archive(self.data, self.root / "projects", now=lambda: self.clock)
        self.opened, self.revealed = [], []
        self.api = Api(self.chats, self.data, self.archive, self.settings, self.held, self.opened.append, self.revealed.append)
        self.auth = Auth(load_key(self.data, create=True))
        self.httpd = make_server(0)
        self.port = self.httpd.server_address[1]
        self.app = self.httpd.app = App(self.web, self.port, self.api, self.auth)
        self.app.safe_scan()
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.shut)

    def make_chats(self):
        self.chat("asking", [h.request(), h.text("Shall I go on?")])

    def shut(self):
        self.app.stop()
        self.httpd.shutdown()
        self.httpd.server_close()

    # ---- requests ----
    @property
    def cookie(self):
        return f"knockpit_{self.port}={self.auth.cookie}"

    def raw(self, method, path, body=None, headers=None):
        """Only the given headers are sent (Host too, unless it is given)."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def get(self, path, **headers):
        code, _, body = self.raw("GET", path, headers={"Cookie": self.cookie, **headers})
        return code, json.loads(body)

    def page_headers(self, **changed):
        """Headers the page sends with a change; `None` leaves one out, `_` stands for `-`."""
        out = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin", "Cookie": self.cookie}
        out.update({k.replace("_", "-"): v for k, v in changed.items()})
        return {k: v for k, v in out.items() if v is not None}

    def post(self, path, body, **changed):
        code, _, raw = self.raw("POST", path, json.dumps(body), self.page_headers(**changed))
        return code, json.loads(raw)

    def signed_headers(self, path, body, once=None, key=None, port=None):
        once = once or nonce()
        signature = sign(key or load_key(self.data), "ask", target(port or self.port, path), once, body)
        return {"Content-Type": "application/json", "X-Knockpit-Nonce": once, "X-Knockpit-Signature": signature}

    def job(self, chat_id):
        return h.jobs(self.get("/api/snapshot")[1]).get(chat_id)


def permission_request(chat, questions=COLOURS, **changed):
    """What Claude Code gives the hook on its standard input."""
    return {"session_id": chat, "transcript_path": "/x/a.jsonl", "cwd": h.CWD, "permission_mode": "default", "hook_event_name": hook.EVENT,
            "tool_name": hook.TOOL, "tool_input": {"questions": questions}, **changed}
