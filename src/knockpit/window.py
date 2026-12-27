"""Opens the screen as an app window in a Chromium browser, otherwise as a tab in the default browser."""
import os
import shutil
import subprocess
import sys
import webbrowser

_WINDOWS = (("brave.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            ("chrome.exe", r"Google\Chrome\Application\chrome.exe"),
            ("msedge.exe", r"Microsoft\Edge\Application\msedge.exe"))
_MAC = ("Google Chrome", "Brave Browser", "Microsoft Edge", "Chromium")
_LINUX = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge")


def _windows_browser():
    import winreg
    for exe, relative in _WINDOWS:
        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, key) as k:
                    path, _ = winreg.QueryValueEx(k, "")
                if path and os.path.isfile(path):
                    return path
            except OSError:
                continue
        for base in map(os.environ.get, ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")):
            if base and os.path.isfile(path := os.path.join(base, relative)):
                return path
    return None


def command(url):
    """Command that opens an app window, or None."""
    args = [f"--app={url}", "--window-size=1366,808"]
    if sys.platform == "win32":
        exe = _windows_browser()
        return [exe, *args] if exe else None
    if sys.platform == "darwin":
        for app in _MAC:
            if any(os.path.isdir(os.path.join(root, f"{app}.app")) for root in ("/Applications", os.path.expanduser("~/Applications"))):
                return ["open", "-na", app, "--args", *args]
        return None
    exe = next(filter(None, map(shutil.which, _LINUX)), None)
    return [exe, *args] if exe else None


def _has_screen():
    """Without one `webbrowser` may start a text browser, which would hold the terminal and wait for a server that does not serve yet."""
    return sys.platform in ("win32", "darwin") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def open_window(url):
    """True if something was started."""
    if not _has_screen():
        return False
    if cmd := command(url):
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True, creationflags=flags, start_new_session=os.name != "nt")
            return True
        except OSError:
            pass
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False
