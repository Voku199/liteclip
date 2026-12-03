"""Lite Clip -- a light replay buffer for games.

    python app.py            start (opens the window)
    pythonw app.py --hidden  start quietly in the tray (what autostart runs)

A second start just brings the running copy's window up.
"""
import argparse
import http.client
import json
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

import config
import winutil

log = logging.getLogger("liteclip")

DOT = {"recording": (74, 148, 112), "paused": (154, 143, 128), "error": (224, 83, 58),
       "starting": (201, 154, 74), "saving": (224, 116, 64)}
LABEL = {"recording": "nahrává", "paused": "pozastaveno", "error": "chyba", "starting": "spouští se",
         "saving": "ukládá clip"}


def setup_logging():
    handlers = [RotatingFileHandler(os.path.join(config.DATA_DIR, "liteclip.log"), maxBytes=1_000_000,
                                    backupCount=2, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def tray_image(state):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, 62, 62), radius=16, fill=(20, 16, 12, 255))
    d.ellipse((11, 11, 53, 53), outline=(212, 98, 42, 255), width=6)
    d.ellipse((23, 23, 41, 41), fill=DOT.get(state, DOT["starting"]) + (255,))
    return img


def show_running_copy():
    try:
        with open(os.path.join(config.DATA_DIR, "runtime.json"), encoding="utf-8") as f:
            info = json.load(f)
        c = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=3)
        c.request("POST", "/api/show", body=b"{}", headers={
            "X-Token": info["token"], "Host": f"127.0.0.1:{info['port']}", "Content-Type": "application/json"})
        return c.getresponse().status == 200
    except (OSError, ValueError, KeyError):
        return False


def main():
    if sys.argv[1:2] == ["--ui"]:               # LiteClip.exe --ui <url> [title]: the window process
        import ui
        sys.argv = sys.argv[:1] + sys.argv[2:]
        return ui.main()

    parser = argparse.ArgumentParser(description="Lite Clip")
    parser.add_argument("--hidden", action="store_true", help="start in the tray without the window")
    args = parser.parse_args()

    os.makedirs(config.DATA_DIR, exist_ok=True)
    setup_logging()
    if not winutil.single_instance("LiteClipCore"):
        if not args.hidden:
            show_running_copy()
        return

    import pystray
    from core import Core

    tray_image("recording").save(os.path.join(config.DATA_DIR, "icon.ico"),
                                 sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    core = Core()
    core.start(show_ui=not args.hidden)

    Item = pystray.MenuItem
    icon = pystray.Icon("LiteClip", tray_image("starting"), "Lite Clip", menu=pystray.Menu(
        Item("Otevřít Lite Clip", lambda: core.show_ui(), default=True),
        Item(lambda item: f"Uložit clip ({core.cfg['hotkey']})", lambda: core.save_clip()),
        Item("Pozastavit nahrávání", lambda: core.set_paused(not core.paused), checked=lambda item: core.paused),
        Item("Složka s clipy", lambda: core.open_folder()),
        pystray.Menu.SEPARATOR,
        Item("Ukončit", lambda: core.quit()),
    ))
    core.on_quit = icon.stop

    def keep_icon_fresh():
        last = None
        while True:
            s = core.state()
            shown = "saving" if s["saving"] else s["state"]
            if shown != last:
                icon.icon = tray_image(shown)
                icon.title = f"Lite Clip: {LABEL.get(shown, shown)}"[:127]
                icon.update_menu()
                last = shown
            time.sleep(1)

    threading.Thread(target=keep_icon_fresh, name="tray", daemon=True).start()
    log.info("Lite Clip running, API on port %s", core.server.port)
    icon.run()
    core.quit()


if __name__ == "__main__":
    main()
