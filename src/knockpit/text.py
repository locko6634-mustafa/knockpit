"""Text rules: removing formatting, length limits, finding the question in a message."""
import hashlib
import re
from functools import lru_cache

from . import i18n

QUESTION_MAX, OPTION_MAX, LONG_MAX, STEP_MAX = 400, 120, 600, 140
WINDOW_MAX = 1000  # a question window is shown as it was written, so it is hardly ever cut

_CODE_BLOCK = re.compile(r"```.*?(?:```|$)", re.S)
# Every repetition is limited or cannot start inside itself: a message of nothing but "[" must not stop the program for a minute
PLAIN_MAX, SEARCH_MAX = 20_000, 16_000
_LINK = re.compile(r"!?\[([^\[\]\n]{0,500})\]\([^)\n]{0,2000}\)")
_URL = re.compile(r"(?:https?|file)://[^\s<>()\[\]\"'`*]+", re.I)
_WIN_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\s\"'<>|*?`()\[\],;]*)")
_PATH = re.compile(r"(?<![\w./\\~:+@-])(?:~|\.{1,2})?[\\/]?(?:[\w.@+-]+[\\/])+[\w.@+-]*")
_HTML = re.compile(r"</?(?:b|i|u|br|p|div|span|code|pre|details|summary|kbd|sub|sup|a|ul|ol|li|strong|em|h[1-6]|table|tr|td|th)\b[^<>\n]{0,1000}>", re.I)
_HEX = r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b"
# A commit code (or a run of them) with the word "commit", the suffix and the conjunction that belong to it
_SHA = re.compile(r"(?P<before>(?:,|\b(?:ve|and)\b)\s*)?(?:\b(?:as|at|by|from|in|of|on|with)\s+)?(?:\b(?:commit|sha)\b\s*:?\s*)?" + _HEX +
                  r"(?:(?:\s*(?:,|/|·|→|\.{2,3}|\b(?:ve|and|ile|to)\b)\s*|\s+)" + _HEX + r")*(?:['’][a-zçğıöşü]+)?"
                  r"(?P<after>\s*,|\s+(?:ve|and)\b|\s+ile\b)?", re.I)


def _last_part(path):
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1]


def basename(path):
    return _last_part(path) if isinstance(path, str) else ""


def _url_name(m):
    raw = m.group(0)
    tail = raw[len(raw.rstrip(".,;:!?")):]
    if raw.lower().startswith("file:"):
        return _last_part(raw.rstrip(".,;:!?")) + tail
    host = re.split(r"[/?#]", raw.split("://", 1)[1], maxsplit=1)[0].rstrip(".,;:!?").rsplit("@", 1)[-1]
    return (host[4:] if host.lower().startswith("www.") else host) + tail


def _win_path_name(m):
    raw = m.group(0)
    path = raw.rstrip(".:!")
    return (_last_part(path) or path) + raw[len(path):]


def _path_name(m):
    raw = m.group(0)
    path = raw.rstrip(".:!")
    last = _last_part(path)
    # "and/or", "24/7" and "27/12/2026" are not paths
    if re.search(r"\.[A-Za-z][A-Za-z0-9]{0,5}$", last) or re.match(r"(?:~|\.{1,2})?[\\/]", raw):
        return (last or path) + raw[len(path):]
    return raw


@lru_cache(maxsize=1024)  # the snapshot is rebuilt every second
def pathless(text):
    """Only shortens paths to file names."""
    return _PATH.sub(_path_name, _WIN_PATH.sub(_win_path_name, text))


def plain(text):
    """Drops Markdown/HTML formatting and folders of paths; one line. Words stay as they are."""
    if not isinstance(text, str):
        return ""
    if len(text) > PLAIN_MAX:
        text = f"{text[:PLAIN_MAX // 2]}\n{text[-PLAIN_MAX // 2:]}"
    m = _CODE_BLOCK.sub("\n", text)
    m = _LINK.sub(lambda e: e.group(1), m)
    m = _HTML.sub(" ", m)
    m = _URL.sub(_url_name, m)
    m = _WIN_PATH.sub(_win_path_name, m)
    m = _PATH.sub(_path_name, m)
    m = m.replace("`", "")
    m = re.sub(r"\*\*(.+?)\*\*", r"\1", m, flags=re.S)
    m = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", m)
    m = re.sub(r"(?<!\w)__(?=\S)([^\n]{1,300}?)(?<=\S)__(?!\w|\.\w)", r"\1", m)
    m = re.sub(r"~~(.+?)~~", r"\1", m)
    out = ""
    for line in m.splitlines():
        line = line.strip()
        if not line or re.fullmatch(r"[\s|:\-=_*]+", line):
            continue
        line = re.sub(r"^(?:>\s*)+", "", line)
        line = re.sub(r"^#{1,6}\s+", "", line)
        item = re.match(r"^[-*+•]\s+(?:\[[ xX]\]\s+)?", line)
        if item:
            line = line[item.end():]
        if line.startswith("|"):
            line = ", ".join(p.strip() for p in line.strip("|").split("|") if p.strip())
            item = True
        if line:
            out += ("" if not out else " · " if item and out[-1] not in ".:;?!" else " ") + line
    return re.sub(r"\s+", " ", out).strip()


def as_written(text, limit):
    """One line, nothing taken out: what the person chooses between must look like what the chat gets."""
    return shorten(" ".join(text.split()), limit) if isinstance(text, str) else ""


def _tidy(m):
    m = re.sub(r"\(\s*[,;·]*\s*\)|\[\s*\]", "", m)
    m = re.sub(r"\s+([,.;:!?)])", r"\1", m)
    m = re.sub(r"[,;](?:\s*[,;]){0,20}(?=[;.:!?)])|,(?=\s*,)", "", m)
    m = re.sub(r"\(\s*[,;]?\s*", "(", m)
    return re.sub(r"\s+", " ", m).strip(" ,;·")


def _drop_code(e):
    before, after = (e.group("before") or "").strip(), (e.group("after") or "").strip().lower()
    if after == "ile":  # Turkish "with" follows the code it belongs to
        after = ""
    if after and not before and re.search(r"(?:^|[.;:!?(])\s*$", e.string[:e.start()]):
        after = ""  # a conjunction left at the start
    joint = after or ("," if before == "," else "")
    return joint if joint == "," else f" {joint} "


@lru_cache(maxsize=1024)
def clean(text):
    """`plain` without commit codes."""
    return _tidy(_SHA.sub(_drop_code, plain(text)))


def capital(s):
    return ("İ" if s[:1] == "i" and i18n.lang() == "tr" else s[:1].upper()) + s[1:]


def job_name(text):
    """Readable job name; "/release-notes v2" becomes "Release notes v2"."""
    m = clean(text)
    command = re.match(r"/(?=\w)([\w:-]+)", m)
    if not command:
        return m
    return capital(command.group(1).rsplit(":", 1)[-1].replace("-", " ")) + m[command.end():]


def shorten(text, limit):
    """At most `limit` characters; does not cut inside a word."""
    text = text or ""
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    space = head.rfind(" ")
    if space > limit * 0.6:
        head = head[:space]
    return head.rstrip(" ,;:·") + "…"


def question_text(text):
    """If the question is too long its end (the last '?') is kept and the start is cut."""
    m = plain(text)
    if len(m) <= QUESTION_MAX:
        return m
    i = m.rfind("?")
    if i < QUESTION_MAX - 1:
        return shorten(m, QUESTION_MAX)
    part = m[i + 1 - (QUESTION_MAX - 1):i + 1]
    space = part.find(" ")
    if 0 <= space < QUESTION_MAX * 0.4:
        part = part[space + 1:]
    return "…" + part


# ---- finding a question in a message ----
# A sentence that reports a decision already made ("closed by your decision", TR "senin kararınla kapalı") is not waiting for one.
_DECIDED = (r"(?!(?:ınla|ınca|ın ile|ına göre|ın gereği|ın üzerine|ın doğrultusunda)\b"
            r"(?![^.!?\n]{0,300}(?:bekl|[ae]ca[kğ]|[ae]ce[kğ]|[ae]bilir|[aeıiuü]r[ıiuü][mz]\b)))")
_WAITING = re.compile(
    r"senden bekle|senin karar" + _DECIDED + r"|onayını bekl|\"başla\" de"
    r"|\b(?:a?waiting|holding|blocked) (?:for|on) (?:you\b|your (?:answer|reply|response|input|decision|approval|confirmation|go-ahead|ok|call|choice|feedback)\b)"
    r"|\bawaiting your\b"
    r"|\b(?:i|we)(?:'ll| will)? need (?:your (?:answer|input|decision|approval|confirmation|go-ahead|ok|choice)|you to (?:decide|choose|pick|confirm|approve))\b"
    r"|(?:\b(?:is|its)|'s) (?:your call|up to you)\b|\b(?:it'?s|this is|that'?s|the (?:choice|decision) is) yours\b"
    r"|\bplease (?:confirm|choose|pick|decide|approve|let me know|tell me|advise)\b"
    r"|\b(?:let me know|tell me) (?:which|what|whether|how|where|when|who|if)\b"
    r"|\bsay (?:the word|\"?(?:go|yes)\"?)\b", re.I)
# Polite closing lines that ask for nothing: "let me know ... if ... any questions" within one sentence, and fixed phrases.
# The three parts are searched one after the other. As one pattern, a text full of "ask if" stops the program for seconds.
_POLITE_PARTS = [re.compile(p, re.I) for p in (
    r"\b(?:let me know|tell me|feel free|reach out|ask)\b", r"\b(?:if|should|when)\b",
    r"\b(?:any(?:thing|\s+(?:other\s+|further\s+|more\s+)?(?:questions?|issues?|problems?|changes?|"
    r"adjustments?|tweaks?|concerns?|feedback))|something|further (?:help|changes?|questions?)|more (?:help|details?|information)|(?<!the )(?<!these )(?<!those )(?<!this )(?<!your )(?:questions|issues|changes|adjustments|help))\b")]
_POLITE = re.compile(
    r"\b(?:let me know|tell me) how (?:it|that|this) (?:goes|works)\b"
    r"|\b(?:is there )?anything else\b|\bwhat(?:'s| is) next\s*\?|\bhow can i help\b|\bwhat (?:can|should) (?:i|we) (?:help|do|work on)(?: (?:you|with|for|next|now|today|first))*\s*\?"
    r"|\bbaşka bir (?:isteğin|sorun|şey)\b", re.I)


def _polite(sentence):
    for part in re.split(r"[.!?\n]", sentence):
        at = 0
        for pattern in _POLITE_PARTS:
            if not (m := pattern.search(part, at)):  # the first match leaves the most room for the next part
                break
            at = m.end()
        else:
            return True
    return _POLITE.search(sentence) is not None


def _sentences(paragraph):
    return [s for line in (paragraph or "").splitlines() for s in re.split(r"(?<=[.!?…])(?<!\d\.)\s+", plain(line)) if s]


def _asks(paragraph, pattern):
    return any(pattern(s) and not _polite(s) for s in _sentences(paragraph))


def find_question(text):
    """The paragraph that asks the person something, or None. A guess: nothing in the record marks such a question."""
    text = _CODE_BLOCK.sub(" ", text or "")[-SEARCH_MAX:]
    parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if parts and _asks(parts[-1], lambda s: "?" in s):
        return parts[-1]
    waiting = [p for p in parts if _asks(p, _WAITING.search)]
    if waiting:
        return waiting[-1]
    # a paragraph ending with a question, followed by one more paragraph
    if len(parts) > 1 and re.search(r"\?[\s*_)\"”’']*$", parts[-2]) and _asks(parts[-2], lambda s: "?" in s):
        return parts[-2]
    return None


@lru_cache(maxsize=1024)
def split_question(paragraph):
    """(question sentences, the rest). Without a question mark, the sentence that says it is waiting is the question."""
    all_ = _sentences(paragraph)
    chosen = ({i for i, s in enumerate(all_) if "?" in s and not _polite(s)}
              or {i for i, s in enumerate(all_) if _WAITING.search(s) and not _polite(s)}
              or {i for i, s in enumerate(all_) if "?" in s})
    if not chosen:
        return paragraph, ""
    return (" ".join(s for i, s in enumerate(all_) if i in chosen), " ".join(s for i, s in enumerate(all_) if i not in chosen))


def mark(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
