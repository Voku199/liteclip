"""Finding a usable ffmpeg and building every command line we run.

Capture is ddagrab (Desktop Duplication, frames stay on the GPU) straight into
a hardware H.264 encoder, so the game barely notices. Video is stamped with
wall-clock time minus t0; the audio pipes are laid on the same clock by
timeline.AudioTimeline, which keeps them in sync without any guessing.
"""
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
H264_ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv", "libx264")
SEGMENT_LIST = "segments.csv"
KNOWN_PATHS = [
    os.path.join(HERE, "bin", "ffmpeg.exe"),
    os.path.join(os.path.dirname(sys.executable), "bin", "ffmpeg.exe"),     # next to LiteClip.exe
    r"C:\ffmpeg\bin\ffmpeg.exe",
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "ffmpeg", "bin", "ffmpeg.exe"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Kdenlive", "bin", "ffmpeg.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "ffmpeg.exe"),
]
# cq/crf: lower = better; maxrate in Mbit/s
QUALITY = {
    "eco":    {"cq": 30, "crf": 28, "gq": 30, "maxrate": 8},
    "normal": {"cq": 25, "crf": 23, "gq": 25, "maxrate": 16},
    "high":   {"cq": 20, "crf": 19, "gq": 21, "maxrate": 30},
}


# ── discovery ───────────────────────────────────────────────────────────────

def parse_capabilities(filters_text, encoders_text):
    filters = set(re.findall(r"^[ \t]*\S+[ \t]+(\S+)", filters_text, re.M))
    encoders = set(re.findall(r"^[ \t]*V\S*[ \t]+(\S+)", encoders_text, re.M))
    return {"ddagrab": "ddagrab" in filters, "scale_d3d11": "scale_d3d11" in filters,
            "encoders": encoders & set(H264_ENCODERS)}


def pick_ffmpeg(candidates):
    """candidates: [(path, caps)]. A build without ddagrab can't capture at
    all; one with scale_d3d11 can downscale 4K on the GPU, so it wins."""
    usable = [c for c in candidates if c[1]["ddagrab"]]
    for c in usable:
        if c[1]["scale_d3d11"]:
            return c
    return usable[0] if usable else None


def _run(args, timeout=15):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=NO_WINDOW)


def probe(path):
    try:
        f = _run([path, "-hide_banner", "-filters"])
        e = _run([path, "-hide_banner", "-encoders"])
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_capabilities(f.stdout, e.stdout)


def find_ffmpeg(override=""):
    paths, seen = [override, shutil.which("ffmpeg") or ""] + KNOWN_PATHS, set()
    cands = []
    for p in paths:
        if not p or not os.path.isfile(p):
            continue
        key = os.path.normcase(os.path.realpath(p))
        if key in seen:
            continue
        seen.add(key)
        caps = probe(p)
        if caps:
            cands.append((p, caps))
        if override and p == override and caps and caps["ddagrab"]:
            return p, caps            # explicit choice beats ranking
    return pick_ffmpeg(cands)


def encoder_works(ff, encoder, monitor=0):
    vf = record_video_filter(encoder, monitor, 10, None)
    try:
        r = _run([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", vf, "-frames:v", "3",
                  *video_encoder_args(encoder, "normal", 10), "-f", "null", "-"], timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def pick_encoder(ff, caps, monitor=0):
    for enc in H264_ENCODERS:
        if enc in caps["encoders"] and encoder_works(ff, enc, monitor):
            return enc
    return None


def probe_monitors(ff, limit=8):
    """ddagrab output indexes with their real pixel size (DPI-unaware)."""
    out = []
    for idx in range(limit):
        try:
            r = _run([ff, "-hide_banner", "-f", "lavfi", "-i", f"ddagrab=output_idx={idx}:framerate=1",
                      "-frames:v", "1", "-f", "null", "-"])
        except (OSError, subprocess.SubprocessError):
            break
        m = re.search(r"Video: .*?, (\d{2,5})x(\d{2,5})", r.stderr)
        if r.returncode != 0 or not m:
            break
        out.append({"index": idx, "width": int(m.group(1)), "height": int(m.group(2))})
    return out


def parse_media_info(text):
    d = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    v = re.search(r"Video: .*?, (\d{2,5})x(\d{2,5}).*?, ([\d.]+) fps", text)
    if not (d and v):
        return None
    return {"duration": round(int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)), 3),
            "width": int(v.group(1)), "height": int(v.group(2)), "fps": round(float(v.group(3)))}


def media_info(ff, path):
    try:
        r = _run([ff, "-hide_banner", "-i", path])
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_media_info(r.stderr)


# ── command lines ───────────────────────────────────────────────────────────

def scaled_size(width, height, resolution):
    if resolution == "native":
        return None
    target = int(resolution)
    if height <= target:
        return None
    return round(width * target / height / 2) * 2, target


def record_video_filter(encoder, monitor, fps, scale):
    vf = f"ddagrab=output_idx={monitor}:framerate={fps}"
    if encoder == "libx264":
        vf += ",hwdownload,format=bgra"
        if scale:
            vf += f",scale={scale[0]}:{scale[1]}"
        return vf + ",format=yuv420p"
    if scale:
        vf += f",scale_d3d11=width={scale[0]}:height={scale[1]}:format=nv12"
    if encoder == "h264_qsv":
        vf += ",hwmap=derive_device=qsv,format=qsv"
    return vf


def video_encoder_args(encoder, quality, fps):
    q = QUALITY[quality]
    rate = [f"{q['maxrate']}M", f"{q['maxrate'] * 2}M"]
    if encoder == "h264_nvenc":
        args = ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-rc", "vbr", "-cq", str(q["cq"]),
                "-b:v", "0", "-maxrate", rate[0], "-bufsize", rate[1], "-spatial-aq", "1", "-bf", "0"]
    elif encoder == "h264_amf":
        args = ["-c:v", "h264_amf", "-quality", "speed", "-rc", "vbr_peak", "-b:v", f"{q['maxrate'] // 2}M",
                "-maxrate", rate[0], "-bufsize", rate[1], "-bf", "0"]
    elif encoder == "h264_qsv":
        args = ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", str(q["gq"]), "-look_ahead", "0"]
    else:
        args = ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-crf", str(q["crf"]),
                "-maxrate", rate[0], "-bufsize", rate[1]]
    return args + ["-g", str(fps)]


def record_cmd(ff, encoder, monitor, fps, scale, quality, t0, audio, segment_dir, wrap):
    """audio: [(pipe_path, rate, channels)], 0-2 entries, all anchored at t0."""
    cmd = [ff, "-hide_banner", "-nostdin", "-loglevel", "warning",
           "-use_wallclock_as_timestamps", "1", "-itsoffset", f"{-t0:.6f}",
           "-f", "lavfi", "-i", record_video_filter(encoder, monitor, fps, scale)]
    for pipe, rate, channels in audio:
        cmd += ["-thread_queue_size", "1024", "-f", "s16le", "-ar", str(rate), "-ac", str(channels), "-i", pipe]
    if len(audio) == 2:
        cmd += ["-filter_complex", "[1:a][2:a]amix=inputs=2:duration=longest:normalize=0[a]",
                "-map", "0:v", "-map", "[a]"]
    elif audio:
        cmd += ["-map", "0:v", "-map", "1:a"]
    else:
        cmd += ["-map", "0:v", "-an"]
    cmd += video_encoder_args(encoder, quality, fps)
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
    # the list holds start/end of every closed segment on the t0 clock; it is
    # kept 2 shorter than the ring because the open segment reuses the oldest name
    return cmd + ["-copyts", "-f", "segment", "-segment_time", "1", "-segment_format", "mpegts",
                  "-segment_wrap", str(wrap), "-reset_timestamps", "0",
                  "-segment_list", os.path.join(segment_dir, SEGMENT_LIST), "-segment_list_type", "csv",
                  "-segment_list_size", str(wrap - 2),
                  os.path.join(segment_dir, "seg_%03d.ts")]


def concat_cmd(ff, segments, out):
    """Byte-level TS concat. (The concat *demuxer* re-offsets every file by
    its duration and drifts ~40 ms per segment; the protocol doesn't.)"""
    return [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", "concat:" + "|".join(segments),
            "-map", "0", "-c", "copy", "-movflags", "+faststart", out]


def compress_cmd(ff, src, out, plan, encoder, fmt=None):
    v, a = plan["video_kbps"], plan["audio_kbps"]
    rate = ["-b:v", f"{v}k", "-maxrate", f"{v}k", "-bufsize", f"{v * 2}k"]
    if encoder == "h264_nvenc":
        venc = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", *rate, "-multipass", "fullres"]
    elif encoder == "h264_amf":
        venc = ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cbr", *rate]
    elif encoder == "h264_qsv":
        venc = ["-c:v", "h264_qsv", "-preset", "medium", *rate]
    else:
        venc = ["-c:v", "libx264", "-preset", "veryfast", *rate]
    return [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", src,
            "-vf", f"scale=-2:{plan['height']},fps={plan['fps']}", *venc, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{a}k", "-ac", "2", "-movflags", "+faststart",
            *(["-f", fmt] if fmt else []), out]


def thumb_cmd(ff, src, out):
    return [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-sseof", "-3", "-i", src,
            "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", "-update", "1", out]
