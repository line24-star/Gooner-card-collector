"""Where the app finds its own files and where it keeps the player's (v0.10.0).

Two roots, decided here and nowhere else:

* **resources**: what ships with the program and is only read: `version.json`,
  `config/economy.toml`, the built pages (`frontend/dist`).
* **user data**: what the app writes: `data/` (database, thumbnails, logs, the window's browser
  profile), the default `media/` folder, `profiles/`, and the optional `.env`.

Started from source, both are the repository folder, exactly as before v0.10.0.

Started as the one-file program (PyInstaller: `sys.frozen`), the resources are inside the program
(unpacked to `sys._MEIPASS`), and the user data lies in the system's place for it:

    Windows   %LOCALAPPDATA%\\MediaCollectionOrganizer
    macOS     ~/Library/Application Support/MediaCollectionOrganizer
    Linux     $XDG_DATA_HOME/MediaCollectionOrganizer  (~/.local/share/... without the variable)

unless a folder named `data` lies next to the program: then the program's folder is the root
(a portable copy). `MCO_USER_DATA_DIR` overrides both; it is for tests of the built program.

The functions take everything they look at as arguments, so each case can be tested on any system.
"""

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

APP_DIR_NAME = "MediaCollectionOrganizer"
USER_DATA_ENV = "MCO_USER_DATA_DIR"  # for tests of the built program only

SOURCE_ROOT = Path(__file__).resolve().parents[2]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def program_dir(executable: Path, platform: str) -> Path:
    """The folder the player sees the program in. On a Mac that is the folder of the `.app`,
    not `Something.app/Contents/MacOS` inside it."""
    folder = executable.parent
    if platform == "darwin" and folder.name == "MacOS" and folder.parent.name == "Contents" \
            and folder.parent.parent.suffix == ".app":
        return folder.parent.parent.parent
    return folder


def system_data_dir(platform: str, env: Mapping[str, str], home: Path) -> Path:
    """The system's folder for a program's own data, with the app's folder name in it."""
    if platform == "win32":
        base = env.get("LOCALAPPDATA")
        return (Path(base) if base else home / "AppData" / "Local") / APP_DIR_NAME
    if platform == "darwin":
        return home / "Library" / "Application Support" / APP_DIR_NAME
    base = env.get("XDG_DATA_HOME")
    # The XDG rule: a relative path in the variable is not valid and is ignored.
    return (Path(base) if base and Path(base).is_absolute() else home / ".local" / "share") / APP_DIR_NAME


def user_data_root(
    frozen: bool,
    platform: str,
    env: Mapping[str, str],
    home: Path,
    executable: Path,
    source_root: Path = SOURCE_ROOT,
    is_dir: Callable[[Path], bool] = Path.is_dir,
) -> Path:
    """The folder that holds `data/`, `media/`, `profiles/` and `.env`."""
    if not frozen:
        return source_root
    override = env.get(USER_DATA_ENV)
    if override:
        return Path(override)
    beside = program_dir(executable, platform)
    if is_dir(beside / "data"):
        return beside  # a portable copy: the data travels with the program
    return system_data_dir(platform, env, home)


def resource_root(frozen: bool, meipass: str | None, executable: Path, source_root: Path = SOURCE_ROOT) -> Path:
    """The folder that holds `version.json`, `config/` and `frontend/dist`."""
    if not frozen:
        return source_root
    return Path(meipass) if meipass else executable.parent


def economy_config_path(resources: Path, user_root: Path, frozen: bool, is_file: Callable[[Path], bool] = Path.is_file) -> Path:
    """`config/economy.toml`. The built program uses the player's own copy in the user data
    folder when there is one, else the one inside the program. Nothing is copied out."""
    if frozen:
        own = user_root / "config" / "economy.toml"
        if is_file(own):
            return own
    return resources / "config" / "economy.toml"


FROZEN = is_frozen()
_EXECUTABLE = Path(sys.executable).resolve()
RESOURCE_ROOT = resource_root(FROZEN, getattr(sys, "_MEIPASS", None), _EXECUTABLE)
USER_ROOT = user_data_root(FROZEN, sys.platform, os.environ, Path.home(), _EXECUTABLE)
ECONOMY_CONFIG = economy_config_path(RESOURCE_ROOT, USER_ROOT, FROZEN)
