import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ffcmd as ffmpeg

FILTERS = """Filters:
 ... ddagrab           |->V       Grab Windows Desktop images using Desktop Duplication API
 .. scale_d3d11       V->V       Scale video using Direct3D11
 ... scale_cuda        V->V       GPU accelerated video resizer
"""
FILTERS_OLD = """ ... ddagrab           |->V       Grab Windows Desktop images using Desktop Duplication API
"""
ENCODERS = """ V....D h264_amf             AMD AMF H.264 Encoder (codec h264)
 V....D h264_nvenc           NVIDIA NVENC H.264 encoder (codec h264)
 V..... h264_qsv             H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (Intel Quick Sync Video acceleration) (codec h264)
 V....D hevc_nvenc           NVIDIA NVENC hevc encoder (codec hevc)
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
"""
T0 = 1793174664.123456


def rec(**kw):
    args = dict(ff="ff.exe", encoder="h264_nvenc", monitor=0, fps=60, scale=None, quality="normal",
                t0=T0, audio=[(r"\\.\pipe\lc_sys", 48000, 2)], segment_dir=r"C:\buf", wrap=70)
    args.update(kw)
    return ffmpeg.record_cmd(**args)


def after(cmd, flag):
    return cmd[cmd.index(flag) + 1]


class CapabilitiesTest(unittest.TestCase):
    def test_parses_filters_and_h264_encoders(self):
        caps = ffmpeg.parse_capabilities(FILTERS, ENCODERS)
        self.assertTrue(caps["ddagrab"])
        self.assertTrue(caps["scale_d3d11"])
        self.assertEqual(caps["encoders"], {"h264_amf", "h264_nvenc", "h264_qsv", "libx264"})

    def test_old_build_without_gpu_scaler(self):
        caps = ffmpeg.parse_capabilities(FILTERS_OLD, "")
        self.assertEqual((caps["ddagrab"], caps["scale_d3d11"], caps["encoders"]), (True, False, set()))

    def test_pick_prefers_gpu_scaler_and_skips_builds_without_ddagrab(self):
        cands = [("a.exe", {"ddagrab": False, "scale_d3d11": True, "encoders": set()}),
                 ("b.exe", {"ddagrab": True, "scale_d3d11": False, "encoders": set()}),
                 ("c.exe", {"ddagrab": True, "scale_d3d11": True, "encoders": set()})]
        self.assertEqual(ffmpeg.pick_ffmpeg(cands)[0], "c.exe")
        self.assertEqual(ffmpeg.pick_ffmpeg(cands[:2])[0], "b.exe")
        self.assertIsNone(ffmpeg.pick_ffmpeg(cands[:1]))


class ScaledSizeTest(unittest.TestCase):
    def test_downscales_keeping_aspect_with_even_sizes(self):
        self.assertEqual(ffmpeg.scaled_size(3840, 2160, "1080"), (1920, 1080))
        self.assertEqual(ffmpeg.scaled_size(2560, 1440, "720"), (1280, 720))
        self.assertEqual(ffmpeg.scaled_size(3440, 1440, "1080"), (2580, 1080))
        self.assertEqual(ffmpeg.scaled_size(2360, 1640, "1080"), (1554, 1080))

    def test_native_or_already_small_means_no_scaling(self):
        self.assertIsNone(ffmpeg.scaled_size(3840, 2160, "native"))
        self.assertIsNone(ffmpeg.scaled_size(1920, 1080, "1080"))
        self.assertIsNone(ffmpeg.scaled_size(1280, 720, "1080"))


class RecordCmdTest(unittest.TestCase):
    def test_video_is_wallclock_stamped_relative_to_t0(self):
        cmd = rec()
        i = cmd.index("-use_wallclock_as_timestamps")
        self.assertEqual(cmd[i:i + 7], ["-use_wallclock_as_timestamps", "1", "-itsoffset",
                                        "-1793174664.123456", "-f", "lavfi", "-i"])
        self.assertIn("-copyts", cmd)

    def test_gpu_capture_and_scale_for_nvenc(self):
        cmd = rec(monitor=1, scale=(1920, 1080))
        self.assertEqual(cmd[cmd.index("lavfi") + 2],
                         "ddagrab=output_idx=1:framerate=60,scale_d3d11=width=1920:height=1080:format=nv12")
        self.assertEqual(after(cmd, "-c:v"), "h264_nvenc")

    def test_no_scale_keeps_frames_on_gpu_untouched(self):
        cmd = rec(fps=30)
        self.assertEqual(cmd[cmd.index("lavfi") + 2], "ddagrab=output_idx=0:framerate=30")

    def test_cpu_fallback_downloads_frames_and_scales_in_software(self):
        cmd = rec(encoder="libx264", scale=(1280, 720))
        self.assertEqual(cmd[cmd.index("lavfi") + 2],
                         "ddagrab=output_idx=0:framerate=60,hwdownload,format=bgra,scale=1280:720,format=yuv420p")
        self.assertEqual(after(cmd, "-c:v"), "libx264")

    def test_qsv_maps_frames_into_quick_sync(self):
        cmd = rec(encoder="h264_qsv")
        self.assertEqual(cmd[cmd.index("lavfi") + 2],
                         "ddagrab=output_idx=0:framerate=60,hwmap=derive_device=qsv,format=qsv")

    def test_keyframe_every_second_so_segments_are_one_second(self):
        self.assertEqual(after(rec(fps=30), "-g"), "30")
        self.assertEqual(after(rec(fps=60), "-g"), "60")

    def test_higher_quality_means_lower_cq(self):
        cq = {q: int(after(rec(quality=q), "-cq")) for q in ("eco", "normal", "high")}
        self.assertLess(cq["high"], cq["normal"])
        self.assertLess(cq["normal"], cq["eco"])

    def test_single_audio_pipe_is_mapped_directly(self):
        cmd = rec()
        i = cmd.index(r"\\.\pipe\lc_sys")
        self.assertEqual(cmd[i - 9:i + 1], ["-thread_queue_size", "1024", "-f", "s16le", "-ar", "48000",
                                            "-ac", "2", "-i", r"\\.\pipe\lc_sys"])
        self.assertEqual([cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"], ["0:v", "1:a"])
        self.assertNotIn("-filter_complex", cmd)

    def test_two_audio_pipes_are_mixed(self):
        cmd = rec(audio=[(r"\\.\pipe\lc_sys", 48000, 2), (r"\\.\pipe\lc_mic", 44100, 1)])
        i = cmd.index(r"\\.\pipe\lc_mic")
        self.assertEqual(cmd[i - 9:i + 1], ["-thread_queue_size", "1024", "-f", "s16le", "-ar", "44100",
                                            "-ac", "1", "-i", r"\\.\pipe\lc_mic"])
        self.assertEqual(after(cmd, "-filter_complex"),
                         "[1:a][2:a]amix=inputs=2:duration=longest:normalize=0[a]")
        self.assertEqual([cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"], ["0:v", "[a]"])

    def test_no_audio_device_records_video_only(self):
        cmd = rec(audio=[])
        self.assertEqual([cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"], ["0:v"])
        self.assertIn("-an", cmd)

    def test_output_is_wrapping_one_second_ts_segments(self):
        cmd = rec(wrap=70)
        self.assertEqual(cmd[cmd.index("segment") - 1:cmd.index("-segment_list")],
                         ["-f", "segment", "-segment_time", "1", "-segment_format", "mpegts",
                          "-segment_wrap", "70", "-reset_timestamps", "0"])
        self.assertEqual(cmd[-1], os.path.join(r"C:\buf", "seg_%03d.ts"))

    def test_segment_list_never_names_a_file_about_to_be_recycled(self):
        # the segment being written reuses the oldest name, so the list must stay shorter than the ring
        cmd = rec(wrap=70)
        self.assertEqual((after(cmd, "-segment_list"), after(cmd, "-segment_list_type"),
                          after(cmd, "-segment_list_size")),
                         (os.path.join(r"C:\buf", "segments.csv"), "csv", "68"))


PROBE = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':
  Duration: 00:01:31.02, start: 0.000000, bitrate: 1165 kb/s
  Stream #0:0[0x1](und): Video: h264 (Main) (avc1 / 0x31637661), yuvj420p(pc, bt709, progressive), 1920x1080 [SAR 1:1 DAR 16:9], 1159 kb/s, 59.94 fps, 60 tbr, 15360 tbn (default)
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 160 kb/s (default)
"""


class MediaInfoTest(unittest.TestCase):
    def test_reads_duration_size_and_fps(self):
        self.assertEqual(ffmpeg.parse_media_info(PROBE),
                         {"duration": 91.02, "width": 1920, "height": 1080, "fps": 60})

    def test_garbage_gives_none(self):
        self.assertIsNone(ffmpeg.parse_media_info("x.mp4: Invalid data found when processing input"))


class ConcatAndCompressTest(unittest.TestCase):
    def test_concat_joins_ts_bytes_and_remuxes(self):
        cmd = ffmpeg.concat_cmd("ff.exe", [r"C:\b\seg_001.ts", r"C:\b\seg_002.ts"], r"C:\out.mp4")
        self.assertEqual(after(cmd, "-i"), r"concat:C:\b\seg_001.ts|C:\b\seg_002.ts")
        self.assertEqual(after(cmd, "-c"), "copy")
        self.assertEqual(cmd[-1], r"C:\out.mp4")

    def test_compress_uses_plan_numbers(self):
        plan = {"video_kbps": 2304, "audio_kbps": 96, "height": 720, "fps": 60}
        cmd = ffmpeg.compress_cmd("ff.exe", "in.mp4", "out.mp4", plan, "h264_nvenc")
        self.assertEqual((after(cmd, "-b:v"), after(cmd, "-maxrate"), after(cmd, "-b:a"), after(cmd, "-vf")),
                         ("2304k", "2304k", "96k", "scale=-2:720,fps=60"))
        self.assertEqual(after(cmd, "-c:v"), "h264_nvenc")
        self.assertEqual(cmd[-1], "out.mp4")

    def test_compress_on_cpu_when_no_gpu_encoder(self):
        plan = {"video_kbps": 536, "audio_kbps": 64, "height": 360, "fps": 30}
        cmd = ffmpeg.compress_cmd("ff.exe", "in.mp4", "out.mp4", plan, "libx264")
        self.assertEqual((after(cmd, "-c:v"), after(cmd, "-b:v")), ("libx264", "536k"))


if __name__ == "__main__":
    unittest.main()
