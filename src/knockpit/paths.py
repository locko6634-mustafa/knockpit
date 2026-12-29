"""Where things are kept."""
import os
from pathlib import Path


def data_folder():
    """Settings, search index and keys of Knockpit. Not in AppData: programs started by the Claude desktop app see a private copy of it."""
    own = os.environ.get("KNOCKPIT_HOME")
    return Path(own).absolute() if own else Path.home() / ".knockpit"


def claude_folder():
    own = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(own).absolute() if own else Path.home() / ".claude"


def private_folder(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(path, 0o700)
    return path


def write_private(path, text):
    """Atomic write; on macOS and Linux only the user can read the file. On Windows the home folder already limits it."""
    path = Path(path)
    temp = path.with_name(f"{path.name}.{os.getpid()}.new")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
