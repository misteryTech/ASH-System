"""Builds the Rubix System installer (Windows, Inno Setup 6).

    venv\\Scripts\\python.exe installer\\build_installer.py [--out "E:\\INSTALLER SYSTEM\\rubix system"]

1. Stages a private Python runtime (this venv's base Python, without its
   extra packages) plus this venv's packages, into installer\\build\\app\\python.
2. Copies the program (apps, config, templates, static, manage.py) and the
   rubix_*.py helpers next to it, and makes rubix.ico from the store logo.
3. Runs ISCC on installer\\rubix.iss. The version comes from config\\version.py.

Nothing from .env, media or the database is included.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "installer"
BUILD = HERE / "build"
APP = BUILD / "app"
DEFAULT_OUT = Path(r"E:\INSTALLER SYSTEM\rubix system")

APP_ITEMS = ["apps", "config", "templates", "static", "manage.py", "requirements.txt"]
HELPERS = ["rubix_server.py", "rubix_setup.py", "rubix_open.py"]
SKIP_NAMES = {"__pycache__", ".pytest_cache"}
STDLIB_SKIP = {"site-packages", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "__pycache__"}
DLL_SKIP = {"_tkinter.pyd", "tcl86t.dll", "tk86t.dll"}
PACKAGE_SKIP_PREFIXES = ("pip", "_distutils_hack", "distutils-precedence", "setuptools", "__pycache__")


def find_iscc():
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for path in candidates:
        if path.exists():
            return path
    found = shutil.which("iscc")
    if found:
        return Path(found)
    sys.exit("Inno Setup 6 (ISCC.exe) was not found. Install it: winget install JRSoftware.InnoSetup")


def ignore(skip):
    def _ignore(_dir, names):
        return [n for n in names if n in skip or n in SKIP_NAMES or n.endswith((".pyc", ".pyo"))]
    return _ignore


def stage_python():
    base = Path(sys.base_prefix)
    venv_site = Path(sys.prefix) / "Lib" / "site-packages"
    if base == Path(sys.prefix):
        sys.exit("Run this with the project's venv Python (venv\\Scripts\\python.exe).")
    dest = APP / "python"
    dest.mkdir(parents=True)
    for f in base.iterdir():
        if f.is_file() and f.suffix.lower() in (".exe", ".dll") or f.name == "LICENSE.txt":
            shutil.copy2(f, dest / f.name)
    shutil.copytree(base / "DLLs", dest / "DLLs", ignore=ignore(DLL_SKIP))
    shutil.copytree(base / "Lib", dest / "Lib", ignore=lambda d, names: [
        n for n in names if (Path(d) == base / "Lib" and n in STDLIB_SKIP) or n in SKIP_NAMES
    ])
    site = dest / "Lib" / "site-packages"
    site.mkdir()
    for item in venv_site.iterdir():
        if item.name.lower().startswith(PACKAGE_SKIP_PREFIXES):
            continue
        if item.is_dir():
            shutil.copytree(item, site / item.name, ignore=ignore(set()))
        else:
            shutil.copy2(item, site / item.name)


def stage_app():
    for name in APP_ITEMS:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, APP / name, ignore=ignore(set()))
        else:
            shutil.copy2(src, APP / name)
    for name in HELPERS:
        shutil.copy2(HERE / name, APP / name)


def make_icon():
    from PIL import Image

    logo = Image.open(ROOT / "static" / "assets" / "img" / "logo.png").convert("RGBA")
    side = max(logo.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(logo, ((side - logo.width) // 2, (side - logo.height) // 2))
    square.save(APP / "rubix.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def check_runtime():
    """The staged Python must run the system on its own."""
    result = subprocess.run(
        [str(APP / "python" / "python.exe"), "-I", "-c",
         "import django, MySQLdb, waitress, PIL, barcode, dotenv; print(django.get_version())"],
        capture_output=True, text=True, cwd=APP,
    )
    if result.returncode != 0:
        sys.exit("The staged Python runtime is broken:\n" + result.stderr)
    print(f"  runtime OK (Django {result.stdout.strip()})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    out = Path(args.out)

    sys.path.insert(0, str(ROOT))
    from config.version import VERSION

    iscc = find_iscc()
    print(f"Building Rubix System {VERSION}")
    if BUILD.exists():
        shutil.rmtree(BUILD)
    APP.mkdir(parents=True)
    print("  staging Python runtime...")
    stage_python()
    print("  staging program files...")
    stage_app()
    make_icon()
    check_runtime()
    out.mkdir(parents=True, exist_ok=True)
    print("  compiling installer (this takes a few minutes)...")
    result = subprocess.run([
        str(iscc), "/Q", f"/DAppVersion={VERSION}", f"/DBuildDir={BUILD}", f"/DOutputDir={out}",
        str(HERE / "rubix.iss"),
    ])
    if result.returncode != 0:
        sys.exit("ISCC failed.")
    exe = out / f"Rubix System Setup {VERSION}.exe"
    print(f"Done: {exe} ({exe.stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
