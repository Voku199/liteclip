"""Glue between the recorder, the hotkey, the tray and the window's API."""
import io
import json
import logging
import math
import os
import queue
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime

import autoclip
import config
import ffcmd
import media
import winutil
from audio import list_mics
from clips import clip_filename, game_label, list_clips, safe_clip_path, unique_path
from hotkey import HotkeyListener, HotkeyTaken, normalize_hotkey
from recorder import Recorder, RecorderError
from server import Server

log = logging.getLogger(__name__)

HERE = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(HERE, "web")
UI_SCRIPT = os.path.join(HERE, "ui.py")
APP_SCRIPT = os.path.join(HERE, "app.py")
FROZEN = getattr(sys, "frozen", False)          # LiteClip.exe: the same exe is both the core and the window
WINDOW_TITLE = "Lite Clip"
CAPTURE_KEYS = ("clip_seconds", "quality", "fps", "resolution", "monitor", "mic", "ffmpeg")
COMPACT_WAIT = 15 * 60          # longest "→ Discord"/"Otevřít" waits for a clip being compacted
AUTO_POST = 4.0                 # an automatic clip keeps this many seconds after the last kill
AUTO_LEAD = 3.0                 # ...and at least this many before the first one


def needs_restart(old, new):
    if any(old[k] != new[k] for k in CAPTURE_KEYS):
        return True
    return new["mic"] and old["mic_device"] != new["mic_device"]


def pythonw():
    w = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return w if os.path.isfile(w) else sys.executable


def window_command(url):
    if FROZEN:
        return [sys.executable, "--ui", url, WINDOW_TITLE]
    return [pythonw(), UI_SCRIPT, url, WINDOW_TITLE]


def autostart_command():
    if FROZEN:
        return f'"{sys.executable}" --hidden'
    return f'"{pythonw()}" "{APP_SCRIPT}" --hidden'


def _tone_wav(path, notes, volume=0.18):
    """Tiny synthesized cue so we don't ship audio files."""
    rate, frames = 44100, bytearray()
    for freq, dur in notes:
        n = int(rate * dur)
        for i in range(n):
            env = min(1.0, i / 400) * (1 - i / n) ** 2
            frames += struct.pack("<h", int(32767 * volume * env * math.sin(2 * math.pi * freq * i / rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    with open(path, "wb") as f:
        f.write(buf.getvalue())


class Core:
    def __init__(self, cfg_path=config.SETTINGS_PATH, data_dir=config.DATA_DIR, port=9981):
        self.cfg_path = cfg_path
        self.data_dir = data_dir
        self.default_folder = os.path.join(winutil.videos_folder(), "Clipy")
        self.cfg = config.load(cfg_path, self.default_folder)
        self.token = secrets.token_urlsafe(24)
        self.server = Server(self, WEB_DIR, port=port, token=self.token)
        self.hotkey = HotkeyListener(self.save_clip)
        self.hotkey_error = None
        self.env = None                  # ffmpeg path, caps, encoder, monitors
        self.env_error = None
        self.recorder = None
        self.paused = False
        self.saving = False
        self.on_quit = None
        self._event = {"id": 0}
        self._ui = None
        self._quitting = False
        self._lock = threading.RLock()
        self._sounds = {}
        self._compacting = {}            # clip path key -> (file name, Event set once it's compacted)
        self._compact_queue = queue.Queue()
        self._compact_thread = None
        self.burst = autoclip.Burst(post=AUTO_POST)
        self.cs2 = autoclip.Cs2Tracker()
        self.lol = autoclip.LolWatcher(lambda label: self.auto_hit("League of Legends", label))
        self.gsi_token = None            # stable across runs: it's written into CS2's cfg folder
        self._auto_thread = None

    # ── lifecycle ───────────────────────────────────────────────────────────

    def start(self, show_ui=True):
        os.makedirs(self.data_dir, exist_ok=True)
        self._make_sounds()
        self._clean_cache()
        media.clean_parts(self.cfg["folder"])
        self.server.start()
        runtime = os.path.join(self.data_dir, "runtime.json")
        with open(runtime, "w", encoding="utf-8") as f:
            json.dump({"port": self.server.port, "token": self.token, "pid": os.getpid()}, f)
        self.hotkey.start()
        try:
            self.hotkey.set(self.cfg["hotkey"])
        except HotkeyTaken as e:
            self.hotkey_error = str(e)
        threading.Thread(target=self._prepare, name="prepare", daemon=True).start()
        self.gsi_token = self._load_gsi_token()
        self._auto_thread = threading.Thread(target=self._auto_loop, name="autoclip", daemon=True)
        self._auto_thread.start()
        self._apply_auto_clip()
        if show_ui:
            self.show_ui()

    def quit(self):
        with self._lock:
            if self._quitting:
                return
            self._quitting = True
        if self._ui and self._ui.poll() is None:
            self._ui.terminate()
        if self.recorder:
            self.recorder.stop()
        self.lol.stop()
        self.hotkey.stop()
        self.server.stop()
        if self.on_quit:
            self.on_quit()

    def request_quit(self):
        """From the window: answer the HTTP call first, then tear down."""
        threading.Timer(0.2, self.quit).start()
        return {"ok": True}

    def _prepare(self):
        try:
            env = self._probe()
        except Exception as e:                   # never leave the app stuck on "starting"
            log.exception("probe failed")
            env, self.env_error = None, f"Start selhal: {e}"
        with self._lock:
            if self._quitting or not env:
                return
            self.env = env
            self.recorder = Recorder(env["ffmpeg"], env["encoder"], os.path.join(self.data_dir, "buffer"))
            if not self.paused:
                self._start_recording()

    def _probe(self):
        cache = os.path.join(self.data_dir, "probe.json")
        override = self.cfg["ffmpeg"]
        found = None
        try:
            with open(cache, encoding="utf-8") as f:
                c = json.load(f)
            st = os.stat(c["ffmpeg"])
            if [st.st_size, st.st_mtime] == c["stamp"] and (not override or override == c["ffmpeg"]):
                found = c["ffmpeg"], dict(c["caps"], encoders=set(c["caps"]["encoders"])), c["encoder"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if not found:
            hit = ffcmd.find_ffmpeg(override)
            if not hit:
                self.env_error = "Nenašel jsem ffmpeg s podporou ddagrab. Nainstaluj ho: winget install Gyan.FFmpeg"
                return None
            ff, caps = hit
            enc = ffcmd.pick_encoder(ff, caps)
            if not enc:
                self.env_error = "ffmpeg neumí kódovat obraz ani na grafice, ani na procesoru"
                return None
            found = ff, caps, enc
            st = os.stat(ff)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({"ffmpeg": ff, "stamp": [st.st_size, st.st_mtime],
                           "caps": dict(caps, encoders=sorted(caps["encoders"])), "encoder": enc}, f)
        ff, caps, enc = found
        monitors = ffcmd.probe_monitors(ff)
        if not monitors:
            self.env_error = "Nepodařilo se zachytit žádný monitor"
            return None
        self.env_error = None
        log.info("ffmpeg=%s encoder=%s monitors=%s", ff, enc, monitors)
        return {"ffmpeg": ff, "caps": caps, "encoder": enc, "monitors": monitors}

    def _start_recording(self):
        env, cfg = self.env, self.cfg
        mon = next((m for m in env["monitors"] if m["index"] == cfg["monitor"]), env["monitors"][0])
        can_scale = env["caps"]["scale_d3d11"] or env["encoder"] == "libx264"
        scale = ffcmd.scaled_size(mon["width"], mon["height"], cfg["resolution"]) if can_scale else None
        self.recorder.start(monitor=mon["index"], fps=cfg["fps"], scale=scale, quality=cfg["quality"],
                            seconds=cfg["clip_seconds"], mic=cfg["mic"], mic_device=cfg["mic_device"])

    def _make_sounds(self):
        d = os.path.join(self.data_dir, "sounds")
        os.makedirs(d, exist_ok=True)
        for name, notes in {"saved": [(880, 0.07), (1318.5, 0.16)], "error": [(220, 0.25)]}.items():
            p = os.path.join(d, name + ".wav")
            if not os.path.exists(p):
                _tone_wav(p, notes)
            self._sounds[name] = p

    def _clean_cache(self):
        cutoff = time.time() - 3 * 86400
        for sub in ("discord", "thumbs"):
            root = os.path.join(self.data_dir, sub)
            if not os.path.isdir(root):
                continue
            for entry in os.scandir(root):
                try:
                    if entry.stat().st_mtime < cutoff:
                        shutil.rmtree(entry.path) if entry.is_dir() else os.remove(entry.path)
                except OSError:
                    pass

    def _notify(self, kind, text, name=None):
        with self._lock:
            self._event = {"id": self._event["id"] + 1, "kind": kind, "text": text, "name": name,
                           "time": time.time()}

    # ── API (window, tray, hotkey) ──────────────────────────────────────────

    def state(self):
        with self._lock:
            if self.env_error:
                st, err = "error", self.env_error
            elif not self.recorder:
                st, err = "starting", None
            elif self.paused:
                st, err = "paused", None
            else:
                rs = self.recorder.status()
                st, err = ("starting" if rs["state"] == "idle" else rs["state"]), rs["error"]
            pids = self.recorder.pids() if self.recorder else []
            compacting = [name for name, _ in self._compacting.values()]
            return {
                "state": st, "error": err, "saving": self.saving, "event": dict(self._event),
                "compacting": compacting,
                "hotkey": self.cfg["hotkey"], "hotkey_error": self.hotkey_error,
                "clip_seconds": self.cfg["clip_seconds"], "folder": self.cfg["folder"],
                "encoder": self.env["encoder"] if self.env else None,
                "memory": {"core": winutil.process_memory(os.getpid()) or 0,
                           "ffmpeg": round(sum(winutil.process_memory(p) or 0 for p in pids), 1)},
            }

    def clips(self):
        return list_clips(self.cfg["folder"])[:300]

    def settings(self):
        return dict(self.cfg)

    def options(self):
        env = self.env or {}
        try:
            mics = list_mics()
        except OSError:
            mics = []
        return {"monitors": env.get("monitors", []), "mics": mics, "encoder": env.get("encoder"),
                "ffmpeg": env.get("ffmpeg"), "choices": config.CHOICES}

    def save_clip(self):
        with self._lock:
            if self.saving:
                return {"ok": False}
            self.saving = True
        threading.Thread(target=self._save, args=(time.time(),), name="save", daemon=True).start()
        return {"ok": True}

    def _save(self, press, game=None, label=None):
        """label set = an automatic clip (game is then known, not guessed from the focused window)."""
        try:
            if not self.recorder or self.paused:
                raise RecorderError("Nahrávání neběží" + (" (je pozastavené)" if self.paused else ""))
            if not game:
                title, exe = winutil.foreground_app()
                game = game_label(title, exe)
            if label:
                game = f"{game} – {label}"
            os.makedirs(self.cfg["folder"], exist_ok=True)
            out = unique_path(self.cfg["folder"], clip_filename(game, datetime.fromtimestamp(press)))
            self.recorder.save(press, self.cfg["clip_seconds"], out)
            winutil.play_sound(self._sounds.get("saved", ""))
            self._notify("saved", f"{'Auto clip' if label else 'Uloženo'}: {game}", os.path.basename(out))
            log.info("clip saved: %s", out)
            self._queue_compact(out)
        except (RecorderError, OSError) as e:
            log.warning("save failed: %s", e)
            winutil.play_sound(self._sounds.get("error", ""))
            self._notify("error", str(e))
        finally:
            with self._lock:
                self.saving = False

    # ── automatic clips: a kill in LoL/CS2 saves a clip by itself ──────────

    def _load_gsi_token(self):
        path = os.path.join(self.data_dir, "gsi_token")
        try:
            with open(path, encoding="ascii") as f:
                token = f.read().strip()
            if len(token) >= 16:
                return token
        except (OSError, ValueError):
            pass
        token = secrets.token_urlsafe(18)
        with open(path, "w", encoding="ascii") as f:
            f.write(token)
        return token

    def _apply_auto_clip(self):
        if self.cfg["auto_clip"]:
            self.lol.start()
            work = lambda: autoclip.install_cs2(self.server.port, self.gsi_token)    # noqa: E731
        else:
            self.lol.stop()
            work = autoclip.remove_cs2
        threading.Thread(target=work, name="cs2-cfg", daemon=True).start()

    def auto_hit(self, game, label, now=None):
        with self._lock:
            if not self.cfg["auto_clip"] or self.paused or not self.recorder:
                return
            self.burst.max_span = max(AUTO_POST + 1, self.cfg["clip_seconds"] - AUTO_LEAD)
            self.burst.hit(game, label, time.time() if now is None else now)
        log.info("auto clip event: %s %s", game, label)

    def cs2_gsi(self, payload):
        """POST /gsi/cs2 from the game. False = wrong token."""
        auth = payload.get("auth") if isinstance(payload, dict) else None
        given = auth.get("token") if isinstance(auth, dict) else None
        if not (isinstance(given, str) and self.gsi_token
                and secrets.compare_digest(given.encode(), self.gsi_token.encode())):
            return False
        label = self.cs2.update(payload)
        if label:
            self.auto_hit("CS2", label)
        return True

    def auto_tick(self, now=None):
        """Save the burst's clip once it's due. Returns True when one was saved."""
        with self._lock:
            if self.saving:
                return False                     # F8 clip in progress: ours stays due, try again
            due = self.burst.due(time.time() if now is None else now)
            if not due:
                return False
            self.saving = True
        press, game, label = due
        self._save(press, game, label)
        return True

    def _auto_loop(self):
        while not self._quitting:
            try:
                self.auto_tick()
            except Exception:
                log.exception("auto clip failed")
            time.sleep(0.25)

    # ── compaction: a fresh clip is swapped for its Discord-sized version ──

    @staticmethod
    def _key(path):
        return os.path.normcase(os.path.abspath(path))

    def _queue_compact(self, path):
        with self._lock:
            if not self.cfg["compact"] or not self.env:
                return
            self._compacting[self._key(path)] = (os.path.basename(path), threading.Event())
            job = (path, self.env["ffmpeg"], self.env["encoder"], self.cfg["discord_mb"])
            self._compact_queue.put(job)
            if not self._compact_thread:
                self._compact_thread = threading.Thread(target=self._compact_worker, name="compact", daemon=True)
                self._compact_thread.start()

    def _compact_worker(self):
        while True:                                  # one clip at a time
            path, ff, encoder, limit_mb = self._compact_queue.get()
            replaced = False
            try:
                replaced = media.compact_clip(ff, encoder, path, limit_mb)
            except Exception:
                log.exception("compacting %s failed", path)
            finally:
                with self._lock:
                    _, ev = self._compacting.pop(self._key(path), (None, None))
                if ev:
                    ev.set()
            if replaced:
                self._notify("compacted", "", os.path.basename(path))

    def _wait_compact(self, path, timeout=COMPACT_WAIT):
        with self._lock:
            _, ev = self._compacting.get(self._key(path), (None, None))
        if ev:
            ev.wait(timeout)

    def _clip(self, name):
        path = safe_clip_path(self.cfg["folder"], name)
        if not path:
            raise ValueError("Clip neexistuje")
        return path

    def discord(self, name):
        path = self._clip(name)
        self._wait_compact(path)                     # then the small file is what gets pasted
        if not self.env:
            raise ValueError("ffmpeg ještě není připravený")
        out, compressed = media.prepare_for_discord(self.env["ffmpeg"], self.env["encoder"], path,
                                                    self.cfg["discord_mb"], os.path.join(self.data_dir, "discord"))
        winutil.copy_files_to_clipboard([out])
        return {"ok": True, "compressed": compressed, "size": os.path.getsize(out)}

    def thumb(self, name):
        path = safe_clip_path(self.cfg["folder"], name)
        if not path or not self.env:
            raise LookupError(name)
        return media.make_thumb(self.env["ffmpeg"], path, os.path.join(self.data_dir, "thumbs"))

    def open_clip(self, name):
        path = self._clip(name)
        self._wait_compact(path)                     # a player would keep the original from being replaced
        winutil.open_path(path)

    def reveal(self, name):
        winutil.reveal(self._clip(name))

    def delete(self, name):
        path = self._clip(name)
        self._wait_compact(path)                     # ffmpeg is reading it until then
        try:
            winutil.recycle(path)
        except OSError as e:
            raise ValueError(str(e))

    def open_folder(self):
        os.makedirs(self.cfg["folder"], exist_ok=True)
        winutil.open_path(self.cfg["folder"])

    def set_paused(self, paused):
        if not isinstance(paused, bool):
            raise ValueError("paused musí být true/false")
        with self._lock:
            self.paused = paused
            if not self.recorder:
                return {"paused": paused}
            if paused:
                self.recorder.stop()
            else:
                self._start_recording()
        return {"paused": paused}

    def update_settings(self, data):
        with self._lock:
            old = dict(self.cfg)
            raw = dict(old, **data)
            if "hotkey" in data:
                raw["hotkey"] = normalize_hotkey(data["hotkey"])       # ValueError -> 400 with reason
            new = config.sanitize(raw, self.default_folder)
            if new["hotkey"] != old["hotkey"]:
                try:
                    self.hotkey.set(new["hotkey"])
                    self.hotkey_error = None
                except HotkeyTaken as e:
                    raise ValueError(str(e))
            if new["folder"] != old["folder"]:
                try:
                    os.makedirs(new["folder"], exist_ok=True)
                except OSError:
                    raise ValueError("Do téhle složky nejde zapisovat")
            if new["autostart"] != old["autostart"]:
                winutil.set_autostart(new["autostart"], autostart_command())
            config.save(self.cfg_path, new)
            self.cfg = new
            if new["auto_clip"] != old["auto_clip"]:
                self._apply_auto_clip()
            if new["ffmpeg"] != old["ffmpeg"]:
                if self.recorder:
                    self.recorder.stop()
                self.recorder, self.env = None, None
                threading.Thread(target=self._prepare, daemon=True).start()
            elif self.recorder and not self.paused and needs_restart(old, new):
                self._start_recording()
            return dict(new)

    def show_ui(self):
        with self._lock:
            if self._ui and self._ui.poll() is None:
                winutil.focus_window(WINDOW_TITLE)
                return
            self._ui = subprocess.Popen(window_command(self.server.url), creationflags=ffcmd.NO_WINDOW)
