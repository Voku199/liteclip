import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

FOLDER = r"C:\Clips"


def clean(**raw):
    return config.sanitize(raw, default_folder=FOLDER)


class SanitizeTest(unittest.TestCase):
    def test_empty_input_gives_defaults(self):
        c = clean()
        self.assertEqual((c["hotkey"], c["clip_seconds"], c["quality"], c["fps"], c["resolution"],
                          c["monitor"], c["mic"], c["discord_mb"], c["folder"], c["autostart"]),
                         ("F8", 30, "normal", 60, "1080", 0, False, 10, FOLDER, False))

    def test_compact_saving_is_on_by_default(self):
        self.assertIs(clean()["compact"], True)

    def test_compact_can_be_turned_off_but_only_with_a_bool(self):
        self.assertIs(clean(compact=False)["compact"], False)
        self.assertIs(clean(compact=0)["compact"], True)
        self.assertIs(clean(compact="no")["compact"], True)

    def test_auto_clip_is_on_by_default_and_only_takes_a_bool(self):
        self.assertIs(clean()["auto_clip"], True)
        self.assertIs(clean(auto_clip=False)["auto_clip"], False)
        self.assertIs(clean(auto_clip="off")["auto_clip"], True)

    def test_unknown_keys_are_dropped(self):
        self.assertNotIn("evil", clean(evil=1))

    def test_valid_choices_are_kept(self):
        c = clean(clip_seconds=60, quality="high", fps=30, resolution="native", monitor=2,
                  mic=True, mic_device="Mikrofon (HyperX)", discord_mb=500, autostart=True)
        self.assertEqual((c["clip_seconds"], c["quality"], c["fps"], c["resolution"], c["monitor"],
                          c["mic"], c["mic_device"], c["discord_mb"], c["autostart"]),
                         (60, "high", 30, "native", 2, True, "Mikrofon (HyperX)", 500, True))

    def test_out_of_range_values_fall_back(self):
        c = clean(clip_seconds=45, quality="ultra", fps=144, resolution="4k", monitor=-1,
                  discord_mb=25, mic="yes", autostart=1)
        self.assertEqual((c["clip_seconds"], c["quality"], c["fps"], c["resolution"], c["monitor"],
                          c["discord_mb"], c["mic"], c["autostart"]),
                         (30, "normal", 60, "1080", 0, 10, False, False))

    def test_wrong_types_fall_back(self):
        c = clean(clip_seconds="lots", monitor="x", mic_device=5, folder=7)
        self.assertEqual((c["clip_seconds"], c["monitor"], c["mic_device"], c["folder"]), (30, 0, "", FOLDER))

    def test_bool_is_not_accepted_as_a_number(self):
        self.assertEqual(clean(monitor=True)["monitor"], 0)

    def test_hotkey_is_normalised_or_reset(self):
        self.assertEqual(clean(hotkey="alt+f10")["hotkey"], "Alt+F10")
        self.assertEqual(clean(hotkey="K")["hotkey"], "F8")

    def test_relative_folder_is_rejected(self):
        self.assertEqual(clean(folder="clips")["folder"], FOLDER)
        self.assertEqual(clean(folder=r"D:\Hry\Clipy")["folder"], r"D:\Hry\Clipy")


class LoadSaveTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub", "settings.json")
            cfg = clean(clip_seconds=120, hotkey="Ctrl+F9")
            config.save(p, cfg)
            self.assertEqual(config.load(p, default_folder=FOLDER), cfg)

    def test_missing_or_corrupt_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            self.assertEqual(config.load(p, default_folder=FOLDER), clean())
            with open(p, "w") as f:
                f.write("{nope")
            self.assertEqual(config.load(p, default_folder=FOLDER), clean())
            with open(p, "w") as f:
                json.dump([1, 2], f)
            self.assertEqual(config.load(p, default_folder=FOLDER), clean())


if __name__ == "__main__":
    unittest.main()
