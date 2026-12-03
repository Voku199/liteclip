"""Real ffmpeg runs on a generated noisy clip (hard to compress on purpose)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ffcmd
import media

FOUND = ffcmd.find_ffmpeg()


@unittest.skipUnless(FOUND, "no ffmpeg")
class MediaLiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ff, caps = FOUND
        cls.encoder = ffcmd.pick_encoder(cls.ff, caps)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "Valorant 2026-10-28 18-41-03.mp4")
        subprocess.run([cls.ff, "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=60:d=4,noise=alls=40:allf=t",
                        "-f", "lavfi", "-i", "sine=f=440:d=4",
                        "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "12M", "-c:a", "aac", cls.src],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_big_clip_is_squeezed_under_the_limit(self):
        cache = os.path.join(self.tmp.name, "discord")
        self.assertGreater(os.path.getsize(self.src), 1_000_000)
        out, compressed = media.prepare_for_discord(self.ff, self.encoder, self.src, 1, cache)
        self.assertTrue(compressed)
        self.assertLessEqual(os.path.getsize(out), 1_000_000)
        info = ffcmd.media_info(self.ff, out)
        self.assertLessEqual(info["height"], 720)
        self.assertAlmostEqual(info["duration"], 4, delta=0.3)

    def test_second_request_reuses_the_cached_file(self):
        cache = os.path.join(self.tmp.name, "discord2")
        first, _ = media.prepare_for_discord(self.ff, self.encoder, self.src, 1, cache)
        stamp = os.path.getmtime(first)
        time.sleep(0.05)
        second, _ = media.prepare_for_discord(self.ff, self.encoder, self.src, 1, cache)
        self.assertEqual((second, os.path.getmtime(second)), (first, stamp))

    def test_clip_that_already_fits_is_used_as_is(self):
        out, compressed = media.prepare_for_discord(self.ff, self.encoder, self.src, 500,
                                                    os.path.join(self.tmp.name, "d3"))
        self.assertEqual((out, compressed), (self.src, False))

    def test_thumbnail_is_a_small_jpeg_and_cached(self):
        cache = os.path.join(self.tmp.name, "thumbs")
        p = media.make_thumb(self.ff, self.src, cache)
        with open(p, "rb") as f:
            self.assertEqual(f.read(2), b"\xff\xd8")
        self.assertLess(os.path.getsize(p), 60_000)
        self.assertEqual(media.make_thumb(self.ff, self.src, cache), p)

    def test_thumbnail_of_broken_file_raises_lookup_error(self):
        bad = os.path.join(self.tmp.name, "broken.mp4")
        with open(bad, "wb") as f:
            f.write(b"not a video")
        with self.assertRaises(LookupError):
            media.make_thumb(self.ff, bad, os.path.join(self.tmp.name, "thumbs"))


if __name__ == "__main__":
    unittest.main()
