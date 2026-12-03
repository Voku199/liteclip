"""The Lite Clip window. A separate process on purpose: WebView2 costs ~100 MB
and all of it is gone the moment the window closes, while recording keeps
going in the tray.

    pythonw ui.py <url-with-token> [title]
"""
import ctypes
import os
import sys

import webview

from config import DATA_DIR


class Api:
    """Exposed to the page as window.pywebview.api (underscored attrs stay private)."""

    def __init__(self):
        self._window = None

    def minimize(self):
        self._window.minimize()

    def close(self):
        self._window.destroy()

    def pick_folder(self, start=""):
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=start or "")
        return picked[0] if picked else None


def main():
    url = sys.argv[1]
    title = sys.argv[2] if len(sys.argv) > 2 else "Lite Clip"
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LiteClip.Window")
    api = Api()
    api._window = webview.create_window(title, url, js_api=api, width=460, height=700, min_size=(400, 520),
                                        frameless=True, easy_drag=False, background_color="#14100c")
    icon = os.path.join(DATA_DIR, "icon.ico")
    webview.start(private_mode=True, storage_path=os.path.join(DATA_DIR, "webview"),
                  icon=icon if os.path.exists(icon) else None)


if __name__ == "__main__":
    main()
