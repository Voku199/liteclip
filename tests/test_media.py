"""media.compact_clip without ffmpeg: the encoder is faked, file handling is real."""
import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import media

INFO = {"duration": 30.0, "height": 1080, "fps": 60, "width": 1920}
BIG = 35_000_000


def fake_encoder(sizes, calls=None):
    """_run stand-in: writes the output file with the next size from `sizes`
    (None = ffmpeg failed)."""
    sizes = list(sizes)

    def run(cmd, timeout):
        if calls is not None:
            calls.append(cmd)
        n = sizes.pop(0)
        if n is None:
            return SimpleNamespace(returncode=1)
        with open(cmd[-1], "wb") as f:
            f.write(b"\0" * n)
        return SimpleNamespace(returncode=0)
    return run


class CompactClipTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clip = os.path.join(self.tmp.name, "Valorant 2026-12-08 18-41-03.mp4")
        with open(self.clip, "wb") as f:
            f.write(b"\1" * BIG)
        for p in (mock.patch("ffcmd.media_info", return_value=INFO), mock.patch.object(media, "log")):
            p.start()
            self.addCleanup(p.stop)

    def files(self):
        return sorted(os.listdir(self.tmp.name))

    def compact(self, sizes, limit_mb=10, delays=(), calls=None):
        with mock.patch("media._run", fake_encoder(sizes, calls)):
            return media.compact_clip("ffmpeg", "h264_nvenc", self.clip, limit_mb, delays=delays)

    def test_big_clip_is_replaced_by_the_small_one(self):
        calls = []
        self.assertTrue(self.compact([8_000_000], calls=calls))
        self.assertEqual(os.path.getsize(self.clip), 8_000_000)
        self.assertEqual(self.files(), [os.path.basename(self.clip)])
        cmd = calls[0]
        self.assertEqual(cmd[-3:], ["-f", "mp4", self.clip + ".part"])
        self.assertIn("h264_nvenc", cmd)

    def test_budget_is_the_discord_one_capped_at_10_mb(self):
        for limit_mb in (10, 50, 500):
            calls = []
            with mock.patch("media._run", fake_encoder([None, None], calls)):
                media.compact_clip("ffmpeg", "h264_nvenc", self.clip, limit_mb, delays=())
            rate = calls[0][calls[0].index("-b:v") + 1]
            self.assertEqual(rate, "2304k", limit_mb)            # 10 MB over 30 s, minus audio

    def test_gpu_failure_falls_back_to_cpu(self):
        calls = []
        self.assertTrue(self.compact([None, 8_000_000], calls=calls))
        self.assertEqual([c[c.index("-c:v") + 1] for c in calls], ["h264_nvenc", "libx264"])

    def test_overshoot_retries_with_less_bitrate(self):
        self.assertTrue(self.compact([11_000_000, 9_000_000]))
        self.assertEqual(os.path.getsize(self.clip), 9_000_000)

    def test_encoder_failure_keeps_the_original(self):
        self.assertFalse(self.compact([None, None]))
        self.assertEqual(os.path.getsize(self.clip), BIG)
        self.assertEqual(self.files(), [os.path.basename(self.clip)])

    def test_never_fitting_keeps_the_original(self):
        self.assertFalse(self.compact([11_000_000] * 6))
        self.assertEqual(os.path.getsize(self.clip), BIG)
        self.assertEqual(self.files(), [os.path.basename(self.clip)])

    def test_clip_that_already_fits_is_left_alone(self):
        with open(self.clip, "wb") as f:
            f.write(b"\1" * 5_000_000)
        calls = []
        self.assertFalse(self.compact([], calls=calls))
        self.assertEqual(calls, [])

    def test_unreadable_clip_is_left_alone(self):
        with mock.patch("ffcmd.media_info", return_value=None):
            self.assertFalse(self.compact([]))
        self.assertEqual(os.path.getsize(self.clip), BIG)

    @unittest.skipUnless(os.name == "nt", "Windows locks open files")
    def test_locked_clip_is_replaced_once_the_player_lets_go(self):
        held = open(self.clip, "rb")                     # like a player: no FILE_SHARE_DELETE
        threading.Timer(0.3, held.close).start()
        self.assertTrue(self.compact([8_000_000], delays=(0.1,) * 20))
        self.assertEqual(os.path.getsize(self.clip), 8_000_000)
        self.assertEqual(self.files(), [os.path.basename(self.clip)])

    @unittest.skipUnless(os.name == "nt", "Windows locks open files")
    def test_clip_locked_for_good_keeps_the_original(self):
        with open(self.clip, "rb"):
            start = time.monotonic()
            self.assertFalse(self.compact([8_000_000], delays=(0.05,) * 4))
            self.assertGreaterEqual(time.monotonic() - start, 0.19)
        self.assertEqual(os.path.getsize(self.clip), BIG)
        self.assertEqual(self.files(), [os.path.basename(self.clip)])

    def test_clip_deleted_meanwhile_is_not_brought_back(self):
        def run(cmd, timeout):
            os.remove(self.clip)
            with open(cmd[-1], "wb") as f:
                f.write(b"\0" * 8_000_000)
            return SimpleNamespace(returncode=0)
        with mock.patch("media._run", run):
            self.assertFalse(media.compact_clip("ffmpeg", "h264_nvenc", self.clip, 10, delays=()))
        self.assertEqual(self.files(), [])

    def test_retries_last_about_two_minutes(self):
        self.assertTrue(100 <= sum(media.REPLACE_DELAYS) <= 150)

    def test_clean_parts_removes_only_leftovers(self):
        for name in ("a.mp4.part", "b.mp4", "notes.part"):
            open(os.path.join(self.tmp.name, name), "wb").close()
        media.clean_parts(self.tmp.name)
        self.assertEqual(self.files(), sorted([os.path.basename(self.clip), "b.mp4", "notes.part"]))
        media.clean_parts(os.path.join(self.tmp.name, "missing"))


if __name__ == "__main__":
    unittest.main()
