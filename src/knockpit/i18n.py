"""Interface texts. The browser and the server read the same `web/i18n/<lang>.json` files."""
import json
import re
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "web" / "i18n"
LANGS = ("en", "tr")
_lang = "en"


@lru_cache(maxsize=None)
def table(lang):
    return json.loads((FOLDER / f"{lang}.json").read_text(encoding="utf-8"))


def set_lang(lang):
    global _lang
    _lang = lang if lang in LANGS else "en"


def lang():
    return _lang


def t(key, **values):
    """Text for `key`. With `n`, `<key>_one` is used for exactly one when the language has it."""
    texts = table(_lang)
    if values.get("n") == 1 and f"{key}_one" in texts:
        key = f"{key}_one"
    text = texts.get(key) or table("en")[key]
    # in one pass: a chat name or an answer may itself contain "{text}"
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]) if m[1] in values else m[0], text)
