import base64
import json
import os
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import helpers as h
from knockpit import notify as n
from knockpit import paths

ON = {"notify": True, "notifyMaybe": False}
MAYBE = {"notify": True, "notifyMaybe": True}
OFF = {"notify": False, "notifyMaybe": False}


def question(id="s1", text="Which one?", certain=True, kind="question", since=h.NOW, name="Boat part", mark=None):
    return {"id": id, "name": name, "projectName": "Harbour", "status": "waiting", "since": h.iso(since), "problem": None,
            "question": {"text": text, "certain": certain, "kind": kind, "mark": mark or f"mark of {text}"}}


def problem(id="s1", text="It stopped halfway", since=h.NOW, detail=None):
    return {"id": id, "name": "Boat part", "projectName": "Harbour", "status": "problem", "since": h.iso(since), "question": None,
            "problem": {"text": text, "detail": detail}}


class NotifierTest(h.TempTest):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "sub" / "notified.json"
        self.t, self.sent, self.error = h.NOW, [], None
        self.n = self.fresh()

    def fresh(self):
        return n.Notifier(self.path, self.send, lambda: self.t)

    def send(self, *given):
        self.sent.append(given)
        if self.error:
            raise self.error

    def watch(self, *jobs, settings=ON, s=6):
        """Looks once a second; returns what was sent meanwhile."""
        before = len(self.sent)
        for _ in range(s):
            self.n.look({"jobs": list(jobs)}, settings)
            self.t += 1
        return self.sent[before:]

    def test_certain_question_once(self):
        self.assertEqual(self.watch(question(), s=5), [])
        self.assertEqual(self.watch(question(), s=1), [("Harbour: Boat part", "Which one?", "s1")])
        self.assertEqual(self.watch(question(), s=30), [])
        self.assertEqual(self.watch(question(since=self.t)), [])  # the time is not part of a question's identity
        self.assertEqual(len(self.watch(question(text="Another one?", since=self.t))), 1)
        self.assertEqual(len(self.watch(question(id="s2", since=self.t))), 1)

    def test_same_sentence_in_a_later_turn_is_new(self):
        self.assertEqual(len(self.watch(question(mark="turn 1"))), 1)
        self.assertEqual(len(self.watch(question(mark="turn 2", since=self.t))), 1)

    def test_not_repeated_after_restart(self):
        self.watch(question())
        self.n = self.fresh()
        self.assertEqual(self.watch(question()), [])
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["notified.json"])

    def test_permission_and_problem_are_told_apart_by_time(self):
        for make in (lambda t: question(kind="permission", text="Wants your permission", since=t), lambda t: problem(since=t)):
            first = self.t
            self.assertEqual(len(self.watch(make(first), s=12)), 1)
            self.assertEqual(len(self.watch(make(first + 12), s=12)), 1)

    def test_another_language_does_not_repeat_it(self):
        self.watch(question(kind="permission", text="Wants your permission", mark="a"), problem("s2", "Usage limit reached"))
        self.assertEqual(len(self.sent), 2)
        self.watch(question(kind="permission", text="İznini istiyor", mark="b"), problem("s2", "Kullanım sınırı doldu"))
        self.assertEqual(len(self.sent), 2)

    def test_problem_with_detail(self):
        self.assertEqual(self.watch(problem(detail="Opens again: 3pm"))[0][1], "It stopped halfway. Opens again: 3pm")

    def test_other_states_are_silent(self):
        for status in ("working", "done", "unclear"):
            self.assertEqual(self.watch({**question(), "status": status, "question": None}), [])
        self.n.look({"jobs": []}, ON)
        self.n.look({}, ON)

    def test_short_window_is_ignored(self):
        j = question(kind="permission")
        self.assertEqual(self.watch(j, s=5), [])
        self.assertEqual(self.watch(s=1), [])     # it went on working meanwhile
        self.assertEqual(self.watch(j, s=5), [])  # counted from the start again
        self.assertEqual(len(self.watch(j, s=1)), 1)

    def test_changed_text_starts_over(self):
        self.assertEqual(self.watch(question(text="One?"), s=4) + self.watch(question(text="Two?"), s=5), [])
        self.assertEqual([g[1] for g in self.watch(question(text="Two?"), s=1)], ["Two?"])

    def test_guessed_question_depends_on_the_setting(self):
        j = question(certain=False)
        self.assertEqual(self.watch(j), [])
        self.assertEqual(self.watch(j, settings=MAYBE), [])  # turning it on does not bring the old ones
        self.assertEqual(self.watch(question(id="s2", certain=False), settings=MAYBE)[0][1], "Maybe a question: Which one?")
        self.assertEqual(self.watch(question(id="s2")), [])  # already told, now certain
        self.assertEqual(len(self.watch(question())), 1)     # passed over silently, now certain

    def test_off_counts_as_seen(self):
        self.assertEqual(self.watch(question(), problem(id="s2"), settings=OFF, s=1), [])
        self.assertEqual(self.watch(question(), problem(id="s2")), [])

    def test_turned_off_while_waiting(self):
        self.watch(question(), s=3)
        self.assertEqual(self.watch(question(), settings=OFF) + self.watch(question()), [])

    def test_old_ones_are_silent(self):
        self.assertEqual(self.watch(question(since=self.t - 601)), [])
        self.assertEqual(len(self.watch(question(id="s2", since=self.t - 599))), 1)  # even if it gets 10 minutes old while settling
        self.assertEqual(len(self.watch({**question(id="s3"), "since": None})), 1)

    def test_more_than_three_become_one(self):
        self.assertEqual([g[2] for g in self.watch(*(question(id=f"a{i}") for i in range(3)))], ["a0", "a1", "a2"])
        many = [question(id=f"b{i}", name=f"Job {i}") for i in range(4)] + [problem(id="b4")]
        self.assertEqual(self.watch(*many, s=20), [("4 chats are waiting for you, one chat has a problem", "Job 0, Job 1, Job 2 and 2 more", None)])

    def test_error_is_tried_three_times(self):
        self.error = RuntimeError("turned off")
        with self.assertLogs("knockpit", "WARNING"):
            self.assertEqual(len(self.watch(question(), s=60)), 3)
            self.assertEqual(self.n.last_error, "turned off")
            self.n = self.fresh()
            self.assertEqual(self.watch(question()), [])
            self.assertEqual(len(self.watch(*(question(id=f"b{i}") for i in range(4)), s=60)), 3)  # the summary too

    def test_error_goes_away(self):
        self.error = RuntimeError("for a moment")
        with self.assertLogs("knockpit", "WARNING"):
            self.watch(question())
        self.error = None
        self.assertEqual(len(self.watch(question(), s=30)), 1)
        self.assertIsNone(self.n.last_error)

    def test_one_failing_does_not_stop_the_other(self):
        def send(title, text, job_id):
            self.sent.append(job_id)
            if job_id == "s1":
                raise RuntimeError("x")
        self.n = n.Notifier(self.path, send, lambda: self.t)
        with self.assertLogs("knockpit", "WARNING"):
            self.assertEqual(self.watch(question(), question(id="s2"), s=60), ["s1", "s2", "s1", "s1"])

    def test_broken_history(self):
        self.path.parent.mkdir()
        for i, raw in enumerate((b"{half", b"", b"\xff\xfe\x00", b"[]", b'{"seen": 5}', b"[" * 100_000, b'{"seen": {"a": "b", "c": null, "d": true}}')):
            self.path.write_bytes(raw)
            self.n = self.fresh()
            self.assertEqual(len(self.watch(question(id=f"s{i}", since=self.t))), 1, raw[:20])
            self.assertEqual(len(json.loads(self.path.read_text("utf-8"))["seen"]), 1)

    def test_unwritable_history_is_shown_then_written(self):
        with mock.patch.object(paths.os, "replace", side_effect=PermissionError(13, "no access")), self.assertLogs("knockpit", "WARNING") as logs:
            self.assertEqual(len(self.watch(question(), s=20)), 1)
            self.assertIn("could not be saved", self.n.last_error)
        self.assertEqual(len(logs.output), 1)
        self.watch(question(), s=1)
        self.assertIsNone(self.n.last_error)
        self.assertTrue(self.path.is_file())

    def test_nothing_new_writes_nothing(self):
        self.watch(question())
        with mock.patch.object(paths.os, "replace") as r:
            self.watch(question(), s=20)
        r.assert_not_called()

    def test_old_history_is_dropped(self):
        self.watch(question())
        self.t += 30 * 86400 + 60
        self.watch(question(id="s2", since=self.t))
        self.assertEqual([k.split("|")[0] for k in json.loads(self.path.read_text("utf-8"))["seen"]], ["s2"])

    def test_language(self):
        h.i18n.set_lang("tr")
        self.addCleanup(h.i18n.set_lang, "en")
        self.assertEqual(self.watch(question(certain=False), settings=MAYBE)[0][1], "Soru olabilir: Which one?")


ADDRESS = "http://127.0.0.1:47399/?k=abc_-1&job=abc-1"


@unittest.skipUnless(os.name == "nt", "Windows only")
class WindowsTest(unittest.TestCase):
    """No real notification: starting a process is replaced in every test."""

    def setUp(self):
        h.i18n.set_lang("en")
        p = mock.patch.object(n.subprocess, "run", return_value=mock.Mock(returncode=0, stderr=b""))
        self.run_ = p.start()
        self.addCleanup(p.stop)

    def call(self, title="a", text="b", address=ADDRESS, job="s1"):
        n.send(title, text, address, job)
        return self.run_.call_args

    def test_text_never_enters_the_command(self):
        bad = "\"'; $(calc) `whoami` <b>&\x00\x07\ud800"
        c, plain = self.call(bad, bad), self.call()
        self.assertEqual(c.args, plain.args)
        command = c.args[0]
        self.assertTrue(command[0].lower().endswith(r"\system32\windowspowershell\v1.0\powershell.exe"))
        self.assertEqual(base64.b64decode(command[-1]).decode("utf-16-le"), n._SCRIPT)
        self.assertEqual((c.kwargs["creationflags"], c.kwargs["timeout"]), (subprocess.CREATE_NO_WINDOW, 10))
        x = ET.fromstring(c.kwargs["env"]["KNOCKPIT_TOAST_XML"])
        self.assertEqual((x.get("activationType"), x.get("launch")), ("protocol", ADDRESS))
        self.assertEqual([t.text for t in x.iter("text")], ["\"'; $(calc) `whoami` <b>&   "] * 2)

    def test_long_text_stays_under_5_kb(self):
        address = "http://127.0.0.1:47399/?k=" + "a" * 32 + "&job=" + "b" * 200
        self.assertLess(len(self.call("&" * 9000, "&" * 9000, address).kwargs["env"]["KNOCKPIT_TOAST_XML"].encode()), 5000)

    def test_tag_belongs_to_the_job(self):
        def tag(job, address=ADDRESS):
            return self.call(address=address, job=job).kwargs["env"]["KNOCKPIT_TOAST_TAG"]
        self.assertEqual(tag("s1"), tag("s1", ADDRESS + "2"))  # the ticket in the address differs every time
        self.assertNotEqual(tag("s1"), tag("s2"))
        self.assertTrue(tag(None))

    def test_foreign_address_is_refused(self):
        for address in ("https://example.com/", "http://127.0.0.1.example.com/", "http://127.0.0.1:80@example.com/", "file:///C:/x.exe",
                        ADDRESS + "\" x=\"", ADDRESS + "\n", "http://127.0.0.1/"):
            with self.assertRaises(ValueError, msg=address):
                n.send("a", "b", address, "s1")
        self.run_.assert_not_called()

    def test_errors(self):
        for code, raw, wanted in ((11, b"", "turned off"), (12, b"", "turned off"), (13, b"", "turned off"),
                                  (1, b"HRESULT 0x80070490\r\n", "HRESULT 0x80070490"), (5, b"\xff", r"\(5\)")):
            self.run_.return_value = mock.Mock(returncode=code, stderr=raw)
            with self.assertRaisesRegex(n.NotifyError, wanted):
                self.call()

    def test_timeout_and_no_start(self):
        for e in (subprocess.TimeoutExpired("x", 10), FileNotFoundError(2, "missing")):
            self.run_.side_effect = e
            with self.assertRaisesRegex(n.NotifyError, type(e).__name__):
                self.call()


class OtherSystemsTest(unittest.TestCase):
    """The command is only built, or its start is replaced."""

    def setUp(self):
        h.i18n.set_lang("en")

    def test_linux(self):
        with mock.patch.object(n.sys, "platform", "linux"), mock.patch.object(n.shutil, "which", return_value="/usr/bin/notify-send"):
            c = n._command("--hint=x", "<b>a</b> & \x00b")
        self.assertEqual(c, (["/usr/bin/notify-send", "--app-name=Knockpit", "--", "--hint=x", "&lt;b&gt;a&lt;/b&gt; &amp;  b"], None))

    def test_linux_without_the_program(self):
        with mock.patch.object(n.sys, "platform", "linux"), mock.patch.object(n.shutil, "which", return_value=None):
            with self.assertRaisesRegex(n.NotifyError, "libnotify"):
                n._command("a", "b")

    def test_macos_text_is_not_an_argument(self):
        bad = '" & (do shell script "id") & "\\'
        with mock.patch.object(n.sys, "platform", "darwin"):
            command, given = n._command(bad, "two\nlines")
        self.assertEqual(command, ["osascript", "-"])  # arguments can be seen by everybody on the computer
        self.assertEqual(given.decode(), 'display notification "two lines" with title "\\" & (do shell script \\"id\\") & \\"\\\\"\n')

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_macos_reads_the_text_back(self):
        for text in ('" & (do shell script "id") & "\\', "ığüşöç 🎨 'x' $HOME `id`", "a\\\\n"):
            r = subprocess.run(["osascript", "-"], input=f"return {n._apple(text)}\n".encode(), capture_output=True, timeout=30)
            self.assertEqual((r.returncode, r.stdout.decode().rstrip("\n")), (0, text), r.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX only")
    def test_send(self):
        with mock.patch.object(n, "_command", return_value=(["x"], None)), mock.patch.object(n.subprocess, "run") as run:
            n.send("a", "b", ADDRESS, "s1")
            self.assertTrue(run.call_args.kwargs["check"])
            for e in (subprocess.CalledProcessError(1, "x"), subprocess.TimeoutExpired("x", 10), FileNotFoundError(2, "missing")):
                run.side_effect = e
                with self.assertRaisesRegex(n.NotifyError, type(e).__name__):
                    n.send("a", "b", ADDRESS, "s1")


if __name__ == "__main__":
    unittest.main()
