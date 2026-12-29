import json
import time
import unittest
from unittest import mock

import helpers as h
from knockpit import archive, i18n, reader as rd, text as tx
from knockpit.reader import MAX_LINE, ChatReader

T = h.NOW


def created(no, subject="Step", key=None, t=T, **more):
    return h.result(key or f"c{no}", t, f"Task #{no} created successfully: {subject}", **more)


def create(no, subject, t=T, **given):
    """A TaskCreate call and its result."""
    return [h.tool("TaskCreate", {"subject": subject, "description": "x", **given}, t, f"c{no}"), created(no, subject, t=t)]


def update(no, status=None, t=T, **given):
    return h.tool("TaskUpdate", {"taskId": str(no), **({"status": status} if status else {}), **given}, t, f"u{no}")


def filler(n=40, t=T):
    return [h.result("d", t, "z" * 40000) for _ in range(n)]


class ReaderBase(h.TempTest):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "sample-photo-map" / "s1.jsonl"

    def read(self, *rows):
        """A new record with only these rows."""
        self.path.unlink(missing_ok=True)
        h.write(self.path, rows)
        r = ChatReader(self.path)
        self.assertTrue(r.update())
        return r

    def add(self, r, *rows):
        h.write(self.path, rows)
        self.assertTrue(r.update())
        return r

    @staticmethod
    def list(r):
        return [(s["text"], s["state"]) for s in r.steps()]


class ReadingTest(ReaderBase):
    def test_half_written_row(self):
        r = self.read(h.request("Hello world"))
        s = json.dumps(h.text("Shall I?"), ensure_ascii=False).encode()
        with open(self.path, "ab") as f:
            f.write(s[:60])
        r.update()
        self.assertIsNone(r.question())
        with open(self.path, "ab") as f:
            f.write(s[60:] + b"\n")
        r.update()
        self.assertEqual(r.question()[1]["text"], "Shall I?")

    def test_only_added_rows_are_read(self):
        r = self.read(h.request(), h.text("One"))
        seen, real = [], r._take_line
        r._take_line = lambda s: (seen.append(s), real(s))
        r.update()
        self.assertEqual(seen, [])
        self.add(r, h.text("Two"))
        self.assertEqual(len(seen), 1)

    def test_shorter_file_is_read_from_the_start(self):
        r = self.read(h.request(), h.text("A long text " * 20 + "shall I?"))
        h.write(self.path, [h.request("New"), h.text("Fine.")], "w")
        r.update()
        self.assertIsNone(r.question())
        self.assertEqual(r.first_request, "New")

    def test_broken_and_huge_rows_are_skipped(self):
        r = self.read(h.request(), "{broken json", "[1]", '{"type":"unknown-kind","message":5}', {"type": "api-request-blob", "x": '"user"' * 5000},
                      h.result(content="x" * (MAX_LINE + 10)), h.text("Fine."))
        self.assertTrue(r.turn.done)
        self.assertFalse(r.unrecognised())

    def test_huge_row_is_never_parsed(self):
        h.write(self.path, [h.request(), h.result(content="x" * (MAX_LINE + 10)), h.text("Fine.")])
        sizes, real = [], json.loads
        with mock.patch.object(rd.json, "loads", lambda s, *a, **k: (sizes.append(len(s)), real(s, *a, **k))[1]):
            r = ChatReader(self.path)
            r.update()
            self.add(r, h.result("t2", content="x" * (MAX_LINE + 10)), h.text("Last."))
        self.assertEqual(r.turn.last_text, "Last.")
        self.assertTrue(sizes and max(sizes) <= MAX_LINE)

    def test_huge_message_with_a_picture_answers_the_question(self):
        content = [{"type": "image", "source": {"data": "A" * (MAX_LINE * 2)}}, {"type": "text", "text": "Like this"}]
        r = self.read(h.request(), h.text("Shall I?"))
        self.add(r, h.row("user", {"role": "user", "content": content}, T + 5, origin={"kind": "human"}))
        self.assertIsNone(r.question())
        again = ChatReader(self.path)  # from the end
        again.update()
        self.assertIsNone(again.question())
        self.assertEqual(again.turn.start, T + 5)

    def test_from_the_end_is_the_same_as_from_the_start(self):
        r = self.read({"type": "custom-title", "customTitle": "Name"}, h.request("First request", T - 500), *filler(), h.text("Old question?", T - 400),
                      h.request("Second", T - 300), h.plan(T - 290, items=h.items(("First step", "in_progress"), ("Second step", "pending"))),
                      *filler(), h.plan(T - 200, advance=True), *filler(), h.wrap_up("Recap", "Which one?", [{"label": "This"}], T - 100))
        self.assertGreater(self.path.stat().st_size, 4 << 20)
        whole = ChatReader(self.path)
        whole._offset = 0
        whole.update()
        for a in (r, whole):
            self.assertEqual((a.title, a.start, a.first_request, a.turn.start), ("Name", T - 500, "First request", T - 300))
            self.assertEqual(self.list(a), [("First step", "done"), ("Second step", "done")])
        self.assertEqual(r.question(), whole.question())

    def test_request_farther_than_the_limit(self):
        h.write(self.path, [h.request("First", T - 50), *filler(30), h.text("Shall I?")])
        with mock.patch.object(rd, "TURN_LIMIT", 300_000), mock.patch.object(rd, "PLAN_LIMIT", 300_000):
            r = ChatReader(self.path)
            r.update()
        self.assertEqual((r.is_job, r.start), (True, T - 50))
        self.assertEqual(r.question()[1]["text"], "Shall I?")

    def test_unreadable_file(self):
        r = ChatReader(self.tmp / "none.jsonl")
        self.assertFalse(r.update())
        self.assertTrue(r.error)

    def test_unknown_format(self):
        self.assertTrue(self.read({"type": "user", "msg": "x"}, {"type": "assistant", "msg": "y"}).unrecognised())

    def test_broken_row_after_the_last_message(self):
        good = json.dumps(h.text("Shall I?", T + 5), ensure_ascii=False)
        for name, s in (("cut", good[:-30]), ("time is a number", h.text("Shall I?", timestamp=5)),
                        ("content is an object", h.row("assistant", {"content": {"text": "x"}})),
                        ("deep", '{"type":"user","x":' + "[" * 200000), ("huge text", h.text("x" * (MAX_LINE + 9) + "\n\nShall I?"))):
            with self.subTest(name):
                r = self.read(h.request(), h.text("Done."), s)
                self.assertTrue(r.broken)
                self.add(r, h.request("Go on"), h.text("Fine."))
                self.assertFalse(r.broken)

    def test_last_row_still_being_written_is_not_broken(self):
        r = self.read(h.request(), h.text("Done."))
        with open(self.path, "ab") as f:
            f.write(json.dumps(h.text("Shall I?")).encode()[:-30])
        r.update()
        self.assertFalse(r.broken)
        self.assertTrue(r.turn.done)
        self.assertTrue(r.half_written())

    def test_half_an_emoji_is_dropped(self):
        r = self.read('{"type":"custom-title","customTitle":"Name \\ud83d"}', h.request(), json.dumps(h.text("Is it X?")).replace("X", "\\ud83d"))
        self.assertEqual((r.title, r.question()[1]["text"]), ("Name", "Is it ?"))
        self.assertEqual(rd.load_json(b'"\\ud83d\\ude00"'), "\U0001f600")  # a whole one stays

    def test_times(self):
        self.assertEqual(rd.parse_time(rd.iso(T)), T)
        self.assertEqual(rd.parse_time("2027-01-15T08:00:00"), T)  # without a zone it is UTC
        for bad in (None, 5, "yesterday", ""):
            self.assertIsNone(rd.parse_time(bad))
        for bad in (None, 1e30, float("inf"), float("nan")):
            self.assertIsNone(rd.iso(bad))

    def test_worktree_belongs_to_the_main_folder(self):
        for given, expected in (("C:\\x\\map\\.claude\\worktrees\\a", "C:\\x\\map"), ("/x/map/.claude/worktrees/a/b", "/x/map"),
                                ("/x/map/.claude", "/x/map/.claude"), ("/x/map", "/x/map")):
            self.assertEqual(rd.main_folder(given), expected)


class SourceTest(ReaderBase):
    def test_which_messages_answer_a_question(self):
        no_origin = h.request("Yes, do it")
        del no_origin["origin"]
        local = lambda m: dict(no_origin, message={"role": "user", "content": m})  # noqa: E731
        queued = lambda k: h.row("attachment", attachment={"type": "queued_command", "prompt": "x", "origin": k})  # noqa: E731
        for name, s, answers in (
            ("person", h.request(), True), ("no origin", no_origin, True), ("another chat", h.assignment(), True),
            ("queued by the person", queued({"kind": "human"}), True), ("only a picture", local([{"type": "image", "source": {}}]), True),
            ("report of a helper", h.report(), False), ("notice", h.notice(), False), ("hook", h.hook_note(), False),
            ("queued report", queued({"kind": "peer", "handback": True}), False), ("queued notice", queued({"kind": "task-notification"}), False),
            ("local command", local("<command-name>/model</command-name>\n<command-message>model</command-message>"), False),
            ("output of a local command", local("<local-command-stdout>ok</local-command-stdout>"), False),
            ("shell line", local("<bash-input>ls</bash-input>"), False),
            ("skill call", h.request("<command-message>standup</command-message>\n<command-name>/standup</command-name>"), True),
            ("summary", dict(no_origin, isCompactSummary=True), False), ("row of a helper", h.request(isSidechain=True), False),
        ):
            with self.subTest(name):
                r = self.read(h.request(), h.wrap_up("Recap", "Which one?", [{"label": "A"}]), h.result("box"), s)
                self.assertEqual(r.question() is None, answers)

    def test_text_after_a_hook_keeps_the_question(self):
        r = self.read(h.request(), h.text("Done.\n\nShall I publish it?"), h.hook_note(), h.tool("Bash"), h.result(), h.text("Saved."))
        q = r.question()[1]
        self.assertEqual((q["text"], q["certain"], q["reason"]), ("Shall I publish it?", False, "Done."))

    def test_question_in_the_middle_of_a_turn_is_dropped_by_later_text(self):
        self.assertIsNone(self.read(h.request(), h.text("Why does it not open?", ended=False), h.tool("Bash"), h.result(), h.text("Fixed.")).question())

    def test_local_command_does_not_reopen_a_finished_turn(self):
        s = h.request("<command-name>/clear</command-name>")
        del s["origin"]
        self.assertTrue(self.read(h.request(), h.text("Done."), s).turn.done)

    def test_a_reminder_alone_is_no_request(self):
        s = h.request("<system-reminder>x</system-reminder>")
        del s["origin"]
        self.assertFalse(self.read(s, h.text("Fine")).is_job)

    def test_command_name_comes_from_the_request(self):
        s = h.request("<command-message>standup</command-message>\n<command-name>/standup</command-name>\n<command-args>for today</command-args>")
        self.assertEqual(self.read(s).first_request, "/standup for today")

    def test_scheduled_run_opens_a_job_but_answers_nothing(self):
        r = self.read(h.scheduled(T), h.text("Shall I?", T + 1), h.scheduled(T + 2), h.text("Checked.", T + 3))
        self.assertEqual((r.is_job, r.start, r.first_request), (True, T, rd.SCHEDULED))
        self.assertEqual(r.question()[1]["text"], "Shall I?")


class QuestionTest(ReaderBase):
    def test_question_in_the_paragraph_before_the_last(self):
        q = self.read(h.request(), h.text("Ready.\n\nWhich one **shall we take?**\n\nI will go on from there.")).question()[1]
        self.assertEqual((q["text"], q["certain"], q["kind"], q["window"]), ("Which one shall we take?", False, "question", False))
        self.assertIsNone(self.read(h.request(), h.text("Why? Because of this.\n\nDone.")).question())

    def test_only_the_question_sentence(self):
        q = self.read(h.request(), h.text("The draft is ready.\n\n**Result:** The cover is done.\n**Files:** a.py\nShall I publish it now? I will wait.")).question()[1]
        self.assertEqual(q["text"], "Shall I publish it now?")
        self.assertEqual(q["reason"], "Result: The cover is done. Files: a.py I will wait. The draft is ready.")

    def test_without_a_question_mark(self):
        for s in ("Let me know which one you prefer.", "Waiting for your approval.", "Please confirm the plan."):
            q = self.read(h.request(), h.text(f"Two covers are ready. {s}")).question()[1]
            self.assertEqual((q["text"], q["certain"], q["reason"]), (s, False, "Two covers are ready."))

    def test_polite_closing_is_no_question(self):
        for s in ("Let me know if you have any questions.", "Anything else?"):
            self.assertIsNone(self.read(h.request(), h.text(f"Two covers are ready.\n\n{s}")).question(), s)

    def test_greeting_is_no_question(self):
        self.assertIsNone(self.read(h.request("Hello!"), h.text("Hello, which file shall we open?")).question())
        self.assertIsNotNone(self.read(h.request("Hello!"), h.wrap_up("R", "Which file?")).question())

    def test_box(self):
        q = self.read(h.request(), h.wrap_up("Why it matters", "What shall I do?", [{"action": "create_pr"}, {"label": "**Wait** (Recommended)"}, {"action": "send_mail"}, 5]),
                      h.result("box"), h.text("Another question?")).question()[1]
        self.assertEqual((q["text"], q["certain"], q["reason"]), ("What shall I do?", True, "Why it matters"))
        self.assertEqual(q["parts"], [{"text": "What shall I do?", "multi": False, "options": [
            {"name": "Open a pull request", "description": None, "recommended": True}, {"name": "**Wait**", "description": None, "recommended": False},
            {"name": "send mail", "description": None, "recommended": False}]}])

    def test_box_in_turkish(self):
        i18n.set_lang("tr")
        self.addCleanup(i18n.set_lang, "en")
        q = self.read(h.request(), h.wrap_up("Özet", "Ne yapayım?", [{"action": "create_pr"}])).question()[1]
        self.assertEqual(q["parts"][0]["options"][0]["name"], "İncelemeye gönder")

    def test_a_question_before_a_tool_asks_nobody_when_the_work_stops(self):
        ask = lambda: (h.request(), h.text("Is the server running? Let me check.", ended=False), h.tool("Bash"))  # noqa: E731
        stopped = h.request("[Request interrupted by user]")
        del stopped["origin"]
        for rows in ((), (h.text("You've hit your limit", isApiErrorMessage=True, error="rate_limit"),), (h.result(), stopped)):
            self.assertIsNone(self.read(*ask(), *rows).question())
        self.assertEqual(self.read(h.request(), h.text("Shall I go on?"), h.text("You've hit your limit", isApiErrorMessage=True, error="rate_limit")).question()[1]["text"], "Shall I go on?")

    def test_a_file_written_again_and_longer(self):
        r = self.read(h.request("First"), h.text("One."))
        r.path.write_text("", encoding="utf-8")
        self.add(r, h.request("Second"), h.text("Two."), h.text("Three."), h.text("Shall I go on?"))
        self.assertEqual((r.first_request, r.broken, r.question()[1]["text"]), ("Second", None, "Shall I go on?"))

    def test_no_request_stops_the_program(self):
        for piece in ("<system-reminder>", "<system-reminder ", "</system-reminder", "<pasted_content ", "</cross-session-message", "<command-name>", "<command-args>", "<command-name> ", " ", "("):
            text = "<command-name>" + piece * (400_000 // len(piece))
            began = time.process_time()
            for content in (text, text[14:]):
                row = {"type": "user", "message": {"role": "user", "content": content}}
                rd.line_kind(row)
                archive._request_text(row)
            rd.window_question([{"question": "Go?", "options": [{"label": text}]}])
            self.assertLess(time.process_time() - began, 5, repr(piece))

    def test_very_many_calls_in_one_row(self):
        for name, given in (("TaskCreate", {"subject": "x"}), ("TaskUpdate", {"taskId": "1", "subject": "x"}), ("SendUserFile", {"files": ["a"]}), ("Bash", {"command": "x"}), ("Agent", {}),
                            ("TodoWrite", {"todos": [{"content": "x", "status": "pending"}]}), ("mcp__x__update_plan", {"advance": True}), ("AskUserQuestion", {"questions": [{"question": "x"}]})):
            calls = [{"type": "tool_use", "id": f"k{n}", "name": name, "input": given} for n in range(8000)]
            if name == "SendUserFile":
                calls = [dict(c, input={"files": [f"C:/x/{n}.txt"]}) for n, c in enumerate(calls)]
            began = time.process_time()
            r = self.read(h.request(), h.row("assistant", {"role": "assistant", "content": calls}))
            self.add(r, h.row("user", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"k{n}", "content": f"Task #{n}"} for n in range(8000)]}))
            r.question(), r.steps(), r.open_action()
            self.assertLess(time.process_time() - began, 8, name)

    def test_plan_is_cut(self):
        r = self.read(h.request(), *(h.tool("TaskCreate", {"subject": f"Step {n}"}, key=f"c{n}") for n in range(rd.PLAN_MAX + 5)))
        self.assertEqual(len(r.steps()), rd.PLAN_MAX)

    def test_long_reminder_before_a_request(self):
        self.assertEqual(self.read(h.request("<system-reminder>" + "z" * 30_000 + "</system-reminder>Build it")).first_request, "Build it")

    def test_reminders(self):
        for text, rest in (("a<system-reminder>x</system-reminder>b<system-reminder k='1'>\n</system-reminder >c", "abc"), ("a<system-reminder>b", "a<system-reminder>b"),
                           ("<system-reminder>x</system-reminder>a<system-reminder>", "a<system-reminder>"), ("a", "a")):
            self.assertEqual(rd.without_reminders(text), rest)

    def test_title_made_by_claude(self):
        r = self.read(h.request(), {"type": "ai-title", "aiTitle": " Boat trip "})
        self.assertEqual((r.title, r.own_title), (None, "Boat trip"))
        self.add(r, {"type": "custom-title", "customTitle": "Mine"}, {"type": "ai-title", "aiTitle": "Later"}, {"type": "ai-title", "aiTitle": 5})
        self.assertEqual((r.title, r.own_title), ("Mine", "Later"))

    def test_dismissed_question(self):
        r = self.read(h.request(), h.wrap_up("R", "Box?", [{"label": "A"}], T), h.text("A question in text?", T + 1))
        mark = tx.mark("A question in text?")
        self.assertIsNone(r.question(mark))
        self.assertIsNotNone(r.question("other"))
        self.add(r, h.notice(T + 2), h.text("A new question?", T + 3))
        self.assertEqual(r.question(mark)[1]["text"], "A new question?")

    def window(self, *questions):
        return h.tool("AskUserQuestion", {"questions": list(questions)}, key="w1")

    def test_window(self):
        r = self.read(h.request(), h.text("I need a colour.", ended=False), self.window({"question": "Which **colour**?", "header": "Colour", "options": [
            {"label": "Blue", "description": "Calm"}, {"label": "Red (Recommended)", "description": ""}]}))
        z, q = r.open_window()
        self.assertEqual((z, q["text"], q["kind"], q["certain"], q["window"], q["reason"]), (T, "Which **colour**?", "question", True, True, "I need a colour."))
        self.assertEqual(q["parts"], [{"text": "Which **colour**?", "multi": False, "options": [
            {"name": "Blue", "recommended": False, "description": "Calm"}, {"name": "Red", "recommended": True, "description": None}]}])
        self.add(r, h.result("w1", T + 7))
        self.assertIsNone(r.open_window())
        self.assertEqual(r.turn.answered, {"w1": (T + 7, {"Which **colour**?"})})

    def test_window_with_several_questions(self):
        q = self.read(h.request(), self.window({"question": "Colour?", "options": [{"label": "Blue"}]},
                                               {"question": "Size?", "multiSelect": True, "options": [{"label": "Tall", "description": "2 m"}]})).open_window()[1]
        self.assertEqual(q["text"], "1. Colour? 2. Size?")
        self.assertEqual([(p["text"], p["multi"], [o["name"] for o in p["options"]]) for p in q["parts"]],
                         [("Colour?", False, ["Blue"]), ("Size?", True, ["Tall"])])

    def test_window_is_shown_as_written(self):
        """Shortened paths, dropped tags or addresses would make two choices look the same."""
        for labels in (["src/a/config.json", "src/b/config.json"], ["<div>", "<span>", "`<p>`"], ["https://example.com/v1", "https://example.com/v2"],
                       ["__init__", "init"], ["commit 1a2b3c4", "commit 1a2b3c5"], ["x " * 150 + "one", "x " * 150 + "two"]):
            text = f"Which one: {labels[0]} or {labels[1]}?"
            (part,) = rd.window_question([{"question": text, "options": [{"label": a, "description": f"{a} is\nfine"} for a in labels]}])["parts"]
            self.assertEqual((part["text"], [o["name"] for o in part["options"]]), (text, labels))
            self.assertEqual([o["description"] for o in part["options"]], [f"{a} is fine" for a in labels])
        (o,) = rd.window_question([{"question": "Go?", "options": [{"label": "Yes (Recommended)"}]}])["parts"][0]["options"]
        self.assertEqual((o["name"], o["recommended"]), ("Yes", True))

    def test_box_is_shown_as_written(self):
        names = ["src/a/index.js", "src/b/index.js"]
        r = self.read(h.request(), h.tool("mcp__x__wrap_up", {"recap": "r", "ask": f"Keep {names[0]} or {names[1]}?", "actions": [{"label": n} for n in names]}))
        q = r.question()[1]
        self.assertEqual((q["text"], [o["name"] for o in q["parts"][0]["options"]]), (f"Keep {names[0]} or {names[1]}?", names))

    def test_window_with_unexpected_options(self):
        """The numbers of the options must stay the same as in the call: the screen answers by number."""
        q = rd.window_question([5, {"question": "Colour?", "options": [5, {"label": 7}, {"label": "Blue"}]}])
        self.assertEqual([o["name"] for o in q["parts"][0]["options"]], ["-", "-", "Blue"])
        self.assertIsNone(rd.window_question([{"question": 5}]))


class ListTest(ReaderBase):
    def test_progress_of_a_plan(self):
        r = self.read(h.request(), h.plan(items=h.items(("Do one", "in_progress"), ("Do two", "pending"), ("Do three", "pending"))))
        states = lambda: [s["state"] for s in r.steps()]  # noqa: E731
        self.assertEqual(states(), ["now", "left", "left"])
        for given, expected in (({"advance": True}, ["done", "now", "left"]), ({"done": [2], "start": 3}, ["done", "done", "now"]), ({"done": [3, 99]}, ["done"] * 3)):
            self.add(r, h.plan(**given))
            self.assertEqual(states(), expected)

    def test_box_completes_the_list(self):
        r = self.read(h.request(), h.plan(items=h.items(("One", "in_progress"), ("Two", "pending"))), h.wrap_up("Done."))
        self.assertEqual({s["state"] for s in r.steps()}, {"done"})

    def test_todo_write(self):
        todos = lambda *p: h.tool("TodoWrite", {"todos": [{"content": a, "status": s, "activeForm": f} for a, s, f in p]})  # noqa: E731
        r = self.read(h.request(), todos(("Draw the cover", "in_progress", "Drawing the cover"), ("Write the text", "pending", "Writing the text")))
        self.assertEqual(self.list(r), [("Draw the cover", "now"), ("Write the text", "left")])
        self.assertEqual((r.current()["text"], r.current()["source"]), ("Drawing the cover", "step"))
        self.add(r, todos(("Draw the cover", "completed", "Drawing the cover"), ("Write the text", "in_progress", "")))
        self.assertEqual(self.list(r), [("Draw the cover", "done"), ("Write the text", "now")])
        self.assertEqual(r.current()["text"], "Write the text")
        self.add(r, todos())
        self.assertEqual(r.steps(), [])

    def test_tasks_built_over_several_rows(self):
        r = self.read(h.request(), *create(1, "Draw the cover", activeForm="Drawing the cover"), *create(2, "Write the text"), update(1, "in_progress"))
        self.assertEqual(self.list(r), [("Draw the cover", "now"), ("Write the text", "left")])
        self.assertEqual(r.current()["text"], "Drawing the cover")
        self.add(r, update(1, "completed"), update(2, "in_progress", activeForm="Writing it"), *create(3, "Send it"))
        self.assertEqual(self.list(r), [("Draw the cover", "done"), ("Write the text", "now"), ("Send it", "left")])
        self.assertEqual(r.current()["text"], "Writing it")
        self.add(r, update(3, subject="Send **both**"), update(2, "deleted"), update(99, "completed"))
        self.assertEqual(self.list(r), [("Draw the cover", "done"), ("Send both", "left")])

    def test_tasks_created_at_once_get_their_own_numbers(self):
        call = lambda no, s: h.tool("TaskCreate", {"subject": s}, key=f"c{no}")  # noqa: E731
        rows = [h.request(), call(1, "One"), call(2, "Two"), call(3, "Three")]
        r = self.read(*rows, created(2), created(1), created(3), update(2, "in_progress"))
        self.assertEqual(self.list(r), [("One", "left"), ("Two", "now"), ("Three", "left")])
        together = h.row("user", {"role": "user", "content": [b for no in (2, 1, 3) for b in created(no)["message"]["content"]]}, toolUseResult={"task": {"id": "2"}})
        r = self.read(*rows, together, update(1, "in_progress"))  # all results in one row
        self.assertEqual(self.list(r), [("One", "now"), ("Two", "left"), ("Three", "left")])

    def test_number_from_the_row_field(self):
        r = self.read(h.request(), h.tool("TaskCreate", {"subject": "Fix #12"}, key="c"), h.result("c", content="Created.", toolUseResult={"task": {"id": 7, "subject": "Fix #12"}}),
                      update("#7", "completed"))
        self.assertEqual(self.list(r), [("Fix #12", "done")])

    def test_task_that_could_not_be_created(self):
        failed = h.result("c2")
        failed["message"]["content"][0].update(is_error=True, content="Error #5")
        r = self.read(h.request(), *create(1, "One"), h.tool("TaskCreate", {"subject": "Two"}, key="c2"), failed)
        self.assertEqual(self.list(r), [("One", "left")])

    def test_finished_list_then_a_new_one(self):
        r = self.read(h.request(), *create(1, "One"), *create(2, "Two"), update(1, "completed"), update(2, "completed"), *create(3, "Three"), *create(4, "Four"))
        self.assertEqual(self.list(r), [("Three", "left"), ("Four", "left")])

    def test_new_request_keeps_only_unfinished_tasks(self):
        r = self.read(h.request(), *create(1, "One"), *create(2, "Two"), update(1, "completed"), update(2, "in_progress"), h.text("Stopped."), h.request("Next"))
        self.assertEqual(self.list(r), [("One", "done"), ("Two", "left")])
        self.assertEqual(r.current()["source"], "general")
        self.add(r, *create(3, "Three"), update(2, "completed"))
        self.assertEqual(self.list(r), [("Two", "done"), ("Three", "left")])

    def test_tasks_replace_a_list_of_another_kind(self):
        r = self.read(h.request(), h.plan(items=h.items(("Old", "pending"))), *create(1, "One"), *create(2, "Two"))
        self.assertEqual(self.list(r), [("One", "left"), ("Two", "left")])

    def test_tasks_are_found_when_reading_from_the_end(self):
        h.write(self.path, [{"type": "custom-title", "customTitle": "Old name"}, h.request("First"), *filler(80), {"type": "custom-title", "customTitle": "Name"},
                            *create(1, "One"), *filler(10), *create(2, "Two"), *filler(10), *create(3, "Three"), update(1, "completed"), *filler(10),
                            h.request("Second"), update(2, "in_progress"), h.text("Fine.")])
        r = ChatReader(self.path)
        r.update()
        self.assertEqual(self.list(r), [("One", "done"), ("Two", "now"), ("Three", "left")])
        self.assertEqual((r.title, r.first_request), ("Name", "First"))
        self.assertLess(r._lines, 80)  # really from the end

    def test_unexpected_values(self):
        r = self.read(h.request(), h.tool("TodoWrite", {"todos": "x"}), h.tool("TaskCreate", {"subject": 5}), h.tool("TaskUpdate", {"taskId": None}),
                      h.plan(items=[{"content": "One", "status": []}, 5]), h.plan(done="x", start=True), h.text("Fine."))
        self.assertEqual(self.list(r), [("One", "left")])
        self.assertTrue(r.turn.done)

    def test_order_of_the_current_action(self):
        r = self.read(h.request(), h.tool("Edit"))
        now = lambda: (r.current()["text"], r.current()["source"])  # noqa: E731
        self.assertEqual(now(), ("Editing files", "general"))
        self.add(r, h.tool("Grep"))
        self.assertEqual(now(), ("Looking around", "general"))
        self.add(r, h.tool("mcp__other__thing"))
        self.assertEqual(now(), ("Working", "general"))
        self.add(r, h.tool("Bash", {"description": "Run the tests"}), h.tool("Grep"))
        self.assertEqual(now(), ("Run the tests", "command"))
        self.add(r, h.plan(items=h.items(("Try the helpers", "in_progress"))))
        self.assertEqual(now(), ("Try the helpers", "step"))

    def test_step_of_an_older_turn_is_not_current(self):
        r = self.read(h.request(), h.plan(items=h.items(("Old work", "in_progress"))), h.text("Stopped."), h.request("Other"), h.tool("Read"))
        self.assertEqual(r.current()["source"], "general")
        self.assertEqual(self.list(r), [("Old work", "left")])

    def test_message_sent_while_it_works_keeps_the_plan(self):
        r = self.read(h.request(t=T), h.plan(T + 1, items=h.items(("The real work", "in_progress"))), h.tool("Bash", {}, T + 2),
                      h.row("attachment", t=T + 3, attachment={"type": "queued_command", "prompt": "And this", "origin": {"kind": "human"}}), h.result(t=T + 4))
        self.assertEqual((r.current()["text"], r.work_start), ("The real work", T))


class SentFilesTest(ReaderBase):
    @staticmethod
    def send(*names, t=T, **more):
        return h.tool("SendUserFile", {"files": list(names), **more}, t)

    def test_files_of_the_last_turn_that_sent_some(self):
        r = self.read(h.request(), self.send("C:\\a\\one.mp4", {"path": "/b/two.png"}, caption="Note"), h.text("Ready."))
        self.assertEqual((r.files, r.files_note), (["C:\\a\\one.mp4", "/b/two.png"], "Note"))
        self.assertEqual(r.file_paths["C:\\a\\one.mp4"], ("C:\\a\\one.mp4", h.CWD))
        self.add(r, h.request("Other work"), h.text("Fine."))
        self.assertEqual(r.files, ["C:\\a\\one.mp4", "/b/two.png"])  # they stay until something new is sent
        self.add(r, self.send("three.pdf"))
        self.assertEqual((r.files, r.files_note), (["three.pdf"], None))

    def test_older_files_are_found_when_reading_from_the_end(self):
        h.write(self.path, [h.request(t=T - 100), self.send("before.png", t=T - 99), h.request(t=T - 90), self.send("one.mp4", t=T - 80, caption="Note"),
                            *filler(t=T - 65), self.send("two.png", t=T - 70), h.text("Ready.", T - 60), *filler(t=T - 65),
                            h.plan(T - 50, items=h.items(("One", "pending"))), {"type": "custom-title", "customTitle": "Name"}, h.request(t=T - 10), h.text("Fine.")])
        r = ChatReader(self.path)
        r.update(T - 1000)
        self.assertEqual((r.files, r.files_note, r.files_time), (["one.mp4", "two.png"], "Note", T - 70))
        r = ChatReader(self.path)
        r.update(T - 75)  # nothing older than this
        self.assertEqual(r.files, ["two.png"])

    def test_files_of_a_turn_cut_by_the_read_part_are_completed(self):
        r = self.read(h.request(), self.send("one.mp4"), *filler(), {"type": "custom-title", "customTitle": "Name"}, h.plan(items=h.items(("One", "pending"))),
                      self.send("two.png"), h.text("Ready."), h.request(), h.text("Fine."))
        self.assertEqual(r.files, ["one.mp4", "two.png"])


if __name__ == "__main__":
    unittest.main()
