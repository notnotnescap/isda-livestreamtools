@echo off
title ISDA PTZ Controller
cd /d "C:\isda-livestreamtool"

:: Auto-update from GitHub before launching
git pull --ff-only 2>nul

echo ISDA PTZ Camera Controller
echo Close this window to stop the controller.
echo ---
".venv\Scripts\python.exe" ptz_controller.py
echo.
echo PTZ controller exited (code: %errorlevel%)
echo You can close this window now.
pause
