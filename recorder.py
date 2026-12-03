"""The replay buffer: one ffmpeg writing 1-second TS segments in a ring on
disk (not RAM), audio fed through named pipes, a watchdog that restarts it
when it dies or the default sound device changes."""
import collections
import glob
import logging
import os
import subprocess
import threading
import time

import pyaudiowpatch as pa

import audio
import ffcmd
from clips import parse_segment_list, select_segments

log = logging.getLogger(__name__)

STALL_SECONDS = 8      # segments close every ~1 s; this long without one = frozen capture


class RecorderError(Exception):
    pass


class Recorder:
    def __init__(self, ff, encoder, buffer_dir):
        self.ff = ff
        self.encoder = encoder
        self.buffer_dir = buffer_dir
        self._lock = threading.RLock()
        self._want = None             # start() params while we should be recording
        self._proc = None
        self._pa = None
        self._captures = []
        self._feeds = []
        self._stderr = collections.deque(maxlen=30)
        self._state, self._error = "idle", None
        self._started = 0.0
        self._t0 = 0.0
        self._failures = 0
        self._next_try = 0.0
        self._device_id = None
        self._generation = 0
        self._watchdog = None

    # ── public ──────────────────────────────────────────────────────────────

    def start(self, monitor, fps, scale, quality, seconds, mic, mic_device):
        with self._lock:
            self._stop_locked()
            self._want = dict(monitor=monitor, fps=fps, scale=scale, quality=quality, seconds=seconds,
                              mic=mic, mic_device=mic_device)
            self._failures = 0
            self._start_locked()
            if not (self._watchdog and self._watchdog.is_alive()):
                self._watchdog = threading.Thread(target=self._watch, name="rec-watchdog", daemon=True)
                self._watchdog.start()

    def stop(self):
        with self._lock:
            self._want = None
            self._stop_locked()

    def status(self):
        with self._lock:
            return {"state": self._state, "error": self._error}

    def pids(self):
        with self._lock:
            return [self._proc.pid] if self._proc and self._proc.poll() is None else []

    def save(self, press, seconds, out_path, wait=4.0):
        """Clip of `seconds` ending at `press` (time.time()). Waits until the
        segment that was being written at `press` is closed."""
        deadline = time.time() + wait
        while True:
            with self._lock:
                if not self._want:
                    raise RecorderError("Nahrávání neběží")
                rel = press - self._t0          # segment list runs on the t0 clock
            segs = self._segment_list()
            if any(end >= rel for _, _, end in segs) or time.time() > deadline:
                break
            time.sleep(0.1)
        chosen = select_segments(segs, rel, seconds)
        if not chosen:
            raise RecorderError("Buffer je zatím prázdný, zkus to za pár sekund")
        part = out_path + ".part.mp4"
        r = subprocess.run(ffcmd.concat_cmd(self.ff, chosen, part), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, creationflags=ffcmd.NO_WINDOW)
        if r.returncode != 0 or not os.path.exists(part):
            raise RecorderError("Spojení segmentů selhalo: " + r.stderr.strip()[-300:])
        os.replace(part, out_path)
        return out_path

    # ── internals ───────────────────────────────────────────────────────────

    def _segment_list(self):
        try:
            with open(os.path.join(self.buffer_dir, ffcmd.SEGMENT_LIST), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return []
        return [(os.path.join(self.buffer_dir, name), start, end) for name, start, end in parse_segment_list(text)]

    def _start_locked(self):
        w = self._want
        os.makedirs(self.buffer_dir, exist_ok=True)
        for p in glob.glob(os.path.join(self.buffer_dir, "seg_*.ts")) + \
                [os.path.join(self.buffer_dir, ffcmd.SEGMENT_LIST)]:
            try:
                os.remove(p)
            except OSError:
                pass
        self._generation += 1
        self._stderr.clear()
        t0 = self._t0 = time.time()
        inputs = []
        try:
            self._pa = pa.PyAudio()
            devices = [("sys", audio.loopback_device(self._pa))]
            if w["mic"]:
                devices.append(("mic", audio.mic_device(self._pa, w["mic_device"])))
            for tag, dev in devices:
                if not dev:
                    log.warning("no %s audio device", tag)
                    continue
                cap = audio.Capture(self._pa, dev, t0)
                feed = audio.PipeFeed(f"liteclip_{tag}_{os.getpid()}_{self._generation}", cap.timeline)
                self._captures.append(cap)
                self._feeds.append(feed)
                inputs.append((feed.path, cap.rate, cap.channels))
        except OSError as e:
            log.warning("audio unavailable: %s", e)
        self._device_id = audio.default_device_id(0)
        cmd = ffcmd.record_cmd(self.ff, self.encoder, w["monitor"], w["fps"], w["scale"], w["quality"], t0,
                               inputs, self.buffer_dir, wrap=w["seconds"] + 10)
        log.info("ffmpeg: %s", subprocess.list2cmdline(cmd))
        self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE, creationflags=ffcmd.NO_WINDOW)
        # ffmpeg blocks forever once its stderr pipe fills up -- always drain it
        threading.Thread(target=self._drain, args=(self._proc,), daemon=True).start()
        self._state, self._error, self._started = "recording", None, time.time()

    def _drain(self, proc):
        try:
            for line in proc.stderr:
                text = line.decode("utf-8", "replace").rstrip()
                if text:
                    self._stderr.append(text)
        except (OSError, ValueError):
            pass                                 # closed by _stop_locked

    def _stop_locked(self):
        if self._proc:
            self._proc.terminate()
            try:
                self._proc.wait(5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(5)
            self._proc.stderr.close()
            self._proc = None
        for cap in self._captures:
            cap.close()
        for feed in self._feeds:
            feed.close()
        if self._pa:
            self._pa.terminate()
        self._captures, self._feeds, self._pa = [], [], None
        self._state = "idle"

    def _watch(self):
        while True:
            time.sleep(1)
            with self._lock:
                if not self._want:
                    if self._watchdog is threading.current_thread():
                        self._watchdog = None
                    return
                died = self._proc is None or self._proc.poll() is not None
                if died and self._state == "recording":
                    self._error = (list(self._stderr)[-1:] or ["ffmpeg skončil"])[0]
                    log.error("ffmpeg exited: %s", "\n".join(self._stderr))
                    if time.time() - self._started > 30:
                        self._failures = 0
                    self._failures += 1
                    self._state = "error"
                    self._next_try = time.time() + min(30, 2 ** self._failures)
                    self._stop_locked()
                    self._state = "error"
                elif died and time.time() >= self._next_try:
                    self._start_locked()
                elif not died and time.time() - self._started > 3 and audio.default_device_id(0) != self._device_id:
                    log.info("default sound device changed, restarting")
                    self._stop_locked()
                    self._start_locked()
                elif not died and self._stalled():
                    # ddagrab sometimes stops delivering frames without exiting (secure
                    # desktop, display mode change); audio keeps flowing, so the segment
                    # muxer never sees a keyframe and the current segment never closes
                    log.warning("no segment closed for %ds, restarting ffmpeg: %s",
                                STALL_SECONDS, "\n".join(self._stderr))
                    self._stop_locked()
                    self._start_locked()

    def _stalled(self):
        try:
            last = os.path.getmtime(os.path.join(self.buffer_dir, ffcmd.SEGMENT_LIST))
        except OSError:
            last = 0.0
        return time.time() - max(last, self._started) > STALL_SECONDS
