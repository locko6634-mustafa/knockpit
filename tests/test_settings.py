import json
import os
import unittest
from unittest import mock

import helpers as h
from knockpit import i18n
from knockpit.settings import DEFAULTS, ON_SCREEN, RECHECK, Settings


class SettingsTest(h.TempTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_lang, "en")
        self.folder = self.tmp / "data"
        self.folder.mkdir()
        self.file = self.folder / "config.json"
        self.clock = 100.0

    def save(self, data):
        self.file.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.saves = getattr(self, "saves", 0) + 1
        os.utime(self.file, (h.NOW + self.saves, h.NOW + self.saves))  # two quick saves of the same size must not look the same

    def open(self):
        return Settings(self.folder, clock=lambda: self.clock)

    def test_defaults_without_a_file(self):
        s = self.open()
        self.assertEqual({k: s[k] for k in DEFAULTS}, DEFAULTS)
        self.assertEqual(set(s.on_screen()), set(ON_SCREEN))
        self.assertFalse(self.file.exists())
        self.assertEqual(Settings(None)["lang"], "en")

    def test_reads_values_and_sets_the_language(self):
        self.save({"lang": "tr", "notify": False, "projects": {"photo-map": "Atlas"}, "upcomingFields": {"title": "what"}})
        s = self.open()
        self.assertEqual((s["lang"], s["notify"], s["projects"]), ("tr", False, {"photo-map": "Atlas"}))
        self.assertEqual(s["upcomingFields"], {"time": "time", "title": "what"})
        self.assertEqual(i18n.lang(), "tr")

    def test_file_saved_with_a_byte_order_mark(self):
        self.file.write_bytes(b"\xef\xbb\xbf" + b'{"lang":"tr"}')
        self.assertEqual(self.open()["lang"], "tr")

    def test_invalid_values_are_ignored(self):
        self.save({"lang": "xx", "notify": 1, "notifyMaybe": "yes", "openIn": ["terminal"], "projects": 3, "upcomingFields": [], "upcomingFile": 5,
                   "claudePath": False})
        s = self.open()
        self.assertEqual({k: s[k] for k in DEFAULTS}, DEFAULTS)

    def test_one_invalid_name_does_not_drop_the_others(self):
        self.save({"projects": {"photo-map": "Atlas", "empty": " ", "number": 3}})
        self.assertEqual(self.open()["projects"], {"photo-map": "Atlas"})

    def test_half_an_emoji_in_a_name(self):
        self.save('{"projects": {"photo-map": "Atlas \\ud83d"}}')
        json.dumps(self.open()["projects"], ensure_ascii=False).encode("utf-8")

    def test_reload_waits_and_reports_changes(self):
        s = self.open()
        self.save({"notify": False})
        self.assertFalse(s.reload())  # too soon
        self.clock += RECHECK
        self.assertTrue(s.reload())
        self.assertFalse(s["notify"])
        self.clock += RECHECK
        self.assertFalse(s.reload())
        self.file.unlink()
        self.clock += RECHECK
        self.assertTrue(s.reload())
        self.assertTrue(s["notify"])

    def test_broken_file_keeps_the_last_values(self):
        self.save({"lang": "tr", "projects": {"photo-map": "Atlas"}})
        s = self.open()
        for broken in ("{half", "[]", "[" * 200_000):
            self.save(broken)
            self.clock += RECHECK
            with self.assertLogs("knockpit", "WARNING"):
                self.assertFalse(s.reload())
            self.assertEqual((s["lang"], s["projects"], i18n.lang()), ("tr", {"photo-map": "Atlas"}, "tr"))
        self.save({"lang": "en"})
        self.clock += RECHECK
        self.assertTrue(s.reload())

    def test_a_file_that_stays_broken_is_logged_once(self):
        s = self.open()
        self.save("{half")
        with self.assertLogs("knockpit", "WARNING") as logged:
            for _ in range(5):
                self.clock += RECHECK
                s.reload()
        self.assertEqual(len(logged.output), 1)

    def test_change_keeps_everything_else(self):
        self.save({"mine": {"a": [1]}, "lang": "en", "projects": {"photo-map": "Atlas", "number": 3}})
        s = self.open()
        self.assertEqual(s.change({"lang": "tr", "notifyMaybe": True})["lang"], "tr")
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")),
                         {"mine": {"a": [1]}, "lang": "tr", "projects": {"photo-map": "Atlas", "number": 3}, "notifyMaybe": True})
        self.assertEqual((i18n.lang(), s["notifyMaybe"]), ("tr", True))
        self.assertEqual(os.listdir(self.folder), ["config.json"])  # no temporary file left

    def test_change_sees_an_edit_made_by_hand_just_before(self):
        s = self.open()
        self.save({"claudePath": "x", "notify": False})
        s.change({"lang": "tr"})
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"claudePath": "x", "notify": False, "lang": "tr"})

    def test_change_does_not_overwrite_a_broken_file(self):
        self.save('{"projects": {"photo-map": "Atlas"},}')
        with self.assertLogs("knockpit", "WARNING"):
            s = self.open()
            with self.assertRaises(OSError):
                s.change({"lang": "tr"})
        self.assertEqual(self.file.read_text(encoding="utf-8"), '{"projects": {"photo-map": "Atlas"},}')
        self.assertEqual((s["lang"], i18n.lang()), ("en", "en"))

    def test_change_works_again_once_the_file_can_be_read(self):
        self.save({"notify": False})
        s = self.open()
        with mock.patch("knockpit.settings.os.stat", side_effect=PermissionError), self.assertLogs("knockpit", "WARNING"), self.assertRaises(OSError):
            s.change({"lang": "tr"})
        s.change({"lang": "tr"})
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"notify": False, "lang": "tr"})

    def test_change_refuses_other_settings_and_values(self):
        s = self.open()
        for bad in ({}, {"claudePath": "/bin/sh"}, {"lang": "xx"}, {"notify": 0}, {"lang": "tr", "unknown": 1}, {"openIn": None}):
            with self.subTest(bad), self.assertRaises(ValueError):
                s.change(bad)
        self.assertFalse(self.file.exists())

    def test_change_that_cannot_be_saved_changes_nothing(self):
        s = self.open()
        with mock.patch("knockpit.settings.write_private", side_effect=PermissionError), self.assertRaises(OSError):
            s.change({"lang": "tr"})
        self.assertEqual((s["lang"], i18n.lang()), ("en", "en"))

    @unittest.skipIf(os.name == "nt", "file modes are for macOS and Linux")
    def test_only_the_user_can_read_it(self):
        self.open().change({"lang": "tr"})
        self.assertEqual((self.file.stat().st_mode & 0o777, self.folder.stat().st_mode & 0o777), (0o600, 0o700))


if __name__ == "__main__":
    unittest.main()
