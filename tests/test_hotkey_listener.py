"""Real Win32 round-trip: RegisterHotKey + SendInput. Uses F22-F24 combos
nobody has on a keyboard, so it can't clash with anything the user runs."""
import ctypes
import os
import sys
import threading
import time
import unittest
from ctypes import wintypes
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hotkey
from hotkey import HotkeyListener, HotkeyTaken

VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
KEYEVENTF_KEYUP = 0x2


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def press(*vks):
    seq = [(vk, 0) for vk in vks] + [(vk, KEYEVENTF_KEYUP) for vk in reversed(vks)]
    arr = (INPUT * len(seq))()
    for i, (vk, flags) in enumerate(seq):
        arr[i].type = 1
        arr[i].ki = KEYBDINPUT(vk, 0, flags, 0, 0)
    ctypes.windll.user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT))


class HotkeyListenerTest(unittest.TestCase):
    def setUp(self):
        self.listeners = []

    def tearDown(self):
        for l in self.listeners:
            l.stop()

    def listener(self, cb=lambda: None):
        l = HotkeyListener(cb)
        l.start()
        self.listeners.append(l)
        return l

    def test_registered_hotkey_fires_on_keypress(self):
        fired = threading.Event()
        l = self.listener(fired.set)
        l.set("Ctrl+Alt+Shift+F24")
        press(VK_CONTROL, VK_MENU, VK_SHIFT, 0x87)
        self.assertTrue(fired.wait(2), "hotkey callback never ran")

    def test_one_press_fires_once_though_both_paths_see_it(self):
        calls = []
        l = self.listener(lambda: calls.append(1))
        l.set("Ctrl+Alt+Shift+F24")
        press(VK_CONTROL, VK_MENU, VK_SHIFT, 0x87)
        time.sleep(0.5)
        self.assertEqual(calls, [1])

    def test_fires_when_a_game_swallows_wm_hotkey(self):
        # a focused game with RIDEV_NOHOTKEYS: registration succeeds, WM_HOTKEY never comes
        fired = threading.Event()
        with mock.patch.object(hotkey, "_register", lambda combo: True),                 mock.patch.object(hotkey, "_unregister", lambda: None):
            l = self.listener(fired.set)
            l.set("Ctrl+Alt+Shift+F21")
            press(VK_CONTROL, VK_MENU, VK_SHIFT, 0x84)
            self.assertTrue(fired.wait(2), "polling fallback never fired")

    def test_hotkey_taken_by_someone_else_raises(self):
        self.listener().set("Ctrl+Alt+Shift+F23")
        with self.assertRaises(HotkeyTaken):
            self.listener().set("Ctrl+Alt+Shift+F23")

    def test_rebinding_releases_the_old_combo(self):
        a = self.listener()
        a.set("Ctrl+Alt+Shift+F23")
        a.set("Ctrl+Alt+Shift+F22")
        self.listener().set("Ctrl+Alt+Shift+F23")   # must not raise

    def test_stop_releases_the_combo(self):
        a = self.listener()
        a.set("Ctrl+Alt+Shift+F22")
        a.stop()
        self.listener().set("Ctrl+Alt+Shift+F22")


if __name__ == "__main__":
    unittest.main()
