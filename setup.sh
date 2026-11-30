#!/bin/sh
# Installs what the app needs to run from source on macOS and Linux.
#   ./setup.sh          to play: Python packages; Node only when the built pages are missing
#   ./setup.sh --dev    to develop: also the test tools and the frontend packages
# The same as setup.bat on Windows.
set -u
cd "$(dirname "$0")" || exit 1

QUIET=""
DEV=""
for arg in "$@"; do
    case "$arg" in
        --quiet) QUIET=1 ;;
        --dev) DEV=1 ;;
    esac
done

fail() {
    echo
    echo "[!] Setup failed - see errors above."
    exit 1
}

PYTHON=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        PYTHON="$candidate"
        break
    fi
done
if [ -z "$PYTHON" ]; then
    echo "[!] Python not found. Install Python 3.12+ (python.org, or your system's package manager)."
    exit 1
fi

PY="backend/.venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "Creating Python virtual environment..."
    "$PYTHON" -m venv backend/.venv || {
        echo "[!] Could not create it. On Debian and Ubuntu: sudo apt install python3-venv"
        fail
    }
fi

echo "Installing backend dependencies..."
"$PY" -m pip install -q --upgrade pip || fail
if [ -n "$DEV" ]; then
    "$PY" -m pip install -q -e "backend[dev]" || fail
else
    "$PY" -m pip install -q -e "backend" || fail
fi

# The pages. A release ships them built (frontend/dist): then Node is not needed at all.
NEEDNODE="$DEV"
[ -f "frontend/dist/index.html" ] || NEEDNODE=1
if [ -n "$NEEDNODE" ]; then
    if ! command -v npm >/dev/null 2>&1; then
        echo "[!] Node.js not found. Install Node 20+ (nodejs.org, or your system's package manager)."
        exit 1
    fi
    echo "Installing frontend dependencies..."
    (
        cd frontend || exit 1
        npm install || exit 1
        if [ ! -f "dist/index.html" ]; then
            echo "Building the pages..."
            npm run build || exit 1
        fi
    ) || fail
fi

[ -f ".env" ] || cp ".env.example" ".env"

echo
echo "Setup complete. Run ./start.sh to launch the app."
exit 0
