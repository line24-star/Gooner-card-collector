@echo off
rem Starts the app in its own window. Closing the window stops it.
rem   start.bat             play: no console, no browser tab
rem   start.bat --dev       developer mode: console, Vite dev server, browser tab
rem   start.bat --tab       play in a browser tab instead of the app's own window
setlocal
cd /d "%~dp0"
title Media Organizer

if not exist "backend\.venv\Scripts\python.exe" call setup.bat --quiet || goto :fail
if not exist "frontend\dist\index.html" if not exist "frontend\node_modules" call setup.bat --quiet || goto :fail

rem A console stays open for developer mode and when no window is asked for (logs are read there).
set "CONSOLE="
echo %* | findstr /c:"--dev" /c:"--no-browser" >nul && set "CONSOLE=1"
if /i "%~1"=="--dev" if not exist "frontend\node_modules" call setup.bat --quiet --dev || goto :fail

cd backend
if defined CONSOLE (
    ".venv\Scripts\python.exe" -m app.launcher %*
    exit /b %errorlevel%
)
start "" ".venv\Scripts\pythonw.exe" -m app.launcher %*
exit /b 0

:fail
echo [!] Could not start. Try running setup.bat.
pause
exit /b 1
