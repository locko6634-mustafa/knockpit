"""auth.py and held.py without a server."""
import os
import stat
import threading
import time
import unittest

import helpers as h
from knockpit import auth as au
from knockpit import held as hd
from server_helpers import COLOURS, until

QUESTIONS = hd.check_questions(COLOURS)
TWO = hd.check_questions([*COLOURS, {"question": "Which rooms?", "multiSelect": True, "options": [{"label": "Hall"}, {"label": "Attic"}, {"label": "Cellar"}]}])


class AuthTest(h.TempTest):
    def setUp(self):
        super().setUp()
        self.clock = h.NOW
        self.a = au.Auth("k" * 43, now=lambda: self.clock)

    def signed(self, path="/hook/x", body=b"{}", once=None, key="k" * 43):
        once = once or au.nonce(lambda: self.clock)
        return path, once, body, au.sign(key, "ask", path, once, body)

    def test_key(self):
        folder = self.tmp / "data"
        self.assertIsNone(au.load_key(folder))
        self.assertFalse(folder.exists())
        key = au.load_key(folder, create=True)
        self.assertGreaterEqual(len(key), 40)
        self.assertEqual((au.load_key(folder), au.load_key(folder, create=True)), (key, key))
        self.assertEqual([p.name for p in folder.iterdir()], ["key"])
        for broken in (b"", b"short", b"\xff" * 50):
            (folder / "key").write_bytes(broken)
            self.assertIsNone(au.load_key(folder))
        self.assertNotEqual(au.load_key(folder, create=True), key)

    @unittest.skipIf(os.name == "nt", "POSIX only")
    def test_key_is_private(self):
        folder = self.tmp / "data"
        folder.mkdir(mode=0o755)
        au.load_key(folder, create=True)
        self.assertEqual([stat.S_IMODE(p.stat().st_mode) for p in (folder, folder / "key")], [0o700, 0o600])

    def test_ticket_works_once_and_not_forever(self):
        t = self.a.ticket()
        self.assertFalse(self.a.redeem(t + "x"))
        self.assertTrue(self.a.redeem(t))
        self.assertFalse(self.a.redeem(t))
        t = self.a.ticket(600)
        self.clock += 600
        self.assertFalse(self.a.redeem(t))
        for odd in ("", "\ud800", "ş"):
            self.assertFalse(self.a.redeem(odd))

    def test_ticket_in_two_threads_works_once(self):
        t, good, gate = self.a.ticket(), [], threading.Barrier(8)

        def go():
            gate.wait()
            good.append(self.a.redeem(t))
        threads = [threading.Thread(target=go) for _ in range(8)]
        [x.start() for x in threads]
        [x.join() for x in threads]
        self.assertEqual(good.count(True), 1)

    def test_cookie(self):
        self.assertTrue(self.a.cookie_ok(self.a.cookie))
        self.assertFalse(au.Auth("j" * 43).cookie_ok(self.a.cookie))
        for odd in ("", "ş", "\ud800", self.a.cookie[:-1], self.a.cookie + " "):
            self.assertFalse(self.a.cookie_ok(odd))

    def test_signed_request_once(self):
        s = self.signed()
        self.assertTrue(self.a.signed_ok(*s))
        self.assertFalse(self.a.signed_ok(*s))

    def test_signature_covers_everything(self):
        path, once, body, signature = self.signed()
        for changed in (("/hook/y", once, body, signature), (path, once + "0", body, signature), (path, once, b"{ }", signature),
                        (path, once, body, signature[:-1]), (path, once, body, ""), (path, once, body, "ş"), (path, once, body, "\xff\ud800"),
                        self.signed(key="j" * 43), ("/hook", "/x" + once, body, signature)):
            self.assertFalse(self.a.signed_ok(*changed), changed)
        self.assertTrue(self.a.signed_ok(path, once, body, signature))  # the wrong ones did not use it up

    def test_old_and_future_requests(self):
        s = self.signed()
        for gap, good in ((-61, False), (61, False), (60, True)):
            self.clock = h.NOW + gap
            self.assertEqual(self.a.signed_ok(*s), good, gap)
        for once in ("", "x", "x.y", ".", "9" * 5000 + ".x", "nan.x"):
            self.assertFalse(self.a.signed_ok(*self.signed(once=once or ".")), once[:9])

    def test_nonce_is_remembered_as_long_as_it_is_valid(self):
        self.clock = h.NOW - 60
        s = self.signed(once=f"{int(h.NOW)}.a")
        self.assertTrue(self.a.signed_ok(*s))
        self.clock = h.NOW + 60
        self.assertTrue(self.a.signed_ok(*self.signed()))  # cleans the list
        self.assertFalse(self.a.signed_ok(*s))

    def test_reply_is_not_a_request(self):
        self.assertNotEqual(self.a.reply_signature("1.a", b"{}"), au.sign("k" * 43, "ask", "1.a", b"{}"))


class HeldTest(unittest.TestCase):
    def setUp(self):
        h.i18n.set_lang("en")
        self.tick = 0.0
        self.held = hd.Held(now=lambda: h.NOW, clock=lambda: time.monotonic() + self.tick)
        self.replies = []

    def ask(self, key="q1", chat="c1", questions=QUESTIONS, deliver=True, **more):
        """One request of the hook, in a thread like in the server."""
        def go():
            r = self.held.wait(key, chat, questions, **more)
            self.replies.append(r)
            if deliver and r["state"] == "answer":
                self.held.delivered(key)
        t = threading.Thread(target=go, daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        until(lambda: key in self.held._items or not t.is_alive())
        return t

    def test_answer(self):
        t = self.ask()
        self.assertEqual(self.held.open(), {"c1": {"id": "q1", "since": h.NOW, "questions": QUESTIONS}})
        self.assertTrue(self.held.answer("q1", [{"options": [1]}]))
        t.join(5)
        self.assertEqual(self.replies, [{"state": "answer", "answers": {"Which colour?": "Red"}}])
        self.assertEqual(self.held.open(), {})
        self.assertFalse(self.held.answer("q1", [{"options": [1]}]))

    def test_wrong_picks_leave_the_question_open(self):
        self.ask()
        self.assertRaises(ValueError, self.held.answer, "q1", [{"options": [7]}])
        self.assertIn("c1", self.held.open())
        self.assertTrue(self.held.answer("q1", [{"options": [0]}]))

    def test_time_is_up_then_asked_again(self):
        self.ask(hold=0.05).join(5)
        self.assertEqual(self.replies, [{"state": "wait"}])
        self.assertIn("c1", self.held.open())  # still on screen between two requests
        self.ask()
        self.assertTrue(self.held.answer("q1", [{"options": [0]}]))

    def test_answer_between_two_requests(self):
        self.ask(hold=0.05).join(5)
        threading.Timer(0.3, self.ask).start()
        self.assertTrue(self.held.answer("q1", [{"options": [0]}]))
        self.assertEqual(self.replies[-1]["state"], "answer")

    def test_undelivered_answer_is_not_given_later(self):
        """The person was told that it failed: it must not arrive afterwards."""
        self.ask(hold=0.05).join(5)
        self.assertFalse(self.held.answer("q1", [{"options": [0]}], patience=0.1))
        self.assertEqual(self.held.open(), {})
        self.ask().join(5)
        self.assertEqual(self.replies[-1], {"state": "release"})

    def test_hook_gone(self):
        self.ask(hold=0.05).join(5)
        self.tick = hd.GONE + 1
        self.assertEqual(self.held.open(), {})
        self.assertEqual(self.held._items, {})

    def test_hung_up(self):
        gone = threading.Event()
        t = self.ask(gone=gone.is_set)
        gone.set()
        t.join(5)
        self.assertEqual((self.replies, self.held.open()), ([{"state": "release"}], {}))

    def test_released(self):
        t = self.ask()
        self.held.release("q1")
        self.held.release("unknown")
        t.join(5)
        self.assertEqual(self.replies, [{"state": "release"}])

    def test_last_question_of_a_chat_and_limit(self):
        for i in range(hd.MAX_QUESTIONS):
            self.ask(f"q{i}", f"c{i % 2}", hold=1)
        self.assertEqual({k: v["id"] for k, v in self.held.open().items()}, {"c0": "q30", "c1": "q31"})
        self.assertEqual(self.held.wait("more", "c", QUESTIONS), {"state": "release"})

    def test_only_one_of_two_answers_wins(self):
        self.ask()
        results = []
        threads = [threading.Thread(target=lambda i=i: results.append(self.held.answer("q1", [{"options": [i]}]))) for i in (0, 1)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), [False, True])


class PicksTest(unittest.TestCase):
    def setUp(self):
        h.i18n.set_lang("en")

    def test_answers(self):
        for picks, wanted in (([{"options": [0]}, {"options": [2, 0]}], ("Blue (Recommended)", "Hall, Cellar")),
                              ([{"options": [], "text": " Green "}, {"options": [1], "text": "Garden"}], ("Green", "Attic, Garden"))):
            self.assertEqual(hd.build_answers(TWO, picks), dict(zip(("Which colour?", "Which rooms?"), wanted)))

    def test_refused(self):
        for p in ({}, {"options": []}, {"options": [2]}, {"options": [-1]}, {"options": [True]}, {"options": ["0"]}, {"options": "0"}, {"options": [0, 1]},
                  {"options": [0, 0]}, {"options": [0], "text": "x"}, {"options": [0], "other": 1}, {"text": "x"}, None, [0], {"options": [], "text": "  "},
                  {"options": [], "text": 5}, {"options": [], "text": "a" * 2001}):
            self.assertRaises(ValueError, hd.build_answers, QUESTIONS, [p])
        for picks in ([], [{"options": [0]}] * 2, None, {}):
            self.assertRaises(ValueError, hd.build_answers, QUESTIONS, picks)

    def test_check_questions(self):
        self.assertEqual(QUESTIONS, [{"question": "Which colour?", "multiSelect": False, "options": [
            {"label": "Blue (Recommended)", "description": "Calm"}, {"label": "Red", "description": "Loud"}]}])
        q = COLOURS[0]
        for bad in (None, {}, [], [q] * 2, [{**q, "question": str(i)} for i in range(11)], [None], [{**q, "question": " "}], [{**q, "question": 5}],
                    [{**q, "options": None}], [{**q, "options": ["Blue"]}], [{**q, "options": [{"label": ""}]}], [{**q, "options": [{"label": "x"}] * 21}]):
            self.assertRaises(ValueError, hd.check_questions, bad)


if __name__ == "__main__":
    unittest.main()
