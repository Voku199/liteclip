"""Automatic clips: game events -> highlight labels -> one clip per burst."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import autoclip
from autoclip import Burst, Cs2Tracker, LolWatcher, lol_highlights, same_player

ME = "Vojta#EUNE"


def kill(eid, killer, victim="Enemy"):
    return {"EventID": eid, "EventName": "ChampionKill", "EventTime": eid * 10.0,
            "KillerName": killer, "VictimName": victim, "Assisters": []}


class LolHighlightsTest(unittest.TestCase):
    def test_same_player_ignores_tag_and_case(self):
        self.assertTrue(same_player("Vojta#EUNE", "vojta"))
        self.assertTrue(same_player("Vojta", "VOJTA#eune"))
        self.assertFalse(same_player("Vojta", "Vojtik"))
        self.assertFalse(same_player("", ""))

    def test_only_my_new_kills_count(self):
        events = [{"EventID": 0, "EventName": "GameStart", "EventTime": 0.0},
                  kill(1, "Vojta"), kill(2, "Someone"), kill(3, "Vojta")]
        self.assertEqual(lol_highlights(events, ME, after_id=1), (["Kill"], 3))

    def test_multikill_and_ace_are_labelled(self):
        events = [kill(5, "Vojta"),
                  {"EventID": 6, "EventName": "Multikill", "KillerName": "Vojta", "KillStreak": 3},
                  {"EventID": 7, "EventName": "Multikill", "KillerName": "Other", "KillStreak": 5},
                  {"EventID": 8, "EventName": "Ace", "Acer": "Vojta", "AcingTeam": "ORDER"},
                  {"EventID": 9, "EventName": "Multikill", "KillerName": "Vojta", "KillStreak": 5}]
        self.assertEqual(lol_highlights(events, ME, after_id=4),
                         (["Kill", "Triple kill", "Ace", "Pentakill"], 9))

    def test_minion_or_turret_kills_on_me_dont_count(self):
        events = [kill(1, "Turret_T2_L_03_A", victim="Vojta"), kill(2, "SRU_Baron")]
        self.assertEqual(lol_highlights(events, ME, after_id=0), ([], 2))

    def test_garbage_is_ignored(self):
        self.assertEqual(lol_highlights([None, {"EventID": "x"}, kill(4, "Vojta")], ME, 0), (["Kill"], 4))


class FakeLol:
    """Stands in for https://127.0.0.1:2999; raises OSError while no game runs."""

    def __init__(self):
        self.events, self.running = [], False

    def __call__(self, path):
        if not self.running:
            raise OSError("refused")
        if path.endswith("activeplayername"):
            return ME
        return {"Events": list(self.events)}


class LolWatcherTest(unittest.TestCase):
    def setUp(self):
        self.hits, self.game = [], FakeLol()
        self.w = LolWatcher(lambda label: self.hits.append(label), fetch=self.game)

    def test_kills_from_before_we_connected_are_skipped(self):
        self.game.running = True
        self.game.events = [kill(1, "Vojta"), kill(2, "Vojta")]
        self.w.poll_once()
        self.assertEqual(self.hits, [])
        self.game.events.append(kill(3, "Vojta"))
        self.w.poll_once()
        self.assertEqual(self.hits, ["Kill"])
        self.w.poll_once()
        self.assertEqual(self.hits, ["Kill"])

    def test_new_game_starts_from_scratch(self):
        self.game.running = True
        self.game.events = [kill(1, "Vojta")]
        self.w.poll_once()
        self.game.running = False
        self.assertFalse(self.w.poll_once())                 # no game -> poll slower
        self.game.running, self.game.events = True, [{"EventID": 0, "EventName": "GameStart"}]
        self.assertTrue(self.w.poll_once())
        self.game.events.append(kill(1, "Vojta"))            # ids restart at 0 in a new game
        self.w.poll_once()
        self.assertEqual(self.hits, ["Kill"])


def gsi(kills, round_kills=1, me="765", watched="765", phase="live"):
    return {"provider": {"name": "Counter-Strike 2", "appid": 730, "steamid": me},
            "map": {"name": "de_mirage", "phase": phase},
            "player": {"steamid": watched, "state": {"round_kills": round_kills},
                       "match_stats": {"kills": kills}}}


class Cs2TrackerTest(unittest.TestCase):
    def test_first_payload_only_sets_the_baseline(self):
        t = Cs2Tracker()
        self.assertIsNone(t.update(gsi(7)))
        self.assertEqual(t.update(gsi(8, round_kills=1)), "Kill")
        self.assertIsNone(t.update(gsi(8)))

    def test_round_kills_name_the_highlight(self):
        t = Cs2Tracker()
        t.update(gsi(0, 0))
        self.assertEqual(t.update(gsi(2, 2)), "2K")
        self.assertEqual(t.update(gsi(5, 5)), "Ace")

    def test_spectating_a_teammate_is_not_my_kill(self):
        t = Cs2Tracker()
        t.update(gsi(3))
        self.assertIsNone(t.update(gsi(20, watched="999")))
        self.assertEqual(t.update(gsi(4)), "Kill")

    def test_warmup_and_new_match_dont_clip(self):
        t = Cs2Tracker()
        t.update(gsi(0, phase="warmup"))
        self.assertIsNone(t.update(gsi(3, phase="warmup")))
        self.assertIsNone(t.update(gsi(0)))                  # match restarted, kills went down
        self.assertEqual(t.update(gsi(1)), "Kill")

    def test_payload_without_player_is_ignored(self):
        t = Cs2Tracker()
        self.assertIsNone(t.update({"provider": {"steamid": "1"}}))
        self.assertIsNone(t.update("nonsense"))


class BurstTest(unittest.TestCase):
    def test_clip_is_due_a_few_seconds_after_the_kill(self):
        b = Burst(post=4, max_span=27)
        b.hit("CS2", "Kill", 100.0)
        self.assertIsNone(b.due(103.9))
        self.assertEqual(b.due(104.0), (104.0, "CS2", "Kill"))
        self.assertIsNone(b.due(200.0))                     # taken

    def test_kills_close_together_make_one_clip_with_the_best_label(self):
        b = Burst(post=4, max_span=27)
        b.hit("League of Legends", "Kill", 100.0)
        b.hit("League of Legends", "Kill", 102.0)
        b.hit("League of Legends", "Double kill", 102.1)
        self.assertIsNone(b.due(105.0))
        self.assertEqual(b.due(106.1), (106.1, "League of Legends", "Double kill"))

    def test_plain_kills_are_counted(self):
        b = Burst(post=4, max_span=27)
        for t in (100, 103, 106):
            b.hit("CS2", "Kill", float(t))
        self.assertEqual(b.due(110.0)[2], "3 kills")

    def test_long_spree_is_cut_so_the_first_kill_stays_in_the_clip(self):
        b = Burst(post=4, max_span=12)
        for t in (100, 103, 106, 109):
            b.hit("CS2", "Kill", float(t))
            self.assertIsNone(b.due(float(t)))
        self.assertEqual(b.due(112.0), (112.0, "CS2", "4 kills"))   # 109 + 4 would lose the kill at 100

    def test_no_hits_nothing_due(self):
        self.assertIsNone(Burst(post=4, max_span=27).due(1e9))


class Cs2ConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def test_library_paths_are_read_from_libraryfolders_vdf(self):
        vdf = '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"C:\\\\Program Files (x86)\\\\Steam"\n\t}\n' \
              '\t"1"\n\t{\n\t\t"path"\t\t"D:\\\\SteamLibrary"\n\t\t"apps"\n\t\t{\n\t\t\t"730"\t\t"1"\n\t\t}\n\t}\n}\n'
        self.assertEqual(autoclip.parse_library_paths(vdf),
                         [r"C:\Program Files (x86)\Steam", r"D:\SteamLibrary"])

    def test_config_points_at_our_port_and_carries_the_token(self):
        text = autoclip.cs2_cfg_text(9981, "abc")
        self.assertIn('"uri" "http://127.0.0.1:9981/gsi/cs2"', text)
        self.assertIn('"token" "abc"', text)
        for block in ("provider", "map", "player_id", "player_state", "player_match_stats"):
            self.assertIn(f'"{block}" "1"', text)

    def test_install_and_remove_in_every_library_that_has_cs2(self):
        cfg = os.path.join(self.root, "lib", *autoclip.CS2_CFG_SUBDIR)
        os.makedirs(cfg)
        libs = [os.path.join(self.root, "lib"), os.path.join(self.root, "no-cs2")]
        self.assertEqual(autoclip.install_cs2(9981, "abc", libs), [cfg])
        path = os.path.join(cfg, autoclip.CS2_CFG_NAME)
        with open(path, encoding="utf-8") as f:
            self.assertIn("abc", f.read())
        autoclip.remove_cs2(libs)
        self.assertFalse(os.path.exists(path))
        autoclip.remove_cs2(libs)                            # nothing there, no error


if __name__ == "__main__":
    unittest.main()
