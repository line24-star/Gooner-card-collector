"""v0.9.1: the app in its own window, on pages the backend serves itself (`app/window.py`)."""

import os
import sys
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import launcher, window

WIN_ENV = {"ProgramFiles(x86)": r"C:\PF86", "ProgramFiles": r"C:\PF", "LocalAppData": r"C:\Users\you\AppData\Local"}


def test_edge_is_looked_for_before_chrome_on_windows():
    names = [p.name for p in window.browser_candidates(WIN_ENV, "win32")]
    assert names == ["msedge.exe"] * 3 + ["chrome.exe"] * 3


def test_find_browser_takes_the_first_one_that_exists():
    chrome = Path(r"C:\PF", "Google", "Chrome", "Application", "chrome.exe")
    found = window.find_browser(WIN_ENV, "win32", exists=lambda p: p == chrome, which=lambda n: None)
    assert found == chrome


def test_no_edge_and_no_chrome_means_no_window():
    assert window.find_browser(WIN_ENV, "win32", exists=lambda p: False, which=lambda n: None) is None


def test_open_window_without_a_browser_returns_none(monkeypatch, tmp_path):
    monkeypatch.setattr(window, "find_browser", lambda: None)
    assert window.open_window("http://127.0.0.1:8000", tmp_path / "profile") is None
    assert not (tmp_path / "profile").exists()  # nothing is created when there is nothing to open


def test_on_linux_the_browser_is_found_on_the_path():
    found = window.find_browser({}, "linux", exists=lambda p: False, which=lambda n: "/usr/bin/chromium" if n == "chromium" else None)
    assert found == Path("/usr/bin/chromium")


def test_the_window_command_is_an_app_window_with_its_own_profile():
    cmd = window.window_command(Path("msedge.exe"), "http://127.0.0.1:8000", Path("data") / "window-profile")
    assert cmd[0] == "msedge.exe"
    assert "--app=http://127.0.0.1:8000" in cmd
    assert f"--user-data-dir={Path('data') / 'window-profile'}" in cmd
    assert "--no-first-run" in cmd and "--window-size=1440,900" in cmd


# ---------------------------------------------------------------- the built pages


def _frontend(tmp_path: Path, built: bool = True) -> Path:
    f = tmp_path / "frontend"
    (f / "src").mkdir(parents=True)
    (f / "src" / "main.ts").write_text("x", encoding="utf-8")
    (f / "index.html").write_text("<html>", encoding="utf-8")
    if built:
        (f / "dist" / "assets").mkdir(parents=True)
        (f / "dist" / "index.html").write_text("<html>built</html>", encoding="utf-8")
        (f / "dist" / "assets" / "index-abc.js").write_text("js", encoding="utf-8")
    return f


def _age(path: Path, seconds: float) -> None:
    t = time.time() + seconds
    os.utime(path, (t, t))


def test_no_built_pages_is_missing(tmp_path):
    assert window.build_state(_frontend(tmp_path, built=False)) == "missing"


def test_built_pages_newer_than_the_sources_are_fresh(tmp_path):
    f = _frontend(tmp_path)
    _age(f / "src" / "main.ts", -100)
    _age(f / "index.html", -100)
    assert window.build_state(f) == "fresh"


def test_a_changed_source_makes_the_pages_stale(tmp_path):
    f = _frontend(tmp_path)
    _age(f / "dist" / "index.html", -100)
    assert window.build_state(f) == "stale"


def test_a_new_version_number_makes_the_pages_stale(tmp_path):
    f = _frontend(tmp_path)
    _age(f / "src" / "main.ts", -100)
    _age(f / "index.html", -100)
    version = tmp_path / "version.json"
    version.write_text("{}", encoding="utf-8")
    _age(version, 100)
    assert window.build_state(f, version) == "stale"


def test_a_release_without_sources_is_fresh(tmp_path):
    f = tmp_path / "frontend"
    (f / "dist").mkdir(parents=True)
    (f / "dist" / "index.html").write_text("<html>", encoding="utf-8")
    assert window.build_state(f) == "fresh"


def test_the_backend_serves_the_pages_and_the_api_keeps_working(tmp_path):
    f = _frontend(tmp_path)
    app = FastAPI()

    @app.get("/api/ping")
    def ping() -> dict:
        return {"pong": True}

    window.mount_frontend(app, f / "dist")
    with TestClient(app) as c:
        page = c.get("/")
        assert page.status_code == 200 and "built" in page.text
        assert page.headers["cache-control"] == "no-cache"  # index.html names the hashed files
        asset = c.get("/assets/index-abc.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
        assert c.get("/api/ping").json() == {"pong": True}
        assert c.get("/api/nothing-here").status_code == 404
        assert c.get("/no-such-file.js").status_code == 404


def test_the_real_app_serves_pages_next_to_its_api(tmp_path):
    from app.main import app

    f = _frontend(tmp_path)
    before = list(app.router.routes)
    try:
        window.mount_frontend(app, f / "dist")
        with TestClient(app, headers={"X-MCO-Client": "1"}) as c:
            assert "built" in c.get("/").text
            assert c.get("/api/health").json()["status"] == "ok"
    finally:
        app.router.routes[:] = before


# ---------------------------------------------------------------- the launcher


def test_the_address_is_the_backend_itself_when_it_serves_the_pages():
    assert launcher.app_url(8000, 8000) == "http://127.0.0.1:8000"
    assert launcher.app_url(8100, 5273) == "http://localhost:5273"  # developer mode: Vite


def test_started_without_a_console_the_logs_get_somewhere_to_go(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert launcher.guard_stdio() is True
    assert sys.stdout is not None and sys.stderr is not None
    sys.stdout.write("nothing breaks")
    sys.stdout.close()
    sys.stderr.close()


def test_with_a_console_nothing_changes():
    out = sys.stdout
    assert launcher.guard_stdio() is False and sys.stdout is out


def test_a_window_that_closes_stops_the_app_but_a_handed_over_start_does_not(monkeypatch):
    class Proc:
        def wait(self):
            return 0

    calls = []
    clock = iter([0.0, 0.5])  # ended within 3 s: it handed the window to a running one
    monkeypatch.setattr(launcher.time, "monotonic", lambda: next(clock))
    launcher._watch_window(Proc(), lambda: calls.append("closed"))
    assert calls == []
    clock = iter([0.0, 600.0])  # a window that was open for ten minutes
    monkeypatch.setattr(launcher.time, "monotonic", lambda: next(clock))
    launcher._watch_window(Proc(), lambda: calls.append("closed"))
    assert calls == ["closed"]
