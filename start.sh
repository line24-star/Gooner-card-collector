#!/bin/sh
# Starts the app from source on macOS and Linux, in its own window. Closing the window stops it.
#   ./start.sh             play: no browser tab; the terminal is free again at once
#   ./start.sh --dev       developer mode: Vite dev server, browser tab, logs in this terminal
#   ./start.sh --tab       play in a browser tab instead of the app's own window
# The same as start.bat on Windows.
set -u
cd "$(dirname "$0")" || exit 1

fail() {
    echo "[!] Could not start. Try running ./setup.sh."
    exit 1
}

PY="backend/.venv/bin/python"

[ -x "$PY" ] || sh ./setup.sh --quiet || fail
if [ ! -f "frontend/dist/index.html" ] && [ ! -d "frontend/node_modules" ]; then
    sh ./setup.sh --quiet || fail
fi

# The terminal stays attached for developer mode and when no window is asked for (logs are read there).
CONSOLE=""
for arg in "$@"; do
    case "$arg" in
        --dev|--no-browser) CONSOLE=1 ;;
    esac
done
if [ "${1:-}" = "--dev" ] && [ ! -d "frontend/node_modules" ]; then
    sh ./setup.sh --quiet --dev || fail
fi

cd backend || fail
if [ -n "$CONSOLE" ]; then
    exec ".venv/bin/python" -m app.launcher "$@"
fi
# Play: detached from the terminal, like pythonw on Windows. The app writes its own log file.
nohup ".venv/bin/python" -m app.launcher "$@" >/dev/null 2>&1 &
exit 0
