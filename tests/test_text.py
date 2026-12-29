import time
import unittest

import helpers  # noqa: F401  (path setup)
from knockpit import i18n, text as tx


class LangTest(unittest.TestCase):
    def setUp(self):
        i18n.set_lang("en")
        self.addCleanup(i18n.set_lang, "en")


class FormatTest(LangTest):
    def test_formatting_paths_links(self):
        for given, expected in (
            ("**Bold** and `code` with *slanted*", "Bold and code with slanted"),
            ("## Title\ntext", "Title text"),
            ("open [the page](https://a.com/x)", "open the page"),
            ("Address https://www.example.com/a/b?c=1.", "Address example.com."),
            ("See https://me@example.com/a", "See example.com"),
            ("C:\\Users\\m\\Desktop\\a\\report.pdf is ready", "report.pdf is ready"),
            ("/home/m/a/report.pdf is ready", "report.pdf is ready"),
            ("src/store.py changed.", "store.py changed."),
            ("~/.claude/settings.json.", "settings.json."),
            ("before\n```\ncode\n```\nafter", "before after"),
            ("before\n```\nnever closed", "before"),
            ("- one\n- two", "one · two"),
            ("- [x] one\n- [ ] two", "one · two"),
            ("| a | b |\n|---|---|\n| 1 | 2 |", "a, b · 1, 2"),
            ("a <b>bold</b> word<br>next", "a bold word next"),
            ("> quoted", "quoted"),
        ):
            with self.subTest(given):
                self.assertEqual(tx.plain(given), expected)

    def test_things_that_are_not_paths_stay(self):
        for m in ("yes and/or no", "open 24/7", "on 27/12/2026", "an A/B test", "a < b and c > d", "2*3*4", "__init__.py", "at 14:30",
                  "the snake_case_name stays"):
            with self.subTest(m):
                self.assertEqual(tx.plain(m), m)

    def test_not_a_text(self):
        for m in (None, 5, [], {}):
            self.assertEqual(tx.plain(m), "")
        self.assertEqual(tx.basename(None), "")

    def test_pathless_keeps_formatting(self):
        self.assertEqual(tx.pathless("**See** /home/m/a/b.py"), "**See** b.py")

    def test_words_are_not_replaced(self):
        for m in ("The agent opened a session with Opus", "Tokens and subagents", "Alt ajanları izle, oturumu yenile"):
            self.assertEqual(tx.clean(m), m)

    def test_commit_codes_in_english(self):
        for given, expected in (
            ("Saved (916f5d4), commit 3c87169 pushed.", "Saved, pushed."),
            ("Pushed as 916f5d4.", "Pushed."),
            ("Committed as `916f5d4` and pushed to main.", "Committed and pushed to main."),
            ("Fixed in commit 916f5d4, the tests pass.", "Fixed, the tests pass."),
            ("Fixed in 916f5d4 and 3c87169.", "Fixed."),
            ("Commits 916f5d4 and 3c87169 are on main.", "Commits are on main."),
            ("916f5d4 and the tests are ready", "the tests are ready"),
            ("code 916f5d4 and the tests are ready", "code and the tests are ready"),
            ("Git: 916f5d4, main", "Git: main"),
            ("Saved (commit 916f5d4, main).", "Saved (main)."),
            ("Commit: 916f5d4", ""),
            ("Fixed by 916f5d4.", "Fixed."),
            ("Rebased on 916f5d4.", "Rebased."),
            ("Pushed the range 916f5d4..3c87169 to main", "Pushed the range to main"),
            ("Full code 916f5d4aa0c14b1d9a3c2f6e5b7a8d9e0f1a2b3c is on main", "Full code is on main"),
        ):
            with self.subTest(given):
                self.assertEqual(tx.clean(given), expected)

    def test_commit_codes_in_turkish(self):
        for given, expected in (
            ("Kaydedildi (916f5d4), commit 3c87169 gönderildi.", "Kaydedildi, gönderildi."),
            ("Not işlendi, `3c87169`; uzak depo güncel", "Not işlendi; uzak depo güncel"),
            ("plan `916f5d4` ile main'e gönderildi", "plan main'e gönderildi"),
            ("Kod 916f5d4 ve 3c87169 ile gönderildi.", "Kod gönderildi."),
            ("916f5d4 ve testler hazır", "testler hazır"),
            ("kod 916f5d4 ve testler hazır", "kod ve testler hazır"),
            ("kod, 916f5d4 ve testler hazır", "kod ve testler hazır"),
            ("Hata 916f5d4'te düzeldi", "Hata düzeldi"),
            ("Bir, iki; üç ve dört ile beş.", "Bir, iki; üç ve dört ile beş."),
        ):
            with self.subTest(given):
                self.assertEqual(tx.clean(given), expected)

    def test_numbers_and_words_are_not_commit_codes(self):
        for m in ("1234567 rows, in the cabbage facade", "Read one, two; three and four.", "Based on the plan by hand"):
            self.assertEqual(tx.clean(m), m)

    def test_shorten(self):
        self.assertEqual(tx.shorten("short", 10), "short")
        self.assertEqual(tx.shorten(None, 10), "")
        k = tx.shorten("words " * 50, 140)
        self.assertLessEqual(len(k), 140)
        self.assertTrue(k.endswith("words…"))
        self.assertEqual(len(tx.shorten("x" * 500, 140)), 140)

    def test_long_question_keeps_the_question(self):
        m = tx.question_text("A sentence that explains. " * 40 + "Which one should I pick?")
        self.assertLessEqual(len(m), tx.QUESTION_MAX)
        self.assertTrue(m.startswith("…") and m.endswith("Which one should I pick?"))
        m = tx.question_text("Which one? " + "A sentence that explains. " * 40)
        self.assertLessEqual(len(m), tx.QUESTION_MAX)
        self.assertTrue(m.startswith("Which one?"))

    def test_job_name(self):
        for given, expected in (("/release-notes v2", "Release notes v2"), ("/kit:audit live", "Audit live"), ("/standup", "Standup"),
                                ("Cover work", "Cover work"), ("/home/me/a/plan.md please", "plan.md please")):
            with self.subTest(given):
                self.assertEqual(tx.job_name(given), expected)

    def test_capital_follows_the_language(self):
        self.assertEqual(tx.capital("invoices"), "Invoices")
        i18n.set_lang("tr")
        self.assertEqual((tx.capital("ilk"), tx.capital("")), ("İlk", ""))


class FindQuestionTest(LangTest):
    def test_place_of_the_question(self):
        self.assertEqual(tx.find_question("Done.\n\nShall I go on?"), "Shall I go on?")
        self.assertIsNone(tx.find_question("Did it work? It did.\n\nDone."))
        self.assertEqual(tx.find_question("Is it fine?\n\nDone."), "Is it fine?")
        self.assertIsNone(tx.find_question("Is it fine?\n\nDone.\n\nThe end."))
        self.assertIsNone(tx.find_question("Done.\n\n```\nwhy?\n```"))
        self.assertIsNone(tx.find_question("Done, see https://a.com/x?y=1"))
        for nothing in (None, "", "  \n\n "):
            self.assertIsNone(tx.find_question(nothing))

    def test_english_without_a_question_mark(self):
        for m in ("Let me know which one you prefer.", "Waiting for your approval.", "Please confirm the plan.", "I'm waiting on you.",
                  "I need your decision on the colour.", "I'll need you to confirm the price.", "The release is your call.", "It's up to you.",
                  "Tell me whether to publish it.", "Let me know if I should push the changes.", "Let me know if you want me to close the issues.",
                  "Say \"go\" and I will publish it.", "This is blocked on your input."):
            with self.subTest(m):
                self.assertEqual(tx.find_question(m), m)
                self.assertEqual(tx.find_question(f"The cover is ready.\n\n{m}\n\nThe rest is fine."), m)

    def test_real_questions_that_look_like_closings(self):
        for m in ("What should we do about the failing migration?", "What should I do with the old folder?"):
            with self.subTest(m):
                self.assertEqual(tx.find_question(m), m)

    def test_polite_closings(self):
        for m in ("Let me know if you have any questions.", "Anything else?", "Is there anything else you need?", "What's next?",
                  "Let me know if you need anything else.", "Feel free to ask if you have questions!", "How can I help?",
                  "What should we work on next?", "What can I do for you?", "Let me know if you want any changes.", "Let me know if you'd like changes.",
                  "Let me know how it goes.", "Let me know if something looks off.", "Başka bir isteğin var mı?"):
            with self.subTest(m):
                self.assertIsNone(tx.find_question(m))
                self.assertIsNone(tx.find_question(f"The cover is ready.\n\n{m}"))

    def test_a_closing_next_to_a_question(self):
        self.assertEqual(tx.find_question("Shall I publish it? Let me know if you have any questions."),
                         "Shall I publish it? Let me know if you have any questions.")
        self.assertEqual(tx.split_question("Shall I publish it? Anything else?"), ("Shall I publish it?", "Anything else?"))

    def test_turkish_waiting(self):
        m = "Bu adım senden bekleniyor."
        self.assertEqual(tx.find_question(f"{m}\n\nGerisi tamam."), m)

    def test_a_reported_decision_is_no_question(self):
        for m in ("Etiket senin kararınla kapalı.", "Senin kararına göre kapak kırmızı.", "Bu bölüm senin kararın gereği çıkarıldı.",
                  "Senin kararınla silindi. Bitti."):
            with self.subTest(m):
                self.assertIsNone(tx.find_question(m))
                self.assertIsNone(tx.find_question(m + "\n\nGerisi tamam."))
        for m in ("Yayın senin kararın.", "Yayın senin kararını bekliyor.", "Gerisi senin kararına bağlı.", "Senin kararına kaldı.",
                  "Yayın günü senin kararınla belli olacak.", "Senin kararına göre ilerlerim.", "Senin kararınla kapalı, açayım mı?",
                  "Etiket senin kararınla kapalı. Yayın senden bekleniyor."):
            with self.subTest(m):
                self.assertEqual(tx.find_question(m), m)

    def test_split_question(self):
        self.assertEqual(tx.split_question("Version 1.2 is ready. Publish it? Or wait? There is a note."),
                         ("Publish it? Or wait?", "Version 1.2 is ready. There is a note."))
        self.assertEqual(tx.split_question("The cover is ready. Let me know which one you prefer. The rest is fine."),
                         ("Let me know which one you prefer.", "The cover is ready. The rest is fine."))
        self.assertEqual(tx.split_question("Nothing here."), ("Nothing here.", ""))

    def test_mark(self):
        self.assertEqual(tx.mark("a"), "ca978112ca1b")


class TimeTest(unittest.TestCase):
    def test_no_message_stops_the_program(self):
        """These took from seconds to minutes before every pattern was limited."""
        for piece in ("[", "+", "<b ", "[a](", " __a", "~~a", "let me know if ", "ask if ", "ask-if-", "ask-when_", "tell me should ", "if any ", "senin karar ", "?", "? ", "` ", "/", "a/", "C:\\", "*a ", "deadbee1 ", ", ", "| ", "\n \n", "."):
            text = piece * (50_000 // len(piece))
            began = time.process_time()
            for work in (tx.plain, tx.clean.__wrapped__, tx.pathless.__wrapped__, tx.find_question, tx.split_question.__wrapped__, tx.question_text):
                work(text)
            self.assertLess(time.process_time() - began, 5, repr(piece))

    def test_polite_ending_of_any_length(self):
        far = "and so on " * 60
        for text, polite in ((f"Let me know {far} if you {far} have any questions?", True), ("Ask me. If there are any questions, what then?", False), ("Shall I ask if they want it?", False),
                             ("Should any questions go to the team, or shall I tell me?", False)):
            self.assertEqual(tx.find_question(text), None if polite else text)

    def test_a_question_at_the_end_of_a_very_long_message(self):
        self.assertEqual(tx.find_question("word " * 20_000 + "\n\nShall I go on?"), "Shall I go on?")


if __name__ == "__main__":
    unittest.main()
