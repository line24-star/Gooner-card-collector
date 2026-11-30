"""v0.10.0: the one-file app. Where it finds its files and keeps the player's (`app/paths.py`),
what the launcher and the health check do for it, and the build script's own decisions."""

import os
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest
from fastapi.testclient import TestClient

from app import config, launcher, paths, window
from app.game import config as game_config
from app.main import app
from tools import app_entry, build_app

HOME = Path("/home/you")
EXE = Path("/opt/games/MediaCollectionOrganizer")


def root(platform, env=None, executable=EXE, frozen=True, beside_has_data=False, home=HOME):
    return paths.user_data_root(
        frozen, platform, env or {}, home, executable, source_root=Path("/src"),
        is_dir=lambda p: beside_has_data and p == paths.program_dir(executable, platform) / "data",
    )


# ---------------------------------------------------------------- from source: nothing changes


def test_from_source_both_roots_are_the_repository():
    assert not paths.FROZEN
    assert paths.RESOURCE_ROOT == paths.USER_ROOT == paths.SOURCE_ROOT == config.ROOT
    assert (config.ROOT / "version.json").is_file() and (config.ROOT / "backend" / "app" / "paths.py").is_file()
    assert game_config.CONFIG_PATH == config.ROOT / "config" / "economy.toml"


def test_from_source_nothing_moves_the_user_data_not_even_the_override():
    env = {paths.USER_DATA_ENV: "/elsewhere", "LOCALAPPDATA": "/local", "XDG_DATA_HOME": "/xdg"}
    for platform in ("win32", "darwin", "linux"):
        assert root(platform, env, frozen=False, beside_has_data=True) == Path("/src")
    assert paths.resource_root(False, "/tmp/_MEI1", EXE, Path("/src")) == Path("/src")


# ---------------------------------------------------------------- the built program


def test_windows_keeps_the_data_in_localappdata():
    assert root("win32", {"LOCALAPPDATA": "/Users/you/AppData/Local"}) == Path("/Users/you/AppData/Local/MediaCollectionOrganizer")
    # without the variable: the place it normally names
    assert root("win32") == HOME / "AppData" / "Local" / "MediaCollectionOrganizer"


def test_mac_keeps_the_data_in_application_support():
    assert root("darwin") == HOME / "Library" / "Application Support" / "MediaCollectionOrganizer"


def test_linux_keeps_the_data_in_xdg_data_home_or_local_share():
    assert root("linux") == HOME / ".local" / "share" / "MediaCollectionOrganizer"
    absolute = str(Path("/data/xdg").resolve())
    assert root("linux", {"XDG_DATA_HOME": absolute}) == Path(absolute) / "MediaCollectionOrganizer"
    assert root("linux", {"XDG_DATA_HOME": "relative/dir"}) == HOME / ".local" / "share" / "MediaCollectionOrganizer"
    assert root("linux", {"XDG_DATA_HOME": ""}) == HOME / ".local" / "share" / "MediaCollectionOrganizer"


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_data_folder_next_to_the_program_makes_a_portable_copy(platform):
    env = {"LOCALAPPDATA": "/local", "XDG_DATA_HOME": "/xdg"}
    assert root(platform, env, beside_has_data=True) == EXE.parent
    assert root(platform, env, beside_has_data=False) != EXE.parent


def test_on_a_mac_next_to_the_program_means_next_to_the_app_bundle():
    inside = Path("/Users/you/Games/MediaCollectionOrganizer.app/Contents/MacOS/MediaCollectionOrganizer")
    assert paths.program_dir(inside, "darwin") == Path("/Users/you/Games")
    assert root("darwin", executable=inside, beside_has_data=True) == Path("/Users/you/Games")
    # a bare program file, and the same folder names on another system, are taken as they are
    assert paths.program_dir(EXE, "darwin") == EXE.parent
    assert paths.program_dir(inside, "linux") == inside.parent


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_the_override_wins_over_everything_in_the_built_program(platform):
    env = {paths.USER_DATA_ENV: "/throwaway", "LOCALAPPDATA": "/local", "XDG_DATA_HOME": "/xdg"}
    assert root(platform, env, beside_has_data=True) == Path("/throwaway")


def test_the_built_program_reads_its_resources_from_inside_itself():
    assert paths.resource_root(True, "/tmp/_MEI1", EXE) == Path("/tmp/_MEI1")
    assert paths.resource_root(True, None, EXE) == EXE.parent  # built as a folder by an older tool


def test_the_economy_config_is_the_players_own_copy_when_there_is_one():
    res, user = Path("/tmp/_MEI1"), Path("/userdata")
    own = user / "config" / "economy.toml"
    assert paths.economy_config_path(res, user, True, is_file=lambda p: False) == res / "config" / "economy.toml"
    assert paths.economy_config_path(res, user, True, is_file=lambda p: p == own) == own
    # from source there is one file, the repository's
    assert paths.economy_config_path(res, res, False, is_file=lambda p: True) == res / "config" / "economy.toml"


def test_settings_put_everything_writable_under_the_user_root(monkeypatch, tmp_path):
    """The defaults of the settings hang on USER_ROOT; nothing writable hangs on the resources."""
    for name in ("MCO_DATA_DIR", "MCO_MEDIA_DIR", "MCO_DATABASE_URL", "MCO_PROFILE", "MCO_PROFILES_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MCO_ENV_FILE", str(tmp_path / "no.env"))
    s = config.Settings(_env_file=tmp_path / "no.env")
    assert s.data_dir == config.USER_ROOT / "data" and s.media_dir == config.USER_ROOT / "media"
    assert s.profiles_dir == config.USER_ROOT / "profiles"
    assert s.database_url == f"sqlite:///{(config.USER_ROOT / 'data' / 'app.db').as_posix()}"


# ---------------------------------------------------------------- the health check


def test_health_names_the_data_folder_and_says_no_window_by_default():
    with TestClient(app, headers={"X-MCO-Client": "1"}) as client:
        info = client.get("/api/health").json()
    assert info["window"] is False
    assert Path(info["data_dir"]) == config.settings.data_dir.resolve()


def test_health_says_window_when_the_launcher_opened_one():
    app.state.window = True
    try:
        with TestClient(app, headers={"X-MCO-Client": "1"}) as client:
            assert client.get("/api/health").json()["window"] is True
    finally:
        app.state.window = False


# ---------------------------------------------------------------- a second start


def answer(port=8000, profile="main", data_dir="/userdata/data", **more):
    return {"status": "ok", "profile": profile, "media_dir": "x", "frontend_port": port, "data_dir": data_dir, **more}


def test_a_second_start_gets_the_address_of_the_running_app():
    """Play mode and the one-file app: the pages are on the backend's own port."""
    probe = lambda port: answer(8003) if port == 8003 else None  # noqa: E731
    what, backend, frontend = launcher.pick_ports(
        8000, 5173, "main", probe=probe, free=lambda p: True, need_frontend=False, data_dir="/userdata/data"
    )
    assert (what, backend, frontend) == ("running", 8003, 8003)
    assert launcher.app_url(backend, frontend) == "http://127.0.0.1:8003"


def test_the_same_profile_on_another_data_folder_is_another_app():
    """A copy from source and the one-file app both run "main" and must not open each other."""
    probe = lambda port: answer(8000, data_dir="/repo/data") if port == 8000 else None  # noqa: E731
    got = launcher.pick_ports(8000, 5173, "main", probe=probe, free=lambda p: p != 8000,
                              need_frontend=False, data_dir="/userdata/data")
    assert got == ("start", 8001, 5173)


def test_same_instance_rules():
    assert launcher.same_instance(answer(), "main", "/userdata/data")
    assert not launcher.same_instance(answer(profile="test"), "main", "/userdata/data")
    assert not launcher.same_instance(answer(data_dir="/other"), "main", "/userdata/data")
    assert not launcher.same_instance(None, "main", "/userdata/data")
    old = {"status": "ok", "profile": "main", "media_dir": "x"}  # a version before v0.10.0
    assert launcher.same_instance(old, "main", "/userdata/data")
    assert launcher.same_instance(answer(data_dir="/other"), "main")  # no folder asked for


# ---------------------------------------------------------------- Mac and Linux


def test_mac_looks_for_chrome_edge_and_chromium_for_all_users_and_this_one():
    found = window.browser_candidates({"HOME": "/Users/you"}, "darwin")
    names = [p.name for p in found]
    assert names == ["Google Chrome"] * 2 + ["Microsoft Edge"] * 2 + ["Chromium"] * 2
    assert PurePosixPath(found[0].as_posix()) == PurePosixPath("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    assert "/Users/you/Applications/Chromium.app/Contents/MacOS/Chromium" in [p.as_posix() for p in found]
    assert len(window.browser_candidates({}, "darwin")) == 3  # no HOME: only /Applications


@pytest.mark.parametrize("name", ["google-chrome-stable", "microsoft-edge-stable", "chromium-browser", "google-chrome"])
def test_linux_finds_the_browser_under_the_names_packages_give_it(name):
    found = window.find_browser({}, "linux", exists=lambda p: False, which=lambda n: f"/usr/bin/{n}" if n == name else None)
    assert found == Path(f"/usr/bin/{name}")


def test_brave_is_not_used_for_the_window():
    assert not any("brave" in n for n in window.PATH_NAMES)
    assert window.find_browser({}, "linux", exists=lambda p: False, which=lambda n: "/usr/bin/brave" if "brave" in n else None) is None


def test_the_built_program_on_linux_starts_other_programs_with_the_systems_libraries():
    frozen = {"LD_LIBRARY_PATH": "/tmp/_MEI1", "LD_LIBRARY_PATH_ORIG": "/usr/lib/extra", "HOME": "/home/you"}
    assert launcher.system_env(frozen, True, "linux") == {"LD_LIBRARY_PATH": "/usr/lib/extra", "HOME": "/home/you"}
    assert launcher.system_env({"LD_LIBRARY_PATH": "/tmp/_MEI1"}, True, "linux") == {}
    # from source, and on Windows and Mac, nothing is touched
    assert launcher.system_env(frozen, False, "linux") == frozen
    assert launcher.system_env(frozen, True, "win32") == frozen
    assert launcher.system_env(frozen, True, "darwin") == frozen


def test_stopping_a_process_works_on_this_system():
    """`stop_process_tree` has a Windows way and a Mac/Linux way; the one of this system is run."""
    import subprocess

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    launcher.stop_process_tree(proc)
    assert proc.poll() is not None
    launcher.stop_process_tree(proc)  # already gone: nothing happens


def test_the_posix_stop_falls_back_to_terminate_without_process_groups(monkeypatch):
    class Proc:
        pid = 4242
        terminated = False

        def terminate(self):
            self.terminated = True

    def no_such_process(pid):
        raise ProcessLookupError

    monkeypatch.setattr(os, "getpgid", no_such_process, raising=False)
    p = Proc()
    launcher._terminate_posix(p)
    assert p.terminated

    killed = []
    monkeypatch.setattr(os, "getpgid", lambda pid: pid, raising=False)  # it leads its own group
    monkeypatch.setattr(os, "killpg", lambda pid, sig: killed.append(pid), raising=False)
    p = Proc()
    launcher._terminate_posix(p)
    assert killed == [4242] and not p.terminated


# ---------------------------------------------------------------- the build script


def test_what_is_built_on_each_system():
    out = Path("dist-app")
    assert build_app.product_path("win32", out=out) == out / "MediaCollectionOrganizer.exe"
    assert build_app.product_path("linux", out=out) == out / "MediaCollectionOrganizer"
    assert build_app.product_path("darwin", out=out) == out / "MediaCollectionOrganizer.app"
    assert build_app.product_path("win32", onedir=True, out=out) == out / "MediaCollectionOrganizer"
    assert build_app.bundle_mode("win32", False) == "onefile" and build_app.bundle_mode("linux", False) == "onefile"
    assert build_app.bundle_mode("darwin", False) == "onedir"  # a Mac app bundle is a folder
    assert build_app.bundle_mode("win32", True) == "onedir"


def test_zip_names_say_version_system_and_cpu():
    assert build_app.zip_name("0.10.0", "win32", "AMD64") == "MediaCollectionOrganizer-0.10.0-windows-x64.zip"
    assert build_app.zip_name("0.10.0", "darwin", "arm64") == "MediaCollectionOrganizer-0.10.0-macos-arm64.zip"
    assert build_app.zip_name("0.10.0", "linux", "x86_64") == "MediaCollectionOrganizer-0.10.0-linux-x64.zip"
    assert build_app.zip_name("0.10.0", "win32", "AMD64", onedir=True).endswith("-windows-x64-folder.zip")


def test_the_program_holds_the_pages_the_economy_config_and_the_version():
    args = build_app.pyinstaller_args("win32")
    data = [args[i + 1] for i, a in enumerate(args) if a == "--add-data"]
    places = sorted(d.rsplit(os.pathsep, 1)[1] for d in data)
    assert places == [".", "config", "frontend/dist"]
    sources = [Path(d.rsplit(os.pathsep, 1)[0]).name for d in data]
    assert sorted(sources) == ["dist", "economy.toml", "version.json"]
    assert "--windowed" in args and "--onefile" in args and "--console" not in args
    assert args[-1].endswith("app_entry.py") and Path(args[-1]).is_file()
    assert "--onedir" in build_app.pyinstaller_args("darwin") and "--onefile" not in build_app.pyinstaller_args("darwin")


def test_the_build_tool_is_not_a_runtime_dependency():
    import tomllib

    project = tomllib.loads((config.ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert not any("pyinstaller" in d.lower() for d in project["dependencies"])
    assert any("pyinstaller" in d.lower() for d in project["optional-dependencies"]["build"])


def test_the_program_file_inside_each_kind_of_product(tmp_path):
    mac = tmp_path / "MediaCollectionOrganizer.app"
    assert build_app.program_file(mac, "darwin") == mac / "Contents" / "MacOS" / "MediaCollectionOrganizer"
    folder = tmp_path / "MediaCollectionOrganizer"
    folder.mkdir()
    assert build_app.program_file(folder, "win32") == folder / "MediaCollectionOrganizer.exe"
    assert build_app.program_file(folder, "linux") == folder / "MediaCollectionOrganizer"
    one = tmp_path / "MediaCollectionOrganizer.exe"
    one.write_bytes(b"x")
    assert build_app.program_file(one, "win32") == one


def test_the_zip_keeps_a_program_startable(tmp_path):
    import zipfile

    folder = tmp_path / "MediaCollectionOrganizer"
    (folder / "lib").mkdir(parents=True)
    (folder / "MediaCollectionOrganizer").write_bytes(b"program")
    (folder / "lib" / "a.so").write_bytes(b"lib")
    target = build_app.make_zip(folder, tmp_path / "out.zip", "linux")
    with zipfile.ZipFile(target) as z:
        assert sorted(z.namelist()) == ["MediaCollectionOrganizer/MediaCollectionOrganizer", "MediaCollectionOrganizer/lib/a.so"]
        if os.name == "posix":  # the rights travel in the zip (Windows has none to keep)
            os.chmod(folder / "MediaCollectionOrganizer", 0o755)
            build_app.make_zip(folder, tmp_path / "out2.zip", "linux")
            with zipfile.ZipFile(tmp_path / "out2.zip") as z2:
                assert (z2.getinfo("MediaCollectionOrganizer/MediaCollectionOrganizer").external_attr >> 16) & 0o111


# ---------------------------------------------------------------- an error at the start


def test_a_start_error_is_written_to_a_file_and_told_in_one_short_message(tmp_path, monkeypatch):
    try:
        raise NameError("name 'BaseModel' is not defined")
    except NameError as e:
        error = e
    log = app_entry.write_error_log("Traceback (most recent call last): ...", [tmp_path / "logs" / "startup-error.log"])
    assert log is not None and "Traceback" in log.read_text(encoding="utf-8")
    message = app_entry.error_message(error, log)
    assert message.startswith("The app could not start.")
    assert "NameError: name 'BaseModel' is not defined" in message and str(log) in message
    assert "Traceback" not in message and len(message.splitlines()) <= 6


def test_the_error_file_falls_back_when_the_first_place_cannot_be_written(tmp_path):
    blocked = tmp_path / "a-file"
    blocked.write_text("x")
    second = tmp_path / "fallback.log"
    assert app_entry.write_error_log("details", [blocked / "logs" / "x.log", second]) == second
    assert app_entry.write_error_log("details", [blocked / "logs" / "x.log"]) is None
    assert "could not be written" in app_entry.error_message(RuntimeError("x"), None)


def test_a_long_error_is_cut_in_the_message():
    message = app_entry.error_message(RuntimeError("x" * 1000), None)
    assert len(message) < 400


def test_tests_of_the_built_program_get_no_message_box(monkeypatch, capsys):
    monkeypatch.setenv(app_entry.QUIET_ENV, "1")
    app_entry.show_message("nothing to see")  # would open a box on Windows without the variable
    assert capsys.readouterr().err == ""


def test_run_turns_an_error_into_exit_code_1_and_a_log(monkeypatch, tmp_path):
    def broken():
        raise RuntimeError("the database is locked")

    shown = []
    monkeypatch.setattr(launcher, "main", broken)
    monkeypatch.setattr(app_entry, "error_log_candidates", lambda: [tmp_path / "startup-error.log"])
    monkeypatch.setattr(app_entry, "show_message", shown.append)
    assert app_entry.run() == 1
    assert "RuntimeError: the database is locked" in shown[0]
    assert "Traceback" in (tmp_path / "startup-error.log").read_text(encoding="utf-8")


def test_run_passes_the_launchers_own_stop_on(monkeypatch):
    def stops():
        sys.exit("[!] No free port found")

    monkeypatch.setattr(launcher, "main", stops)
    monkeypatch.setattr(app_entry, "show_message", lambda m: pytest.fail("the launcher told the player already"))
    assert app_entry.run() == 1
    monkeypatch.setattr(launcher, "main", lambda: None)
    assert app_entry.run() == 0


def test_windows_paths_are_not_mangled():
    # LOCALAPPDATA as Windows writes it, joined by the function on any system
    got = paths.system_data_dir("win32", {"LOCALAPPDATA": r"C:\Users\you\AppData\Local"}, HOME)
    assert got.name == "MediaCollectionOrganizer" and str(got).startswith(r"C:\Users\you\AppData\Local")
    assert PureWindowsPath(r"C:\Users\you\AppData\Local\MediaCollectionOrganizer").name == got.name


def test_a_failed_server_start_is_told_by_the_error_itself():
    logged = [
        "Traceback (most recent call last):",
        '  File "app/db.py", line 113, in init_db',
        "FileExistsError: [WinError 183] Cannot create a file when that file already exists: 'data'",
        "",
        "Application startup failed. Exiting.",
    ]
    failure = launcher.StartupFailed(logged)
    assert str(failure).startswith("FileExistsError: [WinError 183]")
    assert "Traceback" in failure.details and "Application startup failed" in failure.details
    message = app_entry.error_message(failure, None)
    assert "FileExistsError" in message and "StartupFailed" not in message and "Traceback" not in message
    assert str(launcher.StartupFailed([])) == "The server stopped before it served anything."


def test_error_lines_keep_only_errors():
    import logging

    handler = launcher.ErrorLines()
    logger = logging.getLogger("mco.test.errorlines")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        logger.info("Started server process")
        logger.error("first\nsecond")
    finally:
        logger.removeHandler(handler)
    assert handler.lines == ["first", "second"]


# ---------------------------------------------------------------- a player's own economy.toml that is not valid


BUILTIN = config.ROOT / "config" / "economy.toml"
WARNING_START = "Your own economy.toml could not be read: "
WARNING_END = ". The built-in numbers are used."


def own_copy(tmp_path, change=lambda text: text):
    own = tmp_path / "config" / "economy.toml"
    own.parent.mkdir(parents=True)
    own.write_text(change(BUILTIN.read_text(encoding="utf-8")), encoding="utf-8")
    return own


def with_old_setting(text):
    # What a file from before v0.10.0 looks like: a table that is gone.
    return text + "\n[selling]\nrate = 0.5\n"


def test_own_config_with_an_unknown_setting_falls_back_to_the_built_in_one(tmp_path):
    own = own_copy(tmp_path, with_old_setting)
    cfg, warning = game_config.load_with_fallback(own, BUILTIN)
    assert cfg == game_config.load(BUILTIN)
    assert warning == f"{WARNING_START}selling: Extra inputs are not permitted{WARNING_END}"


def test_own_config_with_broken_toml_falls_back(tmp_path):
    own = own_copy(tmp_path, lambda text: "starting_coins = = 5\n" + text)
    cfg, warning = game_config.load_with_fallback(own, BUILTIN)
    assert cfg == game_config.load(BUILTIN)
    assert warning.startswith(WARNING_START) and warning.endswith(WARNING_END)
    assert "line 1" in warning and "\n" not in warning and ".. The" not in warning


def test_a_valid_own_config_is_used_without_a_warning(tmp_path):
    own = own_copy(tmp_path, lambda text: text.replace("starting_coins = 500", "starting_coins = 777"))
    cfg, warning = game_config.load_with_fallback(own, BUILTIN)
    assert cfg.starting_coins == 777 and warning is None


def test_from_source_an_invalid_config_still_fails_loudly(tmp_path):
    # From source the repository's file IS the built-in file: nothing to fall back to.
    assert game_config.CONFIG_PATH == game_config.BUILTIN_PATH
    broken = own_copy(tmp_path, with_old_setting)
    with pytest.raises(Exception, match="selling"):
        game_config.load_with_fallback(broken, broken)
    with pytest.raises(Exception):
        game_config.load_with_fallback(own_copy(tmp_path / "b", lambda text: "x = = 1"), tmp_path / "b" / "config" / "economy.toml")


def test_first_error_is_one_short_line():
    with pytest.raises(Exception) as caught:
        game_config.EconomyConfig.model_validate({"starting_coins": "many"})
    line = game_config.first_error(caught.value)
    assert "\n" not in line and ": " in line
    assert game_config.first_error(OSError("gone.")) == "gone"
    assert game_config.first_error(ValueError("")) == "ValueError"


def test_the_running_app_falls_back_and_takes_the_repaired_file(tmp_path, monkeypatch):
    own = own_copy(tmp_path, with_old_setting)
    monkeypatch.setattr(game_config, "CONFIG_PATH", own)
    monkeypatch.setattr(game_config, "_cache", None)
    monkeypatch.setattr(game_config, "_warning", None)
    assert game_config.get_config().starting_coins == game_config.load(BUILTIN).starting_coins
    assert game_config.config_warning().startswith(WARNING_START + "selling")
    assert TestClient(app).get("/api/economy/config").json()["config_warning"] == game_config.config_warning()

    # Repaired while the app runs: the file is read again, the warning goes away.
    own.write_text(BUILTIN.read_text(encoding="utf-8").replace("starting_coins = 500", "starting_coins = 777"), encoding="utf-8")
    os.utime(own, (1_900_000_000, 1_900_000_000))
    assert game_config.get_config().starting_coins == 777
    assert game_config.config_warning() is None

    # Broken again: the built-in numbers, not the last good ones of the own file, and the warning is back.
    own.write_text("starting_coins = = 1", encoding="utf-8")
    os.utime(own, (1_900_000_100, 1_900_000_100))
    assert game_config.get_config().starting_coins == game_config.load(BUILTIN).starting_coins
    assert game_config.config_warning().startswith(WARNING_START)

    # Deleted while the app runs: the built-in file, said the same way.
    own.unlink()
    assert game_config.get_config().starting_coins == game_config.load(BUILTIN).starting_coins
    assert game_config.config_warning().startswith(WARNING_START)


def test_the_config_endpoint_has_no_warning_normally():
    assert game_config.config_warning() is None
    assert TestClient(app).get("/api/economy/config").json()["config_warning"] is None
