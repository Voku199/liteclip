"""Thumbnails and Discord-sized copies, both cached on disk and keyed by the
source file's size + mtime, so an edited clip gets fresh ones."""
import hashlib
import os
import subprocess
import threading

import ffcmd
from clips import discord_plan

_slots = threading.BoundedSemaphore(2)      # the window asks for many thumbs at once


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
    for enc in dict.fromkeys([encoder, "libx264"]):          # GPU first, CPU if the GPU says no
        for factor in (1.0, 0.8, 0.6):                       # encoders overshoot now and then
            attempt = dict(plan, video_kbps=int(plan["video_kbps"] * factor))
            r = _run(ffcmd.compress_cmd(ff, src, part, attempt, enc), 600)
            if r.returncode != 0:
                break
            if os.path.getsize(part) <= limit:
                os.replace(part, out)
                return out, True
    _remove(part)
    raise ValueError("Clip se nepodařilo zmenšit pod limit Discordu")
