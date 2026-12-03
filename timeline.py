"""Wall-clock audio timeline.

Captured audio arrives in bursty chunks (WASAPI loopback sends nothing at all
while the PC is silent). ffmpeg stamps the video with wall-clock time, so the
audio we feed it must be laid on the same clock: every chunk is placed where it
was captured, gaps become silence, overlaps are trimmed, and `pull` hands out
exactly as many frames as wall-clock time says (minus a small jitter buffer).
"""
import threading


class AudioTimeline:
    def __init__(self, rate, frame_bytes, t0, latency=0.08, tolerance=0.03):
        self.rate = rate
        self.fb = frame_bytes
        self.t0 = t0
        self.latency = latency
        self.tol = round(tolerance * rate)
        self.written = 0          # frames already handed out by pull()
        self.buf = bytearray()    # pending audio starting at frame buf_start
        self.buf_start = 0
        self.end = None           # frame right after the last placed chunk
        self._lock = threading.Lock()

    def _frame(self, t):
        return round((t - self.t0) * self.rate)

    def push(self, arrival, data):
        """`data` finished arriving at wall-clock `arrival` (time.time())."""
        n = len(data) // self.fb
        start = self._frame(arrival) - n
        with self._lock:
            if self.end is not None:
                if abs(start - self.end) <= self.tol:
                    start = self.end                      # jitter: keep it contiguous
                elif start < self.end:
                    data = data[(self.end - start) * self.fb:]   # overlap
                    start = self.end
            if start < self.written:                      # too late, already sent
                data = data[(self.written - start) * self.fb:]
                start = self.written
            if not data:
                return
            if not self.buf:
                self.buf_start = start
            else:
                gap = start - (self.buf_start + len(self.buf) // self.fb)
                if gap > 0:
                    self.buf += bytes(gap * self.fb)
            self.buf += data
            self.end = start + len(data) // self.fb

    def pull(self, now):
        """PCM for every frame between the previous pull and `now - latency`."""
        target = round((now - self.t0 - self.latency) * self.rate)
        with self._lock:
            if target <= self.written:
                return b""
            out = bytearray()
            pos = self.written
            if self.buf:
                if self.buf_start > pos:
                    pad = min(self.buf_start, target) - pos
                    out += bytes(pad * self.fb)
                    pos += pad
                if pos < target and pos >= self.buf_start:
                    off = pos - self.buf_start
                    take = max(0, min(target - pos, len(self.buf) // self.fb - off))
                    out += self.buf[off * self.fb:(off + take) * self.fb]
                    pos += take
                    del self.buf[:(off + take) * self.fb]
                    self.buf_start = pos
            out += bytes((target - pos) * self.fb)
            self.written = target
            return bytes(out)
