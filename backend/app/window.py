"""The app's own window, and the built pages it shows (v0.9.1).

Playing needs no second server and no browser tab:

* **The pages** are built once (`npm run build` → `frontend/dist`) and served by the backend
  itself (`mount_frontend`). Node is only needed to build them; a release ships them built.
* **The window** is Edge or Chrome in *app mode* (`--app=URL`): a plain window without an address
  bar or tabs. Both are Chromium, and Edge is part of Windows 10 and 11, so this needs no extra
  library. The window gets its own browser profile inside the data folder, which makes the
  process we start the one that lives exactly as long as the window: when it ends, the app stops.

Without Edge or Chrome the launcher falls back to a tab in the default browser.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from fastapi import FastAPI
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

WINDOW_SIZE = (1440, 900)

# What the built pages are made from. A change in any of them makes the build stale.
_SOURCES = ("src", "public", "index.html", "package.json", "vite.config.ts", "tsconfig.json")


def browser_candidates(env: Mapping[str, str], platform: str) -> list[Path]:
    """Where Edge and Chrome live, Edge first (it is always there on Windows 10 and 11)."""
    if platform == "win32":
        roots = [env.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
        tails = [("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")]
        return [Path(r, *t) for t in tails for r in roots if r]
    if platform == "darwin":
        # For everyone (/Applications) and for this user only (~/Applications).
        apps = [Path("/Applications")] + ([Path(env["HOME"], "Applications")] if env.get("HOME") else [])
        names = ["Google Chrome", "Microsoft Edge", "Chromium"]
        return [a / f"{n}.app" / "Contents" / "MacOS" / n for n in names for a in apps]
    return []


# Linux (and anything else): the names the browsers have on the PATH. A package names Chrome
# `google-chrome` or `google-chrome-stable`, Edge `microsoft-edge` or `microsoft-edge-stable`,
# Chromium `chromium` or `chromium-browser`.
PATH_NAMES = (
    "microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
    "chromium", "chromium-browser",
)


def find_browser(
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
    exists: Callable[[Path], bool] = Path.is_file,
    which: Callable[[str], str | None] = shutil.which,
) -> Path | None:
    """The Edge, Chrome or Chromium program to show the window with, or None when there is none."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    for p in browser_candidates(env, platform):
        if exists(p):
            return p
    for name in PATH_NAMES:
        found = which(name)
        if found:
            return Path(found)
    return None


def window_command(browser: Path, url: str, profile_dir: Path, size: tuple[int, int] = WINDOW_SIZE) -> list[str]:
    """The command that opens `url` as an app window with its own browser profile."""
    return [
        str(browser),
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={size[0]},{size[1]}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--disable-features=Translate,msEdgeTranslate",  # no "translate this page?" over the game
        "--disable-background-mode",  # the process ends with the window
    ]


def open_window(url: str, profile_dir: Path, browser: Path | None = None) -> subprocess.Popen | None:
    """Open the app window. None when there is no Edge or Chrome (the caller opens a tab instead)."""
    browser = browser or find_browser()
    if browser is None:
        return None
    profile_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(window_command(browser, url, profile_dir))


# ---------------------------------------------------------------- the built pages


def _newest(path: Path) -> float:
    if path.is_file():
        return path.stat().st_mtime
    if not path.is_dir():
        return 0.0
    return max((p.stat().st_mtime for p in path.rglob("*") if p.is_file()), default=0.0)


def build_state(frontend: Path, version_file: Path | None = None) -> str:
    """"missing": there are no built pages. "stale": a source is newer than them. "fresh": use them.

    A release has the built pages and no sources, which is "fresh"."""
    index = frontend / "dist" / "index.html"
    if not index.is_file():
        return "missing"
    built = index.stat().st_mtime
    sources = [frontend / s for s in _SOURCES] + ([version_file] if version_file else [])
    return "stale" if any(_newest(s) > built for s in sources) else "fresh"


def build_frontend(frontend: Path, npm: str) -> bool:
    """Run the build. True when it worked."""
    env = {**os.environ}
    if not (frontend / "node_modules").is_dir():
        if subprocess.run([npm, "install"], cwd=frontend, env=env).returncode != 0:
            return False
    return subprocess.run([npm, "run", "build"], cwd=frontend, env=env).returncode == 0


class _Pages(StaticFiles):
    """The built pages. `index.html` is never cached: it names the hashed script and style files,
    so a cached copy from before an update would ask for files that no longer exist."""

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        path = path.replace("\\", "/")  # the path arrives with the system's own separators
        if path in (".", "", "index.html") or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-cache"
        elif path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built pages at "/". Called after the API routes exist, so "/api/..." wins."""
    app.mount("/", _Pages(directory=dist, html=True), name="pages")
