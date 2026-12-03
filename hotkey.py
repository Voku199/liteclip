"""Global hotkey: "Alt+F10"-style strings -> Win32 RegisterHotKey.

RegisterHotKey needs no keyboard hook, so anti-cheat has nothing to complain
about. Games that read the keyboard through Raw Input with RIDEV_NOHOTKEYS (or
their own hook) swallow WM_HOTKEY while they have focus, so the listener also
polls GetAsyncKeyState - still no hook, and the game can't hide key state.
"""
import ctypes
import logging
import threading
import time
from ctypes import wintypes

log = logging.getLogger(__name__)

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

_MODS = {"alt": ("Alt", MOD_ALT), "ctrl": ("Ctrl", MOD_CONTROL), "control": ("Ctrl", MOD_CONTROL),
         "shift": ("Shift", MOD_SHIFT), "win": ("Win", MOD_WIN)}
_MOD_ORDER = ["Ctrl", "Alt", "Shift", "Win"]

_KEYS = {f"f{i}": (f"F{i}", 0x6F + i) for i in range(1, 25)}
_KEYS.update({f"num{i}": (f"Num{i}", 0x60 + i) for i in range(10)})
_KEYS.update({"insert": ("Insert", 0x2D), "delete": ("Delete", 0x2E), "home": ("Home", 0x24),
              "end": ("End", 0x23), "pageup": ("PageUp", 0x21), "pagedown": ("PageDown", 0x22),
              "pause": ("Pause", 0x13), "scrolllock": ("ScrollLock", 0x91)})
_TYPING = {chr(c).lower(): (chr(c), c) for c in range(ord("A"), ord("Z") + 1)}
_TYPING.update({str(d): (str(d), 0x30 + d) for d in range(10)})


def _split(text):
    parts = [p.strip().lower() for p in (text or "").split("+") if p.strip()]
    mods, mod_names, key = 0, set(), None
    for p in parts:
        if p in _MODS:
            name, bit = _MODS[p]
            mods |= bit
            mod_names.add(name)
        elif key is None and (p in _KEYS or p in _TYPING):
            key = p
        else:
            raise ValueError(f"Neznámá klávesa: {p}")
    if key is None:
        raise ValueError("Chybí klávesa (jen modifikátor nestačí)")
    if key in _TYPING and not mods & (MOD_ALT | MOD_CONTROL | MOD_WIN):
        raise ValueError("Písmeno nebo číslice potřebuje Ctrl, Alt nebo Win, jinak by žrala psaní")
    return mods, mod_names, key


def parse_hotkey(text):
    """-> (modifiers for RegisterHotKey, virtual-key code)."""
    mods, _, key = _split(text)
    vk = (_KEYS.get(key) or _TYPING[key])[1]
    return mods | MOD_NOREPEAT, vk


def normalize_hotkey(text):
    _, names, key = _split(text)
    label = (_KEYS.get(key) or _TYPING[key])[0]
    return "+".join([m for m in _MOD_ORDER if m in names] + [label])


class HotkeyTaken(Exception):
    pass


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.GetAsyncKeyState.restype = ctypes.c_short
WM_QUIT, WM_HOTKEY, WM_REBIND = 0x0012, 0x0312, 0x8001
QS_ALLINPUT, PM_REMOVE = 0x04FF, 0x1
_ID = 1
POLL_MS = 20
DEBOUNCE = 0.4          # WM_HOTKEY and the poll both see one press
_MOD_VKS = [(MOD_ALT, 0x12), (MOD_CONTROL, 0x11), (MOD_SHIFT, 0x10), (MOD_WIN, (0x5B, 0x5C))]


def _register(combo):
    return _user32.RegisterHotKey(None, _ID, *combo)


def _unregister():
    _user32.UnregisterHotKey(None, _ID)


def _down(vk, recent=False):
    state = _user32.GetAsyncKeyState(vk)
    return bool(state & 0x8000 or (recent and state & 1))   # bit 0: tapped since last poll


def combo_down(combo):
    mods, vk = combo
    for bit, vks in _MOD_VKS:
        if mods & bit and not any(_down(v) for v in (vks if isinstance(vks, tuple) else (vks,))):
            return False
    return _down(vk, recent=True)


class HotkeyListener:
    """Owns one global hotkey. RegisterHotKey binds to the calling thread's
    message queue, so every (re)registration is marshalled onto our thread."""

    def __init__(self, on_press):
        self.on_press = on_press
        self._tid = None
        self._thread = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._current = None      # (mods, vk) registered right now
        self._request = None
        self._reply = threading.Event()
        self._error = None
        self._held = False        # combo down at the last poll
        self._last_fire = 0.0

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(2)

    def set(self, text):
        combo = parse_hotkey(text)
        with self._lock:
            self._request, self._error = combo, None
            self._reply.clear()
            _user32.PostThreadMessageW(self._tid, WM_REBIND, 0, 0)
            if not self._reply.wait(2):
                raise RuntimeError("hotkey thread not responding")
            if self._error:
                raise self._error

    def stop(self):
        if self._thread and self._thread.is_alive():
            _user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(2)

    def _loop(self):
        self._tid = _kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # creates the queue
        self._ready.set()
        while True:
            _user32.MsgWaitForMultipleObjects(0, None, False, POLL_MS, QS_ALLINPUT)
            while _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_QUIT:
                    if self._current:
                        _unregister()
                    return
                if msg.message == WM_HOTKEY and msg.wParam == _ID:
                    self._fire()
                elif msg.message == WM_REBIND:
                    self._rebind()
            held = bool(self._current) and combo_down(self._current)
            if held and not self._held:
                self._fire()
            self._held = held

    def _fire(self):
        now = time.monotonic()
        if now - self._last_fire < DEBOUNCE:
            return
        self._last_fire = now
        try:
            self.on_press()
        except Exception:
            log.exception("hotkey callback failed")

    def _rebind(self):
        old, new = self._current, self._request
        if old:
            _unregister()
        if _register(new):
            self._current = new
        else:
            self._error = HotkeyTaken("Tuhle zkratku už používá jiný program")
            self._current = old if old and _register(old) else None
        self._held = bool(self._current) and combo_down(self._current)   # no fire for a key already down
        self._reply.set()
