"""Thumbnails and Discord-sized copies, both cached on disk and keyed by the
source file's size + mtime, so an edited clip gets fresh ones. Plus
compact_clip, which swaps a fresh clip for its Discord-sized version."""
import hashlib
import logging
import os
import subprocess
import threading
import time

import ffcmd
from clips import discord_plan

log = logging.getLogger(__name__)

_slots = threading.BoundedSemaphore(2)      # the window asks for many thumbs at once
COMPACT_MB = 10                             # a compacted clip never gets a bigger budget than this
PART_SUFFIX = ".part"                       # "<clip>.mp4.part" in the clips folder while compacting
# ~2 minutes of retries when the clip is open somewhere (a player) and Windows won't replace it
REPLACE_DELAYS = (1, 2, 3, 5, 5, 10, 10, 15, 15, 20, 20, 20)


def _key(src, extra=""):
    st = os.stat(src)
    raw = f"{os.path.abspath(src)}|{st.st_size}|{st.st_mtime_ns}|{extra}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _run(cmd, timeout):
    with _slots:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=ffcmd.NO_WINDOW)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def make_thumb(ff, src, cache_dir):
    os.makedirs(cache_dir, exist_ok=True)
    out = os.path.join(cache_dir, _key(src) + ".jpg")
    if os.path.exists(out):
        return out
    part = out + ".part.jpg"
    r = _run(ffcmd.thumb_cmd(ff, src, part), 30)
    if r.returncode != 0 or not os.path.exists(part) or os.path.getsize(part) == 0:
        _remove(part)
        raise LookupError("náhled se nepovedl")
    os.replace(part, out)
    return out


def prepare_for_discord(ff, encoder, src, limit_mb, cache_dir):
    """(path to paste into Discord, whether it had to be re-encoded). The copy
    keeps the clip's file name because Discord shows it under the video."""
    limit = limit_mb * 1_000_000
    size = os.path.getsize(src)
    if size <= limit * 0.98:
        return src, False
    out = os.path.join(cache_dir, _key(src, limit_mb), os.path.basename(src))
    if os.path.exists(out):
        return out, True
    info = ffcmd.media_info(ff, src)
    if not info:
        raise ValueError("Clip nejde přečíst")
    plan = discord_plan(size, info["duration"], info["height"], info["fps"], limit_mb)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    part = out + ".part.mp4"
    if not _encode_under(ff, encoder, src, part, plan, limit):
        raise ValueError("Clip se nepodařilo zmenšit pod limit Discordu")
    os.replace(part, out)
    return out, True


def _encode_under(ff, encoder, src, part, plan, limit, fmt=None):
    """Encode `src` into `part` until it fits `limit` bytes. False (and no
    `part` left behind) when no encoder manages it."""
    for enc in dict.fromkeys([encoder, "libx264"]):          # GPU first, CPU if the GPU says no
        for factor in (1.0, 0.8, 0.6):                       # encoders overshoot now and then
            attempt = dict(plan, video_kbps=int(plan["video_kbps"] * factor))
            r = _run(ffcmd.compress_cmd(ff, src, part, attempt, enc, fmt), 600)
            if r.returncode != 0:
                break
            if os.path.getsize(part) <= limit:
                return True
    _remove(part)
    return False


def compact_clip(ff, encoder, path, limit_mb, delays=REPLACE_DELAYS):
    """Replace the clip at `path` with exactly the copy prepare_for_discord
    would make for min(limit_mb, COMPACT_MB). True when it was replaced.
    Whatever goes wrong, the original stays: the small version is written
    next to it as "<clip>.part" and only then swapped in."""
    limit_mb = min(limit_mb, COMPACT_MB)
    try:
        size = os.path.getsize(path)
    except OSError:
        return False
    if size <= limit_mb * 1_000_000 * 0.98:
        return False                                         # already small enough
    info = ffcmd.media_info(ff, path)
    if not info:
        log.warning("compact: can't read %s", path)
        return False
    try:
        plan = discord_plan(size, info["duration"], info["height"], info["fps"], limit_mb)
    except ValueError as e:
        log.warning("compact: %s: %s", path, e)
        return False
    part = path + PART_SUFFIX
    try:
        ok = _encode_under(ff, encoder, path, part, plan, limit_mb * 1_000_000, fmt="mp4")
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("compact: encoding %s failed: %s", path, e)
        _remove(part)
        return False
    if not ok:
        log.warning("compact: %s doesn't fit %d MB, keeping the original", path, limit_mb)
        return False
    for delay in (0, *delays):
        time.sleep(delay)
        if not os.path.exists(path):                         # deleted meanwhile: don't bring it back
            break
        try:
            os.replace(part, path)
            log.info("compact: %s %d -> %d bytes", path, size, os.path.getsize(path))
            return True
        except PermissionError:                              # open in a player, retry for a while
            continue
        except OSError as e:
            log.warning("compact: replacing %s failed: %s", path, e)
            break
    _remove(part)
    return False


def clean_parts(folder):
    """Leftovers of a compaction cut short by quitting or a crash."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for e in entries:
        if e.name.lower().endswith(".mp4" + PART_SUFFIX) and e.is_file():
            _remove(e.path)
