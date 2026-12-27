import io
import json
import os
import stat
import tracemalloc
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import helpers as h
from knockpit import files as fl

WINDOWS = os.name == "nt"
if WINDOWS:
    import _winapi

AS_ROOT = not WINDOWS and os.geteuid() == 0
CWD = "C:\\Users\\sample\\work"


@unittest.skipUnless(WINDOWS, "Windows paths")
class WindowsPathTest(unittest.TestCase):
    def test_valid_paths(self):
        for path, cwd, expected in (
            ("C:\\a\\b.mp4", None, "C:\\a\\b.mp4"),
            ("c:/a//b.mp4", CWD, "C:\\a\\b.mp4"),
            ("/c/Users/sample/x.png", None, "C:\\Users\\sample\\x.png"),
            ("out/final.mp4", CWD, CWD + "\\out\\final.mp4"),
            (".\\final.mp4", "/c/Users/sample/work/", CWD + "\\final.mp4"),
            ("D:\\Şirket işi\\report (1).pdf", None, "D:\\Şirket işi\\report (1).pdf"),
            ("C:\\a\\console.log", None, "C:\\a\\console.log"),
            ("C:\\a\\com10.txt", None, "C:\\a\\com10.txt"),
            ("C:\\a\\.hidden\\..b.txt", None, "C:\\a\\.hidden\\..b.txt"),
        ):
            self.assertEqual(fl.full_path(path, cwd), expected, path)

    def test_escaping_paths_are_refused(self):
        for path in (
            "", None, 5, "C:\\", "C:", "C:x.txt", "\\Windows\\x.txt", "/tmp/x.txt", "/", "/c", "/cc/x",
            "..\\x.txt", "a/../b.txt", "C:\\a\\..\\b.txt", "C:/a/../../b.txt", "C:\\a\\..", "/c/a/../b", "C:\\a\\...\\b", "C:\\a\\.. \\b",
            "\\\\server\\share\\x.txt", "//server/share/x.txt", "\\\\?\\C:\\a\\x.txt", "//?/C:/a/x.txt", "\\\\.\\C:\\x", "\\\\.\\pipe\\x", "\\??\\C:\\x",
            "C:\\a\\x.txt:hidden", "C:\\a\\x.txt::$DATA", "x.txt:hidden", "C:\\a:b\\x.txt", "file:///C:/a.txt", "https://example.com/a",
            "C:\\a\\x\0.txt", "C:\\a\\x\n.txt", "a\0b", "C:\\a\\*.txt", "C:\\a\\x?.txt", 'C:\\a\\"x".txt', "C:\\a|b",
            "C:\\a\\x.txt.", "C:\\a\\x.txt ", "C:\\a.\\x.txt", "C:\\a \\x.txt", "x.txt.", "x.txt ",
            "C:\\CON", "C:\\a\\nul", "C:\\a\\NUL.txt", "C:\\a\\nul .txt", "C:\\a\\Com1.tar.gz", "C:\\a\\LPT9", "C:\\a\\COM¹", "C:\\a\\COM0.txt",
            "C:\\aux\\x.txt", "prn.txt", "C:\\a\\CONIN$", "C:\\a\\conout$.txt",
        ):
            self.assertIsNone(fl.full_path(path, CWD), repr(path))

    def test_not_joined_to_an_unsafe_folder(self):
        for cwd in (None, "", "work", "\\\\server\\share", "\\\\?\\C:\\a", "C:\\a\\..\\b", "/tmp", "C:a", "C:\\nul"):
            self.assertIsNone(fl.full_path("x.txt", cwd), repr(cwd))

    def test_id(self):
        k = fl.file_id("C:\\Users\\Sample\\a.txt")
        self.assertRegex(k, r"^[0-9a-f]{16}$")
        for same in ("c:/users/sample/a.txt", "/c/Users/Sample/a.txt", "C:\\Users\\.\\Sample\\\\A.TXT"):
            self.assertEqual(fl.file_id(same), k, same)
        self.assertNotEqual(fl.file_id("C:\\Users\\Sample\\b.txt"), k)


@unittest.skipIf(WINDOWS, "macOS and Linux paths")
class PosixPathTest(unittest.TestCase):
    def test_valid_paths(self):
        for path, cwd, expected in (
            ("/a/b.mp4", None, "/a/b.mp4"),
            ("/a//./b.mp4", "/work", "/a/b.mp4"),
            ("//a/b.mp4", None, "/a/b.mp4"),
            ("out/final.mp4", "/home/sample/work", "/home/sample/work/out/final.mp4"),
            ("./final.mp4", "/home/sample/work/", "/home/sample/work/final.mp4"),
            ("/home/Şirket işi/report: (1)?.pdf", None, "/home/Şirket işi/report: (1)?.pdf"),
            ("/a/.hidden/..b.txt", None, "/a/.hidden/..b.txt"),
            ("/a/nul", None, "/a/nul"),
            ("/c/x.txt", None, "/c/x.txt"),
        ):
            self.assertEqual(fl.full_path(path, cwd), expected, path)

    def test_escaping_paths_are_refused(self):
        for path in ("", None, 5, "/", "//", "/.", ".", "..", "../x.txt", "a/../b.txt", "/a/../b.txt", "/a/..", "/a/x\0.txt", "a\0b",
                     "C:\\a\\x.txt", "c:/a/x.txt", "\\a\\x.txt", "\\\\server\\share\\x.txt", "\\\\?\\C:\\x"):
            self.assertIsNone(fl.full_path(path, "/" if path == "." else "/work"), repr(path))

    def test_not_joined_to_an_unsafe_folder(self):
        for cwd in (None, "", 5, "work", "./work", "/a/../b", "/a\0b", "C:\\a", "\\\\server\\share"):
            self.assertIsNone(fl.full_path("x.txt", cwd), repr(cwd))

    def test_id(self):
        k = fl.file_id("/home/sample/a.txt")
        self.assertRegex(k, r"^[0-9a-f]{16}$")
        self.assertEqual(fl.file_id("/home/./sample//a.txt"), k)
        for other in ("/home/sample/b.txt", "/home/sample/A.txt", "/home/sample\\a.txt"):
            self.assertNotEqual(fl.file_id(other), k, other)


class FileTest(h.TempTest):
    """Shared by both systems: a real folder with one file."""

    def setUp(self):
        super().setUp()
        self.real = self.tmp / "real"
        self.real.mkdir()
        self.file = self.real / "a.txt"
        self.file.write_bytes(b"hello")

    def test_check(self):
        self.assertEqual(fl.check(str(self.file)), "ok")
        self.assertEqual(fl.check(str(self.real / "none.txt")), "missing")
        self.assertEqual(fl.check(str(self.file / "sub.txt")), "missing")
        for denied in (str(self.real), os.path.join(str(self.real), "..", "real", "a.txt"), "a.txt", None):
            self.assertEqual(fl.check(denied), "denied", denied)

    def test_open(self):
        f, size = fl.open_file(str(self.file))
        with f:
            self.assertEqual((f.read(), size), (b"hello", 5))
        with self.assertRaises(FileNotFoundError):
            fl.open_file(str(self.real / "none.txt"))
        for denied in (str(self.real), "a.txt"):
            with self.assertRaises(PermissionError):
                fl.open_file(denied)


@unittest.skipUnless(WINDOWS, "Windows file rules")
class WindowsFileTest(FileTest):
    def junction(self, target, name):
        _winapi.CreateJunction(str(target), str(self.tmp / name))
        self.addCleanup(lambda: fl._is_junction(self.tmp / name) and os.rmdir(self.tmp / name))
        return self.tmp / name

    def test_streams_and_devices_are_denied(self):
        for denied in (f"{self.file}:stream", "\\\\?\\" + str(self.file), "C:\\NUL"):
            self.assertEqual(fl.check(denied), "denied", denied)
        with self.assertRaises(PermissionError):
            fl.open_file(f"{self.file}:stream")

    def test_network_drive_is_denied(self):
        with mock.patch.object(fl, "_k32") as k:
            k.GetDriveTypeW.return_value = 4
            self.assertEqual(fl.check(str(self.file)), "denied")

    def test_junction_is_denied_anywhere_in_the_path(self):
        (self.real / "sub" / "deeper").mkdir(parents=True)
        (self.real / "sub" / "deeper" / "b.txt").write_bytes(b"x")
        link = self.junction(self.real, "link")
        for path in (link, link / "a.txt", link / "sub" / "deeper" / "b.txt"):
            self.assertTrue(path.exists())
            self.assertEqual(fl.check(str(path)), "denied", path)
        with self.assertRaises(PermissionError):
            fl.open_file(str(link / "a.txt"))

    def test_junction_is_recognized_without_isjunction(self):
        link = self.junction(self.real, "link")
        with mock.patch.object(fl.os, "path", mock.Mock(wraps=os.path, spec=[n for n in dir(os.path) if n != "isjunction"])):
            self.assertFalse(hasattr(fl.os.path, "isjunction"))
            self.assertTrue(fl._is_junction(str(link)))
            self.assertFalse(fl._is_junction(str(self.real)))
            self.assertFalse(fl._is_junction(str(self.tmp / "none")))

    def test_junction_with_a_deleted_target_is_denied(self):
        target = self.tmp / "temporary"
        target.mkdir()
        link = self.junction(target, "link")
        target.rmdir()
        self.assertEqual(fl.check(str(link / "a.txt")), "denied")

    def test_symbolic_link_is_denied(self):
        # creating a real link needs extra rights on Windows; the walk over the parts is tested with the system's answer
        with mock.patch.object(fl.os.path, "islink", lambda p: p == str(self.real)):
            self.assertEqual(fl.check(str(self.file)), "denied")

    def test_open_with_other_letter_case_and_short_name(self):
        long = self.real / "a rather long file name çşö.txt"
        long.write_bytes(b"x")
        buffer = fl.ctypes.create_unicode_buffer(1024)
        fl._k32.GetShortPathNameW(str(long), buffer, 1024)
        for path in (str(long).upper(), buffer.value):
            f, _ = fl.open_file(path)
            f.close()

    def test_link_placed_after_the_check_is_not_followed(self):
        secret = self.tmp / "secret"
        secret.mkdir()
        (secret / "a.txt").write_bytes(b"secret")
        link = self.junction(secret, "link")
        opened = []

        def watch(*a):
            opened.append(io.open(*a))
            return opened[-1]

        with mock.patch.object(fl, "check", return_value="ok"), mock.patch.object(fl, "open", watch, create=True):
            with self.assertRaises(PermissionError):
                fl.open_file(str(link / "a.txt"))
        self.assertTrue(opened[0].closed)


@unittest.skipIf(WINDOWS, "macOS and Linux file rules")
class PosixFileTest(FileTest):
    def link(self, target, name):
        os.symlink(target, self.tmp / name)
        return self.tmp / name

    def owned_by(self, uid, link):
        """The system's answer when `link` belongs to `uid`; changing the owner for real needs root."""
        lstat = os.lstat

        def answer(path, *a, **k):
            info = lstat(path, *a, **k)
            if str(path) != str(link):
                return info
            values = list(info)
            values[stat.ST_UID] = uid
            return os.stat_result(values)
        return mock.patch.object(fl.os, "lstat", answer)

    def test_link_to_a_file_is_denied(self):
        link = self.link(self.file, "link.txt")
        for uid in (1000, 0):  # not even when it belongs to root
            with self.owned_by(uid, link):
                self.assertEqual(fl.check(str(link)), "denied", uid)
                with self.assertRaises(PermissionError):
                    fl.open_file(str(link))

    def test_link_is_denied_anywhere_in_the_path(self):
        (self.real / "sub" / "deeper").mkdir(parents=True)
        (self.real / "sub" / "deeper" / "b.txt").write_bytes(b"x")
        link = self.link(self.real, "link")
        with self.owned_by(1000, link):
            for path in (link, link / "a.txt", link / "sub" / "deeper" / "b.txt"):
                self.assertTrue(path.exists())
                self.assertEqual(fl.check(str(path)), "denied", path)
            with self.assertRaises(PermissionError):
                fl.open_file(str(link / "a.txt"))

    @unittest.skipIf(AS_ROOT, "every link made here belongs to root")
    def test_link_of_the_user_is_denied_without_mocks(self):
        self.assertEqual(fl.check(str(self.link(self.real, "link") / "a.txt")), "denied")

    def test_parent_link_owned_by_root_is_followed(self):
        link = self.link(self.real, "link")
        with self.owned_by(0, link):
            self.assertEqual(fl.check(str(link / "a.txt")), "ok")
            self.assertEqual(fl.check(str(link / "none.txt")), "missing")
            f, size = fl.open_file(str(link / "a.txt"))
            with f:
                self.assertEqual((f.read(), size), (b"hello", 5))

    @unittest.skipUnless(os.path.isdir("/proc/self"), "no /proc")
    def test_root_link_into_a_system_folder_is_denied(self):
        link = self.link("/proc/self", "link")
        with self.owned_by(0, link):
            self.assertEqual(fl.check(str(link / "status")), "denied")

    def test_link_with_a_deleted_target_is_denied(self):
        link = self.link(self.tmp / "none", "link")
        with self.owned_by(1000, link):
            self.assertEqual(fl.check(str(link)), "denied")
            self.assertEqual(fl.check(str(link / "a.txt")), "denied")

    def test_system_folders_are_denied(self):
        for path in ("/proc/self/environ", "/proc/version", "/sys/kernel/notes", "/dev/null", "/dev/fd/0", "/dev/none", "//proc/./version",
                     "/DEV/fd/0", "/proc"):
            self.assertEqual(fl.check(path), "denied", path)
        self.assertEqual(fl.check("/process-none/a.txt"), "missing")

    def test_pipe_is_denied_and_does_not_block(self):
        pipe = self.real / "pipe.txt"
        os.mkfifo(pipe)
        self.assertEqual(fl.check(str(pipe)), "denied")
        with mock.patch.object(fl, "check", return_value="ok"), self.assertRaises(PermissionError):
            fl.open_file(str(pipe))

    def test_name_the_file_system_cannot_hold(self):
        for name in ("half emoji \ud83d.txt", "x" * 5000):
            self.assertEqual(fl.check(str(self.real / name)), "missing")

    @unittest.skipIf(AS_ROOT, "root can read everything")
    def test_closed_folder_is_denied(self):
        self.real.chmod(0)
        self.addCleanup(self.real.chmod, 0o700)
        self.assertEqual(fl.check(str(self.file)), "denied")

    def watched_open(self, after):
        """Runs `after` when the file has just been opened; returns the opened descriptors."""
        opened, real = [], os.open

        def watch(*a, **k):
            opened.append(real(*a, **k))
            after()
            return opened[-1]
        return opened, mock.patch.object(fl.os, "open", watch)

    def assert_closed(self, opened):
        self.assertEqual(len(opened), 1)
        with self.assertRaises(OSError):
            os.fstat(opened[0])

    def test_link_placed_after_the_check_is_not_followed(self):
        link = self.link(self.file, "link.txt")
        with mock.patch.object(fl, "check", return_value="ok"), self.assertRaises(PermissionError):
            fl.open_file(str(link))

    def test_folder_swapped_for_a_link_is_noticed(self):
        secret = self.tmp / "secret"
        secret.mkdir()
        (secret / "a.txt").write_bytes(b"secret")

        def swap():
            self.real.rename(self.tmp / "old")
            os.symlink(secret, self.real)
        opened, patch = self.watched_open(swap)
        with self.owned_by(1000, self.real), patch, self.assertRaises(PermissionError):
            fl.open_file(str(self.file))
        self.assert_closed(opened)

    def test_file_replaced_while_opening_is_noticed(self):
        def replace():
            (self.real / "new").write_bytes(b"other")
            os.replace(self.real / "new", self.file)
        opened, patch = self.watched_open(replace)
        with patch, self.assertRaises(PermissionError):
            fl.open_file(str(self.file))
        self.assert_closed(opened)


class HeaderTest(unittest.TestCase):
    def test_preview_kind(self):
        for kind, names in {
            "video": "a.mp4 b.WEBM c.mov", "image": "a.png a.JPG a.svg a.webp a.gif", "audio": "a.mp3 a.wav a.m4a", "pdf": "a.pdf",
            "text": "a.md a.txt a.csv a.tsv a.json a.log a.srt", "page": "a.html a.htm", "table": "a.xlsx", "document": "a.docx",
            None: "a.avi a.mkv a.psd a.tif a.heic a.pptx a.xls a.doc a.exe a.js noextension .txt a.html.exe",
        }.items():
            for name in names.split():
                self.assertEqual(fl.preview_kind(name), kind, name)
        self.assertIsNone(fl.preview_kind("C:\\a.html\\file"))
        self.assertIsNone(fl.preview_kind("/a.html/file"))

    def test_common_headers(self):
        for name in ("a.mp4", "a.html", "a.pdf", "a.txt", "a.xlsx", "a.exe"):
            b = fl.headers(name)
            self.assertEqual(b["X-Content-Type-Options"], "nosniff")
            self.assertEqual(b["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertEqual(b["Content-Disposition"], "attachment" if name == "a.exe" else "inline")
            csp = b["Content-Security-Policy"].split("; ")
            self.assertIn("default-src 'none'", csp)
            self.assertIn("frame-ancestors 'self'", csp)
            self.assertNotIn("script-src", b["Content-Security-Policy"])

    def test_types_with_scripts_are_sandboxed(self):
        for name in ("a.html", "a.HTM", "a.svg"):
            csp = fl.headers(name)["Content-Security-Policy"].split("; ")
            self.assertIn("sandbox", csp)  # with no permission added: no scripts, no forms, no origin
            self.assertEqual([p for p in csp if "-src" in p], ["default-src 'none'", "style-src 'unsafe-inline'", "img-src data:"])

    def test_content_type_does_not_come_from_the_system(self):
        with mock.patch("mimetypes.guess_type", side_effect=AssertionError):
            for name, content in (("a.txt", "text/plain; charset=utf-8"), ("a.csv", "text/plain; charset=utf-8"), ("a.png", "image/png"),
                                  ("a.svg", "image/svg+xml"), ("a.pdf", "application/pdf"), ("a.js", "application/octet-stream"),
                                  ("a.avi", "application/octet-stream")):
                self.assertEqual(fl.headers(name)["Content-Type"], content)

    def test_byte_range(self):
        for header, expected in (
            ("bytes=0-99", (0, 99)), ("bytes=0-0", (0, 0)), ("bytes=99-99", (99, 99)), ("bytes=50-", (50, 99)), ("bytes=0-", (0, 99)),
            ("bytes=90-500", (90, 99)), ("bytes=-10", (90, 99)), ("bytes=-500", (0, 99)), ("Bytes= 1-2 ", (1, 2)),
            ("bytes=100-", "invalid"), ("bytes=100-200", "invalid"), ("bytes=-0", "invalid"),
            (None, None), ("", None), ("bytes=", None), ("bytes=-", None), ("bytes=5-2", None), ("bytes=0-1,3-4", None), ("bytes=a-b", None),
            ("bytes=1", None), ("lines=0-1", None), ("bytes=--5", None), ("bytes=+1-2", None), ("bytes=٣-٤", None), ("bytes=" + "9" * 5000 + "-", None),
        ):
            self.assertEqual(fl.byte_range(header, 100), expected, repr(header)[:40])
        for header in ("bytes=0-", "bytes=0-0", "bytes=-5"):
            self.assertEqual(fl.byte_range(header, 0), "invalid")


class PreviewTest(h.TempTest):
    def file(self, name, content):
        path = self.tmp / name
        path.write_bytes(content)
        return str(path)

    def zip(self, name, parts, compression=zipfile.ZIP_DEFLATED):
        with zipfile.ZipFile(self.tmp / name, "w", compression) as z:
            for part, content in parts.items():
                z.writestr(part, content)
        return str(self.tmp / name)


class TextTest(PreviewTest):
    def test_encodings(self):
        m = "Şu İğne çöpü ılık"
        for raw in (m.encode(), m.encode("utf-8-sig"), m.encode("utf-16"), b"\xfe\xff" + m.encode("utf-16-be"), m.encode("cp1254")):
            self.assertEqual(fl.preview(self.file("a.md", raw)), {"kind": "text", "text": m, "cut": False}, raw[:4])

    def test_empty(self):
        self.assertEqual(fl.preview(self.file("a.txt", b""))["text"], "")

    def test_cut_at_the_limit(self):
        full = fl.preview(self.file("a.txt", b"x" * fl.TEXT_MAX))
        self.assertEqual((len(full["text"]), full["cut"]), (fl.TEXT_MAX, False))
        # a two-byte letter falls on the limit; the encoding is still recognized as utf-8
        long = fl.preview(self.file("a.txt", b"x" + "ş".encode() * fl.TEXT_MAX))
        self.assertTrue(long["cut"])
        self.assertEqual(long["text"], "x" + "ş" * (fl.TEXT_MAX // 2 - 1))

    def test_no_preview_or_cannot_be_opened(self):
        for name in ("a.html", "a.png", "a.exe"):
            with self.assertRaises(ValueError):
                fl.preview(self.file(name, b"x"))
        with self.assertRaises(FileNotFoundError):
            fl.preview(str(self.tmp / "none.txt"))
        with self.assertRaises(PermissionError):
            fl.preview("a.txt")


X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FORMATS = ["General", 14, "dd/mm/yyyy hh:mm", 20, "[h]:mm:ss", '0.00" days"', "[Red]#,##0.00", 'mmm\\ yy;@', "yyyy\\-mm\\-dd"]


def workbook(sheets, shared=None, extra="", **parts):
    """Parts of a synthetic xlsx. sheets: [(name, inside of sheetData)]"""
    custom = {200 + i: b for i, b in enumerate(FORMATS) if isinstance(b, str)}
    p = {
        "xl/workbook.xml": f'<workbook {X} xmlns:r="{R}">{extra}<sheets>' + "".join(
            f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i, (name, _) in enumerate(sheets, 1)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
            f'<Relationship Id="rId{i}" Type="{R}/worksheet" Target="{"/xl/" if i % 2 else ""}worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)) +
            f'<Relationship Id="s" Type="{R}/styles" Target="styles.xml"/><Relationship Id="o" Type="{R}/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
        "xl/styles.xml": f"<styleSheet {X}><numFmts>" + "".join(f'<numFmt numFmtId="{n}" formatCode="{b.replace(chr(34), "&quot;")}"/>' for n, b in custom.items()) +
            '</numFmts><cellStyleXfs><xf numFmtId="14"/></cellStyleXfs><cellXfs>' +
            "".join(f'<xf numFmtId="{b if isinstance(b, int) else 200 + i}"/>' for i, b in enumerate(FORMATS)) + "</cellXfs></styleSheet>",
        "xl/sharedStrings.xml": f"<sst {X}>" + "".join(f"<si>{s}</si>" for s in shared or []) + "</sst>",
    }
    for i, (_, data) in enumerate(sheets, 1):
        p[f"xl/worksheets/sheet{i}.xml"] = f"<worksheet {X}><sheetData>{data}</sheetData></worksheet>"
    return {**p, **parts}


class TableTest(PreviewTest):
    def read(self, *a, **k):
        return fl.preview(self.zip("a.xlsx", workbook(*a, **k)))

    def test_texts(self):
        s = self.read([("Income &amp; Costs",
                        '<row r="1"><c r="A1" t="s"><v>1</v></c><c r="C1" t="s"><v>0</v></c></row>'
                        '<row r="3"><c r="B3" t="inlineStr"><is><t>in</t><r><t> line</t></r></is></c><c t="b"><v>1</v></c><c t="str"><f>A1</f><v>result</v></c>'
                        '<c t="e"><v>#N/A</v></c><c s="1"/></row>'
                        '<row r="4"><c t="b"><v>0</v></c></row>')],
                      ["<r><t>Rich</t></r><r><t> text</t></r><rPh><t>pronunciation</t></rPh>", "<t>Name_x000D_</t>"])
        self.assertEqual(s, {"kind": "table", "cut": False, "sheets": [{"name": "Income & Costs", "rows": [
            ["Name\r", "", "Rich text", "", ""], [""] * 5, ["", "in line", "TRUE", "result", "#N/A"], ["FALSE", "", "", "", ""]]}]})

    def test_number_and_date_formats(self):
        for style, raw, expected in (
            (0, "42", "42"), (0, "42.0", "42"), (0, "0.30000000000000004", "0.3"), (0, "1E+3", "1000"), (0, "-1.5", "-1.5"), (0, "nan", "nan"),
            (1, "46383", "2026-12-27"), (1, "1", "1900-01-01"), (1, "61", "1900-03-01"), (1, "-5", "-5"), (1, "99999999", "99999999"),
            (2, "46383.604166666664", "2026-12-27 14:30"), (3, "0.604166666666667", "14:30"), (4, "1.5", "36:00"), (4, "0.0001", "00:00:09"),
            (5, "2.5", "2.5"), (6, "1234.5", "1234.5"), (7, "46383", "2026-12-27"), (8, "46383", "2026-12-27"), (99, "7", "7"),
        ):
            s = self.read([("S", f'<row><c s="{style}"><v>{raw}</v></c></row>')])
            self.assertEqual(s["sheets"][0]["rows"], [[expected]], (style, raw))

    def test_1904_calendar_and_iso_date(self):
        s = self.read([("S", '<row><c s="1"><v>44921</v></c><c t="d"><v>2026-12-27T14:30:00</v></c></row>')], extra='<workbookPr date1904="1"/>')
        self.assertEqual(s["sheets"][0]["rows"], [["2026-12-27", "2026-12-27 14:30"]])

    def test_limits(self):
        rows = "".join(f"<row><c><v>{i}</v></c></row>" for i in range(1, 202))
        s = self.read([("S", rows)])
        self.assertEqual((len(s["sheets"][0]["rows"]), s["cut"]), (200, True))
        s = self.read([("S", "<row>" + "<c><v>1</v></c>" * 31 + "</row>")])
        self.assertEqual((len(s["sheets"][0]["rows"][0]), s["cut"]), (30, True))
        s = self.read([(f"S{i}", "") for i in range(6)])
        self.assertEqual(([p["name"] for p in s["sheets"]], s["cut"]), ([f"S{i}" for i in range(5)], True))
        s = self.read([("S", "<row>" + "<c><v>1</v></c>" * 30 + "<c/></row>")])
        self.assertFalse(s["cut"])

    def test_many_references_to_one_long_text_do_not_grow(self):
        row = "<row>" + '<c t="s"><v>0</v></c>' * 30 + "</row>"
        s = self.read([("S", row * 200)], [f"<t>{'x' * 30000}</t>"])
        self.assertTrue(s["cut"])
        self.assertLess(len(json.dumps(s)), 2 * fl.TEXT_MAX)

    def test_hidden_sheet_is_left_out(self):
        p = workbook([("Open", ""), ("Hidden", "")])
        p["xl/workbook.xml"] = p["xl/workbook.xml"].replace('sheetId="2"', 'sheetId="2" state="hidden"')
        self.assertEqual([s["name"] for s in fl.preview(self.zip("a.xlsx", p))["sheets"]], ["Open"])

    def test_damaged_files(self):
        full = workbook([("S", '<row><c t="s"><v>0</v></c></row>')], ["<t>a</t>"])
        raw = Path(self.zip("full.xlsx", full)).read_bytes()
        for name, content in (("empty", b""), ("not a zip", b"hello" * 100), ("half", raw[:len(raw) // 2])):
            with self.subTest(name), self.assertRaises(ValueError):
                fl.preview(self.file("a.xlsx", content))
        for name, change in {
            "no workbook": {"xl/workbook.xml": None}, "no sheet": {"xl/worksheets/sheet1.xml": None}, "no shared texts": {"xl/sharedStrings.xml": None},
            "broken xml": {"xl/worksheets/sheet1.xml": "<worksheet><sheetData><row>"}, "text that does not exist": {"xl/sharedStrings.xml": "<sst/>"},
            "bad row number": {"xl/worksheets/sheet1.xml": '<a><row r="x"/></a>'}, "bad position": {"xl/worksheets/sheet1.xml": '<a><row><c r="1A"><v>1</v></c></row></a>'},
            "negative index": {"xl/worksheets/sheet1.xml": '<a><row><c t="s"><v>-1</v></c></row></a>'},
        }.items():
            with self.subTest(name), self.assertRaises(ValueError):
                fl.preview(self.zip("a.xlsx", {k: v for k, v in {**full, **change}.items() if v is not None}))

    def test_damaged_compressed_data(self):
        path = self.zip("a.xlsx", workbook([("S", "<row><c><v>1</v></c></row>" * 150)]))
        with zipfile.ZipFile(path) as z:
            start = z.getinfo("xl/worksheets/sheet1.xml").header_offset + 30 + len("xl/worksheets/sheet1.xml")
        raw = bytearray(Path(path).read_bytes())
        raw[start:start + 8] = b"\xff" * 8
        with self.assertRaises(ValueError):
            fl.preview(self.file("a.xlsx", bytes(raw)))


class SafetyTest(PreviewTest):
    """Zip bombs and XML entity expansion; xlsx and docx use the same parser."""

    def test_doctype_is_refused(self):
        body = '<!DOCTYPE a [<!ENTITY b "bomb"><!ENTITY c SYSTEM "file:///C:/Windows/win.ini">]><document><p><t>&b;</t></p></document>'
        for raw in (body.encode(), ('<?xml version="1.0" encoding="utf-16"?>' + body).encode("utf-16")):
            with self.assertRaisesRegex(ValueError, "DOCTYPE"):
                fl.preview(self.zip("a.docx", {"word/document.xml": raw}))
        with self.assertRaisesRegex(ValueError, "DOCTYPE"):
            fl.preview(self.zip("a.xlsx", workbook([("S", "")], **{"xl/workbook.xml": "<!DOCTYPE a><workbook/>"})))

    def bomb(self, inside):
        path = self.zip("a.docx", {"word/document.xml": "<document>" + inside})
        self.assertLess(os.path.getsize(path), 1 << 20)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        with self.assertRaisesRegex(ValueError, "too large"):
            fl.preview(path)
        self.assertLess(tracemalloc.get_traced_memory()[1], 250 << 20)

    def test_text_bomb(self):
        self.bomb(" " * (40 << 20))

    def test_element_bomb(self):
        self.bomb("<a/>" * 1_000_000)

    def test_nested_bomb(self):
        self.bomb("<a>" * 1_000_000)

    def test_part_that_lies_about_its_size(self):
        path = self.zip("a.docx", {"word/document.xml": "<document>" + " " * (fl.PART_MAX + 10)})
        raw, actual = Path(path).read_bytes(), (fl.PART_MAX + 20).to_bytes(4, "little")
        self.assertEqual(raw.count(actual), 2)
        with self.assertRaises(ValueError):
            fl.preview(self.file("a.docx", raw.replace(actual, (100).to_bytes(4, "little"))))

    def test_other_compressions_are_not_unpacked(self):
        for kind in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            with self.assertRaisesRegex(ValueError, "compression"):
                fl.preview(self.zip("a.docx", {"word/document.xml": "<document/>"}, kind))


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="mc"'


def par(text, properties=""):
    return f"<w:p><w:pPr>{properties}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


class DocumentTest(PreviewTest):
    STYLES = f"""<w:styles {W}>
      <w:style w:styleId="berschrift1"><w:name w:val="heading 1"/></w:style>
      <w:style w:styleId="Custom"><w:name w:val="Mine"/><w:basedOn w:val="berschrift1"/></w:style>
      <w:style w:styleId="Bullet"><w:name w:val="List Bullet"/></w:style>
      <w:style w:styleId="A"><w:name w:val="a"/><w:basedOn w:val="B"/></w:style>
      <w:style w:styleId="B"><w:name w:val="b"/><w:basedOn w:val="A"/></w:style></w:styles>"""

    def read(self, body, styles=None):
        s = fl.preview(self.zip("a.docx", {"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>",
                                           **({"word/styles.xml": styles} if styles else {})}))
        self.assertEqual(s["kind"], "document")
        return [(p["kind"], p["text"]) for p in s["paragraphs"]], s["cut"]

    def test_kinds(self):
        num = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{}"/></w:numPr>'
        p, cut = self.read(
            par("Report", '<w:pStyle w:val="berschrift1"/>') + par("Derived", '<w:pStyle w:val="Custom"/>') +
            par("Numbered heading", '<w:pStyle w:val="berschrift1"/>' + num.format(3)) +
            par("With a level", '<w:outlineLvl w:val="1"/>') + par("one", num.format(1)) + par("two", '<w:pStyle w:val="Bullet"/>') + par("no number", num.format(0)) +
            par("loop", '<w:pStyle w:val="A"/>') + par("unknown", '<w:pStyle w:val="None"/>') + par(" ") + "<w:tbl><w:tr><w:tc>" + par("cell") + "</w:tc></w:tr></w:tbl>", self.STYLES)
        self.assertEqual(p, [("heading", "Report"), ("heading", "Derived"), ("heading", "Numbered heading"), ("heading", "With a level"), ("bullet", "one"), ("bullet", "two"),
                             ("text", "no number"), ("text", "loop"), ("text", "unknown"), ("text", "cell")])
        self.assertFalse(cut)

    def test_text_parts(self):
        p, _ = self.read('<w:p><w:pPr><w:tabs><w:tab w:val="left"/></w:tabs></w:pPr><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/></w:r><w:hyperlink><w:r><w:t>c</w:t></w:r></w:hyperlink>'
                         '<w:del><w:r><w:delText>deleted</w:delText></w:r></w:del><w:r><w:instrText>PAGE</w:instrText></w:r></w:p>')
        self.assertEqual(p, [("text", "a\tb\nc")])

    def test_text_box_comes_once(self):
        box = "<w:txbxContent>" + par("box") + "</w:txbxContent>"
        p, _ = self.read(f"<w:p><w:r><w:t>outside</w:t><mc:AlternateContent><mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback></mc:AlternateContent></w:r></w:p>")
        self.assertEqual(sorted(m for _, m in p), ["box", "outside"])

    def test_limits(self):
        p, cut = self.read(par("x") * (fl.PARAGRAPH_MAX + 1))
        self.assertEqual((len(p), cut), (fl.PARAGRAPH_MAX, True))
        p, cut = self.read(par("x" * (fl.TEXT_MAX - 1)) + par("yz"))
        self.assertEqual((p[1][1], cut), ("y", True))

    def test_damaged(self):
        for parts in ({"other.xml": "<a/>"}, {"word/document.xml": "<a><b></a>"}, {"word/document.xml": b"\xff\x00\x01"}, {"word/document.xml": ""}):
            with self.assertRaises(ValueError):
                fl.preview(self.zip("a.docx", parts))


if __name__ == "__main__":
    unittest.main()
