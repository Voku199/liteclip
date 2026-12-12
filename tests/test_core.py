import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import needs_restart

BASE = {"hotkey": "F8", "clip_seconds": 30, "quality": "normal", "fps": 60, "resolution": "1080", "monitor": 0,
        "mic": False, "mic_device": "", "discord_mb": 10, "compact": True, "auto_clip": True, "folder": r"C:\c", "autostart": False,
        "ffmpeg": ""}


class NeedsRestartTest(unittest.TestCase):
    def test_capture_settings_restart_the_recorder(self):
        for key, value in [("clip_seconds", 60), ("quality", "high"), ("fps", 30), ("resolution", "720"),
                           ("monitor", 1), ("mic", True), ("ffmpeg", r"C:\f.exe")]:
            self.assertTrue(needs_restart(BASE, dict(BASE, **{key: value})), key)

    def test_other_settings_keep_the_buffer(self):
        for key, value in [("hotkey", "F9"), ("discord_mb", 50), ("folder", r"D:\x"), ("autostart", True),
                           ("compact", False), ("auto_clip", False)]:
            self.assertFalse(needs_restart(BASE, dict(BASE, **{key: value})), key)

    def test_mic_device_only_matters_with_mic_on(self):
        self.assertFalse(needs_restart(BASE, dict(BASE, mic_device="X")))
        mic_on = dict(BASE, mic=True)
        self.assertTrue(needs_restart(mic_on, dict(mic_on, mic_device="X")))


if __name__ == "__main__":
    unittest.main()
