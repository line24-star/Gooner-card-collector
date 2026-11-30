@echo off
rem Installs what the app needs.
rem   setup.bat          to play: Python packages; Node only when the built pages are missing
rem   setup.bat --dev    to develop: also the test tools and the frontend packages
setlocal
cd /d "%~dp0"
title Media Organizer - Setup

set "QUIET="
set "DEV="
for %%A in (%*) do (
    if /i "%%~A"=="--quiet" set "QUIET=1"
    if /i "%%~A"=="--dev" set "DEV=1"
)

where python >nul 2>&1 || (echo [!] Python not found. Install Python 3.12+ from python.org & pause & exit /b 1)

if not exist "backend\.venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv backend\.venv || goto :fail
)

echo Installing backend dependencies...
"backend\.venv\Scripts\python.exe" -m pip install -q --upgrade pip || goto :fail
if defined DEV (
    "backend\.venv\Scripts\python.exe" -m pip install -q -e "backend[dev]" || goto :fail
) else (
    "backend\.venv\Scripts\python.exe" -m pip install -q -e "backend" || goto :fail
)

rem The pages. A release ships them built (frontend\dist): then Node is not needed at all.
set "NEEDNODE="
if defined DEV set "NEEDNODE=1"
if not exist "frontend\dist\index.html" set "NEEDNODE=1"
if defined NEEDNODE (
    where npm >nul 2>&1 || (echo [!] Node.js not found. Install Node 20+ from nodejs.org & pause & exit /b 1)
    echo Installing frontend dependencies...
    pushd frontend
    call npm install || (popd & goto :fail)
    if not exist "dist\index.html" (
        echo Building the pages...
        call npm run build || (popd & goto :fail)
    )
    popd
)

if not exist ".env" copy ".env.example" ".env" >nul

echo.
echo Setup complete. Run start.bat to launch the app.
if not defined QUIET pause
exit /b 0

:fail
echo.
echo [!] Setup failed - see errors above.
if not defined QUIET pause
exit /b 1
