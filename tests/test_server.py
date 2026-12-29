"""HTTP: who is let in, static files, event streams."""
import http.client
import json
import os
import socket
import threading
import time
import unittest
from unittest import mock

import helpers as h
from knockpit import client, server
from knockpit.auth import Auth, load_key, nonce, sign
from server_helpers import COLOURS, ServerTest, until

READS = ("/api/snapshot", "/api/search?q=x", "/api/history", "/api/usage", "/api/about", "/api/chat/asking", "/api/preview/asking/x", "/api/file/asking/x",
         "/events", "/api/none", "/api/")


class DoorTest(ServerTest):
    """Every way in."""

    def code(self, method, path, body=None, **headers):
        return self.raw(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})[0]

    def test_start_does_not_look_up_names(self):
        """On some Macs the lookup of 127.0.0.1 takes 35 seconds."""
        with mock.patch("socket.getfqdn", side_effect=AssertionError):
            server.make_server(0).server_close()

    def test_only_loopback(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_health_says_little(self):
        code, head, body = self.raw("GET", "/api/health")
        self.assertEqual((code, set(json.loads(body))), (200, {"app", "version"}))
        self.assertTrue(client.health(self.port))
        self.assertFalse(client.health(1, timeout=0.3))
        for k in ("X-Content-Type-Options", "Content-Security-Policy", "Cross-Origin-Resource-Policy"):
            self.assertIn(k, head)

    def test_nothing_without_the_cookie(self):
        other = Auth("j" * 43).cookie
        for path in READS:
            for cookie in (None, "", f"knockpit_{self.port}=", f"knockpit_{self.port}={other}", f"knockpit={self.auth.cookie}",
                           f"knockpit_{self.port + 1}={self.auth.cookie}", f"knockpit_{self.port}=\xff"):
                code, _, body = self.raw("GET", path, headers={} if cookie is None else {"Cookie": cookie.encode("latin-1")})
                self.assertEqual((code, json.loads(body)), (401, {"error": "unknown browser"}), (path, cookie))
        for path in [*self.api.posts, "/api/none", "/"]:
            code, _, body = self.raw("POST", path, b"{}", self.page_headers(Cookie=None))
            self.assertEqual((code, json.loads(body)), (401, {"error": "unknown browser"}), path)
        self.assertEqual((self.opened, self.revealed), ([], []))

    def test_cookies_of_other_local_apps(self):
        """Cookies do not know about ports: every program on 127.0.0.1 shares them, whatever they look like."""
        for around in ('a={"x": 1}; %s', 'a="b; %s', "a; %s; b", "a b=c, d; %s", "=; %s", "%s; a={}", "[x]=1;%s", 'a="\\";%s'):
            code, _, _ = self.raw("GET", "/api/snapshot", headers={"Cookie": around % self.cookie})
            self.assertEqual(code, 200, around)

    def test_host(self):
        good = {"Cookie": self.cookie}
        for host in ("evil.example.com", f"evil.example.com:{self.port}", "127.0.0.1", f"127.0.0.1:{self.port + 1}", f"127.0.0.1:{self.port}.example.com", ""):
            for path in ("/", "/api/health", "/api/snapshot", "/events", "/style.css"):
                self.assertEqual(self.code("GET", path, **good, Host=host), 403, (host, path))
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"LOCALHOST:{self.port}"):
            self.assertEqual(self.code("GET", "/api/snapshot", **good, Host=host), 200, host)
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            s.sendall(b"GET /api/health HTTP/1.0\r\n\r\n")
            self.assertTrue(s.recv(100).startswith(b"HTTP/1.0 403"))

    def test_origin_and_fetch_site_of_reads(self):
        for headers in ({"Origin": "https://evil.example.com"}, {"Origin": "null"}, {"Origin": "http://localhost:3000"}, {"Origin": f"https://127.0.0.1:{self.port}"},
                        {"Origin": f"http://localhost:{self.port}"}, {"Sec-Fetch-Site": "cross-site"}):
            for path in ("/api/snapshot", "/events", "/"):
                self.assertEqual(self.raw("GET", path, headers={"Cookie": self.cookie, **headers})[0], 403, headers)
        for headers in ({"Origin": f"http://127.0.0.1:{self.port}"}, {"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}):
            self.assertEqual(self.get("/api/snapshot", **headers)[0], 200, headers)

    def test_changes_come_only_from_the_page(self):
        for changed in ({"Origin": None}, {"Origin": "http://evil.example.com"}, {"Origin": "null"}, {"Origin": f"http://localhost:{self.port}"},
                        {"Content_Type": "text/plain"}, {"Content_Type": None}, {"Content_Type": "application/x-www-form-urlencoded"},
                        {"Sec_Fetch_Site": "cross-site"}, {"Sec_Fetch_Site": "same-site"}, {"Sec_Fetch_Site": "none"}, {"Host": "evil.example.com"}):
            for cookie in (self.cookie, None):
                self.assertEqual(self.post("/api/settings", {"notify": False}, Cookie=cookie, **changed)[0], 403, changed)
        self.assertTrue(self.settings["notify"])
        self.assertEqual(self.post("/api/settings", {"notify": False}, Content_Type="application/json; charset=utf-8", Sec_Fetch_Site=None)[0], 200)

    def test_other_methods(self):
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"):
            # without a body: it would stay unread, and Windows sometimes throws the answer away then
            self.assertEqual(self.raw(method, "/api/settings", None, self.page_headers())[0], 501, method)

    def test_body_size(self):
        for size, wanted in (("999999999", 413), (str(server.BODY_MAX + 1), 413), ("-1", 411), ("x", 411), ("\xb2", 413), (None, 411)):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
                line = "" if size is None else f"Content-Length: {size}\r\n"
                s.sendall(f"POST /api/settings HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n{line}\r\n".encode("latin-1"))
                self.assertTrue(s.recv(100).startswith(f"HTTP/1.0 {wanted}".encode()), size)

    def test_odd_address(self):
        with socket.create_connection(("127.0.0.1", self.port), 5) as c:
            c.sendall(f"GET http://[/ HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n".encode())
            self.assertIn(b" 500 ", c.recv(65536).split(b"\r\n")[0])

    # ---- the ticket ----
    def test_ticket_becomes_a_cookie_once(self):
        path = self.app.link(job="a b/&\r\nX: 1").split(str(self.port), 1)[1]
        code, head, _ = self.raw("GET", path)
        self.assertEqual((code, head["Location"]), (303, "/?job=a%20b%2F%26%0D%0AX%3A%201"))
        self.assertNotIn("X", head)
        for part in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(part, head["Set-Cookie"])
        self.assertEqual(self.raw("GET", "/api/snapshot", headers={"Cookie": head["Set-Cookie"].split(";")[0]})[0], 200)
        code, head, _ = self.raw("GET", path)
        self.assertEqual((code, "Set-Cookie" in head), (303, False))
        code, head, _ = self.raw("GET", "/?k=wrong")
        self.assertEqual((code, head["Location"], "Set-Cookie" in head), (303, "/", False))

    def test_foreign_site_does_not_use_up_a_ticket(self):
        path = self.app.link().split(str(self.port), 1)[1]
        self.assertEqual(self.raw("GET", path, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertIn("Set-Cookie", self.raw("GET", path)[1])

    # ---- signed requests ----
    def signed(self, path="/hook/ticket", body=b"{}", **more):
        headers = {**self.signed_headers(path, body, more.pop("once", None), more.pop("key", None), more.pop("port", None)), **more}
        return self.raw("POST", path, body, headers)

    def test_signed_ticket(self):
        code, _, body = self.signed()
        self.assertEqual(code, 200)
        self.assertIn("Set-Cookie", self.raw("GET", json.loads(body)["url"].split(str(self.port), 1)[1])[1])

    def test_bad_signed_requests(self):
        now = int(time.time())
        for name, more in (("other key", {"key": "j" * 43}), ("old", {"once": f"{now - 70}.x"}), ("future", {"once": f"{now + 70}.x"}), ("no time", {"once": "x"}),
                           ("no signature", {"X-Knockpit-Signature": ""}), ("odd signature", {"X-Knockpit-Signature": b"\xff\xfe"}),
                           ("own origin", {"Origin": f"http://127.0.0.1:{self.port}"}), ("foreign origin", {"Origin": "http://evil.example.com"}),
                           ("host", {"Host": "evil.example.com"}), ("fetch", {"Sec-Fetch-Site": "cross-site"}), ("another server", {"port": self.port + 1})):
            code, _, body = self.signed(**more)
            self.assertEqual((code, json.loads(body)), (403, {"error": "forbidden"}), name)
        self.assertEqual(self.raw("POST", "/hook/ticket", b"{}", self.page_headers(Origin=None))[0], 403)  # the cookie is not enough

    def test_replay(self):
        headers = self.signed_headers("/hook/ticket", b"{}")
        self.assertEqual([self.raw("POST", "/hook/ticket", b"{}", headers)[0] for _ in range(2)], [200, 403])

    def test_bad_questions(self):
        good = {"id": "a", "chat": "b", "questions": COLOURS}
        for body in (b"", b"[]", b"5", b"{", b"[" * 100_000, *(json.dumps({**good, **x}).encode() for x in (
                {"id": 5}, {"id": ""}, {"chat": "x" * 201}, {"questions": []}, {"questions": None}))):
            self.assertEqual(self.signed("/hook/question", body)[0], 400, body[:60])
        self.assertEqual(self.signed("/hook/none")[0], 404)
        self.assertEqual(self.held.open(), {})

    # ---- the client ----
    def test_client(self):
        self.assertTrue(client.ask(self.port, "/hook/ticket", {}, 5)["url"].startswith(f"http://127.0.0.1:{self.port}/?k="))
        self.assertTrue(client.known(self.port))
        self.assertFalse(client.known(self.port, self.tmp / "other"))
        self.assertIsNone(client.ask(self.port, "/hook/none", {}, 5))
        self.assertIsNone(client.ask(self.port, "/hook/ticket", {}, 5, self.tmp / "other"))  # no key there
        load_key(self.tmp / "other", create=True)
        self.assertIsNone(client.ask(self.port, "/hook/ticket", {}, 5, self.tmp / "other"))

    def test_running_port(self):
        self.assertIsNone(client.running_port())
        for raw, wanted in (("{", None), ("[]", None), ('{"port": "80"}', None), ('{"port": true}', None), ('{"port": 70000}', None), ('{"port": 8123}', 8123)):
            (self.data / "server.json").write_text(raw, encoding="utf-8")
            self.assertEqual(client.running_port(), wanted, raw)


class ForgedServerTest(ServerTest):
    """Another program sits on the port: the client must not believe it."""

    def fake(self, reply):
        s = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(s.close)

        def serve():
            try:
                c, _ = s.accept()
            except OSError:
                return
            with c:
                raw = b""
                while not raw.endswith(b"\r\n\r\n{}"):  # closing with unread bytes would throw the reply away
                    raw += c.recv(65536)
                head = dict(line.split(": ", 1) for line in raw.split(b"\r\n\r\n")[0].decode().split("\r\n")[1:])
                c.sendall(reply(head))
        threading.Thread(target=serve, daemon=True).start()
        return s.getsockname()[1]

    @staticmethod
    def http(body, signature=None):
        line = b"" if signature is None else b"X-Knockpit-Signature: " + signature + b"\r\n"
        return b"HTTP/1.0 200 OK\r\n" + line + b"\r\n" + body

    def test_replies(self):
        key, body = load_key(self.data), b'{"state": "answer", "answers": {"Which colour?": "Red"}}'
        cases = {
            "unsigned": (lambda head: self.http(body), None),
            "wrong key": (lambda head: self.http(body, sign("j" * 43, "reply", head["X-Knockpit-Nonce"], body).encode()), None),
            "request signature sent back": (lambda head: self.http(body, head["X-Knockpit-Signature"].encode()), None),
            "reply to another request": (lambda head: self.http(body, sign(key, "reply", nonce(), body).encode()), None),
            "not ascii": (lambda head: self.http(body, b"\xff"), None),
            "not http": (lambda head: b"hello\r\n", None),
            "signed but no object": (lambda head: self.http(b"[]", sign(key, "reply", head["X-Knockpit-Nonce"], b"[]").encode()), None),
            "good": (lambda head: self.http(body, sign(key, "reply", head["X-Knockpit-Nonce"], body).encode()), json.loads(body)),
        }
        for name, (reply, wanted) in cases.items():
            self.assertEqual(client.ask(self.fake(reply), "/hook/question", {}, 5), wanted, name)

    def test_request_cannot_be_passed_on_to_the_real_server(self):
        """A program on the usual port gets the signed request of a second `knockpit`; the real server runs on another port."""
        caught = []
        self.assertIsNone(client.ask(self.fake(lambda head: caught.append(head) or b""), "/hook/ticket", {}, 5))
        headers = {k: v for k, v in caught[0].items() if k.startswith(("X-", "Content-Type"))}
        self.assertEqual(self.raw("POST", "/hook/ticket", b"{}", headers)[0], 403)


class StaticTest(ServerTest):
    def page(self, path):
        return self.raw("GET", path)

    def test_static(self):
        code, head, body = self.page("/")
        self.assertEqual((code, body, head["Cache-Control"]), (200, b"<h1>Welcome</h1>", "no-cache"))
        self.assertIn("frame-ancestors 'none'", head["Content-Security-Policy"])
        for path, kind in (("/", "text/html"), ("/js/main.js", "text/javascript"), ("/style.css?v=1", "text/css")):
            self.assertTrue(self.page(path)[1]["Content-Type"].startswith(kind), path)
        for path in ("/none.html", "/js", "/js/"):
            self.assertEqual(self.page(path)[0], 404, path)

    def test_no_way_out_of_the_folder(self):
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/js/../../secret.txt", "/..%5Csecret.txt", "/C:/Windows/win.ini", "//C:/Windows/win.ini",
                     "/%00", "/index.html%00", "/index.html::$DATA", "//etc/passwd", "/etc/passwd"):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:  # raw: no library tidies the path
                s.sendall(f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
                raw = b"".join(iter(lambda: s.recv(4096), b""))
            self.assertTrue(raw.startswith(b"HTTP/1.0 404"), path)
            self.assertNotIn(b"secret", raw)

    @unittest.skipIf(os.name == "nt", "needs a link")
    def test_link_out_of_the_folder(self):
        (self.web / "out.txt").symlink_to(self.tmp / "secret.txt")
        self.assertEqual(self.page("/out.txt")[0], 404)

    def test_real_page_folder_is_complete(self):
        from knockpit import cli
        self.app.web = cli.WEB
        self.assertEqual(self.page("/i18n/en.json")[0], 200)


class EventsTest(ServerTest):
    def stream(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request("GET", "/events", headers={"Cookie": self.cookie})
        return c.getresponse()

    @staticmethod
    def event(r):
        self_ = [r.readline().decode() for _ in range(3)]
        assert self_[0] == "event: snapshot\n" and self_[2] == "\n", self_
        return json.loads(self_[1][len("data: "):])

    def test_first_event_and_changes(self):
        r = self.stream()
        self.assertEqual((r.status, r.getheader("Content-Type"), r.getheader("Cache-Control")), (200, "text/event-stream", "no-cache"))
        self.assertEqual(h.jobs(self.event(r))["asking"]["status"], "waiting")
        self.assertEqual(self.app.client_count(), 1)
        self.chat("asking", [h.request("Yes", h.NOW + 1), h.text("Finished.", h.NOW + 1)])
        self.app.safe_scan()
        self.assertEqual(h.jobs(self.event(r))["asking"]["status"], "done")
        self.assertEqual(self.post("/api/settings", {"notify": False})[0], 200)
        self.assertFalse(self.event(r)["settings"]["notify"])

    def test_no_change_no_event(self):
        c = self.app.add_client()
        self.app.safe_scan()
        self.assertTrue(c.q.empty())

    def test_gone_client_is_dropped(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/events", headers={"Cookie": self.cookie})
        r = c.getresponse()
        self.event(r)
        r.close()
        c.close()
        self.assertTrue(until(lambda: self.app.publish() or self.app.client_count() == 0))

    def test_slow_client_is_closed(self):
        c = self.app.add_client(size=2)
        for _ in range(3):
            self.app.publish()
        self.assertTrue(c.close.is_set())
        self.assertEqual(self.app.client_count(), 0)

    def test_close_flag_ends_the_stream(self):
        r = self.stream()
        self.event(r)
        self.app.stop()
        self.assertEqual(r.read(), b"")

    def test_ping(self):
        with mock.patch.object(server, "PING", 0):
            r = self.stream()
            self.event(r)
            self.assertEqual(r.readline(), b": ping\n")

    def test_events_arrive_in_order(self):
        """A snapshot taken earlier must not be sent after a later one: the screen would stay old."""
        c, second, taken = self.app.add_client(), threading.Event(), []

        def snapshot():
            taken.append(1)
            n = len(taken)
            if n == 1:
                threading.Thread(target=lambda: (self.app.publish(), second.set()), daemon=True).start()
                second.wait(0.5)
            return {"n": n}
        with mock.patch.object(self.app, "snapshot", snapshot):
            self.app.publish()
            self.assertTrue(second.wait(5))
        packets = [json.loads(c.q.get(timeout=5).decode().split("data: ")[1])["n"] for _ in range(2)]
        self.assertEqual(packets, [1, 2])


class AppTest(ServerTest):
    def test_many_connections_at_once(self):
        """A page asks for dozens of modules at the same time; those not accepted yet must wait in line."""
        httpd = server.make_server(0)
        self.addCleanup(httpd.server_close)
        httpd.app = self.app
        port, sockets, errors = httpd.server_address[1], [], []

        def connect():
            try:
                sockets.append(socket.create_connection(("127.0.0.1", port), timeout=5))
            except OSError as e:
                errors.append(e)
        threads = [threading.Thread(target=connect) for _ in range(80)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        for s in sockets:
            self.addCleanup(s.close)
        self.assertEqual((len(sockets), errors), (80, []))
        with mock.patch.object(self.app, "port", port):
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            self.addCleanup(httpd.shutdown)
            for s in sockets:
                s.sendall(f"GET /style.css HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            for s in sockets:
                self.assertTrue(s.recv(4096).startswith(b"HTTP/1.0 200"))

    def test_taken_port(self):
        with self.assertRaises(OSError):
            server.make_server(self.port)

    def test_scan_error_is_logged_once_without_content(self):
        with mock.patch.object(self.chats, "scan", side_effect=ValueError("private words")), self.assertLogs("knockpit", "ERROR") as logs:
            for _ in range(3):
                self.app.safe_scan()
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("private", logs.output[0])

    def test_server_error_says_and_logs_nothing_private(self):
        with mock.patch.object(self.api, "search", side_effect=RuntimeError("private words")), self.assertLogs("knockpit", "ERROR") as logs:
            self.assertEqual(self.get("/api/search?q=hidden"), (500, {"error": "server error"}))
        self.assertNotIn("private", logs.output[0])
        self.assertNotIn("hidden", logs.output[0])

    def test_answered_window_frees_the_hook(self):
        self.chat("w", [h.request(), h.tool("AskUserQuestion", {"questions": COLOURS})])
        self.open_chat("w", "waiting")
        replies = []
        t = threading.Thread(target=lambda: replies.append(client.ask(self.port, "/hook/question", {"id": "q", "chat": "w", "questions": COLOURS}, 30)), daemon=True)
        t.start()
        until(self.held.open)
        self.app.safe_scan()
        self.assertEqual(self.job("w")["question"]["held"], "q")
        self.chat("w", [h.result(t=h.NOW + 1)])
        self.open_chat("w", "busy")
        self.app.safe_scan()
        t.join(5)
        self.assertEqual(replies, [{"state": "release"}])
        self.app.safe_scan()
        self.assertIsNone(self.job("w")["question"])

    def test_two_windows_of_one_chat(self):
        """The answer to one of them must not take the other from the screen."""
        sizes = [{"question": "Which size?", "options": [{"label": "S"}, {"label": "L"}]}]
        self.chat("w", [h.request(), h.tool("AskUserQuestion", {"questions": COLOURS}, key="a"), h.tool("AskUserQuestion", {"questions": sizes}, key="b")])
        self.open_chat("w", "waiting")
        replies = {}
        ask = lambda key, q: replies.update({key: client.ask(self.port, "/hook/question", {"id": key, "chat": "w", "questions": q}, 30)})  # noqa: E731
        threads = [threading.Thread(target=ask, args=x, daemon=True) for x in (("a", COLOURS), ("b", sizes))]
        for t, n in zip(threads, (1, 2)):
            t.start()
            until(lambda n=n: len(self.held.waiting()) == n)
        self.app.safe_scan()
        q = self.job("w")["question"]
        self.assertEqual((q["held"], q["text"]), ("b", "Which size?"))
        self.assertEqual(self.post("/api/answer", {"job": "w", "mark": q["mark"], "picks": [{"options": [1], "text": ""}]}), (200, {"way": "direct"}))
        self.chat("w", [h.result("b", h.NOW + 1)])
        self.app.safe_scan()
        q = self.job("w")["question"]
        self.assertEqual((q["held"], q["text"]), ("a", "Which colour?"))
        self.assertEqual(self.post("/api/answer", {"job": "w", "mark": q["mark"], "picks": [{"options": [0], "text": ""}]}), (200, {"way": "direct"}))
        [t.join(5) for t in threads]
        self.assertEqual({k: v["answers"] for k, v in replies.items()}, {"a": {"Which colour?": "Blue (Recommended)"}, "b": {"Which size?": "L"}})

    def test_page_opens_before_the_chats_are_read(self):
        app = server.App(self.web, self.port, self.api, self.auth)
        s = app.snapshot()
        self.assertEqual((s["reading"], s["jobs"], set(s)), ({"state": "loading", "unreadable": 0, "reason": None}, [], set(self.app.snapshot())))
        app.safe_scan()
        self.assertEqual((app.snapshot()["reading"]["state"], len(app.snapshot()["jobs"])), ("ok", 1))

    def test_page_on_another_port_reads_nothing(self):
        for path in ("/api/snapshot", "/events", "/api/search?q=x"):
            self.assertEqual(self.raw("GET", path, headers={"Cookie": self.cookie, "Sec-Fetch-Site": "same-site"})[0], 403, path)

    def test_a_slow_look_does_not_delay_the_next_for_long(self):
        app, pauses = server.App(self.web, self.port, self.api, self.auth), []
        with mock.patch.object(app, "safe_scan"), mock.patch.object(server.time, "monotonic", side_effect=[0, 0.1, 10, 11, 100, 200]), \
                mock.patch.object(app.stopping, "wait", side_effect=lambda t: pauses.append(t) or len(pauses) > 3):
            app._scan_loop()
        self.assertEqual(pauses, [0, 1.0, 4, server.PAUSE_MAX])

    def test_cookie_ends_with_the_server(self):
        """Another program could take the port and be asked by a page that is still open."""
        self.assertFalse(Auth(load_key(self.data)).cookie_ok(self.auth.cookie))

    def test_background_threads(self):
        """The loops see a change, notify about it and end when the server stops."""
        shown = []
        self.settings.change({"notify": True, "notifyMaybe": True})
        app = server.App(self.web, self.port, self.api, self.auth, send=lambda *given: shown.append(given))
        with mock.patch("knockpit.notify.SETTLE", 0):
            app.start()
            self.assertTrue(until(lambda: shown))
            self.chat("later", [h.request(), h.text("Finished.")])
            self.clock += 6  # new files are looked for every few seconds of the store's clock
            self.assertTrue(until(lambda: "later" in h.jobs(self.chats.snapshot())))
            self.assertTrue(until(lambda: self.archive.search("shall")))
            app.stop()
        self.assertEqual(shown[0][2], "asking")
        self.assertTrue(until(lambda: not {"scan", "archive", "notify"} & {t.name for t in threading.enumerate()}))

    def test_demo_serves_only_the_page(self):
        self.httpd.app = server.App(self.web, self.port)
        self.assertEqual(self.raw("GET", "/?demo")[0], 200)
        self.assertEqual(self.raw("GET", "/?k=x")[0], 200)
        for path in READS:
            self.assertEqual(self.raw("GET", path)[0], 404, path)
        for path in ("/api/settings", "/hook/ticket", "/hook/question"):
            self.assertEqual(self.raw("POST", path, b"{}", self.page_headers())[0], 404, path)


if __name__ == "__main__":
    unittest.main()
