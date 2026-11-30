@echo off
rem Developer mode: a console, the Vite dev server and a browser tab. Does NOT stop when the tabs close.
rem Stop with the in-app Stop button, Ctrl+C, or by closing this window.
call "%~dp0start.bat" --dev --no-auto-close %*
