@echo off
rem Lite Clip without a console window. Add --hidden to start straight into the tray.
cd /d "%~dp0"
start "" pythonw app.py %*
