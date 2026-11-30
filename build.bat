@echo off
rem Builds the one-file app into dist-app\ (the pages first, then the program, then a zip).
rem   build.bat             one file: dist-app\MediaCollectionOrganizer.exe
rem   build.bat --onedir    a folder instead of one file (starts faster)
setlocal
cd /d "%~dp0"

if not exist "backend\.venv\Scripts\python.exe" call setup.bat --quiet --dev || goto :fail
"backend\.venv\Scripts\python.exe" -c "import PyInstaller" >nul 2>&1 || (
    echo Installing the build tool...
    "backend\.venv\Scripts\python.exe" -m pip install -q -e "backend[build]" || goto :fail
)

cd backend
".venv\Scripts\python.exe" -m tools.build_app %*
exit /b %errorlevel%

:fail
echo [!] The build could not start - see the errors above.
exit /b 1
