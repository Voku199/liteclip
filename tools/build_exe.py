"""Builds dist/LiteClip/LiteClip.exe with PyInstaller (pip install pyinstaller).

    python tools/build_exe.py

One-folder build on purpose: a one-file exe unpacks itself to %TEMP% on every
start, and the window is a second process of the same exe, so it would unpack
twice. The whole dist/LiteClip folder is the app; copy it anywhere.
ffmpeg is not bundled. Put one in dist/LiteClip/bin/ffmpeg.exe to ship it along,
otherwise the exe finds it the same way app.py does.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from app import tray_image                      # noqa: E402
import PyInstaller.__main__                     # noqa: E402

BUILD = os.path.join(ROOT, "build")
os.makedirs(BUILD, exist_ok=True)
ICON = os.path.join(BUILD, "liteclip.ico")
tray_image("recording").save(ICON, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])

PyInstaller.__main__.run([
    "app.py",
    "--name", "LiteClip",
    "--onedir",
    "--windowed",
    "--noconfirm",
    "--clean",
    "--icon", ICON,
    "--add-data", f"{os.path.join(ROOT, 'web')}{os.pathsep}web",
    "--hidden-import", "pystray._win32",
    "--hidden-import", "ui",
    "--exclude-module", "tkinter",
    # Optional imports of PIL/pywebview/setuptools that a global site-packages
    # drags in (~40 MB). Nothing here uses them; ssl stays (LoL Live Client API).
    *[a for mod in ("numpy", "cryptography", "bcrypt", "gevent", "greenlet", "zope",
                    "yaml", "jinja2", "setuptools", "pkg_resources", "pygame", "_testcapi")
      for a in ("--exclude-module", mod)],
    "--workpath", BUILD,
    "--specpath", BUILD,
    "--distpath", os.path.join(ROOT, "dist"),
])
