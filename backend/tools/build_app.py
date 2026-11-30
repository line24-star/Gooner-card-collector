"""Build the one-file app: a program a player starts with a double-click, with nothing to install.

    cd backend
    python -m pip install -e ".[build]"
    python -m tools.build_app            (Windows: build.bat in the repository folder)

What it does, on Windows, macOS and Linux alike:

1. checks the source: the app must import and the backend tests must pass (`--skip-tests`
   leaves the tests away), so a half-edited source is never built into a program,
2. builds the pages (`npm run build` in `frontend/`; `--skip-pages` uses the ones already built),
3. runs PyInstaller on the launcher (`tools/app_entry.py`) with the pages, `config/economy.toml`
   and `version.json` inside,
4. starts the built program once on a throw-away data folder, without a window and without
   message boxes: the health check and the page must answer and a stop request must end it
   (`--skip-start-check` leaves this away),
5. zips the result.

Everything lands in `dist-app/` in the repository folder (not in git):

    Windows   MediaCollectionOrganizer.exe                (one file, no console)
    Linux     MediaCollectionOrganizer                    (one file)
    macOS     MediaCollectionOrganizer.app                (an app bundle: PyInstaller's one-file
                                                           mode and a Mac app do not go together)
    and       MediaCollectionOrganizer-<version>-<system>-<cpu>.zip

`--onedir` builds a folder instead of one file (it starts faster: nothing is unpacked at a start).

A program is built for the system this runs on. The files for the other systems are built by
`.github/workflows/release.yml` on their own systems.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
OUT = ROOT / "dist-app"
WORK = OUT / ".build"
NAME = "MediaCollectionOrganizer"

# Installed in a developer's environment, never used by the app: they stay out of the program.
EXCLUDED = ("tkinter", "pytest", "_pytest", "httpx", "httpcore", "httptools", "watchfiles", "uvloop",
            "argon2", "multipart", "python_multipart", "yaml", "ruff", "pygments", "IPython", "numpy")
# Named by text inside these packages (uvicorn picks its loop and protocol classes by name).
COLLECTED = ("uvicorn", "websockets")


def system_name(platform_name: str = sys.platform) -> str:
    return {"win32": "windows", "darwin": "macos"}.get(platform_name, "linux")


def cpu_name(machine: str | None = None) -> str:
    m = (machine or platform.machine()).lower()
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(m, m or "unknown")


def zip_name(version: str, platform_name: str = sys.platform, machine: str | None = None, onedir: bool = False) -> str:
    return f"{NAME}-{version}-{system_name(platform_name)}-{cpu_name(machine)}{'-folder' if onedir else ''}.zip"


def bundle_mode(platform_name: str, onedir: bool) -> str:
    """"onefile" or "onedir". A Mac app bundle is always a folder (the `.app`)."""
    return "onedir" if onedir or platform_name == "darwin" else "onefile"


def product_path(platform_name: str = sys.platform, onedir: bool = False, out: Path = OUT) -> Path:
    """The file or folder PyInstaller leaves in `dist-app/`."""
    if platform_name == "darwin":
        return out / f"{NAME}.app"
    if onedir:
        return out / NAME
    return out / (f"{NAME}.exe" if platform_name == "win32" else NAME)


def pyinstaller_args(platform_name: str = sys.platform, onedir: bool = False, icon: Path | None = None) -> list[str]:
    """The arguments for PyInstaller (without the program itself)."""
    sep = os.pathsep  # PyInstaller's separator between a source and its place in the program
    args = [
        "--noconfirm", "--clean", "--log-level", "WARN",
        "--name", NAME,
        f"--{bundle_mode(platform_name, onedir)}",
        "--windowed",  # no console window (Windows), an app bundle (macOS); nothing on Linux
        "--distpath", str(OUT), "--workpath", str(WORK), "--specpath", str(WORK),
        "--paths", str(BACKEND),
        "--add-data", f"{FRONTEND / 'dist'}{sep}frontend/dist",
        "--add-data", f"{ROOT / 'config' / 'economy.toml'}{sep}config",
        "--add-data", f"{ROOT / 'version.json'}{sep}.",
    ]
    for package in COLLECTED:
        args += ["--collect-submodules", package]
    for module in EXCLUDED:
        args += ["--exclude-module", module]
    if icon is not None:
        args += ["--icon", str(icon)]
    if platform_name == "darwin":
        args += ["--osx-bundle-identifier", "org.mediacollectionorganizer.app"]
    return args + [str(BACKEND / "tools" / "app_entry.py")]


def make_icon(platform_name: str = sys.platform, folder: Path = WORK) -> Path | None:
    """The app's mark (the star of the top bar on its purple) as an icon file. None on Linux
    (a Linux program file carries no icon) or when it cannot be drawn."""
    if platform_name not in ("win32", "darwin"):
        return None
    try:
        from PIL import Image, ImageDraw

        size = 1024
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([40, 40, size - 40, size - 40], radius=200, fill=(38, 22, 74, 255))
        c, long, short = size / 2, size * 0.36, size * 0.09
        star = [(c, c - long), (c + short, c - short), (c + long, c), (c + short, c + short),
                (c, c + long), (c - short, c + short), (c - long, c), (c - short, c - short)]
        draw.polygon(star, fill=(196, 160, 255, 255))
        folder.mkdir(parents=True, exist_ok=True)
        if platform_name == "win32":
            path = folder / "app.ico"
            img.save(path, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
        else:
            path = folder / "app.icns"
            img.save(path)
        return path
    except Exception as e:  # an icon is decoration: the build goes on without it
        print(f"[build] no icon ({e})")
        return None


def build_pages() -> None:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        sys.exit("[build] npm not found: install Node 20+ (or pass --skip-pages to use frontend/dist as it is)")
    if not (FRONTEND / "node_modules").is_dir():
        install = "ci" if (FRONTEND / "package-lock.json").is_file() else "install"
        subprocess.run([npm, install], cwd=FRONTEND, check=True)
    subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)


def make_zip(product: Path, target: Path, platform_name: str = sys.platform) -> Path:
    """Zip the program. The rights of the files (a program must stay startable on Mac and Linux)
    are kept; a Mac app bundle is zipped by the system's own tool, which also keeps its links."""
    target.unlink(missing_ok=True)
    if platform_name == "darwin" and shutil.which("ditto"):
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(product), str(target)], check=True)
        return target
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        if product.is_file():
            z.write(product, product.name)
        else:
            for f in sorted(product.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(product.parent).as_posix())
    return target


def check_source(tests: bool = True) -> None:
    """Build only what works: the app must import, and the backend tests must pass. A program
    built from a half-edited source starts with an error on the player's screen."""
    if subprocess.run([sys.executable, "-c", "import app.main"], cwd=BACKEND).returncode != 0:
        sys.exit("[build] the app does not import (see the error above): nothing is built")
    if tests and subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=BACKEND).returncode != 0:
        sys.exit("[build] the backend tests fail: nothing is built (--skip-tests builds anyway)")


def program_file(product: Path, platform_name: str = sys.platform) -> Path:
    """The file to start: the product itself, or the program inside a folder or a Mac app."""
    if product.suffix == ".app":
        return product / "Contents" / "MacOS" / NAME
    if product.is_dir():
        return product / (f"{NAME}.exe" if platform_name == "win32" else NAME)
    return product


def smoke_test(product: Path, timeout: float = 90.0) -> float:
    """Start the built program on a throw-away data folder, without a window and without any
    message box: the health check and the page must answer, and a stop request must end it.
    Returns the seconds until the page answered; stops the build when something is wrong."""
    import socket
    import tempfile
    import urllib.request

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="mco-smoke-", ignore_cleanup_errors=True) as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MCO_")}
        env.update(MCO_USER_DATA_DIR=tmp, MCO_BACKEND_PORT=str(port), MCO_QUIET_ERRORS="1")
        started = time.monotonic()
        proc = subprocess.Popen([str(program_file(product)), "--no-browser", "--no-auto-close"], env=env, cwd=tmp)

        def give_up(why: str) -> None:
            if proc.poll() is None:
                proc.kill()
            for log in Path(tmp).rglob("*.log"):
                print(f"--- {log.name} ---\n{log.read_text(encoding='utf-8', errors='replace')[-4000:]}")
            sys.exit(f"[build] the built program failed its start check: {why}")

        took = None
        while took is None:
            if proc.poll() is not None:
                give_up(f"it ended with exit code {proc.returncode}")
            if time.monotonic() - started > timeout:
                give_up(f"nothing answered within {timeout:.0f} s")
            try:
                with urllib.request.urlopen(f"{base}/api/health", timeout=1) as r:
                    health = json.loads(r.read())
                with urllib.request.urlopen(f"{base}/", timeout=2) as r:
                    page = r.read()
                took = time.monotonic() - started
            except OSError:
                time.sleep(0.1)
        if health.get("status") != "ok" or Path(health.get("data_dir", "")).parent.resolve() != Path(tmp).resolve():
            give_up(f"unexpected health answer {health}")
        if b"<html" not in page.lower():
            give_up("the page is not an HTML page")
        stop = urllib.request.Request(f"{base}/api/shutdown", method="POST", headers={"X-MCO-Action": "shutdown"})
        urllib.request.urlopen(stop, timeout=5).close()
        try:
            code = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            give_up("it did not stop within 30 s of the stop request")
        if code != 0:
            give_up(f"it stopped with exit code {code}")
        return took


def folder_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the one-file app into dist-app/")
    parser.add_argument("--onedir", action="store_true", help="a folder instead of one file (starts faster)")
    parser.add_argument("--skip-pages", action="store_true", help="use frontend/dist as it is")
    parser.add_argument("--no-zip", action="store_true", help="leave the program unzipped only")
    parser.add_argument("--skip-tests", action="store_true", help="don't run the backend tests before the build")
    parser.add_argument("--skip-start-check", action="store_true", help="don't start the built program to check it")
    args = parser.parse_args(argv)

    try:
        import PyInstaller.__main__ as pyinstaller
    except ImportError:
        sys.exit('[build] PyInstaller is missing: python -m pip install -e "backend[build]"')

    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
    started = time.monotonic()
    print("[build] checking the source (import" + ("" if args.skip_tests else ", backend tests") + ")...")
    check_source(tests=not args.skip_tests)
    if not args.skip_pages:
        print("[build] building the pages...")
        build_pages()
    if not (FRONTEND / "dist" / "index.html").is_file():
        sys.exit("[build] frontend/dist/index.html is missing: build the pages first")

    product = product_path(onedir=args.onedir)
    # Only this build's own output is removed: the other kind (one file / folder) stays.
    if product.is_dir():
        shutil.rmtree(product)
    else:
        product.unlink(missing_ok=True)
    check_source(tests=False)  # once more, right before the source is read: it may have changed meanwhile
    print(f"[build] PyInstaller ({bundle_mode(sys.platform, args.onedir)}) for {system_name()}-{cpu_name()}...")
    pyinstaller.run(pyinstaller_args(onedir=args.onedir, icon=make_icon()))
    if sys.platform == "darwin" and (OUT / NAME).exists():
        # Beside the .app PyInstaller leaves the bare folder (or file) it was made from.
        shutil.rmtree(OUT / NAME) if (OUT / NAME).is_dir() else (OUT / NAME).unlink()
    if not product.exists():
        sys.exit(f"[build] PyInstaller did not produce {product}")
    print(f"[build] {product}  ({folder_size(product) / 1e6:.1f} MB)")
    if not args.skip_start_check:
        took = smoke_test(product)
        print(f"[build] start check passed: the page answered after {took:.1f} s, and a stop request ended it")
    if not args.no_zip:
        target = make_zip(product, OUT / zip_name(version, onedir=args.onedir))
        print(f"[build] {target}  ({target.stat().st_size / 1e6:.1f} MB)")
    print(f"[build] done in {time.monotonic() - started:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
