"""One-command launcher used by start.bat / start-dev.bat / start-test.bat, by start.sh, and as
the whole program of the one-file app (v0.10.0, `tools/build_app.py`).

Two ways to run (v0.9.1):

* **Play** (the default): only the backend runs. It also serves the built pages
  (`frontend/dist`), and the app opens in its own window (`window.py`). Closing the window stops
  the app. No Node, no second server, no browser tab, no console window.
* **Dev** (`--dev`): the backend plus the Vite dev server, opened as a browser tab, as before.
  The test profile runs this way too (ports 8100 / 5273).

Everything is torn down when the server stops (the window closed, the Stop button, all tabs
closed, or Ctrl+C).

The one-file app is play mode with the pages inside the program (`RESOURCE_ROOT`); it never
builds anything and has no developer mode. A second start of it finds the first one through
`pick_ports` and only opens another window.
"""

import argparse
import concurrent.futures
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from . import window
from .config import FROZEN, RESOURCE_ROOT, ROOT, settings

log = logging.getLogger("mco.launcher")

HOST = "127.0.0.1"
BACKEND_PORT = settings.backend_port
FRONTEND_PORT = settings.frontend_port
FRONTEND_URL = f"http://localhost:{FRONTEND_PORT}"


PORT_TRIES = 20  # how many ports above the usual one are tried when it is taken
# How long a port gets to answer. On Windows a connection to a port nobody listens on is not
# refused at once: it waits for this whole time. A listener on this machine answers within
# milliseconds, so the wait is kept short (v0.9.1; with 0.5 s and one port after the other, a
# start spent 11 seconds here).
PORT_TIMEOUT = 0.2


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(PORT_TIMEOUT)
        return s.connect_ex((HOST, port)) == 0


def port_free(port: int) -> bool:
    """Nothing answers on the port and it can be bound (a program listening on all addresses blocks it too)."""
    if port_in_use(port):
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
        except OSError:
            return False
    return True


def app_on(port: int) -> dict | None:
    """The health answer of THIS app on that port, or None when the port is free or another program has it."""
    if not port_in_use(port):
        return None
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=2) as r:
            info = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None
    ours = isinstance(info, dict) and info.get("status") == "ok" and "profile" in info and "media_dir" in info
    return info if ours else None


def same_instance(info: dict | None, profile: str, data_dir: str | None = None) -> bool:
    """Is the app that answered the one this start would be? The same profile, and the same data
    folder: a copy started from source and the one-file app keep their data in different places
    and are two different apps, even though both run the profile "main". An answer without a data
    folder comes from a version before v0.10.0 and is judged by its profile alone."""
    if not info or info.get("profile") != profile:
        return False
    theirs = info.get("data_dir")
    return data_dir is None or theirs is None or os.path.normcase(str(theirs)) == os.path.normcase(data_dir)


def pick_ports(
    backend: int, frontend: int, profile: str, probe=app_on, free=port_free, need_frontend: bool = True,
    data_dir: str | None = None,
) -> tuple[str, int, int]:
    """Decide what a start does.

    ("running", backend_port, frontend_port): this app, with this profile (and this data folder,
    when `data_dir` is given), already runs there.
    ("start", backend_port, frontend_port): start on these ports. They are the usual ones, or the
    next free ones when another program (for example one that also likes port 8000) has taken them.

    `need_frontend=False` (play mode: the backend serves the pages itself) looks for no second port.
    The ports are asked all at once, so the start waits for one answer time, not for twenty.
    """
    ports = [backend + i for i in range(PORT_TRIES)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=PORT_TRIES) as pool:
        infos = list(pool.map(probe, ports))
    for port, info in zip(ports, infos, strict=True):
        if same_instance(info, profile, data_dir):
            return "running", port, int(info.get("frontend_port") or frontend + (port - backend))
    b = next((port for port in ports if free(port)), None)
    f = frontend if not need_frontend else next((frontend + i for i in range(PORT_TRIES) if free(frontend + i)), None)
    if b is None or f is None:
        raise RuntimeError(f"No free port found near {backend if b is None else frontend}")
    return "start", b, f


def wait_for_url(url: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1)
            return True
        except Exception:
            time.sleep(0.3)
    return False


def start_frontend(backend_port: int, frontend_port: int) -> subprocess.Popen:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        sys.exit("npm not found on PATH - install Node.js and run setup.bat")
    return subprocess.Popen(
        [npm, "run", "dev", "--", "--port", str(frontend_port), "--strictPort"],
        cwd=ROOT / "frontend",
        env={**os.environ, "MCO_BACKEND_PORT": str(backend_port), "MCO_FRONTEND_PORT": str(frontend_port)},
        # Mac and Linux: npm gets its own process group, so node (its child) can be stopped with it.
        start_new_session=sys.platform != "win32",
    )


def stop_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        # npm spawns node as a grandchild; /T kills the whole tree.
        # CREATE_NO_WINDOW: started without a console, taskkill would flash one of its own.
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        _terminate_posix(proc)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def _terminate_posix(proc: subprocess.Popen) -> None:
    """Mac and Linux: stop the process, and its whole group when it leads one (npm and node)."""
    try:
        if os.getpgid(proc.pid) == proc.pid:
            os.killpg(proc.pid, signal.SIGTERM)
            return
    except (AttributeError, OSError):
        pass  # no process groups here, or the process is already gone
    proc.terminate()


def system_env(env: dict[str, str], frozen: bool, platform: str) -> dict[str, str]:
    """The environment for programs the app starts (the browser). On Linux the one-file app runs
    with its own library folder in LD_LIBRARY_PATH; a system program started with that would load
    the app's libraries instead of its own. PyInstaller keeps the value from before in
    LD_LIBRARY_PATH_ORIG: it is put back (or the variable removed when there was none)."""
    env = dict(env)
    if frozen and platform not in ("win32", "darwin"):
        before = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if before is not None:
            env["LD_LIBRARY_PATH"] = before
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def guard_stdio() -> bool:
    """Started without a console (pythonw): give the logs somewhere to go. True when it was so."""
    windowless = sys.stdout is None or sys.stderr is None
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - lives as long as the process
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    return windowless


def fail(message: str, windowless: bool) -> None:
    """Stop with a message the player sees: in the console, or in a box when there is no console."""
    if os.environ.get("MCO_QUIET_ERRORS"):  # tests of the built program: no box on the screen
        sys.exit(f"[!] {message}")
    if windowless and sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "Media Collection Organizer", 0x10)
    elif windowless and sys.platform == "darwin":
        script = f'display alert "Media Collection Organizer" message {json.dumps(message)} as critical'
        subprocess.run(["osascript", "-e", script], capture_output=True)
    sys.exit(f"[!] {message}")


def app_url(backend_port: int, frontend_port: int) -> str:
    """Where the pages are: on the backend's own port when it serves them, else on Vite's."""
    return f"http://{HOST}:{backend_port}" if frontend_port == backend_port else f"http://localhost:{frontend_port}"


def ensure_pages(windowless: bool) -> None:
    """Make sure the built pages are there and current; build them when Node is at hand."""
    if FROZEN:  # the pages are inside the program: nothing to build, and nothing to build with
        if not (RESOURCE_ROOT / "frontend" / "dist" / "index.html").is_file():
            fail("This copy of the program is incomplete (its pages are missing). Download it again.", windowless)
        return
    frontend = ROOT / "frontend"
    state = window.build_state(frontend, ROOT / "version.json")
    if state == "fresh":
        return
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm:
        log.info("Building the pages (%s)...", state)
        if window.build_frontend(frontend, npm):
            return
        if state == "missing":
            fail("Building the pages failed. Run setup.bat and look at the errors.", windowless)
        log.warning("Building the pages failed; using the pages built before.")
    elif state == "missing":
        fail("The built pages (frontend/dist) are missing and Node.js is not installed to build them. "
             "Install Node 20+ from nodejs.org and run setup.bat.", windowless)
    else:
        log.warning("The pages are older than their sources and Node.js is not installed: using them as they are.")


def show(url: str, how: str, on_closed=None) -> subprocess.Popen | None:
    """Show the app: "window" (its own window; a tab when there is no Edge or Chrome) or "tab"."""
    if how == "window":
        proc = window.open_window(url, settings.data_dir / "window-profile")
        if proc is not None:
            if on_closed:
                threading.Thread(target=_watch_window, args=(proc, on_closed), daemon=True).start()
            return proc
        log.info("No Edge or Chrome found: opening a browser tab instead.")
    webbrowser.open(url)
    return None


def _watch_window(proc: subprocess.Popen, on_closed) -> None:
    started = time.monotonic()
    proc.wait()
    # A process that ends at once handed the window to one that was already running: the
    # presence monitor (all pages gone) stops the app in that case.
    if time.monotonic() - started > 3:
        on_closed()


def main() -> None:
    parser = argparse.ArgumentParser(description="Start the Media Collection Organizer")
    parser.add_argument("--dev", action="store_true", help="developer mode: the Vite dev server and a browser tab")
    parser.add_argument("--no-browser", action="store_true", help="don't open a window or a browser tab")
    parser.add_argument("--tab", action="store_true", help="open a browser tab instead of the app's own window")
    parser.add_argument("--no-auto-close", action="store_true",
                        help="keep running after the window or all browser tabs close")
    windowless = guard_stdio()
    # The one-file app ignores what it does not know (a system may add arguments of its own).
    args = parser.parse_known_args()[0] if FROZEN else parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    if FROZEN and sys.platform not in ("win32", "darwin"):
        # The system read the variable when this process started, so the app keeps finding its
        # own libraries; the change only reaches the programs it starts from here on.
        clean = system_env(dict(os.environ), FROZEN, sys.platform)
        os.environ.clear()
        os.environ.update(clean)
    if FROZEN and args.dev:
        fail("Developer mode needs the source code: the one-file app has no Vite server.", windowless)
    how = "tab" if (args.dev or args.tab) else "window"
    data_dir = str(settings.data_dir.resolve())

    try:
        what, backend_port, frontend_port = pick_ports(
            BACKEND_PORT, FRONTEND_PORT, settings.profile, need_frontend=args.dev, data_dir=data_dir
        )
    except RuntimeError as e:
        fail(f"{e}. Close a program that uses these ports and start again.", windowless)
    if what == "running":
        url = app_url(backend_port, frontend_port)
        log.info("The app is already running - opening %s instead.", url)
        if not args.no_browser:
            show(url, how)
        return
    if not args.dev:
        frontend_port = backend_port  # the backend serves the pages itself
        ensure_pages(windowless)
    url = app_url(backend_port, frontend_port)
    # Another program has the usual port (many local apps and dev servers use 8000 too): move over.
    if backend_port != BACKEND_PORT:
        log.warning("Port %s is used by another program. This app uses port %s this time.", BACKEND_PORT, backend_port)
    if args.dev and frontend_port != FRONTEND_PORT:
        log.warning("Port %s is used by another program. Open the app at %s this time.", FRONTEND_PORT, url)
    settings.backend_port, settings.frontend_port = backend_port, frontend_port
    settings.cors_origins = [f"http://localhost:{frontend_port}", f"http://{HOST}:{frontend_port}"]

    if args.no_auto_close:
        settings.auto_close = False
    elif how == "window" and not args.no_browser:
        # The window has no reload button and no second tab: a closed page means a closed window.
        settings.auto_close_grace_seconds = min(settings.auto_close_grace_seconds, 5.0)

    from .main import app  # import after settings tweaks

    if not args.dev:
        window.mount_frontend(app, RESOURCE_ROOT / "frontend" / "dist")
    # The page hides the Stop button and the Online light in the app's own window: closing the
    # window is the way to stop there. /api/health tells the page ("window").
    app.state.window = how == "window" and not args.no_browser and window.find_browser() is not None

    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=backend_port, log_level="info"))

    def shutdown(reason: str) -> None:
        log.info("Shutting down: %s", reason)
        server.should_exit = True

    app.state.shutdown_callback = shutdown

    frontend = start_frontend(backend_port, frontend_port) if args.dev else None
    shown: list[subprocess.Popen] = []

    def open_when_ready() -> None:
        if not wait_for_url(url, timeout=60):
            log.error("The app did not come up within 60s")
            return
        on_closed = None if args.no_auto_close else (lambda: shutdown("the window was closed"))
        proc = show(url, how, on_closed)
        if proc is not None:
            shown.append(proc)

    if not args.no_browser:
        threading.Thread(target=open_when_ready, daemon=True).start()

    errors = ErrorLines()
    logging.getLogger("uvicorn.error").addHandler(errors)
    try:
        server.run()
    except SystemExit:
        pass  # uvicorn's way to say it could not start; told below
    finally:
        logging.getLogger("uvicorn.error").removeHandler(errors)
        for proc in shown:
            stop_process_tree(proc)
        if frontend is not None:
            log.info("Stopping frontend...")
            stop_process_tree(frontend)
        log.info("Stopped. You can close this window.")
    if not server.started:
        # The server gave up before it served anything (the data folder could not be written, the
        # port was taken in the last moment). It logged why; without a console nobody saw that.
        failure = StartupFailed(errors.lines)
        if FROZEN:
            raise failure  # tools/app_entry.py writes the details to a file and tells the player
        fail(f"The app could not start. {failure}", windowless)


class ErrorLines(logging.Handler):
    """Keeps what the server logs as errors while it starts, for the message when it fails."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.extend(self.format(record).splitlines())
        except Exception:
            pass


class StartupFailed(RuntimeError):
    """The server stopped before it served anything. `str()` is the one line that says why (the
    last line of what it logged: the error itself, below its traceback); `details` is all of it."""

    def __init__(self, lines: list[str]) -> None:
        lines = [line for line in lines if line.strip()]
        self.details = "\n".join(lines)
        # uvicorn's own last word ("Application startup failed. Exiting.") says less than the error above it.
        telling = [line for line in lines if not line.startswith("Application startup failed")]
        super().__init__(telling[-1].strip() if telling else "The server stopped before it served anything.")


if __name__ == "__main__":
    main()
