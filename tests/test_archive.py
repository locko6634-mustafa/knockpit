import json
import os
import shutil
import sqlite3
import stat
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime
from unittest import mock

import helpers as h
from knockpit import archive as ar
from knockpit.archive import Archive, fold

T = datetime(2027, 1, 15, 12).timestamp()  # local noon, away from the day boundary
DAY = 86400


class ArchiveTest(h.StoreTest):
    def setUp(self):
        super().setUp()
        self.data = self.tmp / "data"
        self.a = Archive(self.data, self.root / "projects", now=lambda: T)

    def add(self, chat_id, *rows, **extra):
        path = self.chat(chat_id, rows, **extra)
        self.assertTrue(self.a.scan())
        return path

    def test_question_windows_are_found(self):
        window = h.tool("AskUserQuestion", {"questions": [{"question": "Which sign-in?", "options": [{"label": "OAuth"}, {"label": "Password"}, 5]}, {"question": 5}, None]})
        self.add("s1", h.request("Build it"), window, h.wrap_up("Built.", "Publish the page?", [{"label": "Ship now"}, {"action": "merge"}]),
                 h.tool("AskUserQuestion", {"questions": "x"}), h.tool("AskUserQuestion", {}))
        for query in ("oauth", "which sign-in", "ship now"):
            self.assertEqual([r["id"] for r in self.a.search(query)], ["s1"], query)
        self.assertEqual(self.texts(), ["Build it", "Which sign-in?\n(OAuth, Password)", "Publish the page?\n(Ship now)"])

    def test_envelopes_are_dropped(self):
        self.add("s1", h.request('<pasted_content id="1" note="a<b">the text</pasted_content>'), h.request("<command-name></command-name>"))
        self.assertEqual(self.texts(), ["the text"])

    def test_title_made_by_claude(self):
        self.add("s1", h.request("Do the thing"), {"type": "ai-title", "aiTitle": "Harbour map"})
        self.assertEqual((self.a.chat("s1")["name"], len(self.a.search("harbour"))), ("Harbour map", 1))
        self.add("s1", {"type": "custom-title", "customTitle": "My own"}, {"type": "ai-title", "aiTitle": "Harbour plan"})
        self.assertEqual((self.a.chat("s1")["name"], len(self.a.search("my own")), self.a.search("harbour")), ("My own", 1, []))

    def texts(self, chat_id="s1"):
        return [m["text"] for m in self.a.chat(chat_id)["messages"]]

    def find(self, query, **extra):
        return [s["id"] for s in self.a.search(query, **extra)]

    def lines_read(self):
        """Number of lines parsed during a scan."""
        with mock.patch.object(ar, "_handle_line", wraps=ar._handle_line) as m:
            self.assertTrue(self.a.scan())
        return m.call_count

    # ---- incremental reading ----
    def test_only_what_was_added_is_read(self):
        self.add("s1", h.request("One", T), h.text("Two", T + 1))
        self.assertEqual(self.lines_read(), 0)
        self.chat("s1", [h.request("Three", T + 2)])
        self.assertEqual(self.lines_read(), 1)
        self.assertEqual(self.texts(), ["One", "Two", "Three"])

    def test_goes_on_after_a_restart(self):
        self.add("s1", h.request("One", T))
        self.a = Archive(self.data, self.root / "projects", now=lambda: T)
        self.assertEqual(self.a.status(), {"ready": True, "read": 1, "total": 1})
        self.assertEqual(self.lines_read(), 0)
        self.assertEqual(self.find("one"), ["s1"])

    def test_half_line_is_left_for_later(self):
        path = self.add("s1", h.request("One", T))
        raw = json.dumps(h.text("Left halfway ğ", T + 1), ensure_ascii=False).encode()
        with open(path, "ab") as f:
            f.write(raw[:-5])
        self.assertTrue(self.a.scan())
        self.assertEqual(self.texts(), ["One"])
        with open(path, "ab") as f:
            f.write(raw[-5:] + b"\n")
        self.assertTrue(self.a.scan())
        self.assertEqual(self.texts(), ["One", "Left halfway ğ"])

    def test_shrunk_or_rewritten_file_is_read_from_the_start(self):
        self.add("s1", h.request("Old request " * 20, T), h.row("custom-title", customTitle="Old name"))
        self.add("s1", h.request("Short", T), mode="w")
        self.assertEqual(self.texts(), ["Short"])
        self.assertEqual(self.a.chat("s1")["name"], "Short")
        self.add("s1", h.request("Another, longer record " * 30, T + 5), mode="w")  # it grew, but its start is not the same
        self.assertEqual(len(self.texts()), 1)
        self.assertEqual(self.find("short"), [])

    def test_deleted_source_leaves_the_index(self):
        path = self.add("s1", h.request("First", T), h.tool("SendUserFile", {"files": ["a.txt"]}, T))
        other = self.add("s2", h.request("Second", T), cwd="C:\\Users\\sample\\Desktop\\other")
        path.unlink()
        self.assertTrue(self.a.scan())
        self.assertIsNone(self.a.chat("s1"))
        self.assertEqual(self.a.status(), {"ready": True, "read": 1, "total": 1})
        shutil.rmtree(other.parent)
        self.assertTrue(self.a.scan())
        with closing(sqlite3.connect(self.a.path)) as con:
            for table in ("chat", "message", "file"):
                self.assertEqual(con.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_index_is_kept_when_the_root_cannot_be_read(self):
        self.add("s1", h.request("First", T))
        (self.root / "projects").rename(self.root / "temporary")
        self.assertFalse(self.a.scan())
        self.assertEqual(self.find("first"), ["s1"])

    def test_goes_on_after_the_time_budget_ran_out(self):
        for i in range(3):
            self.chat(f"s{i}", [h.request(f"Message {n}", T + n) for n in range(40)])
        with mock.patch.object(ar, "BATCH", 2000):
            self.assertFalse(self.a.scan(budget=0))
            s = self.a.status()
            self.assertFalse(s["ready"])
            self.assertEqual((s["read"], s["total"]), (0, 3))
            rounds = 1
            while not self.a.scan(budget=0):
                rounds += 1
                self.assertLess(rounds, 200)
        self.assertGreater(rounds, 5)
        self.assertEqual(self.a.status(), {"ready": True, "read": 3, "total": 3})
        self.assertEqual([c["messages"] for c in self.a.days()[0]["chats"]], [40, 40, 40])

    def test_unreadable_record_does_not_stop_the_others(self):
        self.chat("s1", [h.request("First", T)])
        bad = self.chat("s2", [h.request("Second", T)])
        real = open
        with mock.patch.object(ar, "open", lambda path, *a, **k: real(path, *a, **k) if path != str(bad) else self._fail(), create=True):
            self.assertFalse(self.a.scan())
        self.assertEqual(self.a.status(), {"ready": True, "read": 1, "total": 2})
        self.assertTrue(self.a.scan())
        self.assertEqual(self.find("second"), ["s2"])

    @staticmethod
    def _fail():
        raise PermissionError("locked")

    def test_long_line_is_skipped_and_message_with_image_is_read(self):
        content = [{"type": "image", "source": {"data": "A" * (3 << 20)}}, {"type": "text", "text": "The button in the picture"}]
        with_image = h.row("user", {"role": "user", "content": content}, T, origin={"kind": "human"})
        self.add("s1", with_image, h.text("Next", T + 1))
        self.assertEqual(self.texts(), ["The button in the picture", "Next"])
        with mock.patch.object(ar, "LINE_MAX", 1 << 16):
            self.add("s2", h.request("Before", T), with_image, h.text("After", T + 1))
        self.assertEqual(self.texts("s2"), ["Before", "After"])

    def test_broken_lines_are_skipped(self):
        self.add("s1", '{"type":"user", broken', '["user"]', '{"type":"user","message":"x","timestamp":5}',
                 '{"type":"attachment","attachment":{"type":"queued_command","origin":{"kind":"human"}}}',
                 json.dumps(h.request("Half emoji \ud83d end", T)), h.text("Done", T + 1))
        self.assertEqual(self.texts(), ["Half emoji  end", "Done"])

    # ---- index file ----
    def test_damaged_index_is_rebuilt(self):
        self.add("s1", h.request("First", T))
        self.a.path.write_bytes(b"this is not a database" * 500)
        self.assertEqual(self.find("first"), [])
        self.assertFalse(self.a.status()["ready"])
        self.assertTrue(self.a.scan())
        self.assertEqual(self.find("first"), ["s1"])

    def test_damage_inside_causes_a_rebuild(self):
        self.add("s1", *[h.request(f"First {i} " + "x" * 500, T + i) for i in range(200)])
        size = self.a.path.stat().st_size
        with open(self.a.path, "r+b") as f:  # the header is intact, the pages are damaged
            f.seek(4096 * 2)
            f.write(b"\xff" * (size - 4096 * 2))
        self.assertEqual(self.find("first"), [])
        self.assertTrue(self.a.scan())
        self.assertEqual(self.a.search("first")[0]["count"], 200)

    def test_deleted_or_old_version_index_is_rebuilt(self):
        self.assertEqual(self.a.status(), {"ready": False, "read": 0, "total": 0})
        self.assertEqual((self.a.search("first"), self.a.days(), self.a.chat("s1"), self.a.limits()), ([], [], None, []))
        self.assertFalse(self.a.path.exists())
        self.add("s1", h.request("First", T))
        self.a.path.unlink()
        self.assertTrue(self.a.scan())
        self.assertEqual(self.find("first"), ["s1"])
        with closing(sqlite3.connect(self.a.path)) as con:
            con.execute("PRAGMA user_version=99")
        self.assertEqual(self.find("first"), [])
        self.assertTrue(self.a.scan())
        self.assertEqual(self.find("first"), ["s1"])

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_index_is_readable_only_by_the_user(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        real, seen = sqlite3.connect, []

        def connect(path, *a, **k):
            seen.append(stat.S_IMODE(os.stat(self.a.path).st_mode))
            return real(path, *a, **k)
        with mock.patch.object(ar.sqlite3, "connect", connect):
            self.add("s1", h.request("First", T))
        self.assertEqual(seen[0], 0o600)  # already so before SQLite opened it
        with closing(sqlite3.connect(self.a.path, isolation_level=None)) as con:  # -wal and -shm exist while a connection is open
            con.execute("UPDATE info SET total=total")
            modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in self.data.iterdir()}
        self.assertEqual(modes, {"archive.db": 0o600, "archive.db-wal": 0o600, "archive.db-shm": 0o600})

    def test_reader_does_not_wait_for_a_writing_scan(self):
        self.add("s1", h.request("First", T))
        with closing(sqlite3.connect(self.a.path, isolation_level=None)) as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM message")
            start = time.monotonic()
            self.assertEqual(self.find("first"), ["s1"])
            self.assertLess(time.monotonic() - start, 1)
            con.execute("ROLLBACK")

    def test_separate_threads(self):
        for i in range(20):
            self.chat(f"s{i}", [h.request(f"Message {n}", T + n) for n in range(20)])
        errors = []

        def run(job):
            try:
                job()
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=run, args=(self.a.scan,)) for _ in range(2)]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            run(lambda: (self.a.search("message"), self.a.days(), self.a.status()))
        self.assertEqual(errors, [])
        self.assertEqual({c["messages"] for c in self.a.days()[0]["chats"]}, {20})

    def test_two_processes_do_not_write_a_line_twice(self):
        self.add("s1", h.request("One", T))
        self.chat("s1", [h.request("Two", T + 1)])
        other, real = Archive(self.data, self.root / "projects"), Archive._write

        def step_in(*a):
            with mock.patch.object(Archive, "_write", real):
                self.assertTrue(other.scan())
            return real(*a)
        with mock.patch.object(Archive, "_write", step_in):
            self.assertFalse(self.a.scan())
        self.assertTrue(self.a.scan())
        self.assertEqual(self.texts(), ["One", "Two"])

    def test_nothing_is_written_to_the_record_folder(self):
        self.chat("s1", [h.request("First", T)])

        def picture():
            return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.root.rglob("*")}
        before = picture()
        self.a.scan()
        self.a.search("first")
        self.assertEqual(picture(), before)

    # ---- what goes into the index ----
    def test_only_requests_and_plain_text_go_in(self):
        thinking = h.assistant([{"type": "thinking", "thinking": "hidden thought"}, {"type": "text", "text": "Answer"}], T + 2)
        self.add(
            "s1", h.request("From the person <system-reminder>hidden reminder</system-reminder>", T),
            h.request("From another chat", T + 1, origin={"kind": "peer", "from": "x"}, isMeta=True), thinking,
            h.result("t1", T, "hidden output"), h.tool("Bash", {"command": "hidden command"}, T),
            h.text("hidden side chain", T, isSidechain=True), h.request("hidden side request", T, isSidechain=True),
            h.report(T), h.notice(T), h.hook_note(T), h.request("hidden summary", T, isCompactSummary=True),
            h.row("user", {"role": "user", "content": "<local-command-stdout>hidden</local-command-stdout>"}, T),
            h.row("user", {"role": "user", "content": "<command-name>/model</command-name>"}, T),
            h.request("<bash-input>hidden</bash-input>", T),
            h.assistant([{"type": "text", "text": "hidden synthetic"}], T) | {"message": {"model": "<synthetic>", "content": [{"type": "text", "text": "hidden"}]}},
            {"type": "api-request-blob", "x": {"type": "user", "message": {"content": "hidden"}}},
            h.row("attachment", t=T + 3, attachment={"type": "queued_command", "prompt": "Queued", "origin": {"kind": "human"}}),
            h.request("<command-message>release-notes</command-message>\n<command-name>/release-notes</command-name>\n<command-args>be quick</command-args>", T + 4))
        self.assertEqual(self.texts(), ["From the person", "From another chat", "Answer", "Queued", "/release-notes be quick"])
        self.assertEqual([m["who"] for m in self.a.chat("s1")["messages"]], ["you", "you", "claude", "you", "you"])
        self.assertEqual(self.find("hidden"), [])

    def test_trial_and_record_without_request_are_not_shown(self):
        temporary = "C:\\Users\\sample\\AppData\\Local\\Temp\\trial"
        unsourced = h.request("Trial request", T)
        del unsourced["origin"]
        self.add("s1", unsourced, cwd=temporary)
        self.add("s2", h.text("Trial answer", T))
        self.assertEqual((self.find("trial"), self.a.days()), ([], []))
        self.add("s1", h.request("A person wrote", T + 1), cwd=temporary)  # a request with a known origin makes it a real chat
        self.assertEqual(self.find("trial"), ["s1"])

    def test_name_and_folder(self):
        tree = os.path.join(h.CWD, ".claude", "worktrees", "branch-1")
        self.add("s1", h.request("**First** request", T), h.request("Next", T + 1), cwd=tree)
        c = self.a.chat("s1")
        self.assertEqual((c["name"], c["folder"], c["first"], c["last"]), ("First request", h.CWD, T, T + 1))
        self.add("s1", h.row("custom-title", customTitle="Old"), h.row("custom-title", customTitle="New name"), cwd=tree)
        self.assertEqual(self.a.chat("s1")["name"], "New name")

    def test_chat_without_a_name(self):
        self.add("s1", h.scheduled(T), h.text("Report is ready", T))
        self.assertIsNone(self.a.chat("s1")["name"])
        self.add("s1", h.request("Thanks", T + 1))  # still the chat of the scheduled run
        self.assertIsNone(self.a.chat("s1")["name"])
        self.assertIsNone(self.a.search("report")[0]["name"])
        self.assertIsNone(self.a.days()[0]["chats"][0]["name"])
        self.add("s1", h.row("custom-title", customTitle="Morning report"))
        self.assertEqual(self.a.chat("s1")["name"], "Morning report")
        self.add("s2", h.request("```\ncode only\n```", T))
        self.assertIsNone(self.a.chat("s2")["name"])
        self.add("s2", h.request("With words", T + 1))
        self.assertEqual(self.a.chat("s2")["name"], "With words")

    def test_sent_files(self):
        self.add("s1", h.request("Send", T),
                 h.tool("SendUserFile", {"files": ["out\\a.mp4", {"path": "C:\\x\\b.pdf"}, 5], "caption": " Ready "}, T + 1),
                 h.tool("SendUserFile", {"files": "broken"}, T + 2), h.tool("SendUserFile", {"files": ["c.txt"]}, T + 3))
        self.assertEqual(self.a.chat("s1")["files"], [
            {"time": T + 1, "path": "out\\a.mp4", "cwd": h.CWD, "note": "Ready"},
            {"time": T + 1, "path": "C:\\x\\b.pdf", "cwd": h.CWD, "note": "Ready"},
            {"time": T + 3, "path": "c.txt", "cwd": h.CWD, "note": None}])

    def test_limits(self):
        def error(text, t, code="rate_limit"):
            return h.text(text, t, isApiErrorMessage=True, error=code)
        self.add("s1", h.request("Start", T), error("You've hit your session limit · resets 3:40am (Europe/Istanbul)", T - DAY),
                 error("Usage limit reached", T - 60), error("API Error: 500 resets", T, "server_error"), error("limit · resets 1pm", T - 8 * DAY))
        self.assertEqual(self.a.limits(), [
            {"time": T - 60, "resets": None, "id": "s1"},
            {"time": T - DAY, "resets": "resets 3:40am (Europe/Istanbul)", "id": "s1"}])
        self.assertEqual(len(self.a.limits(days=30)), 3)
        self.assertEqual(self.find("limit"), [])

    # ---- search ----
    def test_letters_are_folded(self):
        self.add("s1", h.request("IŞIKLI Çağrı Düğmesi İÇİN öneri", T))
        for query in ("ışıklı", "isikli", "IŞIKLI", "İSİKLİ", "cagri dugmesi", "ÇAĞRI", "icin", "ONERI"):
            self.assertEqual(self.find(query), ["s1"], query)
        self.assertEqual(self.find("i\u0307c\u0327in"), ["s1"])  # written with combining marks
        self.assertEqual(self.find("ışıksız"), [])

    def test_folding_keeps_the_length(self):
        m = "".join(map(chr, range(0x20, 0x2000)))
        m = ar._composed(m)
        self.assertEqual(len(fold(m)), len(m))

    def test_all_words_in_the_same_message(self):
        self.add("s1", h.request("blue door", T), h.text("red window", T + 1))
        self.assertEqual(self.find("door blue"), ["s1"])
        self.assertEqual(self.find("blue window"), [])

    def test_special_characters_and_short_query(self):
        self.add("s1", h.request("discount was %50, a_b and 'quote' \\back", T))
        self.add("s2", h.request("discount was 1500, axb", T))
        for query in ("%50", "a_b", "'quote'", "\\back"):
            self.assertEqual(self.find(query), ["s1"], query)
        for query in ("", " ", "a", " a ", None):
            self.assertEqual(self.find(query), [], query)
        self.assertEqual(self.find("%%"), [])
        self.assertEqual(len(self.find("was")), 2)
        self.assertEqual(self.find("was " * 20000), self.find("was"))

    def test_order_and_count(self):
        self.add("named", h.request("something else", T - DAY), h.row("custom-title", customTitle="Cover picture"))
        self.add("old", h.request("cover one", T - 50), h.text("cover two", T - 40), h.text("unrelated", T))
        self.add("new", h.request("cover three", T - 10))
        results = self.a.search("COVER")
        self.assertEqual([(s["id"], s["who"], s["count"], s["time"]) for s in results], [
            ("named", "name", 0, T - DAY), ("new", "you", 1, T - 10), ("old", "claude", 2, T - 40)])
        self.assertEqual((results[0]["name"], results[0]["snippet"], results[0]["folder"]), ("Cover picture", "Cover picture", h.CWD))
        self.assertEqual(self.find("cover", limit=1), ["named"])

    def test_message_with_the_words_side_by_side_comes_first(self):
        self.add("s1", h.request("login screen is broken", T), h.text("close the screen, login later", T + 5))
        s = self.a.search("login screen")[0]
        self.assertEqual((s["snippet"], s["count"]), ("login screen is broken", 2))

    def test_snippet(self):
        long = "filler words " * 100 + "**wanted** `THING` here " + "other words " * 100
        self.add("s1", h.request(long, T))
        snippet = self.a.search("wanted thing")[0]["snippet"]
        self.assertIn("wanted THING here", snippet)
        self.assertTrue(snippet.startswith("…") and snippet.endswith("…"))
        self.assertLessEqual(len(snippet), 201)
        self.add("s2", h.request("It is here: C:\\project\\mystery\\file.txt", T))
        self.assertEqual(self.a.search("mystery")[0]["snippet"], "It is here: file.txt")  # a match in a path is found, the path is not shown
        self.add("s3", h.request("Look:\n```\nC:\\project\\x.py specialcode = 1\n```", T))
        snippet = self.a.search("specialcode")[0]["snippet"]
        self.assertIn("specialcode", snippet)
        self.assertNotIn("project", snippet)

    def test_text_of_a_deleted_chat_does_not_stay_in_the_file(self):
        path = self.add("s1", h.request("texttobedeleted", T))
        self.assertTrue(self.a.search("texttobedeleted"))
        path.unlink()
        self.a.scan()
        with closing(sqlite3.connect(self.a.path)) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertNotIn(b"texttobedeleted", self.a.path.read_bytes())

    # ---- history ----
    def test_days(self):
        self.add("s1", h.request("a", T - DAY), h.text("b", T - DAY + 60), h.request("c", T))
        self.add("s2", h.request("d", T + 60))
        self.add("s3", h.request("e", T - 5 * DAY))
        d = self.a.days()
        self.assertEqual([x["day"] for x in d], ["2027-01-15", "2027-01-14", "2027-01-10"])
        self.assertEqual([c["id"] for c in d[0]["chats"]], ["s2", "s1"])
        self.assertEqual(d[1]["chats"], [
            {"id": "s1", "name": "a", "folder": h.CWD, "first": T - DAY, "last": T - DAY + 60, "messages": 2}])
        self.assertEqual([x["day"] for x in self.a.days(limit=1)], ["2027-01-15"])
        self.assertEqual([x["day"] for x in self.a.days(before="2027-01-15", limit=1)], ["2027-01-14"])
        self.assertEqual(self.a.days(before="2027-01-10"), [])

    def test_day_follows_local_time(self):
        midnight = datetime(2027, 1, 15, 0, 5).timestamp()
        self.add("s1", h.request("before", midnight - 600), h.request("after", midnight))
        self.assertEqual([x["day"] for x in self.a.days()], ["2027-01-15", "2027-01-14"])

    def test_last_40_messages_of_a_chat(self):
        self.add("s1", *[h.request(f"m{i}", T + i) for i in range(50)], h.text("z" * 5000, T + 60))
        c = self.a.chat("s1")
        self.assertEqual((len(c["messages"]), c["messages"][0]["text"], c["first"]), (40, "m11", T))
        self.assertLessEqual(len(c["messages"][-1]["text"]), 1500)
        self.assertIsNone(self.a.chat("none"))


if __name__ == "__main__":
    unittest.main()
