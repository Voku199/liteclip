"""Core's compaction queue with a fake media.compact_clip (no ffmpeg, no recording)."""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core as core_mod

NAME = "Valorant 2026-12-08 18-41-03.mp4"


class CompactQueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, "clips")
        os.makedirs(self.folder)
        self.core = core_mod.Core(cfg_path=os.path.join(tmp.name, "settings.json"),
                                  data_dir=os.path.join(tmp.name, "data"))
        self.core.cfg["folder"] = self.folder
        self.core.env = {"ffmpeg": "ffmpeg.exe", "encoder": "h264_nvenc"}
        self.path = os.path.join(self.folder, NAME)
        with open(self.path, "wb") as f:
            f.write(b"\1" * 1000)

        self.order = []
        self.gate = threading.Event()
        self.compact_result = True

        def compact(ff, encoder, path, limit_mb):
            self.order.append(("compact-start", ff, encoder, path, limit_mb))
            self.assertTrue(self.gate.wait(5))
            self.order.append("compact-end")
            if isinstance(self.compact_result, Exception):
                raise self.compact_result
            return self.compact_result

        for target, fn in [("media.compact_clip", compact),
                           ("media.prepare_for_discord",
                            lambda ff, enc, src, mb, cache: self.order.append("discord") or (src, False)),
                           ("winutil.copy_files_to_clipboard", lambda paths: None),
                           ("winutil.open_path", lambda p: self.order.append("open")),
                           ("winutil.recycle", lambda p: self.order.append("delete")),
                           ("winutil.play_sound", lambda p: None),
                           ("winutil.foreground_app", lambda: ("VALORANT  ", "VALORANT-Win64-Shipping.exe"))]:
            p = mock.patch(target, fn)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.gate.set)                   # never leave the worker hanging

    def call_in_thread(self, fn, *args):
        t = threading.Thread(target=fn, args=args, daemon=True)
        t.start()
        return t

    def wait_until(self, cond, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_discord_waits_until_the_clip_is_compacted(self):
        self.core._queue_compact(self.path)
        self.assertTrue(self.wait_until(lambda: self.order))
        t = self.call_in_thread(self.core.discord, NAME)
        t.join(0.3)
        self.assertTrue(t.is_alive(), "→ Discord must wait for the small file")
        self.gate.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.order[1:], ["compact-end", "discord"])

    def test_open_and_delete_wait_too(self):
        self.core._queue_compact(self.path)
        self.assertTrue(self.wait_until(lambda: self.order))
        opener = self.call_in_thread(self.core.open_clip, NAME)
        opener.join(0.2)
        self.assertTrue(opener.is_alive())
        self.gate.set()
        opener.join(5)
        self.core.delete(NAME)
        self.assertEqual(self.order[1:], ["compact-end", "open", "delete"])

    def test_clip_not_being_compacted_goes_straight_to_discord(self):
        self.core.discord(NAME)
        self.assertEqual(self.order, ["discord"])

    def test_budget_and_encoder_come_from_settings_and_env(self):
        self.core.cfg["discord_mb"] = 50
        self.gate.set()
        self.core._queue_compact(self.path)
        self.assertTrue(self.wait_until(lambda: "compact-end" in self.order))
        self.assertEqual(self.order[0], ("compact-start", "ffmpeg.exe", "h264_nvenc", self.path, 50))

    def test_state_lists_clips_being_compacted_and_success_is_announced(self):
        self.core._queue_compact(self.path)
        self.assertEqual(self.core.state()["compacting"], [NAME])
        self.gate.set()
        self.assertTrue(self.wait_until(lambda: self.core.state()["event"].get("kind") == "compacted"))
        self.assertEqual(self.core.state()["compacting"], [])
        self.assertEqual(self.core.state()["event"]["name"], NAME)

    def test_failed_compaction_still_lets_discord_through(self):
        self.compact_result = RuntimeError("boom")
        self.core._queue_compact(self.path)
        with self.assertLogs("core", "ERROR"):
            self.gate.set()
            self.assertTrue(self.wait_until(lambda: not self.core.state()["compacting"]))
        self.core.discord(NAME)
        self.assertEqual(self.order[-1], "discord")
        self.assertNotEqual(self.core.state()["event"].get("kind"), "compacted")

    def test_clips_are_compacted_one_at_a_time_in_order(self):
        other = os.path.join(self.folder, "CS2 2026-12-08 19-00-00.mp4")
        open(other, "wb").close()
        self.core._queue_compact(self.path)
        self.core._queue_compact(other)
        self.assertTrue(self.wait_until(lambda: self.order))
        time.sleep(0.1)
        self.assertEqual(len(self.order), 1)                 # second one waits for the first
        self.gate.set()
        self.assertTrue(self.wait_until(lambda: self.order.count("compact-end") == 2))
        self.assertEqual([o[3] for o in self.order if isinstance(o, tuple)], [self.path, other])

    def test_compact_off_keeps_the_original(self):
        self.core.cfg["compact"] = False
        self.core._queue_compact(self.path)
        self.assertEqual(self.core.state()["compacting"], [])
        time.sleep(0.05)
        self.assertEqual(self.order, [])

    def test_saving_a_clip_queues_it(self):
        recorder = mock.Mock()
        recorder.save.side_effect = lambda press, seconds, out: open(out, "wb").close()
        recorder.status.return_value = {"state": "recording", "error": None}
        recorder.pids.return_value = []
        self.core.recorder = recorder
        self.core._save(time.time())
        self.assertEqual(self.core.state()["event"]["kind"], "saved")
        self.assertTrue(self.wait_until(lambda: self.order))
        saved = recorder.save.call_args[0][2]
        self.assertEqual(self.order[0][3], saved)
        self.assertTrue(os.path.basename(saved).startswith("Valorant "))


if __name__ == "__main__":
    unittest.main()
