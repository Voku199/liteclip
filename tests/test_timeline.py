import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from timeline import AudioTimeline

T0 = 100.0
A, B = b"\x01", b"\x02"
Z = b"\x00"


def tl(frame_bytes=1):
    # 1000 frames/s keeps the arithmetic readable: 1 frame == 1 ms
    return AudioTimeline(rate=1000, frame_bytes=frame_bytes, t0=T0, latency=0.1, tolerance=0.03)


class AudioTimelineTest(unittest.TestCase):
    def test_no_audio_yields_paced_silence(self):
        t = tl()
        self.assertEqual(t.pull(T0 + 0.5), Z * 400)
        self.assertEqual(t.pull(T0 + 0.6), Z * 100)

    def test_chunk_lands_where_it_was_captured(self):
        t = tl()
        t.push(T0 + 0.3, A * 50)            # arrived at 300 ms -> covers 250..300
        self.assertEqual(t.pull(T0 + 0.5), Z * 250 + A * 50 + Z * 100)

    def test_jittery_chunks_stay_contiguous(self):
        t = tl()
        t.push(T0 + 0.30, A * 50)           # 250..300
        t.push(T0 + 0.36, B * 50)           # nominal 310..360, 10 ms late -> snaps to 300
        self.assertEqual(t.pull(T0 + 0.5), Z * 250 + A * 50 + B * 50 + Z * 50)

    def test_real_gap_is_filled_with_silence(self):
        t = tl()
        t.push(T0 + 0.30, A * 50)           # 250..300
        t.push(T0 + 0.45, B * 50)           # 400..450, 100 ms after A ended
        self.assertEqual(t.pull(T0 + 0.6), Z * 250 + A * 50 + Z * 100 + B * 50 + Z * 50)

    def test_overlapping_chunk_is_trimmed(self):
        t = tl()
        t.push(T0 + 0.30, A * 50)           # 250..300
        t.push(T0 + 0.31, B * 50)           # nominal 260..310 overlaps A by 40
        self.assertEqual(t.pull(T0 + 0.5), Z * 250 + A * 50 + B * 10 + Z * 90)

    def test_audio_older_than_what_was_pulled_is_dropped(self):
        t = tl()
        t.pull(T0 + 0.5)                    # frames 0..400 already sent
        t.push(T0 + 0.3, A * 50)            # 250..300 -- too late to place
        self.assertEqual(t.pull(T0 + 0.6), Z * 100)

    def test_chunk_straddling_a_pull_is_split(self):
        t = tl()
        t.push(T0 + 0.42, A * 50)           # 370..420
        self.assertEqual(t.pull(T0 + 0.5), Z * 370 + A * 30)
        self.assertEqual(t.pull(T0 + 0.6), A * 20 + Z * 80)

    def test_byte_math_uses_whole_frames(self):
        t = tl(frame_bytes=4)
        t.push(T0 + 0.3, A * 200)           # 50 frames of 4 bytes -> frames 250..300
        out = t.pull(T0 + 0.5)
        self.assertEqual(out, Z * 1000 + A * 200 + Z * 400)

    def test_pull_before_latency_window_returns_nothing(self):
        t = tl()
        self.assertEqual(t.pull(T0 + 0.05), b"")


if __name__ == "__main__":
    unittest.main()
