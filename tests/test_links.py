"""links.py and window.py. Nothing is opened: every start of a program is replaced."""
import os
import subprocess
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import helpers as h
from knockpit import links, window


class LinksTest(h.TempTest):
    def test_text_and_folder_are_escaped(self):
        text = 'a&folder=C:/x "ş"\n#'
        for where, start, name in (("desktop", "claude://code/new?q=", "folder"), ("terminal", "claude-cli://open?q=", "cwd")):
            url = links.new_chat(text, str(self.tmp), where)
            self.assertTrue(url.startswith(start + f"a%26folder%3DC%3A%2Fx%20%22%C5%9F%22%0A%23&{name}="), url)
            self.assertEqual(url.count("&"), 1)
            self.assertEqual(parse_qs(urlsplit(url).query), {"q": [text], name: [str(self.tmp)]})

    def test_folder_must_exist(self):
        (self.tmp / "file").write_text("x")
        for folder in (None, "", "relative", ".", str(self.tmp / "missing"), str(self.tmp / "file")):
            with self.assertRaisesRegex(ValueError, "folder"):
                links.new_chat("x", folder, "desktop")

    def test_clean_text(self):
        self.assertEqual(links.clean_text("  a\tb\r\nc\x00\x1b\x7f\ud800 "), "a\tb\nc")
        self.assertEqual(links.clean_text("a" * 2000), "a" * 2000)
        for bad, wanted in (("", "nothing"), (" \n", "nothing"), ("\x00", "nothing"), (None, "nothing"), (5, "nothing"), ("a" * 2001, "2000")):
            with self.assertRaisesRegex(ValueError, wanted):
                links.clean_text(bad)

    def test_other_addresses_are_not_opened(self):
        with mock.patch.object(os, "startfile", create=True) as start, mock.patch.object(links.subprocess, "run") as run:
            for a in ("calc.exe", "https://example.com", "claude://claude.ai/new", "file:///C:/x", links.USAGE_PAGE + "/../x", "", " claude://code/new?q=x"):
                self.assertRaises(ValueError, links.open_url, a)
            start.assert_not_called()
            run.assert_not_called()

    def test_open_url(self):
        url = "claude://code/new?q=x&folder=y"
        for platform, command in (("darwin", "open"), ("linux", "xdg-open")):
            with mock.patch.object(links.sys, "platform", platform), mock.patch.object(links.subprocess, "run") as run:
                links.open_url(url)
                self.assertEqual(run.call_args.args[0], [command, url])
        with mock.patch.object(links.sys, "platform", "win32"), mock.patch.object(os, "startfile", create=True) as start:
            links.open_url(url)
            start.assert_called_once_with(url)

    def test_failure_to_open_is_said_in_words(self):
        for platform, where in (("linux", "run"), ("darwin", "run"), ("win32", "startfile")):
            with mock.patch.object(links.sys, "platform", platform), mock.patch.object(links.subprocess, "run", side_effect=FileNotFoundError(2, "missing")), \
                    mock.patch.object(os, "startfile", create=True, side_effect=OSError(1155, "no application")):
                with self.assertRaises(OSError, msg=where) as e:
                    links.open_url(links.USAGE_PAGE)
                self.assertEqual(e.exception.args, ("The system could not open the link.",), platform)

    def test_reveal(self):
        root = os.environ.get("SystemRoot") or "C:/Windows"  # never just "explorer.exe": Windows would look in the current folder first
        for platform, wanted in (("win32", f'"{os.path.join(root, "explorer.exe")}" /select,"/a b/c.txt"'), ("darwin", ["open", "-R", "/a b/c.txt"]), ("linux", ["xdg-open", "/a b"])):
            with mock.patch.object(links.sys, "platform", platform), mock.patch.object(links.subprocess, "Popen") as p:
                links.reveal("/a b/c.txt")
                self.assertEqual(p.call_args.args[0], wanted)
                p.side_effect = FileNotFoundError(2, "missing")
                with self.assertRaises(OSError) as e:
                    links.reveal("/a b/c.txt")
                self.assertIsInstance(e.exception.args[0], str, platform)

    def test_resume_command(self):
        self.assertEqual(links.resume_command("0a1b-2c"), "claude --resume 0a1b-2c")
        for bad in ("a b", "a;calc", "-x", "", "a\n", "$(id)", "a" * 81):
            self.assertIsNone(links.resume_command(bad))

    def test_relay(self):
        job = {"id": "abc-1", "name": "Paint", "projectName": "Photo map", "question": {"text": "Which colour?"}}
        m = links.relay(job, "answer", "Blue {name}")
        for part in ("Paint", "Photo map", "abc-1", "Which colour?", "My answer: Blue {name}", "ask me first"):
            self.assertIn(part, m)
        self.assertIn("stop", links.relay({**job, "question": None}, "stop"))


class WindowTest(h.TempTest):
    URL = "http://127.0.0.1:1/?k=x"

    def on(self, platform, **env):
        clean = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        for p in (mock.patch.object(window.sys, "platform", platform), mock.patch.dict(os.environ, {**clean, **env}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_linux_command(self):
        self.on("linux", DISPLAY=":0")
        with mock.patch.object(window.shutil, "which", side_effect=lambda x: "/usr/bin/chromium" if x == "chromium" else None):
            self.assertEqual(window.command(self.URL)[:2], ["/usr/bin/chromium", f"--app={self.URL}"])
        with mock.patch.object(window.shutil, "which", return_value=None):
            self.assertIsNone(window.command(self.URL))

    def test_linux_without_a_screen_starts_nothing(self):
        """A text browser started by `webbrowser` would hold the terminal and wait for a server that has not begun to serve."""
        self.on("linux")
        with mock.patch.object(window.shutil, "which", return_value="/usr/bin/chromium"), mock.patch.object(window.subprocess, "Popen") as p, \
                mock.patch.object(window.webbrowser, "open", return_value=True) as tab:
            self.assertFalse(window.open_window(self.URL))
            p.assert_not_called()
            tab.assert_not_called()

    def test_macos_command(self):
        self.on("darwin")
        with mock.patch.object(window.os.path, "isdir", side_effect=lambda p: "Brave" in p):
            self.assertEqual(window.command(self.URL)[:5], ["open", "-na", "Brave Browser", "--args", f"--app={self.URL}"])

    def test_falls_back_to_a_tab(self):
        with mock.patch.object(window, "command", return_value=["browser"]), mock.patch.object(window.subprocess, "Popen", side_effect=OSError), \
                mock.patch.object(window.webbrowser, "open", return_value=True) as tab, mock.patch.dict(os.environ, DISPLAY=":0"):
            self.assertTrue(window.open_window(self.URL))
            tab.assert_called_once_with(self.URL)
            tab.side_effect = RuntimeError
            self.assertFalse(window.open_window(self.URL))

    def test_window_is_detached(self):
        with mock.patch.object(window, "command", return_value=["browser", "x"]), mock.patch.object(window.subprocess, "Popen") as p, \
                mock.patch.dict(os.environ, DISPLAY=":0"):
            self.assertTrue(window.open_window(self.URL))
        k = p.call_args.kwargs
        self.assertEqual((k["stdin"], k["stdout"], k["stderr"]), (subprocess.DEVNULL,) * 3)
        self.assertTrue(k["creationflags"] if os.name == "nt" else k["start_new_session"])

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_command(self):
        with mock.patch.object(window, "_windows_browser", return_value=r"C:\x\chrome.exe"):
            self.assertEqual(window.command(self.URL)[:2], [r"C:\x\chrome.exe", f"--app={self.URL}"])
        with mock.patch.object(window, "_windows_browser", return_value=None):
            self.assertIsNone(window.command(self.URL))


if __name__ == "__main__":
    unittest.main()
