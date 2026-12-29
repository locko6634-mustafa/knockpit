import os
import subprocess
import sys
import time
import unittest

import helpers  # noqa: F401  (path setup)
from knockpit.process import alive, started


class AliveTest(unittest.TestCase):
    def test_living_and_dead(self):
        self.assertTrue(alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", ""])
        p.wait()
        self.assertFalse(alive(p.pid))

    def test_not_a_process_number(self):
        for bad in (None, 0, -1, "5", True, 5.0, 2 ** 32 + os.getpid(), 10 ** 30):
            with self.subTest(bad):
                self.assertFalse(alive(bad))

    def test_unreadable_start_time_does_not_matter(self):
        for started in (None, "", "yesterday", {}):
            self.assertTrue(alive(os.getpid(), started))

    @unittest.skipUnless(os.name == "nt", "the start time of a process is only compared on Windows")
    def test_another_process_with_the_same_number(self):
        self.assertFalse(alive(os.getpid(), "134428342770162220"))

    @unittest.skipUnless(os.name == "nt", "the start time of a process is only compared on Windows")
    def test_the_right_start_time(self):
        import ctypes
        from ctypes import wintypes
        z = [wintypes.FILETIME() for _ in range(4)]
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
        self.assertTrue(k.GetProcessTimes(k.GetCurrentProcess(), *map(ctypes.byref, z)))
        self.assertTrue(alive(os.getpid(), str(z[0].dwHighDateTime << 32 | z[0].dwLowDateTime)))

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux tells it cheaply")
    def test_started(self):
        p = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.assertAlmostEqual(started(p.pid), time.time(), delta=5)
        self.assertIsNone(started(2 ** 30))


if __name__ == "__main__":
    unittest.main()
