"""Automatic clips: notice a kill in the game and save a clip by itself.

Only official, local, anti-cheat-safe sources -- nothing reads game memory
or the screen:

  League of Legends  Live Client Data API, https://127.0.0.1:2999 while a
                     game runs (Riot's own, read-only). Polled every second.
  CS2                Game State Integration: a cfg file in the game's cfg
                     folder makes CS2 POST its state to /gsi/cs2 here.

Valorant, Fortnite, Apex & co. have no public local API, so they're not
supported. Events go to a Burst: kills close together become one clip saved
a few seconds after the last one.
"""
import json
import logging
import os
import re
import ssl
import threading
import urllib.request

log = logging.getLogger(__name__)

LOL_URL = "https://127.0.0.1:2999/liveclientdata/"
_LOL_MULTI = {2: "Double kill", 3: "Triple kill", 4: "Quadra kill", 5: "Pentakill"}
_CS2_ROUND = {2: "2K", 3: "3K", 4: "4K", 5: "Ace"}
RANK = {"Kill": 1, "Double kill": 2, "2K": 2, "Ace (LoL)": 2.5, "Triple kill": 3, "3K": 3,
        "Quadra kill": 4, "4K": 4, "Pentakill": 5}

CS2_CFG_SUBDIR = ("steamapps", "common", "Counter-Strike Global Offensive", "game", "csgo", "cfg")
CS2_CFG_NAME = "gamestate_integration_liteclip.cfg"


def _rank(label, game):
    if label == "Ace":                           # a CS2 ace is five kills, a LoL ace is a team wipe
        return 5 if game == "CS2" else RANK["Ace (LoL)"]
    return RANK.get(label, 0)


# ── League of Legends ─────────────────────────────────────────────────────

def same_player(a, b):
    """Riot IDs ("Name#TAG") vs plain game names, case-insensitive."""
    a, b = (str(x or "").split("#")[0].strip().casefold() for x in (a, b))
    return bool(a) and a == b


def lol_highlights(events, me, after_id):
    """(labels of my highlights with EventID > after_id, highest EventID seen)."""
    labels, last = [], after_id
    for ev in events:
        if not isinstance(ev, dict) or type(ev.get("EventID")) is not int:
            continue
        eid = ev["EventID"]
        last = max(last, eid)
        if eid <= after_id:
            continue
        name = ev.get("EventName")
        if name == "ChampionKill" and same_player(ev.get("KillerName"), me):
            labels.append("Kill")
        elif name == "Multikill" and same_player(ev.get("KillerName"), me):
            labels.append(_LOL_MULTI.get(ev.get("KillStreak"), "Multikill"))
        elif name == "Ace" and same_player(ev.get("Acer"), me):
            labels.append("Ace")
    return labels, last


def _lol_fetch(path):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False                   # the game's own self-signed cert, loopback only
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(LOL_URL + path, timeout=1.5, context=ctx) as r:
        return json.loads(r.read())


class LolWatcher:
    """Polls the Live Client Data API; on_hit(label) for each new highlight."""

    def __init__(self, on_hit, fetch=_lol_fetch):
        self.on_hit, self.fetch = on_hit, fetch
        self._last = None                        # None = not connected to a game yet
        self._stop = threading.Event()
        self._thread = None

    def poll_once(self):
        """True while a game is running (poll fast), False otherwise."""
        try:
            me = self.fetch("activeplayername")
            data = self.fetch("eventdata")
        except (OSError, ValueError):
            self._last = None                    # game over (or not started): next one starts fresh
            return False
        events = data.get("Events", []) if isinstance(data, dict) else []
        if self._last is None:                   # joined mid-game or app restarted: old kills don't count
            _, self._last = lol_highlights(events, me, -1)
            return True
        labels, self._last = lol_highlights(events, me, self._last)
        for label in labels:
            self.on_hit(label)
        return True

    def start(self):
        if self._thread:
            return
        self._stop = threading.Event()           # fresh per thread: an old one still waiting stays stopped
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="lol-events", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread = None
        self._last = None

    def _run(self, stop):
        while not stop.is_set():
            try:
                in_game = self.poll_once()
            except Exception:
                log.exception("LoL poll failed")
                in_game = False
            stop.wait(1.0 if in_game else 3.0)


# ── CS2 ───────────────────────────────────────────────────────────────────

class Cs2Tracker:
    """Turns GSI payloads into highlight labels. Only the local player's own
    kills count: while dead, `player` is whoever is being spectated."""

    def __init__(self):
        self._kills = None

    def update(self, payload):
        if not isinstance(payload, dict):
            return None
        me = (payload.get("provider") or {}).get("steamid")
        player = payload.get("player")
        if not isinstance(player, dict) or not me or player.get("steamid") != me:
            return None
        kills = (player.get("match_stats") or {}).get("kills")
        if type(kills) is not int:
            return None
        prev, self._kills = self._kills, kills
        if (payload.get("map") or {}).get("phase") == "warmup":
            return None
        if prev is None or kills <= prev:        # baseline, nothing new, or a new match
            return None
        round_kills = (player.get("state") or {}).get("round_kills")
        return _CS2_ROUND.get(round_kills, "Kill")


def parse_library_paths(vdf_text):
    return [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', vdf_text)]


def steam_libraries():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
    except (ImportError, OSError):
        return []
    libs = [steam]
    try:
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
            libs += parse_library_paths(f.read())
    except OSError:
        pass
    seen, out = set(), []
    for p in libs:
        key = os.path.normcase(os.path.normpath(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def cs2_cfg_text(port, token):
    return f'''"LiteClip"
{{
 "uri" "http://127.0.0.1:{port}/gsi/cs2"
 "timeout" "2.0"
 "buffer" "0.1"
 "throttle" "0.5"
 "heartbeat" "30.0"
 "auth"
 {{
  "token" "{token}"
 }}
 "data"
 {{
  "provider" "1"
  "map" "1"
  "player_id" "1"
  "player_state" "1"
  "player_match_stats" "1"
 }}
}}
'''


def _cs2_dirs(libs):
    for lib in libs:
        d = os.path.join(lib, *CS2_CFG_SUBDIR)
        if os.path.isdir(d):
            yield d


def install_cs2(port, token, libs=None):
    """Write/refresh our cfg in every CS2 install. CS2 reads it at launch."""
    text, done = cs2_cfg_text(port, token), []
    for d in _cs2_dirs(steam_libraries() if libs is None else libs):
        path = os.path.join(d, CS2_CFG_NAME)
        try:
            with open(path, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        try:
            if not same:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                log.info("CS2 game state integration written to %s", path)
            done.append(d)
        except OSError as e:
            log.warning("can't write %s: %s", path, e)
    return done


def remove_cs2(libs=None):
    for d in _cs2_dirs(steam_libraries() if libs is None else libs):
        try:
            os.remove(os.path.join(d, CS2_CFG_NAME))
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning("can't remove CS2 cfg in %s: %s", d, e)


# ── bursts: several kills, one clip ───────────────────────────────────────

class Burst:
    """Collects hits; due() hands out one clip `post` seconds after the last
    hit, or sooner if waiting longer would push the first hit out of the clip
    (`max_span` = clip length minus a little lead-in)."""

    def __init__(self, post=4.0, max_span=27.0):
        self.post, self.max_span = post, max_span
        self._first = self._last = None
        self._game, self._label, self._kills = None, None, 0

    def hit(self, game, label, now):
        if self._first is None:
            self._first, self._game, self._label, self._kills = now, game, label, 0
        self._last = now
        if label == "Kill":
            self._kills += 1
        if _rank(label, self._game) > _rank(self._label, self._game):
            self._label = label

    def due(self, now):
        if self._first is None:
            return None
        press = min(self._last + self.post, self._first + self.max_span)
        if now < press:
            return None
        label = self._label
        if label == "Kill" and self._kills > 1:
            label = f"{self._kills} kills"
        out = (press, self._game, label)
        self._first = self._last = None
        return out
