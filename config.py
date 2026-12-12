"""Settings in %APPDATA%\\LiteClip\\settings.json. Anything unknown or out of
range silently falls back to the default, so a hand-edited file can't break
the recorder."""
import json
import os

from hotkey import normalize_hotkey

_HOME = os.environ.get("LITECLIP_HOME")         # portable / test runs keep everything in one folder
APP_DIR = os.path.join(_HOME, "settings") if _HOME else \
    os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LiteClip")
DATA_DIR = os.path.join(_HOME, "data") if _HOME else \
    os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "LiteClip")
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")

CHOICES = {
    "clip_seconds": (15, 30, 60, 120),
    "quality": ("eco", "normal", "high"),
    "fps": (30, 60),
    "resolution": ("native", "1080", "720"),
    "discord_mb": (10, 50, 500),
}
DEFAULTS = {
    "hotkey": "F8",
    "clip_seconds": 30,
    "quality": "normal",
    "fps": 60,
    "resolution": "1080",
    "monitor": 0,
    "mic": False,
    "mic_device": "",
    "discord_mb": 10,
    "compact": True,            # swap every new clip for its Discord-sized version (<= 10 MB)
    "auto_clip": True,          # save a clip by itself after a kill (LoL, CS2), see autoclip.py
    "folder": "",
    "autostart": False,
    "ffmpeg": "",
}


def sanitize(raw, default_folder):
    out = dict(DEFAULTS, folder=default_folder)
    if not isinstance(raw, dict):
        return out
    for key, allowed in CHOICES.items():
        v = raw.get(key)
        if type(v) is type(allowed[0]) and v in allowed:
            out[key] = v
    if type(raw.get("monitor")) is int and raw["monitor"] >= 0:
        out["monitor"] = raw["monitor"]
    for key in ("mic", "autostart", "compact", "auto_clip"):
        if type(raw.get(key)) is bool:
            out[key] = raw[key]
    for key in ("mic_device", "ffmpeg"):
        if isinstance(raw.get(key), str):
            out[key] = raw[key].strip()
    folder = raw.get("folder")
    if isinstance(folder, str) and os.path.isabs(folder):
        out["folder"] = folder
    try:
        out["hotkey"] = normalize_hotkey(raw.get("hotkey", ""))
    except ValueError:
        pass
    return out


def load(path=SETTINGS_PATH, default_folder=""):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    return sanitize(raw, default_folder)


def save(path, cfg):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
