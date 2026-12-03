"""Live recording against the real desktop, GPU and sound card (~20 s).
Skipped when no ffmpeg with ddagrab is installed."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ffcmd
from recorder import Recorder, RecorderError

FOUND = ffcmd.find_ffmpeg()


def streams(ff, path):
    err = subprocess.run([ff, "-hide_banner", "-i", path], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stderr
    return [kind for kind in ("Video", "Audio") if f": {kind}:" in err]


@unittest.skipUnless(FOUND, "no ffmpeg with ddagrab")
class RecorderLiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ff, caps = FOUND
        cls.encoder = ffcmd.pick_encoder(cls.ff, caps)
        cls.scale_ok = caps["scale_d3d11"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.buf = os.path.join(self.tmp.name, "buffer")
        self.rec = Recorder(self.ff, self.encoder, self.buf)

    def tearDown(self):
        self.rec.stop()
        self.tmp.cleanup()

    def start(self, seconds=10):
        self.rec.start(monitor=0, fps=30, scale=(1280, 720) if self.scale_ok else None, quality="eco",
                       seconds=seconds, mic=False, mic_device="")

    def test_saved_clip_covers_the_seconds_before_the_press_with_video_and_audio(self):
        self.start()
        time.sleep(6)
        out = self.rec.save(time.time(), 3, os.path.join(self.tmp.name, "clip.mp4"))
        info = ffcmd.media_info(self.ff, out)
        self.assertAlmostEqual(info["duration"], 3.5, delta=1.0)
        if self.scale_ok:
            self.assertEqual((info["width"], info["height"]), (1280, 720))
        self.assertEqual(streams(self.ff, out), ["Video", "Audio"])
        self.assertEqual(self.rec.status()["state"], "recording")

    def test_buffer_never_grows_past_the_wrap(self):
        self.start(seconds=2)            # wrap = 12 segments
        time.sleep(16)
        segs = [f for f in os.listdir(self.buf) if f.endswith(".ts")]
        self.assertLessEqual(len(segs), 12)
        self.assertGreaterEqual(len(segs), 10)

    def test_save_while_stopped_raises(self):
        with self.assertRaises(RecorderError):
            self.rec.save(time.time(), 3, os.path.join(self.tmp.name, "x.mp4"))

    def test_stop_ends_ffmpeg_and_frees_the_pipe_names(self):
        self.start()
        time.sleep(2)
        pids = self.rec.pids()
        self.assertEqual(len(pids), 1)
        self.rec.stop()
        self.assertEqual(self.rec.pids(), [])
        alive = subprocess.run(["tasklist", "/FI", f"PID eq {pids[0]}", "/NH"], capture_output=True,
                               text=True).stdout
        self.assertNotIn("ffmpeg", alive.lower())
        self.start()                     # same pipe names again must work
        time.sleep(3)
        self.assertEqual(self.rec.status()["state"], "recording")


if __name__ == "__main__":
    unittest.main()
