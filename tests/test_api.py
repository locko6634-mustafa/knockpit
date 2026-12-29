"""What the endpoints do, asked the way the page asks."""
import json
import shutil
import threading
import unittest
from pathlib import Path
from unittest import mock

import helpers as h
from knockpit import files, held, hook
from server_helpers import COLOURS, ServerTest, until

DAY = 86400


class ApiTest(ServerTest):
    def make_chats(self):
        self.project = self.tmp / "sample-project"
        (self.project / "out").mkdir(parents=True)
        (self.project / "out" / "note.txt").write_text("0123456789", encoding="utf-8")
        (self.project / "out" / "page.html").write_text("<script>alert(1)</script>", encoding="utf-8")
        (self.project / "secret.txt").write_text("secret", encoding="utf-8")
        cwd = str(self.project)
        self.chat("choice", [h.request("Pick a colour"), h.wrap_up("There are two colours", "Blue or red?", [{"label": "Blue"}, {"label": "Red"}])], cwd)
        self.chat("guess", [h.request("Look at this"), h.text("I looked at it. Shall I go on?")], cwd)
        self.chat("busy", [h.request("Long job"), h.tool("Bash", {"command": "x"})], cwd)
        self.open_chat("busy", "busy")
        self.chat("permit", [h.request("Clean up"), h.tool("Bash", {"command": "x", "description": "Remove old files"})], cwd)
        self.open_chat("permit", "waiting", waitingFor="permission prompt")
        self.chat("window", [h.request("Paint it"), h.tool("AskUserQuestion", {"questions": COLOURS})], cwd)
        self.open_chat("window", "waiting")
        self.chat("finished", [h.request("Make files"), h.tool("SendUserFile", {"files": [
            "out/note.txt", str(self.project / "out" / "page.html"), "out/gone.mp4", "../escape.txt"]}), h.result(), h.text("Ready.")], cwd)
        old = h.NOW - 5 * DAY
        self.chat("old", [h.request("Old job", old), h.text("Finished.", old)], "/x/quiet-project")
        self.chat("moved", [h.request("Move"), h.text("Finished.")], "/missing/moved-project")

    def setUp(self):
        super().setUp()
        self.archive.scan()

    def mark(self, chat_id):
        return self.job(chat_id)["question"]["mark"]

    def answer(self, chat_id, *picks):
        return self.post("/api/answer", {"job": chat_id, "mark": self.mark(chat_id), "picks": list(picks)})

    # ---- bodies ----
    def test_bad_bodies(self):
        for body in (b"", b"{", b"[]", b"null", b"[" * 100_000, b"\xff\xfe", b'{"job":"finished"}', b'{"job":"finished","text":5}', b'{"job":"finished","text":"x","more":1}'):
            self.assertEqual(self.raw("POST", "/api/message", body, self.page_headers())[0], 400, body[:30])
        self.assertEqual(self.post("/api/none", {})[0], 404)
        self.assertEqual(self.post("/api/hook", {"on": 1})[0], 400)
        self.assertEqual(self.opened, [])

    # ---- answers ----
    def test_answer_goes_through_a_new_chat(self):
        code, v = self.answer("choice", {"options": [1], "text": "but darker"})
        self.assertEqual((code, v["way"], v["opened"]), (200, "chat", True))
        for part in ("Blue or red?", "My answer: Red, but darker", "id choice"):
            self.assertIn(part, v["text"])
        self.assertEqual(len(self.opened), 1)
        self.assertTrue(self.opened[0].startswith("claude://code/new?q="))

    def test_answer_in_the_terminal(self):
        self.assertEqual(self.post("/api/settings", {"openIn": "terminal"})[0], 200)
        self.assertEqual(self.answer("choice", {"options": [0]}), (200, {"way": "terminal", "text": "Blue", "command": "claude --resume choice"}))
        self.assertEqual(self.post("/api/stop", {"job": "busy"}), (200, {"way": "terminal", "text": None, "command": "claude --resume busy"}))
        self.assertEqual(self.opened, [])

    def test_wrong_answers(self):
        for picks, wanted in (([], 400), ([{}, {}], 400), ([5], 400), ([{"options": [9]}], 400), ([{"options": [True]}], 400), ([{"options": "x"}], 400),
                              ([{"options": [0], "more": 1}], 400), ([{"options": []}], 409), ([{"text": "a" * 2001}], 409), ([{"text": 5}], 409)):
            self.assertEqual(self.answer("choice", *picks)[0], wanted, picks)
        self.assertEqual(self.post("/api/answer", {"job": "choice", "mark": "old", "picks": [{"options": [0]}]})[0], 409)
        self.assertEqual(self.post("/api/answer", {"job": "none", "mark": "x", "picks": []})[0], 404)
        self.assertEqual(self.post("/api/answer", {"job": "finished", "mark": "x", "picks": []})[0], 409)
        self.assertEqual(self.opened, [])

    def test_windows_are_answered_in_the_chat(self):
        for chat_id in ("permit", "window"):
            code, v = self.answer(chat_id, {"options": []})
            self.assertEqual((code, "in the chat itself" in v["error"]), (409, True), chat_id)

    def test_held_window_is_answered_directly(self):
        replies = []

        def hook_request():
            r = self.held.wait("key1", "window", held.check_questions(COLOURS))
            replies.append(r)
            self.held.delivered("key1")
        t = threading.Thread(target=hook_request, daemon=True)
        t.start()
        until(self.held.open)
        self.app.safe_scan()
        self.assertEqual(self.job("window")["question"]["held"], "key1")
        self.assertEqual(self.answer("window", {"options": [5]})[0], 409)
        self.assertEqual(self.answer("window", {"options": [1]}), (200, {"way": "direct"}))
        t.join(5)
        self.assertEqual(replies, [{"state": "answer", "answers": {"Which colour?": "Red"}}])
        self.assertIsNone(self.job("window")["question"]["held"])
        self.assertEqual(self.opened, [])

    def test_message_and_missing_folder(self):
        code, v = self.post("/api/message", {"job": "finished", "text": "Make the title bigger"})
        self.assertEqual((code, v["opened"], "Make the title bigger" in v["text"]), (200, True, True))
        code, v = self.post("/api/message", {"job": "moved", "text": "Go on"})
        self.assertEqual((code, v["way"], v["opened"], "Go on" in v["text"]), (200, "chat", False, True))
        self.assertEqual(self.post("/api/message", {"job": "finished", "text": " "})[0], 409)
        self.assertEqual(self.post("/api/message", {"job": "none", "text": "x"})[0], 404)
        self.assertEqual(len(self.opened), 1)

    def test_link_that_cannot_be_opened(self):
        with mock.patch.object(self.api, "_open_url", side_effect=OSError("The system could not open the link.")):
            self.assertEqual(self.post("/api/message", {"job": "finished", "text": "x"}), (500, {"error": "The system could not open the link."}))
        with mock.patch.object(self.api, "_open_url", side_effect=PermissionError(13, "x")):
            self.assertEqual(self.post("/api/usage-page", {}), (500, {"error": "It could not be saved."}))

    def test_stop_only_what_works(self):
        self.assertEqual(self.post("/api/stop", {"job": "finished"})[0], 409)
        code, v = self.post("/api/stop", {"job": "busy"})
        self.assertEqual((code, v["way"], "to stop" in v["text"]), (200, "chat", True))

    def test_start(self):
        pid = self.job("choice")["project"]
        self.assertEqual(self.post("/api/start", {"project": pid, "text": "New job"}), (200, {"opened": True, "text": "New job"}))
        self.assertIn("sample-project", self.opened[0])
        self.assertEqual(self.post("/api/start", {"project": "p-none", "text": "x"})[0], 409)
        self.assertEqual(self.post("/api/start", {"project": pid, "text": " "})[0], 409)
        shutil.rmtree(self.project)
        self.assertEqual(self.post("/api/start", {"project": pid, "text": "x"})[0], 409)
        self.assertEqual(len(self.opened), 1)

    def test_usage_page(self):
        self.assertEqual(self.post("/api/usage-page", {}), (200, {"opened": True}))
        self.assertEqual(self.opened, ["https://claude.ai/settings/usage"])

    # ---- "this is not a question" ----
    def test_dismiss(self):
        self.assertEqual(self.post("/api/dismiss", {"job": "choice", "mark": self.mark("choice")})[0], 409)  # certain
        self.assertFalse(self.job("guess")["question"]["certain"])
        (self.data / "dismissed.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.post("/api/dismiss", {"job": "guess", "mark": self.mark("guess")}), (200, {"ok": True}))
        j = self.job("guess")
        self.assertEqual((j["status"], j["question"]), ("done", None))
        self.assertEqual(list(json.loads((self.data / "dismissed.json").read_text("utf-8"))), ["guess"])

    # ---- settings ----
    def test_settings(self):
        code, v = self.post("/api/settings", {"notify": False, "lang": "tr"})
        self.assertEqual((code, v["notify"], v["lang"]), (200, False, "tr"))
        s = self.get("/api/snapshot")[1]
        self.assertEqual((s["settings"]["notify"], s["lang"]), (False, "tr"))
        for bad in ({}, {"other": True}, {"notify": 1}, {"lang": "xx"}, {"claudePath": "x"}):
            self.assertEqual(self.post("/api/settings", bad)[0], 400, bad)

    def test_hook_switch(self):
        path = self.root / "settings.json"
        path.write_text('{"model": "opus"}', encoding="utf-8")
        with mock.patch.object(hook, "_works", return_value=True):
            code, v = self.post("/api/hook", {"on": True})
        self.assertEqual((code, v["hook"]["on"], v["hook"]["error"]), (200, True, None))
        rest = json.dumps({**v, "claude": v["claude"]["found"]})  # only claude.folder says where it is
        self.assertNotIn(json.dumps(str(self.tmp))[1:-1], rest)
        self.assertTrue(hook.installed())
        self.assertEqual(self.post("/api/hook", {"on": False})[1]["hook"]["on"], False)
        self.assertEqual(json.loads(path.read_text("utf-8")), {"model": "opus"})
        with mock.patch.object(hook, "_works", return_value=False):
            code, v = self.post("/api/hook", {"on": True})
        self.assertEqual((code, "not installed permanently" in v["error"]), (409, True))
        path.write_text("{broken", encoding="utf-8")
        code, v = self.get("/api/about")
        self.assertEqual((code, v["hook"]["on"], "could not be read" in v["hook"]["error"]), (200, False, True))
        self.assertEqual(self.post("/api/hook", {"on": False})[0], 409)
        self.assertEqual(path.read_text("utf-8"), "{broken")

    def test_about_with_odd_hooks(self):
        for odd in ({"PermissionRequest": [{"hooks": 5}, 5, None, {"hooks": [5, {"args": 5}, {"args": [5]}]}, {}]}, {}):
            (self.root / "settings.json").write_text(json.dumps({"hooks": odd}), encoding="utf-8")
            code, v = self.get("/api/about")
            self.assertEqual((code, v["hook"]["on"], v["hook"]["error"]), (200, False, None), odd)

    # ---- files ----
    def files(self):
        return {f["name"]: f for f in self.job("finished")["files"]}

    def file(self, name, kind="file", **headers):
        return self.raw("GET", f"/api/{kind}/finished/{self.files()[name]['id']}", headers={"Cookie": self.cookie, **headers})

    def test_sent_file(self):
        f = self.files()
        self.assertEqual([(f[k]["exists"], f[k]["preview"]) for k in ("note.txt", "gone.mp4")], [(True, "text"), (False, "video")])
        self.assertIsNone(f["escape.txt"]["id"])
        code, head, body = self.file("note.txt")
        self.assertEqual((code, body, head["X-Content-Type-Options"], head["Cross-Origin-Resource-Policy"]), (200, b"0123456789", "nosniff", "same-origin"))
        code, head, body = self.file("note.txt", Range="bytes=2-4")
        self.assertEqual((code, body, head["Content-Range"]), (206, b"234", "bytes 2-4/10"))
        code, head, _ = self.file("note.txt", Range="bytes=50-")
        self.assertEqual((code, head["Content-Range"]), (416, "bytes */10"))
        self.assertEqual(json.loads(self.file("note.txt", "preview")[2])["text"], "0123456789")

    def test_page_cannot_run_scripts(self):
        csp = self.file("page.html")[1]["Content-Security-Policy"]
        self.assertIn("sandbox;", csp)
        self.assertNotIn("allow-scripts", csp)

    def test_other_files_are_not_given(self):
        secret = files.file_id(str(self.project / "secret.txt"))
        sent = self.files()["note.txt"]["id"]
        for path in (f"/api/file/finished/{secret}", f"/api/file/choice/{sent}", "/api/file/finished/..%2f..%2fsecret.txt", f"/api/preview/finished/{secret}",
                     f"/api/file/none/{sent}", "/api/file/finished/None", "/api/file/finished/"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_deleted_file(self):
        code, v = self.get(f"/api/file/finished/{self.files()['gone.mp4']['id']}")
        self.assertEqual((code, "gone" in v["error"]), (404, True))

    def test_file_of_a_chat_that_left_the_screen(self):
        file = self.files()["note.txt"]["id"]
        self.clock += 30 * DAY
        self.app.safe_scan()
        self.assertIsNone(self.job("finished"))
        self.assertEqual(self.raw("GET", f"/api/file/finished/{file}", headers={"Cookie": self.cookie})[2], b"0123456789")

    def test_reveal(self):
        self.assertEqual(self.post("/api/reveal", {"job": "finished", "file": self.files()["note.txt"]["id"]}), (200, {"opened": True}))
        self.assertEqual([Path(p).name for p in self.revealed], ["note.txt"])
        self.assertEqual(self.post("/api/reveal", {"job": "finished", "file": self.files()["gone.mp4"]["id"]})[0], 404)
        self.assertEqual(len(self.revealed), 1)

    # ---- search, history, usage ----
    def test_search_history_chat(self):
        self.assertEqual({r["id"] for r in self.get("/api/search?q=colour")[1]["results"]}, {"choice", "window"})
        self.assertEqual(self.get("/api/search?q=")[1]["results"], [])
        history = self.get("/api/history")[1]
        everyone = {"choice", "guess", "busy", "permit", "window", "finished", "old", "moved"}
        self.assertEqual({c["id"] for d in history["days"] for c in d["chats"]}, everyone)
        self.assertEqual({c["id"] for d in self.get(f"/api/history?before={history['days'][0]['day']}")[1]["days"] for c in d["chats"]}, {"old"})
        self.assertEqual(self.get("/api/history?before=%00x")[0], 200)
        self.assertTrue(history["end"])
        with mock.patch("knockpit.api.HISTORY_DAYS", 1):
            first = self.get("/api/history")[1]
            self.assertEqual((len(first["days"]), first["end"]), (1, False))
            self.assertTrue(self.get(f"/api/history?before={first['days'][0]['day']}")[1]["end"])
        code, c = self.get("/api/chat/finished")
        self.assertEqual((code, len(c["files"]), c["command"], c["projectName"]), (200, 4, "claude --resume finished", "Sample project"))
        self.assertEqual(self.get("/api/chat/none")[0], 404)
        snapshot, about = self.get("/api/snapshot")[1], self.get("/api/about")[1]
        places = {j["id"]: j.pop("place") for j in snapshot["jobs"]}  # the one path that is shown: where to find the chat
        self.assertEqual((places["choice"], places["moved"]), (str(self.project), "/missing/moved-project"))
        self.assertTrue(about["claude"].pop("folder").endswith("claude"))
        for v in (c, history, snapshot, about, self.get("/api/search?q=files")[1]):
            self.assertNotIn(self.tmp.name, json.dumps(v, ensure_ascii=False))

    def test_usage(self):
        self.assertEqual(self.get("/api/usage"), (200, {"limits": []}))
        self.chat("limited", [h.request(), h.text("You've hit your limit · resets 3pm", isApiErrorMessage=True, error="rate_limit")], str(self.project))
        self.archive.scan()
        (limit,) = self.get("/api/usage")[1]["limits"]
        self.assertEqual(limit["time"], h.iso(h.NOW))
        self.assertEqual(limit["resets"], "3pm")

    def test_folder_outside_home_shows_only_the_name(self):
        self.assertEqual(self.get("/api/about")[1]["hook"]["file"], "settings.json")


if __name__ == "__main__":
    unittest.main()
