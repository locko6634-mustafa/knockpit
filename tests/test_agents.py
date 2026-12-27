import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers as h
from knockpit import agents as ag
from knockpit.process import alive


class ParseTest(unittest.TestCase):
    def one(self, **s):
        return ag.parse(json.dumps([{"sessionId": "c1", **s}])).get("c1")

    def test_interactive(self):
        self.assertEqual(self.one(pid=7, status="waiting", waitingFor="input needed", name="Map", cwd="/x", kind="interactive"),
                         {"status": "waiting", "waitingFor": "input needed", "name": "Map", "cwd": "/x", "pid": 7})
        self.assertEqual(self.one(status="idle"), {"status": "idle", "waitingFor": None, "name": None, "cwd": None, "pid": None})

    def test_background(self):
        self.assertEqual(self.one(kind="background", state="working")["status"], "busy")
        self.assertEqual(self.one(kind="background", state="blocked")["status"], "waiting")
        self.assertIsNone(self.one(kind="background", state="done"))

    def test_unexpected_rows_are_left_out(self):
        self.assertIsNone(self.one(status="new-status"))
        self.assertIsNone(self.one(status=["busy"]))
        self.assertEqual(ag.parse('[5, {"status": "busy"}, {"sessionId": 5, "status": "busy"}]'), {})
        self.assertEqual(self.one(status="busy", pid=True, name=5)["pid"], None)

    def test_not_a_list(self):
        for raw in ("{}", "null", "", "Unknown command", b"\xff\xfe"):
            with self.subTest(raw), self.assertRaises(ValueError):
                ag.parse(raw)

    def test_half_an_emoji(self):
        name = ag.parse(b'[{"sessionId":"c1","status":"idle","name":"Map \\ud83d"}]')["c1"]["name"]
        self.assertEqual(name.encode("utf-8"), b"Map ")


class FindTest(h.TempTest):
    def setUp(self):
        super().setUp()
        self.name = "claude.exe" if os.name == "nt" else "claude"
        self.home = self.tmp / "home"
        self.home.mkdir()
        p = mock.patch.object(Path, "home", return_value=self.home)
        p.start()
        self.addCleanup(p.stop)

    def program(self, folder, name=None):
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / (name or self.name)
        p.write_text("")
        p.chmod(0o755)
        return str(p)

    def test_path_then_home(self):
        self.assertIsNone(ag.find_claude(env={}))
        at_home = self.program(self.home / ".local" / "bin")
        self.assertEqual(ag.find_claude(env={}), at_home)
        on_path = self.program(self.tmp / "bin")
        self.assertEqual(ag.find_claude(env={"PATH": os.pathsep.join(["", str(self.tmp / "none"), str(self.tmp / "bin")])}), on_path)

    def test_current_folder_is_never_searched(self):
        self.program(self.tmp)
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.tmp)
        self.assertIsNone(ag.find_claude(env={"PATH": os.pathsep.join([".", "", "bin"])}))
        os.chdir(before)

    def test_configured(self):
        p = self.program(self.tmp / "own", "my-claude")
        self.assertEqual(ag.find_claude(p, env={}), p)
        self.program(self.home / ".local" / "bin")
        for wrong in (str(self.tmp / "none"), "claude", str(self.tmp)):
            self.assertIsNone(ag.find_claude(wrong, env={}), wrong)  # a wrong setting does not fall back to another program

    @unittest.skipIf(os.name == "nt", "the executable bit is for macOS and Linux")
    def test_not_executable(self):
        os.chmod(self.program(self.tmp / "bin"), 0o644)
        self.assertIsNone(ag.find_claude(env={"PATH": str(self.tmp / "bin")}))


class AskTest(h.TempTest):
    """A real call of a stand-in program."""

    def fake(self, code):
        script = self.tmp / "fake.py"
        script.write_text(code, encoding="utf-8")
        if os.name == "nt":
            p = self.tmp / "claude.cmd"
            p.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
        else:
            p = self.tmp / "claude"
            p.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            p.chmod(0o755)
        return str(p)

    def test_answer(self):
        p = self.fake('import json, sys\nprint(json.dumps([{"sessionId": " ".join(sys.argv[1:]), "status": "busy"}]))')
        self.assertEqual(set(ag.ask(p)), {"agents --json"})

    def test_failure(self):
        with self.assertRaises(subprocess.SubprocessError):
            ag.ask(self.fake("raise SystemExit(1)"))
        with self.assertRaises(ValueError):
            ag.ask(self.fake("print('Usage: ...')"))

    def test_program_that_hangs(self):
        note = self.tmp / "pid"
        p = self.fake(f"import os, time\nopen({str(note)!r}, 'w').write(str(os.getpid()))\ntime.sleep(20)")
        start = time.monotonic()
        with mock.patch.object(ag, "TIMEOUT", 2), self.assertRaises(subprocess.TimeoutExpired):
            ag.ask(p)
        self.assertLess(time.monotonic() - start, 10)  # claude.cmd is a shell; the real program is its child
        end = time.monotonic() + 5
        while alive(int(note.read_text())) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertFalse(alive(int(note.read_text())))


class StepTest(h.TempTest):
    def setUp(self):
        super().setUp()
        self.sessions = self.tmp / "sessions"
        self.sessions.mkdir()
        self.clock, self.calls = h.NOW, []
        self.answer = {"c1": {"status": "busy", "waitingFor": None, "name": None, "cwd": None, "pid": None}}
        self.program = "claude"
        p = mock.patch.object(ag, "find_claude", lambda configured: self.program)
        p.start()
        self.addCleanup(p.stop)
        self.agents = ag.Agents(self.sessions, {"claudePath": None}, ask=self.ask, now=lambda: self.clock)

    def ask(self, program):
        self.calls.append(self.clock)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def touch(self, name="1.json"):
        p = self.sessions / name
        p.write_text("{}")
        os.utime(p, (self.clock, self.clock))

    def steps(self, seconds):
        before = len(self.calls)
        for _ in range(seconds):
            self.clock += 1
            self.agents.step()
        return len(self.calls) - before

    def test_asks_when_something_changed_and_every_minute(self):
        self.touch()
        self.agents.step()
        self.assertEqual((self.agents.latest(), self.agents.available), ((self.clock, self.answer), True))
        self.assertEqual(self.steps(ag.EVERY - 1), 0)
        self.assertEqual(self.steps(1), 1)
        self.steps(ag.GAP)
        self.touch("2.json")
        self.assertEqual(self.steps(1), 1)

    def test_not_more_often_than_the_gap(self):
        self.agents.step()
        n = 0
        for _ in range(20):
            self.touch()
            n += self.steps(1)
        self.assertEqual(n, 20 // ag.GAP)

    def test_quiet_when_nothing_is_open(self):
        self.answer = {}
        self.agents.step()
        self.assertEqual(self.steps(600), 0)

    def test_without_session_files_an_open_chat_is_still_followed(self):
        self.agents.step()
        self.assertEqual(self.steps(5 * ag.EVERY), 5)  # else the last answer would stay on the screen for ever
        self.answer = {}
        self.assertEqual(self.steps(5 * ag.EVERY), 1)

    def test_failures_are_logged_once_and_slow_down(self):
        self.touch()
        self.agents.step()
        self.answer = subprocess.TimeoutExpired("claude", 15)
        with self.assertLogs("knockpit", "WARNING") as logged:
            n = self.steps(3600)
        self.assertEqual(len(logged.output), 1)
        self.assertLess(n, 15)
        self.assertEqual((self.agents.latest(), self.agents.available), (None, False))
        self.answer = {}
        self.steps(700)
        self.assertTrue(self.agents.available)

    def test_program_missing_then_installed(self):
        self.touch()
        self.program = None
        self.agents.step()
        self.assertEqual((self.agents.latest(), self.agents.available, self.calls), (None, False, []))
        self.program = "claude"
        self.steps(120)
        self.assertTrue(self.agents.available)

    def test_loop_ends(self):
        stop = threading.Event()
        stop.set()
        self.agents.start(stop)
        for t in threading.enumerate():
            if t.name == "agents":
                t.join(5)
                self.assertFalse(t.is_alive())


if __name__ == "__main__":
    unittest.main()
