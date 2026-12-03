"""Thin ctypes wrappers for the few Windows things we need. No pywin32 here
so the core process stays small."""
import ctypes
import os
import struct
import subprocess
import time
import uuid
import winreg
import winsound
from ctypes import wintypes

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_ole32 = ctypes.WinDLL("ole32")

_k32.GlobalAlloc.restype = ctypes.c_void_p
_k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_k32.GlobalLock.restype = ctypes.c_void_p
_k32.GlobalLock.argtypes = [ctypes.c_void_p]
_k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
_k32.GlobalFree.argtypes = [ctypes.c_void_p]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.CreateMutexW.restype = wintypes.HANDLE
_u32.SetClipboardData.restype = ctypes.c_void_p
_u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
_u32.GetClipboardData.restype = ctypes.c_void_p
_u32.GetForegroundWindow.restype = wintypes.HWND
_u32.FindWindowW.restype = wintypes.HWND

CF_UNICODETEXT, CF_HDROP = 13, 15
GMEM_MOVEABLE = 0x2
PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_VM_READ = 0x1000, 0x10
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


# ── clipboard ───────────────────────────────────────────────────────────────

def _open_clipboard():
    for _ in range(20):                 # another app may hold it for a moment
        if _u32.OpenClipboard(None):
            return
        time.sleep(0.05)
    raise OSError("Schránku drží jiný program")


def _set(fmt, data):
    h = _k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    p = _k32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    _k32.GlobalUnlock(h)
    if not _u32.SetClipboardData(fmt, h):
        _k32.GlobalFree(h)
        raise ctypes.WinError(ctypes.get_last_error())


def copy_files_to_clipboard(paths):
    """Same as Ctrl+C in Explorer, so Ctrl+V in Discord attaches the file."""
    files = ("\0".join(os.path.abspath(p) for p in paths) + "\0\0").encode("utf-16-le")
    dropfiles = struct.pack("<IiiII", 20, 0, 0, 0, 1)      # pFiles, pt, fNC, fWide
    _open_clipboard()
    try:
        _u32.EmptyClipboard()
        _set(CF_HDROP, dropfiles + files)
        _set(_u32.RegisterClipboardFormatW("Preferred DropEffect"), struct.pack("<I", 1))   # copy
    finally:
        _u32.CloseClipboard()


def get_clipboard_text():
    _open_clipboard()
    try:
        h = _u32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = _k32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            _k32.GlobalUnlock(h)
    finally:
        _u32.CloseClipboard()


def set_clipboard_text(text):
    _open_clipboard()
    try:
        _u32.EmptyClipboard()
        _set(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
    finally:
        _u32.CloseClipboard()


# ── processes & windows ─────────────────────────────────────────────────────

class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def process_memory(pid):
    """Working set in MB (what people read as 'RAM'), or None if gone."""
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
    if not h:
        return None
    try:
        pmc = _PMC(cb=ctypes.sizeof(_PMC))
        if not _psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return None
        return round(pmc.WorkingSetSize / 1048576, 1)
    finally:
        _k32.CloseHandle(h)


def _exe_of(pid):
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _k32.CloseHandle(h)


def foreground_app():
    """(window title, exe path) of whatever has focus -- the game, usually."""
    hwnd = _u32.GetForegroundWindow()
    if not hwnd:
        return "", ""
    n = _u32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _u32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return buf.value, _exe_of(pid.value)


def focus_window(title):
    hwnd = _u32.FindWindowW(None, title)
    if not hwnd:
        return False
    _u32.ShowWindow(hwnd, 9)            # SW_RESTORE
    _u32.SetForegroundWindow(hwnd)
    return True


def single_instance(name):
    """Mutex handle when we're the first, None when another copy runs."""
    h = _k32.CreateMutexW(None, False, "Local\\" + name)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        _k32.CloseHandle(h)
        return None
    return h


# ── shell ───────────────────────────────────────────────────────────────────

class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


def videos_folder():
    g = uuid.UUID("18989B1D-99B5-455B-841C-AB7C74E4DDFC")     # FOLDERID_Videos
    guid = _GUID(g.fields[0], g.fields[1], g.fields[2], (ctypes.c_ubyte * 8)(*g.bytes[8:]))
    p = ctypes.c_wchar_p()
    if _shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(p)) != 0:
        return os.path.join(os.path.expanduser("~"), "Videos")
    try:
        return p.value
    finally:
        _ole32.CoTaskMemFree(p)


def open_path(path):
    os.startfile(path)


def reveal(path):
    subprocess.Popen(f'explorer /select,"{path}"')


class _SHFILEOP(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", wintypes.WORD), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def recycle(path):
    """Into the Recycle Bin, never gone for good."""
    op = _SHFILEOP(None, 3, os.path.abspath(path) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400)  # ALLOWUNDO|NOCONFIRM|SILENT|NOERRORUI
    if _shell32.SHFileOperationW(ctypes.byref(op)) != 0 or op.fAnyOperationsAborted:
        raise OSError(f"Nepodařilo se přesunout do koše: {path}")


def play_sound(path):
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except RuntimeError:
        pass


def get_autostart(name="LiteClip"):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def set_autostart(enabled, command, name="LiteClip"):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
