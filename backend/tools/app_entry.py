"""What the one-file app runs: the launcher in play mode (see `tools/build_app.py`).

The program has no console, so an error at the start would be invisible, or shown by the
packaging tool as a raw Python traceback. Instead: the details go into a file
(`<user data>/data/logs/startup-error.log`, the temp folder when that cannot be written), and the
player gets one short message that names the file. `MCO_QUIET_ERRORS=1` (for tests of the built
program) leaves the message box away; the exit code is 1 either way.

Only the standard library is imported up here: this must work when the app itself does not.
"""

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

TITLE = "Media Collection Organizer"
LOG_NAME = "startup-error.log"
QUIET_ENV = "MCO_QUIET_ERRORS"  # for tests of the built program only


def error_log_candidates() -> list[Path]:
    """Where the details may be written, best place first."""
    places = []
    try:
        from app.paths import USER_ROOT  # standard library only; decides where the user data is

        places.append(USER_ROOT / "data" / "logs" / LOG_NAME)
    except Exception:
        pass
    places.append(Path(tempfile.gettempdir()) / f"MediaCollectionOrganizer-{LOG_NAME}")
    return places


def write_error_log(text: str, candidates: list[Path] | None = None) -> Path | None:
    """Append the details to the first place that can be written. None when none can."""
    for path in error_log_candidates() if candidates is None else candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
            return path
        except OSError:
            continue
    return None


def error_message(error: BaseException, log: Path | None) -> str:
    """What the player reads: what happened in one line, and where the details are."""
    # A failed server start carries the error's own line; everything else is named by its kind.
    reason = str(error) if hasattr(error, "details") else f"{type(error).__name__}: {error}".strip()
    if len(reason) > 200:
        reason = reason[:197] + "..."
    where = f"The details are in:\n{log}" if log else "The details could not be written to a file."
    return f"The app could not start.\n\n{reason}\n\n{where}"


def show_message(message: str) -> None:
    """A message box where the system has one at hand; the error stream otherwise."""
    if os.environ.get(QUIET_ENV):
        return
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, TITLE, 0x10)
            return
        if sys.platform == "darwin":
            import json
            import subprocess

            script = f"display alert {json.dumps(TITLE)} message {json.dumps(message)} as critical"
            subprocess.run(["osascript", "-e", script], capture_output=True)
            return
    except Exception:
        pass
    if sys.stderr is not None:
        print(f"{TITLE}: {message}", file=sys.stderr)


def run() -> int:
    try:
        from app.launcher import main

        main()
        return 0
    except SystemExit as stop:
        # The launcher's own way to stop (it has told the player why already).
        return stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 1)
    except KeyboardInterrupt:
        return 0
    except BaseException as error:
        details = getattr(error, "details", "")  # what the server logged before it gave up
        log = write_error_log("".join(traceback.format_exception(error)) + (f"\n{details}" if details else ""))
        show_message(error_message(error, log))
        return 1


if __name__ == "__main__":
    sys.exit(run())
