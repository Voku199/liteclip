"""Clip files: naming, listing, which buffer segments make a clip, and how
hard a clip must be squeezed to fit Discord's upload limit."""
import os
import re
from datetime import datetime

_EXE_GAMES = {
    "valorant-win64-shipping.exe": "Valorant",
    "cs2.exe": "CS2",
    "csgo.exe": "CSGO",
    "fortniteclient-win64-shipping.exe": "Fortnite",
    "robloxplayerbeta.exe": "Roblox",
    "minecraft.windows.exe": "Minecraft",
    "r5apex.exe": "Apex Legends",
    "r5apex_dx12.exe": "Apex Legends",
    "league of legends.exe": "League of Legends",
    "rocketleague.exe": "Rocket League",
    "gta5.exe": "GTA V",
    "gta5_enhanced.exe": "GTA V",
    "overwatch.exe": "Overwatch",
    "rainbowsix.exe": "Rainbow Six Siege",
    "eldenring.exe": "Elden Ring",
    "explorer.exe": "Plocha",
}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_NAME_RE = re.compile(r"^(.+) (\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2})\.mp4$", re.IGNORECASE)
_STAMP = "%Y-%m-%d %H-%M-%S"


def game_label(title, exe):
    """Short, filename-safe name of whatever had focus when the clip was taken."""
    exe_name = os.path.basename(exe or "")
    if exe_name.lower() in _EXE_GAMES:
        return _EXE_GAMES[exe_name.lower()]
    title = title or ""
    if exe_name.lower() in ("javaw.exe", "java.exe") and "minecraft" in title.lower():
        return "Minecraft"
    label = _BAD_CHARS.sub("", title.split(" - ")[0])
    label = re.sub(r"\s+", " ", label).strip(" .")
    if not label:
        label = os.path.splitext(exe_name)[0]
    return label[:40].strip() or "Clip"


def clip_filename(game, when):
    return f"{game} {when.strftime(_STAMP)}.mp4"


def parse_clip_name(name):
    m = _NAME_RE.match(name)
    if not m:
        return None
    return m.group(1), datetime.strptime(m.group(2), _STAMP)


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{base} ({n}){ext}")
        n += 1
    return path


def safe_clip_path(folder, name):
    """Path of clip `name` in `folder`, or None for anything that isn't a
    plain existing .mp4 right there (no ../, no sub folders, no drives)."""
    if not isinstance(name, str) or not name.lower().endswith(".mp4"):
        return None
    if any(c in name for c in "/\\:") or name != os.path.basename(name):
        return None
    path = os.path.join(folder, name)
    return path if os.path.isfile(path) else None


def list_clips(folder):
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return []
    out = []
    for e in entries:
        if not (e.name.lower().endswith(".mp4") and e.is_file()):
            continue
        st = e.stat()
        parsed = parse_clip_name(e.name)
        game, when = parsed if parsed else (os.path.splitext(e.name)[0], None)
        out.append({"name": e.name, "game": game, "size": st.st_size,
                    "time": when.timestamp() if when else st.st_mtime})
    out.sort(key=lambda c: c["time"], reverse=True)
    return out


def parse_segment_list(text):
    """ffmpeg's -segment_list CSV: "name,start,end" per closed segment, in
    stream seconds. ffmpeg rewrites the file in place, so a read can catch
    an unfinished last line -- only newline-terminated lines count."""
    lines = text.split("\n")
    if not text.endswith("\n"):
        lines = lines[:-1]
    out = []
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) != 3:
            continue
        try:
            out.append((parts[0], float(parts[1]), float(parts[2])))
        except ValueError:
            continue
    return out


def select_segments(segments, press, seconds):
    """segments: [(path, start, end)]. Paths overlapping the `seconds` before
    `press` (same stream clock), oldest first."""
    chosen = [(start, path) for path, start, end in segments if end > press - seconds and start < press]
    return [path for start, path in sorted(chosen)]


def discord_plan(size, duration, src_height, src_fps, limit_mb):
    """None when the clip already fits, else encoder targets that will."""
    limit = limit_mb * 1_000_000
    if size <= limit * 0.98:
        return None
    total = int(limit * 8 * 0.9 / duration / 1000)       # kbps, 10 % headroom
    audio = 96 if total >= 1000 else 64
    video = total - audio
    if video < 150:
        raise ValueError("Clip je na tenhle limit moc dlouhý")
    height = 1080 if video >= 5000 else 720 if video >= 1800 else 540 if video >= 900 else 360
    fps = src_fps if video >= 1800 else min(src_fps, 30)
    return {"video_kbps": video, "audio_kbps": audio, "height": min(height, src_height), "fps": fps}
