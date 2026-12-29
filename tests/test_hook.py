"""hook.py and cli.py: the settings file of Claude Code, and the whole way with real processes."""
import contextlib
import http.client
import io
import json
import os
import re
import shutil
import shlex
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import helpers as h
from knockpit import VERSION, cli, client, hook, server
from knockpit.auth import load_key
from server_helpers import COLOURS, HomeTest, permission_request, until

FLAGS = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


class SettingsFileTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.path = self.root / "settings.json"
        self.works = mock.patch.object(hook, "_works", return_value=True)
        self.works.start()
        self.addCleanup(self.works.stop)

    def put(self, data):
        self.path.write_text(data if isinstance(data, str) else json.dumps(data, indent=2), encoding="utf-8")

    def text(self):
        return self.path.read_text(encoding="utf-8")

    def test_new_file(self):
        self.assertFalse(hook.installed())
        self.assertEqual(hook.install(), self.path)
        self.assertTrue(hook.installed())
        data = json.loads(self.text())
        self.assertEqual(list(data), ["hooks"])
        (group,) = data["hooks"]["PermissionRequest"]
        self.assertEqual(group["matcher"], "AskUserQuestion")
        (entry,) = group["hooks"]
        self.assertEqual((entry["command"], entry["args"][-4:]), (sys.executable, ["-m", "knockpit", "hook", "run"]))
        self.assertEqual([p.name for p in self.root.iterdir() if p.is_file()], ["settings.json"])
        hook.remove()
        self.assertEqual(json.loads(self.text()), {})

    def test_everything_else_and_its_order_is_kept(self):
        mine = {"type": "command", "command": "say hi"}
        before = {"model": "opus", "hooks": {"Stop": [{"hooks": [mine]}], "PermissionRequest": [{"matcher": "Bash", "hooks": [mine]}, {"hooks": []}],
                                             "PreToolUse": [{"matcher": "Edit", "hooks": [mine]}]}, "ünal": "ş", "permissions": {"allow": ["Bash(ls)"]}, "n": 1.0}
        self.put(before)
        hook.install()
        data = json.loads(self.text())
        self.assertEqual((list(data), list(data["hooks"])), (list(before), list(before["hooks"])))
        self.assertEqual(data["hooks"]["PermissionRequest"][:2], before["hooks"]["PermissionRequest"])
        self.assertIn("ünal", self.text())
        hook.remove()
        self.assertEqual(self.text(), json.dumps(before, indent=2, ensure_ascii=False) + "\n")

    def test_repeated_install(self):
        self.put({"model": "opus"})
        hook.install()
        once = self.text()
        hook.install()
        self.assertEqual(self.text(), once)
        self.assertEqual(json.loads(self.backup().read_text("utf-8")), {"model": "opus"})  # still the version without the hook

    def backup(self):
        (path,) = (self.data / "backup").iterdir()
        return path

    def test_the_copy_does_not_lie_next_to_the_file(self):
        """The file may hold secrets, and the one of a project lies in a repository."""
        project = self.tmp / "project"
        (project / ".claude").mkdir(parents=True)
        (project / ".claude" / "settings.local.json").write_text('{"env": {"A": "b"}}', encoding="utf-8")
        hook.install(project)
        self.assertEqual([p.name for p in (project / ".claude").iterdir()], ["settings.local.json"])
        self.assertEqual(json.loads(self.backup().read_text("utf-8")), {"env": {"A": "b"}})
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.backup().stat().st_mode), 0o600)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root may write everything")
    def test_read_only_file(self):
        self.put({"model": "opus"})
        for action, there in ((hook.install, False), (hook.remove, True)):
            before = self.text()
            os.chmod(self.path, 0o444)
            with self.assertRaisesRegex(hook.HookError, "hook.unwritable"):
                action()
            self.assertEqual((self.text(), hook.installed(), [p.name for p in self.root.iterdir() if p.is_file()]), (before, there, ["settings.json"]))
            os.chmod(self.path, 0o644)
            action()
            self.assertEqual(hook.installed(), not there)

    def test_project_that_does_not_exist(self):
        for action in (hook.install, hook.remove):
            with self.assertRaisesRegex(hook.HookError, "hook.nofolder"):
                action(self.tmp / "tpyo")
        self.assertFalse((self.tmp / "tpyo").exists())

    def test_printed_undo_works(self):
        project = self.tmp / "my project"
        project.mkdir()
        def said(*args):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["hook", *args]), 0)
            return out.getvalue()
        self.assertIn("nothing to remove", said("remove"))
        self.assertTrue(said("install").rstrip().endswith("Undo: knockpit hook remove"))
        self.assertIn("Removed from", said("remove"))
        undo = said("install", "--project", str(project)).rstrip().rsplit("Undo: knockpit hook ", 1)[1]
        self.assertEqual(undo, f"remove --project {cli._quoted(project.resolve())}")
        self.assertIn("Removed from", said("remove", "--project", shlex.split(undo, posix=os.name != "nt")[-1].strip("\"'")))
        self.assertFalse(hook.installed(project))

    def test_quoted_folder(self):
        with mock.patch.object(cli.os, "name", "posix"):
            self.assertEqual([cli._quoted(p) for p in ("/a/b", "/a/$HOME x", "/a/`id`")], ["/a/b", "'/a/$HOME x'", "'/a/`id`'"])
        with mock.patch.object(cli.os, "name", "nt"):
            self.assertEqual([cli._quoted(p) for p in ("C:\\a b", "C:\\$HOME x")], ['"C:\\a b"', "'C:\\$HOME x'"])

    def test_ports(self):
        for port in ("99999", "70000", "-1", "x"):
            with contextlib.redirect_stderr(io.StringIO()) as out, self.assertRaises(SystemExit):
                cli.main(["--port", port, "--demo"])
            self.assertNotIn("another program", out.getvalue())

    def test_install_replaces_an_older_entry(self):
        hook.install()
        data = json.loads(self.text())
        data["hooks"]["PermissionRequest"][0]["hooks"][0]["command"] = "/old/python"
        data["hooks"]["PermissionRequest"][0]["hooks"].append({"type": "command", "command": "mine"})
        self.put(data)
        hook.install()
        entries = [x for g in json.loads(self.text())["hooks"]["PermissionRequest"] for x in g["hooks"]]
        self.assertEqual(sorted(x["command"] for x in entries), sorted(["mine", sys.executable]))

    def test_remove_without_our_hook_changes_nothing(self):
        hook.remove()
        self.assertFalse(self.path.exists())
        for text in ('{"hooks":{},   "a":1}', '{"hooks": {"PermissionRequest": []}}', "", '{"hooks": {"PermissionRequest": [5, {"hooks": 5}]}}'):
            self.put(text)
            hook.remove()
            self.assertEqual(self.text(), text)

    def test_unreadable_files_are_not_touched(self):
        for text in ("{broken", "[]", "5", '{"hooks": []}', '{"hooks": null}', '{"hooks": {"PermissionRequest": {}}}', '{"a": 1} // note', "[" * 100_000):
            self.put(text)
            for action in (hook.install, hook.remove, hook.installed):
                with self.assertRaisesRegex(hook.HookError, "hook.unreadable"):
                    action()
            self.assertEqual(self.text(), text)
        self.path.write_bytes(b"\xff\xfe\x00")
        self.assertRaises(hook.HookError, hook.install)
        self.assertEqual(self.path.read_bytes(), b"\xff\xfe\x00")
        self.assertEqual([p.name for p in self.root.iterdir() if p.is_file()], ["settings.json"])

    def test_byte_order_mark(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + b'{"model": "opus"}')
        hook.install()
        self.assertEqual(json.loads(self.text())["model"], "opus")

    def test_failed_write_leaves_the_file(self):
        self.put({"model": "opus"})
        before = self.text()
        with mock.patch.object(hook.os, "replace", side_effect=PermissionError(13, "x")):
            with self.assertRaisesRegex(hook.HookError, "hook.unwritable"):
                hook.install()
        self.assertEqual(self.text(), before)
        self.assertFalse(list(self.root.glob("*.knockpit-new")))

    def test_text_that_cannot_be_written(self):
        self.put('{"a": "\\ud83d"}')
        with self.assertRaisesRegex(hook.HookError, "hook.unwritable"):
            hook.install()
        self.assertEqual(self.text(), '{"a": "\\ud83d"}')
        self.assertFalse(list(self.root.glob("*.knockpit-new")))

    def test_folder_that_cannot_be_made(self):
        (self.tmp / "project").mkdir()
        (self.tmp / "project" / ".claude").write_text("a file")
        self.assertRaises(hook.HookError, hook.install, self.tmp / "project")

    def test_project(self):
        project = self.tmp / "project"
        project.mkdir()
        self.assertEqual(hook.install(project), project / ".claude" / "settings.local.json")
        self.assertEqual((hook.installed(project), hook.installed(), self.path.exists()), (True, False, False))
        hook.remove(project)
        self.assertFalse(hook.installed(project))

    @unittest.skipIf(os.name == "nt", "POSIX only")
    def test_link_stays_a_link(self):
        real = self.tmp / "dotfiles" / "claude.json"
        real.parent.mkdir()
        real.write_text('{"model": "opus"}')
        self.path.symlink_to(real)
        hook.install()
        self.assertTrue(self.path.is_symlink())
        self.assertIn("PermissionRequest", json.loads(real.read_text())["hooks"])
        hook.remove()
        self.assertEqual((self.path.is_symlink(), json.loads(real.read_text())), (True, {"model": "opus"}))

    @unittest.skipIf(os.name == "nt", "POSIX only")
    def test_permissions_are_kept(self):
        for mode in (0o600, 0o640, 0o664, 0o666):
            self.put({"mode": mode})
            os.chmod(self.path, mode)
            hook.install()
            self.assertEqual(oct(stat.S_IMODE(self.path.stat().st_mode)), oct(mode))
        self.path.unlink()
        hook.install()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_temporary_copy_is_refused(self):
        self.works.stop()
        self.addCleanup(self.works.start)
        for exe in (os.path.join(str(self.tmp), "archive-v0", "x", "python"), os.path.join(str(self.tmp), ".cache", "uv", "python"), os.path.join(str(self.tmp), ".cache", "pipx", "5a", "bin", "python"),
                    os.path.join(str(self.tmp), "pipx", "Cache", "5a", "python.exe"), str(self.tmp / "missing")):
            with mock.patch.object(hook.sys, "executable", exe), self.assertRaisesRegex(hook.HookError, "hook.temporary"):
                hook.install()
        self.assertFalse(self.path.exists())


class RunTest(HomeTest):
    """hook.run without a process."""

    def go(self, call, reply=None):
        out, asked = io.StringIO(), []

        def ask(port, path, message, timeout, folder=None):
            asked.append((port, path, message))
            return reply.pop(0) if isinstance(reply, list) else reply
        with mock.patch.object(client, "running_port", return_value=8123), mock.patch.object(client, "known", return_value=True), \
                mock.patch.object(client, "ask", ask):
            hook.run(io.BytesIO(call if isinstance(call, bytes) else json.dumps(call).encode()), out)
        return out.getvalue(), asked

    ANSWER = {"state": "answer", "answers": {"Which colour?": "Red"}}

    def test_decision(self):
        call = permission_request("c1", more=1)
        call["tool_input"]["metadata"] = {"source": "x"}
        out, asked = self.go(call, [{"state": "wait"}, self.ANSWER])
        self.assertEqual(json.loads(out), {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {
            "behavior": "allow", "updatedInput": {"questions": COLOURS, "metadata": {"source": "x"}, "answers": {"Which colour?": "Red"}}}}})
        self.assertEqual([a[:2] for a in asked], [(8123, "/hook/question")] * 2)
        self.assertEqual(asked[0][2]["id"], asked[1][2]["id"])

    def test_silence(self):
        good = permission_request("c1")
        for call in (b"", b"{", b"[]", b"null", b"\xff", {**good, "tool_name": "Bash"}, {**good, "hook_event_name": "PreToolUse"}, {**good, "tool_input": {}},
                     {**good, "session_id": 5}, {k: v for k, v in good.items() if k != "tool_input"}, permission_request("c1", [])):
            self.assertEqual(self.go(call, self.ANSWER), ("", []), call)
        for reply in (None, {}, {"state": "release"}, {"state": "answer"}, {"state": "answer", "answers": {}}, {"state": "answer", "answers": {"Which colour?": 5}},
                      {"state": "answer", "answers": {"Another?": "Red"}}, {"state": "other"}):
            out, asked = self.go(good, reply)
            self.assertEqual((out, len(asked)), ("", 1), reply)


class CliTest(HomeTest):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_hook_commands(self):
        with mock.patch.object(hook, "_works", return_value=True):
            for action, wanted, on in (("status", "is off", False), ("install", "Done.", True), ("status", "is on", True), ("remove", "Removed", False)):
                code, out, _ = self.run_cli("hook", action)
                self.assertEqual((code, wanted in out, str(self.root / "settings.json") in out, hook.installed()), (0, True, True, on), action)
        (self.root / "settings.json").write_text("{", encoding="utf-8")
        code, out, err = self.run_cli("hook", "install")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err)

    def test_taken_port(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            load_key(self.data, create=True)

            def hang_up():
                s.accept()[0].close()
            t = threading.Thread(target=hang_up, daemon=True)
            t.start()
            code, out, err = self.run_cli("--no-window", "--port", str(s.getsockname()[1]))
            t.join(5)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("another program", err)

    def test_second_command_only_shows_the_first(self):
        load_key(self.data, create=True)
        opened = []
        with socket.create_server(("127.0.0.1", 0)) as s, mock.patch.object(client, "ask", return_value={"url": "http://127.0.0.1:1/?k=x"}), \
                mock.patch.object(cli.window, "open_window", side_effect=lambda url: opened.append(url) or True):
            code, out, _ = self.run_cli("--port", str(s.getsockname()[1]))
        self.assertEqual((code, opened), (0, ["http://127.0.0.1:1/?k=x"]))
        self.assertNotIn("k=x", out)  # the ticket is used by the window
        self.assertFalse((self.data / "server.json").exists())

    def test_demo_touches_nothing(self):
        with mock.patch.object(server._Server, "serve_forever", side_effect=KeyboardInterrupt), mock.patch.object(cli, "claude_folder", side_effect=AssertionError):
            code, out, _ = self.run_cli("--demo", "--no-window", "--port", "0")
        self.assertEqual((code, "?demo" in out), (0, True))
        self.assertFalse(self.data.exists())

    def test_version_and_port(self):
        with self.assertRaises(SystemExit) as e:
            self.assertIn(VERSION, self.run_cli("--version")[1])
        self.assertEqual(e.exception.code, 0)


class ProcessTest(HomeTest):
    """A real server and real hooks. No notification, no `claude` program, no window."""

    def setUp(self):
        super().setUp()
        self.data.mkdir()
        (self.data / "config.json").write_text(json.dumps({"notify": False, "claudePath": "nothing"}), encoding="utf-8")
        self.env = {**os.environ, "PYTHONPATH": str(h.SRC), "PATH": os.path.dirname(sys.executable)}
        self.server = None

    def spawn(self, *args, **more):
        p = subprocess.Popen([sys.executable, "-P", "-m", "knockpit", *args], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             **{"cwd": self.home, **FLAGS, **more})
        self.addCleanup(self.end, p)
        return p

    @staticmethod
    def end(p):
        p.kill()
        p.communicate()

    def start(self, port=0):
        """A server on a free port, and a browser that came in with the printed ticket."""
        self.server = self.spawn("--no-window", "--port", str(port), stdin=subprocess.DEVNULL)
        self.server.stdout.readline()
        url = self.server.stdout.readline().decode().strip()
        self.assertTrue(url.startswith("http://127.0.0.1:"), url)
        self.port = client.running_port(self.data)
        self.assertEqual(url.split("/")[2], f"127.0.0.1:{self.port}")
        self.cookie = None
        self.cookie = self.http("GET", "/" + url.split("/", 3)[3])[1]["Set-Cookie"].split(";")[0]

    def http(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            head = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
            c.request(method, path, body and json.dumps(body), {**head, **({"Cookie": self.cookie} if self.cookie else {})})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def question(self, chat_id):
        code, _, raw = self.http("GET", "/api/snapshot")
        self.assertEqual(code, 200)
        return (h.jobs(json.loads(raw)).get(chat_id) or {}).get("question")

    def ask(self, chat_id="c1", questions=COLOURS, record=True):
        """A chat with an open question window, and the hook Claude Code starts for it."""
        self.t = time.time()
        if record:
            self.path = self.chat(chat_id, [h.request("Paint it", self.t), h.tool("AskUserQuestion", {"questions": questions}, self.t, "ask1")])
            self.open_chat(chat_id, "waiting", pid=os.getpid())
        p = self.spawn("hook", "run", stdin=subprocess.PIPE)
        p.stdin.write(json.dumps(permission_request(chat_id, questions)).encode())
        p.stdin.close()
        p.stdin = None
        return p

    def held(self, chat_id="c1"):
        q = until(lambda: (q := self.question(chat_id)) and q["held"] and q, 15)
        self.assertTrue(q, "the question did not reach the screen")
        return q

    def silent(self, p, timeout=15):
        out, err = p.communicate(timeout=timeout)
        self.assertEqual((p.returncode, out, err), (0, b"", b""))

    def test_answered_from_the_screen(self):
        self.start()
        questions = [*COLOURS, {"question": "Hangi odalar? ığüşöç 🎨", "multiSelect": True, "options": [{"label": "Çatı"}, {"label": "Salon"}, {"label": "Ön"}]}]
        p = self.ask(questions=questions)
        q = self.held()
        self.assertEqual([[o["name"] for o in part["options"]] for part in q["parts"]], [["Blue", "Red"], ["Çatı", "Salon", "Ön"]])
        code, _, raw = self.http("POST", "/api/answer", {"job": "c1", "mark": q["mark"], "picks": [{"options": [0]}, {"options": [0, 2], "text": "kiler"}]})
        self.assertEqual((code, json.loads(raw)), (200, {"way": "direct"}))
        out, err = p.communicate(timeout=15)
        self.assertEqual((p.returncode, err), (0, b""))
        self.assertEqual(json.loads(out), {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow", "updatedInput": {
            "questions": questions, "answers": {"Which colour?": "Blue (Recommended)", "Hangi odalar? ığüşöç 🎨": "Çatı, Ön, kiler"}}}}})
        self.assertFalse((self.question("c1") or {}).get("held"))
        self.assertEqual(self.http("POST", "/api/answer", {"job": "c1", "mark": q["mark"], "picks": [{"options": [0]}] * 2})[0], 409)
        log = (self.data / "server.log").read_text("utf-8")
        self.assertNotIn("colour", log)

    def test_app_not_running(self):
        for state in ("never started", "left behind"):
            if state == "left behind":  # server.json of a server that was killed
                load_key(self.data, create=True)
                with socket.create_server(("127.0.0.1", 0)) as s:
                    port = s.getsockname()[1]
                (self.data / "server.json").write_text(json.dumps({"port": port, "pid": 1}), encoding="utf-8")
            began = time.monotonic()
            self.silent(self.ask(record=False))
            self.assertLess(time.monotonic() - began, 8, state)

    def test_stop_and_status(self):
        self.assertEqual([self.spawn(x).wait(20) for x in ("status", "stop")], [1, 1])
        self.start()
        out, _ = self.spawn("status").communicate(timeout=20)
        self.assertIn(f"127.0.0.1:{self.port}", out.decode())
        self.assertEqual(self.spawn("stop").wait(20), 0)
        self.assertEqual(self.server.wait(10), 0)
        self.assertFalse((self.data / "server.json").exists())

    def test_start_in_the_background(self):
        p = self.spawn("--no-window", "--port", "0", "start")
        out, err = p.communicate(timeout=40)
        self.addCleanup(lambda: self.spawn("stop").wait(20))
        self.assertEqual((p.returncode, err), (0, b""))
        self.port, self.cookie = client.running_port(self.data), None
        self.assertEqual(self.http("GET", "/" + re.search(r"http://[^/]+/(\S+)", out.decode())[1])[0], 303)
        self.assertEqual(self.spawn("--no-window", "start").wait(20), 0)  # already running: only shows it
        self.assertEqual(client.running_port(self.data), self.port)

    def test_start_with_a_relative_data_folder(self):
        self.env["KNOCKPIT_HOME"] = os.path.relpath(self.data, self.home)
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        shutil.copytree(self.data, elsewhere / self.env["KNOCKPIT_HOME"])
        self.addCleanup(lambda: self.spawn("stop", cwd=elsewhere).wait(20))
        self.assertEqual(self.spawn("--no-window", "--port", "0", "start", cwd=elsewhere).wait(40), 0)
        self.assertEqual(self.spawn("status", cwd=elsewhere).wait(20), 0)

    def test_data_folder_that_cannot_be_used(self):
        (self.data / "file").write_text("x")
        self.env["KNOCKPIT_HOME"] = str(self.data / "file")
        out, err = self.spawn("--no-window").communicate(timeout=20)
        self.assertIn(b"KNOCKPIT_HOME", err)
        self.assertNotIn(b"Traceback", err)

    def test_answered_in_the_chat(self):
        self.start()
        p = self.ask()
        self.held()
        self.chat("c1", [h.result("ask1", time.time())])
        self.open_chat("c1", "busy", pid=os.getpid())
        self.silent(p)
        self.assertTrue(until(lambda: self.question("c1") is None))

    def test_killed_hook(self):
        self.start()
        p = self.ask()
        self.path.write_text("".join(self.path.read_text("utf-8").splitlines(True)[:1]), encoding="utf-8")  # only the hook knows about the question
        self.held()
        p.kill()
        p.wait()
        self.assertTrue(until(lambda: not (self.question("c1") or {}).get("held"), 5))

    def test_server_stopped_while_waiting(self):
        self.start()
        p = self.ask()
        self.held()
        self.server.kill()
        self.silent(p)

    def test_forged_server(self):
        """Another program took the port: it never sees the question, its answer is not believed and the hook leaves."""
        load_key(self.data, create=True)
        s = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(s.close)
        (self.data / "server.json").write_text(json.dumps({"port": s.getsockname()[1]}), encoding="utf-8")
        p = self.ask(record=False)
        s.settimeout(15)
        c, _ = s.accept()
        with c:
            c.settimeout(15)
            seen = c.recv(65536)
            c.sendall(b'HTTP/1.0 200 OK\r\n\r\n{"state": "here"}')
        self.assertIn(b"POST /hook/hello", seen)
        self.assertNotIn(b"colour", seen)
        self.silent(p)
        s.settimeout(0.2)
        self.assertRaises(TimeoutError, s.accept)

    def test_other_tools(self):
        self.start()
        p = self.spawn("hook", "run", stdin=subprocess.PIPE)
        out, err = p.communicate(json.dumps(permission_request("c1", tool_name="Bash", tool_input={"command": "x"})).encode(), timeout=15)
        self.assertEqual((p.returncode, out, err), (0, b"", b""))

    def test_second_command(self):
        self.start()
        p = self.spawn("--no-window", "--port", str(self.port), stdin=subprocess.DEVNULL)
        out, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, err), (0, b""))
        url = out.decode().split()[-1]
        self.assertIn("Set-Cookie", self.http("GET", "/" + url.split("/", 3)[3])[1])
        self.assertEqual(client.running_port(self.data), self.port)
        self.assertIsNone(self.server.poll())

    def test_second_command_on_another_port(self):
        """The hook looks for one server only, so there is one: the second command shows the first."""
        self.start()
        p = self.spawn("--no-window", "--port", "0", stdin=subprocess.DEVNULL)
        out, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, err), (0, b""))
        self.assertIn(f"http://127.0.0.1:{self.port}/?k=", out.decode())
        self.assertEqual(client.running_port(self.data), self.port)
        self.ask()
        self.held()

    @unittest.skipIf(os.name == "nt", "a console event would reach the test runner")
    def test_ctrl_c(self):
        self.start()
        p = self.ask()
        self.held()
        self.server.send_signal(signal.SIGINT)
        self.assertEqual(self.server.wait(10), 0)
        self.assertEqual(self.server.stderr.read(), b"")
        self.assertFalse((self.data / "server.json").exists())
        self.silent(p)

    def test_installed_hook_starts(self):
        """The entry in the settings file, started the way Claude Code does it: without a shell, from another folder."""
        with mock.patch.dict(os.environ, self.env):
            hook.install()
        (group,) = json.loads((self.root / "settings.json").read_text("utf-8"))["hooks"]["PermissionRequest"]
        entry = group["hooks"][0]
        self.start()
        self.ask().kill()
        p = subprocess.Popen([entry["command"], *entry["args"]], env=self.env, cwd=self.tmp, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **FLAGS)
        self.addCleanup(self.end, p)
        p.stdin.write(json.dumps(permission_request("c1")).encode())
        p.stdin.close()
        p.stdin = None
        until(lambda: self.question("c1"))
        time.sleep(2.5)  # the killed one is gone from the server
        q = self.held()
        self.assertEqual(self.http("POST", "/api/answer", {"job": "c1", "mark": q["mark"], "picks": [{"options": [], "text": "Green"}]})[0], 200)
        self.assertEqual(json.loads(p.communicate(timeout=15)[0])["hookSpecificOutput"]["decision"]["updatedInput"]["answers"], {"Which colour?": "Green"})


if __name__ == "__main__":
    unittest.main()
