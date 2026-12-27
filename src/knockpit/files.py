"""A file the chat sent: path check, safe opening, HTTP headers, text/table/document preview."""
import codecs
import errno
import hashlib
import math
import os
import posixpath
import re
import stat
import struct
import zipfile
import zlib
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET

WINDOWS = os.name == "nt"
if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes

TEXT_MAX = 1 << 20              # bytes for text, total characters for tables and documents
SHEET_MAX, ROW_MAX, COLUMN_MAX, CELL_MAX = 5, 200, 30, 2000
PARAGRAPH_MAX = 3000
PART_MAX = 32 << 20             # unpacked size of a single part in the zip
ELEMENT_MAX = 300_000           # XML elements held in memory at the same time


def file_id(path):
    if WINDOWS:
        path = _backslashes(path)
    return hashlib.sha256(os.path.normcase(os.path.normpath(path)).encode("utf-8", "surrogatepass")).hexdigest()[:16]


# ---- paths on Windows ----
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|(?:COM|LPT)[0-9¹²³]) *(?:\..*)?", re.I | re.S)
_FORBIDDEN = re.compile(r'[\x00-\x1f<>:"|?*]')
_REMOTE_DRIVE = 4

if WINDOWS:
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    _k32.GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    _k32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]


def _backslashes(path):
    """Turns the Git Bash form (/c/Users) and forward slashes into the Windows form."""
    return re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", path).replace("/", "\\")


def _full_path_windows(path, cwd):
    path = _backslashes(path)
    if not re.match(r"[A-Za-z]:\\", path):
        # "\x" is relative to the drive root and "C:x" to the drive's current folder: neither is relative to cwd
        if path[0] == "\\" or ":" in path or not isinstance(cwd, str):
            return None
        cwd = _backslashes(cwd)
        if not re.match(r"[A-Za-z]:\\", cwd):
            return None
        path = f"{cwd}\\{path}"
    parts = [p for p in path[3:].split("\\") if p not in ("", ".")]
    if not parts or any(p[-1] in ". " or _FORBIDDEN.search(p) or _DEVICE.fullmatch(p) for p in parts):
        return None
    return path[0].upper() + ":\\" + "\\".join(parts)


def _is_junction(path):
    if hasattr(os.path, "isjunction"):  # Python 3.12+
        return os.path.isjunction(path)
    try:
        return os.lstat(path).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    except (OSError, ValueError):
        return False


def _off_limits_windows(full):
    if _k32.GetDriveTypeW(full[:3]) == _REMOTE_DRIVE:
        return True
    p = full
    while len(p) > 3:
        if os.path.islink(p) or _is_junction(p):
            return True
        p = os.path.dirname(p)
    return False


def _w32_text(function, *args):
    size = 32768
    buffer = ctypes.create_unicode_buffer(size)
    n = function(*args[:1], buffer, size, *args[1:])
    if not 0 < n < size:
        raise ctypes.WinError(ctypes.get_last_error())
    return buffer.value


def _opened_path(f):
    return _w32_text(_k32.GetFinalPathNameByHandleW, msvcrt.get_osfhandle(f.fileno()), 0).removeprefix("\\\\?\\")


def _open_windows(path, full):
    f = open(full, "rb")
    try:
        # A link may have been put in place between the check and the open: the handle's real path must be the requested one.
        # GetLongPathName only expands 8.3 names (LONGNA~1), it does not follow links.
        actual, wanted = _opened_path(f), _w32_text(_k32.GetLongPathNameW, full)
        info = os.fstat(f.fileno())
        if os.path.normcase(actual) != os.path.normcase(wanted) or not stat.S_ISREG(info.st_mode):
            raise PermissionError(f"File changed while opening: {path}")
        return f, info.st_size
    except BaseException:
        f.close()
        raise


# ---- paths on macOS and Linux ----
_SYSTEM_FOLDERS = ("/proc", "/sys", "/dev")


def _full_path_posix(path, cwd):
    if "\0" in path or re.match(r"[A-Za-z]:[\\/]|\\", path):  # the second one is a Windows path
        return None
    if path[0] != "/":
        if not isinstance(cwd, str) or cwd[:1] != "/" or "\0" in cwd:
            return None
        path = f"{cwd}/{path}"
    parts = [p for p in path.split("/") if p not in ("", ".")]
    return None if not parts or ".." in parts else "/" + "/".join(parts)


def _in_system_folder(path):
    path = path.lower() + "/"  # the macOS disk ignores letter case
    return any(path.startswith(folder + "/") for folder in _SYSTEM_FOLDERS)


def _off_limits_posix(full):
    if _in_system_folder(full):
        return True
    parts = full.split("/")
    for i in range(2, len(parts) + 1):
        try:
            info = os.lstat("/".join(parts[:i]))
        except PermissionError:
            return True
        except (OSError, ValueError):  # not there; ValueError: a name the file system cannot hold
            return False
        # Links the system itself puts on the way are fine: /tmp on macOS, /home on Fedora Silverblue
        if stat.S_ISLNK(info.st_mode) and (i == len(parts) or info.st_uid != 0):
            return True
    return _in_system_folder(os.path.realpath(full))


def _open_posix(path, full):
    try:
        # O_NONBLOCK: opening a pipe put there after the check must not wait for its other end
        fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise PermissionError(f"File changed while opening: {path}") from e
        raise
    try:
        info = os.fstat(fd)
        # O_NOFOLLOW guards only the last name. The path is checked again and must still lead to the opened file.
        if not stat.S_ISREG(info.st_mode) or check(full) != "ok" or not os.path.samestat(info, os.stat(full)):
            raise PermissionError(f"File changed while opening: {path}")
        return os.fdopen(fd, "rb"), info.st_size
    except BaseException:
        os.close(fd)
        raise


# ---- paths ----
def full_path(path, cwd):
    """Absolute local path, or None when it is not safe. Does not look at the disk."""
    if not isinstance(path, str) or not path:
        return None
    return (_full_path_windows if WINDOWS else _full_path_posix)(path, cwd)


def check(path):
    """"ok" | "missing" | "denied". Folders and devices are denied too."""
    full = full_path(path, None)
    if full is None or (_off_limits_windows if WINDOWS else _off_limits_posix)(full):
        return "denied"
    try:
        return "ok" if stat.S_ISREG(os.stat(full).st_mode) else "denied"
    except PermissionError:
        return "denied"
    except (OSError, ValueError):
        return "missing"


def open_file(path):
    """(file object, size). FileNotFoundError when missing, PermissionError when denied."""
    result = check(path)
    if result == "missing":
        raise FileNotFoundError(f"No such file: {path}")
    if result != "ok":
        raise PermissionError(f"File cannot be opened: {path}")
    return (_open_windows if WINDOWS else _open_posix)(path, full_path(path, None))


# ---- preview kind and headers ----
_OOXML = "application/vnd.openxmlformats-officedocument."
_PLAIN = "text/plain; charset=utf-8"
_KINDS = {
    "video": {"mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "mov": "video/quicktime"},
    "image": {"png": "image/png", "apng": "image/apng", "jpg": "image/jpeg", "jpeg": "image/jpeg", "jfif": "image/jpeg",
              "gif": "image/gif", "webp": "image/webp", "avif": "image/avif", "bmp": "image/bmp", "ico": "image/x-icon",
              "svg": "image/svg+xml"},
    "audio": {"mp3": "audio/mpeg", "wav": "audio/wav", "m4a": "audio/mp4", "aac": "audio/aac", "ogg": "audio/ogg",
              "oga": "audio/ogg", "opus": "audio/ogg", "flac": "audio/flac", "weba": "audio/webm"},
    "pdf": {"pdf": "application/pdf"},
    "text": dict.fromkeys(("md", "txt", "csv", "tsv", "json", "log", "srt"), _PLAIN),
    "page": {"html": "text/html", "htm": "text/html"},  # the character set comes from the page's own meta tag
    "table": {"xlsx": _OOXML + "spreadsheetml.sheet"},
    "document": {"docx": _OOXML + "wordprocessingml.document"},
}
_EXTENSIONS = {ext: (kind, content) for kind, types in _KINDS.items() for ext, content in types.items()}

_FRAME = "; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
_CSP_PAGE = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:" + _FRAME
_CSP_PDF = "default-src 'none'" + _FRAME  # sandbox turns off Chromium's pdf viewer
# the media page a browser builds when the address is opened directly should work too
_CSP_MEDIA = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'" + _FRAME
_CSP_OTHER = "sandbox; default-src 'none'" + _FRAME


def _extension(name):
    return os.path.splitext(name)[1][1:].lower()


def preview_kind(name):
    return _EXTENSIONS.get(_extension(name), (None,))[0]


def headers(name):
    kind, content = _EXTENSIONS.get(_extension(name), (None, "application/octet-stream"))
    if kind == "page" or content == "image/svg+xml":
        csp = _CSP_PAGE
    else:
        csp = {"pdf": _CSP_PDF, "video": _CSP_MEDIA, "audio": _CSP_MEDIA, "image": _CSP_MEDIA}.get(kind, _CSP_OTHER)
    return {"Content-Type": content, "X-Content-Type-Options": "nosniff", "Content-Security-Policy": csp,
            "Cross-Origin-Resource-Policy": "same-origin", "Content-Disposition": "inline" if kind else "attachment"}


def byte_range(header, size):
    """(first, last), last included | None: send everything (200) | "invalid": 416."""
    m = re.fullmatch(r"\s*bytes=\s*([0-9]{0,18})-([0-9]{0,18})\s*", header or "", re.I)
    if not m or not (m[1] or m[2]):
        return None
    if not m[1]:
        n = min(int(m[2]), size)
        return (size - n, size - 1) if n else "invalid"
    first, last = int(m[1]), int(m[2]) if m[2] else size - 1
    if m[2] and last < first:
        return None
    return (first, min(last, size - 1)) if first < size else "invalid"


# ---- preview ----
def preview(path):
    """ValueError when the file is damaged or has no preview, OSError when it cannot be opened."""
    read = {"text": _read_text, "table": _read_table, "document": _read_document}.get(preview_kind(path))
    if not read:
        raise ValueError("No preview for this file type")
    f, _ = open_file(path)
    with f:
        if read is _read_text:
            return _read_text(f)
        try:
            with zipfile.ZipFile(f) as z:
                return read(z)
        except (zipfile.BadZipFile, ET.ParseError, zlib.error, struct.error, LookupError, EOFError,
                NotImplementedError, RuntimeError, OSError, OverflowError) as e:
            raise ValueError(f"File could not be read: {e}") from e


def _read_text(f):
    raw = f.read(TEXT_MAX + 1)
    cut, raw = len(raw) > TEXT_MAX, raw[:TEXT_MAX]
    encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    try:
        # final=False: a character split at the limit is dropped, not treated as an error
        text = codecs.getincrementaldecoder(encoding)("replace" if encoding == "utf-16" else "strict").decode(raw, not cut)
    except UnicodeDecodeError:
        text = raw.decode("cp1254", "replace")
    return {"kind": "text", "text": text, "cut": cut}


class _Enough(Exception):
    """As much as needed has been read."""


class _Target(ET.TreeBuilder):
    """Hands only the wanted elements to the callback, then drops them from memory. Namespaces are removed (strict and transitional read the same)."""
    SKIP = {"rPh", "Fallback", "moveFrom"}  # pronunciation notes and second copies of the same text

    def __init__(self, wanted, callback):
        super().__init__()
        self.wanted, self.callback, self.stack, self.count, self.skipping = wanted, callback, [], 0, 0

    def doctype(self, *_):
        raise ValueError("XML with a DOCTYPE is not read")

    def start(self, tag, attributes):
        self.count += 1
        if self.count > ELEMENT_MAX:
            raise ValueError("XML is too large")
        tag = tag.rpartition("}")[2]
        self.skipping += tag in self.SKIP
        element = super().start(tag, {a.rpartition("}")[2]: v for a, v in attributes.items()})
        self.stack.append(element)
        return element

    def end(self, tag):
        element = super().end(tag.rpartition("}")[2])
        self.stack.pop()
        if element.tag in self.SKIP:
            self.skipping -= 1
            element.clear()
        elif element.tag in self.wanted and not self.skipping:
            self.callback(element)
            if self.stack:
                del self.stack[-1][:]
            self.count = len(self.stack)
        return element


def _part(z, name, wanted, callback):
    info = z.getinfo(name)
    # zipfile unpacks bzip2/lzma without respecting the read limit; Office does not use them anyway
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError("Unsupported compression")
    parser, left = ET.XMLParser(target=_Target(wanted, callback)), PART_MAX
    try:
        with z.open(info) as f:
            while block := f.read(1 << 16):
                left -= len(block)
                if left < 0:
                    raise ValueError("The file's content is too large")
                parser.feed(block)
        parser.close()
    except _Enough:
        pass


# ---- xlsx ----
_BUILT_IN_FORMATS = {**dict.fromkeys((*range(14, 18), *range(27, 32), 36, *range(50, 59)), "d"),
                     **dict.fromkeys((18, 19, 20, 21, 32, 33, 34, 35, 45, 47), "h"), 22: "dh", 46: "[h]"}


def _date_format(code):
    """From a number format: "d" (date), "h" (time), "dh", "[h]" (duration) or ""."""
    code = re.sub(r'"[^"]*"?|[\\_*].', "", code or "").lower().split(";")[0]
    if re.search(r"\[(?:h+|m+|s+)\]", code):
        return "[h]"
    code = re.sub(r"\[[^\]]*\]", "", code)
    clock = bool(re.search("[hs]", code))
    return "d" * bool(re.search("[yd]", code) or "m" in code and not clock) + "h" * clock


def _moment(t, with_time):
    return t.date().isoformat() + (t.strftime(" %H:%M:%S" if t.second else " %H:%M") if with_time else "")


def _number(raw, fmt, shift):
    try:
        n = float(raw)
    except ValueError:
        return raw
    if not math.isfinite(n):
        return raw
    if fmt and 0 <= n < 2_958_466:  # 9999-12-31
        s = round(n * 86400)
        if fmt in ("h", "[h]"):
            s = s if fmt == "[h]" else s % 86400
            return f"{s // 3600:02}:{s // 60 % 60:02}" + (f":{s % 60:02}" if s % 60 else "")
        # Excel takes 1900 for a leap year: days before 1 March 1900 are off by one
        days = shift or (1 if n < 60 else 0)
        try:
            return _moment(datetime(1899, 12, 30) + timedelta(days=days, seconds=s), "h" in fmt)
        except OverflowError:
            return raw
    return str(int(n)) if n == int(n) and abs(n) < 1e15 else f"{n:.15g}"


def _text_of(element):
    text = "".join(t.text or "" for t in element.iter("t"))
    return re.sub(r"_x000([9ADad])_", lambda m: chr(int(m[1], 16)), text)


def _match(text, pattern):
    m = re.fullmatch(pattern, text)
    if not m:
        raise ValueError("Damaged cell position")
    return m


def _column(position):
    n = 0
    for letter in _match(position, r"([A-Z]{1,3})[0-9]{1,7}")[1]:
        n = n * 26 + ord(letter) - 64
    return n


def _cell(c, formats, shift):
    """Text; for a cell in the shared text table, its index (int)."""
    kind, raw = c.get("t", "n"), c.findtext("v") or ""
    if kind == "inlineStr":
        inner = c.find("is")
        return "" if inner is None else _text_of(inner)
    if not raw:
        return ""
    if kind == "s":
        return int(_match(raw.strip(), r"[0-9]{1,9}")[0])
    if kind == "b":
        return "FALSE" if raw.strip() == "0" else "TRUE"
    if kind == "d":
        try:
            return _moment(datetime.fromisoformat(raw), "T" in raw)
        except ValueError:
            return raw
    if kind != "n":
        return raw
    style = int(_match(c.get("s", "0"), r"[0-9]{1,9}")[0])
    return _number(raw, formats[style] if style < len(formats) else "", shift)


def _read_sheet(z, name, formats, shift):
    """({row: {column: value}}, cut)"""
    rows, state = {}, {"no": 0, "cut": False}

    def on_row(element):
        if element.tag == "sheetData":
            raise _Enough
        no = state["no"] = int(_match(element.get("r") or str(state["no"] + 1), r"[0-9]{1,7}")[0])
        if no > ROW_MAX:
            state["cut"] = True
            raise _Enough
        column, cells = 0, {}
        for c in element.iterfind("c"):
            column = _column(c.get("r")) if c.get("r") else column + 1
            value = _cell(c, formats, shift)
            if value == "":
                continue
            if column > COLUMN_MAX:
                state["cut"] = True
                break
            cells[column] = value
        if cells:
            rows[no] = cells

    _part(z, name, {"row", "sheetData"}, on_row)
    return rows, state["cut"]


def _read_table(z):
    links = {}
    _part(z, "xl/_rels/workbook.xml.rels", {"Relationship"}, lambda e: links.update(
        {e.get("Id"): (e.get("Type", "").rpartition("/")[2], posixpath.normpath(posixpath.join("/xl", e.get("Target", ""))).lstrip("/"))}))
    places = dict(links.values())
    sheets, book = [], {"shift": 0}

    def on_book(e):
        if e.tag == "workbookPr":
            book["shift"] = 1462 if e.get("date1904") in ("1", "true") else 0
        elif e.get("state", "visible") == "visible" and links[e.get("id")][0] == "worksheet":
            sheets.append((e.get("name", ""), links[e.get("id")][1]))

    _part(z, "xl/workbook.xml", {"workbookPr", "sheet"}, on_book)

    codes, formats = {}, []

    def on_style(e):
        if e.tag == "numFmts":
            codes.update({n.get("numFmtId"): _date_format(n.get("formatCode")) for n in e})
        else:
            for xf in e:
                no = xf.get("numFmtId", "0")
                formats.append(codes[no] if no in codes else _BUILT_IN_FORMATS.get(int(no) if no.isdecimal() else 0, ""))
            raise _Enough

    if "styles" in places:
        _part(z, places["styles"], {"numFmts", "cellXfs"}, on_style)

    read = [(name, *_read_sheet(z, part, formats, book["shift"])) for name, part in sheets[:SHEET_MAX]]
    needed = {v for _, rows, _ in read for cells in rows.values() for v in cells.values() if isinstance(v, int)}
    shared = {}
    if needed:
        counter, last = iter(range(10 ** 9)), max(needed)

        def on_shared(e):
            i = next(counter)
            if i in needed:
                shared[i] = _text_of(e)[:CELL_MAX + 1]
            if i == last:
                raise _Enough

        _part(z, places["sharedStrings"], {"si"}, on_shared)

    cut, left, out = len(sheets) > SHEET_MAX or any(c for *_, c in read), TEXT_MAX, []
    for name, rows, _ in read:
        width, table = max((max(cells) for cells in rows.values()), default=0), []
        for no in range(1, max(rows, default=0) + 1):
            row = [""] * width
            for column, v in rows.get(no, {}).items():
                v = shared[v] if isinstance(v, int) else v
                cut |= len(v) > CELL_MAX
                row[column - 1] = v[:CELL_MAX]
            left -= sum(map(len, row))
            if left < 0:  # tens of thousands of cells can refer to one shared text
                cut = True
                break
            table.append(row)
        out.append({"name": name, "rows": table})
    return {"kind": "table", "sheets": out, "cut": cut}


# ---- docx ----
def _format_kind(properties):
    """From a pPr element: "heading" | "bullet" | None."""
    if properties is None:
        return None
    level, num = properties.find("outlineLvl"), properties.find("numPr/numId")
    if level is not None and level.get("val", "9") != "9":
        return "heading"
    return "bullet" if num is not None and num.get("val") != "0" else None


def _read_document(z):
    styles = {}

    def on_style(e):
        # the style id depends on Word's language ("berschrift1", "Titre1"); the name "heading 1" is the same in all of them
        name, parent = e.find("name"), e.find("basedOn")
        name = "" if name is None else name.get("val", "").lower()
        kind = ("heading" if re.match(r"(?:heading \d|title$|subtitle$)", name) else
                "bullet" if re.match(r"list (?:bullet|number)", name) else _format_kind(e.find("pPr")))
        styles[e.get("styleId")] = kind, None if parent is None else parent.get("val")

    if "word/styles.xml" in z.namelist():
        _part(z, "word/styles.xml", {"style"}, on_style)

    def style_kind(style):
        for _ in range(12):  # basedOn can form a loop
            kind, style = styles.get(style, (None, None))
            if kind or not style:
                return kind
        return None

    paragraphs, state = [], {"left": TEXT_MAX, "cut": False}

    def on_paragraph(e):
        properties = e.find("pPr")
        style = None if properties is None else properties.find("pStyle")
        if properties is not None:
            e.remove(properties)  # a <tab> in there is a tab stop, not text
        text = "".join(p.text or "" if p.tag == "t" else {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}.get(p.tag, "")
                       for p in e.iter()).strip()
        if not text:
            return
        if len(paragraphs) >= PARAGRAPH_MAX or state["left"] <= 0:
            state["cut"] = True
            raise _Enough
        state["cut"] |= len(text) > state["left"]
        text = text[:state["left"]]
        state["left"] -= len(text)
        own, styled = _format_kind(properties), None if style is None else style_kind(style.get("val"))
        paragraphs.append({"kind": "heading" if "heading" in (own, styled) else own or styled or "text", "text": text})

    _part(z, "word/document.xml", {"p"}, on_paragraph)
    return {"kind": "document", "paragraphs": paragraphs, "cut": state["cut"]}
