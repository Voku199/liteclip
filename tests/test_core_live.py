"""End to end: a real Core records the desktop, saves through the HTTP API,
prepares Discord copies, pauses and quits. Uses its own temp folders and an
F21 hotkey so it never touches the user's real setup. ~40 s."""
import http.client
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import ffcmd
import winutil
from core import Core

FOUND = ffcmd.find_ffmpeg()


def wait_for(cond, timeout, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


@unittest.skipUnless(FOUND, "no ffmpeg")
class CoreLiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clips = os.path.join(self.tmp.name, "clips")
        cfg_path = os.path.join(self.tmp.name, "settings.json")
        config.save(cfg_path, config.sanitize({"hotkey": "Ctrl+Alt+Shift+F21", "clip_seconds": 15, "fps": 30,
                                               "resolution": "720", "quality": "eco"}, self.clips))
        self.core = Core(cfg_path=cfg_path, data_dir=os.path.join(self.tmp.name, "data"), port=0)
        self.core.start(show_ui=False)
        self.assertEqual(wait_for(lambda: self.core.state()["state"] == "recording", 60), True,
                         self.core.state())

    def tearDown(self):
        self.core.quit()
        self.tmp.cleanup()

    def api(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.core.server.port, timeout=30)
        c.request(method, path, body=json.dumps(body or {}).encode() if method == "POST" else None,
                  headers={"X-Token": self.core.token, "Host": f"127.0.0.1:{self.core.server.port}"})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"null")
        c.close()
        return out

    def test_save_list_share_pause_and_settings(self):
        time.sleep(4)
        self.assertEqual(self.api("POST", "/api/save")[0], 200)
        clips = wait_for(lambda: self.api("GET", "/api/clips")[1], 15)
        self.assertEqual(len(clips), 1, self.core.state())
        name = clips[0]["name"]
        self.assertTrue(os.path.isfile(os.path.join(self.clips, name)))
        self.assertEqual(self.core.state()["event"]["kind"], "saved")

        saved = winutil.get_clipboard_text()
        try:
            status, body = self.api("POST", "/api/discord", {"name": name})
            self.assertEqual((status, body["ok"], body["compressed"]), (200, True, False))
        finally:
            if saved is not None:
                winutil.set_clipboard_text(saved)

        self.assertTrue(os.path.isfile(self.core.thumb(name)))
        self.assertEqual(self.api("POST", "/api/discord", {"name": "../../x.mp4"})[0], 400)

        status, body = self.api("POST", "/api/settings", {"hotkey": "K"})
        self.assertEqual(status, 400)
        self.assertIn("error", body)

        status, body = self.api("POST", "/api/settings", {"discord_mb": 50})
        self.assertEqual((status, body["discord_mb"]), (200, 50))
        self.assertEqual(config.load(self.core.cfg_path, self.clips)["discord_mb"], 50)

        self.assertEqual(self.api("POST", "/api/pause", {"paused": True})[0], 200)
        self.assertEqual(self.core.state()["state"], "paused")
        self.assertEqual(self.core.recorder.pids(), [])
        self.api("POST", "/api/pause", {"paused": False})
        self.assertTrue(wait_for(lambda: self.core.state()["state"] == "recording", 10))

        mem = self.core.state()["memory"]
        self.assertGreater(mem["core"], 0)
        self.assertGreater(mem["ffmpeg"], 0)


if __name__ == "__main__":
    unittest.main()
