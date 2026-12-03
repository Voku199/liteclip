"""Real Win32 calls, no mocks. The clipboard test restores what was there."""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import unittest
import winreg
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import winutil

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32
u32.GetClipboardData.restype = ctypes.c_void_p
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]


def clipboard_files():
    u32.OpenClipboard(None)
    try:
        h = u32.GetClipboardData(15)
        if not h:
            return None
        n = shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
        out = []
        for i in range(n):
            buf = ctypes.create_unicode_buffer(1024)
            shell32.DragQueryFileW(h, i, buf, 1024)
            out.append(buf.value)
        return out
    finally:
        u32.CloseClipboard()


class WinutilTest(unittest.TestCase):
    def test_videos_folder_is_an_existing_absolute_dir(self):
        p = winutil.videos_folder()
        self.assertTrue(os.path.isabs(p) and os.path.isdir(p), p)

    def test_process_memory_reports_megabytes_for_a_live_process(self):
        mb = winutil.process_memory(os.getpid())
        self.assertGreater(mb, 5)
        self.assertLess(mb, 2000)
        self.assertIsNone(winutil.process_memory(999999))

    def test_foreground_app_names_the_focused_window_owner(self):
        title, exe = winutil.foreground_app()
        self.assertIsInstance(title, str)
        self.assertTrue(exe == "" or exe.lower().endswith(".exe"), exe)

    def test_files_land_on_clipboard_as_a_file_drop(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "Valorant 2026-10-28 18-41-03 ěšč.mp4")
            open(p, "wb").close()
            saved = winutil.get_clipboard_text()
            try:
                winutil.copy_files_to_clipboard([p])
                self.assertEqual(clipboard_files(), [p])
            finally:
                if saved is not None:
                    winutil.set_clipboard_text(saved)

    def test_single_instance_lock_is_exclusive(self):
        name = f"LiteClipTest-{os.getpid()}"
        first = winutil.single_instance(name)
        self.assertIsNotNone(first)
        code = f"import sys; sys.path.insert(0, {os.path.dirname(os.path.dirname(os.path.abspath(__file__)))!r}); " \
               f"import winutil; print(winutil.single_instance({name!r}) is None)"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, "True")

    def test_autostart_round_trip(self):
        name = "LiteClipTest"
        try:
            winutil.set_autostart(True, '"C:\\x\\pythonw.exe" "C:\\x\\app.py" --hidden', name=name)
            self.assertEqual(winutil.get_autostart(name=name), '"C:\\x\\pythonw.exe" "C:\\x\\app.py" --hidden')
            winutil.set_autostart(False, "", name=name)
            self.assertIsNone(winutil.get_autostart(name=name))
        finally:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, winutil.RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, name)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
