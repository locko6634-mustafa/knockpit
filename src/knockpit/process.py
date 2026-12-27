"""Asks whether a process is alive; never touches it."""
import os

_GAP = 2 * 10_000_000  # 2 s in units of 100 ns


def _possible(pid):
    """Larger numbers would be cut to another process on Windows and raise an error elsewhere."""
    return isinstance(pid, int) and not isinstance(pid, bool) and 0 < pid < 2 ** 31


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _k32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    _QUERY, _SYNC, _DENIED, _RUNNING = 0x1000, 0x100000, 5, 0x102

    def alive(pid, started=None):
        """With `started`, another process that got the same number is not taken for it."""
        if not _possible(pid):
            return False
        h = _k32.OpenProcess(_QUERY | _SYNC, False, pid)
        if not h:
            return ctypes.get_last_error() == _DENIED
        try:
            if _k32.WaitForSingleObject(h, 0) != _RUNNING:
                return False
            z = [wintypes.FILETIME() for _ in range(4)]
            if str(started or "").isdigit() and _k32.GetProcessTimes(h, *map(ctypes.byref, z)):
                real = z[0].dwHighDateTime << 32 | z[0].dwLowDateTime
                return abs(real - int(started)) < _GAP
            return True
        finally:
            _k32.CloseHandle(h)
else:
    def alive(pid, started=None):
        if not _possible(pid):
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True
