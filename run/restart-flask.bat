@echo off
title ISDA Restart Flask
cd /d "C:\isda-livestreamtool"

echo === ISDA Flask Restart ===
echo.

:: Kill whatever is holding port 5000
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5000 " ^| findstr /i listen') do (
    taskkill /F /PID %%p 2>nul
)
timeout /T 1 >nul

:: Launch Flask
echo Starting Flask...
start "ISDA-Flask" /MIN cmd /c ".venv\Scripts\python.exe app.py"
timeout /T 3 >nul

:: Check if it worked
netstat -ano | findstr :5000 | findstr LISTENING >nul
if %errorlevel%==0 (
    echo OK — Flask is running on http://192.168.1.40:5000/
) else (
    echo Something went wrong — port 5000 is not listening.
)
echo.
echo Close this window or wait 5 seconds...
timeout /T 5 >nul
