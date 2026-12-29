"""Local server: only 127.0.0.1, only the Python standard library."""
import json
import logging
import mimetypes
import os
import queue
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from . import DEFAULT_PORT, VERSION, files, held as hd, i18n
from .api import ApiError
from .auth import target
from .notify import Notifier
from .reader import iso

log = logging.getLogger("knockpit")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png",
         ".txt": "text/plain; charset=utf-8"}
PAGE_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; media-src 'self'; connect-src 'self'; "
            "frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
PING = 15
QUEUE = 60        # every event is the whole snapshot; a client that reads nothing for a minute is dropped
BODY_MAX = 256 * 1024
CHUNK = 256 * 1024
ARCHIVE_EVERY = 30
PAUSE_MAX = 10  # seconds between two looks at the chats, at most
COOKIE_AGE = 30 * 86400


class Client:
    """One event stream."""

    def __init__(self, size=QUEUE):
        self.q = queue.Queue(maxsize=size)
        self.close = threading.Event()


class App:
    """Snapshot, event streams and background threads. Without `api` it only serves the demo page."""

    def __init__(self, web, port=DEFAULT_PORT, api=None, auth=None, agents=None, send=None):
        self.web, self.port = Path(web).resolve(), port
        self.api, self.auth, self.agents = api, auth, agents
        self.notifier = Notifier(api.folder / "notified.json", send) if api and send else None
        self._clients, self._lock = set(), threading.Lock()
        self.stopping, self.ready = threading.Event(), threading.Event()  # ready: the chats were read for the first time
        self._last_error = None

    def snapshot(self):
        if self.ready.is_set():
            s = self.api.store.snapshot()
        else:  # with a thousand chats the first look takes a while: the page opens meanwhile
            s = {"time": iso(time.time()), "lang": i18n.lang(), "reading": {"state": "loading", "unreadable": 0, "reason": None}, "jobs": [], "projects": [], "upcoming": None}
        s["settings"] = self.api.settings.on_screen()
        s["notifyError"] = self.notifier.last_error if self.notifier else None
        return s

    # ---- event streams ----
    def add_client(self, size=QUEUE):
        c = Client(size)
        with self._lock:
            self._clients.add(c)
        return c

    def drop_client(self, c):
        with self._lock:
            self._clients.discard(c)

    def client_count(self):
        with self._lock:
            return len(self._clients)

    def publish(self):
        with self._lock:  # the snapshot is taken inside: an older one must not follow a newer one
            packet = f"event: snapshot\ndata: {json.dumps(self.snapshot(), ensure_ascii=False)}\n\n".encode("utf-8", "replace")
            for c in list(self._clients):
                try:
                    c.q.put_nowait(packet)
                except queue.Full:  # its handler sees the flag and closes the connection
                    self._clients.discard(c)
                    c.close.set()

    # ---- background ----
    def start(self):
        if not self.api:
            return
        for name, loop in (("scan", self._scan_loop), ("archive", self._archive_loop), ("notify", self._notify_loop if self.notifier else None)):
            if loop:
                threading.Thread(target=loop, name=name, daemon=True).start()
        if self.agents:
            self.agents.start(self.stopping)

    def _scan_loop(self):
        pause = 0
        while not self.stopping.wait(pause):
            began = time.monotonic()
            self.safe_scan()
            pause = min(PAUSE_MAX, max(1.0, 4 * (time.monotonic() - began)))  # with very many chats it looks less often instead of keeping the computer busy

    def safe_scan(self):
        """An error does not stop the server; the same kind is logged once, without content."""
        try:
            changed = self.api.settings.reload()
            new, first = self.api.store.scan(), not self.ready.is_set()
            self.ready.set()
            for key, chat, since, questions in self.api.held.waiting():
                if self.api.store.answered_window(chat, since, questions):
                    self.api.held.release(key)
            if new is not None or changed or first:
                self.publish()
            self._last_error = None
        except Exception as e:
            if self._last_error != type(e).__name__:
                self._last_error = type(e).__name__
                log.error("scan failed: %s", self._last_error)

    def _archive_loop(self):
        while not self.stopping.is_set():
            began = time.monotonic()
            try:
                done = self.api.archive.scan(5)
            except Exception as e:
                done = True
                log.error("search index failed: %s", type(e).__name__)
            # an unfinished scan that returned early met an unreadable file: repeating at once would spin
            self.stopping.wait(0.2 if not done and time.monotonic() - began >= 5 else ARCHIVE_EVERY)

    def _notify_loop(self):
        """A thread of its own: showing a notification can take seconds."""
        before = None
        while not self.stopping.wait(1.0):
            if not self.ready.is_set():
                continue
            try:
                self.notifier.look(self.api.store.snapshot(), self.api.settings.on_screen())
            except Exception as e:
                log.error("notifying failed: %s", type(e).__name__)
            if self.notifier.last_error != before:
                before = self.notifier.last_error
                self.publish()

    def stop(self):
        self.stopping.set()
        with self._lock:
            for c in self._clients:
                c.close.set()

    def link(self, seconds=600, job=None):
        """Address that lets a browser in once."""
        query = {"k": self.auth.ticket(seconds)} if self.auth else {}
        if job:
            query["job"] = job
        return f"http://127.0.0.1:{self.port}/" + (f"?{urlencode(query, quote_via=quote)}" if query else "")


class Handler(BaseHTTPRequestHandler):
    server_version = "Knockpit/" + VERSION
    sys_version = ""
    timeout = 60  # for a connection that sends or takes nothing

    def log_message(self, *args):
        pass

    @property
    def app(self):
        return self.server.app

    def _reply(self, code, body, kind, extra=None):
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
                     "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin", **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code=200):
        self._reply(code, json.dumps(data, ensure_ascii=False).encode("utf-8", "replace"), "application/json; charset=utf-8")

    def _error(self, code, text):
        self._json({"error": text}, code)

    # ---- who is asking ----
    def _local(self):
        """Against DNS rebinding and other sites: Host, and Origin if there is one, must be this server."""
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"127.0.0.1:{self.app.port}", f"localhost:{self.app.port}"):
            return False
        origin = self.headers.get("Origin")
        return (origin is None or origin.lower() == f"http://{host}") and (self.headers.get("Sec-Fetch-Site") or "").lower() != "cross-site"

    def _known(self):
        """Does the browser carry the cookie? SimpleCookie gives up at the first odd cookie, and all programs on 127.0.0.1 share theirs."""
        pairs = (c.strip().partition("=") for c in (self.headers.get("Cookie") or "").split(";"))
        return bool(self.app.auth) and any(name == f"knockpit_{self.app.port}" and self.app.auth.cookie_ok(value) for name, _, value in pairs)

    def _from_page(self):
        """A change comes only from this page: same origin and a JSON body, which another site cannot send."""
        return (self._local() and (self.headers.get("Origin") or "").lower() == "http://" + (self.headers.get("Host") or "").lower()
                and (self.headers.get("Sec-Fetch-Site") or "same-origin").lower() == "same-origin"
                and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() == "application/json")

    # ---- GET ----
    def do_GET(self):
        self._guard(self._get)

    def _guard(self, action):
        try:
            action()
        except ApiError as e:
            self._error(e.code, str(e))
        except OSError:
            self.close_connection = True
        except Exception as e:
            log.error("request failed: %s %s", self.path.split("?")[0][:80].split("/")[1:3], type(e).__name__)  # no ids, queries or bodies in the log
            try:
                self._error(500, "server error")
            except OSError:
                pass

    def _get(self):
        if not self._local():
            return self._error(403, "forbidden")
        parts = urlsplit(self.path)
        path, query = unquote(parts.path), {k: v[0] for k, v in parse_qs(parts.query).items()}
        if path == "/api/health":
            return self._json({"app": "knockpit", "version": VERSION})
        if path == "/" and "k" in query and self.app.auth:
            return self._enter(query)
        if not (path.startswith("/api/") or path == "/events"):
            return self._static(path)
        if not self.app.api:
            return self._error(404, "not found")
        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "same-site":  # a page on another port of this computer
            return self._error(403, "forbidden")
        if not self._known():
            return self._error(401, "unknown browser")
        if path == "/events":
            return self._events()
        api, p = self.app.api, path.strip("/").split("/")
        if path == "/api/snapshot":
            return self._json(self.app.snapshot())
        if path == "/api/search":
            return self._json(api.search(query.get("q", "")))
        if path == "/api/history":
            return self._json(api.history(query.get("before")))
        if path == "/api/usage":
            return self._json(api.usage())
        if path == "/api/about":
            return self._json(api.about())
        if len(p) == 3 and p[1] == "chat":
            return self._json(api.chat(p[2]))
        if len(p) == 4 and p[1] == "preview":
            return self._json(api.preview(p[2], p[3]))
        if len(p) == 4 and p[1] == "file":
            return self._file(api.file(p[2], p[3]))
        self._error(404, "not found")

    def _enter(self, query):
        """A good ticket becomes a cookie; the ticket disappears from the address bar either way."""
        extra = {"Location": "/" + (f"?job={quote(query['job'], safe='')}" if "job" in query else "")}
        if self.app.auth.redeem(query["k"]):
            extra["Set-Cookie"] = f"knockpit_{self.app.port}={self.app.auth.cookie}; Path=/; HttpOnly; SameSite=Strict; Max-Age={COOKIE_AGE}"
        self._reply(303, b"", "text/plain", extra)

    def _file(self, path):
        try:
            f, size = files.open_file(path)
        except OSError:
            raise ApiError(404, i18n.t("error.missing")) from None
        with f:
            span = files.byte_range(self.headers.get("Range"), size)
            if span == "invalid":
                return self._reply(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
            first, last = span or (0, size - 1)
            self.send_response(206 if span else 200)
            for k, v in files.headers(Path(path).name).items():
                self.send_header(k, v)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(last - first + 1))
            if span:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.end_headers()
            f.seek(first)
            left = last - first + 1
            while left > 0 and (piece := f.read(min(CHUNK, left))):
                self.wfile.write(piece)
                left -= len(piece)
            if left > 0:  # the file got shorter meanwhile
                self.close_connection = True

    def _static(self, path):
        parts = [p for p in path.split("/") if p] or ["index.html"]
        if any(p in (".", "..") or set(p) & set("\\:\x00") for p in parts):
            return self._error(404, "not found")
        target = self.app.web.joinpath(*parts)
        try:
            target.resolve().relative_to(self.app.web)
            body = target.read_bytes()
        except (ValueError, OSError):
            return self._error(404, "not found")
        kind = TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._reply(200, body, kind, {"Content-Security-Policy": PAGE_CSP, "Cache-Control": "no-cache"})

    def _events(self):
        c = self.app.add_client()
        try:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(f"event: snapshot\ndata: {json.dumps(self.app.snapshot(), ensure_ascii=False)}\n\n".encode("utf-8", "replace"))
            self.wfile.flush()
            wrote = time.monotonic()
            while not c.close.is_set():
                try:
                    packet = c.q.get(timeout=1.0)
                except queue.Empty:
                    if time.monotonic() - wrote < PING:
                        continue
                    packet = b": ping\n\n"
                self.wfile.write(packet)
                self.wfile.flush()
                wrote = time.monotonic()
        finally:
            self.app.drop_client(c)

    # ---- POST ----
    def do_POST(self):
        self._guard(self._post)

    def _post(self):
        self.close_connection = True
        size = self.headers.get("Content-Length") or ""
        if not size.isascii() or not size.isdigit() or int(size) > BODY_MAX:
            return self._error(413 if size.isdigit() else 411, "bad size")
        self.connection.settimeout(10)
        raw, path = self.rfile.read(int(size)), urlsplit(self.path).path
        if not self.app.api:
            return self._error(404, "not found")
        if path.startswith("/hook/"):
            return self._signed(path, raw)
        if not self._from_page():
            return self._error(403, "forbidden")
        if not self._known():
            return self._error(401, "unknown browser")
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            raise ApiError(400, i18n.t("error.request"))
        answer = self.app.api.post(path, body)
        if self.app.ready.is_set():  # the first look at the chats can take longer than the page waits
            self.app.safe_scan()
        self.app.publish()
        self._json(answer)

    def _signed(self, path, raw):
        """Requests of the hook and of a second `knockpit` command."""
        once = self.headers.get("X-Knockpit-Nonce") or ""
        if (not self._local() or self.headers.get("Origin") is not None
                or not self.app.auth.signed_ok(target(self.app.port, path), once, raw, self.headers.get("X-Knockpit-Signature") or "")):
            return self._error(403, "forbidden")
        try:
            body = json.loads(raw)
            if path == "/hook/hello":
                reply = {"state": "here"}
            elif path == "/hook/ticket":
                reply = {"url": self.app.link()}
            elif path == "/hook/stop":
                reply = {"state": "stopping", "pid": os.getpid()}
            elif path == "/hook/question":
                key, chat, questions = body["id"], body["chat"], hd.check_questions(body["questions"])
                if not all(isinstance(x, str) and 0 < len(x) <= 200 for x in (key, chat)):
                    raise ValueError
                reply = self.app.api.held.wait(key, chat, questions, self._hung_up)
            else:
                return self._error(404, "not found")
        except (ValueError, KeyError, TypeError, RecursionError):
            return self._error(400, "bad request")
        out = json.dumps(reply).encode("utf-8")
        self._reply(200, out, "application/json", {"X-Knockpit-Signature": self.app.auth.reply_signature(once, out)})
        if path == "/hook/stop":
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        if reply.get("state") == "answer":
            self.app.api.held.delivered(key)

    def _hung_up(self):
        """Did the hook end, because the question was answered in Claude itself?"""
        if self.app.stopping.is_set():
            return True
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # with the default of 5 Windows refuses connections when the page asks for all its modules at once
    allow_reuse_address = os.name != "nt"  # on Windows SO_REUSEADDR would let a second server take the same port

    def server_bind(self):
        """HTTPServer also looks up the name of 127.0.0.1 here, which takes 35 seconds on some Macs. Nothing uses it."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def make_server(port):
    """Binds the port first, so nothing else starts if it is taken. port=0 picks a free one."""
    return _Server(("127.0.0.1", port), Handler)
