import json
import os
import shutil
import unittest
from unittest import mock

import helpers as h
from knockpit import i18n, reader as rd, settings, store as st
from knockpit.process import alive
from knockpit.store import file_kind, project_id, project_name

T, MIN, HOUR, DAY = h.NOW, 60, 3600, 86400
SEP = "\\" if os.name == "nt" else "/"
CODE = h.CWD.rsplit(SEP, 1)[0]
WINDOW = {"questions": [{"question": "Which one?", "options": [{"label": "A"}]}]}


def folder(*names):
    return SEP.join((CODE, *names))


def interrupted(t=T):
    s = h.request("[Request interrupted by user]", t)
    del s["origin"]
    return s


class ProjectTest(unittest.TestCase):
    def setUp(self):
        i18n.set_lang("en")
        self.addCleanup(i18n.set_lang, "en")

    def test_name(self):
        for given, expected in (("C:\\x\\photo-map", "Photo map"), ("/x/first_project/", "First project"), ("C:\\", "Other"), ("/", "Other")):
            self.assertEqual(project_name(given), expected)

    def test_name_from_the_settings(self):
        names = {"Photo-Map": "Atlas", folder("other"): "By path", "other": "By name"}
        self.assertEqual(project_name(folder("photo-map"), names), "Atlas")
        self.assertEqual(project_name(folder("other"), names), "By path")
        self.assertEqual(project_name(folder("deep", "other"), names), "By name")
        self.assertEqual(project_name(folder("another"), names), "Another")

    def test_id(self):
        self.assertEqual(project_id(folder("a")), project_id(folder("a") + SEP))
        self.assertNotEqual(project_id(folder("a")), project_id(folder("b")))
        self.assertNotEqual(project_id(folder("x", "a")), project_id(folder("y", "a")))
        self.assertRegex(project_id(folder("photo-map")), r"^p[0-9a-f]{12}$")
        names = {"new-map": "Atlas", "old-map": "atlas"}
        self.assertEqual(project_id(folder("new-map"), names), project_id(folder("old-map"), names))

    @unittest.skipUnless(os.name == "nt", "other systems tell letter case apart")
    def test_windows_folders_ignore_case_and_slashes(self):
        self.assertEqual(project_id("C:\\X\\a"), project_id("c:/x/A/"))
        self.assertEqual(project_name("C:\\X\\a", {"c:/x/A": "Atlas"}), "Atlas")

    def test_file_kind(self):
        self.assertEqual([file_kind(a) for a in ("a.MP4", "a.png", "a.wav", "a.html", "a.pdf", "a.zip", "a", "mp4")],
                         ["video", "image", "audio", "page", "document", "file", "file", "file"])


class StatusTest(h.StoreTest):
    def job(self, rows, status=None, store=None, **more):
        self.chat("s1", rows)
        if status:
            self.open_chat("s1", status, **more)
        return h.jobs((store or self.store()).snapshot()).get("s1")

    def close(self):
        (self.root / "sessions" / "s1.json").unlink()

    def test_working(self):
        j = self.job([h.request(t=T - 60), h.tool("Bash", {"description": "Run the tests"})], "busy")
        self.assertEqual((j["status"], j["since"], j["result"], j["open"]), ("working", h.iso(T - 60), None, True))
        self.assertEqual(j["current"], {"text": "Run the tests", "time": h.iso(T), "source": "command"})

    def test_fresh_helper_counts_as_working(self):
        path = self.chat("s1", [h.request(), h.tool("Agent", key="ag"), h.result("ag"), h.text("A helper is working.")])
        self.open_chat("s1")
        self.helper(path, "a1", T - 30, description="Check the cover", toolUseId="ag")
        s = self.store()
        j = h.jobs(s.snapshot())["s1"]
        self.assertEqual((j["status"], j["helpers"]), ("working", [{"name": "Check the cover", "state": "working"}]))
        self.clock = T + 29 * MIN  # in an open chat a long silence still counts
        self.assertEqual(h.jobs(s.snapshot())["s1"]["status"], "working")
        self.clock = T + 31 * MIN
        self.assertEqual(h.jobs(s.scan())["s1"]["status"], "done")

    def test_question_comes_before_a_silent_helper(self):
        path = self.chat("s1", [h.request(), h.text("Shall I?")])
        self.open_chat("s1")
        self.helper(path, "a1", T - 30, description="Check")
        s = self.store()
        self.assertEqual(h.jobs(s.snapshot())["s1"]["status"], "working")
        self.clock = T + 100
        self.assertEqual(h.jobs(s.scan())["s1"]["status"], "waiting")

    def test_silent_helper_of_a_closed_chat(self):
        self.helper(self.chat("s1", [h.request(), h.text("Done.")]), "a1", T - 100, description="Check")
        self.assertEqual(h.jobs(self.store().snapshot())["s1"]["status"], "done")

    def test_since_is_the_moment_the_silent_helper_was_given_up(self):
        path = self.chat("s1", [h.request(), h.text("Waiting for the helper.")])
        self.open_chat("s1")
        self.helper(path, "a1", T, description="x")
        s = self.store()
        s.scan()
        self.clock = T + 31 * MIN
        j = h.jobs(s.scan())["s1"]
        self.assertEqual((j["status"], j["since"]), ("done", h.iso(self.clock)))
        self.clock += 60
        self.assertIsNone(s.scan())

    def test_window_waits_even_while_busy(self):
        j = self.job([h.request(), h.tool("AskUserQuestion", WINDOW)], "busy")
        self.assertEqual((j["status"], j["question"]["text"], j["question"]["kind"], j["question"]["held"]), ("waiting", "Which one?", "question", None))
        self.assertEqual(self.job([h.result()])["status"], "working")

    def test_stopped_by_the_person(self):
        j = self.job([h.request(), h.plan(items=h.items(("Draw the cover", "in_progress"))), h.tool("Bash"), interrupted()], "idle")
        self.assertEqual((j["status"], j["problem"]), ("problem", {"text": "You stopped it halfway", "detail": "Last step: Draw the cover"}))
        self.close()
        self.assertEqual(self.job([])["status"], "problem")
        self.clock = T + 25 * HOUR
        self.assertEqual(self.store().snapshot()["jobs"], [])

    def test_permission(self):
        j = self.job([h.request(), h.tool("Bash", {"description": "Publish the site"})], "waiting", statusUpdatedAt=int((T - 5) * 1000))
        self.assertEqual((j["status"], j["since"], j["question"]["kind"], j["question"]["text"]), ("waiting", h.iso(T - 5), "permission", "Wants your permission: Publish the site"))
        j = self.job([h.tool("AskUserQuestion", WINDOW, key="w")])
        self.assertEqual((j["question"]["kind"], j["question"]["text"]), ("question", "Which one?"))

    def test_limit_after_a_question_in_the_middle(self):
        """"Is it running? Let me check." must not hide that the work is stuck."""
        rows = [h.request(), h.text("Is the server running? Let me check.", ended=False), h.tool("Bash")]
        j = self.job([*rows, h.text("You've hit your limit", isApiErrorMessage=True, error="rate_limit")], "idle")
        self.assertEqual((j["status"], j["problem"]["text"], j["question"]), ("problem", "Usage limit reached", None))
        self.close()
        shutil.rmtree(self.root / "projects")
        self.assertEqual(self.job(rows)["status"], "problem")

    def test_unknown_state_of_a_session(self):
        j = self.job([h.request(), h.text("Finished.")], "shell")  # a word a later version may use
        self.assertEqual(j["status"], "done")

    def test_number_of_a_process_used_again(self):
        for began, expected in ((T - 9000, "working"), (T, "problem"), (None, "working")):
            store = self.store(started=lambda pid, began=began: began)
            self.assertEqual(self.job([h.request(), h.tool("Bash")], "busy", store=store, updatedAt=int((T - 3600) * 1000))["status"], expected, began)

    def test_same_chat_in_two_folders(self):
        """It moved: the record written last counts, whatever the order of the folders."""
        for older, newer in (("a", "b"), ("b", "a")):
            with self.subTest(newer):
                shutil.rmtree(self.root / "projects", ignore_errors=True)
                for name, row, t in ((older, h.text("Finished."), T - 50), (newer, h.text("Shall I go on?"), T - 5)):
                    path = self.root / "projects" / name / "s1.jsonl"
                    h.write(path, [h.request(t=T - 60), row], "w")
                    os.utime(path, (t, t))
                self.assertEqual(h.jobs(self.store().snapshot())["s1"]["status"], "waiting")

    def test_app(self):
        for entry, expected in (("cli", "terminal"), ("claude-desktop", "desktop"), ("claude-vscode", "ide"), ("sdk-cli", None), ("new", None), (5, None)):
            with self.subTest(entry):
                (self.root / "projects").exists() and shutil.rmtree(self.root / "projects")
                self.assertEqual(self.job([dict(h.request(), entrypoint=entry), h.text("Done.")])["app"], expected)

    def test_permission_shows_what_exactly(self):
        command = "rm -rf build && \\\n  npm run migrate -- --env=production"
        for given, text, detail in (({"description": "Publish the site", "command": command}, "Wants your permission: Publish the site", command),
                                    ({"file_path": "/srv/x/a.txt", "content": "secret"}, "Wants your permission", "/srv/x/a.txt"),
                                    ({"command": "x" * 5000}, "Wants your permission", "x" * 1000 + "\n[… 3000 …]\n" + "x" * 1000), ({"command": 5}, "Wants your permission", "Bash")):
            with self.subTest(detail):
                (self.root / "projects").exists() and shutil.rmtree(self.root / "projects")
                q = self.job([h.request(), h.tool("Bash", given)], "waiting", waitingFor="permission prompt")["question"]
                self.assertEqual((q["text"], q["detail"]), (text, detail))
        shutil.rmtree(self.root / "projects")
        q = self.job([h.request(), h.tool("Bash", {"command": "one", "description": "First"}, key="a"), h.tool("Bash", {"command": "two", "description": "Second"}, key="b")],
                     "waiting", waitingFor="permission prompt")["question"]
        self.assertEqual((q["text"], q["detail"]), ("Wants your permission", "one\n\ntwo"))  # the record does not say which of them is asked about
        shutil.rmtree(self.root / "projects")
        q = self.job([h.request(), h.tool("Bash", {"command": "rm -rf build"}, key="a"), h.tool("mcp__db__drop", {"table": "orders"}, key="b"), h.tool("Agent", {"description": "Look around"}, key="c")],
                     "waiting", waitingFor="permission prompt")["question"]
        self.assertEqual((q["text"], q["detail"]), ("Wants your permission", "rm -rf build\n\nmcp__db__drop\n\nAgent: Look around"))  # nothing that waits is left out
        shutil.rmtree(self.root / "projects")
        q = self.job([h.request(), *(h.tool("Bash", {"command": str(n)}, key=f"k{n}") for n in range(12))], "waiting", waitingFor="permission prompt")["question"]
        self.assertEqual(q["detail"].split("\n\n"), [*map(str, range(10)), "[… +2 …]"])
        self.assertIsNone(self.job([h.request(), h.tool("Bash", {"command": "x"})], "waiting", waitingFor="input needed")["question"]["detail"])

    def test_what_an_open_chat_waits_for(self):
        for what, expected in (("input needed", "Waiting for your answer"), ("dialog open", "A window in this chat is waiting for you"),
                               ("worker request", "A window in this chat is waiting for you"), ("permission prompt", "Wants your permission"),
                               ("something new", "Wants your permission"), (None, "Wants your permission"), (5, "Wants your permission")):
            with self.subTest(what):
                j = self.job([h.request()], "waiting", waitingFor=what)
                self.assertEqual((j["status"], j["question"]["text"], j["question"]["certain"], j["question"]["window"]), ("waiting", expected, True, True))

    def test_question_in_a_closed_chat(self):
        j = self.job([h.request(), h.wrap_up("R", "Which one?", [{"label": "A"}], T - 9), h.result("box"), h.text("Waiting.")])
        self.assertEqual((j["status"], j["since"], j["question"]["certain"], j["open"]), ("waiting", h.iso(T - 9), True, False))

    def test_service_errors(self):
        error = lambda code, m="API Error?": h.text(m, isApiErrorMessage=True, error=code)  # noqa: E731
        j = self.job([h.request(), error("rate_limit", "Limit reached · resets at 3pm (UTC)")], "idle")
        self.assertEqual((j["status"], j["problem"]), ("problem", {"text": "Usage limit reached", "detail": "Opens again: 3pm (UTC)"}))
        for code, expected in (("brand_new", "The service reported an error"), ("overloaded_error", "The service is overloaded, work stopped halfway"),
                               ("authentication_failed", "Sign-in failed, you need to sign in again")):
            self.assertEqual(self.job([error(code)])["problem"]["text"], expected)
        self.assertEqual(self.job([h.request("Go on"), h.text("Done.")])["status"], "done")

    def test_every_error_has_a_text_in_both_languages(self):
        for lang in i18n.LANGS:
            for name in {*st.ERRORS.values(), "unknown"}:
                self.assertIn(f"problem.{name}", i18n.table(lang))

    def test_unfinished_turn(self):
        rows = [h.request(), h.plan(items=h.items(("Draw the cover", "in_progress"))), h.tool("Bash")]
        self.assertEqual(self.job(rows, "idle")["status"], "unclear")
        self.close()
        j = self.job([])
        self.assertEqual((j["status"], j["problem"]), ("problem", {"text": "It stopped halfway, the chat is closed", "detail": "Last step: Draw the cover"}))

    def test_incomplete_last_text_is_not_done(self):
        for reason, words in (("max_tokens", "too long"), ("refusal", "refused"), ("pause_turn", "paused")):
            j = self.job([h.request(), h.assistant([{"type": "text", "text": "Half"}], stop=reason)], "idle")
            self.assertEqual(j["status"], "problem")
            self.assertIn(words, j["problem"]["text"])
        self.assertEqual(self.job([h.request(), h.assistant([{"type": "text", "text": "Half"}], stop="new_reason")])["status"], "unclear")
        self.assertEqual(self.job([h.request(), h.assistant([{"type": "text", "text": "Half"}], stop=None)])["status"], "unclear")
        self.close()
        self.assertEqual(self.job([])["status"], "unclear")
        self.assertEqual(self.job([h.row("system", subtype="stop_hook_summary")])["status"], "done")  # the turn really ended

    def test_turn_that_ends_with_the_box(self):
        self.assertEqual(self.job([h.request(), h.wrap_up("Done.")])["status"], "problem")  # the box has no result
        self.assertEqual(self.job([h.result("box")])["status"], "done")
        self.assertEqual(self.job([], "idle")["status"], "done")
        self.assertEqual(self.job([], "busy")["status"], "working")

    def test_notice_after_the_end(self):
        self.assertEqual(self.job([h.request(), h.text("Done."), h.notice(T + 5)])["status"], "done")

    def test_dead_process_means_closed(self):
        self.chat("s1", [h.request(), h.tool("Bash")])
        self.open_chat("s1", "busy")
        self.assertEqual(h.jobs(self.store(alive=lambda pid, started: False).snapshot())["s1"]["status"], "problem")

    def test_helper_list(self):
        path = self.chat("s1", [h.request(), *(h.tool("Agent", key=f"g{n}") for n in range(10)), h.text("Fine.")])
        for n in range(10):
            self.helper(path, f"a{n}", T - 500 - n, description=f"Work {n}", toolUseId=f"g{n}", finished=True)
        self.helper(path, "old", T - 400, description="Older turn", toolUseId="other", finished=True)
        self.helper(path, "stop", T - 450, description="Stopped", toolUseId="g0", stoppedByUser=True)
        self.helper(path, "live", T - 5, toolUseId="g1")
        found = h.jobs(self.store().snapshot())["s1"]["helpers"]
        self.assertEqual(len(found), st.MAX_HELPERS)
        self.assertEqual([(x["name"], x["state"]) for x in found[:3]], [("Helper", "working"), ("Stopped", "stopped"), ("Work 0", "done")])

    # ---- rows that cannot be read ----
    def test_broken_row_makes_it_unclear(self):
        s = self.store()
        self.job([h.request(), h.text("Done.")], "idle", s)
        self.chat("s1", [json.dumps(h.text("Shall I?"))[:-20]])
        b = s.scan()
        self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"], b["reading"]["unreadable"]), ("unclear", "partial", 1))
        self.chat("s1", [h.request(t=T + 1), h.text("Fine.", T + 1)])
        b = s.scan()
        self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"]), ("done", "ok"))

    def last_row(self, raw, end=b"\n"):
        """A raw row after finished work: (status, state of reading)."""
        path = self.chat("s1", [h.request(), h.text("Done.")], mode="w")
        with open(path, "ab") as f:
            f.write(raw + end)
        os.utime(path, (T, T))
        b = self.store().snapshot()
        return h.jobs(b)["s1"]["status"], b["reading"]["state"]

    @staticmethod
    def raw(row):
        return json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def test_half_written_message_is_not_done(self):
        answer, words = self.raw(h.text("A long answer. " * 400)), self.raw(h.request("Do this too"))
        self.assertLess(answer.find(b'"message"'), answer.find(b'"type":"assistant"'))  # order of the fields in real records
        queued = self.raw(h.row("attachment", attachment={"type": "queued_command", "prompt": "This too", "origin": {"kind": "human"}}))
        deep = self.raw(h.assistant("DEEP")).replace(b'"DEEP"', b"[" * 200_000 + b"]" * 200_000)
        for name, raw in (("end cut", answer[:-20]), ("cut in the middle", answer[:3000]), ("cut early", answer[:60]), ("cut in the first field", answer[:12]),
                          ("request cut", words[:-40]), ("queued request cut", queued[:-9]), ("too deep", deep), ("null bytes", b"\0" * 500),
                          ("null bytes before a row", b"\0" * 9 + answer), ("huge and cut", self.raw(h.text("x" * 2_200_000))[:-30]),
                          ("huge", self.raw(h.text("x" * 2_200_000)))):
            with self.subTest(name):
                self.assertEqual(self.last_row(raw), ("unclear", "partial"))

    def test_broken_row_that_is_no_message(self):
        side = self.raw(h.assistant([{"type": "text", "text": "x"}], isSidechain=True))
        extra = self.raw(h.row("attachment", attachment={"type": "hook_success", "content": "x"}))
        call = b'{"type":"api-request-blob","sessionId":"s1","data":{"messages":[{"role":"user","type":"user"'
        for raw in (side[:-9], extra[:-9], call, self.raw(h.row("system", subtype="x"))[:-9], b'{"type":"last-prompt","lastPrompt":"\"user\"'):
            with self.subTest(raw[:60]):
                self.assertEqual(self.last_row(raw), ("done", "ok"))

    def test_last_row_without_an_end(self):
        half = self.raw(h.text("Shall I?"))[:-20]
        self.clock = T + 5
        self.assertEqual(self.last_row(half, b""), ("done", "ok"))  # may still be being written
        self.clock = T + 11
        self.assertEqual(self.last_row(half, b""), ("unclear", "partial"))
        self.assertEqual(self.last_row(half[:12], b""), ("unclear", "partial"))
        self.assertEqual(self.last_row(b'{"type":"last-prompt","lastPr', b""), ("done", "ok"))

    def test_stopped_work_is_not_unreadable(self):
        stream = h.assistant([{"type": "text", "text": "Half"}], T + 2, None)
        for between in ([stream], [json.dumps(stream)[:-20]], [h.tool("Bash", {}, T + 2)]):
            for is_open in (False, True):
                self.chat("s1", [h.request(), *between, interrupted(T + 3)], mode="w")
                if is_open:
                    self.open_chat("s1")
                j = h.jobs(self.store().snapshot())["s1"]
                self.assertEqual((j["status"], j["problem"]["text"]), ("problem", "You stopped it halfway"))
            self.close()

    # ---- session files ----
    def test_missing_pid_or_status_is_not_closed(self):
        self.chat("s1", [h.request(), h.tool("Bash")])
        for missing in ("pid", "status"):
            path = self.open_chat("s1", "busy", pid=os.getpid())
            data = json.loads(path.read_text(encoding="utf-8"))
            del data[missing]
            path.write_text(json.dumps(data), encoding="utf-8")
            b = self.store(alive).snapshot()
            self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"]), ("unclear", "partial"), missing)

    def test_session_file_broken_for_good(self):
        self.chat("s1", [h.request(), h.tool("Bash")])
        path = self.open_chat("s1", "busy")
        s = self.store()
        s.scan()
        path.write_text('{"pid":', encoding="utf-8")
        s.scan()
        self.clock += 9
        self.assertEqual(h.jobs(s.snapshot())["s1"]["status"], "working")
        self.clock += 3
        b = s.scan()
        self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"]), ("unclear", "partial"))
        self.open_chat("s1", "busy")
        self.assertEqual(s.scan()["reading"]["state"], "ok")

    def test_half_written_session_file(self):
        self.chat("s1", [h.request(), h.tool("Bash")])
        path = self.open_chat("s1", "busy")
        s = self.store()
        s.scan()
        path.write_text('{"pid": 1, "sess', encoding="utf-8")
        self.assertIsNone(s.scan())  # the previous state holds
        b = self.store().snapshot()  # never read: not called closed
        self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"]), ("unclear", "partial"))


class CommandTest(h.StoreTest):
    """The answer of `claude agents --json` next to the session files."""

    @staticmethod
    def told(status="waiting", waiting=None, pid=None, name=None):
        return {"status": status, "waitingFor": waiting, "name": name, "cwd": None, "pid": pid}

    def setUp(self):
        super().setUp()
        self.chat("s1", [h.request(), h.tool("Bash", {"description": "Publish the site"})])
        self.asked = None

    def snap(self, **more):
        return self.store(agents=lambda: self.asked, **more).snapshot()

    def test_the_newer_one_wins(self):
        self.open_chat("s1", "busy", updatedAt=int(T * 1000))
        self.asked = (T + 1, {"s1": self.told(waiting="input needed")})
        j = h.jobs(self.snap())["s1"]
        self.assertEqual((j["status"], j["question"]["text"]), ("waiting", "Waiting for your answer"))
        self.asked = (T - 1, {"s1": self.told()})
        self.assertEqual(h.jobs(self.snap())["s1"]["status"], "working")

    def test_fills_in_a_status_the_file_does_not_have(self):
        path = self.open_chat("s1")
        path.write_text(json.dumps({"pid": 1, "sessionId": "s1"}), encoding="utf-8")
        self.asked = (T, {"s1": self.told("busy")})
        b = self.snap()
        self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"]), ("working", "ok"))

    def test_command_does_not_revive_a_closed_chat(self):
        self.open_chat("s1", "busy")
        self.asked = (T + 1, {"s1": self.told("busy")})
        self.assertFalse(h.jobs(self.snap(alive=lambda pid, started: False))["s1"]["open"])
        self.open_chat("other")
        (self.root / "sessions" / "s1.json").unlink()
        self.assertFalse(h.jobs(self.snap())["s1"]["open"])

    def test_without_files_the_command_is_enough(self):
        self.asked = (T, {"s1": self.told(waiting="dialog open", pid=7)})
        b = self.snap()
        self.assertEqual((h.jobs(b)["s1"]["question"]["text"], b["reading"]["state"]), ("A window in this chat is waiting for you", "ok"))
        self.assertFalse(h.jobs(self.snap(alive=lambda pid, started: False))["s1"]["open"])
        self.asked = (T, {"s1": self.told("busy")})  # without a process number there is nothing to check
        self.assertTrue(h.jobs(self.snap(alive=lambda pid, started: False))["s1"]["open"])

    def test_files_with_another_shape(self):
        path = self.open_chat("s1")
        path.write_text('{"version": 9, "session": {"id": "s1"}}', encoding="utf-8")
        s = self.store(agents=lambda: self.asked)
        self.asked = (T - 1, {})  # asked before the file was seen: it cannot know
        b = s.snapshot()
        self.assertEqual((h.jobs(b)["s1"]["status"], b["reading"]["state"]), ("unclear", "partial"))
        self.asked = (T + 1, {"s1": self.told("busy")})
        b = s.scan()
        self.assertEqual((h.jobs(b)["s1"]["status"], h.jobs(b)["s1"]["open"], b["reading"]["state"]), ("working", True, "ok"))
        self.asked = (T + 2, {})
        self.assertEqual(h.jobs(s.scan())["s1"]["status"], "problem")

    def test_name_of_the_chat(self):
        self.open_chat("s1", "busy")
        self.asked = (T + 1, {"s1": self.told("busy", name="Named outside")})
        self.assertEqual(h.jobs(self.snap())["s1"]["name"], "Named outside")
        self.open_chat("s1", "busy", name="Named in the file")
        self.assertEqual(h.jobs(self.snap())["s1"]["name"], "Named in the file")
        self.chat("s1", [{"type": "custom-title", "customTitle": "Named in the record"}])
        self.assertEqual(h.jobs(self.snap())["s1"]["name"], "Named in the record")


class HeldTest(h.StoreTest):
    """A question whose hook is waiting for an answer from the screen."""

    def setUp(self):
        super().setUp()
        self.questions = [{"question": "Which colour?", "multiSelect": True, "options": [{"label": "Blue", "description": ""}, {"label": "Red", "description": ""}]}]
        self.held = {"s1": {"id": "q7", "since": T - 3, "questions": self.questions}}

    def snap(self):
        return h.jobs(self.store(held=lambda: self.held).snapshot())

    def test_before_the_call_is_in_the_record(self):
        self.chat("s1", [h.request(), h.text("I need a colour.", ended=False)])
        self.open_chat("s1", "busy")
        j = self.snap()["s1"]
        q = j["question"]
        self.assertEqual((j["status"], j["since"], q["text"], q["held"], q["certain"], q["window"], q["reason"]),
                         ("waiting", h.iso(T - 3), "Which colour?", "q7", True, True, "I need a colour."))
        self.assertEqual((q["parts"][0]["multi"], [o["name"] for o in q["parts"][0]["options"]]), (True, ["Blue", "Red"]))

    def test_same_mark_with_and_without_the_hook(self):
        self.chat("s1", [h.request(), h.tool("AskUserQuestion", {"questions": self.questions})])
        self.open_chat("s1", "busy")
        with_hook = self.snap()["s1"]["question"]
        self.held = {}
        without = self.snap()["s1"]["question"]
        self.assertEqual((with_hook["mark"], with_hook["held"], without["held"]), (without["mark"], "q7", None))

    def test_the_same_window_again_in_one_turn(self):
        """Otherwise the screen says "Answered" and no notification is sent for the second one."""
        rows = [h.request(), h.tool("AskUserQuestion", {"questions": self.questions}, T - 5, key="w1")]
        self.chat("s1", rows)
        self.open_chat("s1", "busy")
        first = self.snap()["s1"]["question"]["mark"]
        rows.append(h.result("w1", T - 4))
        self.chat("s1", rows)
        second = self.snap()["s1"]["question"]["mark"]   # the hook holds it, the file does not have it yet
        self.chat("s1", [*rows, h.tool("AskUserQuestion", {"questions": self.questions}, T - 3, key="w2")])
        self.assertEqual(self.snap()["s1"]["question"]["mark"], second)
        self.held = {}
        self.assertEqual(self.snap()["s1"]["question"]["mark"], second)
        self.assertNotEqual(first, second)

    def test_only_its_own_chat(self):
        self.chat("s2", [h.request(), h.text("Shall I?")])
        self.assertIsNone(self.snap()["s2"]["question"]["held"])

    def test_wins_over_an_unreadable_record_and_over_age(self):
        self.chat("s1", [h.request(t=T - 80 * HOUR), h.tool("Bash", {}, T - 80 * HOUR), "{half"], mtime=T)
        self.assertEqual(self.snap()["s1"]["status"], "waiting")

    def test_answered_window(self):
        self.chat("s1", [h.request(), h.tool("AskUserQuestion", {"questions": self.questions}, key="w")])
        s = self.store()
        s.scan()
        texts = [q["question"] for q in self.questions]
        self.assertFalse(s.answered_window("s1", T, texts))
        self.chat("s1", [h.result("w", T + 5)])
        s.scan()
        self.assertTrue(s.answered_window("s1", T, texts))
        self.assertFalse(s.answered_window("s1", T + 6, texts))  # an older question
        self.assertFalse(s.answered_window("s1", T, ["Another window of this chat?"]))
        self.assertFalse(s.answered_window("s1", T, [*texts, "One more?"]))  # another window that shares a question
        self.assertFalse(s.answered_window("none", T, texts))


class SnapshotTest(h.StoreTest):
    def names(self, snapshot):
        return [p["name"] for p in snapshot["projects"]]

    def test_fields(self):
        self.chat("s1", [{"type": "custom-title", "customTitle": "Agent work"}, h.request(), h.text("Shall I?")])
        b = self.store().snapshot()
        self.assertEqual(set(b), {"time", "lang", "reading", "jobs", "projects", "upcoming"})
        self.assertEqual((b["lang"], b["reading"], b["upcoming"]), ("en", {"state": "ok", "unreadable": 0, "reason": None}, []))
        (j,) = b["jobs"]
        self.assertEqual(set(j), {"id", "project", "projectName", "name", "status", "since", "start", "open", "question", "problem", "current", "steps",
                                  "helpers", "result", "files", "filesNote", "place", "app"})
        self.assertEqual(set(j["question"]), {"text", "mark", "raw", "held", "certain", "kind", "window", "parts", "reason", "detail"})
        self.assertEqual((j["projectName"], j["name"]), ("Photo map", "Agent work"))
        self.assertEqual(b["projects"], [{"id": j["project"], "name": "Photo map", "last": h.iso(T)}])
        self.assertIn("sample", j.pop("place"))
        self.assertNotIn("sample", json.dumps(b))  # no other path gets out

    def test_place(self):
        home = os.path.expanduser("~")
        for folder, expected in ((os.path.join(home, "code", "photo-map"), "~/code/photo-map"), (home, "~"), (home + "2", home + "2"), ("/srv/x", "/srv/x"), (None, None), (5, None)):
            self.assertEqual(st.shown_folder(folder), expected)

    def test_two_files_with_the_same_name(self):
        self.chat("s1", [h.request(), h.tool("SendUserFile", {"files": ["sub1/same.md", "sub2/same.md"]}), h.tool("SendUserFile", {"files": ["sub1/same.md"]}), h.text("Ready.")])
        sent = h.jobs(self.store().snapshot())["s1"]["files"]
        self.assertEqual([f["name"] for f in sent], ["same.md", "same.md"])
        self.assertEqual(len({f["id"] for f in sent}), 2)

    def test_the_same_sentence_in_a_new_turn_is_a_new_question(self):
        self.chat("s1", [h.request(t=T - 9), h.text("Shall I?", T - 9)])
        s = self.store()
        first = h.jobs(s.snapshot())["s1"]["question"]
        self.chat("s1", [h.request("Next", T), h.text("Shall I?")])
        second = h.jobs(s.scan())["s1"]["question"]
        self.assertNotEqual(first["mark"], second["mark"])
        self.assertEqual(first["raw"], second["raw"])

    def test_facts_for_the_server(self):
        self.chat("s1", [h.request(), h.text("Shall I?")])
        s = self.store()
        s.scan()
        j = s.job("s1")
        self.assertEqual((j["folder"], j["status"], j["question"]["raw"]), (h.CWD, "waiting", st.tx.mark("Shall I?")))
        self.assertIsNone(s.job("none"))
        self.open_chat("s1", "waiting")
        s.scan()
        self.assertIsNone(s.job("s1")["question"]["raw"])  # a permission has nothing to dismiss

    def test_age_limits(self):
        for name, m, age in (("a", "Shall I?", 71), ("b", "Shall I?", 73), ("c", "Done.", 23), ("d", "Done.", 25)):
            # the file is fresh: the time of the last message counts
            self.chat(name, [h.request(t=T - age * HOUR), h.text(m, T - age * HOUR)], mtime=T)
        self.chat("e", [h.request(t=T - 5 * DAY), h.tool("Bash", {}, T - 5 * DAY)])
        self.open_chat("e", "busy")
        self.assertEqual(set(h.jobs(self.store().snapshot())), {"a", "c", "e"})

    def test_a_record_without_a_request_is_no_job(self):
        self.chat("s1", [h.notice(), h.text("Shall I?")])
        self.chat("s2", [h.assignment(), h.text("Shall I?")])
        self.assertEqual(set(h.jobs(self.store().snapshot())), {"s2"})

    def test_scheduled_run(self):
        self.chat("s1", [h.scheduled(), h.text("Shall I?")])
        j = h.jobs(self.store().snapshot())["s1"]
        self.assertEqual((j["status"], j["name"]), ("waiting", "Scheduled run"))

    def test_trial_chat_in_a_temp_folder(self):
        temp = "C:\\Users\\sample\\AppData\\Local\\Temp\\trial\\empty" if os.name == "nt" else "/tmp/trial/empty"
        no_origin = h.request("Only say OK")
        del no_origin["origin"]
        error = lambda: h.assistant([{"type": "text", "text": "Not logged in"}], T + 1, "stop_sequence", isApiErrorMessage=True, error="authentication_failed")  # noqa: E731
        self.chat("s1", [no_origin, error()], cwd=temp)
        b = self.store().snapshot()
        self.assertEqual((b["jobs"], b["projects"]), ([], []))
        self.clock = T + 5 * DAY
        self.assertEqual(self.store().snapshot()["projects"], [])
        self.clock = T + 60
        self.open_chat("s1")
        self.assertIn("s1", h.jobs(self.store().snapshot()))  # an open one is not hidden
        # real trouble: a request with a known source, or a real folder
        self.chat("s2", [h.request("Write the report"), error()], cwd=temp)
        self.chat("s3", [no_origin, error()])
        self.chat("s4", [h.assignment(), error()], cwd=temp)
        found = h.jobs(self.store().snapshot())
        self.assertEqual({k: found[k]["status"] for k in ("s2", "s3", "s4")}, dict.fromkeys(("s2", "s3", "s4"), "problem"))

    def test_copied_records(self):
        same = [h.request(), h.text("Shall I?")]
        self.chat("old", same, mtime=T - 50)
        self.chat("new", same, mtime=T - 5)
        self.assertEqual(set(h.jobs(self.store().snapshot())), {"new"})
        self.open_chat("old")
        s = self.store()
        self.assertEqual(set(h.jobs(s.snapshot())), {"old"})  # the open one stays
        self.chat("old", [h.request("Yes", T + 1), h.text("Done.", T + 1)])  # now it is other work
        self.assertEqual(set(h.jobs(s.scan())), {"old", "new"})

    def test_sent_files(self):
        for name, hours in (("s1", 25), ("s2", 23)):
            self.chat(name, [h.request(t=T - 30 * HOUR), h.tool("SendUserFile", {"files": ["b.mp4"], "caption": "**Note**"}, T - hours * HOUR), h.request(t=T - 60), h.text("Fine.")])
        self.chat("s3", [h.request(), h.text("See b.mp4.")])
        s = self.store()
        found = h.jobs(s.snapshot())
        self.assertEqual((found["s1"]["files"], found["s1"]["filesNote"]), ([], None))
        (f,) = found["s2"]["files"]
        self.assertEqual((f["kind"], f["name"], f["exists"], f["preview"], found["s2"]["filesNote"]), ("video", "b.mp4", False, "video", "Note"))
        self.assertEqual(s.file_path("s2", f["id"]), os.path.join(h.CWD, "b.mp4"))
        self.assertIsNone(s.file_path("s3", f["id"]))
        self.assertIsNone(s.file_path("s2", "0" * 16))
        self.assertIsNone(s.file_path("none", f["id"]))

    def test_order(self):
        self.chat("done", [h.request(), h.text("Done.")])
        self.chat("new-question", [h.request(), h.wrap_up("R", "Shall I?", t=T - 10)])
        self.chat("old-question", [h.request(), h.wrap_up("R", "Shall I?", t=T - 900)])
        self.chat("maybe", [h.request(), h.text("Shall I?", T - 5000)])
        self.chat("problem", [h.request(), h.text("x", isApiErrorMessage=True, error="server_error")])
        self.chat("unclear", [h.request(), h.assistant([{"type": "text", "text": "Half"}], stop=None)])
        for name, t in (("old-work", T - 800), ("new-work", T - 20)):
            self.chat(name, [h.request(t=t)])
            self.open_chat(name, "busy")
        self.assertEqual([j["id"] for j in self.store().snapshot()["jobs"]],
                         ["old-question", "new-question", "problem", "maybe", "new-work", "old-work", "unclear", "done"])

    # ---- projects ----
    def test_same_folder_name_in_different_places(self):
        for name, place in (("s1", folder("north", "photo-map")), ("s2", folder("south", "photo-map")), ("s3", folder("cook-book"))):
            self.chat(name, [h.request(), h.text("Done.")], place)
        b = self.store().snapshot()
        self.assertEqual(set(self.names(b)), {"Photo map (north)", "Photo map (south)", "Cook book"})
        self.assertEqual({j["id"]: j["projectName"] for j in b["jobs"]}, {"s1": "Photo map (north)", "s2": "Photo map (south)", "s3": "Cook book"})
        self.assertEqual(len({j["project"] for j in b["jobs"]}), 3)

    def test_worktree_counts_for_the_main_project(self):
        self.chat("s1", [h.request(), h.text("Done.")])
        self.chat("s2", [h.request(), h.text("Done.")], folder("photo-map", ".claude", "worktrees", "trial-1"))
        b = self.store().snapshot()
        self.assertEqual((self.names(b), len(b["jobs"])), (["Photo map"], 2))

    def test_quiet_projects(self):
        for name, days in (("two", 2), ("six", 6), ("twenty", 20)):
            self.chat(name, [h.request(t=T - days * DAY), h.text("Done.", T - days * DAY)], folder(name))
        self.chat("s1", [h.request(), h.text("Done.")], folder("today"))
        b = self.store().snapshot()
        self.assertEqual([(p["name"], p["last"]) for p in b["projects"]], [("Today", h.iso(T)), ("Two", h.iso(T - 2 * DAY)), ("Six", h.iso(T - 6 * DAY))])
        self.assertEqual([j["id"] for j in b["jobs"]], ["s1"])

    def test_project_folder(self):
        real = self.tmp / "work" / "photo-map"
        real.mkdir(parents=True)
        self.chat("s1", [h.request(), h.text("Done.")], str(real))
        self.chat("s2", [h.request(), h.text("Done.")])  # a folder that does not exist
        s = self.store()
        found = h.jobs(s.snapshot())
        self.assertEqual(s.project_folder(found["s1"]["project"]), str(real))
        self.assertIsNone(s.project_folder(found["s2"]["project"]))
        self.assertIsNone(s.project_folder("none"))
        self.assertEqual(s.project_of(str(real)), (found["s1"]["project"], found["s1"]["projectName"]))
        self.assertEqual(s.project_of(folder("unknown"))[1], "Unknown")

    def test_names_from_config_json(self):
        data = self.tmp / "data"
        data.mkdir()
        config, clock = data / "config.json", [0.0]

        def save(projects):
            config.write_text(json.dumps({"projects": projects}), encoding="utf-8")
            clock[0] += settings.RECHECK
        save({"Photo-Map": "Atlas", "old-map": "Atlas", "empty": " ", "number": 3})
        for name, place in (("s1", h.CWD), ("s2", folder("cook-book")), ("s3", folder("old-map"))):
            self.chat(name, [h.request(), h.text("Done.")], place)
        conf = settings.Settings(data, clock=lambda: clock[0])
        s = self.store(settings=conf)
        b = s.snapshot()
        self.assertEqual({j["id"]: j["projectName"] for j in b["jobs"]}, {"s1": "Atlas", "s2": "Cook book", "s3": "Atlas"})
        self.assertEqual(sorted(self.names(b)), ["Atlas", "Cook book"])
        save({h.CWD: "Map of photos"})
        self.assertTrue(conf.reload())
        self.assertEqual({j["id"]: j["projectName"] for j in s.scan()["jobs"]}, {"s1": "Map of photos", "s2": "Cook book", "s3": "Old map"})

    # ---- texts ----
    def test_turkish(self):
        self.chat("s1", [h.request(t=T - 9), h.tool("Edit")])
        self.open_chat("s1", "busy")
        self.chat("s2", [h.request(), h.text("x", isApiErrorMessage=True, error="rate_limit")], folder("ilk"))
        s = self.store()
        self.assertEqual(h.jobs(s.snapshot())["s1"]["current"]["text"], "Editing files")
        i18n.set_lang("tr")
        self.addCleanup(i18n.set_lang, "en")
        b = s.scan()
        found = h.jobs(b)
        self.assertEqual((b["lang"], found["s1"]["current"]["text"], found["s2"]["problem"]["text"], found["s2"]["projectName"]),
                         ("tr", "Dosyaları düzenliyor", "Kullanım sınırına ulaşıldı", "İlk"))

    # ---- files of other tools ----
    def side(self, name, data):
        p = self.tmp / name
        p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        self.saves = getattr(self, "saves", 0) + 1
        os.utime(p, (T + self.saves, T + self.saves))  # two saves of the same size within one tick of the clock look the same
        return str(p)

    def with_settings(self, **values):
        return self.store(settings={**settings.DEFAULTS, **values})

    def test_dismissed_questions(self):
        self.chat("s1", [h.request(), h.text("Shall I?")])
        self.chat("s2", [h.request(), h.text("Shall I go on?")])
        outside = self.side("outside.json", {"s1": st.tx.mark("Shall I?")})
        self.assertEqual({k: j["status"] for k, j in h.jobs(self.with_settings(dismissedFile=outside).snapshot()).items()}, {"s1": "done", "s2": "waiting"})
        own = self.side("dismissed.json", {"s2": st.tx.mark("Shall I go on?"), "s1": 5})
        s = self.store(own_dismissed=own)
        self.assertEqual({k: j["status"] for k, j in h.jobs(s.snapshot()).items()}, {"s1": "waiting", "s2": "done"})
        self.side("dismissed.json", "{half")
        self.assertIsNone(s.scan())  # the previous list holds

    def test_upcoming(self):
        self.assertEqual(self.with_settings().snapshot()["upcoming"], [])
        self.assertEqual(self.with_settings(upcomingFile=str(self.tmp / "none.json")).snapshot()["upcoming"], [])
        fields = {"time": "when", "title": "what"}
        p = self.side("next.json", [{"no": 1, "when": "2026-12-28 09:00", "what": "**Later**"}, {"no": 2, "when": "2026-12-27 10:00", "what": "Sooner"}])
        s = self.with_settings(upcomingFile=p, upcomingFields=fields)
        self.assertEqual(s.snapshot()["upcoming"], [{"time": "2026-12-27 10:00", "title": "Sooner"}, {"time": "2026-12-28 09:00", "title": "Later"}])
        for bad in ("[{half", "{}", [{"when": "2026-12-28 09:00", "what": "Fine"}, {"when": 5, "what": "Lost"}]):
            self.side("next.json", bad)
            self.assertIsNone(s.scan()["upcoming"], bad)
            self.side("next.json", [])
            self.assertEqual(s.scan()["upcoming"], [])

    # ---- state of reading ----
    def test_reading(self):
        self.chat("s1", [{"type": "user", "msg": 1}, {"type": "assistant", "msg": 2}], mtime=T)
        self.assertEqual(self.store().snapshot()["reading"], {"state": "partial", "unreadable": 1, "reason": "One chat could not be read or has an unknown format."})
        self.assertEqual(st.Store(self.tmp / "none" / "projects").snapshot()["reading"]["state"], "none")

    def test_record_that_becomes_readable_later(self):
        self.chat("s1", [h.request(), h.text("Done.")])
        s = self.store()
        with mock.patch("knockpit.reader.open", side_effect=PermissionError, create=True):
            self.assertEqual(s.snapshot()["reading"]["state"], "partial")
        b = s.scan()
        self.assertEqual((b["reading"]["state"], set(h.jobs(b))), ("ok", {"s1"}))

    def test_other_files_in_the_session_folder_are_not_opened(self):
        self.chat("s1", [h.request(), h.text("Done.")])
        self.open_chat("s1").with_suffix(".key").write_text("secret", encoding="utf-8")
        opened = []
        with mock.patch("builtins.open", side_effect=lambda path, *a, _real=open, **k: (opened.append(str(path)), _real(path, *a, **k))[1]):
            self.store().snapshot()
        self.assertTrue(any(a.endswith("s1.json") for a in opened))
        self.assertFalse([a for a in opened if a.endswith(".key")])


class IsolationTest(h.StoreTest):
    """An unexpected value in one record touches only that record."""

    def look(self, rows, kept=("good",), t=T, **more):
        self.chat("good", [h.request(), h.text("Done.")], folder("good"))
        self.chat("bad", rows, mtime=t)
        b = self.store(**more).snapshot()
        json.dumps(b, ensure_ascii=False).encode("utf-8")
        self.assertLessEqual(set(kept), set(h.jobs(b)))
        return b

    def test_message_is_a_text(self):
        old = h.request(t=T - 5 * DAY)
        old["message"] = "plain"
        self.look([old], t=T - 5 * DAY)
        self.look([dict(old, timestamp=h.iso(T))])

    def test_unexpected_tool_input(self):
        b = self.look([h.request(), h.tool("AskUserQuestion", {"questions": [{"question": 5}]}), h.plan(items=[{"content": "a", "status": []}])])
        self.assertEqual((b["reading"]["state"], b["reading"]["unreadable"]), ("partial", 1))

    def test_deep_json(self):
        self.assertEqual(self.look([h.request(), '{"type":"user","x":' + "[" * 200000])["reading"]["unreadable"], 1)

    def test_half_an_emoji(self):
        bad = lambda s: json.dumps(s).replace("X", "\\ud83d")  # noqa: E731
        next_, gone = self.tmp / "next.json", self.tmp / "gone.json"
        next_.write_text('[{"time":"2026-12-28 09:00","title":"Call \\ud83d"}]', encoding="utf-8")
        gone.write_text('{"bad":"\\ud83d"}', encoding="utf-8")
        b = self.look(['{"type":"custom-title","customTitle":"Name \\ud83d"}', h.request(), bad(h.text("Is it X?"))], ("good", "bad"),
                      settings={**settings.DEFAULTS, "upcomingFile": str(next_), "dismissedFile": str(gone)})
        self.assertEqual((b["reading"]["state"], b["upcoming"][0]["title"]), ("ok", "Call"))

    def test_unexpected_error_is_logged_once_without_content(self):
        self.chat("good", [h.request(), h.text("Done.")], folder("good"))
        self.chat("bad", [h.request("secret words"), h.text("Done.")])
        real = st.ChatReader.result

        def burst(r):
            if r.chat_id == "bad":
                raise KeyError("secret words")
            return real(r)
        with mock.patch.object(st.ChatReader, "result", burst), self.assertLogs("knockpit", "WARNING") as logged:
            s = self.store()
            for _ in range(3):
                b = s.snapshot()
                s.scan()
        self.assertEqual((set(h.jobs(b)), b["reading"]["unreadable"], len(logged.output)), ({"good"}, 1, 1))
        self.assertIn("bad", logged.output[0])
        self.assertIn("KeyError", logged.output[0])
        self.assertNotIn("secret", logged.output[0])

    def test_reader_that_fails(self):
        real = st.ChatReader._find_start

        def burst(r, f, size):
            if r.chat_id == "bad":
                raise RuntimeError
            return real(r, f, size)
        with mock.patch.object(st.ChatReader, "_find_start", burst):
            self.assertEqual(self.look([h.request(), h.text("Done.")])["reading"]["unreadable"], 1)

    def test_broken_side_and_session_files(self):
        deep = "[" * 200000
        side = self.tmp / "side.json"
        side.write_text(deep, encoding="utf-8")
        path = self.open_chat("x")
        for content in (deep, '{"sessionId":"good","pid":1,"status":["a"],"statusUpdatedAt":1e999,"cwd":5,"name":7}', '"\\ud83d"',
                        '{"sessionId":"good","pid":' + "9" * 40 + ',"status":5}'):
            path.write_text(content, encoding="utf-8")
            b = self.look([h.request(), h.text("Done.")], settings={**settings.DEFAULTS, "upcomingFile": str(side), "dismissedFile": str(side)})
            self.assertIsNone(b["upcoming"])
            self.assertEqual(b["reading"]["state"], "partial")


class ScanTest(h.StoreTest):
    def test_nothing_changed_opens_no_file(self):
        self.chat("s1", [h.request(), h.text("Done.")])
        self.chat("s2", [h.request(t=T - 5 * DAY), h.text("Done.", T - 5 * DAY)])
        self.open_chat("s1")
        s = self.store()
        self.assertIsNotNone(s.scan())
        with mock.patch("builtins.open", side_effect=AssertionError("a file was opened")):
            self.assertIsNone(s.scan())
            self.clock += st.FULL_SCAN + 1
            self.assertIsNone(s.scan())

    def test_added_rows_and_new_chats(self):
        self.chat("s1", [h.request(), h.text("Done.")])
        s = self.store()
        s.scan()
        self.chat("s1", [h.request("New", T + 1), h.text("Shall I?", T + 1)])
        self.assertEqual(h.jobs(s.scan())["s1"]["status"], "waiting")
        self.chat("s2", [h.request()])
        self.open_chat("s2", "busy")  # a chat that was just opened does not wait for the full scan
        self.assertIn("s2", h.jobs(s.scan()))
        self.chat("s3", [h.request(), h.text("Done.")])
        self.clock += st.FULL_SCAN + 1
        self.assertIn("s3", h.jobs(s.scan()))

    def test_deleted_record(self):
        path = self.chat("s1", [h.request(), h.text("Done.")])
        s = self.store()
        s.scan()
        path.unlink()
        self.clock += st.FULL_SCAN + 1
        self.assertEqual(s.scan()["jobs"], [])

    def test_old_record_moves_to_the_quiet_projects_and_back(self):
        self.chat("s1", [h.request(), h.text("Shall I?")])
        s = self.store()
        s.scan()
        self.clock = T + 4 * DAY
        b = s.scan()
        self.assertEqual((b["jobs"], [p["name"] for p in b["projects"]]), ([], ["Photo map"]))
        self.chat("s1", [h.request("Again", self.clock), h.text("Shall I?", self.clock)])
        self.clock += st.FULL_SCAN + 1
        self.assertEqual(h.jobs(s.scan())["s1"]["status"], "waiting")


if __name__ == "__main__":
    unittest.main()
