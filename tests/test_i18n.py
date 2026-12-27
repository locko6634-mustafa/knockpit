import re
import unittest

import helpers  # noqa: F401  (path setup)
from knockpit import i18n, reader


class I18nTest(unittest.TestCase):
    def setUp(self):
        i18n.set_lang("en")
        self.addCleanup(i18n.set_lang, "en")

    def test_same_keys_and_same_blanks(self):
        en, tr = i18n.table("en"), i18n.table("tr")
        self.assertEqual({k for k in en if not k.endswith("_one")}, {k for k in tr if not k.endswith("_one")})
        for table in (en, tr):
            for key, value in table.items():
                self.assertTrue(isinstance(value, str) and value.strip(), key)
                if key.endswith("_one"):
                    self.assertIn(key[:-len("_one")], table)
        blanks = lambda s: set(re.findall(r"\{(\w+)\}", s))  # noqa: E731
        for key in set(en) & set(tr):
            self.assertEqual(blanks(en[key]), blanks(tr[key]), key)

    def test_languages(self):
        self.assertEqual(i18n.t("helper"), "Helper")
        i18n.set_lang("tr")
        self.assertEqual((i18n.lang(), i18n.t("helper")), ("tr", "Yardımcı"))
        i18n.set_lang("xx")
        self.assertEqual(i18n.lang(), "en")

    def test_one_and_many(self):
        self.assertEqual(i18n.t("reading.records", n=1), "One chat could not be read or has an unknown format.")
        self.assertEqual(i18n.t("reading.records", n=2), "2 chats could not be read or have an unknown format.")
        i18n.set_lang("tr")
        self.assertEqual(i18n.t("reading.records", n=1), "1 sohbet okunamadı ya da biçimi tanınmadı.")

    def test_a_value_with_braces_is_left_alone(self):
        s = i18n.t("relay.answer", name="{text} {id}", project="Map", id="c1", question="Use {text}?", text="Yes")
        self.assertIn('"{text} {id}"', s)
        self.assertIn("Use {text}?", s)
        self.assertIn("My answer: Yes", s)

    def test_unknown_key(self):
        with self.assertRaises(KeyError):
            i18n.t("no.such.key")

    def test_every_button_of_the_box_has_a_text(self):
        for name in reader.BOX_ACTIONS:
            self.assertTrue(i18n.t(f"action.{name}"))


if __name__ == "__main__":
    unittest.main()
