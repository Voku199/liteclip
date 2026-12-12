"""Core's automatic clips with a fake recorder (no ffmpeg, no game)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core as core_mod


def gsi(kills, token, round_kills=1):
    return {"auth": {"token": token}, "provider": {"steamid": "765"}, "map": {"phase": "live"},
            "player": {"steamid": "765", "state": {"round_kills": round_kills}, "match_stats": {"kills": kills}}}


class AutoClipTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, "clips")
        self.core = core_mod.Core(cfg_path=os.path.join(tmp.name, "settings.json"),
                                  data_dir=os.path.join(tmp.name, "data"))
        os.makedirs(self.core.data_dir)
        self.core.cfg.update(folder=self.folder, compact=False, clip_seconds=30)
        self.core.gsi_token = self.core._load_gsi_token()
        self.recorder = mock.Mock()
        self.recorder.save.side_effect = lambda press, seconds, out: open(out, "wb").close()
        self.recorder.status.return_value = {"state": "recording", "error": None}
        self.recorder.pids.return_value = []
        self.core.recorder = self.recorder
        for target, fn in [("winutil.play_sound", lambda p: None),
                           ("winutil.foreground_app", lambda: ("Discord", "Discord.exe"))]:
            p = mock.patch(target, fn)
            p.start()
            self.addCleanup(p.stop)

    def saved(self):
        return sorted(os.listdir(self.folder)) if os.path.isdir(self.folder) else []

    def test_kill_saves_a_named_clip_a_few_seconds_later(self):
        self.core.auto_hit("League of Legends", "Kill", now=1000.0)
        self.assertFalse(self.core.auto_tick(now=1001.0))
        self.assertTrue(self.core.auto_tick(now=1000.0 + core_mod.AUTO_POST))
        press, seconds, out = self.recorder.save.call_args[0]
        self.assertEqual((press, seconds), (1000.0 + core_mod.AUTO_POST, 30))
        self.assertTrue(os.path.basename(out).startswith("League of Legends – Kill "))
        self.assertEqual(self.core.state()["event"]["kind"], "saved")
        self.assertIn("Auto clip", self.core.state()["event"]["text"])
        self.assertFalse(self.core.saving)

    def test_nothing_happens_when_off_or_paused(self):
        self.core.cfg["auto_clip"] = False
        self.core.auto_hit("CS2", "Kill", now=1000.0)
        self.core.cfg["auto_clip"], self.core.paused = True, True
        self.core.auto_hit("CS2", "Kill", now=1000.0)
        self.assertFalse(self.core.auto_tick(now=2000.0))
        self.recorder.save.assert_not_called()

    def test_waits_for_a_manual_clip_in_progress(self):
        self.core.auto_hit("CS2", "Kill", now=1000.0)
        self.core.saving = True
        self.assertFalse(self.core.auto_tick(now=1010.0))
        self.core.saving = False
        self.assertTrue(self.core.auto_tick(now=1010.0))

    def test_cs2_state_with_the_right_token_clips(self):
        token = self.core.gsi_token
        self.assertTrue(self.core.cs2_gsi(gsi(3, token)))
        self.assertTrue(self.core.cs2_gsi(gsi(5, token, round_kills=3)))
        self.assertTrue(self.core.auto_tick(now=1e12))
        self.assertTrue(self.saved()[0].startswith("CS2 – 3K "))

    def test_cs2_state_with_a_wrong_token_is_dropped(self):
        self.assertFalse(self.core.cs2_gsi(gsi(3, "nope")))
        self.assertFalse(self.core.cs2_gsi({"auth": "x"}))
        self.assertFalse(self.core.cs2_gsi([]))

    def test_gsi_token_survives_a_restart(self):
        again = core_mod.Core(cfg_path=self.core.cfg_path, data_dir=self.core.data_dir)
        self.assertEqual(again._load_gsi_token(), self.core.gsi_token)

    def test_clip_length_limits_how_long_a_spree_is_collected(self):
        self.core.cfg["clip_seconds"] = 15
        for t in (1000.0, 1005.0, 1010.0):
            self.core.auto_hit("CS2", "Kill", now=t)
        self.assertTrue(self.core.auto_tick(now=1000.0 + 15 - core_mod.AUTO_LEAD))
        self.assertEqual(self.recorder.save.call_args[0][0], 1000.0 + 15 - core_mod.AUTO_LEAD)


if __name__ == "__main__":
    unittest.main()
