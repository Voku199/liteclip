import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clips import (game_label, clip_filename, parse_clip_name, unique_path,
                   list_clips, parse_segment_list, select_segments, discord_plan, safe_clip_path)


class GameLabelTest(unittest.TestCase):
    def test_known_executables_get_their_game_name(self):
        self.assertEqual(game_label("VALORANT  ", "VALORANT-Win64-Shipping.exe"), "Valorant")
        self.assertEqual(game_label("Counter-Strike 2", "cs2.exe"), "CS2")

    def test_minecraft_is_recognised_from_java_window_title(self):
        self.assertEqual(game_label("Minecraft* 1.21.11 - Multiplayer (3rd-party Server)", "javaw.exe"),
                         "Minecraft")

    def test_unknown_game_uses_cleaned_title(self):
        self.assertEqual(game_label("Hollow Knight: Silksong", "Hollow Knight Silksong.exe"),
                         "Hollow Knight Silksong")
        self.assertEqual(game_label("Some Game - Level 3", "game.exe"), "Some Game")

    def test_title_missing_falls_back_to_exe_then_generic(self):
        self.assertEqual(game_label("", "SomeGame.exe"), "SomeGame")
        self.assertEqual(game_label("", ""), "Clip")

    def test_desktop_is_named_plocha(self):
        self.assertEqual(game_label("Program Manager", "explorer.exe"), "Plocha")

    def test_long_title_is_cut(self):
        self.assertEqual(len(game_label("x" * 100, "a.exe")), 40)


class NamingTest(unittest.TestCase):
    def test_filename_has_game_and_timestamp(self):
        self.assertEqual(clip_filename("Valorant", datetime(2026, 10, 28, 18, 41, 3)),
                         "Valorant 2026-10-28 18-41-03.mp4")

    def test_parse_reads_game_and_time_back(self):
        self.assertEqual(parse_clip_name("Hollow Knight 2026-01-02 03-04-05.mp4"),
                         ("Hollow Knight", datetime(2026, 1, 2, 3, 4, 5)))

    def test_parse_rejects_foreign_files(self):
        self.assertIsNone(parse_clip_name("holiday.mp4"))

    def test_unique_path_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "A.mp4"), "wb").close()
            open(os.path.join(d, "A (2).mp4"), "wb").close()
            self.assertEqual(unique_path(d, "A.mp4"), os.path.join(d, "A (3).mp4"))
            self.assertEqual(unique_path(d, "B.mp4"), os.path.join(d, "B.mp4"))


class SafeClipPathTest(unittest.TestCase):
    def test_only_existing_mp4_directly_in_the_folder_is_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "a.mp4"), "wb").close()
            open(os.path.join(d, "a.txt"), "wb").close()
            os.mkdir(os.path.join(d, "sub"))
            open(os.path.join(d, "sub", "b.mp4"), "wb").close()
            self.assertEqual(safe_clip_path(d, "a.mp4"), os.path.join(d, "a.mp4"))
            for bad in ("../a.mp4", r"sub\b.mp4", "sub/b.mp4", "a.txt", "", "missing.mp4",
                        os.path.join(d, "a.mp4"), "..", None, 5):
                self.assertIsNone(safe_clip_path(d, bad), bad)


class ListClipsTest(unittest.TestCase):
    def test_lists_mp4s_newest_first_with_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            def make(name, size, mtime):
                p = os.path.join(d, name)
                with open(p, "wb") as f:
                    f.write(b"x" * size)
                os.utime(p, (mtime, mtime))
            make("CS2 2026-10-27 10-00-00.mp4", 5, 1000)
            make("own video.mp4", 7, 3000)
            make("notes.txt", 1, 9000)
            make("Valorant 2026-10-28 18-41-03.mp4", 3, 2000)
            os.mkdir(os.path.join(d, "sub.mp4"))
            got = list_clips(d)
        self.assertEqual([c["name"] for c in got],
                         ["Valorant 2026-10-28 18-41-03.mp4", "CS2 2026-10-27 10-00-00.mp4", "own video.mp4"])
        self.assertEqual(got[0]["game"], "Valorant")
        self.assertEqual(got[0]["time"], datetime(2026, 10, 28, 18, 41, 3).timestamp())
        self.assertEqual(got[0]["size"], 3)
        self.assertEqual(got[2]["game"], "own video")
        self.assertEqual(got[2]["time"], 3000)

    def test_missing_folder_is_empty(self):
        self.assertEqual(list_clips(r"C:\does\not\exist\liteclip"), [])


class SegmentListTest(unittest.TestCase):
    def test_parses_ffmpeg_csv_and_ignores_a_half_written_last_line(self):
        text = "seg_004.ts,4.721000,5.721000\nseg_005.ts,5.721000,6.721000\nseg_00"
        self.assertEqual(parse_segment_list(text),
                         [("seg_004.ts", 4.721, 5.721), ("seg_005.ts", 5.721, 6.721)])

    def test_garbage_lines_are_skipped(self):
        self.assertEqual(parse_segment_list("\nhello\nseg_1.ts,x,2\nseg_2.ts,1.0,2.0\n"),
                         [("seg_2.ts", 1.0, 2.0)])


class SelectSegmentsTest(unittest.TestCase):
    # segment i covers stream seconds [i-1, i)
    SEGS = [(f"s{i}.ts", float(i - 1), float(i)) for i in range(1, 41)]

    def test_takes_segments_overlapping_the_seconds_before_the_press(self):
        got = select_segments(self.SEGS, press=30.4, seconds=10)
        self.assertEqual(got, [f"s{i}.ts" for i in range(21, 32)])     # 20.0 .. 31.0

    def test_segment_ending_exactly_at_window_start_is_left_out(self):
        got = select_segments(self.SEGS, press=30.0, seconds=10)
        self.assertEqual(got, [f"s{i}.ts" for i in range(21, 31)])     # 20.0 .. 30.0

    def test_short_buffer_returns_what_exists_in_order(self):
        segs = [("b.ts", 1.0, 2.0), ("a.ts", 0.0, 1.0)]
        self.assertEqual(select_segments(segs, press=2.5, seconds=30), ["a.ts", "b.ts"])


class DiscordPlanTest(unittest.TestCase):
    MB = 1_000_000

    def test_small_clip_needs_no_compression(self):
        self.assertIsNone(discord_plan(8 * self.MB, 30, 1080, 60, limit_mb=10))

    def test_30s_clip_for_free_discord_goes_720p60(self):
        # 10 MB * 8 * 0.9 / 30 s = 2400 kbps total, minus 96 audio
        self.assertEqual(discord_plan(40 * self.MB, 30, 1080, 60, limit_mb=10),
                         {"video_kbps": 2304, "audio_kbps": 96, "height": 720, "fps": 60})

    def test_60s_clip_drops_to_540p30(self):
        self.assertEqual(discord_plan(80 * self.MB, 60, 1080, 60, limit_mb=10),
                         {"video_kbps": 1104, "audio_kbps": 96, "height": 540, "fps": 30})

    def test_very_tight_budget_uses_low_audio_and_360p(self):
        self.assertEqual(discord_plan(150 * self.MB, 120, 1080, 60, limit_mb=10),
                         {"video_kbps": 536, "audio_kbps": 64, "height": 360, "fps": 30})

    def test_nitro_keeps_full_quality_but_never_upscales(self):
        self.assertEqual(discord_plan(60 * self.MB, 30, 1080, 60, limit_mb=50),
                         {"video_kbps": 11904, "audio_kbps": 96, "height": 1080, "fps": 60})
        self.assertEqual(discord_plan(60 * self.MB, 30, 720, 30, limit_mb=50)["height"], 720)
        self.assertEqual(discord_plan(60 * self.MB, 30, 720, 30, limit_mb=50)["fps"], 30)

    def test_impossible_fit_raises(self):
        with self.assertRaises(ValueError):
            discord_plan(900 * self.MB, 1800, 1080, 60, limit_mb=10)


if __name__ == "__main__":
    unittest.main()
