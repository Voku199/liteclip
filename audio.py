"""Sound for the recorder: WASAPI capture (PortAudio via PyAudioWPatch) laid
on an AudioTimeline and streamed to ffmpeg through a named pipe."""
import ctypes
import logging
import threading
import time
import uuid
from ctypes import wintypes

import pyaudiowpatch as pa
import pywintypes
import win32file
import win32pipe

from timeline import AudioTimeline

log = logging.getLogger(__name__)


class PipeFeed:
    """Named pipe that ffmpeg opens like a file; we write the timeline into
    it every 10 ms."""

    def __init__(self, name, timeline):
        self.path = rf"\\.\pipe\{name}"
        self.timeline = timeline
        self._h = win32pipe.CreateNamedPipe(
            self.path, win32pipe.PIPE_ACCESS_OUTBOUND,
            win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_WAIT, 1, 1 << 20, 0, 0, None)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"feed-{name}", daemon=True)
        self._thread.start()

    def _run(self):
        try:
            try:
                win32pipe.ConnectNamedPipe(self._h, None)
            except pywintypes.error as e:
                if e.winerror != 535:            # ERROR_PIPE_CONNECTED is fine
                    return
            while not self._stop.is_set():
                data = self.timeline.pull(time.time())
                if data:
                    win32file.WriteFile(self._h, data)
                self._stop.wait(0.01)
        except pywintypes.error:
            pass                                 # ffmpeg went away
        finally:
            win32file.CloseHandle(self._h)

    def close(self):
        self._stop.set()
        try:                                     # wake ConnectNamedPipe if ffmpeg never came
            win32file.CreateFile(self.path, win32file.GENERIC_READ, 0, None,
                                 win32file.OPEN_EXISTING, 0, None).Close()
        except pywintypes.error:
            pass
        self._thread.join(2)


class Capture:
    """One WASAPI stream (loopback or microphone) pushing into a timeline."""

    def __init__(self, audio, device, t0):
        self.rate = int(device["defaultSampleRate"])
        self.channels = device["maxInputChannels"]
        self.timeline = AudioTimeline(self.rate, 2 * self.channels, t0)
        self.stream = audio.open(format=pa.paInt16, channels=self.channels, rate=self.rate, input=True,
                                 input_device_index=device["index"], frames_per_buffer=self.rate // 100,
                                 stream_callback=self._callback)

    def _callback(self, data, frames, info, status):
        self.timeline.push(time.time(), data)
        return None, pa.paContinue

    def close(self):
        try:
            self.stream.stop_stream()
            self.stream.close()
        except OSError:
            pass


def loopback_device(audio):
    try:
        dev = audio.get_default_wasapi_loopback()
    except (OSError, LookupError):
        return None
    return dev if 0 < dev["maxInputChannels"] <= 8 else None


def _wasapi_inputs(audio):
    api = audio.get_host_api_info_by_type(pa.paWASAPI)
    for i in range(audio.get_device_count()):
        d = audio.get_device_info_by_index(i)
        if d["hostApi"] == api["index"] and d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice"):
            yield d


def mic_device(audio, name=""):
    try:
        inputs = list(_wasapi_inputs(audio))
        if name:
            for d in inputs:
                if d["name"] == name:
                    return d
        default = audio.get_host_api_info_by_type(pa.paWASAPI)["defaultInputDevice"]
        return audio.get_device_info_by_index(default) if default >= 0 else None
    except (OSError, LookupError):
        return None


def list_mics():
    audio = pa.PyAudio()
    try:
        return [d["name"] for d in _wasapi_inputs(audio)]
    finally:
        audio.terminate()


# ── default device id via Core Audio (cheap, no PortAudio re-init) ──────────

_ole32 = ctypes.WinDLL("ole32")


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text):
        u = uuid.UUID(text)
        return cls(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))


_CLSID_ENUM = _GUID.of("BCDE0395-E52F-467C-8E3D-C4579291692E")
_IID_ENUM = _GUID.of("A95664D2-9614-4F35-A746-DE8DB63617E6")


def _vcall(obj, index, restype, *argtypes):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def default_device_id(flow=0):
    """Endpoint id of the default output (flow=0) or input (flow=1) device."""
    _ole32.CoInitializeEx(None, 0)
    enum, dev, sid = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_wchar_p()
    try:
        if _ole32.CoCreateInstance(ctypes.byref(_CLSID_ENUM), None, 0x17, ctypes.byref(_IID_ENUM),
                                   ctypes.byref(enum)) != 0:
            return None
        get_default = _vcall(enum, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
        if get_default(enum, flow, 0, ctypes.byref(dev)) != 0:
            return None
        if _vcall(dev, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_wchar_p))(dev, ctypes.byref(sid)) != 0:
            return None
        return sid.value
    finally:
        if sid:
            _ole32.CoTaskMemFree(sid)
        for obj in (dev, enum):
            if obj:
                _vcall(obj, 2, ctypes.c_ulong)(obj)
