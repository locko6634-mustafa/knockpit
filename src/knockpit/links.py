"""Opens Claude with the documented links. A link only fills the message box; sending is always up to the person.

Desktop app: https://support.claude.com/en/articles/14729294-open-claude-desktop-with-a-link
Terminal:    https://code.claude.com/docs/en/deep-links
There is no documented link that opens an existing chat, so an answer for one goes through a new chat or `claude --resume`.
"""
import os
import re
import subprocess
import sys
from urllib.parse import quote

from .i18n import t as tr

TEXT_MAX = 2000
USAGE_PAGE = "https://claude.ai/settings/usage"
_CHAT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,79}")


def clean_text(text):
    """What the person typed; ValueError if there is nothing to send."""
    m = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", "", text).strip() if isinstance(text, str) else ""
    if not m:
        raise ValueError(tr("error.empty"))
    if len(m) > TEXT_MAX:
        raise ValueError(tr("error.long", n=TEXT_MAX))
    return m


def new_chat(text, folder, where):
    if not folder or not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError(tr("error.folder"))
    folder = os.path.normpath(folder)
    if where == "terminal":
        return f"claude-cli://open?q={quote(text, safe='')}&cwd={quote(folder, safe='')}"
    return f"claude://code/new?q={quote(text, safe='')}&folder={quote(folder, safe='')}"


def open_url(url):
    """Hands the address to the system; only addresses made by this module."""
    if not (url.startswith(("claude://code/new?", "claude-cli://open?")) or url == USAGE_PAGE):
        raise ValueError("address")
    try:
        if sys.platform == "win32":
            os.startfile(url)
            return
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        raise OSError(tr("error.open")) from None


def reveal(path):
    """Shows the file in the file manager."""
    if sys.platform == "win32":
        # the full path: Windows would look for the program in the current folder first. The checked path cannot contain a quote
        command = f'"{os.path.join(os.environ.get("SystemRoot") or "C:/Windows", "explorer.exe")}" /select,"{path}"'
    else:
        command = ["open", "-R", path] if sys.platform == "darwin" else ["xdg-open", os.path.dirname(path)]
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise OSError(tr("error.open")) from None


def resume_command(chat_id):
    return f"claude --resume {chat_id}" if _CHAT_ID.fullmatch(chat_id) else None


def relay(job, kind, text=None):
    """Message for a new chat that passes the person's words on to an existing one."""
    asked = "\n".join("> " + line for line in ((job["question"] or {}).get("text") or "").splitlines())  # a quote, not the person's words
    return tr(f"relay.{kind}", name=job["name"], project=job["projectName"], id=job["id"],
              question=asked, text=text or "")
